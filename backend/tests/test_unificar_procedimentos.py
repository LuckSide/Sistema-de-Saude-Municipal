"""Unificação de procedimentos do catálogo e reagrupamento dos pedidos na fila."""

from datetime import date

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.tfd import ExameFila, Paciente, ProcedimentoCatalogo, TipoFila
from app.models.user import User


@pytest.fixture(name="db")
def db_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(
            [
                User(
                    id=1,
                    username="admin.unificar.procedimentos",
                    password_hash="hash",
                    nome="Administrador",
                    is_superuser=True,
                    is_active=True,
                    must_change_password=False,
                ),
                TipoFila(
                    id=5,
                    codigo="35",
                    nome="EXAMES CARDIOLOGICOS",
                    tipo_fila="REGULACAO_GERAL",
                    ativo=True,
                    procedimentos_vinculados="9999999988, 12345",
                ),
                Paciente(id=1, nome="Paciente Um", ativo=True),
                Paciente(id=2, nome="Paciente Dois", ativo=True),
                Paciente(id=3, nome="Paciente Três", ativo=True),
                ProcedimentoCatalogo(
                    id=10,
                    codigo="9999999988",
                    nome="ECOCARDIOGRAMA TRANSTORACICA",
                    tipo_fila="ECOCARDIOGRAMA TRANSTORACICO",
                    codigo_especialidade="225120",
                    nome_especialidade="Cardiologia",
                    codigo_curto="CARD",
                    ativo=True,
                ),
                ProcedimentoCatalogo(
                    id=30,
                    codigo="9999999990",
                    nome="ECOCARDIOGRAMA PEDIATRICO",
                    tipo_fila="ECOCARDIOGRAMA PEDIATRICO",
                    codigo_especialidade="225120",
                    nome_especialidade="Cardiologia",
                    codigo_curto="CARD",
                    ativo=True,
                ),
                ProcedimentoCatalogo(
                    id=20,
                    codigo="9900001111",
                    nome="ECOCARDIOGRAMA C/ DOPPLER",
                    tipo_fila="EXAMES CARDIOLOGICOS",
                    fila_id=5,
                    codigo_especialidade="225120",
                    nome_especialidade="Cardiologia",
                    codigo_curto="CARD",
                    ativo=True,
                ),
                ExameFila(
                    id=1,
                    paciente_id=1,
                    exame="9999999988 - ECOCARDIOGRAMA TRANSTORACICA",
                    codigo_procedimento="9999999988",
                    tipo_fila="ECOCARDIOGRAMA TRANSTORACICO",
                    fila_id=None,
                    status="aguardando",
                    ativo=True,
                    data_pedido=date(2026, 12, 20),
                ),
                ExameFila(
                    id=2,
                    paciente_id=2,
                    exame="ECOCARDIOGRAMA TRANSTORACICA",
                    codigo_procedimento="",
                    tipo_fila="ECOCARDIOGRAMA TRANSTORACICO",
                    fila_id=None,
                    status="agendado",
                    ativo=True,
                    data_pedido=date(2026, 12, 21),
                ),
                ExameFila(
                    id=3,
                    paciente_id=3,
                    exame="9900001111 - ECOCARDIOGRAMA C/ DOPPLER",
                    codigo_procedimento="9900001111",
                    tipo_fila="EXAMES CARDIOLOGICOS",
                    fila_id=5,
                    codigo_especialidade="225120",
                    nome_especialidade="Cardiologia",
                    status="aguardando",
                    ativo=True,
                    data_pedido=date(2026, 12, 22),
                ),
                ExameFila(
                    id=4,
                    paciente_id=1,
                    exame="9999999990 - ECOCARDIOGRAMA PEDIATRICO",
                    codigo_procedimento="9999999990",
                    tipo_fila="ECOCARDIOGRAMA PEDIATRICO",
                    fila_id=None,
                    status="aguardando",
                    ativo=True,
                    data_pedido=date(2026, 12, 23),
                ),
                ExameFila(
                    id=5,
                    paciente_id=2,
                    exame="0202010473 - HEMOGRAMA COMPLETO",
                    codigo_procedimento="0202010473",
                    tipo_fila="EX. LAB. PSF ROTINA",
                    fila_id=None,
                    status="aguardando",
                    ativo=True,
                    data_pedido=date(2026, 12, 24),
                ),
            ]
        )
        session.commit()
        yield session


def test_unificar_procedimentos_move_pedidos_para_a_mesma_fila(db: Session):
    admin = db.get(User, 1)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user_senha_ok] = lambda: admin
    try:
        client = TestClient(app)
        resp = client.post(
            "/api/tfd/procedimentos/unificar",
            json={"destino_id": 20, "origem_ids": [10, 30]},
        )
        assert resp.status_code == 200, resp.text
        dados = resp.json()
        assert dados["destino_id"] == 20
        assert dados["procedimentos_removidos"] == 2
        assert dados["registros_fila_atualizados"] == 3
    finally:
        app.dependency_overrides.clear()

    db.expire_all()
    assert db.get(ProcedimentoCatalogo, 10) is None
    assert db.get(ProcedimentoCatalogo, 30) is None
    assert db.get(ProcedimentoCatalogo, 20) is not None

    # Pedidos dos dois procedimentos de origem + destino agora compartilham a mesma fila.
    for eid in (1, 2, 3, 4):
        exame = db.get(ExameFila, eid)
        assert exame is not None
        assert exame.exame == "9900001111 - ECOCARDIOGRAMA C/ DOPPLER"
        assert exame.codigo_procedimento == "9900001111"
        assert exame.tipo_fila == "EXAMES CARDIOLOGICOS"
        assert exame.fila_id == 5
        assert exame.nome_especialidade == "Cardiologia"

    hemograma = db.get(ExameFila, 5)
    assert hemograma is not None
    assert hemograma.exame == "0202010473 - HEMOGRAMA COMPLETO"
    assert hemograma.codigo_procedimento == "0202010473"

    tipo = db.get(TipoFila, 5)
    assert tipo is not None
    codigos = [c.strip() for c in tipo.procedimentos_vinculados.split(",")]
    assert "9900001111" in codigos
    assert "9999999988" not in codigos
    assert "9999999990" not in codigos
    assert "12345" in codigos


def test_unificar_procedimentos_rejeita_origem_igual_ao_destino(db: Session):
    admin = db.get(User, 1)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user_senha_ok] = lambda: admin
    try:
        client = TestClient(app)
        resp = client.post(
            "/api/tfd/procedimentos/unificar",
            json={"destino_id": 20, "origem_ids": [20]},
        )
        assert resp.status_code == 400
        resp2 = client.post(
            "/api/tfd/procedimentos/unificar",
            json={"destino_id": 20, "origem_ids": [999]},
        )
        assert resp2.status_code == 404
    finally:
        app.dependency_overrides.clear()
