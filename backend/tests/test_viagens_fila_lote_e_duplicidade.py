"""Testes: edição em lote da fila de viagens e links de duplicidade.

Cobrem o endpoint POST /api/tfd/viagens-fila/lote e os links de visualização
retornados pela verificação de pedidos duplicados (TFD e Fila PSF).
"""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.api.v1.auth import get_current_user
from app.api.v1.lab_fase6 import get_db as get_db_lab
from app.api.v1.tfd import get_db as get_db_tfd
from app.core.deps import get_current_user_senha_ok, get_db as get_db_core
from app.main import app
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import FilaPsf, ItemSolic, SolicitacaoMestre
from app.models.tfd import ExameFila, Paciente, ViagemFila, ViagemPaciente
from app.models.user import User


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _admin(session: Session) -> User:
    admin = User(
        id=1,
        username="admin_lote",
        nome="Admin Lote",
        password_hash="x",
        is_active=True,
        is_superuser=True,
        must_change_password=False,
        telas="tfd,tfd_viagens,tfd_exames,tfd_fila_lancamento,lab,lab_fila,lab_marcacao",
    )
    session.add(admin)
    session.commit()
    return admin


@pytest.fixture(name="client")
def client_fixture(session: Session):
    _admin(session)

    def get_db_override():
        yield session

    def get_user_override():
        return session.get(User, 1)

    app.dependency_overrides[get_db_core] = get_db_override
    app.dependency_overrides[get_db_tfd] = get_db_override
    app.dependency_overrides[get_db_lab] = get_db_override
    app.dependency_overrides[get_current_user] = get_user_override
    app.dependency_overrides[get_current_user_senha_ok] = get_user_override
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def _paciente(session: Session, pid: int, nome: str) -> Paciente:
    pac = Paciente(
        id=pid,
        nome=nome,
        cpf="",
        cns="",
        nascimento=date(1990, 1, 1),
        telefone="",
        endereco="",
        endereco_numero="",
        bairro="",
        cep="",
        observacoes="",
    )
    session.add(pac)
    session.commit()
    return pac


def _fila(session: Session, paciente_id: int, **kwargs) -> ViagemFila:
    dados = {
        "paciente_id": paciente_id,
        "destino": "BELO HORIZONTE",
        "unidade": "HOSPITAL DAS CLINICAS",
        "tratamento": "CONSULTA",
        "data_consulta": date(2026, 12, 1),
        "prioridade": "rotina",
        "status": "aguardando",
    }
    dados.update(kwargs)
    obj = ViagemFila(**dados)
    session.add(obj)
    session.commit()
    session.refresh(obj)
    return obj


def test_lote_atualiza_campos_e_preserva_demais(session: Session, client: TestClient):
    _paciente(session, 1, "Paciente Um")
    _paciente(session, 2, "Paciente Dois")
    _paciente(session, 3, "Paciente Tres")
    f1 = _fila(session, 1)
    f2 = _fila(session, 2)
    f3 = _fila(session, 3, destino="CAMPINAS", status="cancelado")

    res = client.post(
        "/api/tfd/viagens-fila/lote",
        json={
            "ids": [f1.id, f2.id],
            "destino": "sao paulo",
            "unidade": "HOSPITAL DE CLINICAS DA USP",
            "data_consulta": "2026-12-15",
            "status": "aguardando",
            "prioridade": "urgente",
            "tratamento": "HEMODIALISE",
            "observacoes": "Edição em lote",
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["atualizados"] == 2
    assert body["nao_encontrados"] == []

    for fid in (f1.id, f2.id):
        session.expire_all()
        obj = session.get(ViagemFila, fid)
        assert obj.destino == "SAO PAULO"
        assert obj.unidade == "HOSPITAL DE CLINICAS DA USP"
        assert obj.data_consulta == date(2026, 12, 15)
        assert obj.status == "aguardando"
        assert obj.prioridade == "urgente"
        assert obj.tratamento == "HEMODIALISE"
        assert obj.observacoes == "Edição em lote"

    # Registro não selecionado permanece intacto.
    session.expire_all()
    intocado = session.get(ViagemFila, f3.id)
    assert intocado.destino == "CAMPINAS"
    assert intocado.status == "cancelado"
    assert intocado.prioridade == "rotina"


def test_lote_ignora_campos_nao_enviados_e_lista_nao_encontrados(
    session: Session, client: TestClient
):
    _paciente(session, 10, "Paciente Dez")
    f = _fila(session, 10, tratamento="CONSULTA", observacoes="Original")

    res = client.post(
        "/api/tfd/viagens-fila/lote",
        json={"ids": [f.id, 9999], "prioridade": "urgente"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["atualizados"] == 1
    assert body["nao_encontrados"] == [9999]

    session.expire_all()
    obj = session.get(ViagemFila, f.id)
    assert obj.prioridade == "urgente"
    # Campos não enviados não foram sobrescritos.
    assert obj.destino == "BELO HORIZONTE"
    assert obj.unidade == "HOSPITAL DAS CLINICAS"
    assert obj.tratamento == "CONSULTA"
    assert obj.observacoes == "Original"


def test_lote_rejeita_alocacao_sem_viagem(session: Session, client: TestClient):
    _paciente(session, 20, "Paciente Vinte")
    f = _fila(session, 20)

    res = client.post(
        "/api/tfd/viagens-fila/lote",
        json={"ids": [f.id], "status": "alocado"},
    )
    assert res.status_code == 400
    assert "quadro de viagens" in res.json()["detail"].lower()


def test_lote_sem_permissao_retorna_403(session: Session, client: TestClient):
    _paciente(session, 30, "Paciente Trinta")
    f = _fila(session, 30)
    restrito = User(
        id=2,
        username="restrito_viagens",
        nome="Restrito",
        password_hash="x",
        is_active=True,
        is_superuser=False,
        must_change_password=False,
        telas="tfd_viagens",
        acoes='{"tfd_viagens":["ver"]}',
    )
    session.add(restrito)
    session.commit()

    anterior = app.dependency_overrides[get_current_user_senha_ok]
    app.dependency_overrides[get_current_user_senha_ok] = lambda: restrito
    try:
        res = client.post(
            "/api/tfd/viagens-fila/lote",
            json={"ids": [f.id], "prioridade": "urgente"},
        )
    finally:
        app.dependency_overrides[get_current_user_senha_ok] = anterior

    assert res.status_code == 403

    session.expire_all()
    assert session.get(ViagemFila, f.id).prioridade == "rotina"


def test_link_duplicidade_tfd_inclui_status_todos_e_identificador(
    session: Session, client: TestClient
):
    _paciente(session, 40, "Paciente Duplicado TFD")
    exame = ExameFila(
        paciente_id=40,
        exame="ULTRASSONOGRAFIA ABDOMEN TOTAL",
        codigo_procedimento="0205020186",
        tipo_fila="ULTRASSONOGRAFIA",
        status="agendado",
        data_pedido=date(2026, 11, 1),
        medico_nome="Dr. Radiologista",
        unidade_nome="PSF Bela Vista",
        codigo_curto="EX-000777",
        ativo=True,
    )
    session.add(exame)
    session.commit()

    res = client.get(
        "/api/tfd/exames/verificar-duplicidade",
        params={"paciente_id": 40, "codigo_procedimento": "0205020186"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["duplicado"] is True
    pedido = res.json()["pedido"]
    link = pedido["link_visualizacao"]
    assert link.startswith("/fila-exames?")
    assert "status=todos" in link
    assert f"id={exame.id}" in link
    assert "q=EX-000777" in link


def test_link_duplicidade_lab_inclui_status_todos_e_identificador(
    session: Session, client: TestClient
):
    _paciente(session, 50, "Paciente Duplicado Lab")
    proc = SigtapProcedimento(
        id=77,
        codigo="0202010180",
        descricao="HEMOGRAMA COMPLETO",
        complexidade="AB",
        sexo="I",
        valor_sa=4.11,
        valor_sp=0.0,
        valor_sh=0.0,
        financiamento="01",
    )
    session.add(proc)
    session.commit()

    fila = FilaPsf(
        paciente_id=50,
        unidade_psf="PSF Bela Vista",
        medico_solicitante="Dra. Medica PSF",
        data_solicitacao=date(2026, 11, 3),
        status="na_fila",
        observacoes=f"Exames: HEMOGRAMA COMPLETO | SIGTAP_IDS:[{proc.id}]",
    )
    session.add(fila)
    session.commit()

    res = client.get(
        "/api/exames/verificar-duplicidade",
        params={"paciente_id": 50, "sigtap_id": proc.id},
    )
    assert res.status_code == 200, res.text
    pedido = res.json()["pedido"]
    assert pedido["tipo"] == "fila_psf"
    link = pedido["link_visualizacao"]
    assert link.startswith("/lab/fila?")
    assert "status=todos" in link
    assert f"q={fila.id}" in link


def test_link_duplicidade_lab_agendamento_abre_recepcao_com_busca(
    session: Session, client: TestClient
):
    _paciente(session, 60, "Paciente Agendado Lab")
    proc = SigtapProcedimento(
        id=78,
        codigo="0202010272",
        descricao="HEMOGRAMA COMPLETO",
        complexidade="AB",
        sexo="I",
        valor_sa=4.11,
        valor_sp=0.0,
        valor_sh=0.0,
    )
    session.add(proc)
    session.commit()
    mestre = SolicitacaoMestre(
        paciente_id=60,
        data_agendada=date(2026, 12, 2),
        laboratorio_id=1,
        status="agendado",
        medico_solicitante="Dra. Medica PSF",
        unidade_psf="PSF Bela Vista",
    )
    session.add(mestre)
    session.commit()
    session.refresh(mestre)
    session.add(
        ItemSolic(
            solicitacao_id=mestre.id,
            sigtap_id=proc.id,
            quantidade=1,
        )
    )
    session.commit()

    res = client.get(
        "/api/exames/verificar-duplicidade",
        params={"paciente_id": 60, "sigtap_id": proc.id},
    )
    assert res.status_code == 200, res.text
    pedido = res.json()["pedido"]
    assert pedido["tipo"] == "agendamento"
    # A Recepção do laboratório lê ?q= e exibe imediatamente a solicitação.
    assert pedido["link_visualizacao"] == f"/lab?q={mestre.id}"


def test_historico_unidades_inclui_passageiros_e_nao_quebra(
    session: Session, client: TestClient
):
    """Regressão: db.exec de uma coluna retorna escalares, não tuplas."""
    _paciente(session, 1, "Paciente Um")
    _fila(session, 1, unidade="HOSPITAL DAS CLINICAS")

    session.add(
        ViagemPaciente(
            viagem_id=999,
            paciente_id=1,
            unidade="SANTA CASA DE POUSO ALEGRE",
        )
    )
    session.commit()

    res = client.get("/api/tfd/viagens/unidades-historico")
    assert res.status_code == 200, res.text
    unidades = res.json()
    assert "HOSPITAL DAS CLINICAS" in unidades
    assert "SANTA CASA DE POUSO ALEGRE" in unidades
