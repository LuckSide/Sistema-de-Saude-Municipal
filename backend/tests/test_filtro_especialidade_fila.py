"""Regressão do filtro de especialidade (CBO) da fila TFD.

O código de consulta especializada (0301010072) é compatível com todos os CBOs
no SIGTAP. O filtro antigo usava essa compatibilidade sem restringir aos pedidos
sem CBO e, por isso, "Oftalmologia" devolvia a fila inteira de consultas.
"""

from datetime import date

import pytest
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

from app.api.v1.tfd import _filtrar_exames_lista, listar_exames
from app.models.lab_exames import SigtapCbo
from app.models.tfd import ExameFila, Paciente
from app.models.user import User


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def _sqlite_funcs(dbapi_connection, connection_record):
        if hasattr(dbapi_connection, "create_function"):
            def sqlite_to_char(val, fmt):
                if not val:
                    return ""
                s = str(val)
                if fmt == "YYYY-MM":
                    return s[:7]
                if fmt == "YYYY-MM-DD":
                    return s[:10]
                if fmt == "YYYY":
                    return s[:4]
                return s

            dbapi_connection.create_function("to_char", 2, sqlite_to_char)

    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        yield db


def _preparar_fila(db: Session) -> tuple[User, ExameFila, ExameFila, ExameFila]:
    admin = User(
        id=1,
        username="admin.filtro.esp",
        password_hash="hash",
        nome="Administrador Filtro",
        is_superuser=True,
        is_active=True,
        must_change_password=False,
    )
    p1 = Paciente(id=1, nome="Paciente Oftalmo", ativo=True)
    p2 = Paciente(id=2, nome="Paciente Neuro", ativo=True)
    p3 = Paciente(id=3, nome="Paciente Uro", ativo=True)
    db.add_all([admin, p1, p2, p3])
    db.commit()

    # Consulta especializada usa o MESMO procedimento para qualquer CBO.
    db.add_all([
        SigtapCbo(procedimento_codigo="0301010072", cbo="225265", descricao="Médico oftalmologista"),
        SigtapCbo(procedimento_codigo="0301010072", cbo="225112", descricao="Médico neurologista"),
        SigtapCbo(procedimento_codigo="0301010072", cbo="225120", descricao="Médico cardiologista"),
        SigtapCbo(procedimento_codigo="0301010072", cbo="225285", descricao="Médico urologista"),
    ])
    oftalmo = ExameFila(
        paciente_id=1,
        tipo_fila="CONSULTAS ESPECIALIZADAS",
        exame="0301010072 - CONSULTA MEDICA EM ATENCAO ESPECIALIZADA",
        especialidade="CONSULTAS ESPECIALIZADAS",
        nome_especialidade="Médico oftalmologista",
        codigo_especialidade="225265",
        codigo_procedimento="0301010072",
        status="aguardando",
        ativo=True,
        data_pedido=date(2026, 1, 10),
    )
    neuro = ExameFila(
        paciente_id=2,
        tipo_fila="CONSULTAS ESPECIALIZADAS",
        exame="0301010072 - CONSULTA MEDICA EM ATENCAO ESPECIALIZADA",
        especialidade="CONSULTAS ESPECIALIZADAS",
        nome_especialidade="Médico neurologista",
        codigo_especialidade="225112",
        codigo_procedimento="0301010072",
        status="aguardando",
        ativo=True,
        data_pedido=date(2026, 1, 11),
    )
    uro = ExameFila(
        paciente_id=3,
        tipo_fila="CONSULTAS ESPECIALIZADAS",
        exame="0301010072 - CONSULTA MEDICA EM ATENCAO ESPECIALIZADA",
        especialidade="CONSULTAS ESPECIALIZADAS",
        nome_especialidade="Médico urologista",
        codigo_especialidade="225285",
        codigo_procedimento="0301010072",
        status="aguardando",
        ativo=True,
        data_pedido=date(2026, 1, 12),
    )
    db.add_all([oftalmo, neuro, uro])
    db.commit()
    db.refresh(oftalmo)
    db.refresh(neuro)
    db.refresh(uro)
    return admin, oftalmo, neuro, uro


def test_filtro_cbo_nao_vaza_por_procedimento_compartilhado(session):
    admin, oftalmo, neuro, _uro = _preparar_fila(session)

    todos = _filtrar_exames_lista(
        session, admin, "aguardando", "", None, "", "CONSULTAS ESPECIALIZADAS"
    )
    assert len(todos) == 3

    filtrados = _filtrar_exames_lista(
        session,
        admin,
        "aguardando",
        "",
        None,
        "",
        "CONSULTAS ESPECIALIZADAS",
        codigo_especialidade="225265",
    )
    assert [e.id for e in filtrados] == [oftalmo.id]
    assert neuro.id not in {e.id for e in filtrados}


def test_filtro_especialidade_aceita_rotulo_textual(session):
    admin, oftalmo, _neuro, _uro = _preparar_fila(session)

    filtrados = _filtrar_exames_lista(
        session,
        admin,
        "aguardando",
        "",
        None,
        "",
        "CONSULTAS ESPECIALIZADAS",
        codigo_especialidade="Médico Oftalmologista",
    )
    assert [e.id for e in filtrados] == [oftalmo.id]


def test_listar_exames_reduz_total_e_posicao_da_especialidade(session):
    admin, _oftalmo, _neuro, _uro = _preparar_fila(session)

    pagina = listar_exames(
        status_="aguardando",
        tipo_fila="CONSULTAS ESPECIALIZADAS",
        codigo_especialidade="225265",
        db=session,
        ator=admin,
    )

    assert pagina["total"] == 1
    item = pagina["data"][0]
    assert item.total_especialidade == 1
    assert item.posicao_especialidade == 1
    assert item.codigo_especialidade == "225265"


def test_filtro_urologia_nao_inclui_neurologia_por_substring(session):
    admin, _oftalmo, _neuro, uro = _preparar_fila(session)

    por_cbo = _filtrar_exames_lista(
        session,
        admin,
        "aguardando",
        "",
        None,
        "",
        "CONSULTAS ESPECIALIZADAS",
        codigo_especialidade="225285",
    )
    assert [e.id for e in por_cbo] == [uro.id]

    por_rotulo = _filtrar_exames_lista(
        session,
        admin,
        "aguardando",
        "",
        None,
        "",
        "CONSULTAS ESPECIALIZADAS",
        codigo_especialidade="Médico Urologista",
    )
    assert [e.id for e in por_rotulo] == [uro.id]


def _adicionar_gastro_com_cbo_trocado(db: Session) -> tuple[ExameFila, ExameFila]:
    """Reproduz os dados reais: mesmo profissional com CBO gravado errado.

    Em produção há linhas "Médico gastroenterologista" com o CBO de endoscopia
    (225310) e de clínica médica (225125), que apareciam como especialidades
    separadas no filtro da fila.
    """
    db.add_all([
        SigtapCbo(procedimento_codigo="0301010072", cbo="225165", descricao="Médico gastroenterologista"),
        SigtapCbo(procedimento_codigo="0301010072", cbo="225310", descricao="Médico em endoscopia"),
        SigtapCbo(procedimento_codigo="0301010072", cbo="225125", descricao="Médico clínico"),
    ])
    p4 = Paciente(id=4, nome="Paciente Gastro A", ativo=True)
    p5 = Paciente(id=5, nome="Paciente Gastro B", ativo=True)
    db.add_all([p4, p5])
    db.commit()

    endoscopia = ExameFila(
        paciente_id=4,
        tipo_fila="CONSULTAS ESPECIALIZADAS",
        exame="0301010072 - CONSULTA MEDICA EM ATENCAO ESPECIALIZADA",
        especialidade="Médico gastroenterologista",
        nome_especialidade="Médico gastroenterologista",
        codigo_especialidade="225310",
        codigo_procedimento="0301010072",
        status="aguardando",
        ativo=True,
        data_pedido=date(2026, 1, 13),
    )
    clinica = ExameFila(
        paciente_id=5,
        tipo_fila="CONSULTAS ESPECIALIZADAS",
        exame="0301010072 - CONSULTA MEDICA EM ATENCAO ESPECIALIZADA",
        especialidade="Médico gastroenterologista",
        nome_especialidade="Médico gastroenterologista",
        codigo_especialidade="225125",
        codigo_procedimento="0301010072",
        status="aguardando",
        ativo=True,
        data_pedido=date(2026, 1, 14),
    )
    db.add_all([endoscopia, clinica])
    db.commit()
    db.refresh(endoscopia)
    db.refresh(clinica)
    return endoscopia, clinica


def test_especialidade_nao_duplica_quando_cbo_gravado_esta_trocado(session):
    from app.api.v1.tfd import _identificar_grupo_especialidade

    admin, oftalmo, neuro, uro = _preparar_fila(session)
    endoscopia, clinica = _adicionar_gastro_com_cbo_trocado(session)
    gastro = ExameFila(
        paciente_id=6,
        tipo_fila="CONSULTAS ESPECIALIZADAS",
        exame="0301010072 - CONSULTA MEDICA EM ATENCAO ESPECIALIZADA",
        especialidade="Médico gastroenterologista",
        nome_especialidade="Médico Gastroenterologista",
        codigo_especialidade="225165",
        codigo_procedimento="0301010072",
        status="aguardando",
        ativo=True,
        data_pedido=date(2026, 1, 15),
    )
    session.add(gastro)
    session.commit()
    session.refresh(gastro)

    # Mesmo nome de especialidade => mesma chave, qualquer que seja o CBO gravado.
    assert _identificar_grupo_especialidade(endoscopia)[0] == "CBO:225165"
    assert _identificar_grupo_especialidade(clinica)[0] == "CBO:225165"
    assert _identificar_grupo_especialidade(gastro)[0] == "CBO:225165"

    # Tipo de profissional realmente distinto continua em fila própria.
    neuropediatra = ExameFila(
        paciente_id=7,
        tipo_fila="CONSULTAS ESPECIALIZADAS",
        exame="0301010072 - CONSULTA MEDICA EM ATENCAO ESPECIALIZADA",
        especialidade="Médico Neuropediatra",
        nome_especialidade="Médico Neuropediatra",
        codigo_especialidade="225124",
        codigo_procedimento="0301010072",
        status="aguardando",
        ativo=True,
        data_pedido=date(2026, 1, 16),
    )
    assert _identificar_grupo_especialidade(neuropediatra)[0].startswith("ESP:")


def test_filtro_do_cbo_inclui_linhas_com_nome_da_especialidade(session):
    admin, _oftalmo, _neuro, _uro = _preparar_fila(session)
    endoscopia, clinica = _adicionar_gastro_com_cbo_trocado(session)

    filtrados = _filtrar_exames_lista(
        session,
        admin,
        "aguardando",
        "",
        None,
        "",
        "CONSULTAS ESPECIALIZADAS",
        codigo_especialidade="225165",
    )
    assert {e.id for e in filtrados} == {endoscopia.id, clinica.id}


def test_filtros_opcoes_mostra_uma_unica_especialidade_por_nome(session):
    from app.api.v1.tfd import filtros_opcoes

    _preparar_fila(session)
    _adicionar_gastro_com_cbo_trocado(session)

    opcoes = filtros_opcoes(
        status_="aguardando",
        tipo_fila="CONSULTAS ESPECIALIZADAS",
        cbo=None,
        db=session,
        ator=session.get(User, 1),
    )
    gastro = [o for o in opcoes.especialidades if "GASTROENTEROLOG" in o.label.upper()]
    assert len(gastro) == 1
    assert "CBO 225165" in gastro[0].label
    assert gastro[0].total == 2
