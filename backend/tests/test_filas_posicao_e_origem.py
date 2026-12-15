"""Regressão das filas: posição global independente da tela, agrupamento por
serviço (consultas por especialidade; exames por tipo + procedimento) e
número da solicitação de origem (Vivver)."""

from datetime import date, datetime

import pytest
from sqlmodel import Session, SQLModel, create_engine


@pytest.fixture
def session():
    # Registra todas as tabelas antes do create_all (modelos importados tardiamente).
    import app.models.cadastros_saude  # noqa: F401
    import app.models.tfd  # noqa: F401

    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _pac(session, nome="Paciente Teste", cpf="11122233396", **kw):
    from app.models.tfd import Paciente

    p = Paciente(nome=nome, cpf=cpf, ativo=True, **kw)
    session.add(p)
    session.commit()
    session.refresh(p)
    return p


def _exame(session, pac, **kw):
    from app.models.tfd import ExameFila

    base = dict(
        paciente_id=pac.id,
        exame="0205020046 - ULTRASSONOGRAFIA DE ABDOMEN TOTAL",
        especialidade="Radiologia",
        nome_especialidade="Médico em radiologia e diagnóstico por imagem",
        tipo_fila="ULTRASSONOGRAFIA",
        codigo_procedimento="0205020046",
        status="aguardando",
        ativo=True,
        prioridade="rotina",
        data_pedido=date(2025, 1, 1),
    )
    base.update(kw)
    e = ExameFila(**base)
    session.add(e)
    session.commit()
    session.refresh(e)
    return e


def test_posicao_geral_consulta_por_especialidade(session):
    from app.api.v1.tfd import _calcular_duplo_rank

    pac = _pac(session)
    cardio1 = _exame(
        session, pac,
        exame="0301010072 - CONSULTA MEDICA EM ATENÇÃO ESPECIALIZADA",
        tipo_fila="CONSULTAS ESPECIALIZADAS", codigo_procedimento="0301010072",
        codigo_especialidade="225120", nome_especialidade="Médico Cardiologista",
        especialidade="Cardiologia", data_pedido=date(2025, 1, 1),
    )
    cardio2 = _exame(
        session, pac,
        exame="0301010072 - CONSULTA MEDICA EM ATENÇÃO ESPECIALIZADA",
        tipo_fila="CONSULTAS ESPECIALIZADAS", codigo_procedimento="0301010072",
        codigo_especialidade="225120", nome_especialidade="Médico Cardiologista",
        especialidade="Cardiologia", data_pedido=date(2025, 2, 1),
    )
    neuro1 = _exame(
        session, pac,
        exame="0301010072 - CONSULTA MEDICA EM ATENÇÃO ESPECIALIZADA",
        tipo_fila="CONSULTAS ESPECIALIZADAS", codigo_procedimento="0301010072",
        codigo_especialidade="225112", nome_especialidade="Médico Neurologista",
        especialidade="Neurologia", data_pedido=date(2025, 1, 15),
    )
    # Procedimento local distinto na mesma especialidade (cardio): a fila
    # específica separa; a geral por especialidade continua a mesma.
    cardio_local = _exame(
        session, pac,
        exame="9999990002 - CONSULTA CARDIOLOGICA LOCAL",
        tipo_fila="CONSULTAS ESPECIALIZADAS", codigo_procedimento="9999990002",
        codigo_especialidade="225120", nome_especialidade="Médico Cardiologista",
        especialidade="Cardiologia", data_pedido=date(2025, 3, 1),
    )

    rank_tipo, rank_esp = _calcular_duplo_rank(session)
    # Geral por especialidade (não o total de todas as consultas misturadas).
    assert rank_tipo[cardio1.id] == (1, 3, "Médico Cardiologista")
    assert rank_tipo[cardio2.id][:2] == (2, 3)
    assert rank_tipo[cardio_local.id][:2] == (3, 3)
    assert rank_tipo[neuro1.id][:2] == (1, 1)
    # Específica: especialidade + procedimento marcado.
    assert rank_esp[cardio1.id][:2] == (1, 2)
    assert rank_esp[cardio2.id][:2] == (2, 2)
    assert rank_esp[cardio_local.id][:2] == (1, 1)
    assert rank_esp[neuro1.id][:2] == (1, 1)


def test_posicao_exame_geral_por_tipo_especifica_por_procedimento(session):
    from app.api.v1.tfd import _calcular_duplo_rank

    pac = _pac(session)
    abd1 = _exame(session, pac, data_pedido=date(2025, 1, 1))
    abd2 = _exame(session, pac, data_pedido=date(2025, 2, 1))
    trans = _exame(
        session, pac,
        exame="0205020186 - ULTRASSONOGRAFIA TRANSVAGINAL",
        codigo_procedimento="0205020186", data_pedido=date(2025, 1, 15),
    )

    rank_tipo, rank_esp = _calcular_duplo_rank(session)
    # Geral = tipo de serviço (como no Vivver): uma fila US só.
    assert rank_tipo[abd1.id][:2] == (1, 3)
    assert rank_tipo[trans.id][:2] == (2, 3)
    assert rank_tipo[abd2.id][:2] == (3, 3)
    # Específica = procedimento marcado.
    assert rank_esp[abd1.id][:2] == (1, 2)
    assert rank_esp[abd2.id][:2] == (2, 2)
    assert rank_esp[trans.id][:2] == (1, 1)


def test_com_posicao_nao_usa_pagina_nem_filtro(session):
    """Bug: a posição geral era offset+idx da página/filtro exibidos."""
    from app.api.v1.tfd import _com_posicao

    pac = _pac(session)
    itens = [_exame(session, pac, data_pedido=date(2025, 1, d)) for d in range(1, 6)]

    filtrado = _com_posicao(
        session, [itens[4]], filtro_tipo="ULTRASSONOGRAFIA",
        offset_base=4, total_filtrado=5,
    )[0]
    assert filtrado.posicao_tipo == 5
    assert filtrado.total_tipo == 5

    por_proc = _com_posicao(
        session, [itens[2]], filtro_proc="ABDOMEN TOTAL",
        offset_base=0, total_filtrado=1,
    )[0]
    assert por_proc.posicao_especialidade == 3
    assert por_proc.total_especialidade == 5
    assert por_proc.posicao_tipo == 3


def test_ordenacao_usa_data_pedido_e_numero_origem(session):
    from app.api.v1.tfd import _ordenar_fila

    pac = _pac(session)
    antigo_importado_depois = _exame(
        session, pac, data_pedido=date(2025, 1, 10),
        codigo_solicitacao_origem="90000", created_at=datetime(2026, 12, 1, 10, 0, 0),
    )
    mesmo_dia_origem_menor = _exame(
        session, pac, data_pedido=date(2025, 1, 10),
        codigo_solicitacao_origem="10000", created_at=datetime(2026, 11, 20, 10, 0, 0),
    )
    recente = _exame(
        session, pac, data_pedido=date(2026, 6, 1),
        created_at=datetime(2026, 6, 1, 9, 0, 0),
    )

    ordem = _ordenar_fila([recente, antigo_importado_depois, mesmo_dia_origem_menor], "cronologica")
    assert [e.id for e in ordem] == [mesmo_dia_origem_menor.id, antigo_importado_depois.id, recente.id]
    ordem_prio = _ordenar_fila([antigo_importado_depois, mesmo_dia_origem_menor])
    assert [e.id for e in ordem_prio] == [mesmo_dia_origem_menor.id, antigo_importado_depois.id]


def test_data_inclusao_importado_usa_data_pedido(session):
    from app.api.v1.tfd import _data_inclusao_iso

    pac = _pac(session)
    importado = _exame(
        session, pac, data_pedido=date(2026, 6, 29), criado_por="",
        codigo_solicitacao_origem="88186", created_at=datetime(2026, 11, 19, 8, 0, 0),
    )
    assert _data_inclusao_iso(importado) == "29/06/2026 00:00"

    nativo = _exame(
        session, pac, data_pedido=date(2025, 1, 1), criado_por="Operadora Exemplo",
        created_at=datetime(2026, 1, 2, 10, 30, 0),
    )
    assert _data_inclusao_iso(nativo) == "02/01/2026 10:30"


def test_importacao_normalizar_linha_mapeia_origem_e_tipo(session):
    from app.services.importacao_filas import normalizar_linha

    out = normalizar_linha({
        "codigo_solicitacao": "88186",
        "servico_tipo_id": "31",
        "nome_paciente": "Fulana",
    })
    assert out["codigo_solicitacao_origem"] == "88186"
    assert out["servico_tipo_id"] == "31"


def test_reconciliar_filas_vivver(session):
    from app.models.tfd import ProcedimentoCatalogo, TipoFila
    from scripts.reconciliar_filas_vivver import reconciliar

    session.add(TipoFila(codigo="31", nome="ULTRASSONOGRAFIA", tipo_fila="REGULACAO_GERAL", ativo=True))
    session.add(ProcedimentoCatalogo(
        codigo="0205020046", nome="ULTRASSONOGRAFIA DE ABDOMEN TOTAL",
        tipo_fila="ULTRASSONOGRAFIA", codigo_especialidade="225320",
        nome_especialidade="Médico em radiologia e diagnóstico por imagem", ativo=True,
    ))
    session.commit()

    pac = _pac(session, nome="Paciente Exemplo da Silva", cpf="11122233396")
    pac2 = _pac(session, nome="Outra Pessoa", cpf="44455566677")
    pac_teste = _pac(session, nome="Testes", cpf="", eh_teste=True)

    alvo = _exame(
        session, pac,
        exame="0205020046 - ULTRASSONOGRAFIA DE ABDOMEN TOTAL",
        especialidade="ULTRASSONOGRAFIA", nome_especialidade="",
        tipo_fila="ultrassonografia", fila_id=None, codigo_especialidade="",
        data_pedido=date(2026, 6, 29), numero_pedido="SL-111111", codigo_curto="SL-111111",
    )
    outro_numero_dup = _exame(
        session, pac2, data_pedido=date(2026, 7, 1),
        numero_pedido="SL-111111", codigo_curto="SL-111111",
    )
    dup1 = _exame(session, pac, data_pedido=date(2026, 1, 10))
    dup2 = _exame(session, pac, data_pedido=date(2026, 1, 10))
    do_teste = _exame(session, pac_teste, data_pedido=date(2026, 1, 5))

    mapa_cpf = {("11122233396", "0205020046", "2026-06-29"): "88186"}
    stats = reconciliar(session, mapa_cpf, {})
    session.flush()

    assert alvo.codigo_solicitacao_origem == "88186"
    assert alvo.fila_id is not None
    assert alvo.tipo_fila == "ULTRASSONOGRAFIA"
    assert alvo.codigo_especialidade == "225320"
    assert alvo.especialidade == "Médico em radiologia e diagnóstico por imagem"
    assert stats["origem_preenchida"] >= 1
    assert stats["teste_desativado"] == 1
    assert not do_teste.ativo and do_teste.motivo_remocao == "lançamento de teste"
    assert stats["duplicado_desativado"] == 1
    assert dup1.ativo and not dup2.ativo
    assert outro_numero_dup.numero_pedido != "SL-111111"
    assert alvo.numero_pedido == "SL-111111"

    # Idempotência: segunda passagem não preenche/regenera/desativa de novo.
    stats2 = reconciliar(session, mapa_cpf, {})
    session.flush()
    assert stats2.get("origem_preenchida", 0) == 0
    assert stats2.get("numero_pedido_regenerado", 0) == 0
    assert stats2.get("teste_desativado", 0) == 0
    assert stats2.get("duplicado_desativado", 0) == 0
