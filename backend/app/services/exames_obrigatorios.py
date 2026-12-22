"""Exames obrigatórios vinculados a um pedido da fila (tfd_exames_fila).

Um pedido principal (ex.: consulta especializada) pode exigir pedidos
complementares do mesmo paciente (ex.: exame de imagem/lab) antes de ser
agendado. Cada vínculo tem uma marcação manual — ``pendente``, ``realizado``
ou ``ignorado`` — e o pedido complementar já ``realizado`` na própria fila
vale como concluído mesmo sem a marcação manual.

Enquanto houver vínculo efetivamente pendente, o agendamento do pedido
principal fica bloqueado (``pode_agendar``/resumo) tanto na tela quanto na
API (PUT individual e em lote).
"""

from __future__ import annotations

from datetime import datetime

from sqlmodel import Session, select

from app.models.tfd import ExameFila, ExameObrigatorio

# Pedidos do mesmo paciente que podem ser escolhidos como complementares:
# ainda na fila, já agendados/recepcionados ou realizados (aguardando
# resultado/laudo). Cancelados/desistidos/inativos ficam fora.
STATUS_CANDIDATOS = ("aguardando", "agendado", "recepcionado", "realizado")

STATUS_ITENS = ("pendente", "realizado", "ignorado")


def status_efetivo(status_item: str, status_pedido_obrigatorio: str | None) -> str:
    """Status efetivo do vínculo para exibição e para a trava de agendamento."""
    manual = (status_item or "pendente").strip().lower()
    if manual in ("realizado", "ignorado"):
        return manual
    if (status_pedido_obrigatorio or "").strip().lower() == "realizado":
        return "realizado"
    return "pendente"


def _nome_pedido(e: ExameFila | None, oid: int) -> str:
    if e is None:
        return f"Pedido #{oid}"
    return (e.exame or "").strip() or f"Pedido #{oid}"


def resumo_obrigatorios(
    db: Session, principal_ids: list[int]
) -> dict[int, dict]:
    """Resumo agregado por pedido principal (1 query p/ a página inteira)."""
    ids = [i for i in principal_ids if i]
    resumo: dict[int, dict] = {
        i: {
            "obrigatorios_total": 0,
            "obrigatorios_pendentes": 0,
            "obrigatorios_realizados": 0,
            "obrigatorios_ignorados": 0,
            "obrigatorios_pendentes_nomes": [],
            "pode_agendar": True,
        }
        for i in ids
    }
    if not ids:
        return resumo
    itens = db.exec(
        select(ExameObrigatorio).where(ExameObrigatorio.exame_principal_id.in_(ids))  # type: ignore[attr-defined]
    ).all()
    if not itens:
        return resumo
    obrig_ids = {it.exame_obrigatorio_id for it in itens}
    pedidos = {
        p.id: p
        for p in db.exec(select(ExameFila).where(ExameFila.id.in_(obrig_ids))).all()  # type: ignore[attr-defined]
    }
    for it in itens:
        r = resumo[it.exame_principal_id]
        pedido = pedidos.get(it.exame_obrigatorio_id)
        ef = status_efetivo(it.status_item, pedido.status if pedido else None)
        r["obrigatorios_total"] += 1
        if ef == "pendente":
            r["obrigatorios_pendentes"] += 1
            r["obrigatorios_pendentes_nomes"].append(
                _nome_pedido(pedido, it.exame_obrigatorio_id)
            )
        elif ef == "realizado":
            r["obrigatorios_realizados"] += 1
        else:
            r["obrigatorios_ignorados"] += 1
    for r in resumo.values():
        r["pode_agendar"] = r["obrigatorios_pendentes"] == 0
    return resumo


def pendentes_de(db: Session, exame_principal_id: int) -> list[dict]:
    """Vínculos efetivamente pendentes (nome do complementar + pedido #)."""
    resumo = resumo_obrigatorios(db, [exame_principal_id]).get(
        exame_principal_id, {}
    )
    itens = db.exec(
        select(ExameObrigatorio).where(
            ExameObrigatorio.exame_principal_id == exame_principal_id
        )
    ).all()
    pedidos = {}
    if itens:
        pedidos = {
            p.id: p
            for p in db.exec(
                select(ExameFila).where(
                    ExameFila.id.in_({it.exame_obrigatorio_id for it in itens})  # type: ignore[attr-defined]
                )
            ).all()
        }
    out = []
    for it in itens:
        pedido = pedidos.get(it.exame_obrigatorio_id)
        if status_efetivo(it.status_item, pedido.status if pedido else None) == "pendente":
            out.append(
                {
                    "item_id": it.id,
                    "exame_obrigatorio_id": it.exame_obrigatorio_id,
                    "numero_pedido": (pedido.numero_pedido or pedido.codigo_curto or "") if pedido else "",
                    "nome": _nome_pedido(pedido, it.exame_obrigatorio_id),
                }
            )
    _ = resumo  # resumo mantido p/ assinatura estável/chamadores futuros
    return out


def mensagem_bloqueio(db: Session, exame_principal_id: int) -> str | None:
    """Texto pronto p/ HTTP 400 quando o agendamento está travado, ou None."""
    pend = pendentes_de(db, exame_principal_id)
    if not pend:
        return None
    nomes = "; ".join(
        f"{p['nome']}" + (f" ({p['numero_pedido']})" if p["numero_pedido"] else "")
        for p in pend[:5]
    )
    extra = f" e mais {len(pend) - 5}" if len(pend) > 5 else ""
    return (
        "Agendamento bloqueado: exame(s) complementar(es) obrigatório(s) "
        f"ainda não concluído(s): {nomes}{extra}. Marque como realizado ou "
        "ignorado na edição do pedido para liberar o agendamento."
    )


def candidatos_do_paciente(
    db: Session, principal: ExameFila, *, limite: int = 200
) -> list[ExameFila]:
    """Outros pedidos do mesmo paciente que podem virar complementares."""
    rows = db.exec(
        select(ExameFila).where(
            ExameFila.paciente_id == principal.paciente_id,
            ExameFila.id != principal.id,
            ExameFila.ativo == True,  # noqa: E712
            ExameFila.status.in_(STATUS_CANDIDATOS),  # type: ignore[attr-defined]
        )
    ).all()
    ordem = {s: i for i, s in enumerate(STATUS_CANDIDATOS)}
    rows.sort(
        key=lambda e: (
            ordem.get((e.status or "").strip().lower(), 99),
            e.data_pedido or datetime.min.date(),
        )
    )
    return rows[:limite]


def vincular(
    db: Session,
    *,
    principal: ExameFila,
    obrigatorio: ExameFila,
    ator_nome: str,
    observacao: str = "",
) -> ExameObrigatorio:
    existente = db.exec(
        select(ExameObrigatorio).where(
            ExameObrigatorio.exame_principal_id == principal.id,
            ExameObrigatorio.exame_obrigatorio_id == obrigatorio.id,
        )
    ).first()
    if existente:
        return existente
    agora = datetime.now()
    item = ExameObrigatorio(
        exame_principal_id=principal.id,
        exame_obrigatorio_id=obrigatorio.id,
        paciente_id=principal.paciente_id,
        status_item="pendente",
        observacao=(observacao or "")[:500],
        criado_por=(ator_nome or "")[:120],
        atualizado_por=(ator_nome or "")[:120],
        criado_em=agora,
        atualizado_em=agora,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def marcar_status(
    db: Session, item: ExameObrigatorio, novo_status: str, ator_nome: str, observacao: str | None = None
) -> ExameObrigatorio:
    item.status_item = novo_status
    item.atualizado_por = (ator_nome or "")[:120]
    item.atualizado_em = datetime.now()
    if observacao is not None:
        item.observacao = observacao[:500]
    db.add(item)
    db.commit()
    db.refresh(item)
    return item
