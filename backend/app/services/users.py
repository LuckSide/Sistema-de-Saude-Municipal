import json
import secrets

from sqlmodel import Session, select
from sqlalchemy.exc import IntegrityError

from app.core.security import (
    SENHA_MIN_CARACTERES,
    hash_password,
    validar_forca_senha,
    verify_password,
)
from app.models.user import User
from app.schemas import UserCreate, UserUpdate
from app.services.permissoes import TODAS_TELAS, acoes_map, validar_acoes

TELAS_VALIDAS = set(TODAS_TELAS)

SENHA_MIN = SENHA_MIN_CARACTERES


def telas_to_str(telas: list[str]) -> str:
    limpas = sorted({t.strip() for t in telas if t.strip()})
    desconhecidas = [t for t in limpas if t not in TELAS_VALIDAS]
    if desconhecidas:
        raise ValueError(f"tela desconhecida: {', '.join(desconhecidas)}")
    return ",".join(limpas)


def telas_to_list(raw: str) -> list[str]:
    return [t for t in (raw or "").split(",") if t]


def validar_trava_psf_usuario(
    db: Session,
    ator: User | None,
    unidade_id_req: int | None = None,
    medico_id_req: int | None = None,
    medico_nome_req: str | None = None,
) -> tuple[int | None, int | None, str | None]:
    """Enforça trava de usuário PSF bloqueado para sua unidade e médico da unidade.

    Retorna (unidade_id_efetivo, medico_id_efetivo, medico_nome_efetivo).
    Lança HTTPException(403) se o usuário tentar lançar em outra unidade ou com outro médico.
    """
    if (
        not ator
        or getattr(ator, "is_superuser", False)
        or not getattr(ator, "restringir_psf_unidade_medico", False)
        or not getattr(ator, "unidade_saude_id", None)
    ):
        return unidade_id_req, medico_id_req, medico_nome_req

    from fastapi import HTTPException
    from sqlmodel import select
    from app.models.cadastros_saude import Medico, UnidadeMedico, UnidadeSaude

    uid_ator = int(ator.unidade_saude_id)
    if unidade_id_req is not None and int(unidade_id_req) != uid_ator:
        raise HTTPException(
            403,
            "Usuário bloqueado para lançar solicitações somente na sua unidade de saúde.",
        )

    uni = db.get(UnidadeSaude, uid_ator)
    # Médicos vinculados: campo principal legado + vínculos N:N da unidade.
    ids_vinculados: list[int] = []
    if uni and getattr(uni, "medico_id", None):
        ids_vinculados.append(int(uni.medico_id))
    try:
        for vinculo in db.exec(
            select(UnidadeMedico).where(
                UnidadeMedico.unidade_saude_id == uid_ator,
                UnidadeMedico.ativo == True,  # noqa: E712
            )
        ).all():
            if vinculo.medico_id not in ids_vinculados:
                ids_vinculados.append(int(vinculo.medico_id))
    except Exception:
        pass

    if ids_vinculados:
        med_id_uni = ids_vinculados[0]
        if medico_id_req is not None and int(medico_id_req) not in ids_vinculados:
            raise HTTPException(
                403,
                "Usuário bloqueado para lançar solicitações somente com médico vinculado à unidade.",
            )
        med_uni = db.get(Medico, int(medico_id_req or med_id_uni))
        nome_uni = med_uni.nome if med_uni else ""
        if medico_id_req is None and medico_nome_req and nome_uni:
            if medico_nome_req.strip().lower() != nome_uni.strip().lower():
                raise HTTPException(
                    403,
                    "Usuário bloqueado para lançar solicitações somente com médico vinculado à unidade.",
                )
        return uid_ator, int(medico_id_req or med_id_uni), (nome_uni or medico_nome_req)

    return uid_ator, medico_id_req, medico_nome_req


def _montar_user_out(
    user: User,
    unidade_nome: str | None = None,
    unidade_medico_id: int | None = None,
    unidade_medico_nome: str | None = None,
    lab_nome: str | None = None,
    paciente: object | None = None,
    perfil_profissional: dict | None = None,
) -> dict:
    pid = getattr(user, "paciente_id", None)
    p_nasc = getattr(paciente, "nascimento", None) if paciente else None
    perfil = perfil_profissional or {}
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
        "laboratorio_id": getattr(user, "laboratorio_id", None),
        "laboratorio_nome": lab_nome,
        "paciente_id": pid,
        "paciente_nome": getattr(paciente, "nome", None) if paciente else None,
        "paciente_cpf": getattr(paciente, "cpf", None) if paciente else None,
        "paciente_cns": getattr(paciente, "cns", None) if paciente else None,
        "paciente_telefone": getattr(paciente, "telefone", None) if paciente else None,
        "paciente_nascimento": p_nasc.isoformat() if p_nasc else None,
        "permite_retroativo": bool(getattr(user, "permite_retroativo", True)),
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
    return _montar_user_out(
        user,
        unidade_nome=unidade_nome,
        unidade_medico_id=unidade_medico_id,
        unidade_medico_nome=unidade_medico_nome,
        lab_nome=lab_nome,
        paciente=paciente,
        perfil_profissional=perfil_profissional,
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

    out_list = []
    for u in users:
        u_obj = unidades_objs.get(getattr(u, "unidade_saude_id", None))
        u_med_id = getattr(u_obj, "medico_id", None) if u_obj else None
        out_list.append(
            _montar_user_out(
                u,
                unidade_nome=u_obj.nome if u_obj else None,
                unidade_medico_id=u_med_id,
                unidade_medico_nome=medicos_u_map.get(u_med_id) if u_med_id else None,
                lab_nome=labs_map.get(getattr(u, "laboratorio_id", None)),
                paciente=pacs_map.get(getattr(u, "paciente_id", None)),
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
    restringir_psf = bool(getattr(data, "restringir_psf_unidade_medico", False))
    if restringir_psf and not uid_val:
        raise ValueError("Selecione a Unidade de Saúde / PSF para bloquear o lançamento por unidade e médico.")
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
        laboratorio_id=_validar_laboratorio_id(db, data.laboratorio_id),
        paciente_id=pid,
        permite_retroativo=data.permite_retroativo,
        is_superuser=data.is_superuser,
        is_active=data.is_active,
        must_change_password=True,
    )
    db.add(user)
    try:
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
    if "telas" in patch and patch["telas"] is not None:
        user.telas = telas_to_str(patch.pop("telas"))
    if "medico_id" in patch:
        user.medico_id = _validar_medico_id(db, patch.pop("medico_id"))
    if "unidade_saude_id" in patch:
        user.unidade_saude_id = _validar_unidade_id(db, patch.pop("unidade_saude_id"))
    if "restringir_psf_unidade_medico" in patch and patch["restringir_psf_unidade_medico"] is not None:
        user.restringir_psf_unidade_medico = bool(patch.pop("restringir_psf_unidade_medico"))
    if bool(getattr(user, "restringir_psf_unidade_medico", False)) and not user.unidade_saude_id:
        raise ValueError("Selecione a Unidade de Saúde / PSF para bloquear o lançamento por unidade e médico.")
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
    db.add(user)
    try:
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
    db.commit()
