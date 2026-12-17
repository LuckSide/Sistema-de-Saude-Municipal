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
from app.models.user import User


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


def test_trava_lancamento_bloqueia_tipos_sem_esconder_fila(session: Session):
    """Os 11 tipos têm lançamento bloqueado, mas a fila continua consultável.

    Isentos: Daniel/Erica/Joice, superusuários e contas sem acesso à tela de
    fila (`tfd_exames`) — ex.: perfil somente de lançamento PSF.
    """
    admin = session.get(User, 1)
    _override_ator(session, admin)
    client = TestClient(app)
    try:
        def _criar_user(username: str, telas: list[str]) -> User:
            r = client.post(
                "/api/usuarios/",
                json={
                    "username": username,
                    "nome": username.title(),
                    "area": "painel",
                    "telas": telas,
                },
            )
            assert r.status_code == 201, r.text
            return session.exec(select(User).where(User.username == username)).one()

        op_livre = _criar_user("op.lancamento.livre", ["tfd_exames", "tfd_agenda"])
        daniel = _criar_user("daniel", ["tfd_exames", "tfd_agenda"])
        lancamento_psf = _criar_user("lancamento.psf", ["tfd_fila_lancamento"])

        payload = {
            "paciente_id": 10,
            "exame": "USG Pélvica",
            "especialidade": "Radiologia",
            "justificativa": "Investigação clínica de rotina",
            "tipo_fila": "ULTRASSONOGRAFIA",
            "fila_id": 2,
            "data_pedido": date.today().isoformat(),
        }
        payload_lote = {
            "tipo_fila": "ULTRASSONOGRAFIA",
            "exame": "USG Pélvica",
            "fila_id": 2,
            "justificativa_padrao": "Investigação clínica de rotina",
            "data_pedido": date.today().isoformat(),
            "itens": [{"paciente_id": 10}],
        }

        # Usuário comum com acesso à fila: bloqueio só no lançamento.
        _override_ator(session, op_livre)
        res_me = client.get("/api/me")
        assert res_me.status_code == 200, res_me.text
        me = res_me.json()
        assert 4 in me["tipos_fila_lancamento_bloqueados_ids"]
        assert "ULTRASSONOGRAFIA" in me["tipos_fila_lancamento_bloqueados_nomes"]
        assert client.get("/api/tfd/fila").status_code == 200
        r_ind = client.post("/api/tfd/exames", json=payload)
        assert r_ind.status_code == 403, r_ind.text
        r_lote = client.post("/api/tfd/exames/lote", json=payload_lote)
        assert r_lote.status_code == 403, r_lote.text

        # Isentos por nome.
        _override_ator(session, daniel)
        me_daniel = client.get("/api/me").json()
        assert me_daniel["tipos_fila_lancamento_bloqueados_ids"] == []
        assert me_daniel["tipos_fila_lancamento_bloqueados_nomes"] == []
        assert client.post("/api/tfd/exames", json=payload).status_code == 201

        # Isento por não ter acesso à tela de fila (perfil só de lançamento PSF).
        _override_ator(session, lancamento_psf)
        me_psf = client.get("/api/me").json()
        assert me_psf["tipos_fila_lancamento_bloqueados_ids"] == []
        assert client.post("/api/tfd/exames", json=payload).status_code == 201

        # Matching também por ID, mesmo que o nome do tipo divirja.
        from app.services.users import tipo_fila_bloqueado_para_lancamento

        _override_ator(session, op_livre)
        assert tipo_fila_bloqueado_para_lancamento(
            session, op_livre, fila_id=18, tipo_fila_nome="TOMOGRAFIA COMPUTADORIZADA"
        ) is True
        assert tipo_fila_bloqueado_para_lancamento(
            session, op_livre, tipo_fila_nome="ULTRASSONOGRAFIA ABDOMINAL"
        ) is True
        assert tipo_fila_bloqueado_para_lancamento(
            session, op_livre, fila_id=1, tipo_fila_nome="MAMOGRAFIA"
        ) is False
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
