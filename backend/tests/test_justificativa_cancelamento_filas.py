"""Justificativa obrigatória no cancelamento/remoção de pedidos de todas as filas.

Cobre TFD (exames/agenda), laboratório (fila PSF e solicitação mestre) e fila
de viagens, garantindo bloqueio sem motivo, persistência do motivo e AuditLog.
"""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.audit import AuditLog
from app.models.lab_fase6 import FilaPsf, SolicitacaoMestre
from app.models.tfd import ExameFila, Paciente, Viagem, ViagemFila, ViagemPaciente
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
        pac = Paciente(
            id=1,
            nome="PACIENTE TESTE JUSTIFICATIVA",
            cpf="11122233344",
            cns="700000000000001",
            codigo_prontuario="PR-90001",
            nascimento=date(1985, 5, 10),
        )
        admin = User(
            id=1,
            username="admin_just",
            nome="Admin Justificativa",
            password_hash="x",
            telas="tfd,tfd_agenda,tfd_exames,tfd_viagens,lab,lab_fila,lab_marcacao,lab_agenda",
            acoes="{}",
            is_superuser=True,
            ativo=True,
        )
        db.add_all([pac, admin])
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


def _audit(db: Session, action: str, entity_id: int | None = None) -> list[AuditLog]:
    stmt = select(AuditLog).where(AuditLog.action == action)
    if entity_id is not None:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    return list(db.exec(stmt).all())


def test_delete_fila_psf_exige_motivo_e_audita(session: Session):
    client = _client(session)
    fila = FilaPsf(
        id=200,
        paciente_id=1,
        data_solicitacao=date(2026, 12, 1),
        status="na_fila",
        unidade_psf="PSF CENTRO",
    )
    session.add(fila)
    session.commit()

    sem_motivo = client.delete("/api/exames/fila-psf/200")
    assert sem_motivo.status_code == 400, sem_motivo.text
    session.expire_all()
    assert session.get(FilaPsf, 200).status == "na_fila"

    com_motivo = client.delete(
        "/api/exames/fila-psf/200", params={"motivo": "Paciente desistiu"}
    )
    assert com_motivo.status_code == 204, com_motivo.text
    session.expire_all()
    salva = session.get(FilaPsf, 200)
    assert salva.status == "cancelado"
    assert salva.motivo_cancelamento == "Paciente desistiu"
    assert "Paciente desistiu" in salva.observacoes
    assert _audit(session, "LAB_FILA_CANCEL", 200)


def test_patch_fila_psf_para_cancelado_tambem_exige_motivo(session: Session):
    client = _client(session)
    fila = FilaPsf(
        id=201,
        paciente_id=1,
        data_solicitacao=date(2026, 12, 1),
        status="na_fila",
        unidade_psf="PSF CENTRO",
    )
    session.add(fila)
    session.commit()

    sem_motivo = client.patch("/api/exames/fila-psf/201", json={"status": "cancelado"})
    assert sem_motivo.status_code == 400, sem_motivo.text
    session.expire_all()
    assert session.get(FilaPsf, 201).status == "na_fila"

    com_motivo = client.patch(
        "/api/exames/fila-psf/201",
        json={"status": "cancelado", "motivo": "Desistência"},
    )
    assert com_motivo.status_code == 200, com_motivo.text
    session.expire_all()
    salva = session.get(FilaPsf, 201)
    assert salva.status == "cancelado"
    assert salva.motivo_cancelamento == "Desistência"


def test_delete_solicitacao_lab_exige_motivo_e_persiste(session: Session):
    client = _client(session)
    solicitacao = SolicitacaoMestre(
        id=300,
        paciente_id=1,
        data_agendada=date(2026, 12, 10),
        laboratorio_id=1,
        status="agendado",
        agendado_por="admin_just",
    )
    session.add(solicitacao)
    session.commit()

    sem_motivo = client.delete("/api/exames/solicitacoes/300")
    assert sem_motivo.status_code == 400, sem_motivo.text
    session.expire_all()
    assert session.get(SolicitacaoMestre, 300).status == "agendado"

    com_motivo = client.delete(
        "/api/exames/solicitacoes/300", params={"motivo": "Erro de digitação"}
    )
    assert com_motivo.status_code == 204, com_motivo.text
    session.expire_all()
    salva = session.get(SolicitacaoMestre, 300)
    assert salva.status == "cancelado"
    assert "Erro de digitação" in salva.observacao_laboratorio
    assert _audit(session, "LAB_SOLIC_CANCEL", 300)


def test_delete_exame_tfd_exige_motivo_e_persiste(session: Session):
    client = _client(session)
    exame = ExameFila(
        id=100,
        paciente_id=1,
        exame="ULTRASSOM ABDOMINAL",
        status="aguardando",
        data_pedido=date(2026, 12, 1),
        ativo=True,
    )
    session.add(exame)
    session.commit()

    sem_motivo = client.delete("/api/tfd/exames/100")
    assert sem_motivo.status_code == 400, sem_motivo.text
    session.expire_all()
    assert session.get(ExameFila, 100).ativo is True

    com_motivo = client.delete(
        "/api/tfd/exames/100", params={"motivo": "Pedido duplicado"}
    )
    assert com_motivo.status_code == 204, com_motivo.text
    session.expire_all()
    salvo = session.get(ExameFila, 100)
    assert salvo.ativo is False
    assert salvo.status == "cancelado"
    assert salvo.motivo_remocao == "Pedido duplicado"
    assert _audit(session, "EXAM_REMOVE", 100)


def test_delete_fila_viagem_exige_motivo_persiste_e_audita(session: Session):
    client = _client(session)
    fila = ViagemFila(
        id=400,
        paciente_id=1,
        destino="BELO HORIZONTE",
        status="aguardando",
    )
    session.add(fila)
    session.commit()

    sem_motivo = client.delete("/api/tfd/viagens-fila/400")
    assert sem_motivo.status_code == 400, sem_motivo.text
    session.expire_all()
    assert session.get(ViagemFila, 400).status == "aguardando"

    com_motivo = client.delete(
        "/api/tfd/viagens-fila/400", params={"motivo": "Faltou"}
    )
    assert com_motivo.status_code == 204, com_motivo.text
    session.expire_all()
    salva = session.get(ViagemFila, 400)
    assert salva is not None
    assert salva.status == "cancelado"
    assert salva.motivo_cancelamento == "Faltou"
    assert "Faltou" in salva.observacoes
    assert _audit(session, "TFD_VIAGEM_FILA_CANCEL", 400)


def test_remover_passageiro_da_fila_exige_motivo_persiste_e_audita(session: Session):
    client = _client(session)
    viagem = Viagem(
        id=500,
        destino="ALFENAS",
        data_viagem=date.today() + timedelta(days=5),
        status="agendada",
    )
    fila = ViagemFila(
        id=401,
        paciente_id=1,
        destino="ALFENAS",
        status="alocado",
    )
    passageiro = ViagemPaciente(
        id=600,
        viagem_id=500,
        paciente_id=1,
        viagem_fila_id=401,
    )
    session.add_all([viagem, fila, passageiro])
    session.commit()

    sem_motivo = client.delete(
        "/api/tfd/viagens/500/passageiros/600", params={"acao": "remover_fila"}
    )
    assert sem_motivo.status_code == 400, sem_motivo.text
    session.expire_all()
    assert session.get(ViagemPaciente, 600) is not None
    assert session.get(ViagemFila, 401).status == "alocado"

    com_motivo = client.delete(
        "/api/tfd/viagens/500/passageiros/600",
        params={"acao": "remover_fila", "motivo": "Desistência"},
    )
    assert com_motivo.status_code == 204, com_motivo.text
    session.expire_all()
    assert session.get(ViagemPaciente, 600) is None
    salva = session.get(ViagemFila, 401)
    assert salva.status == "cancelado"
    assert salva.motivo_cancelamento == "Desistência"
    assert _audit(session, "TFD_VIAGEM_FILA_CANCEL", 401)


def test_cancelamento_status_agendamento_exige_e_persiste_motivo(session: Session):
    client = _client(session)
    exame = ExameFila(
        id=101,
        paciente_id=1,
        exame="CONSULTA CARDIOLOGIA",
        status="agendado",
        data_pedido=date(2026, 12, 1),
        data_agendada=date(2026, 12, 10),
        ativo=True,
    )
    outro = ExameFila(
        id=102,
        paciente_id=1,
        exame="CONSULTA DERMATOLOGIA",
        status="agendado",
        data_pedido=date(2026, 12, 1),
        data_agendada=date(2026, 12, 11),
        ativo=True,
    )
    session.add_all([exame, outro])
    session.commit()

    sem_motivo = client.post(
        "/api/tfd/exames/101/atendimento-status",
        json={"status": "cancelado"},
    )
    assert sem_motivo.status_code == 400, sem_motivo.text
    session.expire_all()
    assert session.get(ExameFila, 101).status == "agendado"

    com_motivo = client.post(
        "/api/tfd/exames/101/atendimento-status",
        json={"status": "cancelado", "motivo_cancelamento": "Faltou"},
    )
    assert com_motivo.status_code == 200, com_motivo.text
    session.expire_all()
    salvo = session.get(ExameFila, 101)
    assert salvo.status == "cancelado"
    assert salvo.motivo_remocao == "Faltou"
    assert _audit(session, "EXAM_CANCEL", 101)

    # Lote também exige e persiste o motivo.
    lote_sem = client.post(
        "/api/tfd/exames/atendimento-status-lote",
        json={"ids": [102], "status": "cancelado"},
    )
    assert lote_sem.status_code == 400, lote_sem.text

    lote_com = client.post(
        "/api/tfd/exames/atendimento-status-lote",
        json={
            "ids": [102],
            "status": "cancelado",
            "motivo_cancelamento": "Pedido duplicado",
        },
    )
    assert lote_com.status_code == 200, lote_com.text
    session.expire_all()
    salvo2 = session.get(ExameFila, 102)
    assert salvo2.status == "cancelado"
    assert salvo2.motivo_remocao == "Pedido duplicado"
    assert _audit(session, "EXAM_CANCEL", 102)


def test_lote_status_aguardando_devolve_a_fila_sem_data_fantasma(session: Session):
    """Voltar pedidos agendados para "aguardando" em lote limpa data/hora.

    Sem isso o pedido ficava em "aguardando" mantendo o agendamento, aparecendo
    ao mesmo tempo na fila de espera e na agenda.
    """
    client = _client(session)
    session.add(
        ExameFila(
            id=120,
            paciente_id=1,
            exame="ULTRASSONOGRAFIA DE APARELHO URINARIO",
            status="agendado",
            data_pedido=date(2026, 8, 20),
            data_agendada=date(2026, 12, 2),
            hora_agendada="08:00",
            ativo=True,
        )
    )
    session.commit()

    r = client.put(
        "/api/tfd/exames/lote",
        json={"ids": [120], "status": "aguardando"},
    )
    assert r.status_code == 200, r.text
    session.expire_all()
    salvo = session.get(ExameFila, 120)
    assert salvo.status == "aguardando"
    assert salvo.data_agendada is None
    assert salvo.hora_agendada == ""


def test_atualizacao_em_lote_pela_fila_exige_e_persiste_motivo(session: Session):
    """O "Alterar status em lote" da fila usa PUT /exames/lote.

    O mesmo fluxo do cancelamento individual deve valer para vários pacientes:
    sem justificativa a requisição é recusada; com justificativa, o motivo é
    gravado em todos e auditado.
    """
    client = _client(session)
    exames = [
        ExameFila(
            id=110,
            paciente_id=1,
            exame="CONSULTA OFTALMOLOGIA",
            status="agendado",
            data_pedido=date(2026, 12, 1),
            data_agendada=date(2026, 12, 15),
            ativo=True,
        ),
        ExameFila(
            id=111,
            paciente_id=1,
            exame="CONSULTA ORTOPEDIA",
            status="agendado",
            data_pedido=date(2026, 12, 1),
            data_agendada=date(2026, 12, 16),
            ativo=True,
        ),
    ]
    session.add_all(exames)
    session.commit()

    sem_motivo = client.put(
        "/api/tfd/exames/lote",
        json={"ids": [110, 111], "status": "cancelado"},
    )
    assert sem_motivo.status_code == 400, sem_motivo.text
    session.expire_all()
    assert session.get(ExameFila, 110).status == "agendado"
    assert session.get(ExameFila, 111).status == "agendado"

    com_motivo = client.put(
        "/api/tfd/exames/lote",
        json={
            "ids": [110, 111],
            "status": "cancelado",
            "motivo_cancelamento": "Pedido duplicado",
        },
    )
    assert com_motivo.status_code == 200, com_motivo.text
    session.expire_all()
    for eid in (110, 111):
        salvo = session.get(ExameFila, eid)
        assert salvo.status == "cancelado"
        assert salvo.motivo_remocao == "Pedido duplicado"
        assert _audit(session, "EXAM_CANCEL", eid)
