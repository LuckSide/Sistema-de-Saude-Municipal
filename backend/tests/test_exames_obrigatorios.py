"""Exames complementares obrigatórios antes do agendamento (tfd_exames_fila)."""

from datetime import date

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.cadastros_saude import Medico, UnidadeSaude
from app.models.tfd import ExameFila, Paciente
from app.models.user import User
from app.services import exames_obrigatorios as ex_obrig


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all(
            [
                UnidadeSaude(id=1, nome="PSF CENTRO", cnes="2145678", ativo=True),
                Medico(id=1, nome="MEDICO TESTE", crm="12345", ativo=True),
                Paciente(
                    id=1,
                    nome="PACIENTE TESTE",
                    cpf="11122233344",
                    cns="700000000000001",
                    codigo_prontuario="PR-90001",
                    nascimento=date(1985, 5, 10),
                    unidade_saude_id=1,
                ),
                Paciente(
                    id=2,
                    nome="OUTRO PACIENTE",
                    cpf="55566677788",
                    cns="700000000000002",
                    codigo_prontuario="PR-90002",
                    nascimento=date(1990, 1, 1),
                    unidade_saude_id=1,
                ),
                # Pedido principal (consulta) na fila.
                ExameFila(
                    id=100,
                    paciente_id=1,
                    exame="CONSULTA CARDIOLOGIA",
                    status="aguardando",
                    data_pedido=date(2026, 12, 1),
                    unidade_saude_id=1,
                    numero_pedido="SL-100000",
                    criado_por="admin",
                    ativo=True,
                ),
                # Complementar ainda na fila.
                ExameFila(
                    id=101,
                    paciente_id=1,
                    exame="ECOCARDIOGRAMA",
                    status="aguardando",
                    data_pedido=date(2026, 12, 2),
                    unidade_saude_id=1,
                    numero_pedido="SL-100001",
                    criado_por="admin",
                    ativo=True,
                ),
                # Complementar já realizado (aguardando resultado).
                ExameFila(
                    id=102,
                    paciente_id=1,
                    exame="HOLTER 24H",
                    status="realizado",
                    data_pedido=date(2026, 12, 3),
                    unidade_saude_id=1,
                    numero_pedido="SL-100002",
                    criado_por="admin",
                    ativo=True,
                ),
                # Cancelado: nunca é candidato.
                ExameFila(
                    id=103,
                    paciente_id=1,
                    exame="CANCELADO X",
                    status="cancelado",
                    data_pedido=date(2026, 12, 3),
                    unidade_saude_id=1,
                    ativo=False,
                ),
                # De outro paciente: nunca é candidato.
                ExameFila(
                    id=104,
                    paciente_id=2,
                    exame="EXAME DE OUTRO PACIENTE",
                    status="aguardando",
                    data_pedido=date(2026, 12, 3),
                    unidade_saude_id=1,
                    ativo=True,
                ),
            ]
        )
        db.commit()
        yield db


def _admin(db: Session) -> User:
    u = User(
        id=1,
        username="admin_teste",
        nome="Admin Teste",
        password_hash="x",
        telas="tfd_exames",
        acoes='{"tfd_exames": ["ver", "criar", "editar"]}',
        unidade_saude_id=1,
        is_superuser=True,
        ativo=True,
    )
    db.add(u)
    db.commit()
    return u


def _make_client(db: Session, user: User) -> TestClient:
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user_senha_ok] = lambda: user
    return TestClient(app)


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


def _payload_agendar(**over):
    p = {
        "paciente_id": 1,
        "exame": "CONSULTA CARDIOLOGIA",
        "especialidade": "Cardiologia",
        "tipo_fila": "CONSULTAS ESPECIALIZADAS",
        "justificativa": "Justificativa clínica do pedido de teste",
        "prioridade": "rotina",
        "justificativa_prioridade": "",
        "status": "agendado",
        "data_pedido": "2026-12-01",
        "data_agendada": "2026-12-22",
        "hora_agendada": "08:00",
        "medico_id": 1,
        "medico_nome": "",
        "unidade_saude_id": 1,
        "destino": "",
        "observacoes": "",
        "numero_pedido": "SL-100000",
    }
    p.update(over)
    return p


def test_status_efetivo_pedido_realizado_libera_sem_marcacao():
    assert ex_obrig.status_efetivo("pendente", "realizado") == "realizado"
    assert ex_obrig.status_efetivo("pendente", "aguardando") == "pendente"
    assert ex_obrig.status_efetivo("ignorado", "aguardando") == "ignorado"
    assert ex_obrig.status_efetivo("pendente", "cancelado") == "pendente"


def test_vincular_marcar_e_bloquear_agendamento(session: Session):
    admin = _admin(session)
    client = _make_client(session, admin)

    # Candidatos: só pedidos do mesmo paciente na fila/realizados (101, 102).
    r = client.get("/api/tfd/exames/100/obrigatorios")
    assert r.status_code == 200, r.text
    cand_ids = {c["id"] for c in r.json()["candidatos"]}
    assert cand_ids == {101, 102}
    assert r.json()["pode_agendar"] is True

    # Vincula o ECO pendente e o HOLTER já realizado.
    r = client.post("/api/tfd/exames/100/obrigatorios", json={"exame_obrigatorio_id": 101})
    assert r.status_code == 201, r.text
    item_eco = r.json()["itens"][0]["id"]
    assert r.json()["obrigatorios_pendentes"] == 1
    assert r.json()["pode_agendar"] is False

    r = client.post("/api/tfd/exames/100/obrigatorios", json={"exame_obrigatorio_id": 102})
    assert r.status_code == 201, r.text
    # HOLTER já realizado na fila: efetivo realizado, não bloqueia sozinho.
    assert r.json()["obrigatorios_pendentes"] == 1
    assert r.json()["obrigatorios_realizados"] == 1

    # Idempotente: vincular de novo não duplica.
    r = client.post("/api/tfd/exames/100/obrigatorios", json={"exame_obrigatorio_id": 101})
    assert r.status_code == 201, r.text
    assert r.json()["obrigatorios_total"] == 2

    # Outro paciente / cancelado / ele mesmo: recusados.
    assert client.post("/api/tfd/exames/100/obrigatorios", json={"exame_obrigatorio_id": 104}).status_code == 400
    assert client.post("/api/tfd/exames/100/obrigatorios", json={"exame_obrigatorio_id": 100}).status_code == 400

    # A lista da fila expõe o resumo e o bloqueio.
    r = client.get("/api/tfd/exames", params={"status": "aguardando", "q": "CARDIOLOGIA"})
    assert r.status_code == 200, r.text
    linha = next(e for e in r.json()["data"] if e["id"] == 100)
    assert linha["obrigatorios_total"] == 2
    assert linha["obrigatorios_pendentes"] == 1
    assert linha["pode_agendar"] is False
    assert any("ECOCARDIOGRAMA" in n for n in linha["obrigatorios_pendentes_nomes"])

    # Agendar com pendência: bloqueado na API (individual).
    r = client.put("/api/tfd/exames/100", json=_payload_agendar())
    assert r.status_code == 400, r.text
    assert "complementar" in r.json()["detail"].lower()

    # Agendar em lote com pendência: bloqueado também.
    r = client.put(
        "/api/tfd/exames/lote",
        json={
            "ids": [100],
            "data_agendada": "2026-12-22",
            "medico_id": 1,
            "unidade_saude_id": 1,
        },
    )
    assert r.status_code == 400, r.text

    # Marca o ECO como realizado: libera.
    r = client.patch(
        f"/api/tfd/exames/100/obrigatorios/{item_eco}/status",
        json={"status": "realizado"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["pode_agendar"] is True

    r = client.put("/api/tfd/exames/100", json=_payload_agendar())
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "agendado"
    assert r.json()["pode_agendar"] is True

    # Volta para pendente, ignora (libera de novo) e remove o vínculo.
    r = client.patch(
        f"/api/tfd/exames/100/obrigatorios/{item_eco}/status",
        json={"status": "pendente"},
    )
    assert r.status_code == 200 and r.json()["pode_agendar"] is False, r.text
    r = client.patch(
        f"/api/tfd/exames/100/obrigatorios/{item_eco}/status",
        json={"status": "ignorado", "observacao": "Exame já feito fora da rede"},
    )
    assert r.status_code == 200 and r.json()["pode_agendar"] is True, r.text
    assert r.json()["itens"][0]["observacao"] == "Exame já feito fora da rede"

    r = client.delete(f"/api/tfd/exames/100/obrigatorios/{item_eco}")
    assert r.status_code == 200, r.text
    assert r.json()["obrigatorios_total"] == 1


def test_sem_permissao_editar_nao_vincula(session: Session):
    viewer = User(
        id=2,
        username="leitor",
        nome="Leitor",
        password_hash="x",
        telas="tfd_exames",
        acoes='{"tfd_exames": ["ver"]}',
        unidade_saude_id=1,
        ativo=True,
    )
    session.add(viewer)
    session.commit()
    client = _make_client(session, viewer)
    # Leitura liberada...
    assert client.get("/api/tfd/exames/100/obrigatorios").status_code == 200
    # ...mas vincular exige editar.
    r = client.post("/api/tfd/exames/100/obrigatorios", json={"exame_obrigatorio_id": 101})
    assert r.status_code == 403, r.text
