"""Restrição de tipos de marcação direta por conta de usuário (N:N).

Cobre:
- lista explícita de tipos autorizados governando o lançamento direto;
- precedência da lista sobre o vínculo automático por unidade;
- filtro do contexto (seletor de tipo) e bloqueio de tipos não autorizados;
- persistência/edição dos vínculos no cadastro de usuário.
"""

from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.models.cadastros_saude import UnidadeSaude
from app.models.lab_fase6 import LabTipoMarcacaoDireta
from app.models.user import User, UsuarioTipoMarcacaoDireta
from app.schemas import UserCreate, UserUpdate
from app.schemas.lab_fase6 import LabTipoMarcacaoDiretaIn
from app.services.marcacao_direta_service import (
    contexto_usuario,
    criar_tipo,
    validar_acesso_tipo_usuario,
)
from app.services.users import create_user, to_out, update_user


@pytest.fixture(name="db")
def db_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _unidade(db: Session, nome: str) -> UnidadeSaude:
    unidade = UnidadeSaude(nome=nome, ativo=True)
    db.add(unidade)
    db.commit()
    db.refresh(unidade)
    return unidade


def _tipo(
    db: Session, *, codigo: str, unidade_id: int | None = None
) -> LabTipoMarcacaoDireta:
    return criar_tipo(
        db,
        LabTipoMarcacaoDiretaIn(
            nome=f"Tipo {codigo}",
            codigo=codigo,
            unidade_saude_id=unidade_id,
            limite_padrao_mensal=Decimal("100.00"),
        ),
    )


def _usuario(
    db: Session, tipos_ids: list[int], **kwargs
) -> User:
    user = User(
        username=f"tipos{len(tipos_ids)}",
        password_hash="hash",
        nome="Operador Tipos",
        restringir_tipos_marcacao_direta=True,
        is_active=True,
        must_change_password=False,
        **kwargs,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    for tipo_id in tipos_ids:
        db.add(UsuarioTipoMarcacaoDireta(usuario_id=user.id, tipo_marcacao_id=tipo_id))
    db.commit()
    return user


def test_lista_explicita_governa_mesmo_com_unidade_travada(db: Session):
    unidade = _unidade(db, "PSF Central")
    outra = _unidade(db, "Secretaria")
    tipo_uni = _tipo(db, codigo="UNI", unidade_id=unidade.id)
    tipo_outro = _tipo(db, codigo="SEC", unidade_id=outra.id)

    user = _usuario(
        db,
        [tipo_outro.id],
        unidade_saude_id=unidade.id,
        restringir_psf_unidade_medico=True,
    )

    # Tipo autorizado da conta, mesmo de outra unidade, é aceito.
    validar_acesso_tipo_usuario(db, user, tipo_outro.id)

    # Tipo da própria unidade, mas fora da lista autorizada, é bloqueado.
    with pytest.raises(HTTPException) as exc:
        validar_acesso_tipo_usuario(db, user, tipo_uni.id)
    assert exc.value.status_code == 403
    assert "não está autorizado" in exc.value.detail

    # Superusuário continua vendo todos.
    admin = User(username="admin", password_hash="x", is_superuser=True)
    validar_acesso_tipo_usuario(db, admin, tipo_uni.id)


def test_conta_sem_tipo_autorizado_bloqueia_com_orientacao(db: Session):
    tipo = _tipo(db, codigo="SEM")
    user = _usuario(db, [])

    with pytest.raises(HTTPException) as exc:
        validar_acesso_tipo_usuario(db, user, tipo.id)
    assert exc.value.status_code == 403
    assert "não possui tipo de marcação direta autorizado" in exc.value.detail


def test_contexto_filtra_tipos_autorizados(db: Session):
    unidade = _unidade(db, "PSF Contexto")
    t1 = _tipo(db, codigo="CTX1", unidade_id=unidade.id)
    t2 = _tipo(db, codigo="CTX2")
    user = _usuario(
        db,
        [t2.id],
        unidade_saude_id=unidade.id,
        restringir_psf_unidade_medico=True,
    )

    ctx = contexto_usuario(db, user, "2026-01")
    assert {int(t["id"]) for t in ctx["tipos"]} == {int(t2.id)}
    assert ctx["restrito_tipos"] is True
    assert ctx["restrito_unidade"] is False

    # Sem restrição de tipos, a unidade volta a governar.
    user.restringir_tipos_marcacao_direta = False
    db.add(user)
    db.commit()
    ctx_unidade = contexto_usuario(db, user, "2026-01")
    assert {int(t["id"]) for t in ctx_unidade["tipos"]} == {int(t1.id)}
    assert ctx_unidade["restrito_tipos"] is False
    assert ctx_unidade["restrito_unidade"] is True


def test_create_e_update_persistem_tipos_autorizados(db: Session):
    t1 = _tipo(db, codigo="PRS1")
    t2 = _tipo(db, codigo="PRS2")

    user, _ = create_user(
        db,
        UserCreate(
            username="operador.tipos",
            nome="Operador Tipos",
            telas=["lab_marcacao"],
            restringir_tipos_marcacao_direta=True,
            tipos_marcacao_direta_ids=[t1.id, t2.id],
        ),
    )
    out = to_out(user, db)
    assert out["restringir_tipos_marcacao_direta"] is True
    assert set(out["tipos_marcacao_direta_ids"]) == {t1.id, t2.id}
    assert set(out["tipos_marcacao_direta_nomes"]) == {t1.nome, t2.nome}

    # Atualiza para apenas um tipo.
    user = update_user(
        db,
        user,
        UserUpdate(tipos_marcacao_direta_ids=[t2.id]),
    )
    assert set(to_out(user, db)["tipos_marcacao_direta_ids"]) == {t2.id}

    # Desliga a trava: vínculos são limpos e a conta volta a ver todos.
    user = update_user(
        db,
        user,
        UserUpdate(restringir_tipos_marcacao_direta=False, tipos_marcacao_direta_ids=[]),
    )
    assert to_out(user, db)["tipos_marcacao_direta_ids"] == []
    assert user.restringir_tipos_marcacao_direta is False


def test_restricao_sem_tipos_e_rejeitada(db: Session):
    with pytest.raises(ValueError):
        create_user(
            db,
            UserCreate(
                username="sem.tipos",
                nome="Sem Tipos",
                telas=["lab_marcacao"],
                restringir_tipos_marcacao_direta=True,
                tipos_marcacao_direta_ids=[],
            ),
        )

    t1 = _tipo(db, codigo="VAL")
    user, _ = create_user(
        db,
        UserCreate(
            username="valido.tipos",
            nome="Válido",
            telas=["lab_marcacao"],
            restringir_tipos_marcacao_direta=True,
            tipos_marcacao_direta_ids=[t1.id],
        ),
    )
    with pytest.raises(ValueError):
        update_user(db, user, UserUpdate(tipos_marcacao_direta_ids=[]))
