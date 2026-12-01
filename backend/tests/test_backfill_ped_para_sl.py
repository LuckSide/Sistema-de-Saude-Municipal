"""Testes do backfill idempotente de códigos legados ``PED-*`` -> ``SL-AAMM-XXXXXX``."""

import re
from datetime import date

import pytest
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.db.session import _backfill_ped_para_sl
from app.models.lab_exames import SigtapProcedimento  # noqa: F401  (registra a tabela referenciada)
from app.models.lab_fase6 import FilaPsf, Laboratorio, SolicitacaoMestre
from app.models.tfd import ExameFila, Paciente


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _executar_backfill(session: Session) -> dict[str, int]:
    stats = _backfill_ped_para_sl(session.connection(), force=True)
    session.commit()
    session.expire_all()
    return stats


def test_backfill_ped_para_sl_preserva_agrupamento_e_e_idempotente(session: Session):
    pac = Paciente(nome="Maria Backfill", cpf="11122233344", cns="700000000000009")
    lab = Laboratorio(nome="Laboratório Central Backfill")
    session.add(pac)
    session.add(lab)
    session.commit()
    session.refresh(pac)
    session.refresh(lab)

    pedido_a = "PED-20261130-684808"
    pedido_b = "PED-20261130-111111"
    oficial = "SL-2611-900001"

    # Grupo A: 3 exames no mesmo pedido legado.
    for i in range(3):
        session.add(
            ExameFila(
                paciente_id=pac.id,
                exame=f"EXAME A {i}",
                numero_pedido=pedido_a,
                data_pedido=date.today(),
            )
        )
    # Grupo B: 2 exames no mesmo pedido legado.
    for i in range(2):
        session.add(
            ExameFila(
                paciente_id=pac.id,
                exame=f"EXAME B {i}",
                numero_pedido=pedido_b,
                data_pedido=date.today(),
            )
        )
    # Código oficial já correto: não pode ser tocado.
    session.add(
        ExameFila(
            paciente_id=pac.id,
            exame="EXAME OFICIAL",
            numero_pedido=oficial,
            data_pedido=date.today(),
        )
    )

    # Solicitações laboratoriais legadas (mesmos valores antigos, tabela distinta).
    session.add(
        SolicitacaoMestre(
            paciente_id=pac.id,
            data_agendada=date.today(),
            laboratorio_id=lab.id,
            codigo_solicitacao=pedido_a,
        )
    )
    session.add(
        SolicitacaoMestre(
            paciente_id=pac.id,
            data_agendada=date.today(),
            laboratorio_id=lab.id,
            codigo_solicitacao=pedido_b,
        )
    )
    # Fila PSF legada.
    session.add(
        FilaPsf(
            paciente_id=pac.id,
            data_solicitacao=date.today(),
            codigo_solicitacao=pedido_b,
        )
    )
    session.commit()

    stats = _executar_backfill(session)
    assert stats["tfd_exames_fila"] == 5
    assert stats["lab_solic_mestre"] == 2
    assert stats["lab_fila_psf"] == 1

    padrao_sl = re.compile(r"^SL-\d{4}-(\d{6,8}|[0-9A-F]{8})$")

    exames_a = session.exec(select(ExameFila).where(ExameFila.exame.like("EXAME A %"))).all()
    exames_b = session.exec(select(ExameFila).where(ExameFila.exame.like("EXAME B %"))).all()
    assert len(exames_a) == 3 and len(exames_b) == 2

    codigos_a = {e.numero_pedido for e in exames_a}
    codigos_b = {e.numero_pedido for e in exames_b}
    assert len(codigos_a) == 1, "todos os exames do mesmo pedido devem manter o mesmo código"
    assert len(codigos_b) == 1
    novo_a = codigos_a.pop()
    novo_b = codigos_b.pop()
    assert padrao_sl.match(novo_a) and padrao_sl.match(novo_b)
    assert novo_a != novo_b

    oficial_row = session.exec(select(ExameFila).where(ExameFila.exame == "EXAME OFICIAL")).one()
    assert oficial_row.numero_pedido == oficial

    mestre = session.exec(select(SolicitacaoMestre)).all()
    assert len(mestre) == 2
    assert all(padrao_sl.match(m.codigo_solicitacao) for m in mestre)
    fila = session.exec(select(FilaPsf)).all()
    assert len(fila) == 1
    assert padrao_sl.match(fila[0].codigo_solicitacao)

    # O mesmo PED- antigo vira o mesmo SL- em todas as tabelas (referências
    # entre lab_fila_psf e lab_solic_mestre preservadas).
    assert {m.codigo_solicitacao for m in mestre} == {novo_a, novo_b}
    assert fila[0].codigo_solicitacao == novo_b

    # Nenhum código novo colide entre si (nem com o código oficial já existente).
    gerados = {novo_a, novo_b}
    assert len(gerados) == 2
    assert oficial not in gerados

    # Nenhum PED- remanescente em qualquer tabela.
    assert session.exec(
        select(ExameFila).where(ExameFila.numero_pedido.like("PED-%"))
    ).all() == []
    assert session.exec(
        select(SolicitacaoMestre).where(SolicitacaoMestre.codigo_solicitacao.like("PED-%"))
    ).all() == []
    assert session.exec(
        select(FilaPsf).where(FilaPsf.codigo_solicitacao.like("PED-%"))
    ).all() == []

    # Idempotência: a segunda execução não encontra nada para migrar.
    stats2 = _executar_backfill(session)
    assert sum(stats2.values()) == 0
