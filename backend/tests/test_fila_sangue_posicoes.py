from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.core.deps import get_current_user_senha_ok, get_db
from app.core.security import hash_password
from app.main import app
from app.models.lab_fase6 import FilaPsf
from app.models.tfd import Paciente, TipoFila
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
        yield db


@pytest.fixture(name="client")
def client_fixture(session: Session):
    def get_session_override():
        yield session

    app.dependency_overrides[get_db] = get_session_override
    yield TestClient(app)
    app.dependency_overrides.clear()


def _auth_header(user: User) -> dict[str, str]:
    tok = create_access_token(
        str(user.id),
        extra={"tv": user.token_version, "su": user.is_superuser},
    )
    return {"Authorization": f"Bearer {tok}"}


def test_fila_sangue_posicoes_por_fila_e_acompanhamento_publico_sem_total(
    client: TestClient,
    session: Session,
):
    admin = User(
        username="admin_fila_pos",
        password_hash=hash_password("Senha@12345"),
        nome="Admin Fila",
        is_superuser=True,
        is_active=True,
        must_change_password=False,
    )
    pac1 = Paciente(nome="Paciente Um", cpf="11122233344", cns="700000000000001")
    pac2 = Paciente(nome="Paciente Dois", cpf="22233344455", cns="700000000000002")
    pac3 = Paciente(nome="Paciente Tres", cpf="33344455566", cns="700000000000003")
    tf_rotina = TipoFila(nome="Sangue Rotina", categoria="lab", ativo=True)
    tf_jejum = TipoFila(nome="Sangue Especial", categoria="lab", ativo=True)
    session.add_all([admin, pac1, pac2, pac3, tf_rotina, tf_jejum])
    session.commit()
    session.refresh(admin)
    session.refresh(pac1)
    session.refresh(pac2)
    session.refresh(pac3)
    session.refresh(tf_rotina)
    session.refresh(tf_jejum)

    # Fila 1: pac1 rotina mais antigo, pac2 urgente mais recente (deve ficar 1º na fila)
    f1 = FilaPsf(
        paciente_id=pac1.id,
        fila_id=tf_rotina.id,
        tipo_fila=tf_rotina.nome,
        unidade_psf="PSF Centro",
        medico_solicitante="Dr. Teste",
        data_solicitacao=date(2026, 11, 1),
        data_pedido=date(2026, 11, 1),
        prioridade="rotina",
        status="na_fila",
        public_token="tok_sangue_pos_1_abc",
    )
    f2 = FilaPsf(
        paciente_id=pac2.id,
        fila_id=tf_rotina.id,
        tipo_fila=tf_rotina.nome,
        unidade_psf="PSF Centro",
        medico_solicitante="Dr. Teste",
        data_solicitacao=date(2026, 11, 5),
        data_pedido=date(2026, 11, 5),
        prioridade="urgente",
        status="na_fila",
        public_token="tok_sangue_pos_2_abc",
    )
    # Fila 2: pac3 em outra fila (deve começar em 1º na fila dela)
    f3 = FilaPsf(
        paciente_id=pac3.id,
        fila_id=tf_jejum.id,
        tipo_fila=tf_jejum.nome,
        unidade_psf="PSF Sul",
        medico_solicitante="Dra. Teste",
        data_solicitacao=date(2026, 11, 2),
        data_pedido=date(2026, 11, 2),
        prioridade="rotina",
        status="na_fila",
        public_token="tok_sangue_pos_3_abc",
    )
    session.add_all([f1, f2, f3])
    session.commit()
    session.refresh(f1)
    session.refresh(f2)
    session.refresh(f3)

    app.dependency_overrides[get_current_user_senha_ok] = lambda: admin
    resp = client.get("/api/exames/fila-psf?status=na_fila")
    assert resp.status_code == 200
    data = resp.json()["data"]
    por_id = {item["id"]: item for item in data}

    assert por_id[f2.id]["posicao_fila"] == 1
    assert por_id[f1.id]["posicao_fila"] == 2
    assert por_id[f3.id]["posicao_fila"] == 1

    # Paciente acessando pelo link público vê sua posição, mas NÃO vê total_fila
    pub1 = client.get("/api/tfd/public/exames/tok_sangue_pos_1_abc")
    assert pub1.status_code == 200
    j1 = pub1.json()
    assert j1["posicao"] == 2
    assert j1["total_fila"] is None
    assert j1["grupo_fila"] == "Sangue Rotina"

    pub2 = client.get("/api/tfd/public/exames/tok_sangue_pos_2_abc")
    assert pub2.status_code == 200
    j2 = pub2.json()
    assert j2["posicao"] == 1
    assert j2["total_fila"] is None

    pub3 = client.get("/api/tfd/public/exames/tok_sangue_pos_3_abc")
    assert pub3.status_code == 200
    j3 = pub3.json()
    assert j3["posicao"] == 1
    assert j3["total_fila"] is None
