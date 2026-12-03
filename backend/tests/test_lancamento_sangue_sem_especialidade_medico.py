"""Lançamento da fila de exames de sangue sem Especialidade/Médico.

Regra de negócio: a tela simplificada envia apenas a fila, o paciente, a
unidade, a data e os exames. O backend categoriza pelo TipoFila selecionado e
não exige vínculo de profissional.
"""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import FilaPsf, Laboratorio
from app.models.tfd import Paciente, TipoFila
from app.models.user import User
from app.schemas.lab_fase6 import FilaPsfIn


@pytest.fixture(name="db_session")
def db_session_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        laboratorio = Laboratorio(nome="Laboratório Municipal", ativo=True)
        paciente = Paciente(
            nome="Paciente Fila Simplificada",
            cpf="11122233344",
            cns="700000000000123",
            nascimento=date(1990, 1, 1),
            codigo_prontuario="PR-101010",
        )
        procedimento = SigtapProcedimento(
            codigo="0202010473",
            descricao="HEMOGRAMA COMPLETO",
            instrumento="BPA-C",
        )
        fila_rotina = TipoFila(
            codigo="31",
            nome="EX. LAB. PSF ROTINA",
            tipo_fila="EXAME_LABORATORIAL",
            ativo=True,
        )
        fila_hiperdia = TipoFila(
            codigo="32",
            nome="EX. LAB. HIPERDIA",
            tipo_fila="EXAME_LABORATORIAL",
            ativo=True,
        )
        session.add_all(
            [laboratorio, paciente, procedimento, fila_rotina, fila_hiperdia]
        )
        session.commit()
        for obj in (
            laboratorio,
            paciente,
            procedimento,
            fila_rotina,
            fila_hiperdia,
        ):
            session.refresh(obj)
        yield session


@pytest.fixture(name="client")
def client_fixture(db_session: Session):
    admin = User(
        id=99,
        username="coord_fila",
        nome="Coordenação Fila",
        password_hash="x",
        is_superuser=True,
        is_active=True,
        telas="lab,lab_fila,lab_marcacao",
    )

    def _override_db():
        yield db_session

    def _override_user():
        return admin

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user_senha_ok] = _override_user
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_fila_psf_in_aceita_sem_especialidade_e_sem_medico():
    payload = FilaPsfIn(
        paciente_id=1,
        unidade_psf="PSF Centro",
        justificativa="Investigação clínica de rotina persistente",
        sigtap_ids=[1],
    )
    assert payload.especialidade == ""
    assert payload.medico_solicitante == ""
    assert payload.medico_id is None


def test_post_fila_psf_sem_especialidade_deriva_tipo_da_fila(
    db_session: Session, client: TestClient
):
    paciente = db_session.exec(select(Paciente)).first()
    procedimento = db_session.exec(select(SigtapProcedimento)).first()
    fila = db_session.exec(
        select(TipoFila).where(TipoFila.nome == "EX. LAB. PSF ROTINA")
    ).first()

    resposta = client.post(
        "/api/exames/fila-psf",
        json={
            "paciente_id": paciente.id,
            "unidade_psf": "PSF Centro",
            "data_solicitacao": "2026-12-01",
            "data_pedido": "2026-12-01",
            "justificativa": "Investigação clínica de anemia ferropriva",
            "sigtap_ids": [procedimento.id],
            "fila_id": fila.id,
        },
    )
    assert resposta.status_code == 201, resposta.text
    criado = resposta.json()
    assert criado["fila_id"] == fila.id
    assert criado["tipo_fila"] == fila.nome
    assert criado["especialidade"] == fila.nome
    assert criado["medico_solicitante"] == ""
    assert criado["unidade_psf"] == "PSF Centro"

    persistido = db_session.get(FilaPsf, criado["id"])
    assert persistido is not None
    assert persistido.fila_id == fila.id
    assert persistido.tipo_fila == fila.nome
    assert persistido.medico_solicitante == ""


def test_post_fila_psf_usuario_restrito_a_medicos_sem_medico(
    db_session: Session, client: TestClient
):
    """Conta com trava de médicos específicos não pode exigir profissional na fila."""
    paciente = db_session.exec(select(Paciente)).first()
    procedimento = db_session.exec(select(SigtapProcedimento)).first()
    fila = db_session.exec(
        select(TipoFila).where(TipoFila.nome == "EX. LAB. HIPERDIA")
    ).first()
    operador = User(
        username="operador_restrito_fila",
        nome="Operador Restrito Fila",
        password_hash="x",
        telas="lab_fila",
        restringir_medicos_especificos=True,
        is_superuser=False,
        is_active=True,
    )
    db_session.add(operador)
    db_session.commit()

    app.dependency_overrides[get_current_user_senha_ok] = lambda: operador
    resposta = client.post(
        "/api/exames/fila-psf",
        json={
            "paciente_id": paciente.id,
            "unidade_psf": "PSF Centro",
            "data_solicitacao": "2026-12-01",
            "data_pedido": "2026-12-01",
            "justificativa": "Controle laboratorial de hipertensão arterial",
            "sigtap_ids": [procedimento.id],
            "fila_id": fila.id,
        },
    )

    assert resposta.status_code == 201, resposta.text
    criado = resposta.json()
    assert criado["tipo_fila"] == fila.nome
    assert criado["medico_solicitante"] == ""


def test_update_fila_psf_sem_especialidade_e_sem_medico(
    db_session: Session, client: TestClient
):
    paciente = db_session.exec(select(Paciente)).first()
    procedimento = db_session.exec(select(SigtapProcedimento)).first()
    fila_rotina = db_session.exec(
        select(TipoFila).where(TipoFila.nome == "EX. LAB. PSF ROTINA")
    ).first()
    fila_hiperdia = db_session.exec(
        select(TipoFila).where(TipoFila.nome == "EX. LAB. HIPERDIA")
    ).first()

    criado = client.post(
        "/api/exames/fila-psf",
        json={
            "paciente_id": paciente.id,
            "unidade_psf": "PSF Centro",
            "data_solicitacao": "2026-12-01",
            "data_pedido": "2026-12-01",
            "justificativa": "Investigação clínica de rotina prolongada",
            "sigtap_ids": [procedimento.id],
            "fila_id": fila_rotina.id,
        },
    )
    assert criado.status_code == 201, criado.text
    fila_id = criado.json()["id"]

    resposta = client.put(
        f"/api/exames/fila-psf/{fila_id}",
        json={
            "fila_id": fila_hiperdia.id,
            "unidade_psf": "PSF Bela Vista",
            "justificativa": "Paciente hipertenso com controle laboratorial",
        },
    )
    assert resposta.status_code == 200, resposta.text
    atualizado = resposta.json()
    assert atualizado["fila_id"] == fila_hiperdia.id
    assert atualizado["tipo_fila"] == fila_hiperdia.nome
    assert atualizado["medico_solicitante"] == ""
    assert atualizado["unidade_psf"] == "PSF Bela Vista"

    persistido = db_session.get(FilaPsf, fila_id)
    assert persistido is not None
    assert persistido.fila_id == fila_hiperdia.id
    assert persistido.tipo_fila == fila_hiperdia.nome
    assert persistido.medico_solicitante == ""
