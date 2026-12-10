"""Teto mensal independente por tipo de fila de exame de sangue.

Camada aditiva sobre ``LabOrcamentoMensal``. Quando existe configuração em
``LabOrcamentoFila`` para ``competencia + tipo_fila_id``, o teto, o consumo e o
saldo são calculados isoladamente para aquela fila. Sem configuração, o serviço
devolve ``configurado=False`` e o chamador mantém o teto compartilhado legado.

Todos os valores monetários são ``Decimal`` com arredondamento exato de
centavos (``ROUND_HALF_UP``).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from fastapi import HTTPException
from sqlmodel import Session, and_, func, or_, select

from app.models.lab_fase6 import (
    FilaPsf,
    ItemSolic,
    LabLoteLiberacao,
    LabOrcamentoFila,
    SolicitacaoMestre,
)
from app.models.tfd import Paciente, TipoFila

CENTAVO = Decimal("0.01")
ZERO = Decimal("0.00")


def money(valor) -> Decimal:
    """Converte qualquer entrada numérica em Decimal de 2 casas (half-up)."""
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


def _intervalo_competencia(competencia: str) -> tuple[date, date]:
    try:
        ano, mes = (int(p) for p in str(competencia).split("-")[:2])
    except Exception:
        raise HTTPException(400, "Competência inválida. Use o formato AAAA-MM.")
    if not (1 <= mes <= 12):
        raise HTTPException(400, "Competência inválida. Use o formato AAAA-MM.")
    inicio = date(ano, mes, 1)
    if mes == 12:
        proximo = date(ano + 1, 1, 1)
    else:
        proximo = date(ano, mes + 1, 1)
    return inicio, proximo - timedelta(days=1)


def _status_nao_cancelado():
    return or_(
        SolicitacaoMestre.status != "cancelado",
        SolicitacaoMestre.status.is_(None),
    )


def _condicao_fila_do_pedido(tipo_fila_id: int, tipo: TipoFila | None):
    """Mesma identificação de fila usada na prévia/consolidação do lote.

    ``fila_id`` é a fonte de verdade. Pedidos legados só entram pela comparação
    textual quando não têm ``fila_id``; ``especialidade`` é o último recurso,
    apenas quando o legado também não tem ``tipo_fila``. Assim um pedido de
    Rotina com ``especialidade`` antiga de Ginecologia não consome o teto dela.
    """
    conds = [FilaPsf.fila_id == tipo_fila_id]
    alvos = {
        (getattr(tipo, "nome", "") or "").strip().upper(),
        (getattr(tipo, "codigo", "") or "").strip().upper(),
    } - {""}
    for valor in alvos:
        conds.append(
            and_(
                FilaPsf.fila_id.is_(None),
                or_(
                    func.upper(func.trim(FilaPsf.tipo_fila)) == valor,
                    and_(
                        func.trim(FilaPsf.tipo_fila) == "",
                        func.upper(func.trim(FilaPsf.especialidade)) == valor,
                    ),
                ),
            )
        )
    return or_(*conds)


def _condicao_lote_da_fila(tipo_fila_id: int, tipo: TipoFila | None):
    """Lotes antigos podem ter só o nome em ``tipo_fila``, sem ``fila_id``."""
    conds = [LabLoteLiberacao.fila_id == tipo_fila_id]
    alvos = {
        (getattr(tipo, "nome", "") or "").strip().upper(),
        (getattr(tipo, "codigo", "") or "").strip().upper(),
    } - {""}
    for valor in alvos:
        conds.append(func.upper(func.trim(LabLoteLiberacao.tipo_fila)) == valor)
    return or_(*conds)


def _item_valido():
    return or_(
        ItemSolic.status_auditoria != "removido_laboratorio",
        ItemSolic.status_auditoria.is_(None),
    )


def consumo_orcamento_fila(
    db: Session, competencia: str, tipo_fila_id: int
) -> Decimal:
    """Soma o gasto real da fila na competência, isolado por tipo de fila."""
    if not tipo_fila_id:
        return ZERO
    comp = str(competencia).strip()
    de, ate = _intervalo_competencia(comp)
    filtro_teste = (Paciente.eh_teste == False) | (Paciente.eh_teste.is_(None))  # noqa: E712
    tipo = db.get(TipoFila, int(tipo_fila_id))

    # Liberações em lote vinculadas à competência e ao tipo de fila.
    stmt_lotes = (
        select(
            func.coalesce(
                func.sum(ItemSolic.quantidade * ItemSolic.valor_unitario_aplicado),
                0.0,
            )
        )
        .join(SolicitacaoMestre, SolicitacaoMestre.id == ItemSolic.solicitacao_id)
        .join(LabLoteLiberacao, LabLoteLiberacao.id == SolicitacaoMestre.lote_id)
        .join(Paciente, Paciente.id == SolicitacaoMestre.paciente_id, isouter=True)
        .where(
            LabLoteLiberacao.competencia == comp,
            LabLoteLiberacao.status == "consolidado",
            _condicao_lote_da_fila(int(tipo_fila_id), tipo),
            _status_nao_cancelado(),
            _item_valido(),
            filtro_teste,
        )
    )
    total_lotes = db.exec(stmt_lotes).one()

    # Agendamentos individuais da fila (sem lote), pela data de coleta.
    stmt_individuais = (
        select(
            func.coalesce(
                func.sum(ItemSolic.quantidade * ItemSolic.valor_unitario_aplicado),
                0.0,
            )
        )
        .join(SolicitacaoMestre, SolicitacaoMestre.id == ItemSolic.solicitacao_id)
        .join(FilaPsf, FilaPsf.id == SolicitacaoMestre.origem_fila_id)
        .join(Paciente, Paciente.id == SolicitacaoMestre.paciente_id, isouter=True)
        .where(
            _condicao_fila_do_pedido(int(tipo_fila_id), tipo),
            SolicitacaoMestre.lote_id == None,  # noqa: E711
            SolicitacaoMestre.data_agendada >= de,
            SolicitacaoMestre.data_agendada <= ate,
            _status_nao_cancelado(),
            _item_valido(),
            filtro_teste,
        )
    )
    total_individuais = db.exec(stmt_individuais).one()

    return money(
        Decimal(str(total_lotes or 0.0)) + Decimal(str(total_individuais or 0.0))
    )


def obter_config(
    db: Session, competencia: str, tipo_fila_id: int, *, lock: bool = False
) -> LabOrcamentoFila | None:
    stmt = select(LabOrcamentoFila).where(
        LabOrcamentoFila.competencia == str(competencia).strip(),
        LabOrcamentoFila.tipo_fila_id == tipo_fila_id,
    )
    if lock:
        stmt = stmt.with_for_update()
    return db.exec(stmt).first()


def resumo_orcamento_fila(
    db: Session, competencia: str, tipo_fila_id: int, *, lock: bool = False
) -> dict:
    config = obter_config(db, competencia, tipo_fila_id, lock=lock)
    consumido = consumo_orcamento_fila(db, competencia, tipo_fila_id)
    if config is None:
        return {
            "competencia": str(competencia).strip(),
            "tipo_fila_id": tipo_fila_id,
            "teto_mensal": ZERO,
            "valor_consumido": consumido,
            "saldo_disponivel": ZERO,
            "percentual_consumido": 0.0,
            "configurado": False,
            "config": None,
        }
    teto = money(config.teto_mensal)
    saldo = max(ZERO, money(teto - consumido))
    pct = (
        float((consumido / teto) * Decimal("100")) if teto > ZERO else 0.0
    )
    return {
        "competencia": config.competencia,
        "tipo_fila_id": config.tipo_fila_id,
        "teto_mensal": teto,
        "valor_consumido": consumido,
        "saldo_disponivel": saldo,
        "percentual_consumido": round(pct, 1),
        "configurado": True,
        "config": config,
    }


def definir_orcamento_fila(
    db: Session, dados, usuario_nome: str = ""
) -> LabOrcamentoFila:
    """Upsert do teto da fila na competência (valores em Decimal)."""
    comp = str(dados.competencia).strip()
    tipo = db.get(TipoFila, int(dados.tipo_fila_id))
    if tipo is None:
        raise HTTPException(404, "Tipo de fila não encontrado.")
    teto = money(dados.teto_mensal)

    config = obter_config(db, comp, int(dados.tipo_fila_id))
    if config is None:
        config = LabOrcamentoFila(
            competencia=comp,
            tipo_fila_id=int(dados.tipo_fila_id),
            tipo_fila_nome=tipo.nome or "",
            teto_mensal=teto,
            valor_consumido=ZERO,
            observacoes=(getattr(dados, "observacoes", "") or "").strip(),
            atualizado_por=usuario_nome or "Secretaria de Saúde",
        )
        db.add(config)
        db.flush()
    else:
        config.teto_mensal = teto
        config.tipo_fila_nome = tipo.nome or config.tipo_fila_nome
        config.observacoes = (getattr(dados, "observacoes", "") or "").strip()
        config.atualizado_por = usuario_nome or config.atualizado_por
        config.updated_at = datetime.utcnow()
        db.add(config)

    config.valor_consumido = consumo_orcamento_fila(
        db, comp, int(dados.tipo_fila_id)
    )
    db.add(config)
    db.commit()
    db.refresh(config)
    return config


def formatar_out(db: Session, config: LabOrcamentoFila) -> dict:
    resumo = resumo_orcamento_fila(
        db, config.competencia, int(config.tipo_fila_id)
    )
    return {
        "id": int(config.id or 0),
        "competencia": config.competencia,
        "tipo_fila_id": int(config.tipo_fila_id),
        "tipo_fila_nome": config.tipo_fila_nome or "",
        "teto_mensal": money(config.teto_mensal),
        "valor_consumido": resumo["valor_consumido"],
        "saldo_disponivel": resumo["saldo_disponivel"],
        "percentual_consumido": resumo["percentual_consumido"],
        "observacoes": config.observacoes or "",
        "atualizado_por": config.atualizado_por or "",
        "created_at": config.created_at,
        "updated_at": config.updated_at,
        "configurado": True,
    }


def listar_orcamentos_fila(
    db: Session, ano: int | None = None
) -> list[dict]:
    stmt = select(LabOrcamentoFila).order_by(
        LabOrcamentoFila.competencia.desc(), LabOrcamentoFila.tipo_fila_nome
    )
    if ano:
        stmt = stmt.where(LabOrcamentoFila.competencia.like(f"{ano}-%"))
    return [formatar_out(db, row) for row in db.exec(stmt).all()]


def saldo_disponivel_fila(
    db: Session, competencia: str, tipo_fila_id: int, *, lock: bool = False
) -> Decimal | None:
    """Saldo da fila ou ``None`` quando não há teto próprio configurado."""
    resumo = resumo_orcamento_fila(db, competencia, tipo_fila_id, lock=lock)
    if not resumo["configurado"]:
        return None
    return resumo["saldo_disponivel"]


def validar_saldo_fila(
    db: Session,
    competencia: str,
    tipo_fila_id: int,
    valor_novo,
    *,
    lock: bool = False,
) -> Decimal | None:
    """Valida o valor contra o saldo da fila; ``None`` = sem teto próprio."""
    resumo = resumo_orcamento_fila(db, competencia, tipo_fila_id, lock=lock)
    if not resumo["configurado"]:
        return None
    valor = money(valor_novo)
    saldo = resumo["saldo_disponivel"]
    if valor > saldo + CENTAVO:
        raise HTTPException(
            400,
            f"Teto mensal da fila excedido. Saldo disponível: R$ {saldo:,.2f}; "
            f"valor solicitado: R$ {valor:,.2f}. Ajuste o teto da fila na tela "
            "de Orçamento e Liberação de Exames de Sangue.",
        )
    return saldo


def sincronizar_consumo_fila(
    db: Session, competencia: str, tipo_fila_id: int
) -> LabOrcamentoFila | None:
    config = obter_config(db, competencia, tipo_fila_id)
    if config is None:
        return None
    config.valor_consumido = consumo_orcamento_fila(db, competencia, tipo_fila_id)
    config.updated_at = datetime.utcnow()
    db.add(config)
    return config
