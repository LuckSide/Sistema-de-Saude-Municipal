"""API do sino de notificações.

- Caixa/histórico do usuário autenticado, marcação de leitura e limpeza.
- Envio de mensagens por administradores para usuários, laboratórios ou todos.
- Eventos automáticos (laudos, ajustes e chamados) são criados pelos serviços
  que executam essas ações; aqui só são lidos/gerenciados.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session, func, select

from app.core.deps import get_current_user_senha_ok, get_db
from app.models.lab_fase6 import Laboratorio
from app.models.notificacoes import Notificacao
from app.models.user import User
from app.services.permissoes import tem_tela

router = APIRouter()


class NotificacaoOut(BaseModel):
    id: int
    tipo: str
    titulo: str
    mensagem: str
    dados: dict = Field(default_factory=dict)
    link: str = ""
    remetente_nome: str = ""
    lida: bool = False
    criado_em: datetime
    lida_em: Optional[datetime] = None
    arquivada_em: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class NotificacoesResumo(BaseModel):
    nao_lidas: int
    caixa: int
    historico: int


class EnviarNotificacaoIn(BaseModel):
    titulo: str = Field(..., min_length=3, max_length=160)
    mensagem: str = Field(..., min_length=3, max_length=4000)
    todos: bool = False
    usuarios_ids: List[int] = Field(default_factory=list)
    # Grupos prontos: "laboratorios" (todas as contas de laboratórios).
    grupos: List[str] = Field(default_factory=list)
    laboratorios_ids: List[int] = Field(default_factory=list)


class DestinatarioOut(BaseModel):
    id: int
    nome: str
    username: str
    laboratorio_id: Optional[int] = None
    laboratorio_nome: str = ""
    is_superuser: bool = False
    is_active: bool = True


class LaboratorioDestinatarioOut(BaseModel):
    id: int
    nome: str
    total_usuarios: int


class DestinatariosOut(BaseModel):
    usuarios: List[DestinatarioOut]
    laboratorios: List[LaboratorioDestinatarioOut]


def _serializar(n: Notificacao) -> NotificacaoOut:
    try:
        dados = json.loads(n.dados_json or "{}")
    except (ValueError, TypeError):
        dados = {}
    return NotificacaoOut(
        id=n.id or 0,
        tipo=n.tipo,
        titulo=n.titulo,
        mensagem=n.mensagem,
        dados=dados if isinstance(dados, dict) else {},
        link=n.link,
        remetente_nome=n.remetente_nome,
        lida=n.lida_em is not None,
        criado_em=n.criado_em,
        lida_em=n.lida_em,
        arquivada_em=n.arquivada_em,
    )


def _exigir_admin(user: User) -> User:
    if user.is_superuser or tem_tela(user, "admin_tickets") or tem_tela(user, "usuarios"):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Apenas administradores podem enviar notificações.",
    )


@router.get("/notificacoes", response_model=List[NotificacaoOut])
def listar_notificacoes(
    aba: str = Query(default="caixa", pattern="^(caixa|historico)$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user_senha_ok),
):
    """Notificações do usuário: caixa (não arquivadas) ou histórico (arquivadas)."""
    query = select(Notificacao).where(Notificacao.usuario_id == user.id)
    if aba == "historico":
        query = query.where(Notificacao.arquivada_em.is_not(None))
    else:
        query = query.where(Notificacao.arquivada_em.is_(None))
    query = query.order_by(Notificacao.criado_em.desc(), Notificacao.id.desc())
    rows = db.exec(query.offset(offset).limit(limit)).all()
    return [_serializar(n) for n in rows]


@router.get("/notificacoes/resumo", response_model=NotificacoesResumo)
def resumo_notificacoes(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user_senha_ok),
):
    """Contadores usados pelo sino (indicador vermelho) e pelas abas."""
    base = select(func.count()).select_from(Notificacao).where(
        Notificacao.usuario_id == user.id
    )
    nao_lidas = db.exec(
        base.where(
            Notificacao.arquivada_em.is_(None),
            Notificacao.lida_em.is_(None),
        )
    ).one()
    caixa = db.exec(base.where(Notificacao.arquivada_em.is_(None))).one()
    historico = db.exec(base.where(Notificacao.arquivada_em.is_not(None))).one()
    return NotificacoesResumo(
        nao_lidas=int(nao_lidas or 0),
        caixa=int(caixa or 0),
        historico=int(historico or 0),
    )


@router.post("/notificacoes/{notificacao_id}/lida", response_model=NotificacaoOut)
def marcar_lida(
    notificacao_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user_senha_ok),
):
    notificacao = db.get(Notificacao, notificacao_id)
    if not notificacao or notificacao.usuario_id != user.id:
        raise HTTPException(status_code=404, detail="Notificação não encontrada.")
    if notificacao.lida_em is None:
        notificacao.lida_em = datetime.utcnow()
        db.add(notificacao)
        db.commit()
        db.refresh(notificacao)
    return _serializar(notificacao)


@router.post("/notificacoes/marcar-todas-lidas", response_model=NotificacoesResumo)
def marcar_todas_lidas(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user_senha_ok),
):
    pendentes = db.exec(
        select(Notificacao).where(
            Notificacao.usuario_id == user.id,
            Notificacao.arquivada_em.is_(None),
            Notificacao.lida_em.is_(None),
        )
    ).all()
    agora = datetime.utcnow()
    for n in pendentes:
        n.lida_em = agora
        db.add(n)
    if pendentes:
        db.commit()
    return resumo_notificacoes(db=db, user=user)


@router.post("/notificacoes/limpar", response_model=NotificacoesResumo)
def limpar_notificacoes(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user_senha_ok),
):
    """Esvazia a caixa mandando tudo para o histórico (nada é apagado)."""
    agora = datetime.utcnow()
    ativas = db.exec(
        select(Notificacao).where(
            Notificacao.usuario_id == user.id,
            Notificacao.arquivada_em.is_(None),
        )
    ).all()
    for n in ativas:
        n.arquivada_em = agora
        if n.lida_em is None:
            n.lida_em = agora
        db.add(n)
    if ativas:
        db.commit()
    return resumo_notificacoes(db=db, user=user)


@router.post("/notificacoes/historico/limpar", response_model=NotificacoesResumo)
def limpar_historico(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user_senha_ok),
):
    """Remove definitivamente as notificações já arquivadas do usuário."""
    arquivadas = db.exec(
        select(Notificacao).where(
            Notificacao.usuario_id == user.id,
            Notificacao.arquivada_em.is_not(None),
        )
    ).all()
    for n in arquivadas:
        db.delete(n)
    if arquivadas:
        db.commit()
    return resumo_notificacoes(db=db, user=user)


@router.get("/notificacoes/destinatarios", response_model=DestinatariosOut)
def listar_destinatarios(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user_senha_ok),
):
    """Lista usuários ativos e laboratórios para o envio de mensagens (admin)."""
    _exigir_admin(user)

    usuarios = db.exec(
        select(User).where(User.is_active == True).order_by(User.nome, User.username)  # noqa: E712
    ).all()
    labs = {
        lab.id: lab
        for lab in db.exec(select(Laboratorio)).all()
    }
    contagem: dict[int, int] = {}
    for u in usuarios:
        if u.laboratorio_id:
            contagem[u.laboratorio_id] = contagem.get(u.laboratorio_id, 0) + 1

    return DestinatariosOut(
        usuarios=[
            DestinatarioOut(
                id=u.id or 0,
                nome=u.nome or u.username,
                username=u.username,
                laboratorio_id=u.laboratorio_id,
                laboratorio_nome=(labs.get(u.laboratorio_id).nome if u.laboratorio_id in labs else ""),
                is_superuser=u.is_superuser,
                is_active=u.is_active,
            )
            for u in usuarios
        ],
        laboratorios=[
            LaboratorioDestinatarioOut(
                id=lab_id,
                nome=labs[lab_id].nome if lab_id in labs else f"Laboratório #{lab_id}",
                total_usuarios=total,
            )
            for lab_id, total in sorted(contagem.items())
        ],
    )


@router.post("/notificacoes/enviar", response_model=dict, status_code=status.HTTP_201_CREATED)
def enviar_notificacao(
    dados: EnviarNotificacaoIn,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_user_senha_ok),
):
    """Envio manual de mensagem por administradores para usuários/laboratórios."""
    _exigir_admin(admin)

    destinatarios: dict[int, User] = {}

    if dados.todos:
        for u in db.exec(select(User).where(User.is_active == True)).all():  # noqa: E712
            if u.id:
                destinatarios[u.id] = u

    if dados.grupos:
        grupos = {g.strip().lower() for g in dados.grupos}
        if "laboratorios" in grupos:
            for u in db.exec(
                select(User).where(
                    User.is_active == True,  # noqa: E712
                    User.laboratorio_id.is_not(None),
                )
            ).all():
                if u.id:
                    destinatarios[u.id] = u

    if dados.laboratorios_ids:
        ids = {int(i) for i in dados.laboratorios_ids if i}
        for u in db.exec(
            select(User).where(
                User.is_active == True,  # noqa: E712
                User.laboratorio_id.in_(ids),
            )
        ).all():
            if u.id:
                destinatarios[u.id] = u

    if dados.usuarios_ids:
        ids = {int(i) for i in dados.usuarios_ids if i}
        for u in db.exec(
            select(User).where(User.id.in_(ids), User.is_active == True)  # noqa: E712
        ).all():
            if u.id:
                destinatarios[u.id] = u

    if not destinatarios:
        raise HTTPException(
            status_code=400,
            detail="Selecione ao menos um destinatário para enviar a notificação.",
        )

    remetente = admin.nome or admin.username
    agora = datetime.utcnow()
    criadas = 0
    for u in destinatarios.values():
        db.add(
            Notificacao(
                usuario_id=u.id,
                tipo="mensagem_admin",
                titulo=dados.titulo.strip(),
                mensagem=dados.mensagem.strip(),
                dados_json=json.dumps(
                    {
                        "remetente": remetente,
                        "destinatarios": len(destinatarios),
                    },
                    ensure_ascii=False,
                ),
                remetente_nome=remetente,
                criado_em=agora,
            )
        )
        criadas += 1
    db.commit()

    return {
        "ok": True,
        "total": criadas,
        "mensagem": f"Notificação enviada para {criadas} usuário(s).",
    }
