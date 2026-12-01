from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select
from sqlalchemy.pool import StaticPool

from app.core.deps import get_db
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models.lab_fase6 import FilaPsf, ItemSolic, Laboratorio, SolicitacaoMestre
from app.models.tfd import ExameFila, Paciente, TipoFila
from app.models.user import User
from app.services.gerenciamento_dados import diagnosticar_laboratorio
from app.services.pec_sync import consolidar_pacientes_duplicados


@pytest.fixture
def mem_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def test_consolidar_pacientes_duplicados_cobre_nasc_1d_cns_e_pec_id(mem_db: Session):
    # 1. Mesmo CPF com 1 dia de diferenca na data de nascimento
    p1 = Paciente(
        nome="MARIA FERNANDA ASSIS DE OLIVEIRA",
        cpf="16805501601",
        cns="700004093522906",
        nascimento=date(2011, 1, 13),
        nome_mae="ANDREIA FATIMA DE ASSIS OLIVEIRA",
        co_seq_cidadao_pec=14052,
        codigo_prontuario="PR-100001",
    )
    p2 = Paciente(
        nome="MARIA FERNANDA ASSIS DE OLIVEIRA",
        cpf="16805501601",
        cns="700004093522906",
        nascimento=date(2011, 1, 14),
        nome_mae="ANDREIA FATIMA DE ASSIS OLIVEIRA",
        co_seq_cidadao_pec=37679,
        codigo_prontuario="PR-100002",
    )
    # 2. Mesmo CNS + Nome + Nascimento + Mae com CPFs divergentes
    p3 = Paciente(
        nome="EVALDO VITOR AMARAL",
        cpf="03364983658",
        cns="708904777352511",
        nascimento=date(1980, 5, 28),
        nome_mae="MARIA AMARAL",
        co_seq_cidadao_pec=1001,
        codigo_prontuario="PR-100003",
    )
    p4 = Paciente(
        nome="EVALDO VITOR AMARAL",
        cpf="08430184619",
        cns="708904777352511",
        nascimento=date(1980, 5, 28),
        nome_mae="MARIA AMARAL",
        co_seq_cidadao_pec=1002,
        codigo_prontuario="PR-100004",
    )
    # 3. Mesmo co_seq_cidadao_pec onde um nao tem CPF/CNS
    p5 = Paciente(
        nome="KLEBER OLIVEIRA SILVA",
        cpf="61050640802",
        cns="",
        nascimento=date(1990, 3, 10),
        nome_mae="ANA SILVA",
        co_seq_cidadao_pec=12755,
        codigo_prontuario="PR-100005",
    )
    p6 = Paciente(
        nome="KLEBER OLIVEIRA SILVA",
        cpf="",
        cns="",
        nascimento=date(1990, 3, 10),
        nome_mae="ANA SILVA",
        co_seq_cidadao_pec=12755,
        codigo_prontuario="PR-100006",
    )
    mem_db.add_all([p1, p2, p3, p4, p5, p6])
    mem_db.commit()

    res = consolidar_pacientes_duplicados(mem_db, remover_inelegiveis_sem_vinculo=False)
    restantes = list(mem_db.exec(select(Paciente)).all())
    assert res["duplicados_mesclados"] == 3
    assert len(restantes) == 3


def test_diagnosticar_laboratorio_ignora_itens_de_solicitacao_cancelada_e_aceita_solicitacao_mestre_id(mem_db: Session):
    pac = Paciente(nome="PACIENTE LAB", cpf="11122233344", codigo_prontuario="PR-200001")
    lab = Laboratorio(nome="LAB CENTRAL", cnes="1234567", ativo=True)
    mem_db.add_all([pac, lab])
    mem_db.commit()
    mem_db.refresh(pac)
    mem_db.refresh(lab)

    fila_principal = FilaPsf(
        paciente_id=pac.id,
        status="agendado",
        data_solicitacao=date(2026, 11, 30),
        data_agendada=date(2026, 12, 2),
    )
    mem_db.add(fila_principal)
    mem_db.commit()
    mem_db.refresh(fila_principal)

    mestre_cancelada = SolicitacaoMestre(
        codigo_solicitacao="LAB-CANC-1",
        public_token="tok-canc-1",
        paciente_id=pac.id,
        data_agendada=date(2026, 12, 1),
        laboratorio_id=lab.id,
        status="cancelado",
    )
    mestre_ativa = SolicitacaoMestre(
        codigo_solicitacao="LAB-ATIV-1",
        public_token="tok-ativ-1",
        paciente_id=pac.id,
        data_agendada=date(2026, 12, 2),
        laboratorio_id=lab.id,
        origem_fila_id=fila_principal.id,
        status="agendado",
    )
    mem_db.add_all([mestre_cancelada, mestre_ativa])
    mem_db.commit()
    mem_db.refresh(mestre_cancelada)
    mem_db.refresh(mestre_ativa)

    item_cancelado = ItemSolic(solicitacao_id=mestre_cancelada.id, sigtap_id=1, quantidade=1)
    item_ativo = ItemSolic(solicitacao_id=mestre_ativa.id, sigtap_id=1, quantidade=1)
    fila_vinculada = FilaPsf(
        paciente_id=pac.id,
        status="agendado",
        data_solicitacao=date(2026, 11, 30),
        data_agendada=date(2026, 12, 2),
    )
    mem_db.add_all([item_cancelado, item_ativo, fila_vinculada])
    mem_db.commit()

    _, incs = diagnosticar_laboratorio(mem_db)
    tipos = {i["tipo"] for i in incs}
    assert "item_lab_orfao" not in tipos
    assert "fila_psf_agendada_sem_mestre" not in tipos


def test_ignorar_agendados_e_bloqueio_exclusao_tipo_fila(mem_db: Session):
    admin = User(
        username="admin_test",
        nome="Admin",
        password_hash=hash_password("123456"),
        is_superuser=True,
        area="painel",
        is_active=True,
        must_change_password=False,
    )
    pac = Paciente(nome="PACIENTE VIAGEM", cpf="99988877766", codigo_prontuario="PR-300001")
    tipo = TipoFila(nome="FILA TESTE", tipo_fila="EXAME_LABORATORIAL", ativo=True)
    mem_db.add_all([admin, pac, tipo])
    mem_db.commit()
    mem_db.refresh(admin)
    mem_db.refresh(pac)
    mem_db.refresh(tipo)

    ex = ExameFila(
        paciente_id=pac.id,
        exame="ULTRASSOM",
        status="agendado",
        data_pedido=date(2026, 12, 1),
        data_agendada=date(2026, 12, 10),
        fila_id=tipo.id,
        ativo=True,
    )
    mem_db.add(ex)
    mem_db.commit()
    mem_db.refresh(ex)

    from app.api.v1.auth import get_current_user

    def _override_db():
        yield mem_db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        client = TestClient(app)
        headers = {}

        # 1. Candidato aparece antes de ignorar
        r1 = client.get("/api/tfd/viagens-fila/candidatos-agendados", headers=headers)
        assert r1.status_code == 200
        assert any(c["exame_fila_id"] == ex.id for c in r1.json())

        # 2. Ignorar candidato
        r2 = client.post("/api/tfd/viagens-fila/ignorar-agendados", json={"ids": [ex.id]}, headers=headers)
        assert r2.status_code == 200
        assert r2.json()["ignorados"] == 1

        # 3. Nao aparece mais nos candidatos
        r3 = client.get("/api/tfd/viagens-fila/candidatos-agendados", headers=headers)
        assert r3.status_code == 200
        assert all(c["exame_fila_id"] != ex.id for c in r3.json())

        # 4. Excluir TipoFila em uso retorna 409
        r4 = client.delete(f"/api/tfd/tipos/{tipo.id}", headers=headers)
        assert r4.status_code == 409
    finally:
        app.dependency_overrides.clear()
