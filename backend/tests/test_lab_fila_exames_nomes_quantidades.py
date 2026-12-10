"""Regressões dos exames da fila PSF:

- Nomes SIGTAP completos, mesmo quando contêm vírgula (não podem ser
  truncados por um parse ingênuo de ``observacoes``).
- Códigos SIGTAP reais expostos para a edição/detalhe (nada de ``#id``).
- IDs repetidos representam quantidade: exibição e custo do lote devem
  agregar em uma única linha, nunca em dois exames autorizados.
"""

import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.api.v1.lab_fase6 import _formatar_fila_out
from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    FilaPsf,
    ItemSolic,
    Laboratorio,
    SolicitacaoMestre,
    VagaLab,
)
from app.models.tfd import Paciente, TipoFila
from app.models.user import User
from app.schemas.lab_fase6 import LabLoteConsolidarIn, LabOrcamentoIn
from app.services.lab_lote_service import (
    calcular_custo_exames_fila,
    consolidar_lote_atomico,
    definir_orcamento_mensal,
)

NOME_COM_VIRGULA = "ANALISE DE CARACTERES FISICOS, ELEMENTOS E SEDIMENTO DA URINA"


@pytest.fixture(name="db_session")
def db_session_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        lab = Laboratorio(nome="Labcon Análises Clínicas", ativo=True)
        urina = SigtapProcedimento(
            codigo="0202050017",
            descricao=NOME_COM_VIRGULA,
            instrumento="BPA-C",
            valor_sa=3.70,
        )
        glicose = SigtapProcedimento(
            codigo="0202010295",
            descricao="DOSAGEM DE GLICOSE",
            instrumento="BPA-C",
            valor_sa=1.85,
        )
        pac = Paciente(
            nome="Maria das Dores Souza",
            cpf="123.456.789-00",
            cns="700000000000099",
            nascimento=date(1982, 4, 15),
            codigo_prontuario="PR-554433",
        )
        session.add_all([lab, urina, glicose, pac])
        session.commit()
        for obj in (lab, urina, glicose, pac):
            session.refresh(obj)
        yield session


@pytest.fixture(name="client")
def client_fixture(db_session: Session):
    admin_user = User(
        id=99,
        username="coord_psf",
        nome="Coordenação Saúde",
        password_hash="x",
        is_superuser=True,
        is_active=True,
        telas="lab,lab_fila,lab_marcacao",
    )

    def _override_db():
        yield db_session

    def _override_user():
        return admin_user

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user_senha_ok] = _override_user
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_formatar_fila_out_preserva_nome_com_virgula_e_codigo_real(db_session: Session):
    pac = db_session.exec(select(Paciente)).first()
    urina = db_session.exec(
        select(SigtapProcedimento).where(SigtapProcedimento.codigo == "0202050017")
    ).one()
    glicose = db_session.exec(
        select(SigtapProcedimento).where(SigtapProcedimento.codigo == "0202010295")
    ).one()

    fila = FilaPsf(
        paciente_id=pac.id,
        especialidade="Clínica Geral",
        unidade_psf="PSF Central",
        medico_solicitante="Dra. Ana",
        data_solicitacao=date(2026, 12, 1),
        data_pedido=date(2026, 12, 1),
        prioridade="rotina",
        status="na_fila",
        justificativa="Investigação clínica de rotina laboratorial",
        sigtap_ids_json=json.dumps([urina.id, urina.id, glicose.id]),
        # Texto legado com vírgula no nome: não deve ser usado quando há IDs.
        observacoes=f"Exames: {NOME_COM_VIRGULA}, DOSAGEM DE GLICOSE | SIGTAP_IDS:[1, 1, 2]",
    )
    db_session.add(fila)
    db_session.commit()
    db_session.refresh(fila)

    out = _formatar_fila_out(
        fila,
        pac,
        {
            urina.id: (urina.codigo, urina.descricao),
            glicose.id: (glicose.codigo, glicose.descricao),
        },
    )

    # Um exame por ID único, com quantidade agregada
    assert out.sigtap_ids == [urina.id, glicose.id]
    assert out.exames_quantidades == [2, 1]
    # Códigos reais, nunca o ID interno do banco
    assert out.exames_codigos == ["0202050017", "0202010295"]
    # Nome completo (a vírgula não corta o nome)
    assert out.exames_nomes[0] == NOME_COM_VIRGULA
    assert out.exames_nomes[1] == "DOSAGEM DE GLICOSE"


def test_get_fila_psf_expoe_codigos_e_quantidades(db_session: Session, client: TestClient):
    pac = db_session.exec(select(Paciente)).first()
    urina = db_session.exec(
        select(SigtapProcedimento).where(SigtapProcedimento.codigo == "0202050017")
    ).one()

    resp_create = client.post(
        "/api/exames/fila-psf",
        json={
            "paciente_id": pac.id,
            "especialidade": "Clínica Geral",
            "unidade_psf": "PSF Central Guapé",
            "medico_solicitante": "Dra. Ana Paula",
            "data_solicitacao": "2026-12-01",
            "data_pedido": "2026-12-01",
            "prioridade": "rotina",
            "justificativa": "Investigação clínica de rotina laboratorial",
            "sigtap_ids": [urina.id, urina.id],
            "tipo_fila": "EX. LAB. PSF ROTINA",
        },
    )
    assert resp_create.status_code == 201, resp_create.text
    criado = resp_create.json()
    assert criado["exames_codigos"] == ["0202050017"]
    assert criado["exames_nomes"] == [NOME_COM_VIRGULA]
    assert criado["exames_quantidades"] == [2]

    # A string estruturada precisa sobreviver íntegra (fonte de verdade)
    fila = db_session.get(FilaPsf, criado["id"])
    assert f"SIGTAP_IDS:{json.dumps([urina.id, urina.id])}" in fila.observacoes

    resp_list = client.get("/api/exames/fila-psf", params={"status": "na_fila"})
    assert resp_list.status_code == 200, resp_list.text
    item = next(i for i in resp_list.json()["data"] if i["id"] == criado["id"])
    assert item["exames_codigos"] == ["0202050017"]
    assert item["exames_nomes"] == [NOME_COM_VIRGULA]
    assert item["exames_quantidades"] == [2]


def test_custo_lote_agrega_exame_repetido_em_uma_linha(db_session: Session):
    urina = db_session.exec(
        select(SigtapProcedimento).where(SigtapProcedimento.codigo == "0202050017")
    ).one()

    custo, procs = calcular_custo_exames_fila(
        db_session,
        [urina.id, urina.id],
        cache_procs={},
        laboratorio_id=None,
        data_referencia=date(2026, 12, 1),
    )

    assert len(procs) == 1, "ID repetido não pode virar dois exames autorizados"
    assert procs[0].sigtap_id == urina.id
    assert procs[0].quantidade == 2
    assert procs[0].valor_unitario == pytest.approx(3.70)
    assert procs[0].valor_total == pytest.approx(7.40)
    assert custo == pytest.approx(7.40)


def test_lote_autoriza_exame_repetido_em_um_unico_item_com_quantidade(db_session: Session):
    """O caso real: exame de urina com quantidade 2 não pode gerar 2 itens."""
    competencia = date.today().strftime("%Y-%m")
    definir_orcamento_mensal(
        db_session, LabOrcamentoIn(competencia=competencia, teto_mensal=1000.0)
    )

    lab = db_session.exec(select(Laboratorio)).first()
    pac = db_session.exec(select(Paciente)).first()
    urina = db_session.exec(
        select(SigtapProcedimento).where(SigtapProcedimento.codigo == "0202050017")
    ).one()

    hoje = date.today()
    fila = FilaPsf(
        paciente_id=pac.id,
        unidade_psf="PSF Central",
        medico_solicitante="Dra. Ana",
        data_solicitacao=hoje,
        data_pedido=hoje,
        status="na_fila",
        prioridade="rotina",
        justificativa="Investigação clínica de rotina laboratorial",
        sigtap_ids_json=json.dumps([urina.id, urina.id]),
    )
    db_session.add(fila)
    db_session.commit()

    dt_agendada = hoje + timedelta(days=2)
    db_session.add(
        VagaLab(laboratorio_id=lab.id, data=dt_agendada, vagas_totais=5, vagas_ocupadas=0)
    )
    db_session.commit()

    lote = consolidar_lote_atomico(
        db_session,
        LabLoteConsolidarIn(
            competencia=competencia,
            laboratorio_id=lab.id,
            valor_solicitado=50.0,
            datas_agendamento=[dt_agendada],
            hora_padrao="07:15",
            observacoes="Lote de regressão de exame repetido",
        ),
        usuario_nome="Coordenação",
    )

    mestre = db_session.exec(
        select(SolicitacaoMestre).where(SolicitacaoMestre.lote_id == lote.id)
    ).one()
    itens = db_session.exec(
        select(ItemSolic).where(ItemSolic.solicitacao_id == mestre.id)
    ).all()

    assert len(itens) == 1, "O mesmo exame repetido deve virar um único item autorizado"
    assert itens[0].sigtap_id == urina.id
    assert itens[0].quantidade == 2
    # Dois exames (unidades) cobrados, mas em uma única linha
    assert lote.qtd_exames == 2
    assert lote.valor_consumido == pytest.approx(7.40)


def test_fila_rotina_com_especialidade_antiga_nao_aparece_em_ginecologia(
    db_session: Session, client: TestClient
):
    """Regressão do pedido real: Rotina com especialidade antiga de Ginecologia.

    A fila vinculada (``fila_id``/``tipo_fila``) é a fonte de verdade. Um valor
    legado em ``especialidade`` não pode fazer o pedido aparecer na fila de
    Ginecologia nem ao filtrar por ela.
    """
    pac = db_session.exec(select(Paciente)).first()
    urina = db_session.exec(
        select(SigtapProcedimento).where(SigtapProcedimento.codigo == "0202050017")
    ).one()
    rotina = TipoFila(
        codigo="25", nome="EX. LAB. PSF ROTINA", tipo_fila="EXAME_LABORATORIAL", ativo=True
    )
    gineco = TipoFila(
        codigo="28", nome="EX. LAB. GINECOLOGIA", tipo_fila="EXAME_LABORATORIAL", ativo=True
    )
    db_session.add_all([rotina, gineco])
    db_session.commit()
    db_session.refresh(rotina)
    db_session.refresh(gineco)

    resp = client.post(
        "/api/exames/fila-psf",
        json={
            "paciente_id": pac.id,
            "especialidade": "EX. LAB. GINECOLOGIA",  # valor antigo/incorreto
            "unidade_psf": "ESF Paraíso Aquático",
            "data_solicitacao": "2026-12-01",
            "data_pedido": "2026-12-01",
            "prioridade": "rotina",
            "justificativa": "Exames de rotina solicitados na consulta",
            "sigtap_ids": [urina.id],
            "fila_id": rotina.id,
            "tipo_fila": "EX. LAB. PSF ROTINA",
        },
    )
    assert resp.status_code == 201, resp.text
    criado = resp.json()
    assert criado["fila_id"] == rotina.id
    assert criado["tipo_fila"] == "EX. LAB. PSF ROTINA"
    assert criado["especialidade"] == "EX. LAB. PSF ROTINA"

    por_gineco = client.get("/api/exames/fila-psf", params={"fila_id": gineco.id})
    assert por_gineco.status_code == 200, por_gineco.text
    assert criado["id"] not in [i["id"] for i in por_gineco.json()["data"]]

    por_texto_gineco = client.get(
        "/api/exames/fila-psf", params={"tipo_fila": "EX. LAB. GINECOLOGIA"}
    )
    assert por_texto_gineco.status_code == 200, por_texto_gineco.text
    assert criado["id"] not in [i["id"] for i in por_texto_gineco.json()["data"]]

    por_rotina = client.get("/api/exames/fila-psf", params={"fila_id": rotina.id})
    assert por_rotina.status_code == 200, por_rotina.text
    assert criado["id"] in [i["id"] for i in por_rotina.json()["data"]]
