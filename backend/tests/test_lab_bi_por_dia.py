"""Testes da auditoria de gastos por cidadão separada por dia.

Os laudos voltam do laboratório em lotes diários; a tela precisa permitir
conferir os cidadãos de um dia específico e ver os totais por dia.
"""

from datetime import date

import pytest
from sqlmodel import Session, SQLModel, create_engine

from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import ItemSolic, Laboratorio, SolicitacaoMestre
from app.models.tfd import Paciente
from app.services.lab_bi_service import (
    listar_gastos_por_dia,
    listar_ranking_gastos_pacientes,
)


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        lab = Laboratorio(id=1, nome="Pro Análise", ativo=True)
        p1 = Paciente(id=1, nome="Ana Souza", cpf="11122233344", cns="700000000000001")
        p2 = Paciente(id=2, nome="Bruno Lima", cpf="55566677788", cns="700000000000002")
        proc = SigtapProcedimento(
            id=1, codigo="0202010473", descricao="HEMOGRAMA COMPLETO", valor_sa=4.11
        )
        db.add_all([lab, p1, p2, proc])
        db.commit()

        def pedido(pac_id: int, dia: date, valor: float) -> None:
            m = SolicitacaoMestre(
                paciente_id=pac_id,
                data_agendada=dia,
                laboratorio_id=1,
                status="realizado",
            )
            db.add(m)
            db.commit()
            db.refresh(m)
            db.add(
                ItemSolic(
                    solicitacao_id=m.id,
                    sigtap_id=1,
                    quantidade=1,
                    valor_unitario_aplicado=valor,
                )
            )
            db.commit()

        # Ana: dois exames em 20/12 (dois pedidos) e um em 21/12.
        pedido(1, date(2026, 12, 20), 10.0)
        pedido(1, date(2026, 12, 20), 5.0)
        pedido(1, date(2026, 12, 21), 7.0)
        # Bruno: um exame em 20/12.
        pedido(2, date(2026, 12, 20), 3.0)

        yield db


def test_ranking_sem_filtro_agrega_todos_os_dias(session):
    ranking = listar_ranking_gastos_pacientes(session)
    por_nome = {r.paciente_nome: r for r in ranking}
    assert por_nome["Ana Souza"].qtd_exames == 3
    assert por_nome["Ana Souza"].total_gasto == pytest.approx(22.0)
    assert por_nome["Bruno Lima"].qtd_exames == 1
    assert por_nome["Bruno Lima"].total_gasto == pytest.approx(3.0)


def test_ranking_filtrado_por_dia_separa_os_cidadaos_do_lote(session):
    ranking = listar_ranking_gastos_pacientes(session, data=date(2026, 12, 20))
    por_nome = {r.paciente_nome: r for r in ranking}
    assert set(por_nome) == {"Ana Souza", "Bruno Lima"}
    assert por_nome["Ana Souza"].qtd_exames == 2
    assert por_nome["Ana Souza"].total_gasto == pytest.approx(15.0)
    assert por_nome["Bruno Lima"].qtd_exames == 1
    assert por_nome["Bruno Lima"].total_gasto == pytest.approx(3.0)

    # No dia 21 só a Ana aparece.
    ranking_21 = listar_ranking_gastos_pacientes(session, data=date(2026, 12, 21))
    assert [r.paciente_nome for r in ranking_21] == ["Ana Souza"]
    assert ranking_21[0].total_gasto == pytest.approx(7.0)


def test_gastos_por_dia_lista_os_lotes_do_mais_recente_para_o_antigo(session):
    dias = listar_gastos_por_dia(session)
    assert [d.data for d in dias] == [date(2026, 12, 21), date(2026, 12, 20)]

    dia_20 = dias[1]
    assert dia_20.qtd_exames == 3
    assert dia_20.qtd_pacientes == 2
    assert dia_20.total_gasto == pytest.approx(18.0)

    dia_21 = dias[0]
    assert dia_21.qtd_exames == 1
    assert dia_21.qtd_pacientes == 1
    assert dia_21.total_gasto == pytest.approx(7.0)


def test_gastos_por_dia_filtra_pelo_paciente_buscado(session):
    dias = listar_gastos_por_dia(session, q="Bruno")
    assert len(dias) == 1
    assert dias[0].data == date(2026, 12, 20)
    assert dias[0].qtd_exames == 1
    assert dias[0].qtd_pacientes == 1


def test_ranking_da_competencia_ignora_dias_de_outros_meses(session):
    """A tela mostra só a competência escolhida, mesmo sem dia selecionado."""
    mestre = SolicitacaoMestre(
        paciente_id=1,
        data_agendada=date(2026, 11, 10),
        laboratorio_id=1,
        status="realizado",
    )
    session.add(mestre)
    session.commit()
    session.refresh(mestre)
    session.add(
        ItemSolic(
            solicitacao_id=mestre.id,
            sigtap_id=1,
            quantidade=1,
            valor_unitario_aplicado=100.0,
        )
    )
    session.commit()

    dezembro = listar_ranking_gastos_pacientes(session, competencia="2026-12")
    por_nome = {r.paciente_nome: r for r in dezembro}
    assert por_nome["Ana Souza"].total_gasto == pytest.approx(22.0)
    assert por_nome["Ana Souza"].qtd_exames == 3

    novembro = listar_ranking_gastos_pacientes(session, competencia="2026-11")
    assert [r.paciente_nome for r in novembro] == ["Ana Souza"]
    assert novembro[0].total_gasto == pytest.approx(100.0)

    # Sem competência (histórico completo) os dois meses entram.
    tudo = listar_ranking_gastos_pacientes(session)
    assert {r.paciente_nome: r.total_gasto for r in tudo}["Ana Souza"] == pytest.approx(122.0)


def test_gastos_por_dia_respeita_a_competencia(session):
    mestre = SolicitacaoMestre(
        paciente_id=1,
        data_agendada=date(2026, 11, 10),
        laboratorio_id=1,
        status="realizado",
    )
    session.add(mestre)
    session.commit()
    session.refresh(mestre)
    session.add(
        ItemSolic(
            solicitacao_id=mestre.id,
            sigtap_id=1,
            quantidade=1,
            valor_unitario_aplicado=100.0,
        )
    )
    session.commit()

    dias_dez = listar_gastos_por_dia(session, competencia="2026-12")
    assert [d.data for d in dias_dez] == [date(2026, 12, 21), date(2026, 12, 20)]

    dias_nov = listar_gastos_por_dia(session, competencia="2026-11")
    assert [d.data for d in dias_nov] == [date(2026, 11, 10)]


def test_ranking_filtra_pelo_laboratorio_selecionado(session):
    """O prestador escolhido no topo da tela restringe o ranking e os valores."""
    from app.services.lab_bi_service import contar_ranking_gastos_pacientes

    session.add(Laboratorio(id=2, nome="Laboratório Central", ativo=True))
    mestre = SolicitacaoMestre(
        paciente_id=2,
        data_agendada=date(2026, 12, 22),
        laboratorio_id=2,
        status="realizado",
    )
    session.add(mestre)
    session.commit()
    session.refresh(mestre)
    session.add(
        ItemSolic(
            solicitacao_id=mestre.id,
            sigtap_id=1,
            quantidade=1,
            valor_unitario_aplicado=9.0,
        )
    )
    session.commit()

    # Sem filtro, o Bruno soma os exames dos dois laboratórios.
    bruno = {r.paciente_nome: r for r in listar_ranking_gastos_pacientes(session)}["Bruno Lima"]
    assert bruno.total_gasto == pytest.approx(12.0)
    assert bruno.qtd_exames == 2

    # Só o laboratório 2: aparece apenas o exame feito lá.
    lab2 = listar_ranking_gastos_pacientes(session, laboratorio_id=2)
    assert [r.paciente_nome for r in lab2] == ["Bruno Lima"]
    assert lab2[0].total_gasto == pytest.approx(9.0)
    assert lab2[0].qtd_exames == 1

    # Só o laboratório 1: volta ao valor original e não inclui o de 9,00.
    lab1 = listar_ranking_gastos_pacientes(session, laboratorio_id=1)
    assert {r.paciente_nome: r.total_gasto for r in lab1}["Bruno Lima"] == pytest.approx(3.0)
    assert contar_ranking_gastos_pacientes(session) == 2
    assert contar_ranking_gastos_pacientes(session, laboratorio_id=2) == 1
    assert contar_ranking_gastos_pacientes(session, laboratorio_id=1) == 2


def test_ranking_paginado_devolve_todos_os_cidadaos_em_paginas(session):
    """Antes a tela cortava em 200; agora o total e as páginas vêm do servidor."""
    from app.services.lab_bi_service import contar_ranking_gastos_pacientes

    total = contar_ranking_gastos_pacientes(session)
    assert total == 2

    pagina1 = listar_ranking_gastos_pacientes(session, limit=1, offset=0)
    pagina2 = listar_ranking_gastos_pacientes(session, limit=1, offset=1)

    assert len(pagina1) == 1
    assert len(pagina2) == 1
    assert pagina1[0].paciente_nome != pagina2[0].paciente_nome
    # Ranking por valor: Ana (22,00) antes de Bruno (3,00).
    assert [pagina1[0].paciente_nome, pagina2[0].paciente_nome] == ["Ana Souza", "Bruno Lima"]
