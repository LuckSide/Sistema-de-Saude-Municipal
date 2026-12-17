"""Serviço de Gestão de Contratos de Laboratório e Precificação Customizada.

Subagente 3: Contratos, Faturamento e FPO/SIA
Garante governança orçamentária rigorosa, tetos contratuais e sobrescrita de
preços SIGTAP sob regras transacionais seguras (ACID).
"""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import text
from sqlmodel import Session, func, or_, select

from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    ItemSolic,
    LabContrato,
    LabContratoPrecoCustomizado,
    LabFechamentoFaturamento,
    LabLoteLiberacao,
    Laboratorio,
    SolicitacaoMestre,
)
from app.models.tfd import Paciente
from app.schemas.lab_fase6 import (
    LabContratoIn,
    LabContratoOut,
    LabContratoPrecoCustomizadoIn,
    LabContratoPrecoCustomizadoOut,
    LabContratoUpdateIn,
    LabContratosPainelOut,
)


# ==============================================================================
# 1. RESOLUÇÃO DE PREÇO (CONTRATO CUSTOMIZADO VS TABELA SIGTAP)
# ==============================================================================

CENTAVO = Decimal("0.01")
ZERO = Decimal("0.00")


def money(valor) -> Decimal:
    """Converte dinheiro em ``Decimal`` de 2 casas com arredondamento HALF_UP.

    É a única forma de arredondar valores monetários no fluxo de liberação de
    exames: prévia, gravação e consumo do teto precisam produzir exatamente o
    mesmo centavo (o ``round`` do Python usa banker's rounding e diverge).
    """
    if valor is None:
        return ZERO
    if isinstance(valor, Decimal):
        base = valor
    else:
        try:
            base = Decimal(str(valor))
        except (InvalidOperation, ValueError, TypeError):
            return ZERO
    return base.quantize(CENTAVO, rounding=ROUND_HALF_UP)


def resolver_preco_procedimento(
    db: Session,
    laboratorio_id: int,
    sigtap_id: int,
    data_referencia: date,
    proc_padrao: Optional[SigtapProcedimento] = None,
    sigtap_comp_map: Optional[dict[str, tuple[float, float, float]]] = None,
    competencia: Optional[str] = None,
) -> tuple[float, str, Optional[int]]:
    """Retorna (valor_unitario, origem_preco, contrato_id) com precedência do contrato ativo.
    
    Regra de Negócio:
    1. Busca contrato ativo do laboratório na data especificada.
    2. Se existir preço customizado ativo no contrato para o procedimento, usa esse valor.
    3. Caso contrário, aplica o valor combinado/local do procedimento (acordo local).
    4. Sem valor local, aplica o valor ambulatorial padrão da Tabela Unificada SIGTAP
       (valor_sa) vigente na competência de `data_referencia` (nunca de competências futuras).

    O valor é sempre arredondado em ``Decimal`` HALF_UP para 2 casas, tanto na
    prévia quanto na consolidação, garantindo que o centavo exibido seja o
    mesmo gravado em ``ItemSolic.valor_unitario_aplicado``.
    """
    if proc_padrao is None:
        proc_padrao = db.get(SigtapProcedimento, sigtap_id)

    # 1. Busca contrato ativo
    contrato = db.exec(
        select(LabContrato).where(
            LabContrato.laboratorio_id == laboratorio_id,
            LabContrato.status == "ativo",
            LabContrato.data_inicio <= data_referencia,
            LabContrato.data_fim >= data_referencia,
        )
    ).first()
    contrato_id = int(contrato.id) if contrato and contrato.id is not None else None

    if contrato:
        # 2. Busca preço customizado vigente na data de referência
        preco_custom = db.exec(
            select(LabContratoPrecoCustomizado).where(
                LabContratoPrecoCustomizado.contrato_id == contrato.id,
                LabContratoPrecoCustomizado.sigtap_id == sigtap_id,
                LabContratoPrecoCustomizado.ativo == True,
                LabContratoPrecoCustomizado.vigencia_inicio <= data_referencia,
                or_(
                    LabContratoPrecoCustomizado.vigencia_fim == None,
                    LabContratoPrecoCustomizado.vigencia_fim >= data_referencia,
                ),
            )
        ).first()

        if preco_custom and money(preco_custom.valor_customizado) > ZERO:
            return float(money(preco_custom.valor_customizado)), "contrato_custom", contrato_id

    # 3. Fallback: Valor Contrato Local ou Tabela SIGTAP/SUS Federal da competência
    if proc_padrao:
        if money(getattr(proc_padrao, "valor_combinado", 0.0)) > ZERO:
            return float(money(proc_padrao.valor_combinado)), "combinado_local", contrato_id
        from app.services.sigtap_competencia_service import resolver_valor_sigtap_competencia

        comp_alvo = competencia or (data_referencia.strftime("%Y-%m") if data_referencia else None)
        v_sa, v_sp, _ = resolver_valor_sigtap_competencia(
            db, proc_padrao, comp_alvo, mapa_comp=sigtap_comp_map
        )
        val_sigtap = money(v_sa) if v_sa else money(v_sp)
        return float(val_sigtap), "sigtap_padrao", contrato_id

    return 0.0, "sigtap_padrao", contrato_id


# ==============================================================================
# 2. CRUD E MÉTRICAS FINANCEIRAS DE CONTRATOS
# ==============================================================================

def _normalizar_base_limite(valor: str | None) -> str:
    """Normaliza a base escolhida para o teto mensal do contrato."""
    return "anual" if str(valor or "").strip().lower().startswith("anu") else "mensal"


def _resolver_teto_mensal(base: str, anual: float, mensal: float) -> tuple[str, float]:
    """Calcula o teto mensal a partir da verba anual ou do valor mensal informado.

    Regra: quando a base é ``anual``, o teto mensal é sempre a verba anual
    dividida por 12. Quando o valor mensal não foi informado, a divisão também
    é aplicada como padrão automático. Sem valores, o contrato fica sem teto.
    """
    anual_dec = money(anual)
    mensal_dec = money(mensal)
    if base == "anual" or mensal_dec <= ZERO:
        if anual_dec > ZERO:
            return "anual", float(money(anual_dec / Decimal(12)))
        # Sem verba anual não há como dividir: mantém o valor mensal informado.
        return ("mensal" if mensal_dec > ZERO else base), float(mensal_dec)
    return base, float(mensal_dec)


def calcular_metricas_contrato(db: Session, contrato: LabContrato) -> LabContratoOut:
    """Calcula saldo total, gasto do mês corrente e percentuais de consumo em tempo real."""
    hoje = date.today()
    inicio_mes = date(hoje.year, hoje.month, 1)
    proximo_mes = (
        date(hoje.year + 1, 1, 1) if hoje.month == 12 else date(hoje.year, hoje.month + 1, 1)
    )
    inicio_ano = date(hoje.year, 1, 1)
    proximo_ano = date(hoje.year + 1, 1, 1)

    # Consumo no mês corrente: soma dos itens executados/agendados neste laboratório/contrato (exclui paciente padrão de testes)
    gasto_mes = db.exec(
        select(
            func.coalesce(
                func.sum(ItemSolic.quantidade * ItemSolic.valor_unitario_aplicado),
                0.0,
            )
        )
        .join(SolicitacaoMestre, SolicitacaoMestre.id == ItemSolic.solicitacao_id)
        .join(Paciente, SolicitacaoMestre.paciente_id == Paciente.id)
        .where(
            SolicitacaoMestre.laboratorio_id == contrato.laboratorio_id,
            SolicitacaoMestre.data_agendada >= inicio_mes,
            SolicitacaoMestre.data_agendada < proximo_mes,
            SolicitacaoMestre.status != "cancelado",
            or_(
                ItemSolic.status_auditoria != "removido_laboratorio",
                ItemSolic.status_auditoria.is_(None),
            ),
            (Paciente.eh_teste == False) | (Paciente.eh_teste.is_(None)),
        )
    ).one()
    valor_gasto_mes = float(money(gasto_mes or 0.0))

    # Consumo no ano corrente: base para analisar a verba anual do contrato.
    gasto_ano = db.exec(
        select(
            func.coalesce(
                func.sum(ItemSolic.quantidade * ItemSolic.valor_unitario_aplicado),
                0.0,
            )
        )
        .join(SolicitacaoMestre, SolicitacaoMestre.id == ItemSolic.solicitacao_id)
        .join(Paciente, SolicitacaoMestre.paciente_id == Paciente.id)
        .where(
            SolicitacaoMestre.laboratorio_id == contrato.laboratorio_id,
            SolicitacaoMestre.data_agendada >= inicio_ano,
            SolicitacaoMestre.data_agendada < proximo_ano,
            SolicitacaoMestre.status != "cancelado",
            or_(
                ItemSolic.status_auditoria != "removido_laboratorio",
                ItemSolic.status_auditoria.is_(None),
            ),
            (Paciente.eh_teste == False) | (Paciente.eh_teste.is_(None)),
        )
    ).one()
    valor_gasto_ano = float(money(gasto_ano or 0.0))

    # Total histórico gasto pelo contrato (exclui paciente padrão de testes)
    total_gasto = db.exec(
        select(
            func.coalesce(
                func.sum(ItemSolic.quantidade * ItemSolic.valor_unitario_aplicado),
                0.0,
            )
        )
        .join(SolicitacaoMestre, SolicitacaoMestre.id == ItemSolic.solicitacao_id)
        .join(Paciente, SolicitacaoMestre.paciente_id == Paciente.id)
        .where(
            SolicitacaoMestre.laboratorio_id == contrato.laboratorio_id,
            SolicitacaoMestre.data_agendada >= contrato.data_inicio,
            SolicitacaoMestre.data_agendada <= contrato.data_fim,
            SolicitacaoMestre.status != "cancelado",
            or_(
                ItemSolic.status_auditoria != "removido_laboratorio",
                ItemSolic.status_auditoria.is_(None),
            ),
            (Paciente.eh_teste == False) | (Paciente.eh_teste.is_(None)),
        )
    ).one()
    valor_total_gasto = float(money(total_gasto or 0.0))

    # Atualiza no registro caso divirja
    if abs(money(contrato.valor_total_gasto) - money(valor_total_gasto)) > CENTAVO:
        contrato.valor_total_gasto = valor_total_gasto
        contrato.updated_at = datetime.utcnow()
        db.add(contrato)
        db.commit()
        db.refresh(contrato)

    lab = db.get(Laboratorio, contrato.laboratorio_id)
    lab_nome = lab.nome if lab else ""

    saldo_total = float(max(ZERO, money(money(contrato.valor_total_contrato) - money(valor_total_gasto))))
    saldo_mes = (
        float(max(ZERO, money(money(contrato.valor_mensal_teto) - money(valor_gasto_mes))))
        if contrato.valor_mensal_teto > 0
        else 0.0
    )
    saldo_ano = (
        float(max(ZERO, money(money(contrato.valor_total_contrato) - money(valor_gasto_ano))))
        if contrato.valor_total_contrato > 0
        else 0.0
    )

    pct_total = (
        round((valor_total_gasto / contrato.valor_total_contrato) * 100, 1)
        if contrato.valor_total_contrato > 0
        else 0.0
    )
    pct_mes = (
        round((valor_gasto_mes / contrato.valor_mensal_teto) * 100, 1)
        if contrato.valor_mensal_teto > 0
        else 0.0
    )
    pct_ano = (
        round((valor_gasto_ano / contrato.valor_total_contrato) * 100, 1)
        if contrato.valor_total_contrato > 0
        else 0.0
    )
    limite_mensal = money(contrato.valor_mensal_teto)
    limite_mensal_atingido = bool(
        limite_mensal > ZERO and money(valor_gasto_mes) >= limite_mensal
    )
    limite_mensal_alerta = bool(
        limite_mensal > ZERO
        and not limite_mensal_atingido
        and money(valor_gasto_mes) >= money(limite_mensal * Decimal("0.9"))
    )

    qtd_precos = db.exec(
        select(func.count(LabContratoPrecoCustomizado.id)).where(
            LabContratoPrecoCustomizado.contrato_id == contrato.id,
            LabContratoPrecoCustomizado.ativo == True,
        )
    ).one() or 0

    return LabContratoOut(
        id=contrato.id or 0,
        laboratorio_id=contrato.laboratorio_id,
        laboratorio_nome=lab_nome,
        numero_contrato=contrato.numero_contrato,
        processo_licitatorio=contrato.processo_licitatorio,
        objeto=contrato.objeto,
        data_inicio=contrato.data_inicio,
        data_fim=contrato.data_fim,
        valor_total_contrato=float(contrato.valor_total_contrato),
        valor_mensal_teto=float(contrato.valor_mensal_teto),
        base_limite_mensal=contrato.base_limite_mensal or "mensal",
        valor_total_gasto=float(valor_total_gasto),
        cota_exames_mensal=contrato.cota_exames_mensal,
        status=contrato.status,
        gestor_contrato=contrato.gestor_contrato,
        observacoes=contrato.observacoes,
        created_at=contrato.created_at,
        updated_at=contrato.updated_at,
        saldo_total_contrato=saldo_total,
        valor_gasto_mes_atual=valor_gasto_mes,
        saldo_mes_atual=saldo_mes,
        percentual_consumido_total=pct_total,
        percentual_consumido_mes=pct_mes,
        valor_gasto_ano_atual=valor_gasto_ano,
        saldo_ano_atual=saldo_ano,
        percentual_consumido_ano=pct_ano,
        limite_mensal_atingido=limite_mensal_atingido,
        limite_mensal_alerta=limite_mensal_alerta,
        precos_customizados_count=qtd_precos,
    )


def listar_contratos_painel(db: Session, status: Optional[str] = None) -> LabContratosPainelOut:
    """Retorna a visão executiva e agregada de todos os contratos com o Município."""
    stmt = select(LabContrato).order_by(LabContrato.data_fim.desc(), LabContrato.id.desc())
    if status:
        stmt = stmt.where(LabContrato.status == status)

    contratos_db = db.exec(stmt).all()
    contratos_out = [calcular_metricas_contrato(db, c) for c in contratos_db]

    valor_total_todos = sum(c.valor_total_contrato for c in contratos_out)
    valor_total_gasto = sum(c.valor_total_gasto for c in contratos_out)
    valor_mes_global = sum(c.valor_gasto_mes_atual for c in contratos_out)
    saldo_global = max(0.0, round(valor_total_todos - valor_total_gasto, 2))
    ativos = sum(1 for c in contratos_out if c.status == "ativo")

    return LabContratosPainelOut(
        contratos=contratos_out,
        valor_total_todos_contratos=round(valor_total_todos, 2),
        valor_total_gasto_global=round(valor_total_gasto, 2),
        valor_gasto_mes_corrente_global=round(valor_mes_global, 2),
        saldo_total_global=round(saldo_global, 2),
        total_contratos_ativos=ativos,
    )


def criar_contrato(db: Session, dados: LabContratoIn) -> LabContratoOut:
    """Cadastra um novo contrato com validação de unicidade de número e datas."""
    lab = db.get(Laboratorio, dados.laboratorio_id)
    if not lab:
        raise HTTPException(404, "Laboratório não encontrado.")

    if dados.data_fim <= dados.data_inicio:
        raise HTTPException(400, "A data de término do contrato deve ser posterior à data de início.")

    existente = db.exec(
        select(LabContrato).where(LabContrato.numero_contrato == dados.numero_contrato.strip())
    ).first()
    if existente:
        raise HTTPException(409, f"Já existe um contrato cadastrado com o número '{dados.numero_contrato}'.")

    base_limite, teto_mensal = _resolver_teto_mensal(
        _normalizar_base_limite(dados.base_limite_mensal),
        dados.valor_total_contrato,
        dados.valor_mensal_teto,
    )
    novo = LabContrato(
        laboratorio_id=dados.laboratorio_id,
        numero_contrato=dados.numero_contrato.strip(),
        processo_licitatorio=dados.processo_licitatorio.strip(),
        objeto=dados.objeto.strip(),
        data_inicio=dados.data_inicio,
        data_fim=dados.data_fim,
        valor_total_contrato=float(money(dados.valor_total_contrato)),
        valor_mensal_teto=float(money(teto_mensal)),
        base_limite_mensal=base_limite,
        valor_total_gasto=0.0,
        cota_exames_mensal=dados.cota_exames_mensal,
        status=dados.status,
        gestor_contrato=dados.gestor_contrato.strip(),
        observacoes=dados.observacoes.strip(),
    )
    db.add(novo)
    db.commit()
    db.refresh(novo)
    return calcular_metricas_contrato(db, novo)


def atualizar_contrato(db: Session, contrato_id: int, dados: LabContratoUpdateIn) -> LabContratoOut:
    """Atualiza dados e vigência do contrato."""
    contrato = db.get(LabContrato, contrato_id)
    if not contrato:
        raise HTTPException(404, "Contrato não encontrado.")

    if dados.numero_contrato is not None:
        num = dados.numero_contrato.strip()
        outro = db.exec(
            select(LabContrato).where(LabContrato.numero_contrato == num, LabContrato.id != contrato_id)
        ).first()
        if outro:
            raise HTTPException(409, f"O número de contrato '{num}' já está em uso por outro registro.")
        contrato.numero_contrato = num

    if dados.processo_licitatorio is not None:
        contrato.processo_licitatorio = dados.processo_licitatorio.strip()
    if dados.objeto is not None:
        contrato.objeto = dados.objeto.strip()
    if dados.data_inicio is not None:
        contrato.data_inicio = dados.data_inicio
    if dados.data_fim is not None:
        contrato.data_fim = dados.data_fim
    if (
        dados.valor_total_contrato is not None
        or dados.valor_mensal_teto is not None
        or dados.base_limite_mensal is not None
    ):
        anual = (
            dados.valor_total_contrato
            if dados.valor_total_contrato is not None
            else contrato.valor_total_contrato
        )
        mensal = (
            dados.valor_mensal_teto
            if dados.valor_mensal_teto is not None
            else contrato.valor_mensal_teto
        )
        base = _normalizar_base_limite(
            dados.base_limite_mensal
            if dados.base_limite_mensal is not None
            else contrato.base_limite_mensal
        )
        base, teto_mensal = _resolver_teto_mensal(base, anual, mensal)
        contrato.valor_total_contrato = float(money(anual))
        contrato.valor_mensal_teto = float(money(teto_mensal))
        contrato.base_limite_mensal = base
    if dados.cota_exames_mensal is not None:
        contrato.cota_exames_mensal = dados.cota_exames_mensal
    if dados.status is not None:
        contrato.status = dados.status
    if dados.gestor_contrato is not None:
        contrato.gestor_contrato = dados.gestor_contrato.strip()
    if dados.observacoes is not None:
        contrato.observacoes = dados.observacoes.strip()

    if contrato.data_fim <= contrato.data_inicio:
        raise HTTPException(400, "A data de término do contrato deve ser posterior à data de início.")

    contrato.updated_at = datetime.utcnow()
    db.add(contrato)
    db.commit()
    db.refresh(contrato)
    return calcular_metricas_contrato(db, contrato)


# ==============================================================================
# 3. TABELA DE PREÇOS CUSTOMIZADOS DO CONTRATO
# ==============================================================================

def listar_precos_contrato(db: Session, contrato_id: int) -> list[LabContratoPrecoCustomizadoOut]:
    """Lista todos os procedimentos com precificação customizada no contrato."""
    contrato = db.get(LabContrato, contrato_id)
    if not contrato:
        raise HTTPException(404, "Contrato não encontrado.")

    precos = db.exec(
        select(LabContratoPrecoCustomizado)
        .where(LabContratoPrecoCustomizado.contrato_id == contrato_id)
        .order_by(LabContratoPrecoCustomizado.codigo_sigtap)
    ).all()

    res: list[LabContratoPrecoCustomizadoOut] = []
    for p in precos:
        proc = db.get(SigtapProcedimento, p.sigtap_id)
        val_sigtap = float(proc.valor_sa or proc.valor_sp or 0.0) if proc else 0.0
        desc = proc.descricao if proc else ""

        res.append(
            LabContratoPrecoCustomizadoOut(
                id=p.id or 0,
                contrato_id=p.contrato_id,
                sigtap_id=p.sigtap_id,
                codigo_sigtap=p.codigo_sigtap,
                descricao_procedimento=desc,
                valor_sigtap_padrao=val_sigtap,
                valor_customizado=float(p.valor_customizado),
                vigencia_inicio=p.vigencia_inicio,
                vigencia_fim=p.vigencia_fim,
                ativo=p.ativo,
                justificativa=p.justificativa,
                created_at=p.created_at,
            )
        )
    return res


def definir_preco_customizado(
    db: Session, contrato_id: int, dados: LabContratoPrecoCustomizadoIn
) -> LabContratoPrecoCustomizadoOut:
    """Define ou atualiza o preço customizado de um procedimento para o contrato."""
    contrato = db.get(LabContrato, contrato_id)
    if not contrato:
        raise HTTPException(404, "Contrato não encontrado.")

    proc = db.get(SigtapProcedimento, dados.sigtap_id)
    if not proc:
        raise HTTPException(404, "Procedimento SIGTAP não encontrado.")

    existente = db.exec(
        select(LabContratoPrecoCustomizado).where(
            LabContratoPrecoCustomizado.contrato_id == contrato_id,
            LabContratoPrecoCustomizado.sigtap_id == dados.sigtap_id,
        )
    ).first()

    if not existente:
        existente = LabContratoPrecoCustomizado(
            contrato_id=contrato_id,
            sigtap_id=dados.sigtap_id,
            codigo_sigtap=proc.codigo,
            valor_customizado=float(money(dados.valor_customizado)),
            vigencia_inicio=dados.vigencia_inicio,
            vigencia_fim=dados.vigencia_fim,
            ativo=dados.ativo,
            justificativa=dados.justificativa.strip(),
        )
        db.add(existente)
    else:
        existente.valor_customizado = float(money(dados.valor_customizado))
        existente.vigencia_inicio = dados.vigencia_inicio
        existente.vigencia_fim = dados.vigencia_fim
        existente.ativo = dados.ativo
        existente.justificativa = dados.justificativa.strip()
        db.add(existente)

    db.commit()
    db.refresh(existente)

    val_sigtap = float(proc.valor_sa or proc.valor_sp or 0.0)
    return LabContratoPrecoCustomizadoOut(
        id=existente.id or 0,
        contrato_id=existente.contrato_id,
        sigtap_id=existente.sigtap_id,
        codigo_sigtap=existente.codigo_sigtap,
        descricao_procedimento=proc.descricao,
        valor_sigtap_padrao=val_sigtap,
        valor_customizado=float(existente.valor_customizado),
        vigencia_inicio=existente.vigencia_inicio,
        vigencia_fim=existente.vigencia_fim,
        ativo=existente.ativo,
        justificativa=existente.justificativa,
        created_at=existente.created_at,
    )


def remover_preco_customizado(db: Session, contrato_id: int, preco_id: int) -> dict[str, bool]:
    """Exclui uma sobrescrita de preço, fazendo com que o exame retorne ao valor padrão SIGTAP."""
    preco = db.get(LabContratoPrecoCustomizado, preco_id)
    if not preco or preco.contrato_id != contrato_id:
        raise HTTPException(404, "Preço customizado não encontrado para este contrato.")

    db.delete(preco)
    db.commit()
    return {"ok": True}
