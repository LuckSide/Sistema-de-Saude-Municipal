"""Teto mensal por tipo de fila e cota diária por fila no motor de lotes.

Cobre a camada aditiva:

1. o gasto de uma fila (ROTINA) não afeta o saldo de outra (HIPERDIA);
2. contrato HTTP GET/POST de ``/api/lab/orcamentos-fila``;
3. consolidação bloqueada quando o lote excede apenas o teto da própria fila,
   mantendo o teto compartilhado legado intacto;
4. consolidação consome somente a cota diária da fila (``LabVagaFila``) e
   sincroniza o valor consumido no teto da fila.
"""

import json
from datetime import date, timedelta
from decimal import Decimal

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
    ItemSolic,
    Laboratorio,
    LabLoteLiberacao,
    LabOrcamentoFila,
    LabOrcamentoMensal,
    LabVagaFila,
    SolicitacaoMestre,
    VagaLab,
)
from app.models.tfd import Paciente, TipoFila
from app.models.user import User
from app.schemas.lab_fase6 import (
    LabLoteConsolidarIn,
    LabOrcamentoFilaIn,
    LabOrcamentoIn,
)
from app.services.lab_lote_service import (
    consolidar_lote_atomico,
    definir_orcamento_mensal,
)
from app.services.lab_orcamento_fila_service import (
    consumo_orcamento_fila,
    definir_orcamento_fila,
    saldo_disponivel_fila,
)
from app.services.lab_vagas_fila_service import capacidade_fila_dia

COMP = "2026-11"


@pytest.fixture(name="db_session")
def db_session_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        lab = Laboratorio(nome="Laboratório Central de Guapé", ativo=True)
        session.add(lab)
        session.flush()

        p1 = SigtapProcedimento(
            codigo="0202010473",
            descricao="HEMOGRAMA COMPLETO",
            instrumento="BPA-C",
            valor_sa=4.11,
        )
        p2 = SigtapProcedimento(
            codigo="0202010295",
            descricao="DOSAGEM DE GLICOSE",
            instrumento="BPA-C",
            valor_sa=1.85,
        )
        session.add_all([p1, p2])
        session.flush()

        pac = Paciente(
            nome="Maria Silva",
            cpf="111.111.111-11",
            cns="700000000000001",
            codigo_prontuario="PR-00001",
        )
        session.add(pac)
        session.add(
            User(
                id=1,
                username="admin_lab_fila",
                password_hash="hash",
                nome="Administrador Laboratório",
                is_superuser=True,
                is_active=True,
                must_change_password=False,
                telas="lab,lab_orcamento,lab_marcacao",
            )
        )
        session.commit()
        yield session


@pytest.fixture(name="client")
def client_fixture(db_session: Session):
    anteriores = dict(app.dependency_overrides)
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_user_senha_ok] = lambda: db_session.get(User, 1)
    client = TestClient(app)
    try:
        yield client
    finally:
        client.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(anteriores)


def _criar_tipo_fila(db: Session, nome: str, codigo: str) -> TipoFila:
    tipo = TipoFila(
        nome=nome,
        codigo=codigo,
        tipo_fila="EXAME_LABORATORIAL",
        ativo=True,
    )
    db.add(tipo)
    db.commit()
    db.refresh(tipo)
    return tipo


def _lote_consolidado(
    db: Session,
    *,
    tipo: TipoFila,
    valor: float,
    competencia: str = COMP,
    codigo: str = "LOTE-TESTE-0001",
) -> LabLoteLiberacao:
    lab = db.exec(select(Laboratorio)).first()
    pac = db.exec(select(Paciente)).first()
    proc = db.exec(select(SigtapProcedimento)).first()

    lote = LabLoteLiberacao(
        codigo_lote=codigo,
        competencia=competencia,
        fila_id=tipo.id,
        tipo_fila=tipo.nome,
        laboratorio_id=lab.id,
        laboratorio_nome=lab.nome,
        valor_solicitado=valor,
        valor_consumido=valor,
        qtd_pacientes=1,
        qtd_exames=1,
        status="consolidado",
    )
    db.add(lote)
    db.flush()

    mestre = SolicitacaoMestre(
        codigo_solicitacao=f"SOL-{codigo}",
        paciente_id=pac.id,
        data_agendada=date(2026, 11, 10),
        laboratorio_id=lab.id,
        status="agendado",
        lote_id=lote.id,
    )
    db.add(mestre)
    db.flush()

    db.add(
        ItemSolic(
            solicitacao_id=mestre.id,
            sigtap_id=proc.id,
            quantidade=1,
            valor_unitario_aplicado=valor,
        )
    )
    db.commit()
    db.refresh(lote)
    return lote


def _fila_com_exames(
    db: Session, sigtap_ids: list[int], tipo: TipoFila | None = None
) -> FilaPsf:
    pac = db.exec(select(Paciente)).first()
    fila = FilaPsf(
        paciente_id=pac.id,
        unidade_psf="PSF Centro",
        data_solicitacao=date.today() - timedelta(days=1),
        status="na_fila",
        prioridade="rotina",
        sigtap_ids_json=json.dumps(sigtap_ids),
        fila_id=tipo.id if tipo is not None else None,
        tipo_fila=tipo.nome if tipo is not None else "",
    )
    db.add(fila)
    db.commit()
    db.refresh(fila)
    return fila


# ==============================================================================
# 1. Isolamento do consumo entre filas
# ==============================================================================

def test_gasto_de_uma_fila_nao_afeta_o_saldo_de_outra(db_session: Session):
    rotina = _criar_tipo_fila(db_session, "ROTINA SANGUE", "ROTINA")
    hiperdia = _criar_tipo_fila(db_session, "HIPERDIA SANGUE", "HIPERDIA")

    definir_orcamento_fila(
        db_session,
        LabOrcamentoFilaIn(
            competencia=COMP,
            tipo_fila_id=rotina.id,
            teto_mensal=Decimal("100.00"),
        ),
        "Secretaria",
    )
    definir_orcamento_fila(
        db_session,
        LabOrcamentoFilaIn(
            competencia=COMP,
            tipo_fila_id=hiperdia.id,
            teto_mensal=Decimal("100.00"),
        ),
        "Secretaria",
    )

    _lote_consolidado(db_session, tipo=rotina, valor=40.0)

    assert consumo_orcamento_fila(db_session, COMP, rotina.id) == Decimal("40.00")
    assert consumo_orcamento_fila(db_session, COMP, hiperdia.id) == Decimal("0.00")
    assert saldo_disponivel_fila(db_session, COMP, rotina.id) == Decimal("60.00")
    assert saldo_disponivel_fila(db_session, COMP, hiperdia.id) == Decimal("100.00")


# ==============================================================================
# 2. Endpoints HTTP GET/POST /api/lab/orcamentos-fila
# ==============================================================================

def test_api_orcamentos_fila_roundtrip(db_session: Session, client: TestClient):
    tipo = _criar_tipo_fila(db_session, "ROTINA API", "ROTINA_API")
    sem_config = _criar_tipo_fila(db_session, "HIPERDIA API", "HIPERDIA_API")

    resposta = client.post(
        "/api/lab/orcamentos-fila",
        json={
            "competencia": COMP,
            "tipo_fila_id": tipo.id,
            "teto_mensal": "1234.56",
            "observacoes": "Teto da rotina",
        },
    )
    assert resposta.status_code == 201, resposta.text
    corpo = resposta.json()
    assert corpo["configurado"] is True
    assert corpo["tipo_fila_id"] == tipo.id
    assert corpo["tipo_fila_nome"] == tipo.nome
    assert float(corpo["teto_mensal"]) == 1234.56
    assert float(corpo["saldo_disponivel"]) == 1234.56
    assert float(corpo["valor_consumido"]) == 0.0

    consulta = client.get(
        "/api/lab/orcamentos-fila",
        params={"competencia": COMP, "tipo_fila_id": tipo.id},
    )
    assert consulta.status_code == 200, consulta.text
    dados = consulta.json()
    assert dados["configurado"] is True
    assert float(dados["teto_mensal"]) == 1234.56
    assert float(dados["saldo_disponivel"]) == 1234.56

    sem_teto = client.get(
        "/api/lab/orcamentos-fila",
        params={"competencia": COMP, "tipo_fila_id": sem_config.id},
    )
    assert sem_teto.status_code == 200, sem_teto.text
    vazio = sem_teto.json()
    assert vazio["configurado"] is False
    assert vazio["id"] == 0
    assert float(vazio["teto_mensal"]) == 0.0
    assert float(vazio["saldo_disponivel"]) == 0.0
    assert float(vazio["percentual_consumido"]) == 0.0
    assert vazio["tipo_fila_nome"] == sem_config.nome


# ==============================================================================
# 3. Consolidação limitada ao teto da própria fila
# ==============================================================================

def test_consolidacao_bloqueia_pelo_teto_da_fila_sem_tocar_no_legado(db_session: Session):
    rotina = _criar_tipo_fila(db_session, "ROTINA BLOQUEIO", "ROTINA_BLOQ")
    _criar_tipo_fila(db_session, "HIPERDIA BLOQUEIO", "HIPERDIA_BLOQ")

    # Verba compartilhada legada com folga de sobra.
    definir_orcamento_mensal(
        db_session, LabOrcamentoIn(competencia=COMP, teto_mensal=1000.0)
    )
    # Teto próprio da fila bem menor que o valor solicitado.
    definir_orcamento_fila(
        db_session,
        LabOrcamentoFilaIn(
            competencia=COMP,
            tipo_fila_id=rotina.id,
            teto_mensal=Decimal("10.00"),
        ),
        "Secretaria",
    )

    procs = db_session.exec(select(SigtapProcedimento)).all()
    _fila_com_exames(db_session, [procs[0].id, procs[1].id], tipo=rotina)  # 4.11 + 1.85

    lab = db_session.exec(select(Laboratorio)).first()
    dt_agendada = date.today() + timedelta(days=2)
    db_session.add(
        VagaLab(laboratorio_id=lab.id, data=dt_agendada, vagas_totais=10, vagas_ocupadas=0)
    )
    db_session.commit()

    with pytest.raises(HTTPException) as exc_info:
        consolidar_lote_atomico(
            db_session,
            LabLoteConsolidarIn(
                competencia=COMP,
                laboratorio_id=lab.id,
                fila_id=rotina.id,
                valor_solicitado=50.0,
                datas_agendamento=[dt_agendada],
            ),
            usuario_nome="Operador",
        )
    assert exc_info.value.status_code == 400
    assert "teto mensal" in exc_info.value.detail.lower()

    # Nada foi gravado e o teto compartilhado legado segue intacto.
    assert db_session.exec(select(LabLoteLiberacao)).all() == []
    orc = db_session.exec(
        select(LabOrcamentoMensal).where(LabOrcamentoMensal.competencia == COMP)
    ).first()
    assert orc.valor_consumido == 0.0
    config = db_session.exec(
        select(LabOrcamentoFila).where(
            LabOrcamentoFila.competencia == COMP,
            LabOrcamentoFila.tipo_fila_id == rotina.id,
        )
    ).first()
    assert config.valor_consumido == Decimal("0.00")


# ==============================================================================
# 4. Consolidação consome a cota diária da fila e sincroniza o teto
# ==============================================================================

def test_consolidacao_consome_cota_e_teto_proprios_da_fila(db_session: Session):
    rotina = _criar_tipo_fila(db_session, "ROTINA COTA", "ROTINA_COTA")
    hiperdia = _criar_tipo_fila(db_session, "HIPERDIA COTA", "HIPERDIA_COTA")

    definir_orcamento_fila(
        db_session,
        LabOrcamentoFilaIn(
            competencia=COMP,
            tipo_fila_id=rotina.id,
            teto_mensal=Decimal("100.00"),
        ),
        "Secretaria",
    )

    procs = db_session.exec(select(SigtapProcedimento)).all()
    fila = _fila_com_exames(db_session, [procs[0].id, procs[1].id], tipo=rotina)  # 5.96

    lab = db_session.exec(select(Laboratorio)).first()
    dt_agendada = date.today() + timedelta(days=3)
    while dt_agendada.weekday() >= 5:
        dt_agendada += timedelta(days=1)
    db_session.add(
        LabVagaFila(
            laboratorio_id=lab.id,
            tipo_fila_id=rotina.id,
            tipo_fila_nome=rotina.nome,
            data=dt_agendada,
            vagas_totais=5,
            vagas_ocupadas=0,
        )
    )
    db_session.commit()

    lote = consolidar_lote_atomico(
        db_session,
        LabLoteConsolidarIn(
            competencia=COMP,
            laboratorio_id=lab.id,
            fila_id=rotina.id,
            valor_solicitado=50.0,
            datas_agendamento=[dt_agendada],
        ),
        usuario_nome="Operador",
    )

    assert lote.id is not None
    assert lote.qtd_pacientes == 1
    assert lote.valor_consumido == pytest.approx(5.96)

    db_session.refresh(fila)
    assert fila.status == "agendado"

    config = db_session.exec(
        select(LabOrcamentoFila).where(
            LabOrcamentoFila.competencia == COMP,
            LabOrcamentoFila.tipo_fila_id == rotina.id,
        )
    ).first()
    assert config.valor_consumido == Decimal("5.96")

    cota = db_session.exec(
        select(LabVagaFila).where(
            LabVagaFila.laboratorio_id == lab.id,
            LabVagaFila.data == dt_agendada,
            LabVagaFila.tipo_fila_id == rotina.id,
        )
    ).first()
    assert cota.vagas_ocupadas == 1
    cap = capacidade_fila_dia(db_session, lab.id, dt_agendada, rotina.id)
    assert cap["configurada"] is True
    assert cap["vagas_totais"] == 5
    assert cap["vagas_disponiveis"] == 4

    # A fila vizinha permanece sem consumo.
    assert consumo_orcamento_fila(db_session, COMP, hiperdia.id) == Decimal("0.00")


def test_consumo_individual_ignora_especialidade_antiga_de_outra_fila(db_session: Session):
    """Agendamento individual de Rotina não consome o teto de outra fila.

    Regressão: ``lab_fila_psf.especialidade`` antiga pode conter o nome de
    outra fila. O vínculo atual (``fila_id``/``tipo_fila``) deve prevalecer.
    """
    rotina = _criar_tipo_fila(db_session, "ROTINA SANGUE", "ROTINA")
    hiperdia = _criar_tipo_fila(db_session, "HIPERDIA SANGUE", "HIPERDIA")
    procs = db_session.exec(select(SigtapProcedimento)).all()

    fila = _fila_com_exames(db_session, [procs[0].id], tipo=rotina)
    fila.especialidade = "HIPERDIA SANGUE"
    db_session.commit()

    lab = db_session.exec(select(Laboratorio)).first()
    mestre = SolicitacaoMestre(
        codigo_solicitacao="SOL-INDIVIDUAL-ROTINA",
        paciente_id=fila.paciente_id,
        data_agendada=date(2026, 11, 10),
        laboratorio_id=lab.id,
        status="agendado",
        origem_fila_id=fila.id,
        lote_id=None,
    )
    db_session.add(mestre)
    db_session.flush()
    db_session.add(
        ItemSolic(
            solicitacao_id=mestre.id,
            sigtap_id=procs[0].id,
            quantidade=1,
            valor_unitario_aplicado=4.11,
        )
    )
    db_session.commit()

    assert consumo_orcamento_fila(db_session, COMP, rotina.id) == Decimal("4.11")
    assert consumo_orcamento_fila(db_session, COMP, hiperdia.id) == Decimal("0.00")
