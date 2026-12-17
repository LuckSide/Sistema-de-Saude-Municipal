from datetime import datetime
import json
import secrets

from sqlmodel import Session, select
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.core.security import (
    SENHA_MIN_CARACTERES,
    hash_password,
    validar_forca_senha,
    verify_password,
)
from app.models.audit import AuditLog
from app.models.user import (
    PerfilUsuarioTemplate,
    User,
    UsuarioCboBloqueado,
    UsuarioMedico,
    UsuarioTipoFila,
    UsuarioTipoMarcacaoDireta,
    UsuarioUnidade,
)
from app.schemas import (
    PerfilTemplateCreate,
    PerfilTemplateOut,
    PerfilTemplateUpdate,
    UserCreate,
    UserUpdate,
    UsuarioConfigBaseOut,
)
from app.services.permissoes import TODAS_TELAS, acoes_map, validar_acoes

TELAS_VALIDAS = set(TODAS_TELAS)

SENHA_MIN = SENHA_MIN_CARACTERES

# Trava de LANÇAMENTO (não de visualização) de tipos de fila TFD.
# A fila de espera continua livre para consulta/busca por código ou nome do
# paciente; o bloqueio vale apenas para criar novos pedidos nesses tipos.
TIPOS_FILA_LANCAMENTO_BLOQUEADOS_IDS: frozenset[int] = frozenset(
    {4, 6, 16, 17, 18, 19, 20, 23, 24, 26, 73}
)
TIPOS_FILA_LANCAMENTO_BLOQUEADOS_NOMES: tuple[str, ...] = (
    "ULTRASSONOGRAFIA",
    "CONSULTAS ESPECIALIZADAS",
    "RESSONÂNCIA MAGNÉTICA",
    "MAMOGRAFIA E MASTOLOGIA",
    "TOMOGRAFIA",
    "EXAMES CARDIOLOGICOS",
    "CINTILOGRAFIA",
    "DENSITOMETRIA OSSEA",
    "EXAMES UROLOGICOS",
    "ESPIROMETRIA",
    "ELETROCARDIOGRAMA",
)

# Isenções nominais da trava de lançamento (regulação/TFD).
USUARIOS_ISENTOS_TRAVA_LANCAMENTO_IDS: frozenset[int] = frozenset({446, 448, 459})
USUARIOS_ISENTOS_TRAVA_LANCAMENTO_USERNAMES: frozenset[str] = frozenset(
    {"daniel", "erica", "joice.oliveira"}
)


def _normalizar_nome_tipo_fila(nome: str | None) -> str:
    """Chave de comparação de nome de tipo de fila (sem acento, maiúscula)."""
    import unicodedata

    texto = unicodedata.normalize("NFKD", str(nome or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return " ".join(texto.upper().split())


_TIPOS_FILA_LANCAMENTO_BLOQUEADOS_NOMES_NORM: frozenset[str] = frozenset(
    _normalizar_nome_tipo_fila(n) for n in TIPOS_FILA_LANCAMENTO_BLOQUEADOS_NOMES
)


def usuario_isento_trava_lancamento_fila(user: User | None) -> bool:
    """True quando o usuário pode lançar os tipos bloqueados.

    Isentos: superusuários, os nomes da regulação/TFD (Daniel, Erica e Joice)
    e contas sem acesso à tela de fila de exames (ex.: perfil somente de
    lançamento PSF ou acesso apenas laboratorial).
    """
    if not user:
        return True
    if bool(getattr(user, "is_superuser", False)):
        return True
    try:
        uid = int(getattr(user, "id", 0) or 0)
    except (TypeError, ValueError):
        uid = 0
    if uid in USUARIOS_ISENTOS_TRAVA_LANCAMENTO_IDS:
        return True
    username = (getattr(user, "username", "") or "").strip().lower()
    if username in USUARIOS_ISENTOS_TRAVA_LANCAMENTO_USERNAMES:
        return True
    from app.services.permissoes import tem_tela

    return not tem_tela(user, "tfd_exames")


def tipos_fila_lancamento_bloqueados_usuario(
    user: User | None,
) -> tuple[list[int], list[str]]:
    """IDs e nomes bloqueados para lançamento; listas vazias quando isento."""
    if usuario_isento_trava_lancamento_fila(user):
        return [], []
    return sorted(TIPOS_FILA_LANCAMENTO_BLOQUEADOS_IDS), list(
        TIPOS_FILA_LANCAMENTO_BLOQUEADOS_NOMES
    )


def tipo_fila_bloqueado_para_lancamento(
    db: Session,
    user: User | None,
    *,
    fila_id: int | None = None,
    tipo_fila_nome: str | None = None,
) -> bool:
    """True quando o tipo de fila informado está bloqueado para lançamento."""
    if usuario_isento_trava_lancamento_fila(user):
        return False
    if fila_id is not None:
        try:
            if int(fila_id) in TIPOS_FILA_LANCAMENTO_BLOQUEADOS_IDS:
                return True
        except (TypeError, ValueError):
            pass
    nome_norm = _normalizar_nome_tipo_fila(tipo_fila_nome)
    if nome_norm in _TIPOS_FILA_LANCAMENTO_BLOQUEADOS_NOMES_NORM:
        return True
    if nome_norm and any(
        f" {bloqueado} " in f" {nome_norm} "
        for bloqueado in _TIPOS_FILA_LANCAMENTO_BLOQUEADOS_NOMES_NORM
    ):
        # Ex.: "ULTRASSONOGRAFIA ABDOMINAL" continua sendo o tipo bloqueado.
        return True
    tf_id = _resolver_tipo_fila_id(db, fila_id=fila_id, tipo_fila_nome=tipo_fila_nome)
    return tf_id is not None and int(tf_id) in TIPOS_FILA_LANCAMENTO_BLOQUEADOS_IDS


def validar_lancamento_tipo_fila_bloqueado(
    db: Session,
    user: User | None,
    *,
    fila_id: int | None = None,
    tipo_fila_nome: str | None = None,
) -> None:
    """Bloqueia a CRIAÇÃO de pedidos nos tipos travados (403), sem afetar a consulta."""
    if not tipo_fila_bloqueado_para_lancamento(
        db, user, fila_id=fila_id, tipo_fila_nome=tipo_fila_nome
    ):
        return
    from fastapi import HTTPException

    raise HTTPException(
        status_code=403,
        detail=(
            "Este tipo de fila está bloqueado para lançamento. "
            "Os pedidos existentes continuam disponíveis para consulta na fila de espera."
        ),
    )


def telas_to_str(telas: list[str]) -> str:
    limpas = sorted({t.strip() for t in telas if t.strip()})
    desconhecidas = [t for t in limpas if t not in TELAS_VALIDAS]
    if desconhecidas:
        raise ValueError(f"tela desconhecida: {', '.join(desconhecidas)}")
    return ",".join(limpas)


def telas_to_list(raw: str) -> list[str]:
    return [t for t in (raw or "").split(",") if t]


def ids_medicos_especificos_usuario(db: Session, usuario_id: int | None) -> list[int]:
    """IDs dos médicos autorizados explicitamente para a conta (N:N usuarios_medicos)."""
    if not usuario_id:
        return []
    try:
        vinculos = db.exec(
            select(UsuarioMedico).where(UsuarioMedico.usuario_id == int(usuario_id))
        ).all()
    except Exception:
        return []
    return sorted({int(v.medico_id) for v in vinculos if v.medico_id})


def _normalizar_cbo(codigo: str | None) -> str:
    """Normaliza um CBO para apenas dígitos (ex.: '2251-25' -> '225125')."""
    return "".join(c for c in str(codigo or "") if c.isdigit())


def ids_cbos_bloqueados_usuario(db: Session, usuario_id: int | None) -> list[str]:
    """Códigos de CBO bloqueados explicitamente para a conta (N:N)."""
    if not usuario_id:
        return []
    try:
        vinculos = db.exec(
            select(UsuarioCboBloqueado).where(
                UsuarioCboBloqueado.usuario_id == int(usuario_id)
            )
        ).all()
    except Exception:
        return []
    return sorted({_normalizar_cbo(v.cbo_codigo) for v in vinculos if v.cbo_codigo})


def cbos_bloqueados_usuario(db: Session, user: User | None) -> set[str] | None:
    """CBOs bloqueados para a conta ou None quando a trava de CBO está inativa.

    Superusuários são irrestritos. Contas sem a trava continuam sem bloqueio.
    """
    if not user or getattr(user, "is_superuser", False):
        return None
    if not getattr(user, "restringir_cbos", False):
        return None
    return set(ids_cbos_bloqueados_usuario(db, getattr(user, "id", None)))


def _validar_cbos_bloqueados(db: Session, cbos: list[str] | None) -> list[str]:
    """Normaliza e valida a lista de CBOs bloqueados.

    Aceita CBOs conhecidos no cadastro (Especialidade/Médicos) ou qualquer
    código de 6 dígitos.
    """
    from app.models.cadastros_saude import Medico
    from app.models.tfd import Especialidade

    limpos = sorted({_normalizar_cbo(c) for c in (cbos or []) if _normalizar_cbo(c)})
    if not limpos:
        return []
    conhecidos = {
        _normalizar_cbo(c)
        for c in db.exec(select(Especialidade.codigo_cbo)).all()
        if c
    }
    conhecidos |= {
        _normalizar_cbo(c)
        for c in db.exec(select(Medico.cbo_codigo)).all()
        if c
    }
    invalidos = [
        c for c in limpos if c not in conhecidos and not (len(c) == 6 and c.isdigit())
    ]
    if invalidos:
        raise ValueError(
            "CBO bloqueado inválido: " + ", ".join(invalidos)
        )
    return limpos


def _sincronizar_cbos_bloqueados_usuario(
    db: Session, usuario_id: int, cbos: list[str]
) -> None:
    atuais = db.exec(
        select(UsuarioCboBloqueado).where(
            UsuarioCboBloqueado.usuario_id == int(usuario_id)
        )
    ).all()
    for vinculo in atuais:
        db.delete(vinculo)
    db.flush()
    for codigo in sorted({_normalizar_cbo(c) for c in cbos if _normalizar_cbo(c)}):
        db.add(
            UsuarioCboBloqueado(usuario_id=int(usuario_id), cbo_codigo=codigo)
        )


def medicos_autorizados_usuario(db: Session, user: User | None) -> set[int] | None:
    """Retorna o conjunto de médicos permitidos ou None quando não há restrição.

    Combina a trava por médicos específicos com a trava por CBO: quando só a
    lista de médicos está ativa, governa essa lista; quando só o bloqueio por
    CBO está ativo, todos os médicos são permitidos exceto os de CBO bloqueado.
    Superusuários e contas sem qualquer trava continuam vendo todos os médicos.
    """
    if not user or getattr(user, "is_superuser", False):
        return None
    restringe_medicos = bool(
        getattr(user, "restringir_medicos_especificos", False)
    )
    bloqueados = cbos_bloqueados_usuario(db, user)
    if not restringe_medicos and bloqueados is None:
        return None

    from app.models.cadastros_saude import Medico

    def _cbo_permitido(m: Medico) -> bool:
        return not bloqueados or _normalizar_cbo(m.cbo_codigo) not in bloqueados

    if not restringe_medicos:
        # Só a trava de CBO: todos os médicos, exceto os de CBO bloqueado.
        return {
            int(m.id)
            for m in db.exec(select(Medico)).all()
            if m.id is not None and _cbo_permitido(m)
        }

    permitidos = set(ids_medicos_especificos_usuario(db, getattr(user, "id", None)))
    if bloqueados:
        meds = db.exec(select(Medico).where(Medico.id.in_(permitidos))).all() if permitidos else []
        permitidos = {int(m.id) for m in meds if m.id is not None and _cbo_permitido(m)}
    return permitidos


def _validar_medicos_especificos_ids(db: Session, ids: list[int] | None) -> list[int]:
    if not ids:
        return []
    from app.models.cadastros_saude import Medico

    limpos = sorted({int(i) for i in ids if i is not None})
    if not limpos:
        return []
    existentes = {
        int(m.id)
        for m in db.exec(select(Medico).where(Medico.id.in_(limpos))).all()
    }
    faltantes = [i for i in limpos if i not in existentes]
    if faltantes:
        raise ValueError("médico autorizado não encontrado")
    return limpos


def _sincronizar_medicos_usuario(db: Session, usuario_id: int, ids: list[int]) -> None:
    atuais = db.exec(
        select(UsuarioMedico).where(UsuarioMedico.usuario_id == int(usuario_id))
    ).all()
    for vinculo in atuais:
        db.delete(vinculo)
    db.flush()
    for medico_id in sorted({int(i) for i in ids}):
        db.add(UsuarioMedico(usuario_id=int(usuario_id), medico_id=medico_id))


def ids_unidades_autorizadas_usuario(db: Session, user_or_id) -> list[int]:
    """IDs das unidades/PSFs autorizados para o usuário (N:N usuarios_unidades com fallback para unidade_saude_id)."""
    if user_or_id is None:
        return []
    uid_usuario = getattr(user_or_id, "id", None) if not isinstance(user_or_id, int) else user_or_id
    fallback_uid = None if isinstance(user_or_id, int) else getattr(user_or_id, "unidade_saude_id", None)
    if uid_usuario:
        try:
            vinculos = db.exec(
                select(UsuarioUnidade).where(UsuarioUnidade.usuario_id == int(uid_usuario))
            ).all()
            ids = sorted({int(v.unidade_saude_id) for v in vinculos if v.unidade_saude_id})
            if ids:
                return ids
        except Exception:
            pass
    return [int(fallback_uid)] if fallback_uid else []


def _validar_unidades_autorizadas_ids(db: Session, ids: list[int] | None) -> list[int]:
    if not ids:
        return []
    from app.models.cadastros_saude import UnidadeSaude

    limpos = sorted({int(i) for i in ids if i is not None})
    if not limpos:
        return []
    existentes = {
        int(u.id)
        for u in db.exec(select(UnidadeSaude).where(UnidadeSaude.id.in_(limpos))).all()
    }
    faltantes = [i for i in limpos if i not in existentes]
    if faltantes:
        raise ValueError("unidade de saúde autorizada não encontrada")
    return limpos


def _sincronizar_unidades_usuario(db: Session, usuario_id: int, ids: list[int]) -> None:
    atuais = db.exec(
        select(UsuarioUnidade).where(UsuarioUnidade.usuario_id == int(usuario_id))
    ).all()
    for vinculo in atuais:
        db.delete(vinculo)
    db.flush()
    for unidade_id in sorted({int(i) for i in ids}):
        db.add(UsuarioUnidade(usuario_id=int(usuario_id), unidade_saude_id=unidade_id))


def ids_tipos_marcacao_usuario(db: Session, usuario_id: int | None) -> list[int]:
    """IDs dos tipos de marcação direta autorizados para a conta (N:N)."""
    if not usuario_id:
        return []
    try:
        vinculos = db.exec(
            select(UsuarioTipoMarcacaoDireta).where(
                UsuarioTipoMarcacaoDireta.usuario_id == int(usuario_id)
            )
        ).all()
    except Exception:
        return []
    return sorted({int(v.tipo_marcacao_id) for v in vinculos if v.tipo_marcacao_id})


def tipos_marcacao_autorizados_usuario(
    db: Session, user: User | None
) -> set[int] | None:
    """Retorna os tipos de marcação direta permitidos ou None quando não há trava.

    Superusuários e contas sem a trava continuam vendo todos os tipos.
    """
    if not user or getattr(user, "is_superuser", False):
        return None
    if not getattr(user, "restringir_tipos_marcacao_direta", False):
        return None
    return set(ids_tipos_marcacao_usuario(db, getattr(user, "id", None)))


def _validar_tipos_marcacao_ids(db: Session, ids: list[int] | None) -> list[int]:
    if not ids:
        return []
    from app.models.lab_fase6 import LabTipoMarcacaoDireta

    limpos = sorted({int(i) for i in ids if i is not None})
    if not limpos:
        return []
    existentes = {
        int(t.id)
        for t in db.exec(
            select(LabTipoMarcacaoDireta).where(LabTipoMarcacaoDireta.id.in_(limpos))
        ).all()
    }
    faltantes = [i for i in limpos if i not in existentes]
    if faltantes:
        raise ValueError("tipo de marcação direta autorizado não encontrado")
    return limpos


def _sincronizar_tipos_marcacao_usuario(
    db: Session, usuario_id: int, ids: list[int]
) -> None:
    atuais = db.exec(
        select(UsuarioTipoMarcacaoDireta).where(
            UsuarioTipoMarcacaoDireta.usuario_id == int(usuario_id)
        )
    ).all()
    for vinculo in atuais:
        db.delete(vinculo)
    db.flush()
    for tipo_id in sorted({int(i) for i in ids}):
        db.add(
            UsuarioTipoMarcacaoDireta(
                usuario_id=int(usuario_id), tipo_marcacao_id=tipo_id
            )
        )


def _is_tipo_fila_lab(tf) -> bool:
    return str(getattr(tf, "tipo_fila", "") or "").strip().upper() == "EXAME_LABORATORIAL"


def ids_tipos_fila_usuario(
    db: Session, usuario_id: int | None, categoria: str | None = None
) -> list[int]:
    """IDs dos tipos de fila (TFD ou Lab) autorizados para a conta (N:N).

    `categoria`: 'tfd' (não laboratoriais), 'lab' (EXAME_LABORATORIAL) ou None (todos).
    """
    if not usuario_id:
        return []
    try:
        from app.models.tfd import TipoFila

        vinculos = db.exec(
            select(UsuarioTipoFila).where(
                UsuarioTipoFila.usuario_id == int(usuario_id)
            )
        ).all()
        ids_brutos = sorted({int(v.tipo_fila_id) for v in vinculos if v.tipo_fila_id})
        if not ids_brutos or categoria is None:
            return ids_brutos
        tipos = db.exec(select(TipoFila).where(TipoFila.id.in_(ids_brutos))).all()
        if categoria == "lab":
            return sorted({int(t.id) for t in tipos if t.id and _is_tipo_fila_lab(t)})
        if categoria == "tfd":
            return sorted({int(t.id) for t in tipos if t.id and not _is_tipo_fila_lab(t)})
        return ids_brutos
    except Exception:
        return []


def tipos_fila_tfd_autorizados_usuario(
    db: Session, user: User | None
) -> set[int] | None:
    """Retorna IDs de TipoFila (TFD/procedimentos) permitidos ou None quando irrestrito."""
    if not user or getattr(user, "is_superuser", False):
        return None
    if not getattr(user, "restringir_tipos_fila_tfd", False):
        return None
    return set(ids_tipos_fila_usuario(db, getattr(user, "id", None), "tfd"))


def tipos_fila_lab_autorizados_usuario(
    db: Session, user: User | None
) -> set[int] | None:
    """Retorna IDs de TipoFila (Exames de sangue/Lab) permitidos ou None quando irrestrito."""
    if not user or getattr(user, "is_superuser", False):
        return None
    if not getattr(user, "restringir_tipos_fila_lab", False):
        return None
    return set(ids_tipos_fila_usuario(db, getattr(user, "id", None), "lab"))


def _resolver_tipo_fila_id(
    db: Session, fila_id: int | None = None, tipo_fila_nome: str | None = None
) -> int | None:
    from app.models.tfd import TipoFila

    if fila_id is not None:
        tf = db.get(TipoFila, int(fila_id))
        if tf and tf.id is not None:
            return int(tf.id)
    nome = (tipo_fila_nome or "").strip()
    if nome:
        tf = db.exec(
            select(TipoFila).where(TipoFila.nome == nome.upper())
        ).first()
        if not tf:
            for cand in db.exec(select(TipoFila)).all():
                if (cand.nome or "").strip().upper() == nome.upper():
                    tf = cand
                    break
        if tf and tf.id is not None:
            return int(tf.id)
    return None


def validar_acesso_tipo_fila_tfd(
    db: Session,
    user: User | None,
    *,
    fila_id: int | None = None,
    tipo_fila_nome: str | None = None,
) -> None:
    """Garante que o usuário possa operar/liberar o tipo de fila TFD; senão 403."""
    autorizados = tipos_fila_tfd_autorizados_usuario(db, user)
    if autorizados is None:
        return
    from fastapi import HTTPException

    tf_id = _resolver_tipo_fila_id(db, fila_id=fila_id, tipo_fila_nome=tipo_fila_nome)
    if tf_id is not None and tf_id in autorizados:
        return
    raise HTTPException(
        status_code=403,
        detail="Usuário sem permissão para lançar ou liberar este tipo de fila de procedimentos.",
    )


def validar_acesso_tipo_fila_lab(
    db: Session,
    user: User | None,
    *,
    fila_id: int | None = None,
    tipo_fila_nome: str | None = None,
) -> None:
    """Garante que o usuário possa operar/liberar o tipo de fila Lab; senão 403."""
    autorizados = tipos_fila_lab_autorizados_usuario(db, user)
    if autorizados is None:
        return
    from fastapi import HTTPException

    tf_id = _resolver_tipo_fila_id(db, fila_id=fila_id, tipo_fila_nome=tipo_fila_nome)
    if tf_id is not None and tf_id in autorizados:
        return
    raise HTTPException(
        status_code=403,
        detail="Usuário sem permissão para visualizar ou liberar este tipo de fila de laboratório.",
    )


def condicao_filtro_tipos_fila(
    db: Session,
    autorizados_ids: set[int] | None,
    col_fila_id,
    col_tipo_fila,
):
    """Retorna condição SQLAlchemy para restringir uma query aos TipoFila autorizados."""
    if autorizados_ids is None:
        return None
    from sqlalchemy import false as sa_false, func as sa_func, or_

    if not autorizados_ids:
        return sa_false()
    from app.models.tfd import TipoFila

    tipos = db.exec(select(TipoFila).where(TipoFila.id.in_(autorizados_ids))).all()
    conds = [col_fila_id.in_(autorizados_ids)]
    for tf in tipos:
        nome = (getattr(tf, "nome", "") or "").strip().upper()
        if nome:
            conds.append(sa_func.upper(sa_func.trim(col_tipo_fila)) == nome)
    return or_(*conds)


def _validar_tipos_fila_ids(
    db: Session, ids: list[int] | None, *, categoria: str
) -> list[int]:
    if not ids:
        return []
    from app.models.tfd import TipoFila

    limpos = sorted({int(i) for i in ids if i is not None})
    if not limpos:
        return []
    encontrados = db.exec(select(TipoFila).where(TipoFila.id.in_(limpos))).all()
    existentes = {int(t.id): t for t in encontrados if t.id is not None}
    faltantes = [i for i in limpos if i not in existentes]
    if faltantes:
        raise ValueError("tipo de fila autorizado não encontrado")
    if categoria == "lab":
        invalidos = [i for i in limpos if not _is_tipo_fila_lab(existentes[i])]
        if invalidos:
            raise ValueError("tipo de fila selecionado não pertence a exames de laboratório")
    elif categoria == "tfd":
        invalidos = [i for i in limpos if _is_tipo_fila_lab(existentes[i])]
        if invalidos:
            raise ValueError("tipo de fila selecionado pertence a laboratório e não a procedimentos/TFD")
    return limpos


def _sincronizar_tipos_fila_usuario(
    db: Session,
    usuario_id: int,
    *,
    tfd_ids: list[int] | None = None,
    lab_ids: list[int] | None = None,
) -> None:
    from app.models.tfd import TipoFila

    atuais = db.exec(
        select(UsuarioTipoFila).where(UsuarioTipoFila.usuario_id == int(usuario_id))
    ).all()
    atuais_ids = [int(v.tipo_fila_id) for v in atuais if v.tipo_fila_id]
    tipos_map = (
        {
            int(t.id): t
            for t in db.exec(select(TipoFila).where(TipoFila.id.in_(atuais_ids))).all()
            if t.id is not None
        }
        if atuais_ids
        else {}
    )
    finais_tfd = (
        sorted({int(i) for i in tfd_ids})
        if tfd_ids is not None
        else sorted(
            {
                int(v.tipo_fila_id)
                for v in atuais
                if v.tipo_fila_id in tipos_map and not _is_tipo_fila_lab(tipos_map[v.tipo_fila_id])
            }
        )
    )
    finais_lab = (
        sorted({int(i) for i in lab_ids})
        if lab_ids is not None
        else sorted(
            {
                int(v.tipo_fila_id)
                for v in atuais
                if v.tipo_fila_id in tipos_map and _is_tipo_fila_lab(tipos_map[v.tipo_fila_id])
            }
        )
    )
    for vinculo in atuais:
        db.delete(vinculo)
    db.flush()
    for tf_id in sorted(set(finais_tfd) | set(finais_lab)):
        db.add(UsuarioTipoFila(usuario_id=int(usuario_id), tipo_fila_id=tf_id))


def validar_trava_psf_usuario(
    db: Session,
    ator: User | None,
    unidade_id_req: int | None = None,
    medico_id_req: int | None = None,
    medico_nome_req: str | None = None,
    *,
    permitir_sem_medico: bool = False,
) -> tuple[int | None, int | None, str | None]:
    """Enforça as travas de lançamento do usuário.

    - Unidade/PSF: somente a própria unidade do usuário; não limita o médico.
    - Médicos específicos: somente os médicos autorizados no cadastro da conta,
      podendo ser combinada com a trava de unidade.
    - CBO bloqueado: se o médico efetivo tiver CBO na lista bloqueada, rejeita
      o lançamento (vale para TFD, fila de sangue e marcação direta).

    `permitir_sem_medico=True` libera o lançamento sem profissional quando a
    tela/fluxo não exige médico (ex.: fila de exames de sangue simplificada).
    A trava de unidade e a validação de CBO (quando houver médico) continuam.

    Retorna (unidade_id_efetivo, medico_id_efetivo, medico_nome_efetivo).
    Lança HTTPException(403) se o usuário tentar lançar com unidade/médico não autorizado.
    """
    if not ator or getattr(ator, "is_superuser", False):
        return unidade_id_req, medico_id_req, medico_nome_req

    from fastapi import HTTPException
    from app.models.cadastros_saude import Medico

    uid_eff = unidade_id_req
    mid_eff = medico_id_req
    nome_eff = medico_nome_req

    # Trava Unidade/PSF: apenas as unidades autorizadas para o usuário (suporta 1 ou múltiplos PSFs).
    if getattr(ator, "restringir_psf_unidade_medico", False):
        permitidas = ids_unidades_autorizadas_usuario(db, ator)
        if not permitidas:
            raise HTTPException(
                403,
                "Usuário bloqueado para lançar solicitações sem unidade de saúde autorizada. Contate o administrador.",
            )
        if unidade_id_req is not None:
            if int(unidade_id_req) not in permitidas:
                raise HTTPException(
                    403,
                    "Usuário bloqueado para lançar solicitações somente nas unidades de saúde (PSF) autorizadas.",
                )
            uid_eff = int(unidade_id_req)
        else:
            uid_ator = getattr(ator, "unidade_saude_id", None)
            uid_eff = int(uid_ator) if uid_ator and int(uid_ator) in permitidas else permitidas[0]
        if mid_eff is not None:
            med = db.get(Medico, int(mid_eff))
            if med and med.nome:
                nome_eff = med.nome
        elif nome_eff and nome_eff.strip():
            # Resolve nome livre para o ID canônico, sem impor o médico da unidade.
            alvo = nome_eff.strip().lower()
            med = next(
                (
                    m
                    for m in db.exec(select(Medico)).all()
                    if (m.nome or "").strip().lower() == alvo
                ),
                None,
            )
            if med and med.id is not None:
                mid_eff = int(med.id)
                nome_eff = med.nome or nome_eff

    # Trava por médicos específicos autorizados na conta. Em fluxos que aceitam
    # lançamento sem profissional, a ausência de médico não bloqueia nem
    # atribui um médico automaticamente.
    sem_medico_informado = mid_eff is None and not (nome_eff or "").strip()
    if getattr(ator, "restringir_medicos_especificos", False) and not (
        permitir_sem_medico and sem_medico_informado
    ):
        permitidos = ids_medicos_especificos_usuario(db, getattr(ator, "id", None))
        if not permitidos:
            raise HTTPException(
                403,
                "Usuário sem médicos autorizados para lançamento. Contate o administrador.",
            )

        if mid_eff is not None:
            if int(mid_eff) not in permitidos:
                raise HTTPException(
                    403,
                    "Usuário bloqueado para lançar solicitações somente com os médicos autorizados no cadastro.",
                )
            med = db.get(Medico, int(mid_eff))
            if med and med.nome:
                nome_eff = med.nome
        else:
            meds = list(db.exec(select(Medico).where(Medico.id.in_(permitidos))).all())
            if nome_eff and nome_eff.strip():
                alvo = nome_eff.strip().lower()
                med = next(
                    (m for m in meds if (m.nome or "").strip().lower() == alvo),
                    None,
                )
                if not med:
                    raise HTTPException(
                        403,
                        "Usuário bloqueado para lançar solicitações somente com os médicos autorizados no cadastro.",
                    )
            else:
                med = meds[0] if meds else None
            if med:
                mid_eff = int(med.id)
                nome_eff = med.nome or nome_eff

    # Trava por CBO bloqueado: só valida quando o médico efetivo é conhecido.
    bloqueados_cbo = cbos_bloqueados_usuario(db, ator)
    if bloqueados_cbo and mid_eff is not None:
        med = db.get(Medico, int(mid_eff))
        cbo = _normalizar_cbo(getattr(med, "cbo_codigo", ""))
        if cbo and cbo in bloqueados_cbo:
            descricao = (getattr(med, "cbo_descricao", "") or "").strip()
            if not descricao:
                from app.models.tfd import Especialidade

                esp = db.exec(
                    select(Especialidade).where(
                        Especialidade.codigo_cbo == cbo
                    )
                ).first()
                descricao = (getattr(esp, "nome", "") or "").strip()
            complemento = f" ({descricao})" if descricao else ""
            raise HTTPException(
                403,
                f"Usuário bloqueado para lançar com o CBO {cbo}{complemento}.",
            )

    return uid_eff, mid_eff, nome_eff


def _montar_user_out(
    user: User,
    unidade_nome: str | None = None,
    unidade_medico_id: int | None = None,
    unidade_medico_nome: str | None = None,
    lab_nome: str | None = None,
    paciente: object | None = None,
    perfil_profissional: dict | None = None,
    medicos_especificos_ids: list[int] | None = None,
    medicos_especificos_nomes: list[str] | None = None,
    unidades_autorizadas_ids: list[int] | None = None,
    unidades_autorizadas_nomes: list[str] | None = None,
    cbos_bloqueados: list[str] | None = None,
    tipos_marcacao_direta_ids: list[int] | None = None,
    tipos_marcacao_direta_nomes: list[str] | None = None,
    tipos_fila_tfd_ids: list[int] | None = None,
    tipos_fila_tfd_nomes: list[str] | None = None,
    tipos_fila_lab_ids: list[int] | None = None,
    tipos_fila_lab_nomes: list[str] | None = None,
) -> dict:
    pid = getattr(user, "paciente_id", None)
    p_nasc = getattr(paciente, "nascimento", None) if paciente else None
    perfil = perfil_profissional or {}
    bloqueados_lanc_ids, bloqueados_lanc_nomes = tipos_fila_lancamento_bloqueados_usuario(
        user
    )
    return {
        "id": user.id,
        "username": user.username,
        "nome": user.nome,
        "area": user.area,
        "telas": telas_to_list(user.telas),
        "acoes": acoes_map(user),
        "medico_id": getattr(user, "medico_id", None),
        "medico_cbo_codigo": perfil.get("cbo", ""),
        "medico_conselho": perfil.get("conselho", ""),
        "perfil_profissional": perfil,
        "restringe_ultrassom": bool(perfil.get("restringe_ultrassom", False)),
        "unidade_saude_id": getattr(user, "unidade_saude_id", None),
        "unidade_saude_nome": unidade_nome,
        "unidade_saude_medico_id": unidade_medico_id,
        "unidade_saude_medico_nome": unidade_medico_nome,
        "restringir_psf_unidade_medico": bool(getattr(user, "restringir_psf_unidade_medico", False)),
        "unidades_autorizadas_ids": list(unidades_autorizadas_ids or []),
        "unidades_autorizadas_nomes": list(unidades_autorizadas_nomes or []),
        "restringir_medicos_especificos": bool(getattr(user, "restringir_medicos_especificos", False)),
        "medicos_especificos_ids": list(medicos_especificos_ids or []),
        "medicos_especificos_nomes": list(medicos_especificos_nomes or []),
        "restringir_cbos": bool(getattr(user, "restringir_cbos", False)),
        "cbos_bloqueados": list(cbos_bloqueados or []),
        "restringir_tipos_marcacao_direta": bool(
            getattr(user, "restringir_tipos_marcacao_direta", False)
        ),
        "tipos_marcacao_direta_ids": list(tipos_marcacao_direta_ids or []),
        "tipos_marcacao_direta_nomes": list(tipos_marcacao_direta_nomes or []),
        "restringir_tipos_fila_tfd": bool(
            getattr(user, "restringir_tipos_fila_tfd", False)
        ),
        "tipos_fila_tfd_ids": list(tipos_fila_tfd_ids or []),
        "tipos_fila_tfd_nomes": list(tipos_fila_tfd_nomes or []),
        "restringir_tipos_fila_lab": bool(
            getattr(user, "restringir_tipos_fila_lab", False)
        ),
        "tipos_fila_lab_ids": list(tipos_fila_lab_ids or []),
        "tipos_fila_lab_nomes": list(tipos_fila_lab_nomes or []),
        "tipos_fila_lancamento_bloqueados_ids": bloqueados_lanc_ids,
        "tipos_fila_lancamento_bloqueados_nomes": bloqueados_lanc_nomes,
        "laboratorio_id": getattr(user, "laboratorio_id", None),
        "laboratorio_nome": lab_nome,
        "paciente_id": pid,
        "paciente_nome": getattr(paciente, "nome", None) if paciente else None,
        "paciente_cpf": getattr(paciente, "cpf", None) if paciente else None,
        "paciente_cns": getattr(paciente, "cns", None) if paciente else None,
        "paciente_telefone": getattr(paciente, "telefone", None) if paciente else None,
        "paciente_nascimento": p_nasc.isoformat() if p_nasc else None,
        "permite_retroativo": bool(getattr(user, "permite_retroativo", True)),
        "gerenciar_lancamentos_terceiros": bool(getattr(user, "gerenciar_lancamentos_terceiros", False)),
        "is_superuser": user.is_superuser,
        "is_active": user.is_active,
        "must_change_password": bool(getattr(user, "must_change_password", False)),
    }


def to_out(user: User, db: Session | None = None) -> dict:
    uid = getattr(user, "unidade_saude_id", None)
    unidade_nome = None
    unidade_medico_id = None
    unidade_medico_nome = None
    if uid and db:
        try:
            from app.models.cadastros_saude import Medico, UnidadeSaude

            u = db.get(UnidadeSaude, uid)
            if u:
                unidade_nome = u.nome
                unidade_medico_id = getattr(u, "medico_id", None)
                if unidade_medico_id:
                    med_u = db.get(Medico, unidade_medico_id)
                    if med_u:
                        unidade_medico_nome = med_u.nome
        except Exception:
            pass
    lid = getattr(user, "laboratorio_id", None)
    lab_nome = None
    if lid and db:
        try:
            from app.models.lab_fase6 import Laboratorio

            l = db.get(Laboratorio, lid)
            if l:
                lab_nome = l.nome
        except Exception:
            pass
    pid = getattr(user, "paciente_id", None)
    paciente = None
    if pid and db:
        try:
            from app.models.tfd import Paciente

            paciente = db.get(Paciente, pid)
        except Exception:
            pass
    perfil_profissional = None
    if db is not None and getattr(user, "medico_id", None):
        try:
            from app.services.restricoes_profissionais import perfil_usuario

            perfil_obj = perfil_usuario(db, user)
            if perfil_obj is not None:
                perfil_profissional = perfil_obj.to_dict()
        except Exception:
            perfil_profissional = None
    unidades_aut_ids = ids_unidades_autorizadas_usuario(db, user) if db else (
        [int(user.unidade_saude_id)] if getattr(user, "unidade_saude_id", None) else []
    )
    unidades_aut_nomes: list[str] = []
    if unidades_aut_ids and db:
        try:
            from app.models.cadastros_saude import UnidadeSaude

            u_nomes_map = {
                int(u.id): u.nome
                for u in db.exec(select(UnidadeSaude).where(UnidadeSaude.id.in_(unidades_aut_ids))).all()
                if u.id is not None
            }
            unidades_aut_nomes = [u_nomes_map[i] for i in unidades_aut_ids if i in u_nomes_map]
        except Exception:
            unidades_aut_nomes = []
    medicos_ids = ids_medicos_especificos_usuario(db, getattr(user, "id", None)) if db else []
    medicos_nomes: list[str] = []
    if medicos_ids and db:
        try:
            from app.models.cadastros_saude import Medico

            nomes_map = {
                int(m.id): m.nome
                for m in db.exec(select(Medico).where(Medico.id.in_(medicos_ids))).all()
            }
            medicos_nomes = [nomes_map[i] for i in medicos_ids if i in nomes_map]
        except Exception:
            medicos_nomes = []
    cbos_ids = ids_cbos_bloqueados_usuario(db, getattr(user, "id", None)) if db else []
    tipos_ids = ids_tipos_marcacao_usuario(db, getattr(user, "id", None)) if db else []
    tipos_nomes: list[str] = []
    if tipos_ids and db:
        try:
            from app.models.lab_fase6 import LabTipoMarcacaoDireta

            tipos_map = {
                int(t.id): t.nome
                for t in db.exec(
                    select(LabTipoMarcacaoDireta).where(
                        LabTipoMarcacaoDireta.id.in_(tipos_ids)
                    )
                ).all()
            }
            tipos_nomes = [tipos_map[i] for i in tipos_ids if i in tipos_map]
        except Exception:
            tipos_nomes = []
    fila_tfd_ids = ids_tipos_fila_usuario(db, getattr(user, "id", None), "tfd") if db else []
    fila_lab_ids = ids_tipos_fila_usuario(db, getattr(user, "id", None), "lab") if db else []
    fila_tfd_nomes: list[str] = []
    fila_lab_nomes: list[str] = []
    if (fila_tfd_ids or fila_lab_ids) and db:
        try:
            from app.models.tfd import TipoFila

            all_f_ids = sorted(set(fila_tfd_ids) | set(fila_lab_ids))
            f_map = {
                int(t.id): t.nome
                for t in db.exec(select(TipoFila).where(TipoFila.id.in_(all_f_ids))).all()
                if t.id is not None
            }
            fila_tfd_nomes = [f_map[i] for i in fila_tfd_ids if i in f_map]
            fila_lab_nomes = [f_map[i] for i in fila_lab_ids if i in f_map]
        except Exception:
            fila_tfd_nomes = []
            fila_lab_nomes = []
    return _montar_user_out(
        user,
        unidade_nome=unidade_nome,
        unidade_medico_id=unidade_medico_id,
        unidade_medico_nome=unidade_medico_nome,
        lab_nome=lab_nome,
        paciente=paciente,
        perfil_profissional=perfil_profissional,
        medicos_especificos_ids=medicos_ids,
        medicos_especificos_nomes=medicos_nomes,
        unidades_autorizadas_ids=unidades_aut_ids,
        unidades_autorizadas_nomes=unidades_aut_nomes,
        cbos_bloqueados=cbos_ids,
        tipos_marcacao_direta_ids=tipos_ids,
        tipos_marcacao_direta_nomes=tipos_nomes,
        tipos_fila_tfd_ids=fila_tfd_ids,
        tipos_fila_tfd_nomes=fila_tfd_nomes,
        tipos_fila_lab_ids=fila_lab_ids,
        tipos_fila_lab_nomes=fila_lab_nomes,
    )


def users_to_out(users: list[User], db: Session) -> list[dict]:
    """Serializa uma lista de usuários resolvendo vínculos em lote (sem queries N+1)."""
    if not users:
        return []
    from app.models.cadastros_saude import Medico, UnidadeSaude
    from app.models.lab_fase6 import Laboratorio
    from app.models.tfd import Paciente

    u_ids = {u.unidade_saude_id for u in users if getattr(u, "unidade_saude_id", None)}
    l_ids = {u.laboratorio_id for u in users if getattr(u, "laboratorio_id", None)}
    p_ids = {u.paciente_id for u in users if getattr(u, "paciente_id", None)}

    unidades_objs = (
        {
            u.id: u
            for u in db.exec(select(UnidadeSaude).where(UnidadeSaude.id.in_(u_ids))).all()
        }
        if u_ids
        else {}
    )
    med_u_ids = {
        u.medico_id
        for u in unidades_objs.values()
        if getattr(u, "medico_id", None)
    }
    medicos_u_map = (
        {
            m.id: m.nome
            for m in db.exec(select(Medico).where(Medico.id.in_(med_u_ids))).all()
        }
        if med_u_ids
        else {}
    )
    labs_map = (
        {
            l.id: l.nome
            for l in db.exec(select(Laboratorio).where(Laboratorio.id.in_(l_ids))).all()
        }
        if l_ids
        else {}
    )
    pacs_map = (
        {
            p.id: p
            for p in db.exec(select(Paciente).where(Paciente.id.in_(p_ids))).all()
        }
        if p_ids
        else {}
    )

    # Médicos específicos autorizados (N:N), resolvidos em lote.
    usuarios_ids = {u.id for u in users if getattr(u, "id", None)}
    vinculos_medicos = (
        list(
            db.exec(
                select(UsuarioMedico).where(UsuarioMedico.usuario_id.in_(usuarios_ids))
            ).all()
        )
        if usuarios_ids
        else []
    )
    med_esp_por_usuario: dict[int, list[int]] = {}
    for v in vinculos_medicos:
        med_esp_por_usuario.setdefault(int(v.usuario_id), []).append(int(v.medico_id))
    for ids in med_esp_por_usuario.values():
        ids.sort()
    med_esp_ids = {mid for ids in med_esp_por_usuario.values() for mid in ids}
    med_esp_nomes_map = (
        {
            int(m.id): m.nome
            for m in db.exec(select(Medico).where(Medico.id.in_(med_esp_ids))).all()
        }
        if med_esp_ids
        else {}
    )

    # Unidades/PSFs autorizados (N:N), resolvidos em lote.
    vinculos_unids = (
        list(
            db.exec(
                select(UsuarioUnidade).where(
                    UsuarioUnidade.usuario_id.in_(usuarios_ids)
                )
            ).all()
        )
        if usuarios_ids
        else []
    )
    unids_por_usuario: dict[int, list[int]] = {}
    for v in vinculos_unids:
        unids_por_usuario.setdefault(int(v.usuario_id), []).append(int(v.unidade_saude_id))
    for ids in unids_por_usuario.values():
        ids.sort()
    unids_aut_ids_all = {uid for ids in unids_por_usuario.values() for uid in ids}
    unids_aut_nomes_map = (
        {
            int(u.id): u.nome
            for u in db.exec(select(UnidadeSaude).where(UnidadeSaude.id.in_(unids_aut_ids_all))).all()
            if u.id is not None
        }
        if unids_aut_ids_all
        else {}
    )

    # CBOs bloqueados (N:N), resolvidos em lote.
    vinculos_cbos = (
        list(
            db.exec(
                select(UsuarioCboBloqueado).where(
                    UsuarioCboBloqueado.usuario_id.in_(usuarios_ids)
                )
            ).all()
        )
        if usuarios_ids
        else []
    )
    cbos_por_usuario: dict[int, list[str]] = {}
    for v in vinculos_cbos:
        codigo = _normalizar_cbo(v.cbo_codigo)
        if codigo:
            cbos_por_usuario.setdefault(int(v.usuario_id), []).append(codigo)
    for codigos in cbos_por_usuario.values():
        codigos.sort()

    # Tipos de marcação direta autorizados (N:N), resolvidos em lote.
    vinculos_tipos = (
        list(
            db.exec(
                select(UsuarioTipoMarcacaoDireta).where(
                    UsuarioTipoMarcacaoDireta.usuario_id.in_(usuarios_ids)
                )
            ).all()
        )
        if usuarios_ids
        else []
    )
    tipos_por_usuario: dict[int, list[int]] = {}
    for v in vinculos_tipos:
        tipos_por_usuario.setdefault(int(v.usuario_id), []).append(
            int(v.tipo_marcacao_id)
        )
    for ids in tipos_por_usuario.values():
        ids.sort()
    tipos_ids = {tid for ids in tipos_por_usuario.values() for tid in ids}
    tipos_nomes_map: dict[int, str] = {}
    if tipos_ids:
        from app.models.lab_fase6 import LabTipoMarcacaoDireta

        tipos_nomes_map = {
            int(t.id): t.nome
            for t in db.exec(
                select(LabTipoMarcacaoDireta).where(
                    LabTipoMarcacaoDireta.id.in_(tipos_ids)
                )
            ).all()
        }

    # Tipos de fila (TFD e Lab) autorizados (N:N), resolvidos em lote.
    vinculos_filas = (
        list(
            db.exec(
                select(UsuarioTipoFila).where(
                    UsuarioTipoFila.usuario_id.in_(usuarios_ids)
                )
            ).all()
        )
        if usuarios_ids
        else []
    )
    filas_raw_por_usuario: dict[int, list[int]] = {}
    for v in vinculos_filas:
        filas_raw_por_usuario.setdefault(int(v.usuario_id), []).append(int(v.tipo_fila_id))
    all_fila_ids = {fid for ids in filas_raw_por_usuario.values() for fid in ids}
    filas_obj_map: dict[int, object] = {}
    if all_fila_ids:
        from app.models.tfd import TipoFila

        filas_obj_map = {
            int(t.id): t
            for t in db.exec(select(TipoFila).where(TipoFila.id.in_(all_fila_ids))).all()
            if t.id is not None
        }

    out_list = []
    for u in users:
        u_obj = unidades_objs.get(getattr(u, "unidade_saude_id", None))
        u_med_id = getattr(u_obj, "medico_id", None) if u_obj else None
        ids_esp = med_esp_por_usuario.get(int(u.id), []) if getattr(u, "id", None) else []
        ids_unids_aut = unids_por_usuario.get(int(u.id), []) if getattr(u, "id", None) else []
        if not ids_unids_aut and getattr(u, "unidade_saude_id", None):
            ids_unids_aut = [int(u.unidade_saude_id)]
        ids_cbos = cbos_por_usuario.get(int(u.id), []) if getattr(u, "id", None) else []
        ids_tipos = tipos_por_usuario.get(int(u.id), []) if getattr(u, "id", None) else []
        raw_filas = filas_raw_por_usuario.get(int(u.id), []) if getattr(u, "id", None) else []
        ids_fila_tfd = sorted({fid for fid in raw_filas if fid in filas_obj_map and not _is_tipo_fila_lab(filas_obj_map[fid])})
        ids_fila_lab = sorted({fid for fid in raw_filas if fid in filas_obj_map and _is_tipo_fila_lab(filas_obj_map[fid])})
        out_list.append(
            _montar_user_out(
                u,
                unidade_nome=u_obj.nome if u_obj else None,
                unidade_medico_id=u_med_id,
                unidade_medico_nome=medicos_u_map.get(u_med_id) if u_med_id else None,
                lab_nome=labs_map.get(getattr(u, "laboratorio_id", None)),
                paciente=pacs_map.get(getattr(u, "paciente_id", None)),
                medicos_especificos_ids=ids_esp,
                medicos_especificos_nomes=[
                    med_esp_nomes_map[i] for i in ids_esp if i in med_esp_nomes_map
                ],
                unidades_autorizadas_ids=ids_unids_aut,
                unidades_autorizadas_nomes=[
                    unids_aut_nomes_map.get(i) or (unidades_objs[i].nome if i in unidades_objs else "")
                    for i in ids_unids_aut
                    if (i in unids_aut_nomes_map or i in unidades_objs)
                ],
                cbos_bloqueados=ids_cbos,
                tipos_marcacao_direta_ids=ids_tipos,
                tipos_marcacao_direta_nomes=[
                    tipos_nomes_map[i] for i in ids_tipos if i in tipos_nomes_map
                ],
                tipos_fila_tfd_ids=ids_fila_tfd,
                tipos_fila_tfd_nomes=[
                    getattr(filas_obj_map[i], "nome", "") for i in ids_fila_tfd if i in filas_obj_map
                ],
                tipos_fila_lab_ids=ids_fila_lab,
                tipos_fila_lab_nomes=[
                    getattr(filas_obj_map[i], "nome", "") for i in ids_fila_lab if i in filas_obj_map
                ],
            )
        )
    return out_list


def gerar_temporaria(tamanho: int = 5) -> str:
    """Senha temporária curta e ditável: minúsculas + dígitos, sem ambíguos.
    Uso único com troca obrigatória no 1º login (nunca reutilizada)."""
    letras = "abcdefghijkmnpqrstuvwxyz"
    digitos = "23456789"
    alfabeto = letras + digitos
    rng = secrets.SystemRandom()
    for _ in range(30):
        chars = [secrets.choice(letras), secrets.choice(digitos)]
        chars.extend(secrets.choice(alfabeto) for _ in range(max(2, tamanho - 2)))
        rng.shuffle(chars)
        candidata = f"Saude@{''.join(chars)}"
        try:
            validar_forca_senha(candidata)
            return candidata
        except ValueError:
            continue
    return f"Saude@{secrets.token_hex(4)}"


def _validar_medico_id(db: Session, medico_id) -> int | None:
    if medico_id is None:
        return None
    from app.models.cadastros_saude import Medico

    if not db.get(Medico, medico_id):
        raise ValueError("médico vinculado não encontrado")
    return medico_id


def _validar_unidade_id(db: Session, unidade_id) -> int | None:
    if unidade_id is None or unidade_id == "" or unidade_id == 0:
        return None
    from app.models.cadastros_saude import UnidadeSaude

    uid = int(unidade_id)
    if not db.get(UnidadeSaude, uid):
        raise ValueError("unidade de saúde vinculada não encontrada")
    return uid


def _validar_laboratorio_id(db: Session, lab_id) -> int | None:
    if lab_id is None or lab_id == "" or lab_id == 0:
        return None
    from app.models.lab_fase6 import Laboratorio

    lid = int(lab_id)
    if not db.get(Laboratorio, lid):
        raise ValueError("laboratório vinculado não encontrado")
    return lid


def _validar_paciente_id(db: Session, paciente_id):
    if paciente_id is None or paciente_id == "" or paciente_id == 0:
        return None, None
    from app.models.tfd import Paciente

    pid = int(paciente_id)
    pac = db.get(Paciente, pid)
    if not pac:
        raise ValueError("pessoa/paciente vinculada não encontrada no cadastro municipal")
    return pid, pac


def get_by_username(db: Session, username: str) -> User | None:
    return db.exec(select(User).where(User.username == username)).first()


def _bump_token_version(user: User) -> None:
    user.token_version = int(getattr(user, "token_version", 1) or 1) + 1


_DUMMY_PASSWORD_HASH: str | None = None


def _dummy_verify(password: str) -> None:
    """Consome tempo constante de bcrypt quando o usuário não existe ou está inativo."""
    global _DUMMY_PASSWORD_HASH
    if _DUMMY_PASSWORD_HASH is None:
        _DUMMY_PASSWORD_HASH = hash_password("dummy-timing-guard-saude-guape-000")
    try:
        verify_password(password, _DUMMY_PASSWORD_HASH)
    except Exception:
        pass


def authenticate(db: Session, username: str, password: str) -> User | None:
    u_clean = username.strip().lower()
    user = get_by_username(db, u_clean)
    if not user:
        # Se for CPF com pontuação (ex: 123.456.789-00), busca pelos dígitos
        digits = "".join(c for c in u_clean if c.isdigit())
        if digits and len(digits) == 11:
            user = get_by_username(db, digits)
    if not user or not user.is_active:
        _dummy_verify(password)
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def create_user(db: Session, data: UserCreate) -> tuple[User, str | None]:
    """Cria usuário com flag de troca obrigatória. Retorna (user, temporária ou None)."""
    username = data.username.strip().lower()
    if get_by_username(db, username):
        raise ValueError("username já existe")
    temporaria: str | None = None
    if data.gerar_temporaria or not (data.password or "").strip():
        temporaria = gerar_temporaria()
        pwd_hash = hash_password(temporaria)
    else:
        validar_forca_senha(data.password, username)
        pwd_hash = hash_password(data.password)
    pid, pac_vinculado = _validar_paciente_id(db, getattr(data, "paciente_id", None))
    uid_val = _validar_unidade_id(db, data.unidade_saude_id)
    unidades_autorizadas = _validar_unidades_autorizadas_ids(
        db, getattr(data, "unidades_autorizadas_ids", None)
    )
    if not unidades_autorizadas and uid_val:
        unidades_autorizadas = [uid_val]
    if unidades_autorizadas and not uid_val:
        uid_val = unidades_autorizadas[0]
    restringir_psf = bool(getattr(data, "restringir_psf_unidade_medico", False))
    if restringir_psf and not unidades_autorizadas and not uid_val:
        raise ValueError("Selecione ao menos uma Unidade de Saúde / PSF para bloquear o lançamento por unidade/PSF.")
    restringir_medicos = bool(getattr(data, "restringir_medicos_especificos", False))
    medicos_especificos = _validar_medicos_especificos_ids(
        db, getattr(data, "medicos_especificos_ids", None)
    )
    if restringir_medicos and not medicos_especificos:
        raise ValueError("Selecione ao menos um médico autorizado para a restrição por médicos específicos.")
    restringir_cbos = bool(getattr(data, "restringir_cbos", False))
    cbos_bloqueados = _validar_cbos_bloqueados(
        db, getattr(data, "cbos_bloqueados", None)
    )
    if restringir_cbos and not cbos_bloqueados:
        raise ValueError(
            "Selecione ao menos um CBO bloqueado para a restrição por CBO."
        )
    restringir_tipos = bool(getattr(data, "restringir_tipos_marcacao_direta", False))
    tipos_marcacao = _validar_tipos_marcacao_ids(
        db, getattr(data, "tipos_marcacao_direta_ids", None)
    )
    if restringir_tipos and not tipos_marcacao:
        raise ValueError(
            "Selecione ao menos um tipo de marcação direta autorizado para a restrição."
        )
    restringir_fila_tfd = bool(getattr(data, "restringir_tipos_fila_tfd", False))
    tipos_fila_tfd = _validar_tipos_fila_ids(
        db, getattr(data, "tipos_fila_tfd_ids", None), categoria="tfd"
    )
    if restringir_fila_tfd and not tipos_fila_tfd:
        raise ValueError(
            "Selecione ao menos um tipo de fila de procedimentos/TFD autorizado para a restrição."
        )
    restringir_fila_lab = bool(getattr(data, "restringir_tipos_fila_lab", False))
    tipos_fila_lab = _validar_tipos_fila_ids(
        db, getattr(data, "tipos_fila_lab_ids", None), categoria="lab"
    )
    if restringir_fila_lab and not tipos_fila_lab:
        raise ValueError(
            "Selecione ao menos um tipo de fila de laboratório autorizado para a restrição."
        )
    nome_final = (data.nome or "").strip() or (pac_vinculado.nome if pac_vinculado else "")
    user = User(
        username=username,
        password_hash=pwd_hash,
        nome=nome_final,
        area=data.area,
        telas=telas_to_str(data.telas),
        acoes=json.dumps(validar_acoes(data.acoes or {})),
        medico_id=_validar_medico_id(db, data.medico_id),
        unidade_saude_id=uid_val,
        restringir_psf_unidade_medico=restringir_psf,
        restringir_medicos_especificos=restringir_medicos,
        restringir_cbos=restringir_cbos,
        restringir_tipos_marcacao_direta=restringir_tipos,
        restringir_tipos_fila_tfd=restringir_fila_tfd,
        restringir_tipos_fila_lab=restringir_fila_lab,
        laboratorio_id=_validar_laboratorio_id(db, data.laboratorio_id),
        paciente_id=pid,
        permite_retroativo=data.permite_retroativo,
        gerenciar_lancamentos_terceiros=bool(getattr(data, "gerenciar_lancamentos_terceiros", False)),
        is_superuser=data.is_superuser,
        is_active=data.is_active,
        must_change_password=True,
    )
    db.add(user)
    try:
        db.flush()
        if unidades_autorizadas:
            _sincronizar_unidades_usuario(db, int(user.id), unidades_autorizadas)
        if medicos_especificos:
            _sincronizar_medicos_usuario(db, int(user.id), medicos_especificos)
        if cbos_bloqueados:
            _sincronizar_cbos_bloqueados_usuario(db, int(user.id), cbos_bloqueados)
        if tipos_marcacao:
            _sincronizar_tipos_marcacao_usuario(db, int(user.id), tipos_marcacao)
        if tipos_fila_tfd or tipos_fila_lab:
            _sincronizar_tipos_fila_usuario(
                db,
                int(user.id),
                tfd_ids=tipos_fila_tfd,
                lab_ids=tipos_fila_lab,
            )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ValueError("username já existe")
    except Exception:
        db.rollback()
        raise
    db.refresh(user)
    try:
        from app.services.dashboard_default import criar_dashboard_padrao_se_ausente
        criar_dashboard_padrao_se_ausente(db, user)
    except Exception:
        pass
    return user, temporaria


def update_user(db: Session, user: User, data: UserUpdate) -> User:
    # Privacidade: admin NÃO define senha por aqui — só via reset (gera temporária).
    patch = data.model_dump(exclude_unset=True)
    patch.pop("password", None)
    if "username" in patch:
        novo_username = (patch.pop("username") or "").strip().lower()
        if not novo_username:
            raise ValueError("Usuário (login) é obrigatório.")
        if len(novo_username) < 3:
            raise ValueError("Usuário (login) deve ter ao menos 3 caracteres.")
        if len(novo_username) > 50:
            raise ValueError("Usuário (login) deve ter no máximo 50 caracteres.")
        if novo_username != (user.username or ""):
            existente = db.exec(
                select(User).where(func.lower(User.username) == novo_username)
            ).first()
            if existente and existente.id != user.id:
                raise ValueError("username já existe")
            user.username = novo_username
            # O token carrega o login no campo "sub"; trocar o login invalida
            # a sessão antiga e força novo acesso com as credenciais novas.
            _bump_token_version(user)
    if "telas" in patch and patch["telas"] is not None:
        user.telas = telas_to_str(patch.pop("telas"))
    if "medico_id" in patch:
        user.medico_id = _validar_medico_id(db, patch.pop("medico_id"))
    unidades_autorizadas_providas = "unidades_autorizadas_ids" in patch
    unidades_autorizadas = (
        _validar_unidades_autorizadas_ids(db, patch.pop("unidades_autorizadas_ids"))
        if unidades_autorizadas_providas
        else None
    )
    if "unidade_saude_id" in patch:
        user.unidade_saude_id = _validar_unidade_id(db, patch.pop("unidade_saude_id"))
    if unidades_autorizadas_providas and unidades_autorizadas and not user.unidade_saude_id:
        user.unidade_saude_id = unidades_autorizadas[0]
    if "restringir_psf_unidade_medico" in patch and patch["restringir_psf_unidade_medico"] is not None:
        user.restringir_psf_unidade_medico = bool(patch.pop("restringir_psf_unidade_medico"))
    unids_finais = (
        unidades_autorizadas
        if unidades_autorizadas_providas
        else ids_unidades_autorizadas_usuario(db, user)
    )
    if bool(getattr(user, "restringir_psf_unidade_medico", False)) and not unids_finais and not user.unidade_saude_id:
        raise ValueError("Selecione ao menos uma Unidade de Saúde / PSF para bloquear o lançamento por unidade/PSF.")
    medicos_especificos_providos = "medicos_especificos_ids" in patch
    medicos_especificos = (
        _validar_medicos_especificos_ids(db, patch.pop("medicos_especificos_ids"))
        if medicos_especificos_providos
        else None
    )
    if "restringir_medicos_especificos" in patch and patch["restringir_medicos_especificos"] is not None:
        user.restringir_medicos_especificos = bool(patch.pop("restringir_medicos_especificos"))
    cbos_providos = "cbos_bloqueados" in patch
    cbos_bloqueados = (
        _validar_cbos_bloqueados(db, patch.pop("cbos_bloqueados"))
        if cbos_providos
        else None
    )
    if "restringir_cbos" in patch and patch["restringir_cbos"] is not None:
        user.restringir_cbos = bool(patch.pop("restringir_cbos"))
    tipos_marcacao_providos = "tipos_marcacao_direta_ids" in patch
    tipos_marcacao = (
        _validar_tipos_marcacao_ids(db, patch.pop("tipos_marcacao_direta_ids"))
        if tipos_marcacao_providos
        else None
    )
    if (
        "restringir_tipos_marcacao_direta" in patch
        and patch["restringir_tipos_marcacao_direta"] is not None
    ):
        user.restringir_tipos_marcacao_direta = bool(
            patch.pop("restringir_tipos_marcacao_direta")
        )
    tipos_fila_tfd_providos = "tipos_fila_tfd_ids" in patch
    tipos_fila_tfd = (
        _validar_tipos_fila_ids(db, patch.pop("tipos_fila_tfd_ids"), categoria="tfd")
        if tipos_fila_tfd_providos
        else None
    )
    if (
        "restringir_tipos_fila_tfd" in patch
        and patch["restringir_tipos_fila_tfd"] is not None
    ):
        user.restringir_tipos_fila_tfd = bool(patch.pop("restringir_tipos_fila_tfd"))
    tipos_fila_lab_providos = "tipos_fila_lab_ids" in patch
    tipos_fila_lab = (
        _validar_tipos_fila_ids(db, patch.pop("tipos_fila_lab_ids"), categoria="lab")
        if tipos_fila_lab_providos
        else None
    )
    if (
        "restringir_tipos_fila_lab" in patch
        and patch["restringir_tipos_fila_lab"] is not None
    ):
        user.restringir_tipos_fila_lab = bool(patch.pop("restringir_tipos_fila_lab"))
    if "laboratorio_id" in patch:
        user.laboratorio_id = _validar_laboratorio_id(db, patch.pop("laboratorio_id"))
    pac_vinculado = None
    if "paciente_id" in patch:
        pid, pac_vinculado = _validar_paciente_id(db, patch.pop("paciente_id"))
        user.paciente_id = pid
    if "acoes" in patch and patch["acoes"] is not None:
        try:
            user.acoes = json.dumps(validar_acoes(patch.pop("acoes")))
        except ValueError:
            raise ValueError("Erro de validação ao processar as ações.")
    for k, v in patch.items():
        if v is not None and hasattr(user, k):
            setattr(user, k, v.strip() if isinstance(v, str) else v)
    if pac_vinculado and not (user.nome or "").strip():
        user.nome = pac_vinculado.nome
    if "is_active" in patch and patch["is_active"] is False:
        _bump_token_version(user)

    ids_finais = (
        medicos_especificos
        if medicos_especificos_providos
        else ids_medicos_especificos_usuario(db, getattr(user, "id", None))
    )
    if bool(getattr(user, "restringir_medicos_especificos", False)) and not ids_finais:
        raise ValueError("Selecione ao menos um médico autorizado para a restrição por médicos específicos.")

    cbos_finais = (
        cbos_bloqueados
        if cbos_providos
        else ids_cbos_bloqueados_usuario(db, getattr(user, "id", None))
    )
    if bool(getattr(user, "restringir_cbos", False)) and not cbos_finais:
        raise ValueError(
            "Selecione ao menos um CBO bloqueado para a restrição por CBO."
        )

    tipos_finais = (
        tipos_marcacao
        if tipos_marcacao_providos
        else ids_tipos_marcacao_usuario(db, getattr(user, "id", None))
    )
    if bool(getattr(user, "restringir_tipos_marcacao_direta", False)) and not tipos_finais:
        raise ValueError(
            "Selecione ao menos um tipo de marcação direta autorizado para a restrição."
        )

    fila_tfd_finais = (
        tipos_fila_tfd
        if tipos_fila_tfd_providos
        else ids_tipos_fila_usuario(db, getattr(user, "id", None), "tfd")
    )
    if bool(getattr(user, "restringir_tipos_fila_tfd", False)) and not fila_tfd_finais:
        raise ValueError(
            "Selecione ao menos um tipo de fila de procedimentos/TFD autorizado para a restrição."
        )

    fila_lab_finais = (
        tipos_fila_lab
        if tipos_fila_lab_providos
        else ids_tipos_fila_usuario(db, getattr(user, "id", None), "lab")
    )
    if bool(getattr(user, "restringir_tipos_fila_lab", False)) and not fila_lab_finais:
        raise ValueError(
            "Selecione ao menos um tipo de fila de laboratório autorizado para a restrição."
        )

    db.add(user)
    try:
        db.flush()
        if unidades_autorizadas_providas:
            _sincronizar_unidades_usuario(db, int(user.id), unidades_autorizadas or [])
        if medicos_especificos_providos:
            _sincronizar_medicos_usuario(db, int(user.id), medicos_especificos or [])
        if cbos_providos:
            _sincronizar_cbos_bloqueados_usuario(db, int(user.id), cbos_bloqueados or [])
        if tipos_marcacao_providos:
            _sincronizar_tipos_marcacao_usuario(db, int(user.id), tipos_marcacao or [])
        if tipos_fila_tfd_providos or tipos_fila_lab_providos:
            _sincronizar_tipos_fila_usuario(
                db,
                int(user.id),
                tfd_ids=tipos_fila_tfd if tipos_fila_tfd_providos else None,
                lab_ids=tipos_fila_lab if tipos_fila_lab_providos else None,
            )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ValueError("username já existe")
    except Exception:
        db.rollback()
        raise
    db.refresh(user)
    return user


def list_users(db: Session) -> list[User]:
    return list(db.exec(select(User).order_by(User.id)).all())


def _validar_nova(
    atual: str,
    nova: str,
    confirmar: str | None = None,
    username: str = "",
) -> None:
    if confirmar is not None and nova != confirmar:
        raise ValueError("Nova senha e confirmação não conferem")
    validar_forca_senha(nova, username)
    if nova == atual:
        raise ValueError("Nova senha deve ser diferente da atual")


def trocar_senha(db: Session, user: User, senha_atual: str, nova_senha: str) -> None:
    if not verify_password(senha_atual, user.password_hash):
        raise ValueError("Senha atual incorreta")
    _validar_nova(senha_atual, nova_senha, username=user.username)
    user.password_hash = hash_password(nova_senha)
    user.must_change_password = False
    _bump_token_version(user)
    db.add(user)
    db.commit()


def primeira_troca(db: Session, user: User, senha_atual: str, nova: str, confirmar: str) -> None:
    """Troca do primeiro acesso: usuário autenticado define sua nova senha pessoal."""
    if not (senha_atual or "").strip() or not verify_password(senha_atual, user.password_hash):
        raise ValueError("Senha atual (temporária) incorreta")
    if confirmar is not None and nova != confirmar:
        raise ValueError("Nova senha e confirmação não conferem")
    validar_forca_senha(nova, user.username)
    if verify_password(nova, user.password_hash):
        raise ValueError("Nova senha deve ser diferente da senha temporária")
    user.password_hash = hash_password(nova)
    user.must_change_password = False
    db.add(user)
    db.commit()


def reset_senha(db: Session, user: User) -> str:
    """Gera nova temporária (hash) e reativa troca obrigatória. Retorna temporária em claro (exibir 1 vez)."""
    temporaria = gerar_temporaria()
    user.password_hash = hash_password(temporaria)
    user.must_change_password = True
    _bump_token_version(user)
    db.add(user)
    db.commit()
    return temporaria


def ensure_first_superuser(db: Session, username: str, password: str) -> None:
    if db.exec(select(User)).first():
        return
    if len(password) < 6:
        raise ValueError("FIRST_SUPERUSER_PASSWORD deve ter ao menos 6 caracteres")
    user = User(
        username=username.strip().lower(),
        password_hash=hash_password(password),
        nome="Administrador",
        area="ferramentas",
        telas="aps,dashboard,integracoes,tfd,usuarios",
        is_superuser=True,
        is_active=True,
        must_change_password=False,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        # Outro worker criou o superusuário entre o SELECT e o INSERT (boot
        # concorrente do Gunicorn). O objetivo já foi atingido.
        db.rollback()


_CAMPOS_CONFIG_PERFIL = (
    "area",
    "telas",
    "acoes",
    "permite_retroativo",
    "gerenciar_lancamentos_terceiros",
    "restringir_psf_unidade_medico",
    "restringir_medicos_especificos",
    "medicos_autorizados_ids",
    "restringir_cbos",
    "cbos_bloqueados",
    "restringir_tipos_marcacao_direta",
    "tipos_marcacao_direta_ids",
    "restringir_tipos_fila_tfd",
    "tipos_fila_tfd_ids",
    "restringir_tipos_fila_lab",
    "tipos_fila_lab_ids",
)

PERFIS_PRESETS_SISTEMA: tuple[dict, ...] = (
    {
        "nome": "Operador TFD",
        "descricao": "Operação de viagens, agendamentos, pacientes, frota e motoristas TFD.",
        "cor": "sky",
        "area": "painel",
        "telas": [
            "dashboard",
            "tfd_viagens",
            "tfd_pacientes",
            "tfd_exames",
            "tfd_agenda",
            "tfd_relatorio_agendados",
            "tfd_frota",
            "tfd_motoristas",
        ],
    },
    {
        "nome": "Recepção PSF",
        "descricao": "Recepção de unidade/PSF com lançamento restrito em filas TFD e Laboratório.",
        "cor": "emerald",
        "area": "painel",
        "telas": ["dashboard", "tfd_pacientes", "tfd_fila_lancamento", "lab_fila"],
    },
    {
        "nome": "Médico",
        "descricao": "Atendimento e regulação médica TFD com visualização de pacientes e exames.",
        "cor": "indigo",
        "area": "painel",
        "telas": ["dashboard", "tfd_medico", "tfd_pacientes", "tfd_exames"],
    },
    {
        "nome": "Laboratório",
        "descricao": "Recepção, marcação direta, fila e agenda de exames laboratoriais.",
        "cor": "violet",
        "area": "painel",
        "telas": [
            "dashboard",
            "lab_recepcao",
            "lab_marcacao",
            "lab_fila",
            "lab_agenda",
        ],
    },
    {
        "nome": "Farmácia",
        "descricao": "Gestão de estoque, validade, insumos e links públicos da farmácia.",
        "cor": "amber",
        "area": "painel",
        "telas": [
            "dashboard",
            "farmacia_estoque",
            "farmacia_validade",
            "farmacia_links",
            "farmacia_insumos",
        ],
    },
    {
        "nome": "Oxigênio",
        "descricao": "Gestão de estoque, equipamentos respiratórios, empréstimos e empresas de oxigênio.",
        "cor": "teal",
        "area": "painel",
        "telas": [
            "dashboard",
            "oxigenio_estoque",
            "oxigenio_equipamentos",
            "oxigenio_emprestimos",
            "oxigenio_empresas",
            "oxigenio_relatorios",
        ],
    },
)


def _default_config_permissoes() -> dict:
    return {
        "area": "painel",
        "telas": [],
        "acoes": {},
        "permite_retroativo": True,
        "gerenciar_lancamentos_terceiros": False,
        "restringir_psf_unidade_medico": False,
        "restringir_medicos_especificos": False,
        "medicos_autorizados_ids": [],
        "restringir_cbos": False,
        "cbos_bloqueados": [],
        "restringir_tipos_marcacao_direta": False,
        "tipos_marcacao_direta_ids": [],
        "restringir_tipos_fila_tfd": False,
        "tipos_fila_tfd_ids": [],
        "restringir_tipos_fila_lab": False,
        "tipos_fila_lab_ids": [],
    }


def _normalizar_config_permissoes(db: Session, raw: dict) -> dict:
    area = str(raw.get("area") or "painel").strip()
    if area not in ("painel", "ferramentas"):
        raise ValueError("area inválida (use 'painel' ou 'ferramentas')")

    telas_raw = [str(t) for t in (raw.get("telas") or []) if str(t).strip()]
    telas = telas_to_list(telas_to_str(telas_raw))
    acoes = validar_acoes(raw.get("acoes") or {})

    medicos_ids = _validar_medicos_especificos_ids(
        db, raw.get("medicos_autorizados_ids")
    )
    cbos = _validar_cbos_bloqueados(db, raw.get("cbos_bloqueados"))
    tipos_md_ids = _validar_tipos_marcacao_ids(
        db, raw.get("tipos_marcacao_direta_ids")
    )
    tipos_tfd_ids = _validar_tipos_fila_ids(
        db, raw.get("tipos_fila_tfd_ids"), categoria="tfd"
    )
    tipos_lab_ids = _validar_tipos_fila_ids(
        db, raw.get("tipos_fila_lab_ids"), categoria="lab"
    )

    return {
        "area": area,
        "telas": telas,
        "acoes": acoes,
        "permite_retroativo": bool(raw.get("permite_retroativo", True)),
        "gerenciar_lancamentos_terceiros": bool(raw.get("gerenciar_lancamentos_terceiros", False)),
        "restringir_psf_unidade_medico": bool(
            raw.get("restringir_psf_unidade_medico", False)
        ),
        "restringir_medicos_especificos": bool(
            raw.get("restringir_medicos_especificos", False)
        ),
        "medicos_autorizados_ids": medicos_ids,
        "restringir_cbos": bool(raw.get("restringir_cbos", False)),
        "cbos_bloqueados": cbos,
        "restringir_tipos_marcacao_direta": bool(
            raw.get("restringir_tipos_marcacao_direta", False)
        ),
        "tipos_marcacao_direta_ids": tipos_md_ids,
        "restringir_tipos_fila_tfd": bool(raw.get("restringir_tipos_fila_tfd", False)),
        "tipos_fila_tfd_ids": tipos_tfd_ids,
        "restringir_tipos_fila_lab": bool(raw.get("restringir_tipos_fila_lab", False)),
        "tipos_fila_lab_ids": tipos_lab_ids,
    }


def extrair_config_base_usuario(db: Session, user: User) -> UsuarioConfigBaseOut:
    """Extrai somente configurações operacionais e travas do usuário, sem dados pessoais."""
    uid = getattr(user, "id", None)
    return UsuarioConfigBaseOut(
        area=user.area if user.area in ("painel", "ferramentas") else "painel",
        telas=telas_to_list(user.telas),
        acoes=acoes_map(user),
        permite_retroativo=bool(getattr(user, "permite_retroativo", True)),
        gerenciar_lancamentos_terceiros=bool(getattr(user, "gerenciar_lancamentos_terceiros", False)),
        restringir_psf_unidade_medico=bool(
            getattr(user, "restringir_psf_unidade_medico", False)
        ),
        restringir_medicos_especificos=bool(
            getattr(user, "restringir_medicos_especificos", False)
        ),
        medicos_autorizados_ids=ids_medicos_especificos_usuario(db, uid),
        restringir_cbos=bool(getattr(user, "restringir_cbos", False)),
        cbos_bloqueados=ids_cbos_bloqueados_usuario(db, uid),
        restringir_tipos_marcacao_direta=bool(
            getattr(user, "restringir_tipos_marcacao_direta", False)
        ),
        tipos_marcacao_direta_ids=ids_tipos_marcacao_usuario(db, uid),
        restringir_tipos_fila_tfd=bool(getattr(user, "restringir_tipos_fila_tfd", False)),
        tipos_fila_tfd_ids=ids_tipos_fila_usuario(db, uid, categoria="tfd"),
        restringir_tipos_fila_lab=bool(getattr(user, "restringir_tipos_fila_lab", False)),
        tipos_fila_lab_ids=ids_tipos_fila_usuario(db, uid, categoria="lab"),
    )


def _parse_permissoes_json(raw_json: str | None) -> dict:
    base = _default_config_permissoes()
    if not raw_json:
        return base
    try:
        parsed = json.loads(raw_json)
    except Exception:
        return base
    if not isinstance(parsed, dict):
        return base
    for key in _CAMPOS_CONFIG_PERFIL:
        if key in parsed:
            base[key] = parsed[key]
    return base


def _perfil_to_out(perfil: PerfilUsuarioTemplate) -> PerfilTemplateOut:
    cfg = _parse_permissoes_json(perfil.permissoes_json)
    return PerfilTemplateOut(
        id=int(perfil.id or 0),
        nome=perfil.nome,
        descricao=perfil.descricao,
        cor=perfil.cor,
        ativo=bool(perfil.ativo),
        padrao_sistema=bool(perfil.padrao_sistema),
        criado_por_id=perfil.criado_por_id,
        created_at=perfil.created_at,
        updated_at=perfil.updated_at,
        **cfg,
    )


def _registrar_auditoria_perfil(
    db: Session,
    actor: User | None,
    action: str,
    perfil: PerfilUsuarioTemplate,
    extra: dict | None = None,
) -> None:
    payload = {
        "perfil_id": perfil.id,
        "nome": perfil.nome,
        "ativo": bool(perfil.ativo),
        "padrao_sistema": bool(perfil.padrao_sistema),
    }
    if extra:
        payload.update(extra)
    db.add(
        AuditLog(
            user_id=getattr(actor, "id", None),
            user_name=(getattr(actor, "nome", "") or getattr(actor, "username", "") or "sistema")[:120],
            action=action,
            entity="PERFIL_USUARIO_TEMPLATE",
            entity_id=perfil.id,
            details=json.dumps(payload, ensure_ascii=False),
        )
    )


def seed_perfis_usuario_template(db: Session) -> int:
    """Popula de forma idempotente os presets iniciais de perfis/tags do sistema."""
    existentes = {
        p.nome.strip(): p
        for p in db.exec(select(PerfilUsuarioTemplate)).all()
        if p.nome
    }
    criados = 0
    for preset in PERFIS_PRESETS_SISTEMA:
        nome = preset["nome"]
        if nome in existentes:
            continue
        cfg = _default_config_permissoes()
        cfg["area"] = preset["area"]
        cfg["telas"] = sorted({t for t in preset["telas"] if t in TELAS_VALIDAS})
        perfil = PerfilUsuarioTemplate(
            nome=nome,
            descricao=preset["descricao"],
            cor=preset["cor"],
            ativo=True,
            padrao_sistema=True,
            permissoes_json=json.dumps(cfg, ensure_ascii=False),
        )
        db.add(perfil)
        criados += 1
    if criados:
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return 0
    return criados


def listar_perfis_template(
    db: Session,
    *,
    somente_ativos: bool = False,
    q: str = "",
) -> list[PerfilTemplateOut]:
    stmt = select(PerfilUsuarioTemplate)
    if somente_ativos:
        stmt = stmt.where(PerfilUsuarioTemplate.ativo == True)  # noqa: E712
    termo = (q or "").strip()
    if termo:
        like = f"%{termo}%"
        stmt = stmt.where(
            PerfilUsuarioTemplate.nome.ilike(like)
            | PerfilUsuarioTemplate.descricao.ilike(like)
        )
    stmt = stmt.order_by(
        PerfilUsuarioTemplate.padrao_sistema.desc(),
        PerfilUsuarioTemplate.nome.asc(),
    )
    rows = list(db.exec(stmt).all())
    return [_perfil_to_out(p) for p in rows]


def criar_perfil_template(
    db: Session,
    data: PerfilTemplateCreate,
    *,
    actor: User | None = None,
) -> PerfilTemplateOut:
    nome = data.nome.strip()
    if not nome:
        raise ValueError("Nome do perfil é obrigatório")
    existente = db.exec(
        select(PerfilUsuarioTemplate).where(PerfilUsuarioTemplate.nome == nome)
    ).first()
    if existente:
        raise ValueError("Já existe um perfil com este nome")

    if data.base_user_id is not None:
        base_user = db.get(User, data.base_user_id)
        if not base_user:
            raise ValueError("Usuário base não encontrado")
        config = extrair_config_base_usuario(db, base_user).model_dump()
    else:
        config = _default_config_permissoes()

    for campo in _CAMPOS_CONFIG_PERFIL:
        valor = getattr(data, campo, None)
        if valor is not None:
            config[campo] = valor

    config_norm = _normalizar_config_permissoes(db, config)
    agora = datetime.utcnow()
    perfil = PerfilUsuarioTemplate(
        nome=nome,
        descricao=(data.descricao or "").strip(),
        cor=(data.cor or "teal").strip() or "teal",
        ativo=bool(data.ativo),
        padrao_sistema=False,
        permissoes_json=json.dumps(config_norm, ensure_ascii=False),
        criado_por_id=getattr(actor, "id", None),
        created_at=agora,
        updated_at=agora,
    )
    db.add(perfil)
    db.flush()
    _registrar_auditoria_perfil(
        db,
        actor,
        "CREATE_PERFIL_TEMPLATE",
        perfil,
        {"base_user_id": data.base_user_id},
    )
    db.commit()
    db.refresh(perfil)
    return _perfil_to_out(perfil)


def atualizar_perfil_template(
    db: Session,
    perfil: PerfilUsuarioTemplate,
    data: PerfilTemplateUpdate,
    *,
    actor: User | None = None,
) -> PerfilTemplateOut:
    if data.nome is not None:
        nome = data.nome.strip()
        if not nome:
            raise ValueError("Nome do perfil é obrigatório")
        if nome != perfil.nome:
            conflito = db.exec(
                select(PerfilUsuarioTemplate).where(
                    PerfilUsuarioTemplate.nome == nome,
                    PerfilUsuarioTemplate.id != perfil.id,
                )
            ).first()
            if conflito:
                raise ValueError("Já existe um perfil com este nome")
            perfil.nome = nome

    if data.descricao is not None:
        perfil.descricao = data.descricao.strip()
    if data.cor is not None:
        perfil.cor = data.cor.strip() or "teal"
    if data.ativo is not None:
        perfil.ativo = bool(data.ativo)

    config = _parse_permissoes_json(perfil.permissoes_json)
    alterou_config = False
    for campo in _CAMPOS_CONFIG_PERFIL:
        valor = getattr(data, campo, None)
        if valor is not None:
            config[campo] = valor
            alterou_config = True

    if alterou_config:
        config_norm = _normalizar_config_permissoes(db, config)
        perfil.permissoes_json = json.dumps(config_norm, ensure_ascii=False)

    perfil.updated_at = datetime.utcnow()
    db.add(perfil)
    _registrar_auditoria_perfil(db, actor, "UPDATE_PERFIL_TEMPLATE", perfil)
    db.commit()
    db.refresh(perfil)
    return _perfil_to_out(perfil)


def alternar_ativo_perfil_template(
    db: Session,
    perfil: PerfilUsuarioTemplate,
    *,
    ativo: bool | None = None,
    actor: User | None = None,
) -> PerfilTemplateOut:
    perfil.ativo = (not perfil.ativo) if ativo is None else bool(ativo)
    perfil.updated_at = datetime.utcnow()
    db.add(perfil)
    _registrar_auditoria_perfil(
        db,
        actor,
        "TOGGLE_PERFIL_TEMPLATE",
        perfil,
        {"novo_ativo": bool(perfil.ativo)},
    )
    db.commit()
    db.refresh(perfil)
    return _perfil_to_out(perfil)
