"""Comprovantes mostram quem incluiu o pedido na fila / agendou o exame."""

from datetime import date

import pytest
from sqlmodel import Session, SQLModel, create_engine

from app.api.v1.tfd import gerar_dados_comprovante_tfd
from app.models.tfd import ExameFila, Paciente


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
