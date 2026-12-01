import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.core.deps import get_db, require_senha_ok, require_superuser
from app.core.security import hash_password
from app.main import app
from app.models.user import User
from app.services.backup_service import MODELO_POR_TABELA


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        yield db


@pytest.fixture(name="client")
def client_fixture(session: Session):
    app.dependency_overrides[get_db] = lambda: session
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_todas_tabelas_registradas_e_exportar_backup(client: TestClient, session: Session):
    nao_registradas = set(SQLModel.metadata.tables) - set(MODELO_POR_TABELA)
    assert nao_registradas == set()

    admin = User(
        id=1,
        username="admin_bkp",
        password_hash=hash_password("Senha@12345"),
        nome="Admin Backup",
        is_superuser=True,
        is_active=True,
        must_change_password=False,
    )
    session.add(admin)
    session.commit()

    app.dependency_overrides[require_superuser] = lambda: admin
    app.dependency_overrides[require_senha_ok] = lambda: admin
    resp = client.post("/api/backup/exportar", json={"senha": "Backup@2026"})
    assert resp.status_code == 200
    assert resp.content.startswith(b"SAUDE_BACKUP_V2\x00")
