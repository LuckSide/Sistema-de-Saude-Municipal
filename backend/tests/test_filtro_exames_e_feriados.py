"""Filtro estrito de exames por fila/tipo e feriados no calendário laboratorial.

Cobre:
1. ``GET /api/lab/sigtap`` com ``fila_id``/``tipo_marcacao_direta_id`` retorna
   exclusivamente os códigos da lista permitida;
2. criação de fila e solicitação mestre rejeitam exame fora da lista;
3. ``GET /api/vagas/grade`` devolve feriado com descrição mesmo sem vaga;
4. criação/agendamento em data de feriado bloqueante é rejeitado;
5. datas trafegam como ``YYYY-MM-DD``.
"""

import json
import re
from datetime import date, timedelta

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    FilaPsf,
    LabFeriadoBloqueio,
    Laboratorio,
    VagaLab,
)
from app.models.settings import SystemSettings
from app.models.tfd import Paciente, TipoFila
from app.models.user import User
from app.services.lab_fase6 import agendar_lote_fila, criar_solicitacao_mestre
from app.services.marcacao_direta_service import criar_tipo
from app.schemas.lab_fase6 import LabTipoMarcacaoDiretaIn

DATA_VAGA = date(2027, 1, 15)
DATA_FERIADO = date(2027, 1, 20)
MES = "2027-01"


@pytest.fixture(name="db")
def db_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        admin = User(
            id=1,
            username="admin.filtro",
            password_hash="hash",
            nome="Administrador Filtro",
            is_superuser=True,
            is_active=True,
            must_change_password=False,
        )
        paciente = Paciente(
            id=1,
            nome="Paciente Filtro",
            cpf="11122233344",
            cns="898000000000001",
            ativo=True,
        )
        lab = Laboratorio(id=1, nome="Lab Filtro", ativo=True)
        fila = TipoFila(
            id=1,
            codigo="ROT",
            nome="ROTINA SANGUE",
            tipo_fila="EXAME_LABORATORIAL",
            ativo=True,
        )
        hemo = SigtapProcedimento(
            id=1, codigo="0202020380", descricao="HEMOGRAMA COMPLETO", valor_sa=5.0
        )
        b12 = SigtapProcedimento(
            id=2, codigo="0202010600", descricao="DOSAGEM DE VITAMINA B12", valor_sa=15.0
        )
        vaga = VagaLab(
            laboratorio_id=1,
            data=DATA_VAGA,
            vagas_totais=10,
            vagas_ocupadas=0,
            vagas_diretas_totais=10,
        )
        feriado = LabFeriadoBloqueio(
            id=1,
            data=DATA_FERIADO,
            descricao="Feriado Municipal de Guapé",
            bloquear_agendamento=True,
            laboratorio_id=None,
        )
        cfg = SystemSettings(
            id=1,
            exames_habilitados_sigtap="0202020380,0202010600",
            exames_por_tipo_fila_json=json.dumps(
                {
                    "ROTINA SANGUE": ["0202020380"],
                    "MARCACAO FILTRO": ["0202020380"],
                }
            ),
        )
        db.add_all([admin, paciente, lab, fila, hemo, b12, vaga, feriado, cfg])
        db.commit()

        # Tipo de marcação direta com lista estrita configurada.
        tipo = criar_tipo(
            db,
            LabTipoMarcacaoDiretaIn(
                nome="MARCACAO FILTRO",
                codigo="MARCACAO_FILTRO",
                limite_padrao_mensal=1000,
            ),
        )
        # Fila PSF na espera com exame permitido.
        fila_psf = FilaPsf(
            id=1,
            codigo_solicitacao="LAB-FILTRO-1",
            paciente_id=1,
            especialidade="ROTINA SANGUE",
            unidade_psf="PSF Centro",
            medico_solicitante="Dr. Teste",
            data_pedido=date.today(),
            data_solicitacao=date.today(),
            status="na_fila",
            fila_id=1,
            tipo_fila="ROTINA SANGUE",
            sigtap_ids_json=json.dumps([1]),
        )
        db.add(fila_psf)
        db.commit()

        setattr(db, "_tipo_marcacao_id", tipo.id)
        yield db


@pytest.fixture(name="client")
def client_fixture(db: Session):
    anteriores = dict(app.dependency_overrides)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user_senha_ok] = lambda: db.get(User, 1)
    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()
    app.dependency_overrides.update(anteriores)


def test_sigtap_filtra_por_fila_e_tipo_marcacao(db: Session, client: TestClient):
    # fila_id: apenas hemograma está liberado para ROTINA SANGUE.
    r = client.get("/api/lab/sigtap", params={"fila_id": 1, "apenas_laboratoriais": True})
    assert r.status_code == 200, r.text
    dados = r.json()["data"]
    assert [d["codigo"] for d in dados] == ["0202020380"]

    # tipo_servico_id é aceito como aliás de fila_id.
    r_alias = client.get(
        "/api/lab/sigtap", params={"tipo_servico_id": 1, "apenas_laboratoriais": True}
    )
    assert r_alias.status_code == 200
    assert [d["codigo"] for d in r_alias.json()["data"]] == ["0202020380"]

    # tipo_marcacao_direta_id: também restringe a lista configurada.
    tipo_id = getattr(db, "_tipo_marcacao_id")
    r_tipo = client.get(
        "/api/lab/sigtap",
        params={"tipo_marcacao_direta_id": tipo_id, "apenas_laboratoriais": True},
    )
    assert r_tipo.status_code == 200
    assert [d["codigo"] for d in r_tipo.json()["data"]] == ["0202020380"]

    # Busca textual por exame proibido não pode "vazar" o catálogo geral.
    r_b12 = client.get(
        "/api/lab/sigtap",
        params={"q": "B12", "fila_id": 1, "apenas_laboratoriais": True},
    )
    assert r_b12.status_code == 200
    assert r_b12.json()["data"] == []

    # fila inexistente é rejeitada explicitamente.
    r_invalida = client.get("/api/lab/sigtap", params={"fila_id": 9999})
    assert r_invalida.status_code == 404


def test_criacao_fila_e_solicitacao_rejeitam_exame_nao_liberado(db: Session, client: TestClient):
    r_fila = client.post(
        "/api/exames/fila-psf",
        json={
            "paciente_id": 1,
            "especialidade": "ROTINA SANGUE",
            "unidade_psf": "PSF Centro",
            "medico_solicitante": "Dr. Teste",
            "data_solicitacao": date.today().isoformat(),
            "fila_id": 1,
            "tipo_fila": "ROTINA SANGUE",
            "sigtap_ids": [2],
        },
    )
    assert r_fila.status_code == 422, r_fila.text
    assert "não autorizado" in str(r_fila.json()["detail"]).lower()

    tipo_id = getattr(db, "_tipo_marcacao_id")
    with pytest.raises(HTTPException) as exc:
        criar_solicitacao_mestre(
            db,
            paciente_id=1,
            data_agendada=DATA_VAGA,
            laboratorio_id=1,
            sigtap_ids=[2],
            agendado_por="admin.filtro",
            tipo_marcacao_direta_id=tipo_id,
        )
    assert exc.value.status_code == 422
    assert "não autorizado" in str(exc.value.detail).lower()


def test_grade_vagas_devolve_feriado_com_descricao_mesmo_sem_vaga(client: TestClient):
    r = client.get("/api/vagas/grade", params={"month": MES, "laboratorio_id": 1})
    assert r.status_code == 200, r.text
    linhas = r.json()

    feriado = next(x for x in linhas if x["data"] == DATA_FERIADO.isoformat())
    assert feriado["feriado"] is True
    assert feriado["feriado_bloqueante"] is True
    assert "Feriado Municipal" in feriado["motivo_bloqueio"]
    assert "Feriado Municipal" in feriado["feriado_descricao"]
    assert feriado["feriado_id"] == 1
    assert feriado["total"] == 0

    dia_vaga = next(x for x in linhas if x["data"] == DATA_VAGA.isoformat())
    assert dia_vaga["feriado"] is False
    assert dia_vaga["feriado_id"] is None


def test_agendamento_em_feriado_bloqueante_e_rejeitado(db: Session, client: TestClient):
    with pytest.raises(HTTPException) as exc:
        criar_solicitacao_mestre(
            db,
            paciente_id=1,
            data_agendada=DATA_FERIADO,
            laboratorio_id=1,
            sigtap_ids=[1],
            agendado_por="admin.filtro",
            tipo_marcacao_direta_id=getattr(db, "_tipo_marcacao_id"),
        )
    assert exc.value.status_code == 422
    assert "bloqueada" in str(exc.value.detail).lower()
    assert "Feriado Municipal" in str(exc.value.detail)

    with pytest.raises(HTTPException) as exc_lote:
        agendar_lote_fila(
            db,
            fila_ids=[1],
            laboratorio_id=1,
            data_agendada=DATA_FERIADO,
            hora_agendada="07:00",
            sigtap_ids=[1],
            agendado_por="admin.filtro",
        )
    assert exc_lote.value.status_code == 422
    assert "bloqueada" in str(exc_lote.value.detail).lower()

    # O lote via API também retorna 422 (e não um "ok" silencioso).
    r_lote = client.post(
        "/api/exames/fila-psf/agendar-lote",
        json={
            "fila_ids": [1],
            "laboratorio_id": 1,
            "data_agendada": DATA_FERIADO.isoformat(),
        },
    )
    assert r_lote.status_code == 422, r_lote.text
    assert "bloqueada" in str(r_lote.json()["detail"]).lower()

    # Data livre continua funcionando.
    mestre = criar_solicitacao_mestre(
        db,
        paciente_id=1,
        data_agendada=DATA_VAGA,
        laboratorio_id=1,
        sigtap_ids=[1],
        agendado_por="admin.filtro",
        tipo_marcacao_direta_id=getattr(db, "_tipo_marcacao_id"),
    )
    assert mestre.id is not None


def test_datas_iso_yyyy_mm_dd_na_grade(client: TestClient):
    r = client.get("/api/vagas/grade", params={"month": MES, "laboratorio_id": 1})
    assert r.status_code == 200
    padrao = re.compile(r"^\d{4}-\d{2}-\d{2}$")
    datas = [x["data"] for x in r.json()]
    assert datas
    assert all(padrao.match(d) for d in datas)
    assert DATA_FERIADO.isoformat() in datas
