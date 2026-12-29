from datetime import date

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.deps import get_current_user, get_current_user_senha_ok, get_db, require_superuser
from app.main import app
from app.models.cadastros_saude import Medico, UnidadeSaude
from app.models.lab_fase6 import FilaPsf, Laboratorio
from app.models.tfd import ExameFila, Paciente, TipoFila
from app.models.user import User, UsuarioTipoFila


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        admin = User(
            id=1,
            username="admin",
            password_hash="hash",
            nome="Administrador",
            is_superuser=True,
            is_active=True,
            must_change_password=False,
        )
        pac = Paciente(
            id=10,
            nome="Maria Silva",
            cpf="111.222.333-44",
            cns="700000000000001",
            nascimento=date(1985, 5, 20),
        )
        uni = UnidadeSaude(id=1, nome="PSF Centro", cnes="1234567", ativo=True)
        med = Medico(id=1, nome="Dr. João", crm="12345", ativo=True)
        lab = Laboratorio(id=1, nome="Lab Central", ativo=True)

        tf_mamo = TipoFila(id=1, codigo="01", nome="MAMOGRAFIA", tipo_fila="REGULACAO_GERAL", ativo=True)
        tf_usg = TipoFila(id=2, codigo="02", nome="ULTRASSONOGRAFIA", tipo_fila="REGULACAO_GERAL", ativo=True)
        tf_sangue_rotina = TipoFila(
            id=3, codigo="03", nome="ROTINA SANGUE", tipo_fila="EXAME_LABORATORIAL", ativo=True
        )
        tf_sangue_prenatal = TipoFila(
            id=4, codigo="04", nome="PRE-NATAL SANGUE", tipo_fila="EXAME_LABORATORIAL", ativo=True
        )

        e_mamo = ExameFila(
            id=100,
            paciente_id=10,
            exame="Mamografia Bilateral",
            tipo_fila="MAMOGRAFIA",
            fila_id=1,
            data_pedido=date.today(),
            status="aguardando",
            ativo=True,
        )
        e_usg = ExameFila(
            id=101,
            paciente_id=10,
            exame="Ultrassonografia Abdominal",
            tipo_fila="ULTRASSONOGRAFIA",
            fila_id=2,
            data_pedido=date.today(),
            status="aguardando",
            ativo=True,
        )

        f_rotina = FilaPsf(
            id=200,
            codigo_solicitacao="LAB-200",
            paciente_id=10,
            especialidade="ROTINA SANGUE",
            unidade_psf="PSF Centro",
            medico_solicitante="Dr. João",
            data_solicitacao=date.today(),
            status="na_fila",
            fila_id=3,
            tipo_fila="ROTINA SANGUE",
        )
        f_prenatal = FilaPsf(
            id=201,
            codigo_solicitacao="LAB-201",
            paciente_id=10,
            especialidade="PRE-NATAL SANGUE",
            unidade_psf="PSF Centro",
            medico_solicitante="Dr. João",
            data_solicitacao=date.today(),
            status="na_fila",
            fila_id=4,
            tipo_fila="PRE-NATAL SANGUE",
        )

        db.add_all([admin, pac, uni, med, lab, tf_mamo, tf_usg, tf_sangue_rotina, tf_sangue_prenatal, e_mamo, e_usg, f_rotina, f_prenatal])
        db.commit()
        yield db


def _override_ator(session: Session, user: User):
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_current_user_senha_ok] = lambda: user
    app.dependency_overrides[require_superuser] = lambda: session.get(User, 1)


def test_crud_usuario_com_restricao_tipos_fila(session: Session):
    admin = session.get(User, 1)
    _override_ator(session, admin)
    try:
        client = TestClient(app)

        # Erro ao ativar trava TFD sem selecionar nenhuma fila
        r_err_tfd = client.post(
            "/api/usuarios/",
            json={
                "username": "op.erro.tfd",
                "nome": "Op Erro TFD",
                "area": "painel",
                "telas": ["tfd_exames"],
                "restringir_tipos_fila_tfd": True,
                "tipos_fila_tfd_ids": [],
            },
        )
        assert r_err_tfd.status_code == 400

        # Erro ao ativar trava Lab sem selecionar nenhuma fila
        r_err_lab = client.post(
            "/api/usuarios/",
            json={
                "username": "op.erro.lab",
                "nome": "Op Erro Lab",
                "area": "painel",
                "telas": ["lab_fila"],
                "restringir_tipos_fila_lab": True,
                "tipos_fila_lab_ids": [],
            },
        )
        assert r_err_lab.status_code == 400

        # Criação válida com trava em Mamografia (id=1) e Rotina Sangue (id=3)
        r_ok = client.post(
            "/api/usuarios/",
            json={
                "username": "op.restrito",
                "nome": "Operador Restrito",
                "area": "painel",
                "telas": ["tfd_exames", "tfd_agenda", "lab_fila", "lab_marcacao", "lab_agenda"],
                "restringir_tipos_fila_tfd": True,
                "tipos_fila_tfd_ids": [1],
                "restringir_tipos_fila_lab": True,
                "tipos_fila_lab_ids": [3],
            },
        )
        assert r_ok.status_code == 201, r_ok.text
        res_list = client.get("/api/usuarios/?q=op.restrito")
        assert res_list.status_code == 200
        body = res_list.json()["data"][0]
        assert body["restringir_tipos_fila_tfd"] is True
        assert body["tipos_fila_tfd_ids"] == [1]
        assert body["tipos_fila_tfd_nomes"] == ["MAMOGRAFIA"]
        assert body["restringir_tipos_fila_lab"] is True
        assert body["tipos_fila_lab_ids"] == [3]
        assert body["tipos_fila_lab_nomes"] == ["ROTINA SANGUE"]
    finally:
        app.dependency_overrides.clear()


def test_restricao_fila_tfd_listagem_e_bloqueio_403(session: Session):
    admin = session.get(User, 1)
    _override_ator(session, admin)
    client = TestClient(app)
    try:
        # Usuário restrito apenas à fila MAMOGRAFIA (id=1)
        r_u1 = client.post(
            "/api/usuarios/",
            json={
                "username": "op.mamo",
                "nome": "Operador Mamografia",
                "area": "painel",
                "telas": ["tfd_exames", "tfd_agenda"],
                "restringir_tipos_fila_tfd": True,
                "tipos_fila_tfd_ids": [1],
            },
        )
        assert r_u1.status_code == 201
        op_mamo = session.exec(select(User).where(User.username == "op.mamo")).first()

        # Usuário sem restrição (retrocompatibilidade)
        r_u2 = client.post(
            "/api/usuarios/",
            json={
                "username": "op.livre",
                "nome": "Operador Livre",
                "area": "painel",
                "telas": ["tfd_exames", "tfd_agenda"],
            },
        )
        assert r_u2.status_code == 201
        op_livre = session.exec(select(User).where(User.username == "op.livre")).first()

        # 1. Como operador livre: vê ambas as filas (MAMOGRAFIA e ULTRASSONOGRAFIA)
        _override_ator(session, op_livre)
        res_livre = client.get("/api/tfd/fila")
        assert res_livre.status_code == 200
        ids_livre = {x["id"] for x in res_livre.json()["data"]}
        assert {100, 101}.issubset(ids_livre)

        # 2. Como operador restrito: a VISUALIZAÇÃO continua livre — vê as duas
        # filas (a allowlist vale apenas para lançamento/liberação).
        _override_ator(session, op_mamo)
        res_mamo = client.get("/api/tfd/fila")
        assert res_mamo.status_code == 200
        ids_mamo = {x["id"] for x in res_mamo.json()["data"]}
        assert ids_mamo == {100, 101}

        # Busca por nome do exame também encontra o pedido do tipo restrito.
        res_busca = client.get("/api/tfd/fila?q=Ultrassonografia")
        assert res_busca.status_code == 200
        assert {x["id"] for x in res_busca.json()["data"]} == {101}

        # Detalhe do pedido acessível mesmo fora da allowlist legada.
        assert client.get("/api/tfd/exames/101").status_code == 200

        # GET /api/tfd/tipos respeita a allowlist: o tipo não liberado não
        # aparece no campo de busca/lançamento (a visualização da fila continua livre).
        res_tipos = client.get("/api/tfd/tipos")
        assert res_tipos.status_code == 200
        nomes_tfd = {t["nome"] for t in res_tipos.json()["data"] if t["tipo_fila"] != "EXAME_LABORATORIAL"}
        assert nomes_tfd == {"MAMOGRAFIA"}

        # 3. Bloqueio 403 ao tentar criar na fila ULTRASSONOGRAFIA
        res_create_403 = client.post(
            "/api/tfd/exames",
            json={
                "paciente_id": 10,
                "exame": "USG Pélvica",
                "especialidade": "Radiologia",
                "justificativa": "Investigação clínica de rotina",
                "tipo_fila": "ULTRASSONOGRAFIA",
                "fila_id": 2,
                "data_pedido": date.today().isoformat(),
            },
        )
        assert res_create_403.status_code == 403

        # 4. Bloqueio 403 ao tentar liberar/agendar em lote item da fila ULTRASSONOGRAFIA (id=101)
        res_lote_403 = client.put(
            "/api/tfd/exames/lote",
            json={
                "ids": [101],
                "data_agendada": date.today().isoformat(),
                "medico_id": 1,
                "unidade_saude_id": 1,
            },
        )
        assert res_lote_403.status_code == 403

        # 5. Bloqueio 403 ao tentar editar ou excluir item da fila ULTRASSONOGRAFIA (id=101)
        res_del_403 = client.delete("/api/tfd/exames/101?motivo=teste")
        assert res_del_403.status_code == 403

        # 6. Agendar item da fila permitida MAMOGRAFIA (id=100) funciona normalmente (200)
        res_lote_ok = client.put(
            "/api/tfd/exames/lote",
            json={
                "ids": [100],
                "data_agendada": date.today().isoformat(),
                "medico_id": 1,
                "unidade_saude_id": 1,
            },
        )
        assert res_lote_ok.status_code == 200, res_lote_ok.text
    finally:
        app.dependency_overrides.clear()


def test_lote_status_cancelamento_misto_processa_autorizados_e_reporta_pulados(
    session: Session,
):
    """Cancelar 37 pedidos de filas mistas como restrito não pode falhar tudo.

    A visualização da fila é livre, então a seleção mistura tipos fora da
    allowlist. O lote cancela os autorizados, mantém os demais intactos e
    devolve ``nao_autorizados``; se nenhum for autorizado, segue 403 total.
    """
    op = User(
        id=2,
        username="op.mamo.lote",
        password_hash="hash",
        nome="Operador Mamografia",
        telas="tfd_exames",
        acoes='{"tfd_exames": ["editar", "criar"]}',
        is_superuser=False,
        ativo=True,
        restringir_tipos_fila_tfd=True,
    )
    session.add(op)
    session.add(UsuarioTipoFila(usuario_id=2, tipo_fila_id=1))
    pedidos = []
    for i in range(37):
        eh_mamo = i < 29
        pedidos.append(
            ExameFila(
                id=300 + i,
                paciente_id=10,
                exame=f"Exame {i}",
                tipo_fila="MAMOGRAFIA" if eh_mamo else "ULTRASSONOGRAFIA",
                fila_id=1 if eh_mamo else 2,
                data_pedido=date.today(),
                status="aguardando",
                ativo=True,
            )
        )
    session.add_all(pedidos)
    session.commit()

    _override_ator(session, op)
    try:
        client = TestClient(app)
        ids_mamo = [p.id for p in pedidos if p.fila_id == 1]
        ids_usg = [p.id for p in pedidos if p.fila_id == 2]
        r = client.put(
            "/api/tfd/exames/lote",
            json={
                "ids": [p.id for p in pedidos],
                "status": "cancelado",
                "motivo_cancelamento": "Pedido duplicado",
            },
        )
        assert r.status_code == 200, r.text
        corpo = r.json()
        assert corpo["atualizados"] == 29
        assert corpo["nao_autorizados"] == sorted(ids_usg)
        assert corpo["nao_encontrados"] == []
        session.expire_all()
        assert all(session.get(ExameFila, i).status == "cancelado" for i in ids_mamo)
        assert all(session.get(ExameFila, i).status == "aguardando" for i in ids_usg)

        # Nenhum autorizado: mantém o bloqueio total (403).
        r2 = client.put(
            "/api/tfd/exames/lote",
            json={
                "ids": ids_usg,
                "status": "cancelado",
                "motivo_cancelamento": "Pedido duplicado",
            },
        )
        assert r2.status_code == 403, r2.text
    finally:
        app.dependency_overrides.clear()


def test_lancamento_sem_trava_geral_respeita_perfil(session: Session):
    """Não existe trava geral de lançamento: quem tem permissão pode criar.

    O controle fica no perfil do usuário (telas/ações e allowlist de filas).
    """
    admin = session.get(User, 1)
    _override_ator(session, admin)
    client = TestClient(app)
    try:
        r_user = client.post(
            "/api/usuarios/",
            json={
                "username": "op.lancamento.livre",
                "nome": "Operador Livre",
                "area": "painel",
                "telas": ["tfd_exames", "tfd_agenda"],
            },
        )
        assert r_user.status_code == 201, r_user.text
        op_livre = session.exec(
            select(User).where(User.username == "op.lancamento.livre")
        ).one()

        _override_ator(session, op_livre)
        me = client.get("/api/me")
        assert me.status_code == 200, me.text
        assert "tipos_fila_lancamento_bloqueados_ids" not in me.json()

        payload = {
            "paciente_id": 10,
            "exame": "USG Pélvica",
            "especialidade": "Radiologia",
            "justificativa": "Investigação clínica de rotina",
            "tipo_fila": "ULTRASSONOGRAFIA",
            "fila_id": 2,
            "data_pedido": date.today().isoformat(),
        }
        res = client.post("/api/tfd/exames", json=payload)
        assert res.status_code == 201, res.text

        payload_lote = {
            "tipo_fila": "MAMOGRAFIA",
            "exame": "Mamografia Bilateral",
            "fila_id": 1,
            "justificativa_padrao": "Investigação clínica de rotina",
            "data_pedido": date.today().isoformat(),
            "itens": [{"paciente_id": 10}],
        }
        res_lote = client.post("/api/tfd/exames/lote", json=payload_lote)
        assert res_lote.status_code == 201, res_lote.text
    finally:
        app.dependency_overrides.clear()


def test_restricao_fila_lab_listagem_e_bloqueio_403(session: Session):
    admin = session.get(User, 1)
    _override_ator(session, admin)
    client = TestClient(app)
    try:
        # Usuário restrito apenas à fila ROTINA SANGUE (id=3)
        r_u1 = client.post(
            "/api/usuarios/",
            json={
                "username": "op.lab.rotina",
                "nome": "Operador Lab Rotina",
                "area": "painel",
                "telas": ["lab_fila", "lab_marcacao", "lab_agenda"],
                "restringir_tipos_fila_lab": True,
                "tipos_fila_lab_ids": [3],
            },
        )
        assert r_u1.status_code == 201
        op_rotina = session.exec(select(User).where(User.username == "op.lab.rotina")).first()

        # Usuário sem restrição lab (retrocompatibilidade)
        r_u2 = client.post(
            "/api/usuarios/",
            json={
                "username": "op.lab.livre",
                "nome": "Operador Lab Livre",
                "area": "painel",
                "telas": ["lab_fila", "lab_marcacao", "lab_agenda"],
            },
        )
        assert r_u2.status_code == 201
        op_livre = session.exec(select(User).where(User.username == "op.lab.livre")).first()

        # 1. Operador livre vê ambas as filas (200 e 201)
        _override_ator(session, op_livre)
        res_livre = client.get("/api/exames/fila-psf")
        assert res_livre.status_code == 200
        ids_livre = {x["id"] for x in res_livre.json()["data"]}
        assert {200, 201}.issubset(ids_livre)

        # 2. Operador restrito vê apenas ROTINA SANGUE (id=200)
        _override_ator(session, op_rotina)
        res_rotina = client.get("/api/exames/fila-psf")
        assert res_rotina.status_code == 200
        ids_rotina = {x["id"] for x in res_rotina.json()["data"]}
        assert ids_rotina == {200}

        # 3. Bloqueio 403 ao criar na fila PRE-NATAL SANGUE (id=4)
        res_create_403 = client.post(
            "/api/exames/fila-psf",
            json={
                "paciente_id": 10,
                "especialidade": "PRE-NATAL SANGUE",
                "unidade_psf": "PSF Centro",
                "medico_solicitante": "Dr. João",
                "data_solicitacao": date.today().isoformat(),
                "fila_id": 4,
                "tipo_fila": "PRE-NATAL SANGUE",
            },
        )
        assert res_create_403.status_code == 403

        # 4. Bloqueio 403 ao alterar status ou excluir fila PRE-NATAL SANGUE (id=201)
        res_patch_403 = client.patch(
            "/api/exames/fila-psf/201",
            json={"status": "cancelado"},
        )
        assert res_patch_403.status_code == 403

        res_del_403 = client.delete("/api/exames/fila-psf/201")
        assert res_del_403.status_code == 403

        # 5. Bloqueio 403 ao tentar agendar em lote item da fila PRE-NATAL SANGUE (id=201)
        res_ag_403 = client.post(
            "/api/exames/fila-psf/agendar-lote",
            json={
                "fila_ids": [201],
                "laboratorio_id": 1,
                "data_agendada": date.today().isoformat(),
            },
        )
        assert res_ag_403.status_code == 403

        # 6. Operação na fila permitida ROTINA SANGUE (id=200) é autorizada
        res_patch_ok = client.patch(
            "/api/exames/fila-psf/200",
            json={"status": "cancelado", "motivo": "Pedido duplicado"},
        )
        assert res_patch_ok.status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_marcacao_direta_nao_e_tipo_tfd(session: Session):
    """Espelhos MARCACAO_DIRETA (SECRETARIA/Pré-Natal) não são filas TFD.

    Eles existem em tfd_tipos_fila apenas como espelho dos tipos de
    marcação direta do laboratório; a restrição deles é outra tabela.
    """
    from app.services.users import (
        _validar_tipos_fila_ids,
        ids_tipos_fila_usuario,
        tipos_fila_tfd_autorizados_usuario,
    )

    session.add(
        TipoFila(
            id=99,
            codigo="SECRETARIA",
            nome="SECRETARIA",
            tipo_fila="MARCACAO_DIRETA",
            ativo=True,
        )
    )
    restrito = User(
        id=50,
        username="op.restrito.md",
        password_hash="hash",
        nome="Op Restrito MD",
        is_superuser=False,
        is_active=True,
        must_change_password=False,
        restringir_tipos_fila_tfd=True,
    )
    session.add_all(
        [
            restrito,
            UsuarioTipoFila(usuario_id=50, tipo_fila_id=1),
            UsuarioTipoFila(usuario_id=50, tipo_fila_id=99),
        ]
    )
    session.commit()

    assert ids_tipos_fila_usuario(session, 50, "tfd") == [1]
    assert tipos_fila_tfd_autorizados_usuario(session, restrito) == {1}

    with pytest.raises(ValueError):
        _validar_tipos_fila_ids(session, [99], categoria="tfd")
    assert _validar_tipos_fila_ids(session, [1], categoria="tfd") == [1]
