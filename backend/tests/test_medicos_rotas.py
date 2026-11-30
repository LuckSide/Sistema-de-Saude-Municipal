"""Regressão: GET /api/medicos precisa continuar sendo uma rota de listagem."""

from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.api.v1.auth import get_current_user
from app.core.deps import get_db
from app.main import app
from app.models.cadastros_saude import Medico
from app.models.user import User


def test_get_medicos_retorna_lista_sem_exigir_corpo():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    with Session(engine) as db:
        admin = User(
            id=1,
            username="admin",
            password_hash="x",
            nome="Admin",
            is_superuser=True,
            is_active=True,
            must_change_password=False,
        )
        db.add(admin)
        db.add(
            Medico(
                nome="Maria ACS",
                cbo_codigo="515105",
                cbo_descricao="Agente comunitário de saúde",
                ativo=True,
            )
        )
        db.add(Medico(nome="Dr. Clínico", cbo_codigo="225125", ativo=True))
        db.commit()

        def override_db():
            yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = lambda: db.get(User, 1)
        try:
            client = TestClient(app)
            resposta = client.get("/api/medicos")
            assert resposta.status_code == 200, resposta.text
            assert {m["nome"] for m in resposta.json()} == {"Maria ACS", "Dr. Clínico"}

            acs = client.get("/api/medicos", params={"tipo": "acs"})
            assert acs.status_code == 200, acs.text
            assert [m["nome"] for m in acs.json()] == ["Maria ACS"]
        finally:
            app.dependency_overrides.clear()
