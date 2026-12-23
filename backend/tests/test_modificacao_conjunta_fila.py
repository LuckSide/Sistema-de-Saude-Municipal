"""Modificação em conjunto da fila de espera (PUT /api/tfd/exames/lote).

Cobre a troca de tipo de fila, procedimento, médico solicitante e
especialidade de vários pedidos de uma vez — usada para corrigir pacientes
que estão na fila/tipo de serviço errado.
"""

from datetime import date

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.deps import get_current_user, get_current_user_senha_ok, get_db
from app.main import app
from app.models.cadastros_saude import Medico, UnidadeSaude
from app.models.tfd import ExameFila, Paciente, TipoFila
from app.models.user import UsuarioTipoFila, User


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([
            TipoFila(id=1, codigo="31", nome="ULTRASSONOGRAFIA", tipo_fila="REGULACAO_GERAL", ativo=True),
            TipoFila(id=2, codigo="8", nome="EXAMES ESPECIALIZADOS", tipo_fila="REGULACAO_GERAL", ativo=True),
            Medico(
                id=5,
                nome="DR. TESTE RADIOLOGISTA",
                crm="12345",
                cbo_codigo="225320",
                cbo_descricao="Médico em Radiologia",
                ativo=True,
            ),
            UnidadeSaude(id=1, nome="PSF CENTRO", cnes="1234567", ativo=True),
            Paciente(id=1, nome="MARIA TESTE", cpf="11122233344", cns="700000000000001", nascimento=date(1980, 1, 1)),
            Paciente(id=2, nome="JOAO TESTE", cpf="22233344455", cns="700000000000002", nascimento=date(1975, 2, 2)),
            ExameFila(
                id=100,
                paciente_id=1,
                exame="USG ABDOME TOTAL",
                especialidade="EXAMES ESPECIALIZADOS",
                tipo_fila="EXAMES ESPECIALIZADOS",
                fila_id=2,
                codigo_procedimento="0205010010",
                data_pedido=date(2026, 12, 1),
                status="aguardando",
                ativo=True,
            ),
            ExameFila(
                id=101,
                paciente_id=2,
                exame="USG ABDOME TOTAL",
                especialidade="EXAMES ESPECIALIZADOS",
                tipo_fila="EXAMES ESPECIALIZADOS",
                fila_id=2,
                codigo_procedimento="0205010010",
                data_pedido=date(2026, 12, 2),
                status="aguardando",
                ativo=True,
            ),
            User(
                id=1,
                username="admin",
                password_hash="hash",
                nome="Administrador",
                is_superuser=True,
                is_active=True,
                must_change_password=False,
            ),
        ])
        db.commit()
        yield db


def _usar(db: Session, user: User):
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_current_user_senha_ok] = lambda: user


def test_modificar_em_conjunto_troca_fila_medico_procedimento_e_especialidade(session: Session):
    admin = session.get(User, 1)
    _usar(session, admin)
    try:
        client = TestClient(app)
        r = client.put(
            "/api/tfd/exames/lote",
            json={
                "ids": [100, 101],
                "tipo_fila": "ULTRASSONOGRAFIA",
                "fila_id": 1,
                "exame": "USG ABDOME TOTAL",
                "codigo_procedimento": "0205010010",
                "medico_id": 5,
                "codigo_especialidade": "225320",
                "nome_especialidade": "Radiologia",
                "especialidade": "Radiologia",
                "observacoes": "Correção de fila (paciente estava no tipo errado).",
            },
        )
        assert r.status_code == 200, r.text
        assert r.json()["atualizados"] == 2

        for oid in (100, 101):
            obj = session.get(ExameFila, oid)
            session.refresh(obj)
            assert obj.tipo_fila == "ULTRASSONOGRAFIA"
            assert obj.fila_id == 1
            assert obj.medico_id == 5
            assert obj.medico_nome == "DR. TESTE RADIOLOGISTA"
            assert obj.medico_cbo_codigo == "225320"
            assert obj.nome_especialidade == "Radiologia"
            assert obj.especialidade == "Radiologia"
            assert "Correção de fila" in obj.observacoes

        # Campos não enviados permanecem intactos (status/data do pedido).
        assert session.get(ExameFila, 100).status == "aguardando"
        assert session.get(ExameFila, 100).data_pedido == date(2026, 12, 1)
    finally:
        app.dependency_overrides.clear()


def test_modificar_em_conjunto_respeita_restricao_de_fila_do_usuario(session: Session):
    operador = User(
        id=10,
        username="op.restrito",
        password_hash="hash",
        nome="Operador Restrito",
        is_superuser=False,
        is_active=True,
        must_change_password=False,
        telas="dashboard,tfd_exames",
        restringir_tipos_fila_tfd=True,
    )
    session.add_all([
        operador,
        UsuarioTipoFila(usuario_id=10, tipo_fila_id=1),
    ])
    session.commit()
    _usar(session, operador)
    try:
        client = TestClient(app)
        # Fila permitida: pode mover os pedidos para ULTRASSONOGRAFIA.
        r_ok = client.put(
            "/api/tfd/exames/lote",
            json={"ids": [100], "tipo_fila": "ULTRASSONOGRAFIA"},
        )
        assert r_ok.status_code == 200, r_ok.text

        # Fila não autorizada: bloqueia antes de alterar qualquer pedido.
        r_403 = client.put(
            "/api/tfd/exames/lote",
            json={"ids": [101], "tipo_fila": "EXAMES ESPECIALIZADOS"},
        )
        assert r_403.status_code == 403
        obj = session.get(ExameFila, 101)
        session.refresh(obj)
        assert obj.tipo_fila == "EXAMES ESPECIALIZADOS"
    finally:
        app.dependency_overrides.clear()


def test_modificar_em_conjunto_sem_campos_nao_altera_nada(session: Session):
    admin = session.get(User, 1)
    _usar(session, admin)
    try:
        client = TestClient(app)
        r = client.put("/api/tfd/exames/lote", json={"ids": [100]})
        assert r.status_code == 200
        assert r.json()["atualizados"] == 1
        obj = session.get(ExameFila, 100)
        session.refresh(obj)
        # Nenhum campo informado: mantém exatamente o que estava.
        assert obj.tipo_fila == "EXAMES ESPECIALIZADOS"
        assert obj.fila_id == 2
        assert obj.exame == "USG ABDOME TOTAL"
    finally:
        app.dependency_overrides.clear()
