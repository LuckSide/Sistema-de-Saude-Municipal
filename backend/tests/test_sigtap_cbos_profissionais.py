"""Catálogo de CBOs do SIGTAP: modo catálogo e índice de profissionais.

A tela de Gestão de Filas precisa apenas da lista de CBOs. Antes, ela pedia
``limit=5000`` e o backend comparava cada item com todos os médicos por
similaridade de texto (O(itens x médicos)). Com 383 profissionais isso passava
de 1,9 milhão de comparações e travava um worker por dezenas de minutos.

Estes testes garantem:
- ``incluir_profissionais=false`` devolve o catálogo sem o cruzamento caro;
- com o enriquecimento ligado, o profissional é associado pelo CBO canônico.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.cadastros_saude import Medico
from app.models.lab_exames import SigtapCbo
from app.models.tfd import Especialidade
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
                username="admin_cbo",
                nome="Admin CBO",
                password_hash="x",
                telas="lab_sigtap",
                acoes="{}",
                is_superuser=True,
                ativo=True,
            )
        )
        db.add(
            Medico(
                id=1,
                nome="Dra. Cardio",
                crm="12345",
                conselho_tipo="CRM",
                conselho_uf="MG",
                cbo_codigo="225120",
                cbo_descricao="Médico Cardiologista",
                ativo=True,
            )
        )
        db.add(
            Medico(
                id=2,
                nome="Dr. Gastro",
                crm="54321",
                conselho_tipo="CRM",
                conselho_uf="MG",
                cbo_codigo="",
                cbo_descricao="",
                especialidade="Gastroenterologista",
                ativo=True,
            )
        )
        db.add(
            SigtapCbo(
                id=1,
                procedimento_codigo="0202010473",
                cbo="225120",
                descricao="Médico Cardiologista",
            )
        )
        db.add(
            Especialidade(
                id=1,
                codigo_cbo="225120",
                nome="Médico Cardiologista",
                ativo=True,
            )
        )
        db.commit()
        yield db


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


def _client(db: Session) -> TestClient:
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user_senha_ok] = lambda: db.get(User, 1)
    return TestClient(app)


def test_catalogo_sem_profissionais_nao_cruza_com_medicos(session: Session):
    client = _client(session)

    resp = client.get(
        "/api/lab/sigtap/cbos",
        params={"incluir_profissionais": "false", "limit": 5000},
    )
    assert resp.status_code == 200, resp.text
    itens = resp.json()
    assert itens
    assert all("profissionais" not in item for item in itens)
    assert all("total_profissionais" not in item for item in itens)


def test_catalogo_com_profissionais_associa_pelo_cbo_canonico(session: Session):
    client = _client(session)

    resp = client.get(
        "/api/lab/sigtap/cbos",
        params={
            "procedimento_codigo": "0202010473",
            "incluir_profissionais": "true",
        },
    )
    assert resp.status_code == 200, resp.text
    itens = resp.json()
    cardio = next(item for item in itens if item["cbo"] == "225120")
    assert cardio["total_profissionais"] >= 1
    assert any(p["nome"] == "Dra. Cardio" for p in cardio["profissionais"])


def test_busca_cbo_por_equivalencia_semantica_sem_varredura_fuzzy(session: Session):
    """Variações como "gastrologista" devem achar o CBO canônico pelo termo."""
    session.add(
        SigtapCbo(
            id=2,
            procedimento_codigo="0202010507",
            cbo="225165",
            descricao="Médico Gastroenterologista",
        )
    )
    session.commit()
    client = _client(session)

    resp = client.get(
        "/api/lab/sigtap/cbos",
        params={"q": "gastrologista", "incluir_profissionais": "false"},
    )
    assert resp.status_code == 200, resp.text
    itens = resp.json()
    assert any(item["cbo"] == "225165" for item in itens)
    assert all("profissionais" not in item for item in itens)
