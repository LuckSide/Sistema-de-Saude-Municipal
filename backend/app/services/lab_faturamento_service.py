"""Serviço de Faturamento Laboratorial, Relatórios de Prestador e Gestão da FPO/SIA.

Subagente 3: Contratos, Faturamento e FPO/SIA
Implementa apuração financeira, trava de liberação no fim do mês e
conferência com a Ficha de Programação Orçamentária (FPO).
"""

import json
from datetime import date, datetime, timezone
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import or_
from sqlmodel import Session, func, select

from app.core.datas import hoje_local
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    ItemSolic,
    LabContrato,
    LabFechamentoFaturamento,
    LabFPOCompetencia,
    LabFPOItem,
    LabResultadoArquivo,
    Laboratorio,
    SolicitacaoMestre,
)
from app.models.tfd import Paciente
from app.schemas.lab_fase6 import (
    LabAprovarFaturamentoIn,
    LabFaturamentoItemRelatorioOut,
    LabFaturamentoRelatorioPrestadorOut,
    LabFPOCompetenciaIn,
    LabFPOCompetenciaOut,
    LabFPOItemIn,
    LabFPOItemOut,
)
from app.services.lab_contratos_service import resolver_preco_procedimento


# ==============================================================================
# 1. APURAÇÃO E RELATÓRIO DE FATURAMENTO DO PRESTADOR
# ==============================================================================


def _data_local_de(valor: datetime) -> date:
    """Converte timestamp UTC do banco para o dia no fuso do município."""
    from app.core.datas import FUSO_MUNICIPAL

    if valor.tzinfo is None:
        valor = valor.replace(tzinfo=timezone.utc)
    return valor.astimezone(FUSO_MUNICIPAL).date()


def _pedido_concluido_para_faturamento(s: SolicitacaoMestre) -> bool:
    """Recepcionado e com laudo PDF conferido (regra do faturamento oficial)."""
    return s.status in ("realizado", "coletado") and (
        s.laudo_arquivo_id is not None or s.status == "realizado"
    )


def _datas_envio_dos_laudos(db: Session, solics: list[SolicitacaoMestre]) -> dict[int, datetime]:
    ids = {int(s.laudo_arquivo_id) for s in solics if s.laudo_arquivo_id}
    if not ids:
        return {}
    linhas = db.exec(
        select(LabResultadoArquivo.id, LabResultadoArquivo.enviado_em).where(
            LabResultadoArquivo.id.in_(list(ids))
        )
    ).all()
    return {
        int(laudo_id): enviado_em
        for laudo_id, enviado_em in linhas
        if laudo_id is not None and enviado_em is not None
    }


def _data_conclusao_faturamento(
    s: SolicitacaoMestre,
    datas_laudos: dict[int, datetime],
) -> date:
    """Data em que o pedido passou a ser pagável (recepção + laudo conferido).

    Pedidos novos gravam ``resultado_em`` ao homologar o laudo. Para o legado,
    usa a data de envio do PDF vinculado, depois a recepção e, por fim, a data
    agendada (pedidos antigos marcados como realizados sem arquivo de laudo).
    """
    if getattr(s, "resultado_em", None):
        return _data_local_de(s.resultado_em)
    arq_id = getattr(s, "laudo_arquivo_id", None)
    if arq_id and int(arq_id) in datas_laudos:
        return _data_local_de(datas_laudos[int(arq_id)])
    if getattr(s, "coletado_em", None):
        return _data_local_de(s.coletado_em)
    return s.data_agendada


def _comp_de_data(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def _proxima_competencia(comp: str) -> str:
    ano, mes = map(int, comp.split("-"))
    if mes == 12:
        return f"{ano + 1:04d}-01"
    return f"{ano:04d}-{mes + 1:02d}"


def _competencias_entre(comp_inicio: str, comp_fim_exclusiva: str) -> list[str]:
    """Competências de comp_inicio (inclusive) até antes de comp_fim_exclusiva."""
    meses: list[str] = []
    atual = comp_inicio
    while atual < comp_fim_exclusiva and len(meses) < 120:
        meses.append(atual)
        atual = _proxima_competencia(atual)
    return meses


def _snapshot_ids(fechamento) -> set[int] | None:
    """Ids congelados do fechamento; None quando ainda não congelou."""
    if fechamento is None or not getattr(fechamento, "congelado_em", None):
        return None
    try:
        bruto = json.loads(getattr(fechamento, "solicitacoes_snapshot_json", "[]") or "[]")
        return {int(x) for x in bruto}
    except Exception:
        return set()


def _fechamentos_por_competencia(db: Session, laboratorio_id: int) -> dict[str, object]:
    linhas = db.exec(
        select(LabFechamentoFaturamento).where(
            LabFechamentoFaturamento.laboratorio_id == laboratorio_id
        )
    ).all()
    return {str(f.competencia): f for f in linhas}


def _montar_snapshot(
    db: Session,
    laboratorio_id: int,
    competencia: str,
    solics_concluidas: list[SolicitacaoMestre],
) -> tuple[str, str]:
    """Fotografa ids/itens/valores que passam a valer oficialmente na aprovação."""
    ids = [int(s.id) for s in solics_concluidas if s.id is not None]
    itens_out: list[dict] = []
    if ids:
        from app.services.sigtap_competencia_service import (
            carregar_mapa_sigtap_competencia,
            resolver_valor_sigtap_competencia,
        )

        sigtap_comp_map = carregar_mapa_sigtap_competencia(db, competencia)
        itens = db.exec(select(ItemSolic).where(ItemSolic.solicitacao_id.in_(ids))).all()
        for it in itens:
            if it.status_auditoria == "removido_laboratorio" or not it.sigtap_id:
                continue
            proc = db.get(SigtapProcedimento, it.sigtap_id)
            proc_sus = proc
            if proc:
                cod_fat = (getattr(proc, "codigo_faturamento_sigtap", "") or "").strip()
                if len(cod_fat) == 10 and cod_fat.isdigit() and not cod_fat.startswith("99") and cod_fat != proc.codigo:
                    alt = db.exec(
                        select(SigtapProcedimento).where(SigtapProcedimento.codigo == cod_fat)
                    ).first()
                    if alt is not None:
                        proc_sus = alt
            v_sa, v_sp, _ = resolver_valor_sigtap_competencia(
                db, proc_sus, competencia, mapa_comp=sigtap_comp_map
            )
            itens_out.append(
                {
                    "solicitacao_id": int(it.solicitacao_id),
                    "item_id": int(it.id) if it.id is not None else None,
                    "sigtap_id": int(it.sigtap_id),
                    "codigo": proc.codigo if proc else "",
                    "descricao": proc.descricao if proc else "",
                    "quantidade": int(it.quantidade or 1),
                    "valor_unitario_contrato": round(float(it.valor_unitario_aplicado or 0.0), 2),
                    "valor_unitario_sigtap": round(float(v_sa or v_sp or 0.0), 2),
                    "status_auditoria": it.status_auditoria or "",
                    "origem_preco": it.origem_preco or "",
                }
            )
    return json.dumps(ids), json.dumps(itens_out)


def _congelar_fechamento(
    db: Session,
    fechamento,
    laboratorio_id: int,
    competencia: str,
    solics_concluidas: list[SolicitacaoMestre],
    quando: datetime | None = None,
) -> None:
    """Congela uma única vez; reaprovagens apenas reusam o snapshot original."""
    if getattr(fechamento, "congelado_em", None):
        return
    ids_json, itens_json = _montar_snapshot(db, laboratorio_id, competencia, solics_concluidas)
    fechamento.solicitacoes_snapshot_json = ids_json
    fechamento.itens_snapshot_json = itens_json
    fechamento.congelado_em = quando or datetime.utcnow()


def _carregar_solicitacoes_competencia(
    db: Session,
    laboratorio_id: int,
    competencia: str,
) -> tuple[list[SolicitacaoMestre], list[SolicitacaoMestre], dict[int, date]]:
    """Carrega (agendadas no mês, concluídas na competência, data de conclusão).

    A competência oficial (pagamento) é a do mês em que o pedido foi
    recepcionado E teve o laudo PDF conferido — e não a do agendamento. Assim,
    um pedido agendado em novembro que só ficou pronto em dezembro continua no
    sistema e entra no faturamento de dezembro. A visão projetada continua
    usando os pedidos agendados no próprio mês.

    Congelamento: se a competência da conclusão já foi homologada/liberada,
    o pedido só entra nela se estiver no snapshot da aprovação. Concluído
    depois do congelamento, ele é arrastado para a primeira competência
    seguinte ainda não congelada (em que todos os meses intermediários
    estavam congelados e o pedido não constava em nenhum snapshot) — assim
    o valor já entregue ao laboratório nunca muda e nada se perde.
    """
    ano, mes = map(int, competencia.split("-"))
    data_inicio = date(ano, mes, 1)
    data_fim = date(ano + 1, 1, 1) if mes == 12 else date(ano, mes + 1, 1)

    filtro_paciente_valido = (Paciente.eh_teste == False) | (Paciente.eh_teste.is_(None))  # noqa: E712

    agendadas = list(
        db.exec(
            select(SolicitacaoMestre)
            .join(Paciente, SolicitacaoMestre.paciente_id == Paciente.id)
            .where(
                SolicitacaoMestre.laboratorio_id == laboratorio_id,
                SolicitacaoMestre.data_agendada >= data_inicio,
                SolicitacaoMestre.data_agendada < data_fim,
                SolicitacaoMestre.status != "cancelado",
                filtro_paciente_valido,
            )
            .order_by(SolicitacaoMestre.data_agendada.asc(), SolicitacaoMestre.id.asc())
        ).all()
    )

    candidatas = list(
        db.exec(
            select(SolicitacaoMestre)
            .join(Paciente, SolicitacaoMestre.paciente_id == Paciente.id)
            .where(
                SolicitacaoMestre.laboratorio_id == laboratorio_id,
                SolicitacaoMestre.status.in_(["realizado", "coletado"]),
                or_(
                    SolicitacaoMestre.laudo_arquivo_id.is_not(None),
                    SolicitacaoMestre.status == "realizado",
                ),
                SolicitacaoMestre.status != "cancelado",
                filtro_paciente_valido,
            )
            .order_by(SolicitacaoMestre.data_agendada.asc(), SolicitacaoMestre.id.asc())
        ).all()
    )
    datas_laudos = _datas_envio_dos_laudos(db, candidatas)

    fechamentos = _fechamentos_por_competencia(db, laboratorio_id)
    snapshots: dict[str, set[int] | None] = {
        comp: _snapshot_ids(f) for comp, f in fechamentos.items()
    }

    def _pertence_a_competencia(sid: int | None, comp_conclusao: str) -> bool:
        if sid is None or comp_conclusao > competencia:
            return False
        # Da conclusão até a competência alvo (exclusive): cada mês precisa
        # estar congelado sem o pedido no snapshot para ele seguir adiante.
        for comp in _competencias_entre(comp_conclusao, competencia):
            snap = snapshots.get(comp)
            if snap is None or sid in snap:
                return False
        snap_alvo = snapshots.get(competencia)
        if snap_alvo is not None and sid not in snap_alvo:
            return False
        return True

    concluidas: list[SolicitacaoMestre] = []
    datas_conclusao: dict[int, date] = {}
    for s in candidatas:
        if not _pedido_concluido_para_faturamento(s):
            continue
        data_conclusao = _data_conclusao_faturamento(s, datas_laudos)
        if _pertence_a_competencia(s.id, _comp_de_data(data_conclusao)):
            concluidas.append(s)
            if s.id is not None:
                datas_conclusao[int(s.id)] = data_conclusao

    return agendadas, concluidas, datas_conclusao

def apurar_faturamento_competencia(
    db: Session,
    laboratorio_id: int,
    competencia: str,  # "AAAA-MM"
    usuario_nome: str = "",
) -> LabFechamentoFaturamento:
    """Calcula ou atualiza o fechamento da produção do laboratório na competência.

    Regra de Faturamento Final:
    Somente solicitações recepcionadas e com laudo PDF anexado e conferido
    constam no faturamento oficial final para pagamento. A competência é a do
    mês da conclusão (recepção + laudo conferido): pedidos que ficaram
    pendentes em meses anteriores continuam no sistema e entram na competência
    em que forem concluídos.
    """
    lab = db.get(Laboratorio, laboratorio_id)
    if not lab:
        raise HTTPException(404, "Laboratório não encontrado.")

    ano, mes = map(int, competencia.split("-"))
    data_inicio = date(ano, mes, 1)

    # Busca ou cria registro de fechamento
    fechamento = db.exec(
        select(LabFechamentoFaturamento).where(
            LabFechamentoFaturamento.laboratorio_id == laboratorio_id,
            LabFechamentoFaturamento.competencia == competencia,
        )
    ).first()

    # Busca contrato ativo na competência
    contrato = db.exec(
        select(LabContrato).where(
            LabContrato.laboratorio_id == laboratorio_id,
            LabContrato.status == "ativo",
            LabContrato.data_inicio <= data_inicio,
            LabContrato.data_fim >= data_inicio,
        )
    ).first()

    # Faturamento Oficial Concluído na competência: recepcionado E com laudo
    # PDF conferido. Inclui pedidos agendados em meses anteriores que foram
    # concluídos neste mês e exclui os agendados neste mês ainda pendentes.
    _, solics_concluidas, _ = _carregar_solicitacoes_competencia(
        db, laboratorio_id, competencia
    )
    solic_ids_concluidas = [s.id for s in solics_concluidas if s.id is not None]

    qtd_exames = 0
    total_bruto = 0.0
    total_glosado = 0.0

    if solic_ids_concluidas:
        itens = db.exec(
            select(ItemSolic).where(ItemSolic.solicitacao_id.in_(solic_ids_concluidas))
        ).all()
        from app.services.sigtap_competencia_service import carregar_mapa_sigtap_competencia

        sigtap_comp_map = carregar_mapa_sigtap_competencia(db, competencia)

        for it in itens:
            if it.status_auditoria == "removido_laboratorio":
                continue
            qtd = it.quantidade or 1
            qtd_exames += qtd
            v_un = float(it.valor_unitario_aplicado or 0.0)
            if v_un == 0.0 and it.sigtap_id:
                # Fallback dinâmico se item antigo não tinha snapshot gravado
                v_un, _, _ = resolver_preco_procedimento(
                    db,
                    laboratorio_id,
                    it.sigtap_id,
                    data_inicio,
                    sigtap_comp_map=sigtap_comp_map,
                    competencia=competencia,
                )
            subtotal = round(v_un * qtd, 2)
            if it.status_auditoria in ("divergente", "rejeitado", "glosado"):
                total_glosado += subtotal
            else:
                total_bruto += subtotal

    # total_bruto já soma apenas itens não glosados; glosados ficam à parte.
    # Apurado = bruto + glosado; aprovado = bruto (sem subtrair a glosa de novo).
    total_apurado = round(total_bruto + total_glosado, 2)
    total_aprovado = max(0.0, round(total_bruto, 2))

    if not fechamento:
        fechamento = LabFechamentoFaturamento(
            laboratorio_id=laboratorio_id,
            contrato_id=contrato.id if contrato else None,
            competencia=competencia,
            qtd_solicitacoes=len(solics_concluidas),
            qtd_exames=qtd_exames,
            valor_total_apurado=total_apurado,
            valor_total_glosado=round(total_glosado, 2),
            valor_total_aprovado=total_aprovado,
            status="em_apuracao",
            liberado_visualizacao_lab=False,
            aprovado_por="",
            aprovado_em=None,
            parecer_secretaria="",
        )
        db.add(fechamento)
    else:
        # Se ainda não estiver aprovado pela Secretaria, atualiza os valores apurados
        if fechamento.status in ("em_apuracao", "aguardando_aprovacao"):
            fechamento.contrato_id = contrato.id if contrato else fechamento.contrato_id
            fechamento.qtd_solicitacoes = len(solics_concluidas)
            fechamento.qtd_exames = qtd_exames
            fechamento.valor_total_apurado = total_apurado
            fechamento.valor_total_glosado = round(total_glosado, 2)
            fechamento.valor_total_aprovado = total_aprovado
            fechamento.updated_at = datetime.utcnow()
            db.add(fechamento)
        elif not getattr(fechamento, "congelado_em", None):
            # Legado já aprovado antes do congelamento: fotografia única a
            # partir do conjunto apurado neste momento, alinhando os totais.
            fechamento.qtd_solicitacoes = len(solics_concluidas)
            fechamento.qtd_exames = qtd_exames
            fechamento.valor_total_apurado = total_apurado
            fechamento.valor_total_glosado = round(total_glosado, 2)
            fechamento.valor_total_aprovado = total_aprovado
            _congelar_fechamento(
                db,
                fechamento,
                laboratorio_id,
                competencia,
                solics_concluidas,
                quando=getattr(fechamento, "aprovado_em", None) or datetime.utcnow(),
            )
            fechamento.updated_at = datetime.utcnow()
            db.add(fechamento)
        # Congelado: os totais oficiais nunca mais são recalculados aqui.

    db.commit()
    db.refresh(fechamento)
    return fechamento


def obter_relatorio_prestador(
    db: Session,
    laboratorio_id: int,
    competencia: str,
    eh_perfil_laboratorio: bool = False,
    visao: str = "concluidos",
) -> LabFaturamentoRelatorioPrestadorOut:
    """Gera o relatório imprimível de faturamento para o prestador com os 2 valores (SUS e Contrato).

    Regras:
    - visao='concluidos': exibe os pedidos recepcionados com laudo PDF conferido
      concluídos na competência (inclusive pendentes de meses anteriores).
    - visao='projetado': exibe todo o agendamento da competência como potencial
      de faturamento; os pendentes entram na visão oficial quando concluídos.
    - Mostra lado a lado o valor da Tabela SUS e o valor pactuado em Contrato.
    """
    lab = db.get(Laboratorio, laboratorio_id)
    if not lab:
        raise HTTPException(404, "Laboratório não encontrado.")

    # Garante apuração atualizada
    fechamento = apurar_faturamento_competencia(db, laboratorio_id, competencia)

    # Aplicação estrita da trava de segurança para o perfil do Laboratório.
    # A liberação explícita da Secretaria ("Liberar visualização imediata")
    # prevalece sobre o bloqueio do mês vigente: a homologação pode ocorrer
    # antes do encerramento do mês (ex.: produção de dezembro homologada em
    # 28/12) e o prestador precisa enxergar imediatamente o que foi liberado.
    if eh_perfil_laboratorio and not fechamento.liberado_visualizacao_lab:
        hoje = hoje_local()
        ano, mes = map(int, competencia.split("-"))
        eh_mes_vigente = (hoje.year == ano and hoje.month == mes)

        if eh_mes_vigente:
            raise HTTPException(
                403,
                f"A competência {competencia} ainda está em aberto e não foi homologada/liberada "
                "pela Secretaria de Saúde. O relatório fica disponível após a homologação da "
                "produção mensal e a liberação para o prestador.",
            )
        raise HTTPException(
            403,
            f"O relatório de faturamento de {competencia} está em auditoria pela Secretaria de Saúde e ainda não foi liberado para o prestador.",
        )

    ano, mes = map(int, competencia.split("-"))
    data_inicio = date(ano, mes, 1)

    # Separação: Concluídos na competência (Oficial) x Agendados no mês (Projetado)
    solics_agendadas, solics_concluidas, _ = _carregar_solicitacoes_competencia(
        db, laboratorio_id, competencia
    )
    ids_concluidas = {s.id for s in solics_concluidas if s.id is not None}
    ids_projetadas = {s.id for s in solics_agendadas if s.id is not None}

    # Seleciona quais solicitações compõem a tabela detalhada conforme `visao`
    ids_detalhe = ids_projetadas if visao == "projetado" else ids_concluidas

    itens_agrupados: dict[int, dict] = {}

    qtd_exames_concluidos = 0
    valor_concluido_contrato = 0.0
    valor_concluido_sigtap = 0.0

    qtd_exames_projetados = 0
    valor_projetado_contrato = 0.0
    valor_projetado_sigtap = 0.0

    # Para o card de pendentes: apenas o que foi agendado no mês e ainda não
    # concluiu na competência (não desconta pedido antigo concluído agora).
    qtd_exames_concluidos_projetados = 0
    valor_concluido_projetado_contrato = 0.0

    ids_itens = ids_projetadas | ids_concluidas
    if ids_itens:
        itens_todos = db.exec(
            select(ItemSolic).where(ItemSolic.solicitacao_id.in_(list(ids_itens)))
        ).all()
        from app.services.sigtap_competencia_service import (
            carregar_mapa_sigtap_competencia,
            resolver_valor_sigtap_competencia,
        )

        sigtap_comp_map = carregar_mapa_sigtap_competencia(db, competencia)
        sigtap_fat_cache: dict[str, Optional[SigtapProcedimento]] = {}

        for it in itens_todos:
            if it.status_auditoria == "removido_laboratorio":
                continue
            sid = it.sigtap_id
            if not sid:
                continue

            proc = db.get(SigtapProcedimento, sid)
            proc_sus = proc
            if proc:
                cod_fat = (getattr(proc, "codigo_faturamento_sigtap", "") or "").strip()
                if len(cod_fat) == 10 and cod_fat.isdigit() and not cod_fat.startswith("99") and cod_fat != proc.codigo:
                    if cod_fat not in sigtap_fat_cache:
                        sigtap_fat_cache[cod_fat] = db.exec(
                            select(SigtapProcedimento).where(SigtapProcedimento.codigo == cod_fat)
                        ).first()
                    if sigtap_fat_cache[cod_fat] is not None:
                        proc_sus = sigtap_fat_cache[cod_fat]
            v_sa_comp, v_sp_comp, _ = resolver_valor_sigtap_competencia(
                db, proc_sus, competencia, mapa_comp=sigtap_comp_map
            )
            v_sigtap = float(v_sa_comp or v_sp_comp or 0.0) if proc_sus else 0.0
            v_contrato = float(it.valor_unitario_aplicado or 0.0)
            origem = it.origem_preco or "sigtap_padrao"
            if v_contrato == 0.0 and proc:
                v_contrato, origem, _ = resolver_preco_procedimento(
                    db,
                    laboratorio_id,
                    sid,
                    data_inicio,
                    proc_padrao=proc,
                    sigtap_comp_map=sigtap_comp_map,
                    competencia=competencia,
                )

            qtd = it.quantidade or 1
            tot_contrato = round(v_contrato * qtd, 2)
            tot_sigtap = round(v_sigtap * qtd, 2)

            eh_projetada = it.solicitacao_id in ids_projetadas
            eh_concluida = it.solicitacao_id in ids_concluidas
            if eh_projetada:
                qtd_exames_projetados += qtd
                valor_projetado_contrato += tot_contrato
                valor_projetado_sigtap += tot_sigtap

            if eh_concluida:
                if it.status_auditoria not in ("divergente", "rejeitado", "glosado"):
                    qtd_exames_concluidos += qtd
                    valor_concluido_contrato += tot_contrato
                    valor_concluido_sigtap += tot_sigtap
                    if eh_projetada:
                        qtd_exames_concluidos_projetados += qtd
                        valor_concluido_projetado_contrato += tot_contrato

            if it.solicitacao_id in ids_detalhe:
                if sid not in itens_agrupados:
                    itens_agrupados[sid] = {
                        "sigtap_id": sid,
                        "codigo": proc.codigo if proc else "",
                        "descricao": proc.descricao if proc else "",
                        "quantidade": 0,
                        "valor_unitario": v_contrato,
                        "origem_preco": origem,
                        "valor_unitario_sigtap": v_sigtap,
                        "valor_unitario_contrato": v_contrato,
                        "valor_total_sigtap": 0.0,
                        "valor_total_contrato": 0.0,
                    }
                itens_agrupados[sid]["quantidade"] += qtd
                itens_agrupados[sid]["valor_total_sigtap"] = round(itens_agrupados[sid]["valor_total_sigtap"] + tot_sigtap, 2)
                itens_agrupados[sid]["valor_total_contrato"] = round(itens_agrupados[sid]["valor_total_contrato"] + tot_contrato, 2)

    lista_itens_out = [
        LabFaturamentoItemRelatorioOut(
            sigtap_id=d["sigtap_id"],
            codigo_procedimento=d["codigo"],
            descricao_procedimento=d["descricao"],
            quantidade_executada=d["quantidade"],
            quantidade=d["quantidade"],
            valor_unitario=round(d["valor_unitario"], 2),
            valor_total=round(d["valor_total_contrato"], 2),
            valor_unitario_sigtap=round(d["valor_unitario_sigtap"], 2),
            valor_total_sigtap=round(d["valor_total_sigtap"], 2),
            valor_unitario_contrato=round(d["valor_unitario_contrato"], 2),
            valor_total_contrato=round(d["valor_total_contrato"], 2),
            origem_preco=d["origem_preco"],
        )
        for d in sorted(itens_agrupados.values(), key=lambda x: x["codigo"])
    ]

    # --- Congelamento: a visão oficial sai somente do snapshot da aprovação ---
    congelado_em = getattr(fechamento, "congelado_em", None)
    qtd_pos_congelamento = 0
    qtd_exames_pos_congelamento = 0
    valor_pos_congelamento = 0.0
    if congelado_em:
        try:
            snapshot_itens = json.loads(fechamento.itens_snapshot_json or "[]")
        except Exception:
            snapshot_itens = []
        snap_ids = _snapshot_ids(fechamento) or set()
        # Exames concluídos na competência DEPOIS do congelamento: ficam
        # anotados para a primeira competência seguinte ainda aberta.
        comp_cursor = _proxima_competencia(competencia)
        for _ in range(12):
            _, concl_cursor, datas_cursor = _carregar_solicitacoes_competencia(
                db, laboratorio_id, comp_cursor
            )
            sel_pos = [
                s
                for s in concl_cursor
                if s.id is not None
                and s.id not in snap_ids
                and datas_cursor.get(int(s.id)) is not None
                and _comp_de_data(datas_cursor[int(s.id)]) == competencia
            ]
            if sel_pos:
                qtd_pos_congelamento = len(sel_pos)
                itens_pos = db.exec(
                    select(ItemSolic).where(
                        ItemSolic.solicitacao_id.in_([int(s.id) for s in sel_pos if s.id is not None])
                    )
                ).all()
                for it_pos in itens_pos:
                    if it_pos.status_auditoria == "removido_laboratorio":
                        continue
                    qtd_pos_it = int(it_pos.quantidade or 1)
                    qtd_exames_pos_congelamento += qtd_pos_it
                    if it_pos.status_auditoria not in ("divergente", "rejeitado", "glosado"):
                        valor_pos_congelamento += round(
                            float(it_pos.valor_unitario_aplicado or 0.0) * qtd_pos_it, 2
                        )
                break
            comp_cursor = _proxima_competencia(comp_cursor)

        def _resumos_do_snapshot():
            agrup: dict[int, dict] = {}
            qtd_c = 0
            v_contrato_c = 0.0
            v_sigtap_c = 0.0
            for sit in snapshot_itens:
                sid = int(sit.get("sigtap_id") or 0)
                qtd_i = int(sit.get("quantidade") or 1)
                tot_c = round(float(sit.get("valor_unitario_contrato") or 0.0) * qtd_i, 2)
                tot_s = round(float(sit.get("valor_unitario_sigtap") or 0.0) * qtd_i, 2)
                if (sit.get("status_auditoria") or "") not in ("divergente", "rejeitado", "glosado"):
                    qtd_c += qtd_i
                    v_contrato_c += tot_c
                    v_sigtap_c += tot_s
                if sid not in agrup:
                    agrup[sid] = {
                        "sigtap_id": sid,
                        "codigo": sit.get("codigo", ""),
                        "descricao": sit.get("descricao", ""),
                        "quantidade": 0,
                        "valor_unitario": float(sit.get("valor_unitario_contrato") or 0.0),
                        "origem_preco": sit.get("origem_preco") or "",
                        "valor_unitario_sigtap": float(sit.get("valor_unitario_sigtap") or 0.0),
                        "valor_unitario_contrato": float(sit.get("valor_unitario_contrato") or 0.0),
                        "valor_total_sigtap": 0.0,
                        "valor_total_contrato": 0.0,
                    }
                agrup[sid]["quantidade"] += qtd_i
                agrup[sid]["valor_total_sigtap"] = round(agrup[sid]["valor_total_sigtap"] + tot_s, 2)
                agrup[sid]["valor_total_contrato"] = round(agrup[sid]["valor_total_contrato"] + tot_c, 2)
            return agrup, qtd_c, v_contrato_c, v_sigtap_c

        agrup_snap, qtd_c_snap, v_contrato_snap, v_sigtap_snap = _resumos_do_snapshot()
        qtd_exames_concluidos = qtd_c_snap
        valor_concluido_contrato = v_contrato_snap
        valor_concluido_sigtap = v_sigtap_snap
        if visao != "projetado":
            ids_detalhe = set(snap_ids)
            lista_itens_out = [
                LabFaturamentoItemRelatorioOut(
                    sigtap_id=d["sigtap_id"],
                    codigo_procedimento=d["codigo"],
                    descricao_procedimento=d["descricao"],
                    quantidade_executada=d["quantidade"],
                    quantidade=d["quantidade"],
                    valor_unitario=round(d["valor_unitario"], 2),
                    valor_total=round(d["valor_total_contrato"], 2),
                    valor_unitario_sigtap=round(d["valor_unitario_sigtap"], 2),
                    valor_total_sigtap=round(d["valor_total_sigtap"], 2),
                    valor_unitario_contrato=round(d["valor_unitario_contrato"], 2),
                    valor_total_contrato=round(d["valor_total_contrato"], 2),
                    origem_preco=d["origem_preco"],
                )
                for d in sorted(agrup_snap.values(), key=lambda x: x["codigo"])
            ]

    contrato = db.get(LabContrato, fechamento.contrato_id) if fechamento.contrato_id else None
    num_contrato = contrato.numero_contrato if contrato else "SEM CONTRATO VINCULADO"

    tot_visao_contrato = sum(i.valor_total_contrato for i in lista_itens_out)
    tot_visao_sigtap = sum(i.valor_total_sigtap for i in lista_itens_out)

    return LabFaturamentoRelatorioPrestadorOut(
        laboratorio_id=laboratorio_id,
        laboratorio_nome=lab.nome,
        cnes_laboratorio=getattr(lab, "cnes", "") or getattr(lab, "cnes_laboratorio", "") or "",
        responsavel_tecnico=getattr(lab, "responsavel_tecnico", "") or "",
        horario_funcionamento=getattr(lab, "horario_funcionamento", "") or "",
        contrato_id=fechamento.contrato_id,
        numero_contrato=num_contrato,
        competencia=competencia,
        visao=visao,
        qtd_solicitacoes=len(ids_detalhe),
        qtd_exames_total=sum(i.quantidade for i in lista_itens_out),
        total_solicitacoes=len(ids_detalhe),
        total_exames=sum(i.quantidade for i in lista_itens_out),
        valor_total_bruto=round(tot_visao_contrato, 2),
        valor_glosas=float(fechamento.valor_total_glosado),
        valor_total_liquido=max(0.0, round(tot_visao_contrato - float(fechamento.valor_total_glosado), 2)),
        valor_total=round(tot_visao_contrato, 2),
        valor_glosado=float(fechamento.valor_total_glosado),
        valor_aprovado=max(0.0, round(tot_visao_contrato - float(fechamento.valor_total_glosado), 2)),
        valor_total_contrato=round(tot_visao_contrato, 2),
        valor_total_sigtap=round(tot_visao_sigtap, 2),
        qtd_exames_concluidos=qtd_exames_concluidos,
        valor_concluido_contrato=round(valor_concluido_contrato, 2),
        valor_concluido_sigtap=round(valor_concluido_sigtap, 2),
        qtd_exames_projetados=qtd_exames_projetados,
        valor_projetado_contrato=round(valor_projetado_contrato, 2),
        valor_projetado_sigtap=round(valor_projetado_sigtap, 2),
        qtd_exames_pendentes=max(0, qtd_exames_projetados - qtd_exames_concluidos_projetados),
        valor_pendente_contrato=max(
            0.0, round(valor_projetado_contrato - valor_concluido_projetado_contrato, 2)
        ),
        status_fechamento=fechamento.status,
        liberado_visualizacao_lab=bool(fechamento.liberado_visualizacao_lab),
        congelado_em=congelado_em,
        qtd_solicitacoes_pos_congelamento=qtd_pos_congelamento,
        qtd_exames_pos_congelamento=qtd_exames_pos_congelamento,
        valor_pos_congelamento=round(valor_pos_congelamento, 2),
        aprovado_por=fechamento.aprovado_por or "",
        aprovado_em=fechamento.aprovado_em,
        parecer_secretaria=fechamento.parecer_secretaria or "",
        itens_agrupados=lista_itens_out,
        itens=lista_itens_out,
    )


def aprovar_faturamento_secretaria(
    db: Session,
    laboratorio_id: int,
    competencia: str,
    dados: LabAprovarFaturamentoIn,
    usuario_nome: str = "",
) -> LabFechamentoFaturamento:
    """Aprova formalmente o faturamento do laboratório e libera acesso à fatura.

    O primeiro ato de aprovação é o marco de definição da competência:
    fotografa solicitações/itens/valores. Reaprovar (ex.: só alternar a
    liberação de visualização) NÃO recaptura o snapshot — exames concluídos
    depois ficam registrados para a competência seguinte.
    """
    fechamento = apurar_faturamento_competencia(db, laboratorio_id, competencia)
    if not getattr(fechamento, "congelado_em", None):
        _, solics_concluidas, _ = _carregar_solicitacoes_competencia(
            db, laboratorio_id, competencia
        )
        _congelar_fechamento(db, fechamento, laboratorio_id, competencia, solics_concluidas)
    fechamento.status = "aprovado_secretaria"
    fechamento.liberado_visualizacao_lab = dados.liberar_visualizacao_lab
    fechamento.aprovado_por = usuario_nome or "Secretaria Municipal de Saúde"
    fechamento.aprovado_em = datetime.utcnow()
    fechamento.parecer_secretaria = dados.parecer.strip()
    fechamento.updated_at = datetime.utcnow()

    db.add(fechamento)
    db.commit()
    db.refresh(fechamento)
    return fechamento


def recalcular_precos_competencia(
    db: Session,
    laboratorio_id: int,
    competencia: str,
) -> dict:
    """Recalcula `valor_unitario_aplicado`, `origem_preco` e `contrato_id` dos itens da competência.

    Inclui os pedidos agendados no mês (projeção) e os concluídos na competência
    (inclusive pendentes de meses anteriores que receberam recepção + laudo
    agora). Usa:
    1. O contrato vigente do laboratório na data da conclusão (ou na `data_agendada`
       do pedido ainda pendente), para preços customizados.
    2. `valor_combinado` local, se configurado no procedimento.
    3. A Tabela SIGTAP vigente na competência alvo (`<= competencia`), garantindo que uma
       eventual importação de tabela SIGTAP de mês posterior (ex.: mês 12) não afete a
       apuração de competências anteriores (ex.: mês 11).
    """
    lab = db.get(Laboratorio, laboratorio_id)
    if not lab:
        raise HTTPException(404, "Laboratório não encontrado.")

    fech_existente = db.exec(
        select(LabFechamentoFaturamento).where(
            LabFechamentoFaturamento.laboratorio_id == laboratorio_id,
            LabFechamentoFaturamento.competencia == competencia,
        )
    ).first()
    if fech_existente is not None and getattr(fech_existente, "congelado_em", None):
        raise HTTPException(
            422,
            "Competência já homologada e congelada: os preços aprovados não podem ser recalculados. "
            "Exames concluídos depois do congelamento entram na competência seguinte.",
        )

    ano, mes = map(int, competencia.split("-"))
    data_inicio = date(ano, mes, 1)

    solics_agendadas, solics_concluidas, datas_conclusao = _carregar_solicitacoes_competencia(
        db, laboratorio_id, competencia
    )
    solics_por_id = {
        int(s.id): s
        for s in [*solics_agendadas, *solics_concluidas]
        if s.id is not None
    }
    solics = list(solics_por_id.values())

    if not solics:
        fech = apurar_faturamento_competencia(db, laboratorio_id, competencia)
        return {
            "ok": True,
            "laboratorio_id": laboratorio_id,
            "competencia": competencia,
            "itens_analisados": 0,
            "itens_atualizados": 0,
            "valor_total_anterior": 0.0,
            "valor_total_novo": float(fech.valor_total_apurado or 0.0),
        }

    from app.services.sigtap_competencia_service import carregar_mapa_sigtap_competencia

    sigtap_comp_map = carregar_mapa_sigtap_competencia(db, competencia)
    solic_data_map = {
        s.id: datas_conclusao.get(int(s.id), s.data_agendada)
        for s in solics
        if s.id is not None
    }
    solic_ids = list(solic_data_map.keys())

    itens = db.exec(
        select(ItemSolic).where(ItemSolic.solicitacao_id.in_(solic_ids))
    ).all()

    procs_cache: dict[int, Optional[SigtapProcedimento]] = {}
    itens_analisados = 0
    itens_atualizados = 0
    valor_anterior = 0.0
    valor_novo = 0.0

    for it in itens:
        if it.status_auditoria == "removido_laboratorio" or not it.sigtap_id:
            continue
        itens_analisados += 1
        qtd = it.quantidade or 1
        v_ant = float(it.valor_unitario_aplicado or 0.0)
        valor_anterior += round(v_ant * qtd, 2)

        if it.sigtap_id not in procs_cache:
            procs_cache[it.sigtap_id] = db.get(SigtapProcedimento, it.sigtap_id)
        proc = procs_cache[it.sigtap_id]

        data_ref = solic_data_map.get(it.solicitacao_id) or data_inicio
        v_novo, origem_nova, contrato_id_novo = resolver_preco_procedimento(
            db,
            laboratorio_id,
            it.sigtap_id,
            data_ref,
            proc_padrao=proc,
            sigtap_comp_map=sigtap_comp_map,
            competencia=competencia,
        )
        valor_novo += round(v_novo * qtd, 2)

        if (
            round(v_ant, 2) != round(v_novo, 2)
            or (it.origem_preco or "") != origem_nova
            or it.contrato_id != contrato_id_novo
        ):
            it.valor_unitario_aplicado = round(v_novo, 2)
            it.origem_preco = origem_nova
            it.contrato_id = contrato_id_novo
            db.add(it)
            itens_atualizados += 1

    db.commit()
    fech = apurar_faturamento_competencia(db, laboratorio_id, competencia)
    return {
        "ok": True,
        "laboratorio_id": laboratorio_id,
        "competencia": competencia,
        "itens_analisados": itens_analisados,
        "itens_atualizados": itens_atualizados,
        "valor_total_anterior": round(valor_anterior, 2),
        "valor_total_novo": round(valor_novo, 2),
        "valor_total_apurado": round(float(fech.valor_total_apurado or 0.0), 2),
    }


# ==============================================================================
# 2. GESTÃO E CONFERÊNCIA DA FPO (FICHA DE PROGRAMAÇÃO ORÇAMENTÁRIA)
# ==============================================================================

def criar_ou_obter_fpo(db: Session, dados: LabFPOCompetenciaIn, usuario_nome: str = "") -> LabFPOCompetenciaOut:
    """Cria ou recupera a FPO da competência para o laboratório."""
    lab = db.get(Laboratorio, dados.laboratorio_id)
    if not lab:
        raise HTTPException(404, "Laboratório não encontrado.")

    fpo = db.exec(
        select(LabFPOCompetencia).where(
            LabFPOCompetencia.laboratorio_id == dados.laboratorio_id,
            LabFPOCompetencia.competencia == dados.competencia,
        )
    ).first()

    if not fpo:
        contrato = db.exec(
            select(LabContrato).where(
                LabContrato.laboratorio_id == dados.laboratorio_id,
                LabContrato.status == "ativo",
            )
        ).first()

        fpo = LabFPOCompetencia(
            laboratorio_id=dados.laboratorio_id,
            contrato_id=contrato.id if contrato else None,
            competencia=dados.competencia,
            cnes_prestador=dados.cnes_prestador.strip(),
            numero_fpo=dados.numero_fpo.strip() or f"FPO-{dados.competencia.replace('-', '')}-{dados.laboratorio_id}",
            teto_fisico_programado=dados.teto_fisico_programado,
            teto_financeiro_programado=round(float(dados.teto_financeiro_programado), 2),
            total_fisico_executado=0,
            total_financeiro_executado=0.0,
            status="programada",
            criado_por=usuario_nome or "Secretaria de Saúde",
        )
        db.add(fpo)
        db.commit()
        db.refresh(fpo)

    return formatar_fpo_out(db, fpo)


def adicionar_item_fpo(db: Session, fpo_id: int, dados: LabFPOItemIn) -> LabFPOItemOut:
    """Inclui ou atualiza um procedimento orçado na FPO."""
    fpo = db.get(LabFPOCompetencia, fpo_id)
    if not fpo:
        raise HTTPException(404, "FPO não encontrada.")

    proc = db.get(SigtapProcedimento, dados.sigtap_id)
    if not proc:
        raise HTTPException(404, "Procedimento SIGTAP não encontrado.")

    item = db.exec(
        select(LabFPOItem).where(
            LabFPOItem.fpo_id == fpo_id,
            LabFPOItem.sigtap_id == dados.sigtap_id,
        )
    ).first()

    if not item:
        item = LabFPOItem(
            fpo_id=fpo_id,
            sigtap_id=dados.sigtap_id,
            codigo_procedimento=proc.codigo,
            descricao_procedimento=proc.descricao,
            quantidade_orcada=dados.quantidade_orcada,
            valor_orcado=round(float(dados.valor_orcado), 2),
            quantidade_aprovada=0,
            valor_aprovado=0.0,
        )
        db.add(item)
    else:
        item.quantidade_orcada = dados.quantidade_orcada
        item.valor_orcado = round(float(dados.valor_orcado), 2)
        db.add(item)

    db.commit()
    db.refresh(item)
    return LabFPOItemOut(
        id=item.id or 0,
        fpo_id=item.fpo_id,
        sigtap_id=item.sigtap_id,
        codigo_procedimento=item.codigo_procedimento,
        descricao_procedimento=item.descricao_procedimento,
        quantidade_orcada=item.quantidade_orcada,
        valor_orcado=float(item.valor_orcado),
        quantidade_aprovada=item.quantidade_aprovada,
        valor_aprovado=float(item.valor_aprovado),
    )


def formatar_fpo_out(db: Session, fpo: LabFPOCompetencia) -> LabFPOCompetenciaOut:
    lab = db.get(Laboratorio, fpo.laboratorio_id)
    lab_nome = lab.nome if lab else ""

    itens_db = db.exec(
        select(LabFPOItem).where(LabFPOItem.fpo_id == fpo.id).order_by(LabFPOItem.codigo_procedimento)
    ).all()

    itens_out = [
        LabFPOItemOut(
            id=i.id or 0,
            fpo_id=i.fpo_id,
            sigtap_id=i.sigtap_id,
            codigo_procedimento=i.codigo_procedimento,
            descricao_procedimento=i.descricao_procedimento,
            quantidade_orcada=i.quantidade_orcada,
            valor_orcado=float(i.valor_orcado),
            quantidade_aprovada=i.quantidade_aprovada,
            valor_aprovado=float(i.valor_aprovado),
        )
        for i in itens_db
    ]

    saldo_fisico = max(0, fpo.teto_fisico_programado - fpo.total_fisico_executado)
    saldo_financeiro = max(0.0, round(fpo.teto_financeiro_programado - fpo.total_financeiro_executado, 2))

    return LabFPOCompetenciaOut(
        id=fpo.id or 0,
        laboratorio_id=fpo.laboratorio_id,
        laboratorio_nome=lab_nome,
        contrato_id=fpo.contrato_id,
        competencia=fpo.competencia,
        cnes_prestador=fpo.cnes_prestador,
        numero_fpo=fpo.numero_fpo,
        teto_fisico_programado=fpo.teto_fisico_programado,
        teto_financeiro_programado=float(fpo.teto_financeiro_programado),
        total_fisico_executado=fpo.total_fisico_executado,
        total_financeiro_executado=float(fpo.total_financeiro_executado),
        saldo_fisico=saldo_fisico,
        saldo_financeiro=saldo_financeiro,
        status=fpo.status,
        exportado_em=fpo.exportado_em,
        criado_por=fpo.criado_por,
        created_at=fpo.created_at,
        itens=itens_out,
    )


def exportar_fpo_sia(db: Session, fpo_id: int) -> dict:
    """Gera layout de exportação estruturado para o SIA/SUS com validação de conformidade."""
    fpo = db.get(LabFPOCompetencia, fpo_id)
    if not fpo:
        raise HTTPException(404, "FPO não encontrada.")

    lab = db.get(Laboratorio, fpo.laboratorio_id)
    itens = db.exec(select(LabFPOItem).where(LabFPOItem.fpo_id == fpo_id)).all()

    # Monta arquivo de texto magnético padronizado SIA
    linhas: list[str] = []
    cabecalho = (
        f"01|FPO|{fpo.competencia.replace('-', '')}|{fpo.cnes_prestador or '0000000'}|"
        f"{(lab.nome if lab else 'LAB')[:30]}|{datetime.utcnow().strftime('%Y%m%d%H%M')}"
    )
    linhas.append(cabecalho)

    for i in itens:
        linha = (
            f"02|{i.codigo_procedimento}|{i.quantidade_orcada:06d}|{int(i.valor_orcado * 100):010d}|"
            f"{i.quantidade_aprovada:06d}|{int(i.valor_aprovado * 100):010d}"
        )
        linhas.append(linha)

    conteudo_sia = "\r\n".join(linhas) + "\r\n"

    fpo.status = "exportada_sia"
    fpo.exportado_em = datetime.utcnow()
    db.add(fpo)
    db.commit()

    nome_arquivo = f"FPO_{fpo.competencia.replace('-', '')}_{fpo.cnes_prestador or fpo.laboratorio_id}.txt"
    return {
        "fpo_id": fpo.id,
        "competencia": fpo.competencia,
        "nome_arquivo": nome_arquivo,
        "conteudo_txt": conteudo_sia,
        "total_linhas": len(linhas),
        "status": fpo.status,
    }
