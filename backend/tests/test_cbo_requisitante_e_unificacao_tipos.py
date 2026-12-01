"""CBO do médico requisitante (informativo) e unificação de tipos de marcação direta.

Cobre:
1. CBO divergente nunca bloqueia a requisição (``bloqueia_lancamento=False``).
2. ``FilaPsf`` grava snapshot do CBO do médico quando recebe ``medico_id``.
3. ``LabTipoMarcacaoDireta`` cria/renomeia o ``TipoFila`` espelho (MARCACAO_DIRETA).
4. ``/settings/exames-permitidos`` monta tipos dinâmicos (LABORATORIO/MARCACAO_DIRETA).
"""

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.cadastros_saude import Medico, UnidadeSaude
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import FilaPsf, LabTipoMarcacaoDireta
from app.models.tfd import Paciente, TipoFila
from app.models.user import User
from app.schemas.lab_fase6 import LabTipoMarcacaoDiretaIn
from app.services.marcacao_direta_service import atualizar_tipo, criar_tipo
from app.services.sigtap_hierarquia import validar_cbo_procedimento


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


def test_cbo_divergente_e_informativo_sem_bloqueio(db: Session):
    db.add(
        TipoFila(
            nome="TOMOGRAFIA COMPUTADORIZADA",
            codigo="TOMO",
            tipo_fila="REGULACAO_GERAL",
            ativo=True,
            cbos_permitidos='["225320"]',
            exigir_cbo_estrito=True,
        )
    )
    db.add(
        SigtapProcedimento(
            codigo="0206010010",
            descricao="TOMOGRAFIA COMPUTADORIZADA DE CRANIO",
        )
    )
    db.commit()

    res = validar_cbo_procedimento(
        db,
        codigo_procedimento="0206010010",
        cbo_profissional="225125",  # Clínico geral requisitante
        medico_nome="Dr. Clínico Geral",
        tipo_fila="TOMOGRAFIA COMPUTADORIZADA",
    )

    # A divergência continua sinalizada para exibição...
    assert res["compativel"] is False
    assert res["alerta"] and "divergente" in res["alerta"].lower()
    # ...mas nunca trava a requisição do médico requisitante.
    assert res["bloqueia_lancamento"] is False


def test_fila_psf_grava_snapshot_do_cbo_do_medico(db: Session):
    admin = User(
        id=1,
        username="admin_cbo",
        password_hash="x",
        nome="Administrador",
        is_superuser=True,
        is_active=True,
        telas="lab,lab_fila,lab_marcacao",
    )
    med = Medico(
        nome="Dra. Ana Radiologista",
        crm="MG-9001",
        cbo_codigo="225320",
        cbo_descricao="Médico em radiologia e diagnóstico por imagem",
        ativo=True,
    )
    unidade = UnidadeSaude(nome="PSF Central", cnes="2146479", ativo=True)
    pac = Paciente(
        nome="Maria Teste",
        cpf="111.222.333-44",
        cns="700000000000123",
        nascimento=date(1980, 1, 1),
    )
    proc = SigtapProcedimento(codigo="0202010473", descricao="HEMOGRAMA COMPLETO")
    db.add_all([admin, med, unidade, pac, proc])
    db.commit()
    for obj in (admin, med, unidade, pac, proc):
        db.refresh(obj)

    def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user_senha_ok] = lambda: admin
    try:
        client = TestClient(app)
        resp = client.post(
            "/api/exames/fila-psf",
            json={
                "paciente_id": pac.id,
                "especialidade": "Clínica Geral",
                "unidade_psf": unidade.nome,
                "unidade_saude_id": unidade.id,
                "medico_id": med.id,
                "medico_solicitante": med.nome,
                "data_solicitacao": "2026-11-20",
                "data_pedido": "2026-11-20",
                "justificativa": "Investigação clínica de anemia persistente",
                "sigtap_ids": [proc.id],
                "tipo_fila": "EXAMES LABORATORIAIS",
            },
        )
        assert resp.status_code == 201, resp.text
        criado = resp.json()
        assert criado["medico_cbo_codigo"] == "225320"
        assert criado["medico_cbo_descricao"].startswith("Médico em radiologia")
    finally:
        app.dependency_overrides.clear()

    fila = db.get(FilaPsf, criado["id"])
    assert fila is not None
    assert fila.medico_cbo_codigo == "225320"
    assert "radiologia" in fila.medico_cbo_descricao.lower()


def test_tipo_marcacao_direta_sincroniza_tipo_fila_espelho(db: Session):
    criado = criar_tipo(
        db,
        LabTipoMarcacaoDiretaIn(
            nome="CAPS",
            codigo="CAPS",
            limite_padrao_mensal=Decimal("1000.00"),
            ativo=True,
        ),
    )
    espelho = db.exec(
        select(TipoFila).where(TipoFila.nome == "CAPS")
    ).first()
    assert espelho is not None
    assert espelho.tipo_fila == "MARCACAO_DIRETA"
    assert espelho.ativo is True
    espelho_id = espelho.id

    atualizar_tipo(
        db,
        criado.id,
        LabTipoMarcacaoDiretaIn(
            nome="CAPS Adulto",
            codigo="CAPS_ADULTO",
            limite_padrao_mensal=Decimal("1200.00"),
            ativo=True,
        ),
    )
    espelho_atualizado = db.get(TipoFila, espelho_id)
    assert espelho_atualizado is not None
    assert espelho_atualizado.nome == "CAPS Adulto"
    assert espelho_atualizado.tipo_fila == "MARCACAO_DIRETA"
    # O nome antigo não permanece duplicado.
    assert (
        db.exec(select(TipoFila).where(TipoFila.nome == "CAPS")).first() is None
    )


def test_exames_permitidos_usa_tipos_dinamicos(db: Session):
    from app.api.v1.settings import obter_exames_permitidos

    admin = User(
        id=1,
        username="admin_settings",
        password_hash="x",
        nome="Administrador",
        is_superuser=True,
        is_active=True,
    )
    db.add(admin)
    db.add_all(
        [
            TipoFila(nome="EXAMES DE SANGUE PSF", codigo="SANGUE", tipo_fila="EXAME_LABORATORIAL", ativo=True),
            TipoFila(nome="CAPS", codigo="CAPS", tipo_fila="MARCACAO_DIRETA", ativo=True),
            TipoFila(nome="CONSULTAS ESPECIALIZADAS", codigo="CONS", tipo_fila="REGULACAO_GERAL", ativo=True),
            TipoFila(nome="CIRURGIAS APAC", codigo="APAC", tipo_fila="ALTA_COMPLEXIDADE", ativo=True),
        ]
    )
    db.commit()

    dados = obter_exames_permitidos(db=db, _user=admin)
    tipos = dados["tipos_fila"]
    nomes = {t["nome"] for t in tipos}
    categorias = {t["categoria"] for t in tipos}

    assert nomes == {"EXAMES DE SANGUE PSF", "CAPS"}
    assert categorias == {"LABORATORIO", "MARCACAO_DIRETA"}
    assert "CONSULTAS ESPECIALIZADAS" not in nomes
    assert "CIRURGIAS APAC" not in nomes
    # Não reintroduz a lista fixa legada.
    assert "EX. LAB. PSF ROTINA" not in nomes
    assert all(t["id"] == t["nome"] for t in tipos)
