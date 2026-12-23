"""Comprovantes mostram quem incluiu o pedido na fila / agendou o exame."""

from datetime import date

import pytest
from sqlmodel import Session, SQLModel, create_engine

from app.api.v1.tfd import gerar_dados_comprovante_tfd
from app.models.audit import AuditLog
from app.models.lab_fase6 import Laboratorio, SolicitacaoMestre
from app.models.tfd import ExameFila, Paciente
from app.models.user import User
from app.services.lab_fase6 import gerar_comprovante_agendamento


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        yield db


def test_comprovante_tfd_mostra_quem_incluiu_na_fila(session):
    pac = Paciente(id=1, nome="Paciente Comprovante", ativo=True)
    exame = ExameFila(
        id=1,
        paciente_id=1,
        tipo_fila="ULTRASSONOGRAFIA",
        exame="0205020097 - ULTRASSONOGRAFIA MAMARIA BILATERAL",
        codigo_procedimento="0205020097",
        status="aguardando",
        ativo=True,
        prioridade="rotina",
        data_pedido=date(2026, 12, 16),
        criado_por="ELIANE APARECIDA ALVES",
    )
    session.add_all([pac, exame])
    session.commit()

    dados = gerar_dados_comprovante_tfd(session, exame)

    assert dados["tipo_comprovante"] == "inclusao_fila"
    assert dados["agendado_por"] == "ELIANE APARECIDA ALVES"


def test_comprovante_lab_converte_login_antigo_no_nome(session):
    pac = Paciente(id=2, nome="Paciente Laboratório", ativo=True)
    lab = Laboratorio(id=1, nome="Laboratório Central", ativo=True)
    user = User(
        id=9,
        username="eliane.alves",
        password_hash="hash",
        nome="ELIANE APARECIDA ALVES",
        is_active=True,
    )
    mestre = SolicitacaoMestre(
        id=20,
        paciente_id=2,
        data_agendada=date(2026, 12, 20),
        laboratorio_id=1,
        status="agendado",
        agendado_por="eliane.alves",
    )
    session.add_all([pac, lab, user, mestre])
    session.commit()

    dados = gerar_comprovante_agendamento(session, 20)

    assert dados["agendado_por"] == "ELIANE APARECIDA ALVES"


def test_comprovante_tfd_resgata_responsavel_do_log_quando_legado_sem_criado_por(session):
    pac = Paciente(id=3, nome="Paciente Legado", ativo=True)
    exame = ExameFila(
        id=30,
        paciente_id=3,
        tipo_fila="ULTRASSONOGRAFIA",
        exame="0205020097 - ULTRASSONOGRAFIA MAMARIA BILATERAL",
        codigo_procedimento="0205020097",
        status="aguardando",
        ativo=True,
        prioridade="rotina",
        data_pedido=date(2026, 12, 16),
        criado_por="",
    )
    log = AuditLog(
        user_name="ELIANE APARECIDA ALVES",
        action="EXAM_CREATE",
        entity="EXAM",
        entity_id=30,
    )
    session.add_all([pac, exame, log])
    session.commit()

    dados = gerar_dados_comprovante_tfd(session, exame)

    assert dados["agendado_por"] == "ELIANE APARECIDA ALVES"
