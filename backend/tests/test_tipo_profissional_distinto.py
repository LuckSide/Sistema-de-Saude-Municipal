"""Tipo de profissional distinto com o mesmo CBO (ex.: Neuropediatra x
Pediatra, ambos CBO 225124): cadastro permitido apenas como distinto, fila
separada na posição geral/específica e proteção contra a unificação de CBOs."""

from datetime import date
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlmodel import Session, SQLModel, create_engine, select


@pytest.fixture
def session():
    import app.models.cadastros_saude  # noqa: F401
    import app.models.lab_exames  # noqa: F401
    import app.models.tfd  # noqa: F401

    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _ator():
    return SimpleNamespace(id=1, nome="Operador TFD", username="tfd", is_superuser=True)


def test_criar_profissional_distinto_mesmo_cbo(session):
    from app.api.v1.tfd import criar_especialidade
    from app.models.tfd import Especialidade
    from app.schemas.tfd import EspecialidadeIn

    session.add(Especialidade(codigo_cbo="225124", nome="Médico Pediatra", ativo=True))
    session.commit()

    # Sem a marcação de distinto, o mesmo CBO continua bloqueado.
    with pytest.raises(HTTPException) as exc:
        criar_especialidade(
            data=EspecialidadeIn(nome="Médico Neuropediatra", codigo_cbo="225124"),
            db=session, _=_ator(),
        )
    assert exc.value.status_code == 400

    # Com fila própria (distinto), o mesmo CBO é permitido para outro nome.
    criado = criar_especialidade(
        data=EspecialidadeIn(
            nome="Médico Neuropediatra", codigo_cbo="225124",
            tipo_profissional_distinto=True,
        ),
        db=session, _=_ator(),
    )
    assert criado.codigo_cbo == "225124"
    assert criado.tipo_profissional_distinto is True

    # Nome equivalente ao distinto continua bloqueado.
    with pytest.raises(HTTPException):
        criar_especialidade(
            data=EspecialidadeIn(
                nome="Neuropediatra", codigo_cbo="225124",
                tipo_profissional_distinto=True,
            ),
            db=session, _=_ator(),
        )


def test_ginecologista_e_obstetra_equivalentes_sem_unir_outros_tipos():
    from app.services.cbo_normalizacao import nomes_textualmente_equivalentes

    assert nomes_textualmente_equivalentes(
        "MEDICO GINECOLOGISTA", "Médico Ginecologista e Obstetriz/Obstetra"
    )
    assert nomes_textualmente_equivalentes(
        "Médico Ginecologista e Obstetriz/Obstetra", "Médico ginecologista e obstetra"
    )
    # A regra é só para o qualificador obstetrício.
    assert not nomes_textualmente_equivalentes("Médico Neuropediatra", "Médico Pediatra")
    assert not nomes_textualmente_equivalentes("Obstetra", "Médico Ginecologista")


def test_grupo_especialidade_ginecologista_usa_fila_canonica():
    from app.api.v1.tfd import _identificar_grupo_especialidade
    from app.models.tfd import ExameFila

    def _grupo(nome_esp, cbo):
        e = ExameFila(
            paciente_id=1,
            exame="0301010072 - CONSULTA MEDICA EM ATENÇÃO ESPECIALIZADA",
            nome_especialidade=nome_esp,
            codigo_especialidade=cbo,
            especialidade=nome_esp,
            tipo_fila="CONSULTAS ESPECIALIZADAS",
        )
        return _identificar_grupo_especialidade(e)

    for nome in (
        "MEDICO GINECOLOGISTA",
        "Médico Ginecologista e Obstetriz/Obstetra",
        "Médico ginecologista e obstetra",
    ):
        chave, _rotulo = _grupo(nome, "225250")
        assert chave == "CBO:225250"


def test_grupo_especialidade_separa_neuropediatra_de_pediatra():
    from app.api.v1.tfd import _identificar_grupo_especialidade
    from app.models.tfd import ExameFila

    def _grupo(nome_esp, cbo):
        e = ExameFila(
            paciente_id=1, exame="0301010072 - CONSULTA MEDICA EM ATENÇÃO ESPECIALIZADA",
            nome_especialidade=nome_esp, codigo_especialidade=cbo,
            especialidade=nome_esp, tipo_fila="CONSULTAS ESPECIALIZADAS",
        )
        return _identificar_grupo_especialidade(e)

    chave_ped, rot_ped = _grupo("Médico Pediatra", "225124")
    assert chave_ped == "CBO:225124"
    assert rot_ped == "Médico Pediatra"

    chave_neuro, rot_neuro = _grupo("Médico Neuropediatra", "225124")
    assert chave_neuro != chave_ped
    assert chave_neuro == "ESP:MEDICO NEUROPEDIATRA|CBO:225124"
    assert rot_neuro == "Médico Neuropediatra"

    # Variante simples do nome principal continua na fila do CBO.
    assert _grupo("Pediatra", "225124")[0] == "CBO:225124"
    assert _grupo("PEDIATRIA", "225124")[0] == "CBO:225124"

    # Sem CBO gravado, o nome distinto também separa (não cai no "PEDIATR" genérico).
    assert _grupo("Médico Neuropediatra", "")[0] == "ESP:MEDICO NEUROPEDIATRA|CBO:225124"
    assert _grupo("Pediatra", "")[0] == "CBO:225124"


def test_posicao_fila_separa_profissional_distinto(session):
    from app.api.v1.tfd import _calcular_duplo_rank
    from app.models.tfd import ExameFila, Paciente

    pac = Paciente(nome="Paciente Exemplo", cpf="11122233396", ativo=True)
    session.add(pac)
    session.commit()
    session.refresh(pac)

    def _add(nome_esp, dia):
        e = ExameFila(
            paciente_id=pac.id,
            exame="0301010072 - CONSULTA MEDICA EM ATENÇÃO ESPECIALIZADA",
            nome_especialidade=nome_esp, especialidade=nome_esp,
            codigo_especialidade="225124", codigo_procedimento="0301010072",
            tipo_fila="CONSULTAS ESPECIALIZADAS", status="aguardando", ativo=True,
            prioridade="rotina", data_pedido=date(2026, 1, dia),
        )
        session.add(e)
        session.commit()
        session.refresh(e)
        return e

    ped1 = _add("Médico Pediatra", 1)
    neuro1 = _add("Médico Neuropediatra", 2)
    neuro2 = _add("Médico Neuropediatra", 3)

    rank_tipo, rank_esp = _calcular_duplo_rank(session)
    # Geral por profissional: pediatra 1/1; neuropediatra 1/2 e 2/2 (filas separadas).
    assert rank_tipo[ped1.id][:2] == (1, 1)
    assert rank_tipo[neuro1.id][:2] == (1, 2)
    assert rank_tipo[neuro2.id][:2] == (2, 2)
    assert rank_tipo[neuro1.id][2] == "Médico Neuropediatra"
    assert rank_esp[neuro2.id][:2] == (2, 2)


def test_unificar_cbos_nao_remove_profissional_distinto(session):
    from app.models.tfd import Especialidade
    from app.services.cbo_normalizacao import unificar_cbos_duplicados

    session.add_all([
        Especialidade(codigo_cbo="225124", nome="Médico Pediatra", ativo=True),
        Especialidade(
            codigo_cbo="225124", nome="Médico Neuropediatra", ativo=True,
            tipo_profissional_distinto=True,
        ),
    ])
    session.commit()

    unificar_cbos_duplicados(session)
    session.commit()

    nomes = {e.nome for e in session.exec(select(Especialidade)).all()}
    assert "Médico Pediatra" in nomes
    assert "Médico Neuropediatra" in nomes


def _engine_com_indice_especialidade(parcial: bool):
    """Engine SQLite reproduzindo o índice único de produção.

    parcial=True  -> índice novo (só bloqueia CBO repetido em registros normais).
    parcial=False -> índice antigo (bloqueia qualquer CBO repetido).
    """
    from sqlalchemy import text
    from sqlalchemy.pool import StaticPool
    from sqlmodel import SQLModel, create_engine

    import app.models.cadastros_saude  # noqa: F401
    import app.models.lab_exames  # noqa: F401
    import app.models.tfd  # noqa: F401

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    where = "codigo_cbo IS NOT NULL AND codigo_cbo != ''"
    if parcial:
        where += " AND COALESCE(tipo_profissional_distinto, FALSE) = FALSE"
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE UNIQUE INDEX uq_tfd_especialidades_cbo "
            "ON tfd_especialidades (codigo_cbo) "
            f"WHERE {where}"
        ))
    return engine


def test_criar_distinto_com_indice_parcial_de_producao():
    """Com o índice parcial, Neuropediatra pode compartilhar o CBO do Neurologista."""
    from sqlmodel import Session

    from app.api.v1.tfd import criar_especialidade
    from app.models.tfd import Especialidade
    from app.schemas.tfd import EspecialidadeIn

    engine = _engine_com_indice_especialidade(parcial=True)
    with Session(engine) as s:
        s.add(Especialidade(codigo_cbo="225112", nome="Médico Neurologista", ativo=True))
        s.commit()

        criado = criar_especialidade(
            data=EspecialidadeIn(
                nome="Neuropediatra",
                codigo_cbo="225112",
                ativo=True,
                tipo_profissional_distinto=True,
            ),
            db=s,
            _=_ator(),
        )
        assert criado.id is not None
        assert criado.codigo_cbo == "225112"
        assert criado.tipo_profissional_distinto is True


def test_cbo_duplicado_com_indice_antigo_retorna_400_e_nao_500():
    """Se o índice antigo ainda existir, o endpoint deve responder 400 (não 500)."""
    from sqlmodel import Session

    from app.api.v1.tfd import criar_especialidade
    from app.models.tfd import Especialidade
    from app.schemas.tfd import EspecialidadeIn

    engine = _engine_com_indice_especialidade(parcial=False)
    with Session(engine) as s:
        s.add(Especialidade(codigo_cbo="225112", nome="Médico Neurologista", ativo=True))
        s.commit()

        with pytest.raises(HTTPException) as exc:
            criar_especialidade(
                data=EspecialidadeIn(
                    nome="Neuropediatra",
                    codigo_cbo="225112",
                    ativo=True,
                    tipo_profissional_distinto=True,
                ),
                db=s,
                _=_ator(),
            )
        assert exc.value.status_code == 400
        assert "já cadastrado" in exc.value.detail.lower()


def test_catalogo_consulta_neuropediatra_usa_especialidade_cadastrada(session):
    """Catálogo de consulta com especialidade=Neuropediatra não pode virar
    Médico Pediatra (225124): o nome distinto contém "PEDIATR" e o mapa
    heurístico o classificava errado. A especialidade cadastrada prevalece."""
    from app.api.v1.tfd import _resolver_especialidade_cadastrada, catalogo_procedimentos
    from app.models.tfd import Especialidade

    session.add_all([
        Especialidade(codigo_cbo="225112", nome="Médico neurologista", ativo=True),
        Especialidade(
            codigo_cbo="225112", nome="Neuropediatra", ativo=True,
            tipo_profissional_distinto=True,
        ),
        Especialidade(codigo_cbo="225124", nome="Médico pediatra", ativo=True),
    ])
    session.commit()

    assert _resolver_especialidade_cadastrada(session, "Neuropediatra") == ("Neuropediatra", "225112")
    assert _resolver_especialidade_cadastrada(session, "Médico Neuropediatra") == ("Neuropediatra", "225112")

    res = catalogo_procedimentos(
        q="",
        tipo_fila="CONSULTAS ESPECIALIZADAS",
        especialidade="Neuropediatra",
        db=session,
        _=None,
    )
    itens = [p for p in res if p.get("codigo_procedimento") == "0301010072"]
    assert itens, res[:3]
    assert itens[0]["nome_especialidade"] == "Neuropediatra"
    assert itens[0]["codigo_especialidade"] == "225112"
