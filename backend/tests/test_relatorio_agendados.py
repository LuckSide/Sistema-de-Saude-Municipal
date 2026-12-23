"""Relatório de Solicitações: impressão/exportação aceitam grandes volumes."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.tfd import ExameFila, Paciente
from app.models.user import User


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(
            User(
                id=1,
                username="admin",
                password_hash="x",
                nome="Administrador",
                is_superuser=True,
                is_active=True,
            )
        )
        db.add(Paciente(id=1, nome="PACIENTE TESTE RELATORIO", ativo=True))
        db.add(Paciente(id=2, nome="OUTRO PACIENTE", ativo=True))
        db.add_all(
            [
                ExameFila(
                    id=1,
                    paciente_id=1,
                    exame="TOMOGRAFIA COMPUTADORIZADA",
                    tipo_fila="EXAMES ESPECIALIZADOS",
                    status="agendado",
                    ativo=True,
                    data_pedido=date(2026, 12, 1),
                    data_agendada=date(2026, 12, 10),
                    prioridade="rotina",
                ),
                ExameFila(
                    id=2,
                    paciente_id=2,
                    exame="ULTRASSONOGRAFIA",
                    tipo_fila="EXAMES ESPECIALIZADOS",
                    status="aguardando",
                    ativo=True,
                    data_pedido=date(2026, 12, 1),
                    prioridade="rotina",
                ),
            ]
        )
        db.commit()
        yield db


def _client(db: Session) -> TestClient:
    user = db.get(User, 1)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user_senha_ok] = lambda: user
    return TestClient(app)


@pytest.fixture(autouse=True)
def _limpar_overrides():
    yield
    app.dependency_overrides.clear()


def test_relatorio_aceita_limit_para_impressao_com_todos_os_registros(session: Session):
    client = _client(session)
    r = client.get(
        "/api/tfd/relatorios/agendados",
        params={"data_de": "2026-12-01", "data_ate": "2026-12-31", "limit": 100000},
    )
    assert r.status_code == 200, r.text
    dados = r.json()
    assert dados["total"] == 1
    assert len(dados["itens"]) == 1
    assert dados["itens"][0]["exame"] == "TOMOGRAFIA COMPUTADORIZADA"

    r_todos = client.get(
        "/api/tfd/relatorios/agendados",
        params={"data_de": "2026-12-01", "data_ate": "2026-12-31", "escopo": "todos", "limit": 100000},
    )
    assert r_todos.status_code == 200, r_todos.text
    assert r_todos.json()["total"] == 2


def test_exportar_relatorio_excel_aceita_filtros_e_volume_ampliado(session: Session):
    client = _client(session)
    r = client.get(
        "/api/tfd/relatorios/agendados/exportar",
        params={
            "data_de": "2026-12-01",
            "data_ate": "2026-12-31",
            "escopo": "todos",
            "pedido_fisico": "pendente",
        },
    )
    assert r.status_code == 200, r.text
    assert "spreadsheetml" in r.headers.get("content-type", "")
    assert r.content.startswith(b"PK")
