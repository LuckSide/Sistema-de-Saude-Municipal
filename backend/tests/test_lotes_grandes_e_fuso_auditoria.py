"""Seleções grandes em lote e horário local nos logs de auditoria.

- Marcar centenas de exames como realizado retornava 422 porque o endpoint
  limitava ``ids`` a 500 (o log de auditoria trunca listas em 50 e escondia o
  tamanho real da seleção). O limite foi ampliado e a tela fraciona os lotes.
- O middleware de auditoria gravava o timestamp em UTC; nos contêineres (UTC)
  o log aparecia 3 horas adiantado em relação ao horário de Brasília.
"""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.core.audit import _agora_auditoria
from app.core.datas import agora_local
from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.tfd import Paciente
from app.models.user import User
from app.schemas.tfd import ExameLoteIn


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
            Paciente(
                id=1,
                nome="PACIENTE LOTE GRANDE",
                cpf="11122233344",
                cns="700000000000001",
                codigo_prontuario="PR-90002",
            )
        )
        db.add(
            User(
                id=1,
                username="admin_lote",
                nome="Admin Lote",
                password_hash="x",
                telas="tfd,tfd_agenda,tfd_exames",
                acoes="{}",
                is_superuser=True,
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


def test_lote_status_aceita_selecao_com_mais_de_500_exames(session: Session):
    client = _client(session)
    ids = list(range(1, 601))
    r = client.post(
        "/api/tfd/exames/atendimento-status-lote",
        json={
            "ids": ids,
            "status": "realizado",
            "resultado": "",
            "motivo_cancelamento": "",
            "devolver_para_fila": False,
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["total"] == 600


def test_exame_lote_aceita_mais_de_500_ids():
    p = ExameLoteIn(ids=list(range(1, 1501)), status="realizado")
    assert len(p.ids) == 1500


def test_auditoria_grava_horario_local_de_brasilia():
    local = _agora_auditoria()
    esperado = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=3)
    assert abs((local - esperado).total_seconds()) < 15
    # Também coerente com o helper de fuso usado no restante do sistema.
    assert abs((local - agora_local().replace(tzinfo=None)).total_seconds()) < 15
