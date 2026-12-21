"""Regressão das filas: posição global independente da tela, agrupamento por
serviço (consultas por especialidade; exames por tipo + procedimento) e
número da solicitação de origem (Vivver)."""

from datetime import date, datetime

import pytest
from sqlmodel import Session, SQLModel, create_engine, select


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


def test_carregar_fila_csv_e_reconciliar_restaura_ausentes_por_especialidade(session, tmp_path):
    """Pedidos FIE que colidiram na chave antiga (sem especialidade) precisam
    ser restaurados, sem trocar a origem de pedidos de outra especialidade,
    sem duplicar equivalentes e sem reativar pacientes inelegíveis."""
    from app.models.cadastros_saude import UnidadeSaude
    from app.models.tfd import ExameFila, TipoFila
    from scripts.reconciliar_filas_vivver import carregar_vivver, reconciliar

    fila = TipoFila(codigo="6", nome="CONSULTAS ESPECIALIZADAS", tipo_fila="REGULACAO_GERAL", ativo=True)
    unidade = UnidadeSaude(nome="ESF DONA MARIA DA CONCEICAO BARBOSA GUAPE", cnes="2147009")
    session.add(fila)
    session.add(unidade)
    session.commit()
    session.refresh(fila)
    session.refresh(unidade)

    luzia = _pac(session, nome="Luzia Gonçalves Silva", cpf="07145396602", cns="706901119822535")
    bernadete = _pac(session, nome="Bernadete França Correa", cpf="09612477620", cns="704500365322612")
    inativa = _pac(
        session, nome="Paciente Mudou de Municipio", cpf="55566677788",
        situacao_cadastral="mudanca_municipio",
    )

    cardio = _exame(
        session, luzia,
        exame="0301010072 - CONSULTA MEDICA EM ATENÇÃO ESPECIALIZADA",
        especialidade="Médico cardiologista", nome_especialidade="Médico cardiologista",
        tipo_fila="CONSULTAS ESPECIALIZADAS", fila_id=None,
        codigo_procedimento="0301010072", codigo_especialidade="225120",
        data_pedido=date(2025, 7, 15), codigo_solicitacao_origem="",
    )

    csv_path = tmp_path / "filas_espera_saude_guape.csv"
    csv_path.write_text(
        "codigo_pedido;nome_paciente;cpf_paciente;numero_cartao;codigo_procedimento;"
        "nome_procedimento;servico_tipo_nome;codigo_especialidade_executante;"
        "nome_especialidade_executante;data_hora_solicitacao;prioridade;status;unidade;"
        "observacao;justificativa\n"
        "53328;Luzia Gonçalves Silva;07145396602;706901119822535;0301010072;"
        "CONSULTA MEDICA EM ATENÇÃO ESPECIALIZADA;CONSULTAS ESPECIALIZADAS;225120;"
        "Médico cardiologista;15/07/2025 14:20;rotina;aguardando;"
        "ESF DONA MARIA DA CONCEICAO BARBOSA GUAPE;Pedido Vivver #53328;"
        "Avaliação cardiológica\n"
        "53329;Luzia Gonçalves Silva;07145396602;706901119822535;0301010072;"
        "CONSULTA MEDICA EM ATENÇÃO ESPECIALIZADA;CONSULTAS ESPECIALIZADAS;225270;"
        "Médico ortopedista e traumatologista;15/07/2025 14:23;rotina;aguardando;"
        "ESF DONA MARIA DA CONCEICAO BARBOSA GUAPE;Pedido Vivver #53329;"
        "Paciente com dorsalgia crônica\n"
        "47276;Bernadete França Correa;09612477620;704500365322612;0301010072;"
        "CONSULTA MEDICA EM ATENÇÃO ESPECIALIZADA;CONSULTAS ESPECIALIZADAS;225270;"
        "Médico ortopedista e traumatologista;30/04/2025 14:55;urgente;aguardando;"
        "ESF DONA MARIA DA CONCEICAO BARBOSA GUAPE;Pedido Vivver #47276;"
        "Avaliação ortopédica\n"
        "47277;Bernadete França Correa;09612477620;704500365322612;0301010072;"
        "CONSULTA MEDICA EM ATENÇÃO ESPECIALIZADA;CONSULTAS ESPECIALIZADAS;225270;"
        "Médico ortopedista e traumatologista;30/04/2025 15:00;rotina;aguardando;"
        "ESF DONA MARIA DA CONCEICAO BARBOSA GUAPE;Pedido duplicado;;\n"
        "90001;Paciente Mudou de Municipio;55566677788;;0301010072;"
        "CONSULTA MEDICA EM ATENÇÃO ESPECIALIZADA;CONSULTAS ESPECIALIZADAS;225270;"
        "Médico ortopedista e traumatologista;01/02/2025 08:00;rotina;aguardando;"
        "ESF DONA MARIA DA CONCEICAO BARBOSA GUAPE;Pedido de paciente inativa;;\n",
        encoding="utf-8-sig",
    )

    mapa_cpf, mapa_nome, pedidos, info = carregar_vivver(str(tmp_path), fila_csv=str(csv_path))
    assert info["pedidos_fila_lidos"] == 5
    assert mapa_cpf[("07145396602", "0301010072", "2025-07-15", "CBO", "225120")] == "53328"
    assert mapa_cpf[("07145396602", "0301010072", "2025-07-15", "CBO", "225270")] == "53329"
    assert mapa_cpf[("09612477620", "0301010072", "2025-04-30", "CBO", "225270")] == "47276"

    stats = reconciliar(session, mapa_cpf, mapa_nome, pedidos)
    session.flush()

    # Origem preenchida com a especialidade certa (cardiologia, não ortopedia).
    assert cardio.codigo_solicitacao_origem == "53328"

    luzia_orto = session.exec(
        select(ExameFila).where(
            ExameFila.paciente_id == luzia.id,
            ExameFila.codigo_solicitacao_origem == "53329",
        )
    ).one()
    assert luzia_orto.ativo and luzia_orto.status == "aguardando"
    assert luzia_orto.codigo_especialidade == "225270"
    assert luzia_orto.nome_especialidade == "Médico ortopedista e traumatologista"
    assert luzia_orto.especialidade == "Médico ortopedista e traumatologista"
    assert luzia_orto.fila_id == fila.id
    assert luzia_orto.unidade_saude_id == unidade.id
    assert luzia_orto.unidade_cnes == "2147009"
    assert luzia_orto.data_pedido == date(2025, 7, 15)
    assert "Pedido Vivver #53329" in luzia_orto.observacoes
    assert "dorsalgia" in luzia_orto.observacoes

    bernadete_orto = session.exec(
        select(ExameFila).where(
            ExameFila.paciente_id == bernadete.id,
            ExameFila.codigo_solicitacao_origem == "47276",
        )
    ).one()
    assert bernadete_orto.prioridade == "urgente"
    assert stats["ausente_restaurado"] == 2
    assert stats["ausente_equivalente_existente"] == 1
    assert stats["ausente_paciente_inelegivel"] == 1
    assert session.exec(
        select(ExameFila).where(ExameFila.paciente_id == inativa.id)
    ).all() == []

    total_antes = len(session.exec(select(ExameFila)).all())
    stats2 = reconciliar(session, mapa_cpf, mapa_nome, pedidos)
    session.flush()
    assert stats2.get("ausente_restaurado", 0) == 0
    assert len(session.exec(select(ExameFila)).all()) == total_antes


def test_reconciliar_preenche_nome_especialidade_vazio(session):
    from app.models.tfd import ExameFila
    from scripts.reconciliar_filas_vivver import reconciliar

    pac = _pac(session, nome="Rosilene Patricia Dutra", cpf="11217819690", cns="709800006552391")
    rosi = _exame(
        session, pac,
        exame="0301010072 - CONSULTA MEDICA EM ATENÇÃO ESPECIALIZADA",
        especialidade="Médico ortopedista e traumatologista",
        nome_especialidade="", tipo_fila="CONSULTAS ESPECIALIZADAS",
        codigo_procedimento="0301010072", codigo_especialidade="225270",
        data_pedido=date(2026, 11, 27), codigo_solicitacao_origem="",
    )

    stats = reconciliar(session, {}, {})
    session.flush()
    assert rosi.nome_especialidade == "Médico ortopedista e traumatologista"
    assert stats["nome_especialidade_preenchido"] == 1
    # Idempotente: já preenchido não altera de novo.
    stats2 = reconciliar(session, {}, {})
    assert stats2.get("nome_especialidade_preenchido", 0) == 0
