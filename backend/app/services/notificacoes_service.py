"""Notificações do sistema (sino): mensagens de administradores e eventos
automáticos da Secretaria para usuários e laboratórios conveniados.

Os eventos automáticos usam ``chave_unica`` para não duplicar quando a mesma
ação é repetida (reconferência, duplo clique, reenvio de requisição).
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Iterable

from sqlmodel import Session, select

from app.models.notificacoes import Notificacao
from app.models.user import User

logger = logging.getLogger("notificacoes")


def _ativos(users: Iterable[User]) -> list[User]:
    return [u for u in users if u.is_active and u.id]


def usuarios_do_laboratorio(db: Session, laboratorio_id: int | None) -> list[User]:
    """Contas ativas vinculadas ao laboratório conveniado."""
    if not laboratorio_id:
        return []
    return _ativos(
        db.exec(select(User).where(User.laboratorio_id == int(laboratorio_id))).all()
    )


def usuarios_administradores(db: Session) -> list[User]:
    """Superusuários e contas com as telas administrativas de suporte/usuários."""
    from app.services.permissoes import tem_tela

    candidatos = _ativos(db.exec(select(User)).all())
    return [
        u
        for u in candidatos
        if u.is_superuser or tem_tela(u, "admin_tickets") or tem_tela(u, "usuarios")
    ]


def criar_notificacao(
    db: Session,
    *,
    usuario_id: int,
    tipo: str,
    titulo: str,
    mensagem: str,
    dados: dict[str, Any] | None = None,
    link: str = "",
    remetente_nome: str = "",
    chave_unica: str = "",
    commit: bool = False,
) -> Notificacao | None:
    """Cria uma notificação para um usuário, ignorando duplicatas por chave."""
    if not usuario_id:
        return None
    if chave_unica:
        existente = db.exec(
            select(Notificacao).where(
                Notificacao.usuario_id == int(usuario_id),
                Notificacao.chave_unica == chave_unica,
            )
        ).first()
        if existente:
            return None

    notificacao = Notificacao(
        usuario_id=int(usuario_id),
        tipo=(tipo or "mensagem_admin")[:40],
        titulo=(titulo or "")[:160],
        mensagem=mensagem or "",
        dados_json=json.dumps(dados or {}, ensure_ascii=False, default=str),
        link=(link or "")[:500],
        remetente_nome=(remetente_nome or "")[:120],
        chave_unica=(chave_unica or "")[:160],
        criado_em=datetime.utcnow(),
    )
    db.add(notificacao)
    if commit:
        db.commit()
    return notificacao


def notificar_usuarios(
    db: Session,
    usuarios: Iterable[User],
    **kwargs: Any,
) -> int:
    """Cria a mesma notificação para um conjunto de contas (sem duplicar)."""
    total = 0
    vistos: set[int] = set()
    for usuario in usuarios:
        if not usuario.id or usuario.id in vistos:
            continue
        vistos.add(usuario.id)
        if criar_notificacao(db, usuario_id=usuario.id, **kwargs):
            total += 1
    return total


def notificar_laboratorio(
    db: Session,
    laboratorio_id: int | None,
    **kwargs: Any,
) -> int:
    return notificar_usuarios(db, usuarios_do_laboratorio(db, laboratorio_id), **kwargs)


def notificar_administradores(db: Session, **kwargs: Any) -> int:
    return notificar_usuarios(db, usuarios_administradores(db), **kwargs)


# ---------------------------------------------------------------------------
# Atalhos dos eventos automáticos (usados pelas rotas da Secretaria)
# ---------------------------------------------------------------------------


def _link_pedido_recepcao(solicitacao_id: int) -> str:
    # A recepção filtra por ``q`` (número/ID do pedido) e abre a lista já no pedido.
    return f"/lab/recepcao?q={solicitacao_id}"


def notificar_decisao_laudo(
    db: Session,
    *,
    solicitacao_id: int,
    laboratorio_id: int | None,
    paciente_nome: str,
    paciente_cpf: str,
    laboratorio_nome: str,
    acao: str,
    parecer: str,
    auditor: str,
    exames: list[str] | None = None,
    data_agendada: str = "",
) -> int:
    """Avisa o laboratório sobre aprovação, rejeição ou pedido de reenvio do laudo."""
    mapa = {
        "aprovar": (
            "laudo_aprovado",
            "Laudo aprovado pela Secretaria",
            "O laudo do pedido #{id} de {pac} foi aprovado pela Secretaria e anexado ao prontuário. Nenhuma ação é necessária.",
        ),
        "rejeitar": (
            "laudo_rejeitado",
            "Laudo rejeitado — reenvio necessário",
            "O laudo do pedido #{id} de {pac} foi rejeitado pela Secretaria. Anexe um novo PDF corrigido na recepção e coleta.",
        ),
        "solicitar_reenvio": (
            "laudo_reenvio",
            "Reenvio do laudo solicitado",
            "A Secretaria solicitou o reenvio do PDF do pedido #{id} de {pac}. Anexe o documento original na recepção e coleta.",
        ),
    }
    tipo, titulo, corpo = mapa.get(
        acao,
        (
            "laudo_rejeitado",
            "Atualização do laudo",
            "O laudo do pedido #{id} de {pac} teve uma atualização da Secretaria.",
        ),
    )
    mensagem = corpo.format(id=solicitacao_id, pac=paciente_nome or "paciente")
    if parecer:
        mensagem += f"\n\nParecer da Secretaria: {parecer}"
    dados = {
        "pedido": solicitacao_id,
        "paciente": paciente_nome,
        "cpf": paciente_cpf,
        "laboratorio": laboratorio_nome,
        "data_agendada": data_agendada,
        "acao": acao,
        "parecer": parecer,
        "auditor": auditor,
        "exames": exames or [],
    }
    return notificar_laboratorio(
        db,
        laboratorio_id,
        tipo=tipo,
        titulo=titulo,
        mensagem=mensagem,
        dados=dados,
        link=_link_pedido_recepcao(solicitacao_id),
        remetente_nome=auditor or "Secretaria de Saúde",
        chave_unica=f"{tipo}:{solicitacao_id}:{datetime.utcnow():%Y%m%d%H%M%S}",
    )


def notificar_ajuste_pedido(
    db: Session,
    *,
    solicitacao_id: int,
    laboratorio_id: int | None,
    paciente_nome: str,
    laboratorio_nome: str,
    aprovado: bool,
    resposta: str,
    analista: str,
) -> int:
    """Avisa o laboratório sobre a análise de uma contestação/ajuste de exames."""
    tipo = "ajuste_aprovado" if aprovado else "ajuste_rejeitado"
    titulo = (
        "Ajuste de exames aprovado pela Secretaria"
        if aprovado
        else "Ajuste de exames rejeitado pela Secretaria"
    )
    mensagem = (
        f"A Secretaria {'aprovou' if aprovado else 'rejeitou'} o pedido de ajuste "
        f"do pedido #{solicitacao_id} de {paciente_nome or 'paciente'}."
    )
    if resposta:
        mensagem += f"\n\nResposta da Secretaria: {resposta}"
    dados = {
        "pedido": solicitacao_id,
        "paciente": paciente_nome,
        "laboratorio": laboratorio_nome,
        "aprovado": aprovado,
        "resposta": resposta,
        "analista": analista,
    }
    return notificar_laboratorio(
        db,
        laboratorio_id,
        tipo=tipo,
        titulo=titulo,
        mensagem=mensagem,
        dados=dados,
        link=_link_pedido_recepcao(solicitacao_id),
        remetente_nome=analista or "Secretaria de Saúde",
        chave_unica=f"{tipo}:{solicitacao_id}:{datetime.utcnow():%Y%m%d%H%M%S}",
    )


def notificar_ticket_aberto(
    db: Session,
    *,
    ticket_id: int,
    usuario_nome: str,
    tipo_ticket: str,
    descricao: str,
    pagina_url: str = "",
) -> int:
    """Acende o sino dos administradores quando um usuário abre um chamado."""
    resumo = (descricao or "").strip()
    if len(resumo) > 400:
        resumo = resumo[:397] + "..."
    return notificar_administradores(
        db,
        tipo="ticket_aberto",
        titulo=f"Novo chamado de suporte #{ticket_id}",
        mensagem=f"{usuario_nome or 'Usuário'} abriu um chamado ({tipo_ticket}).\n\n{resumo}",
        dados={
            "ticket": ticket_id,
            "usuario": usuario_nome,
            "tipo": tipo_ticket,
            "descricao": descricao,
            "pagina_url": pagina_url,
        },
        link="/admin/tickets",
        remetente_nome="Suporte",
        chave_unica=f"ticket_aberto:{ticket_id}",
    )


def notificar_ticket_resposta(
    db: Session,
    *,
    ticket_id: int,
    usuario_id: int | None,
    status: str,
    resposta: str,
    admin_nome: str,
) -> int:
    """Avisa quem abriu o chamado sobre a resposta/andamento dado pela administração."""
    if not usuario_id:
        return 0
    rotulo = {
        "resolvido": "resolvido",
        "em_analise": "em análise",
        "aberto": "reaberto",
    }.get(status, status)
    titulo = f"Chamado #{ticket_id} {rotulo}"
    mensagem = f"Seu chamado de suporte #{ticket_id} foi atualizado para {rotulo}."
    if resposta:
        mensagem += f"\n\nResposta da administração: {resposta}"
    return notificar_usuarios(
        db,
        db.exec(select(User).where(User.id == int(usuario_id))).all(),
        tipo="ticket_resposta",
        titulo=titulo,
        mensagem=mensagem,
        dados={
            "ticket": ticket_id,
            "status": status,
            "resposta": resposta,
            "administrador": admin_nome,
        },
        link="",
        remetente_nome=admin_nome or "Suporte",
        chave_unica=f"ticket_resposta:{ticket_id}:{status}:{datetime.utcnow():%Y%m%d%H%M%S}",
    )
