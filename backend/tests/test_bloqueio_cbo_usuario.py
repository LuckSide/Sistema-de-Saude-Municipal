"""Bloqueio de lançamento por CBO específico (N:N usuarios_cbos_bloqueados).

Cobre:
- persistência e serialização de `restringir_cbos`/`cbos_bloqueados`;
- rejeição de lançamento quando o médico efetivo tem CBO bloqueado;
- aceitação de médico de outro CBO;
- filtro da listagem /api/medicos para o usuário com CBO bloqueado;
- atualização/limpeza dos vínculos no cadastro de usuário.
"""

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.deps import get_current_user, get_db, require_superuser
from app.main import app
from app.models.cadastros_saude import Medico
from app.models.user import User, UsuarioCboBloqueado
from app.schemas import UserCreate, UserUpdate
from app.services.users import (
    cbos_bloqueados_usuario,
    create_user,
    ids_cbos_bloqueados_usuario,
    to_out,
    update_user,
    users_to_out,
    validar_trava_psf_usuario,
)


@pytest.fixture(name="db")
def db_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        admin = User(
            id=1,
            username="admin",
            password_hash="hash",
            nome="Administrador",
            is_superuser=True,
            is_active=True,
            must_change_password=False,
        )
        m_radio = Medico(
            nome="Dra. Radio",
            crm="MG-2001",
            cbo_codigo="225125",
            cbo_descricao="Médico em radiologia e diagnóstico por imagem",
            ativo=True,
        )
        m_clinico = Medico(
            nome="Dr. Clínico",
            crm="MG-2002",
            cbo_codigo="225120",
            cbo_descricao="Médico clínico",
            ativo=True,
        )
        session.add_all([admin, m_radio, m_clinico])
        session.commit()
        for obj in (admin, m_radio, m_clinico):
            session.refresh(obj)
        yield session


def _criar_usuario_cbo_bloqueado(db: Session, cbos: list[str], username: str) -> User:
    user, _ = create_user(
        db,
        UserCreate(
            username=username,
            nome="Operador CBO",
            telas=["dashboard"],
            restringir_cbos=True,
            cbos_bloqueados=cbos,
        ),
    )
    user.must_change_password = False
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def test_criar_usuario_com_cbo_bloqueado_persiste_e_serializa(db: Session):
    user = _criar_usuario_cbo_bloqueado(db, ["225125"], "cbo.persistido")

    assert user.restringir_cbos is True
    assert ids_cbos_bloqueados_usuario(db, user.id) == ["225125"]
    assert cbos_bloqueados_usuario(db, user) == {"225125"}

    saida = to_out(user, db)
    assert saida["restringir_cbos"] is True
    assert saida["cbos_bloqueados"] == ["225125"]

    # Serialização em lote também inclui os CBOs bloqueados.
    lote = users_to_out([user], db)
    assert lote[0]["restringir_cbos"] is True
    assert lote[0]["cbos_bloqueados"] == ["225125"]

    # Exige ao menos um CBO ao ativar a trava.
    with pytest.raises(ValueError) as exc:
        create_user(
            db,
            UserCreate(
                username="cbo.vazio",
                nome="Sem CBO",
                telas=["dashboard"],
                restringir_cbos=True,
                cbos_bloqueados=[],
            ),
        )
    assert "ao menos um CBO" in str(exc.value)


def test_validar_trava_rejeita_medico_com_cbo_bloqueado(db: Session):
    user = _criar_usuario_cbo_bloqueado(db, ["225125"], "cbo.trava")
    m_radio = db.exec(select(Medico).where(Medico.crm == "MG-2001")).first()
    m_clinico = db.exec(select(Medico).where(Medico.crm == "MG-2002")).first()

    with pytest.raises(HTTPException) as exc:
        validar_trava_psf_usuario(db, user, None, m_radio.id, None)
    assert exc.value.status_code == 403
    assert "CBO 225125" in exc.value.detail
    assert "radiologia" in exc.value.detail.lower()

    _, mid_ok, _ = validar_trava_psf_usuario(db, user, None, m_clinico.id, None)
    assert mid_ok == m_clinico.id

    # Sem médico resolvido, não há bloqueio por CBO.
    _, mid_none, _ = validar_trava_psf_usuario(db, user, None, None, None)
    assert mid_none is None

    # Superusuário continua irrestrito.
    admin = db.get(User, 1)
    _, mid_admin, _ = validar_trava_psf_usuario(db, admin, None, m_radio.id, None)
    assert mid_admin == m_radio.id


def test_api_medicos_oculta_cbo_bloqueado(db: Session):
    user = _criar_usuario_cbo_bloqueado(db, ["225125"], "cbo.lista")
    m_radio = db.exec(select(Medico).where(Medico.crm == "MG-2001")).first()
    m_clinico = db.exec(select(Medico).where(Medico.crm == "MG-2002")).first()

    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        client = TestClient(app)
        resposta = client.get("/api/medicos", params={"somente_ativos": True})
        assert resposta.status_code == 200, resposta.text
        ids = {m["id"] for m in resposta.json()}
        assert m_clinico.id in ids
        assert m_radio.id not in ids
    finally:
        app.dependency_overrides.clear()


def test_update_remove_e_atualiza_cbos_bloqueados(db: Session):
    user = _criar_usuario_cbo_bloqueado(db, ["225125"], "cbo.update")

    update_user(
        db,
        user,
        UserUpdate(restringir_cbos=True, cbos_bloqueados=["225120"]),
    )
    assert ids_cbos_bloqueados_usuario(db, user.id) == ["225120"]
    saida = to_out(user, db)
    assert saida["cbos_bloqueados"] == ["225120"]

    # Desligar a trava limpa os vínculos.
    update_user(
        db,
        user,
        UserUpdate(restringir_cbos=False, cbos_bloqueados=[]),
    )
    assert ids_cbos_bloqueados_usuario(db, user.id) == []
    assert cbos_bloqueados_usuario(db, user) is None

    # Exclusão via API também remove os vínculos antes de apagar a conta.
    outro = _criar_usuario_cbo_bloqueado(db, ["225125"], "cbo.excluir")
    admin = db.get(User, 1)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[require_superuser] = lambda: admin
    try:
        client = TestClient(app)
        exclusao = client.delete(f"/api/usuarios/{outro.id}")
        assert exclusao.status_code == 204, exclusao.text
        restantes = db.exec(
            select(UsuarioCboBloqueado).where(
                UsuarioCboBloqueado.usuario_id == outro.id
            )
        ).all()
        assert restantes == []
    finally:
        app.dependency_overrides.clear()
