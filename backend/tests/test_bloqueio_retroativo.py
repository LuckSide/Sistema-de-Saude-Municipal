from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.core.datas import hoje_local
from app.core.deps import get_current_user_senha_ok, get_db
from app.core.security import hash_password
from app.main import app
from app.models.cadastros_saude import UnidadeSaude
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import FilaPsf, Laboratorio, VagaLab
from app.models.tfd import Paciente, TipoFila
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
        yield db


@pytest.fixture(name="client")
def client_fixture(session: Session):
    app.dependency_overrides[get_db] = lambda: session
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_bloqueio_retroativo_tfd_e_sangue(client: TestClient, session: Session):
    hoje = hoje_local()
    ontem = hoje - timedelta(days=1)

    uni = UnidadeSaude(id=1, nome="PSF Centro", cnes="2145678", ativo=True)
    pac = Paciente(id=1, nome="Paciente Retroativo", cpf="11122233344", cns="700000000000001")
    lab = Laboratorio(id=1, nome="Lab Central", ativo=True)
    tf_tfd = TipoFila(id=1, nome="Exames TFD", categoria="tfd", ativo=True)
    tf_lab = TipoFila(id=2, nome="Sangue Rotina", categoria="lab", ativo=True)
    proc = SigtapProcedimento(
        id=1,
        codigo="0202010270",
        descricao="DOSAGEM DE GLICOSE",
        grupo="02",
        subgrupo="02",
        forma_organizacao="01",
        ativo=True,
    )
    vaga_ontem = VagaLab(
        id=1,
        laboratorio_id=1,
        data=ontem,
        vagas_totais=10,
        vagas_ocupadas=0,
        vagas_fila_ocupadas=0,
        ativo=True,
    )
    user_bloq = User(
        id=10,
        username="op_sem_retro",
        password_hash=hash_password("Senha@12345"),
        nome="Operador Sem Retroativo",
        area="painel",
        telas="tfd_exames,tfd_agenda,lab_fila,lab_marcacao,lab_agenda",
        permite_retroativo=False,
        is_superuser=False,
        is_active=True,
        must_change_password=False,
    )
    session.add_all([uni, pac, lab, tf_tfd, tf_lab, proc, vaga_ontem, user_bloq])
    session.commit()

    app.dependency_overrides[get_current_user_senha_ok] = lambda: user_bloq

    # 1) TFD individual com data_pedido ontem -> 403
    r1 = client.post(
        "/api/tfd/exames",
        json={
            "paciente_id": 1,
            "exame": "RAIO X",
            "especialidade": "Radiologia",
            "tipo_fila": "Exames TFD",
            "fila_id": 1,
            "data_pedido": ontem.isoformat(),
            "justificativa": "Justificativa clinica valida com mais de doze caracteres.",
        },
    )
    assert r1.status_code == 403

    # 2) TFD lote com item.data_pedido / item.data_agendada ontem (mesmo agendamento_direto=False) -> 403
    r2 = client.post(
        "/api/tfd/exames/lote",
        json={
            "tipo_fila": "Exames TFD",
            "exame": "RAIO X",
            "especialidade": "Radiologia",
            "data_pedido": hoje.isoformat(),
            "agendamento_direto": False,
            "justificativa_padrao": "Justificativa clinica valida com mais de doze caracteres.",
            "itens": [
                {
                    "paciente_id": 1,
                    "data_pedido": ontem.isoformat(),
                    "data_agendada": ontem.isoformat(),
                }
            ],
        },
    )
    assert r2.status_code == 403

    # 3) Fila de Exames de Sangue (FilaPsf) com data_pedido/data_solicitacao ontem -> 403
    r3 = client.post(
        "/api/exames/fila-psf",
        json={
            "paciente_id": 1,
            "especialidade": "Clínica Médica",
            "unidade_psf": "PSF Centro",
            "unidade_saude_id": 1,
            "medico_solicitante": "Dr. Teste",
            "data_solicitacao": ontem.isoformat(),
            "data_pedido": ontem.isoformat(),
            "justificativa": "Justificativa clinica valida com mais de doze caracteres.",
            "sigtap_ids": [1],
            "fila_id": 2,
            "tipo_fila": "Sangue Rotina",
        },
    )
    assert r3.status_code == 403

    # 4) FilaPsf com data de hoje -> 201
    r4 = client.post(
        "/api/exames/fila-psf",
        json={
            "paciente_id": 1,
            "especialidade": "Clínica Médica",
            "unidade_psf": "PSF Centro",
            "unidade_saude_id": 1,
            "medico_solicitante": "Dr. Teste",
            "data_solicitacao": hoje.isoformat(),
            "data_pedido": hoje.isoformat(),
            "justificativa": "Justificativa clinica valida com mais de doze caracteres.",
            "sigtap_ids": [1],
            "fila_id": 2,
            "tipo_fila": "Sangue Rotina",
        },
    )
    assert r4.status_code == 201
    fid = r4.json()["id"]

    # 5) Editar FilaPsf alterando para data de ontem -> 403
    r5 = client.put(
        f"/api/exames/fila-psf/{fid}",
        json={"data_pedido": ontem.isoformat(), "data_solicitacao": ontem.isoformat()},
    )
    assert r5.status_code == 403

    # 6) Agendar em lote na FilaPsf para ontem -> 403
    r6 = client.post(
        "/api/exames/fila-psf/agendar-lote",
        json={
            "fila_ids": [fid],
            "laboratorio_id": 1,
            "data_agendada": ontem.isoformat(),
            "hora_agendada": "07:00",
        },
    )
    assert r6.status_code == 403

    # 7) Solicitação direta Lab (SolicitacaoMestre) para ontem -> 403
    r7 = client.post(
        "/api/exames/solicitacoes",
        json={
            "paciente_id": 1,
            "laboratorio_id": 1,
            "data_agendada": ontem.isoformat(),
            "itens": [{"sigtap_id": 1, "quantidade": 1}],
        },
    )
    assert r7.status_code == 403
