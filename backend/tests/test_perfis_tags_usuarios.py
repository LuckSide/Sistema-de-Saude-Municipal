import json

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.deps import get_current_user, get_db
from app.main import app
from app.models.audit import AuditLog
from app.models.cadastros_saude import Medico, UnidadeSaude
from app.models.lab_fase6 import LabTipoMarcacaoDireta, Laboratorio
from app.models.tfd import Paciente, TipoFila
from app.models.user import (
    PerfilUsuarioTemplate,
    User,
    UsuarioCboBloqueado,
    UsuarioMedico,
    UsuarioTipoFila,
    UsuarioTipoMarcacaoDireta,
)
from app.services.users import PERFIS_PRESETS_SISTEMA, seed_perfis_usuario_template

CAMPOS_PII_PROIBIDOS = {
    "username",
    "password",
    "password_hash",
    "email",
    "medico_id",
    "unidade_saude_id",
    "laboratorio_id",
    "paciente_id",
    "must_change_password",
    "is_superuser",
}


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
            password_hash="hash_admin",
            nome="Administrador",
            area="ferramentas",
            telas="dashboard,usuarios",
            is_superuser=True,
            is_active=True,
            must_change_password=False,
        )
        comum = User(
            id=2,
            username="operador.comum",
            password_hash="hash_comum",
            nome="Operador Comum",
            area="painel",
            telas="dashboard,tfd_pacientes",
            acoes=json.dumps({"tfd_pacientes": ["ver"]}),
            is_superuser=False,
            is_active=True,
            must_change_password=False,
        )
        unidade = UnidadeSaude(id=10, nome="PSF Central")
        lab = Laboratorio(id=20, nome="Lab Municipal", ativo=True)
        pac = Paciente(id=30, nome="Paciente Vinculado", cpf="111.222.333-44")
        med1 = Medico(id=40, nome="Dr. Carlos", cns="700000000000040")
        med2 = Medico(id=41, nome="Dra. Ana", cns="700000000000041")
        tipo_md = LabTipoMarcacaoDireta(
            id=50, nome="Hemograma Direto", codigo="HEMO_DIR", ativo=True
        )
        fila_tfd = TipoFila(id=60, nome="TFD Cardiologia", tipo_fila="TFD", ativo=True)
        fila_lab = TipoFila(
            id=61,
            nome="Ex. Lab. Rotina",
            tipo_fila="EXAME_LABORATORIAL",
            ativo=True,
        )

        usuario_base = User(
            id=3,
            username="recepcao.psf.maria",
            password_hash="segredo_hash_123",
            nome="Maria da Silva",
            area="painel",
            telas="dashboard,tfd_pacientes,tfd_fila_lancamento,lab_fila",
            acoes=json.dumps(
                {
                    "tfd_pacientes": ["ver", "criar"],
                    "tfd_fila_lancamento": ["ver", "criar"],
                }
            ),
            medico_id=40,
            unidade_saude_id=10,
            laboratorio_id=20,
            paciente_id=30,
            permite_retroativo=False,
            restringir_psf_unidade_medico=True,
            restringir_medicos_especificos=True,
            restringir_cbos=True,
            restringir_tipos_marcacao_direta=True,
            restringir_tipos_fila_tfd=True,
            restringir_tipos_fila_lab=True,
            is_superuser=False,
            is_active=True,
            must_change_password=True,
        )

        db.add_all(
            [
                admin,
                comum,
                unidade,
                lab,
                pac,
                med1,
                med2,
                tipo_md,
                fila_tfd,
                fila_lab,
                usuario_base,
            ]
        )
        db.flush()
        db.add_all(
            [
                UsuarioMedico(usuario_id=3, medico_id=40),
                UsuarioMedico(usuario_id=3, medico_id=41),
                UsuarioCboBloqueado(usuario_id=3, cbo_codigo="225125"),
                UsuarioTipoMarcacaoDireta(usuario_id=3, tipo_marcacao_id=50),
                UsuarioTipoFila(usuario_id=3, tipo_fila_id=60),
                UsuarioTipoFila(usuario_id=3, tipo_fila_id=61),
            ]
        )
        db.commit()
        yield db


@pytest.fixture(name="client_admin")
def client_admin_fixture(session: Session):
    admin = session.get(User, 1)
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


@pytest.fixture(name="client_comum")
def client_comum_fixture(session: Session):
    comum = session.get(User, 2)
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: comum
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_seed_idempotente_presets_sistema(session: Session):
    criados_1 = seed_perfis_usuario_template(session)
    assert criados_1 == len(PERFIS_PRESETS_SISTEMA)

    # Segunda execução não deve duplicar
    criados_2 = seed_perfis_usuario_template(session)
    assert criados_2 == 0

    perfis = list(session.exec(select(PerfilUsuarioTemplate)).all())
    assert len(perfis) == len(PERFIS_PRESETS_SISTEMA)
    nomes = {p.nome for p in perfis}
    assert {
        "Operador TFD",
        "Recepção PSF",
        "Médico",
        "Laboratório",
        "Farmácia",
        "Oxigênio",
    }.issubset(nomes)
    assert all(p.padrao_sistema for p in perfis)
    assert len({p.cor for p in perfis}) == len(PERFIS_PRESETS_SISTEMA)


def test_crud_perfil_customizavel_e_auditoria(
    client_admin: TestClient, session: Session
):
    seed_perfis_usuario_template(session)

    # Criar
    res_create = client_admin.post(
        "/api/usuarios/perfis",
        json={
            "nome": "Regulação TFD Avançada",
            "descricao": "Perfil customizado de regulação",
            "cor": "rose",
            "area": "painel",
            "telas": ["dashboard", "tfd_pacientes", "tfd_exames"],
            "acoes": {"tfd_pacientes": ["ver", "editar"]},
            "permite_retroativo": False,
        },
    )
    assert res_create.status_code == 201, res_create.text
    criado = res_create.json()
    perfil_id = criado["id"]
    assert criado["nome"] == "Regulação TFD Avançada"
    assert criado["cor"] == "rose"
    assert criado["padrao_sistema"] is False
    assert criado["ativo"] is True
    assert criado["permite_retroativo"] is False
    assert set(criado["telas"]) == {"dashboard", "tfd_pacientes", "tfd_exames"}

    # Listar com filtro q
    res_list = client_admin.get("/api/usuarios/perfis?q=Avançada")
    assert res_list.status_code == 200
    assert len(res_list.json()) == 1

    # Editar
    res_put = client_admin.put(
        f"/api/usuarios/perfis/{perfil_id}",
        json={
            "descricao": "Descrição atualizada",
            "cor": "amber",
            "telas": ["dashboard", "tfd_pacientes"],
        },
    )
    assert res_put.status_code == 200, res_put.text
    editado = res_put.json()
    assert editado["descricao"] == "Descrição atualizada"
    assert editado["cor"] == "amber"
    assert set(editado["telas"]) == {"dashboard", "tfd_pacientes"}

    # Desativar (toggle) e filtrar somente_ativos
    res_off = client_admin.patch(f"/api/usuarios/perfis/{perfil_id}/ativo")
    assert res_off.status_code == 200
    assert res_off.json()["ativo"] is False

    ativos = client_admin.get("/api/usuarios/perfis?somente_ativos=true").json()
    assert all(p["id"] != perfil_id for p in ativos)

    # Reativar explicitamente
    res_on = client_admin.patch(
        f"/api/usuarios/perfis/{perfil_id}/ativo",
        json={"ativo": True},
    )
    assert res_on.status_code == 200
    assert res_on.json()["ativo"] is True

    # Auditoria registrada
    logs = list(
        session.exec(
            select(AuditLog).where(AuditLog.entity == "PERFIL_USUARIO_TEMPLATE")
        ).all()
    )
    acoes_log = {l.action for l in logs}
    assert {
        "CREATE_PERFIL_TEMPLATE",
        "UPDATE_PERFIL_TEMPLATE",
        "TOGGLE_PERFIL_TEMPLATE",
    }.issubset(acoes_log)


def test_criar_perfil_por_usuario_base_com_override_sem_vazar_pii(
    client_admin: TestClient, session: Session
):
    res = client_admin.post(
        "/api/usuarios/perfis",
        json={
            "nome": "Clone Recepção PSF",
            "descricao": "Clonado da Maria com override de retroativo",
            "cor": "emerald",
            "base_user_id": 3,
            "permite_retroativo": True,  # override do False do usuário base
        },
    )
    assert res.status_code == 201, res.text
    body = res.json()

    # Herdou travas e permissões do usuário base #3
    assert body["area"] == "painel"
    assert set(body["telas"]) == {
        "dashboard",
        "lab_fila",
        "tfd_fila_lancamento",
        "tfd_pacientes",
    }
    assert body["acoes"] == {
        "tfd_pacientes": ["ver", "criar"],
        "tfd_fila_lancamento": ["ver", "criar"],
    }
    assert body["restringir_psf_unidade_medico"] is True
    assert body["restringir_medicos_especificos"] is True
    assert body["medicos_autorizados_ids"] == [40, 41]
    assert body["restringir_cbos"] is True
    assert body["cbos_bloqueados"] == ["225125"]
    assert body["restringir_tipos_marcacao_direta"] is True
    assert body["tipos_marcacao_direta_ids"] == [50]
    assert body["restringir_tipos_fila_tfd"] is True
    assert body["tipos_fila_tfd_ids"] == [60]
    assert body["restringir_tipos_fila_lab"] is True
    assert body["tipos_fila_lab_ids"] == [61]
    # Override aplicado
    assert body["permite_retroativo"] is True

    # Garantia de isolamento de dados pessoais na resposta e no banco
    assert CAMPOS_PII_PROIBIDOS.isdisjoint(set(body.keys()))
    perfil_db = session.get(PerfilUsuarioTemplate, body["id"])
    assert perfil_db is not None
    raw_json = json.loads(perfil_db.permissoes_json)
    assert CAMPOS_PII_PROIBIDOS.isdisjoint(set(raw_json.keys()))
    assert "recepcao.psf.maria" not in perfil_db.permissoes_json
    assert "Maria da Silva" not in perfil_db.permissoes_json
    assert "segredo_hash_123" not in perfil_db.permissoes_json


def test_obter_configuracao_base_usuario_sem_vazar_pii(client_admin: TestClient):
    res = client_admin.get("/api/usuarios/3/configuracao-base")
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["area"] == "painel"
    assert data["permite_retroativo"] is False
    assert data["restringir_psf_unidade_medico"] is True
    assert data["medicos_autorizados_ids"] == [40, 41]
    assert data["cbos_bloqueados"] == ["225125"]
    assert data["tipos_marcacao_direta_ids"] == [50]
    assert data["tipos_fila_tfd_ids"] == [60]
    assert data["tipos_fila_lab_ids"] == [61]
    assert CAMPOS_PII_PROIBIDOS.isdisjoint(set(data.keys()))
    assert "nome" not in data


def test_rbac_bloqueia_usuario_sem_permissao_usuarios(client_comum: TestClient):
    assert client_comum.get("/api/usuarios/perfis").status_code == 403
    assert (
        client_comum.post(
            "/api/usuarios/perfis",
            json={"nome": "Invasor", "telas": ["dashboard"]},
        ).status_code
        == 403
    )
    assert client_comum.put("/api/usuarios/perfis/1", json={"nome": "X"}).status_code == 403
    assert client_comum.patch("/api/usuarios/perfis/1/ativo").status_code == 403
    assert client_comum.get("/api/usuarios/3/configuracao-base").status_code == 403
