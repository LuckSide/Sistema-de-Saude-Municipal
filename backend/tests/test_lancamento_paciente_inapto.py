"""Paciente inativo (óbito/mudança de município/inativo) aparece na busca com
situação + motivo, o lançamento é bloqueado mostrando o motivo, o pedido
removido expõe a situação/motivo do paciente e pode voltar à fila.
``mudanca_territorio`` NÃO bloqueia nem some da busca.
"""

from datetime import date

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.cadastros_saude import Medico, UnidadeSaude
from app.models.tfd import ExameFila, Paciente
from app.models.user import User

MOTIVO_MUDANCA = "Mudou para Boa Esperança em 10/11/2026 (registrado no PEC)."


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(UnidadeSaude(id=1, nome="PSF CENTRO", cnes="2145678", ativo=True))
        db.add(Medico(id=1, nome="Dr. Teste", crm="MG-1", cbo_codigo="225125", ativo=True))
        db.add_all(
            [
                Paciente(
                    id=1, nome="MARIA ATIVA TESTE", cpf="11122233344",
                    cns="700000000000001", codigo_prontuario="PR-10001",
                    nascimento=date(1990, 1, 1), unidade_saude_id=1,
                    situacao_cadastral="ativo",
                ),
                Paciente(
                    id=2, nome="BEATRIZ MUDANCA TESTE", cpf="22233344455",
                    cns="700000000000002", codigo_prontuario="PR-10002",
                    nascimento=date(2008, 12, 21), unidade_saude_id=1,
                    situacao_cadastral="mudanca_municipio",
                    motivo_situacao=MOTIVO_MUDANCA,
                ),
                Paciente(
                    id=3, nome="JOSE TERRITORIO TESTE", cpf="33344455566",
                    cns="700000000000003", codigo_prontuario="PR-10003",
                    nascimento=date(1985, 5, 5), unidade_saude_id=1,
                    situacao_cadastral="mudanca_territorio",
                    motivo_situacao="Saída de território da equipe registrada no e-SUS PEC (revisar vínculo; pedidos mantidos).",
                ),
                Paciente(
                    id=4, nome="ANA OBITO TESTE", cpf="44455566677",
                    cns="700000000000004", codigo_prontuario="PR-10004",
                    nascimento=date(1970, 2, 2), unidade_saude_id=1,
                    situacao_cadastral="obito",
                    data_obito=date(2026, 1, 1),
                    motivo_situacao="Óbito identificado no e-SUS PEC em 01/01/2026.",
                ),
                ExameFila(
                    id=500,
                    paciente_id=2,
                    tipo_fila="CONSULTAS ESPECIALIZADAS",
                    exame="CONSULTA MEDICA EM ATENÇÃO ESPECIALIZADA",
                    especialidade="Médico ortopedista e traumatologista",
                    status="cancelado",
                    status_anterior="aguardando",
                    ativo=False,
                    motivo_remocao="Baixa automática (Mudança de Município) via e-SUS PEC: Mudança de Município / Território registrada no e-SUS PEC.",
                    data_pedido=date(2026, 5, 4),
                    criado_por="Operador Teste",
                ),
            ]
        )
        db.commit()
        yield db


def _ator() -> User:
    return User(
        id=99,
        username="operador_teste",
        password_hash="hash",
        nome="Operador Teste",
        telas="tfd,tfd_exames,tfd_pacientes,tfd_fila_lancamento,lab_fila,lab_marcacao,apac_solicitacao",
        acoes="{}",
        is_superuser=True,
        is_active=True,
        must_change_password=False,
    )


@pytest.fixture(name="client")
def client_fixture(session: Session):
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user_senha_ok] = _ator
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def _payload(paciente_id: int) -> dict:
    return {
        "paciente_id": paciente_id,
        "exame": "ULTRASSONOGRAFIA ABDOMINAL",
        "especialidade": "Ultrassonografia",
        "tipo_fila": "ULTRASSONOGRAFIA",
        "prioridade": "rotina",
        "justificativa": "Dor abdominal em hipocondrio direito ha 30 dias",
        "data_pedido": date.today().isoformat(),
        "unidade_saude_id": 1,
        "medico_id": 1,
    }


def test_busca_retorna_inativo_com_situacao_e_motivo(client: TestClient):
    r = client.get("/api/tfd/pacientes", params={"q": "BEATRIZ MUDANCA"})
    assert r.status_code == 200, r.text
    dados = r.json()["data"]
    achou = [p for p in dados if p["id"] == 2]
    assert achou, dados
    assert achou[0]["situacao_cadastral"] == "mudanca_municipio"
    assert achou[0]["motivo_situacao"] == MOTIVO_MUDANCA

    rb = client.get("/api/tfd/pacientes/buscar", params={"termo": "BEATRIZ MUDANCA"})
    assert rb.status_code == 200, rb.text
    resultados = rb.json()["resultados"]
    assert resultados and resultados[0]["situacao_cadastral"] == "mudanca_municipio"
    assert resultados[0]["motivo_situacao"] == MOTIVO_MUDANCA


def test_lancamento_bloqueado_com_motivo_e_territorio_liberado(client: TestClient):
    r_mud = client.post("/api/tfd/exames", json=_payload(2))
    assert r_mud.status_code == 400, r_mud.text
    detalhe = r_mud.json()["detail"]
    assert "Não é possível lançar pedido para este paciente" in detalhe
    assert "mudança de município" in detalhe
    assert MOTIVO_MUDANCA in detalhe

    r_ob = client.post("/api/tfd/exames", json=_payload(4))
    assert r_ob.status_code == 400, r_ob.text
    assert "em óbito" in r_ob.json()["detail"]

    # Mudança de território NÃO bloqueia (paciente segue no município).
    r_terr = client.post("/api/tfd/exames", json=_payload(3))
    assert r_terr.status_code == 201, r_terr.text

    r_ok = client.post("/api/tfd/exames", json=_payload(1))
    assert r_ok.status_code == 201, r_ok.text


def test_lancamento_em_lote_bloqueado_com_motivo(client: TestClient):
    r = client.post(
        "/api/tfd/exames/lote",
        json={
            "tipo_fila": "ULTRASSONOGRAFIA",
            "exame": "ULTRASSONOGRAFIA ABDOMINAL",
            "unidade_saude_id": 1,
            "medico_id": 1,
            "justificativa_padrao": "Dor abdominal persistente ha 30 dias no hipocondrio",
            "itens": [{"paciente_id": 2}],
        },
    )
    assert r.status_code == 400, r.text
    assert MOTIVO_MUDANCA in r.json()["detail"]


def test_cancelado_expoe_motivo_do_paciente_e_pode_voltar_a_fila(client: TestClient, session: Session):
    r = client.get("/api/tfd/exames", params={"status": "cancelado"})
    assert r.status_code == 200, r.text
    itens = [e for e in r.json()["data"] if e["id"] == 500]
    assert itens, r.json()
    item = itens[0]
    assert item["paciente_situacao_cadastral"] == "mudanca_municipio"
    assert item["paciente_motivo_situacao"] == MOTIVO_MUDANCA
    assert item["alerta_situacao"]
    assert "Baixa automática" in item["motivo_cancelamento"]

    # Devolver à fila: reativação continua permitida (decisão do operador).
    rv = client.post("/api/tfd/exames/500/reativar")
    assert rv.status_code == 200, rv.text
    assert rv.json()["status"] == "aguardando"
    assert rv.json()["ativo"] is True
    session.refresh(session.get(ExameFila, 500))
    assert session.get(ExameFila, 500).status == "aguardando"


def test_lab_marcacao_direta_bloqueia_paciente_mudanca(session: Session):
    from app.services.lab_fase6 import criar_solicitacao_mestre

    with pytest.raises(HTTPException) as exc:
        criar_solicitacao_mestre(
            session,
            paciente_id=2,
            data_agendada=date.today(),
            laboratorio_id=999,
            sigtap_ids=[1],
        )
    assert exc.value.status_code == 400
    assert MOTIVO_MUDANCA in str(exc.value.detail)


def test_fila_psf_bloqueia_paciente_mudanca(client: TestClient):
    r = client.post(
        "/api/exames/fila-psf",
        json={"paciente_id": 2, "unidade_psf": "PSF CENTRO", "sigtap_ids": []},
    )
    assert r.status_code == 400, r.text
    assert "Não é possível lançar pedido" in r.json()["detail"]
    assert MOTIVO_MUDANCA in r.json()["detail"]
