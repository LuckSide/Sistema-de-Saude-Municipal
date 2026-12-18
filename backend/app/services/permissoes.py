"""Matriz de permissões (RBAC granular).

Fonte única da hierarquia telas → subtelas no backend. O pai implica os
filhos (payloads antigos com só o pai continuam valendo). Ações são
opt-in: sem registro em `User.acoes`, tela concedida = todas as ações
(comportamento legado).
"""

import json

from fastapi import Depends, HTTPException

# NOTA: get_user_ok é importado dentro das factories (import circular:
# core.deps -> services.users -> este módulo).

ACOES_VALIDAS = ("ver", "criar", "editar", "excluir")

# subtela -> módulo pai (pai implica filhas)
PAI_DE: dict[str, str] = {
    "dash_indicadores": "tfd",
    "tfd_resumo": "tfd",
    "tfd_viagens": "tfd",
    "tfd_viagens_passadas": "tfd",
    "tfd_pacientes": "tfd",
    "documentos_pacientes": "tfd",
    "tfd_exames": "tfd",
    "tfd_catalogo": "tfd",
    "tfd_destinos": "tfd",
    "tfd_frota": "tfd",
    "tfd_frota_gestao": "tfd",
    "tfd_motoristas": "tfd",
    "tfd_faturamento": "tfd",
    "tfd_medico": "tfd",
    "tfd_fila_lancamento": "tfd",
    "tfd_agenda": "tfd",
    "tfd_agendamentos": "tfd",
    "tfd_relatorio_agendados": "tfd",
    "lab_marcacao": "lab",
    "lab_fila": "lab",
    "lab_agenda": "lab",
    "lab_vagas": "lab",
    "lab_audit": "lab",
    "lab_auditoria_laudos": "lab",
    "lab_portal": "lab",
    "lab_faturamento": "lab",
    "lab_sigtap": "lab",
    "lab_recepcao": "lab",
    "lab_orcamento": "lab",
    "cfg_geral": "integracoes",
    "cfg_filas": "integracoes",
    "cfg_importar": "integracoes",
    "cfg_pec": "integracoes",
    "cfg_rnds": "integracoes",
    "cfg_rmds": "integracoes",
    "cfg_whatsapp": "integracoes",
    "cfg_exames": "integracoes",
    "cfg_medicos": "integracoes",
    "cfg_unidades": "integracoes",
    "cfg_laboratorios": "integracoes",
    "cfg_dados": "integracoes",
    "cfg_backup": "integracoes",
    "faturamento_bpa": "apac",
    "producao_ambulatorial": "apac",
    "apac_solicitacao": "apac",
    "apac_regulacao": "apac",
    "apac_faturamento": "apac",
    "oxigenio_estoque": "oxigenio",
    "oxigenio_equipamentos": "oxigenio",
    "oxigenio_emprestimos": "oxigenio",
    "oxigenio_empresas": "oxigenio",
    "oxigenio_relatorios": "oxigenio",
    "farmacia_estoque": "farmacia",
    "farmacia_validade": "farmacia",
    "farmacia_links": "farmacia",
    "farmacia_insumos": "farmacia",
}

PAIS = ("dashboard", "tfd", "lab", "apac", "aps", "oxigenio", "farmacia", "usuarios", "auditoria", "admin_tickets", "integracoes")

TODAS_TELAS = frozenset(list(PAI_DE) + list(PAI_DE.values()) + list(PAIS))

# Telas exclusivas: o pai NÃO implica a filha (ex: perfil Médico e Lançamento Restrito
# exigem concessão explícita).
EXCLUSIVAS = frozenset({
    "tfd_medico",
    "tfd_fila_lancamento",
    "tfd_viagens_passadas",
    "apac_regulacao",
    "lab_recepcao",
    "auditoria",
    "cfg_backup",
    "cfg_geral",
    "admin_tickets",
})


def telas_list(user) -> list[str]:
    return [t.strip() for t in (user.telas or "").split(",") if t.strip()]


def acoes_map(user) -> dict[str, list[str]]:
    """{codigo: [acoes]} sanitizado. Ausente = sem restrição (legado)."""
    try:
        raw = json.loads(getattr(user, "acoes", None) or "{}")
    except Exception:
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, list[str]] = {}
    for k, v in raw.items():
        if k in TODAS_TELAS and isinstance(v, list):
            out[k] = [a for a in v if a in ACOES_VALIDAS]
    return out


def tem_tela(user, codigo: str) -> bool:
    if bool(getattr(user, "is_superuser", False)):
        return True
    proprias = telas_list(user)
    if codigo in proprias:
        return True
    if codigo in EXCLUSIVAS:
        return False
    pai = PAI_DE.get(codigo)
    if bool(pai) and pai in proprias:
        return True
    return False


def tem_acao(user, codigo: str, acao: str) -> bool:
    if bool(getattr(user, "is_superuser", False)):
        return True
    mapa = acoes_map(user)
    atual = mapa.get(codigo)
    if atual is None and codigo not in EXCLUSIVAS:
        pai = PAI_DE.get(codigo)
        atual = mapa.get(pai) if pai else None
    if atual is None:
        return True  # sem registro = tudo permitido (compat)
    return acao in atual


def validar_acoes(raw) -> dict[str, list[str]]:
    """Valida payload {codigo: [acoes]} p/ gravar. Resiliente e seguro."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("acoes inválidas (use {tela: [ver, criar, editar, excluir]})")
    out: dict[str, list[str]] = {}
    for k, v in raw.items():
        if k not in TODAS_TELAS:
            continue
        if not isinstance(v, list):
            continue
        out[k] = [a for a in v if a in ACOES_VALIDAS]
    return out


def need_perm(codigo: str, *acoes: str):
    """Guarda tela (+ ações). Ex: need_perm("tfd_viagens", "criar")."""
    from app.core.deps import get_current_user_senha_ok as get_user_ok
    from app.models.user import User

    def check(user: User = Depends(get_user_ok)) -> User:
        if not tem_tela(user, codigo):
            raise HTTPException(status_code=403, detail=f"Sem acesso a {codigo}")
        for a in acoes:
            if not tem_acao(user, codigo, a):
                raise HTTPException(status_code=403, detail=f"Sem permissão '{a}' em {codigo}")
        return user

    return check


def need_any_perm(*codigos: str, acoes: tuple[str, ...] = ()):
    """Guarda OU entre telas (ex: agenda visível p/ lab_agenda ou lab_vagas).

    Com acoes, a ação é exigida na tela que concedeu o acesso.
    """

    from app.core.deps import get_current_user_senha_ok as get_user_ok
    from app.models.user import User

    def check(user: User = Depends(get_user_ok)) -> User:
        for c in codigos:
            if tem_tela(user, c) and all(tem_acao(user, c, a) for a in acoes):
                return user
        raise HTTPException(status_code=403, detail="Sem acesso")

    return check


STATUS_NAO_CANCELAVEIS = frozenset({
    "realizado",
    "coletado",
    "faturado",
    "concluido",
    "concluído",
})


def eh_criador_pedido(user, obj) -> bool:
    """Verifica se o usuário atual lançou o pedido (por ID ou nome/username)."""
    uid = getattr(user, "id", None)
    criado_por_id = getattr(obj, "criado_por_id", None)
    if uid is not None and criado_por_id is not None:
        return int(criado_por_id) == int(uid)
    alvo = (
        getattr(obj, "criado_por", None)
        or getattr(obj, "agendado_por", None)
        or ""
    ).strip().lower()
    if not alvo:
        return False
    candidatos = {
        (getattr(user, "nome", "") or "").strip().lower(),
        (getattr(user, "username", "") or "").strip().lower(),
    }
    candidatos.discard("")
    return alvo in candidatos


def mensagem_paciente_inapto_lancamento(pac) -> str | None:
    """Motivo pelo qual NÃO se pode lançar pedido para o paciente, ou None.

    Óbito, mudança de município e cadastro inativo bloqueiam o lançamento
    (a mensagem traz o rótulo + o motivo cadastral). ``mudanca_territorio``
    (saída da área da equipe no PEC) NÃO bloqueia: o paciente segue no
    município e só precisa de revisão do vínculo.
    """
    if pac is None:
        return None
    sit = (getattr(pac, "situacao_cadastral", None) or "ativo").strip().lower()
    if getattr(pac, "data_obito", None):
        sit = "obito"
    rotulos = {
        "obito": "em óbito",
        "mudanca_municipio": "com mudança de município",
        "inativo": "inativo",
    }
    if sit not in rotulos:
        return None
    motivo = (getattr(pac, "motivo_situacao", "") or "").strip()
    msg = f"Não é possível lançar pedido para este paciente: cadastro {rotulos[sit]}"
    if motivo:
        msg += f" — {motivo}"
    msg += ". Regularize/reative o cadastro do paciente antes de lançar o pedido."
    return msg


def validar_paciente_para_lancamento(pac) -> None:
    """400 com o motivo cadastral quando o paciente não pode receber pedido."""
    msg = mensagem_paciente_inapto_lancamento(pac)
    if msg:
        raise HTTPException(400, msg)


def pode_cancelar_pedido(
    user,
    obj,
    *,
    telas_gestao: tuple[str, ...],
    telas_criador: tuple[str, ...] = (),
    status_pendentes_criador: frozenset[str] = frozenset({"aguardando", "na_fila", "pendente", ""}),
    status_nao_cancelaveis: frozenset[str] = STATUS_NAO_CANCELAVEIS,
    verificar_unidade: bool = True,
    verificar_laboratorio: bool = True,
) -> None:
    """Valida RBAC, escopo (unidade/laboratório) e status para cancelamento de pedido.

    Permite cancelamento quando:
    - O pedido NÃO está em status concluído/realizado/coletado/faturado (senão 400).
    - O usuário é superuser ou possui `editar`/`excluir` em alguma das `telas_gestao`
      (respeitando escopo de unidade/laboratório).
    - OU o usuário é o criador do pedido (com acesso a `telas_gestao + telas_criador`)
      e o pedido ainda está em status pendente (`status_pendentes_criador`).
    """
    status_atual = (getattr(obj, "status", "") or "").strip().lower()
    if getattr(obj, "faturado", False) or status_atual in status_nao_cancelaveis:
        raise HTTPException(
            status_code=400,
            detail=f"Não é permitido cancelar pedido com status '{getattr(obj, 'status', '') or 'faturado'}'.",
        )

    is_super = bool(getattr(user, "is_superuser", False))
    pode_terceiros = bool(getattr(user, "gerenciar_lancamentos_terceiros", False))
    if not is_super and not pode_terceiros:
        user_uid = getattr(user, "unidade_saude_id", None)
        obj_uid = getattr(obj, "unidade_saude_id", None)
        if verificar_unidade and user_uid and obj_uid and int(obj_uid) != int(user_uid):
            raise HTTPException(
                status_code=403,
                detail="Sem permissão para cancelar solicitações originadas em outra unidade de saúde.",
            )
        user_lid = getattr(user, "laboratorio_id", None)
        obj_lid = getattr(obj, "laboratorio_id", None)
        if verificar_laboratorio and user_lid and obj_lid and int(obj_lid) != int(user_lid):
            raise HTTPException(
                status_code=403,
                detail="Acesso não autorizado para solicitações de outro laboratório.",
            )

    if is_super:
        return

    tem_gestao = any(
        tem_tela(user, t) and (tem_acao(user, t, "editar") or tem_acao(user, t, "excluir"))
        for t in telas_gestao
    )
    if tem_gestao:
        return

    telas_acesso = telas_gestao + telas_criador
    tem_acesso_criador = any(tem_tela(user, t) for t in telas_acesso)
    if pode_terceiros and tem_acesso_criador:
        return
    if tem_acesso_criador and eh_criador_pedido(user, obj):
        if status_atual not in status_pendentes_criador:
            raise HTTPException(
                status_code=400,
                detail=f"Somente pedidos pendentes podem ser cancelados pelo solicitante (status atual: '{getattr(obj, 'status', '')}').",
            )
        return

    raise HTTPException(
        status_code=403,
        detail="Sem permissão para cancelar este pedido.",
    )


def exige_sem_retroativo(user, valor, mudou: bool = True) -> None:
    """Trava lançamentos retroativos (data < hoje) salvo permite_retroativo=True ou superuser."""
    from datetime import date as _date, datetime as _datetime

    from app.core.datas import hoje_local

    if not mudou or valor is None:
        return
    if isinstance(valor, _datetime):
        dt = valor.date()
    elif isinstance(valor, _date):
        dt = valor
    elif isinstance(valor, str):
        s = valor.strip()[:10]
        if not s:
            return
        try:
            dt = _date.fromisoformat(s)
        except ValueError:
            return
    else:
        return

    if dt >= hoje_local():
        return
    if bool(getattr(user, "is_superuser", False)):
        return
    if bool(getattr(user, "permite_retroativo", True)):
        return
    raise HTTPException(
        status_code=403,
        detail="Seu usuário está bloqueado para lançamentos retroativos (data anterior a hoje).",
    )
