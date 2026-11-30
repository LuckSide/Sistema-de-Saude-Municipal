"""Regressão: POST /api/medicos deve cadastrar médico e criar usuário (201).

Cobre o bug em que a rota retornava 400 Bad Request porque o objeto Medico
ficava expirado na sessão após o commit, fazendo `id` sumir do `model_dump()`
e gerar um ValidationError do MedicoOut, que era engolido pelo `except Exception`
genérico e devolvido como 400.
"""

from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.deps import get_db, get_current_user_senha_ok
from app.main import app
from app.models.cadastros_saude import Medico
from app.models.user import User


def _setup(db: Session) -> User:
    admin = User(
        id=1,
        username="admin",
        password_hash="x",
        nome="Admin",
        is_superuser=True,
        is_active=True,
        must_change_password=False,
        telas="usuarios,integracoes",
        acoes='{"cfg_medicos":["criar"]}',
    )
    db.add(admin)
    db.commit()
    return admin


def test_post_criar_medico_retorna_201_e_usuario():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    with Session(engine) as db:
        _setup(db)

        def override_db():
            yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user_senha_ok] = lambda: db.get(User, 1)
        try:
            client = TestClient(app)
            payload = {
                "nome": "Dra. Ana Silva",
                "cpf": "11144477735",
                "crm": "CRM/MG 123456",
                "cbo_codigo": "225125",
                "cbo_descricao": "Clínico geral",
                "ativo": True,
                "unidades_ids": [],
            }
            resposta = client.post("/api/medicos", json=payload)
            assert resposta.status_code == 201, resposta.text
            corpo = resposta.json()
            assert corpo["nome"] == "Dra. Ana Silva"
            assert corpo["id"] is not None
            assert corpo["usuario_criado"] == "11144477735"
            assert corpo["senha_temporaria"]

            # O médico deve estar persistido no banco
            med = db.exec(select(Medico).where(Medico.nome == "Dra. Ana Silva")).first()
            assert med is not None
            assert med.id == corpo["id"]

            # O usuário vinculado deve existir
            user = db.exec(select(User).where(User.medico_id == med.id)).first()
            assert user is not None
            assert user.username == "11144477735"
        finally:
            app.dependency_overrides.clear()
