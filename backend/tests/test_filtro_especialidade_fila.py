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
