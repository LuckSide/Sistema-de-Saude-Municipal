"""Restrição de lançamento por médicos específicos (N:N usuarios_medicos).

Cobre:
- bloqueio de médicos não autorizados no serviço central de travas;
- aceitação de médico por ID ou por nome livre;
- PSF-only travando apenas a unidade (qualquer médico é aceito);
- combinação PSF + médicos específicos (lista governa os médicos);
- filtro da listagem /api/medicos para o usuário restrito;
- persistência/edição dos vínculos no cadastro de usuário.
"""

from datetime import date

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.deps import get_current_user, get_db, require_superuser
from app.main import app
from app.models.cadastros_saude import Medico, UnidadeMedico, UnidadeSaude
from app.models.tfd import Paciente
from app.models.user import User, UsuarioMedico
from app.schemas import UserCreate, UserUpdate
from app.services.users import (
    create_user,
    to_out,
    update_user,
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
        m1 = Medico(nome="Dra. Ana Cardoso", crm="MG-1001", especialidade="Cardiologia", ativo=True)
        m2 = Medico(nome="Dr. Bruno Lima", crm="MG-1002", especialidade="Pediatria", ativo=True)
        m3 = Medico(nome="Dr. Carlos Fora", crm="MG-1003", especialidade="Ortopedia", ativo=True)
        unidade = UnidadeSaude(nome="PSF Central", cnes="2146479", medico_id=None, ativo=True)
        paciente = Paciente(
            id=10,
            nome="Maria Oliveira",
            cpf="111.222.333-44",
            cns="700000000000001",
            nascimento=date(1985, 5, 20),
        )
        session.add_all([admin, m1, m2, m3, unidade, paciente])
        session.commit()
        for obj in (admin, m1, m2, m3, unidade, paciente):
            session.refresh(obj)
        yield session


def _medico(db: Session, crm: str) -> Medico:
    return db.exec(select(Medico).where(Medico.crm == crm)).first()


def _unidade(db: Session) -> UnidadeSaude:
    return db.exec(select(UnidadeSaude).where(UnidadeSaude.cnes == "2146479")).first()


def _usuario_restrito(db: Session, medico_ids: list[int], **kwargs) -> User:
    user = User(
        username=f"restrito{len(medico_ids)}",
        password_hash="hash",
        nome="Operador Restrito",
        restringir_medicos_especificos=True,
        is_active=True,
        must_change_password=False,
        **kwargs,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    for mid in medico_ids:
        db.add(UsuarioMedico(usuario_id=user.id, medico_id=mid))
    db.commit()
    return user


def test_bloqueia_medico_nao_autorizado_e_aceita_id_ou_nome(db: Session):
    m1, m2, m3 = _medico(db, "MG-1001"), _medico(db, "MG-1002"), _medico(db, "MG-1003")
    user = _usuario_restrito(db, [m1.id, m2.id])

    uid, mid, nome = validar_trava_psf_usuario(db, user, None, m1.id, None)
    assert uid is None
    assert mid == m1.id
    assert nome == m1.nome

    # Nome livre autorizado é resolvido para o ID canônico.
    _, mid_nome, nome_nome = validar_trava_psf_usuario(db, user, None, None, m2.nome)
    assert mid_nome == m2.id
    assert nome_nome == m2.nome

    # Sem médico informado, assume o primeiro autorizado (compatível com o modo PSF).
    _, mid_padrao, nome_padrao = validar_trava_psf_usuario(db, user, None, None, None)
    assert mid_padrao == m1.id
    assert nome_padrao == m1.nome

    with pytest.raises(HTTPException) as exc:
        validar_trava_psf_usuario(db, user, None, m3.id, None)
    assert exc.value.status_code == 403
    assert "médicos autorizados" in exc.value.detail

    with pytest.raises(HTTPException) as exc:
        validar_trava_psf_usuario(db, user, None, None, m3.nome)
    assert exc.value.status_code == 403

    # Superusuário não é afetado pela trava.
    admin = db.get(User, 1)
    _, mid_admin, _ = validar_trava_psf_usuario(db, admin, None, m3.id, None)
    assert mid_admin == m3.id


def test_psf_only_trava_unidade_e_aceita_qualquer_medico(db: Session):
    """PSF-only trava somente a unidade; o médico não é restringido."""
    m1, m2, m3 = _medico(db, "MG-1001"), _medico(db, "MG-1002"), _medico(db, "MG-1003")
    unidade = _unidade(db)
    unidade.medico_id = m1.id
    db.add(unidade)
    db.add(UnidadeMedico(unidade_saude_id=unidade.id, medico_id=m2.id, ativo=True))
    db.commit()

    psf = User(
        username="psf.teste",
        password_hash="hash",
        unidade_saude_id=unidade.id,
        restringir_psf_unidade_medico=True,
    )
    db.add(psf)
    db.commit()
    db.refresh(psf)

    # PSF-only aceita qualquer médico, inclusive fora da unidade.
    for medico in (m1, m2, m3):
        uid, mid, nome = validar_trava_psf_usuario(db, psf, unidade.id, medico.id, None)
        assert uid == unidade.id
        assert mid == medico.id
        assert nome == medico.nome

    # Unidade diferente da do usuário continua bloqueada.
    with pytest.raises(HTTPException):
        validar_trava_psf_usuario(db, psf, unidade.id + 999, m1.id, None)

    # Nome livre também é resolvido para o médico informado, sem travar na unidade.
    _, mid_nome, nome_nome = validar_trava_psf_usuario(db, psf, unidade.id, None, m3.nome)
    assert mid_nome == m3.id
    assert nome_nome == m3.nome


def test_psf_com_lista_restringe_aos_autorizados_mesmo_da_unidade(db: Session):
    """PSF + médicos específicos: listagem governa, aceitando extras liberados."""
    m1, m2, m3 = _medico(db, "MG-1001"), _medico(db, "MG-1002"), _medico(db, "MG-1003")
    unidade = _unidade(db)
    unidade.medico_id = m1.id
    db.add(unidade)
    db.commit()

    psf = User(
        username="psf.lista",
        password_hash="hash",
        unidade_saude_id=unidade.id,
        restringir_psf_unidade_medico=True,
        restringir_medicos_especificos=True,
    )
    db.add(psf)
    db.commit()
    db.refresh(psf)
    # Apenas m2 (extra, fora da unidade) está autorizado.
    db.add(UsuarioMedico(usuario_id=psf.id, medico_id=m2.id))
    db.commit()

    # Médico extra autorizado é aceito, com a unidade travada.
    uid_extra, mid_extra, _ = validar_trava_psf_usuario(db, psf, unidade.id, m2.id, None)
    assert (uid_extra, mid_extra) == (unidade.id, m2.id)

    # Médico da unidade fora da lista é rejeitado.
    with pytest.raises(HTTPException) as exc:
        validar_trava_psf_usuario(db, psf, unidade.id, m1.id, None)
    assert exc.value.status_code == 403
    assert "médicos autorizados" in exc.value.detail

    # Médico totalmente fora da lista também é rejeitado.
    with pytest.raises(HTTPException):
        validar_trava_psf_usuario(db, psf, unidade.id, m3.id, None)

    # Sem médico informado, assume o primeiro autorizado (m2).
    _, mid_padrao, _ = validar_trava_psf_usuario(db, psf, unidade.id, None, None)
    assert mid_padrao == m2.id

    # Unidade segue travada mesmo com lista ativa.
    with pytest.raises(HTTPException):
        validar_trava_psf_usuario(db, psf, unidade.id + 999, m2.id, None)


def test_psf_com_medico_fixo_permite_adicionar_outros_medicos(db: Session):
    """Trava "somente nesta unidade e com o médico da unidade" + médicos extras.

    A unidade continua travada, o médico da unidade é fixado e médicos
    adicionais autorizados na conta também podem lançar.
    """
    m1, m2, m3 = _medico(db, "MG-1001"), _medico(db, "MG-1002"), _medico(db, "MG-1003")
    unidade = _unidade(db)
    unidade.medico_id = m1.id
    db.add(unidade)
    db.commit()

    user = User(
        username="psf.medico.fixo",
        password_hash="hash",
        nome="PSF Médico Fixo",
        unidade_saude_id=unidade.id,
        restringir_psf_unidade_medico=True,
        restringir_medicos_especificos=True,
        is_active=True,
        must_change_password=False,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    db.add(UsuarioMedico(usuario_id=user.id, medico_id=m1.id))
    db.add(UsuarioMedico(usuario_id=user.id, medico_id=m3.id))
    db.commit()

    # Unidade segue travada.
    with pytest.raises(HTTPException) as exc_uni:
        validar_trava_psf_usuario(db, user, unidade.id + 999, m1.id, None)
    assert exc_uni.value.status_code == 403

    # Médico da unidade (fixo) autorizado.
    uid, mid, _ = validar_trava_psf_usuario(db, user, unidade.id, m1.id, None)
    assert (uid, mid) == (unidade.id, m1.id)

    # Médico adicional liberado na conta, mesmo fora da unidade, também lança.
    uid_extra, mid_extra, _ = validar_trava_psf_usuario(db, user, unidade.id, m3.id, None)
    assert (uid_extra, mid_extra) == (unidade.id, m3.id)

    # Médico não autorizado continua bloqueado.
    with pytest.raises(HTTPException) as exc_bloq:
        validar_trava_psf_usuario(db, user, unidade.id, m2.id, None)
    assert exc_bloq.value.status_code == 403
    assert "médicos autorizados" in exc_bloq.value.detail

    # Sem médico informado, assume o médico da unidade (primeiro autorizado).
    _, mid_padrao, nome_padrao = validar_trava_psf_usuario(db, user, unidade.id, None, None)
    assert mid_padrao == m1.id
    assert nome_padrao == m1.nome


def test_listagem_medicos_filtra_usuario_restrito(db: Session):
    m1, m2, m3 = _medico(db, "MG-1001"), _medico(db, "MG-1002"), _medico(db, "MG-1003")
    user = _usuario_restrito(db, [m1.id, m2.id])

    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        client = TestClient(app)
        resposta = client.get("/api/medicos", params={"somente_ativos": True})
        assert resposta.status_code == 200, resposta.text
        ids = {m["id"] for m in resposta.json()}
        assert ids == {m1.id, m2.id}
        assert m3.id not in ids
    finally:
        app.dependency_overrides.clear()


def test_cadastro_persiste_e_atualiza_medicos_especificos(db: Session):
    m1, m2, m3 = _medico(db, "MG-1001"), _medico(db, "MG-1002"), _medico(db, "MG-1003")

    criado, _ = create_user(
        db,
        UserCreate(
            username="com.restricao",
            nome="Com Restrição",
            telas=["dashboard"],
            restringir_medicos_especificos=True,
            medicos_especificos_ids=[m1.id, m2.id],
        ),
    )
    assert criado.restringir_medicos_especificos is True
    ids = {
        int(v.medico_id)
        for v in db.exec(
            select(UsuarioMedico).where(UsuarioMedico.usuario_id == criado.id)
        ).all()
    }
    assert ids == {m1.id, m2.id}

    saida = to_out(criado, db)
    assert saida["restringir_medicos_especificos"] is True
    assert set(saida["medicos_especificos_ids"]) == {m1.id, m2.id}
    assert set(saida["medicos_especificos_nomes"]) == {m1.nome, m2.nome}

    # Atualiza a lista e remove os vínculos antigos.
    update_user(
        db,
        criado,
        UserUpdate(
            restringir_medicos_especificos=True,
            medicos_especificos_ids=[m3.id],
        ),
    )
    ids_novos = {
        int(v.medico_id)
        for v in db.exec(
            select(UsuarioMedico).where(UsuarioMedico.usuario_id == criado.id)
        ).all()
    }
    assert ids_novos == {m3.id}

    # Não permite ativar a trava sem nenhum médico autorizado.
    with pytest.raises(ValueError) as exc:
        create_user(
            db,
            UserCreate(
                username="sem.medico",
                nome="Sem Médico",
                telas=["dashboard"],
                restringir_medicos_especificos=True,
                medicos_especificos_ids=[],
            ),
        )
    assert "ao menos um médico" in str(exc.value)


def test_api_cadastro_e_edicao_de_medicos_especificos(db: Session):
    m1, m2, m3 = _medico(db, "MG-1001"), _medico(db, "MG-1002"), _medico(db, "MG-1003")
    admin = db.get(User, 1)

    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[require_superuser] = lambda: admin
    try:
        client = TestClient(app)
        criacao = client.post(
            "/api/usuarios/",
            json={
                "username": "api.restrito",
                "nome": "API Restrito",
                "telas": ["dashboard"],
                "restringir_medicos_especificos": True,
                "medicos_especificos_ids": [m1.id, m2.id],
            },
        )
        assert criacao.status_code == 201, criacao.text

        listagem = client.get("/api/usuarios/", params={"q": "api.restrito"}).json()
        usuario = next(u for u in listagem["data"] if u["username"] == "api.restrito")
        assert usuario["restringir_medicos_especificos"] is True
        assert set(usuario["medicos_especificos_ids"]) == {m1.id, m2.id}
        assert set(usuario["medicos_especificos_nomes"]) == {m1.nome, m2.nome}

        edicao = client.put(
            f"/api/usuarios/{usuario['id']}",
            json={
                "restringir_medicos_especificos": True,
                "medicos_especificos_ids": [m3.id],
            },
        )
        assert edicao.status_code == 200, edicao.text
        assert edicao.json()["medicos_especificos_ids"] == [m3.id]

        # Ativar a trava sem médicos é rejeitado com mensagem clara.
        invalido = client.post(
            "/api/usuarios/",
            json={
                "username": "api.sem.medico",
                "nome": "API Sem Médico",
                "telas": ["dashboard"],
                "restringir_medicos_especificos": True,
                "medicos_especificos_ids": [],
            },
        )
        assert invalido.status_code == 400
        assert "ao menos um médico" in invalido.json()["detail"]

        # Excluir a conta também remove os vínculos N:N (sem violar FK).
        exclusao = client.delete(f"/api/usuarios/{usuario['id']}")
        assert exclusao.status_code == 204, exclusao.text
        restantes = db.exec(
            select(UsuarioMedico).where(UsuarioMedico.usuario_id == usuario["id"])
        ).all()
        assert restantes == []
    finally:
        app.dependency_overrides.clear()


def test_listagem_acs_nao_sofre_restricao_de_medicos(db: Session):
    """ACS são referência para o cadastro do paciente e devem aparecer mesmo
    em contas com 'restringir médicos específicos' ativo."""
    m1 = _medico(db, "MG-1001")
    acs1 = Medico(
        nome="Agente Comunitária Um",
        cbo_codigo="515105",
        cbo_descricao="Agente comunitário de saúde",
        ativo=True,
    )
    acs2 = Medico(
        nome="Agente Comunitário Dois",
        cbo_codigo="515105",
        cbo_descricao="Agente comunitário de saúde",
        ativo=True,
    )
    generico = Medico(
        nome="Médico da Unidade / Responsável Técnico",
        cbo_codigo="225125",
        cbo_descricao="Médico clínico",
        ativo=True,
    )
    db.add_all([acs1, acs2, generico])
    db.commit()
    for obj in (acs1, acs2, generico):
        db.refresh(obj)

    user = _usuario_restrito(db, [m1.id])

    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        client = TestClient(app)

        # Consulta de ACS: ignora a trava de médicos e devolve todos os ACS.
        resposta = client.get(
            "/api/medicos", params={"somente_ativos": True, "tipo": "acs"}
        )
        assert resposta.status_code == 200, resposta.text
        ids = {m["id"] for m in resposta.json()}
        assert {acs1.id, acs2.id}.issubset(ids)
        assert generico.id not in ids

        # Consulta geral continua restrita ao médico autorizado.
        geral = client.get("/api/medicos", params={"somente_ativos": True})
        assert geral.status_code == 200, geral.text
        ids_geral = {m["id"] for m in geral.json()}
        assert ids_geral == {m1.id}
    finally:
        app.dependency_overrides.clear()
