from datetime import date, datetime

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.audit import AuditLog
from app.models.cadastros_saude import UnidadeSaude
from app.models.lab_exames import LabSolicitacao, SigtapProcedimento
from app.models.lab_fase6 import FilaPsf, ItemSolic, Laboratorio, LabResultadoArquivo, SolicitacaoMestre, VagaLab
from app.models.tfd import ExameFila, Paciente, PacienteHistorico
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
        u1 = UnidadeSaude(id=1, nome="PSF CENTRO", cnes="2145678", ativo=True)
        u2 = UnidadeSaude(id=2, nome="PSF PONTAL", cnes="2145699", ativo=True)
        pac = Paciente(
            id=1,
            nome="PACIENTE TESTE CANCELAMENTO",
            cpf="11122233344",
            cns="700000000000001",
            codigo_prontuario="PR-90001",
            nascimento=date(1985, 5, 10),
            unidade_saude_id=1,
        )
        lab = Laboratorio(id=1, nome="LAB CENTRAL", ativo=True)
        vaga = VagaLab(
            id=1,
            laboratorio_id=1,
            data=date(2026, 12, 10),
            vagas_totais=10,
            vagas_ocupadas=2,
            vagas_fila_ocupadas=1,
            vagas_diretas_ocupadas=1,
        )
        sigtap = SigtapProcedimento(
            id=1,
            codigo="0202010295",
            descricao="HEMOGRAMA COMPLETO",
            valor_sus=4.11,
            ativo=True,
        )
        db.add_all([u1, u2, pac, lab, vaga, sigtap])
        db.commit()
        yield db


def _make_client(db: Session, user: User) -> TestClient:
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user_senha_ok] = lambda: user
    return TestClient(app)


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


def _user(
    uid: int,
    username: str,
    nome: str,
    telas: str,
    acoes: str = "{}",
    unidade_saude_id: int | None = 1,
    is_superuser: bool = False,
) -> User:
    return User(
        id=uid,
        username=username,
        nome=nome,
        password_hash="x",
        telas=telas,
        acoes=acoes,
        unidade_saude_id=unidade_saude_id,
        is_superuser=is_superuser,
        ativo=True,
    )


def test_usuario_comum_cancela_proprio_pedido_pendente_tfd_e_sangue(session: Session):
    comum_tfd = _user(
        10,
        "psf_joao",
        "Joao Silva",
        "tfd_fila_lancamento",
        '{"tfd_fila_lancamento": ["ver", "criar"]}',
        unidade_saude_id=1,
    )
    comum_lab = _user(
        11,
        "psf_maria",
        "Maria Souza",
        "lab_fila,lab_marcacao",
        '{"lab_fila": ["ver", "criar"], "lab_marcacao": ["ver", "criar"]}',
        unidade_saude_id=1,
    )
    session.add_all([comum_tfd, comum_lab])

    ex_tfd = ExameFila(
        id=100,
        paciente_id=1,
        exame="ULTRASSOM ABDOMINAL",
        status="aguardando",
        data_pedido=date(2026, 12, 1),
        unidade_saude_id=1,
        criado_por="Joao Silva",
        ativo=True,
    )
    fila_sangue = FilaPsf(
        id=200,
        paciente_id=1,
        data_solicitacao=date(2026, 12, 1),
        status="na_fila",
        unidade_saude_id=1,
        criado_por="Maria Souza",
    )
    solic_direta = SolicitacaoMestre(
        id=300,
        paciente_id=1,
        data_agendada=date(2026, 12, 10),
        laboratorio_id=1,
        status="agendado",
        agendado_por="psf_maria",
        unidade_saude_id=1,
    )
    session.add_all([ex_tfd, fila_sangue, solic_direta])
    session.commit()

    # 1. TFD: criador sem permissao 'excluir' cancela proprio pedido pendente
    c_tfd = _make_client(session, comum_tfd)
    r1 = c_tfd.delete("/api/tfd/exames/100", params={"motivo": "Pedido duplicado"})
    assert r1.status_code == 204, r1.text
    session.refresh(ex_tfd)
    assert ex_tfd.ativo is False
    assert ex_tfd.status == "cancelado"
    assert ex_tfd.motivo_remocao == "Pedido duplicado"
    logs_tfd = session.exec(select(AuditLog).where(AuditLog.entity_id == 100)).all()
    assert any(l.action == "EXAM_REMOVE" for l in logs_tfd)

    # 2. Lab Fila PSF: criador sem 'excluir' cancela proprio pedido pendente
    c_lab = _make_client(session, comum_lab)
    r2 = c_lab.delete("/api/exames/fila-psf/200", params={"motivo": "Paciente desistiu"})
    assert r2.status_code == 204, r2.text
    session.refresh(fila_sangue)
    assert fila_sangue.status == "cancelado"
    assert "Paciente desistiu" in fila_sangue.observacoes

    # 3. Lab Marcacao Direta: criador sem 'excluir' cancela proprio agendamento
    r3 = c_lab.delete("/api/exames/solicitacoes/300", params={"motivo": "Erro na solicitacao"})
    assert r3.status_code == 204, r3.text
    session.refresh(solic_direta)
    assert solic_direta.status == "cancelado"
    vaga = session.get(VagaLab, 1)
    assert vaga is not None
    assert vaga.vagas_ocupadas == 1
    assert vaga.vagas_diretas_ocupadas == 0


def test_usuario_comum_nao_cancela_pedido_de_terceiro_sem_permissao(session: Session):
    intruso = _user(
        20,
        "intruso",
        "Intruso",
        "tfd_exames,lab_fila,lab_marcacao",
        '{"tfd_exames": ["ver", "criar"], "lab_fila": ["ver", "criar"], "lab_marcacao": ["ver", "criar"]}',
        unidade_saude_id=1,
    )
    session.add(intruso)

    ex_tfd = ExameFila(
        id=101,
        paciente_id=1,
        exame="TOMOGRAFIA",
        status="aguardando",
        data_pedido=date(2026, 12, 1),
        unidade_saude_id=1,
        criado_por="Outro Operador",
        ativo=True,
    )
    fila_sangue = FilaPsf(
        id=201,
        paciente_id=1,
        data_solicitacao=date(2026, 12, 1),
        status="na_fila",
        unidade_saude_id=1,
        criado_por="Outro Operador",
    )
    solic_direta = SolicitacaoMestre(
        id=301,
        paciente_id=1,
        data_agendada=date(2026, 12, 10),
        laboratorio_id=1,
        status="agendado",
        agendado_por="outro_user",
        unidade_saude_id=1,
    )
    session.add_all([ex_tfd, fila_sangue, solic_direta])
    session.commit()

    client = _make_client(session, intruso)
    assert client.delete("/api/tfd/exames/101", params={"motivo": "Teste"}).status_code == 403
    assert client.delete("/api/exames/fila-psf/201", params={"motivo": "Teste"}).status_code == 403
    assert client.patch("/api/exames/fila-psf/201", json={"status": "cancelado"}).status_code == 403
    assert client.delete("/api/exames/solicitacoes/301", params={"motivo": "Teste"}).status_code == 403


def test_bloqueia_cancelamento_de_pedido_realizado_concluido_ou_faturado(session: Session):
    admin = _user(1, "admin", "Admin", "tfd,lab", "{}", unidade_saude_id=None, is_superuser=True)
    session.add(admin)

    ex_realizado = ExameFila(
        id=102,
        paciente_id=1,
        exame="RAIO X",
        status="realizado",
        data_pedido=date(2026, 12, 1),
        unidade_saude_id=1,
        criado_por="Admin",
        ativo=True,
    )
    fila_coletada = FilaPsf(
        id=202,
        paciente_id=1,
        data_solicitacao=date(2026, 12, 1),
        status="realizado",
        unidade_saude_id=1,
        criado_por="Admin",
    )
    solic_coletada = SolicitacaoMestre(
        id=302,
        paciente_id=1,
        data_agendada=date(2026, 12, 10),
        laboratorio_id=1,
        status="coletado",
        agendado_por="admin",
        unidade_saude_id=1,
        coletado_em=datetime(2026, 12, 10, 8, 0, 0),
        coletado_por="Recepção",
        observacao_laboratorio="",
    )
    solic_coletada_com_laudo = SolicitacaoMestre(
        id=305,
        paciente_id=1,
        data_agendada=date(2026, 12, 10),
        laboratorio_id=1,
        status="coletado",
        agendado_por="admin",
        unidade_saude_id=1,
        laudo_arquivo_id=99,
    )
    lab_faturada = LabSolicitacao(
        id=402,
        paciente_id=1,
        sigtap_id=1,
        data_solicitacao=date(2026, 12, 1),
        status="Realizado",
        faturado=True,
    )
    session.add_all([ex_realizado, fila_coletada, solic_coletada, solic_coletada_com_laudo, lab_faturada])
    session.commit()

    client = _make_client(session, admin)
    assert client.delete("/api/tfd/exames/102", params={"motivo": "Tentativa"}).status_code == 400
    assert client.delete("/api/exames/fila-psf/202", params={"motivo": "Tentativa"}).status_code == 400
    assert client.patch("/api/exames/fila-psf/202", json={"status": "cancelado"}).status_code == 400
    assert client.delete("/api/exames/solicitacoes/302", params={"motivo": "Tentativa"}).status_code == 400

    # "Coletado" ainda sem laudo/resultado pode ser cancelado pela recepção
    # (o botão Cancelar da tela aparece para esse status), com estorno da vaga.
    resp_cancel = client.patch(
        "/api/exames/solicitacoes/302/status",
        json={
            "status": "cancelado",
            "motivo": "paciente_faltou",
            "observacao": "Paciente não compareceu para a coleta",
        },
    )
    assert resp_cancel.status_code == 200, resp_cancel.text
    session.refresh(solic_coletada)
    assert solic_coletada.status == "cancelado"
    assert solic_coletada.coletado_em is None
    assert solic_coletada.coletado_por == ""
    assert "Paciente faltou" in (solic_coletada.observacao_laboratorio or "")
    assert "Paciente não compareceu para a coleta" in (solic_coletada.observacao_laboratorio or "")
    vaga = session.get(VagaLab, 1)
    assert vaga.vagas_ocupadas == 1
    assert vaga.vagas_diretas_ocupadas == 0

    # Se já houver laudo/resultado, o cancelamento continua bloqueado.
    resp_laudo = client.patch(
        "/api/exames/solicitacoes/305/status",
        json={"status": "cancelado", "motivo": "paciente_faltou"},
    )
    assert resp_laudo.status_code == 400, resp_laudo.text
    assert "laudo" in resp_laudo.json()["detail"].lower()

    assert client.delete("/api/lab/solicitacoes/402").status_code == 400


def test_recepcao_laboratorio_cancela_coletado_sem_laudo_respeitando_laboratorio(session: Session):
    """Perfil de recepção do laboratório (sem ação explícita no JSON) consegue
    cancelar pedido 'coletado' do próprio laboratório, mas não de outro."""
    user_lab1 = _user(
        50,
        "lab_labcon",
        "Recepção - Labcon",
        "lab_portal,lab_recepcao",
        "{}",
        unidade_saude_id=None,
    )
    user_lab1.laboratorio_id = 1
    session.add(user_lab1)
    session.add(Laboratorio(id=2, nome="OUTRO LAB", ativo=True))
    proprio = SolicitacaoMestre(
        id=306,
        paciente_id=1,
        data_agendada=date(2026, 12, 10),
        laboratorio_id=1,
        status="coletado",
        agendado_por="outro",
        unidade_saude_id=1,
        coletado_em=datetime(2026, 12, 10, 8, 0, 0),
        coletado_por="Recepção",
    )
    outro_lab = SolicitacaoMestre(
        id=307,
        paciente_id=1,
        data_agendada=date(2026, 12, 10),
        laboratorio_id=2,
        status="coletado",
        agendado_por="outro",
        unidade_saude_id=1,
    )
    session.add_all([proprio, outro_lab])
    session.commit()

    client = _make_client(session, user_lab1)
    r_outro = client.patch(
        "/api/exames/solicitacoes/307/status",
        json={"status": "cancelado", "motivo": "paciente_faltou"},
    )
    assert r_outro.status_code == 403, r_outro.text

    r_proprio = client.patch(
        "/api/exames/solicitacoes/306/status",
        json={"status": "cancelado", "motivo": "erro_digitacao"},
    )
    assert r_proprio.status_code == 200, r_proprio.text
    session.refresh(proprio)
    assert proprio.status == "cancelado"
    assert "Erro de digitação" in (proprio.observacao_laboratorio or "")


def test_usuario_com_permissao_explicita_cancela_no_escopo_e_bloqueia_outra_unidade(session: Session):
    gestor_u1 = _user(
        30,
        "gestor_u1",
        "Gestor Unidade 1",
        "tfd_exames,lab_fila,lab_marcacao",
        '{"tfd_exames": ["ver", "editar"], "lab_fila": ["ver", "editar"], "lab_marcacao": ["ver", "editar"]}',
        unidade_saude_id=1,
    )
    session.add(gestor_u1)

    ex_u1 = ExameFila(
        id=103,
        paciente_id=1,
        exame="ECOCARDIOGRAMA",
        status="aguardando",
        data_pedido=date(2026, 12, 1),
        unidade_saude_id=1,
        criado_por="Outro",
        ativo=True,
    )
    ex_u2 = ExameFila(
        id=104,
        paciente_id=1,
        exame="ECOCARDIOGRAMA",
        status="aguardando",
        data_pedido=date(2026, 12, 1),
        unidade_saude_id=2,
        criado_por="Outro",
        ativo=True,
    )
    fila_u1 = FilaPsf(
        id=203,
        paciente_id=1,
        data_solicitacao=date(2026, 12, 1),
        status="na_fila",
        unidade_saude_id=1,
        criado_por="Outro",
    )
    fila_u2 = FilaPsf(
        id=204,
        paciente_id=1,
        data_solicitacao=date(2026, 12, 1),
        status="na_fila",
        unidade_saude_id=2,
        criado_por="Outro",
    )
    session.add_all([ex_u1, ex_u2, fila_u1, fila_u2])
    session.commit()

    client = _make_client(session, gestor_u1)
    # Dentro do escopo (unidade 1) -> permitido
    assert client.delete("/api/tfd/exames/103", params={"motivo": "Ajuste de regulacao"}).status_code == 204
    assert client.delete("/api/exames/fila-psf/203", params={"motivo": "Ajuste de fila"}).status_code == 204

    # Fora do escopo (unidade 2) -> 403 Forbidden
    assert client.delete("/api/tfd/exames/104", params={"motivo": "Tentativa"}).status_code == 403
    assert client.delete("/api/exames/fila-psf/204", params={"motivo": "Tentativa"}).status_code == 403


def test_pedido_cancelado_continua_consultavel_e_pode_ser_reativado(session: Session):
    """Cancelado (soft delete) deve aparecer na busca/perfil e poder voltar à fila."""
    admin = _user(1, "admin", "Admin", "tfd,tfd_pacientes,tfd_exames", "{}", unidade_saude_id=None, is_superuser=True)
    session.add(admin)
    ex = ExameFila(
        id=103,
        paciente_id=1,
        exame="ULTRASSONOGRAFIA ABDOMINAL",
        status="aguardando",
        data_pedido=date(2026, 12, 1),
        unidade_saude_id=1,
        criado_por="Admin",
        ativo=True,
    )
    session.add(ex)
    session.commit()

    client = _make_client(session, admin)
    cancelado = client.delete(
        "/api/tfd/exames/103", params={"motivo": "Desistência — paciente desistiu"}
    )
    assert cancelado.status_code == 204, cancelado.text
    session.refresh(ex)
    assert ex.ativo is False
    assert ex.status == "cancelado"

    # 1) A busca "fora da fila" inclui o cancelado, com o motivo.
    busca = client.get("/api/tfd/exames", params={"status": "fora_da_fila"})
    assert busca.status_code == 200, busca.text
    item = next(i for i in busca.json()["data"] if i["id"] == 103)
    assert item["status"] == "cancelado"
    assert item["motivo_cancelamento"] == "Desistência — paciente desistiu"
    assert item["ativo"] is False

    # 2) O detalhe continua acessível (antes retornava 404).
    detalhe = client.get("/api/tfd/exames/103")
    assert detalhe.status_code == 200, detalhe.text
    assert detalhe.json()["motivo_cancelamento"] == "Desistência — paciente desistiu"

    # 3) O perfil do paciente mostra o pedido cancelado na demanda reprimida.
    perfil = client.get("/api/tfd/pacientes/1/perfil")
    assert perfil.status_code == 200, perfil.text
    demanda = next(d for d in perfil.json()["demanda"] if d["id"] == 103)
    assert demanda["status"] == "cancelado"
    assert demanda["motivo_cancelamento"] == "Desistência — paciente desistiu"

    # 4) Reativação devolve o pedido à fila de espera.
    reativado = client.post("/api/tfd/exames/103/reativar")
    assert reativado.status_code == 200, reativado.text
    body = reativado.json()
    assert body["status"] == "aguardando"
    assert body["ativo"] is True
    assert body["motivo_cancelamento"] == ""

    # 5) Volta a aparecer na listagem padrão (fila ativa).
    fila = client.get("/api/tfd/exames")
    assert fila.status_code == 200, fila.text
    assert any(i["id"] == 103 for i in fila.json()["data"])


def test_terceiros_cancela_fila_sangue_agendada_com_estorno(session: Session):
    """Pedido da fila de sangue já agendado pode ser cancelado por quem tem
    gerenciar_lancamentos_terceiros (ex.: agente do postinho, paciente
    desistiu), com motivo, cancelando a solicitação vinculada, estornando a
    vaga e retirando o valor da verba (mestre cancelada sai do consumo)."""
    gestor_terceiros = _user(
        40,
        "agente_terceiros",
        "Agente Terceiros",
        "lab_fila",
        '{"lab_fila": ["ver", "criar"]}',
        unidade_saude_id=1,
    )
    gestor_terceiros.gerenciar_lancamentos_terceiros = True
    criador = _user(
        41,
        "psf_criador",
        "Criador PSF",
        "lab_fila",
        '{"lab_fila": ["ver", "criar"]}',
        unidade_saude_id=1,
    )
    intruso = _user(
        42,
        "intruso_agendado",
        "Intruso Agendado",
        "lab_fila",
        '{"lab_fila": ["ver", "criar"]}',
        unidade_saude_id=1,
    )
    session.add_all([gestor_terceiros, criador, intruso])

    # Agendado em outra unidade (2): só terceiros/gestão/criador da unidade cancela.
    fila_agendada = FilaPsf(
        id=205,
        paciente_id=1,
        data_solicitacao=date(2026, 12, 1),
        status="agendado",
        unidade_saude_id=2,
        criado_por="Outro Operador",
        data_agendada=date(2026, 12, 10),
    )
    mestre_vinculada = SolicitacaoMestre(
        id=303,
        paciente_id=1,
        data_agendada=date(2026, 12, 10),
        laboratorio_id=1,
        status="agendado",
        agendado_por="lab_user",
        origem_fila_id=205,
        unidade_saude_id=2,
    )
    # Criado pelo próprio agente do postinho (mesma unidade), já agendado.
    fila_propria = FilaPsf(
        id=206,
        paciente_id=1,
        data_solicitacao=date(2026, 12, 1),
        status="agendado",
        unidade_saude_id=1,
        criado_por="Criador PSF",
        data_agendada=date(2026, 12, 10),
    )
    mestre_propria = SolicitacaoMestre(
        id=304,
        paciente_id=1,
        data_agendada=date(2026, 12, 10),
        laboratorio_id=1,
        status="agendado",
        agendado_por="lab_user",
        origem_fila_id=206,
        unidade_saude_id=1,
    )
    session.add_all([fila_agendada, mestre_vinculada, fila_propria, mestre_propria])
    session.add(ItemSolic(
        solicitacao_id=303, sigtap_id=1, quantidade=1, valor_unitario_aplicado=10.0
    ))
    session.commit()

    # Antes do cancelamento, o valor compõe o consumo da verba da competência.
    from app.services.lab_lote_service import consumo_orcamento_competencia

    assert consumo_orcamento_competencia(session, "2026-12") == 10.0

    # Sem motivo: 400 em ambos os caminhos.
    c_terc = _make_client(session, gestor_terceiros)
    assert c_terc.delete("/api/exames/fila-psf/205").status_code == 400
    assert c_terc.patch(
        "/api/exames/fila-psf/205", json={"status": "cancelado"}
    ).status_code == 400

    # Intruso sem terceiros, de outra unidade: 403 (DELETE e PATCH).
    c_intr = _make_client(session, intruso)
    assert c_intr.delete(
        "/api/exames/fila-psf/205", params={"motivo": "Paciente desistiu"}
    ).status_code == 403
    assert c_intr.patch(
        "/api/exames/fila-psf/205",
        json={"status": "cancelado", "motivo": "Paciente desistiu"},
    ).status_code == 403

    # Terceiros (outra unidade, só ver/criar): cancela agendado com motivo.
    c_terc = _make_client(session, gestor_terceiros)
    r = c_terc.delete(
        "/api/exames/fila-psf/205", params={"motivo": "Paciente desistiu do exame"}
    )
    assert r.status_code == 204, r.text
    session.refresh(fila_agendada)
    session.refresh(mestre_vinculada)
    assert fila_agendada.status == "cancelado"
    assert fila_agendada.motivo_cancelamento == "Paciente desistiu do exame"
    assert mestre_vinculada.status == "cancelado"
    assert "Paciente desistiu do exame" in (mestre_vinculada.observacao_laboratorio or "")
    vaga = session.get(VagaLab, 1)
    assert vaga.vagas_ocupadas == 1
    assert vaga.vagas_fila_ocupadas == 0
    # Verba liberada: mestre cancelada sai do consumo da competência.
    assert consumo_orcamento_competencia(session, "2026-12") == 0.0

    # Criador da fila (mesma unidade, sem terceiros): cancela o próprio agendado via PATCH.
    c_cri = _make_client(session, criador)
    r2 = c_cri.patch(
        "/api/exames/fila-psf/206",
        json={"status": "cancelado", "motivo": "Paciente desistiu"},
    )
    assert r2.status_code == 200, r2.text
    session.refresh(fila_propria)
    session.refresh(mestre_propria)
    assert fila_propria.status == "cancelado"
    assert fila_propria.motivo_cancelamento == "Paciente desistiu"
    assert mestre_propria.status == "cancelado"


def test_somente_admin_cancela_pedido_realizado_com_laudo(session: Session):
    """Cancelar pedido já realizado/laudado é ação sensível, exclusiva do admin.

    - Usuário de laboratório recebe 403 mesmo sendo do próprio laboratório.
    - Admin precisa de justificativa detalhada (mínimo 10 caracteres).
    - Ao cancelar: desvincula laudo/resultado, estorna vaga, limpa coleta,
      registra auditoria e evento de reversão no histórico do paciente.
    """
    admin = _user(1, "admin", "Administrador", "lab,lab_recepcao", "{}", unidade_saude_id=None, is_superuser=True)
    user_lab = _user(
        60,
        "recepcao_lab",
        "Recepção - Lab",
        "lab_recepcao",
        "{}",
        unidade_saude_id=None,
    )
    user_lab.laboratorio_id = 1
    arquivo = LabResultadoArquivo(
        id=99,
        solicitacao_id=310,
        paciente_id=1,
        laboratorio_id=1,
        nome_arquivo_original="laudo.pdf",
        nome_arquivo_sistema="laudo_SL_310.pdf",
        caminho_storage="/tmp/laudo_310.pdf",
        sha256_hash="a" * 64,
        tamanho_bytes=1234,
        texto_extraido="HEMOGRAMA COMPLETO",
        enviado_por="Recepção - Lab",
    )
    solic = SolicitacaoMestre(
        id=310,
        paciente_id=1,
        data_agendada=date(2026, 12, 10),
        laboratorio_id=1,
        status="realizado",
        status_auditoria="conferido_aprovado",
        agendado_por="recepcao_lab",
        unidade_saude_id=1,
        coletado_em=datetime(2026, 12, 10, 8, 0, 0),
        coletado_por="Recepção - Lab",
        resultado_em=datetime(2026, 12, 10, 12, 0, 0),
        laudo_arquivo_id=99,
    )
    session.add_all([admin, user_lab, arquivo, solic])
    session.commit()

    payload = {
        "status": "cancelado",
        "motivo": "cancelamento_administrativo",
        "observacao": "Pedido recepcionado/laudo anexado por engano; exame não foi realizado.",
    }

    client_lab = _make_client(session, user_lab)
    resp_lab = client_lab.patch("/api/exames/solicitacoes/310/status", json=payload)
    assert resp_lab.status_code == 403, resp_lab.text
    assert "administradores" in resp_lab.json()["detail"].lower()
    session.refresh(solic)
    assert solic.status == "realizado"
    assert solic.laudo_arquivo_id == 99

    client_admin = _make_client(session, admin)
    resp_curta = client_admin.patch(
        "/api/exames/solicitacoes/310/status",
        json={"status": "cancelado", "motivo": "cancelamento_administrativo", "observacao": "curta"},
    )
    assert resp_curta.status_code == 400, resp_curta.text
    session.refresh(solic)
    assert solic.status == "realizado"

    resp_ok = client_admin.patch("/api/exames/solicitacoes/310/status", json=payload)
    assert resp_ok.status_code == 200, resp_ok.text
    session.refresh(solic)
    assert solic.status == "cancelado"
    assert solic.laudo_arquivo_id is None
    assert solic.resultado_em is None
    assert solic.status_auditoria == "cancelado_administrativo"
    assert solic.coletado_em is None
    assert solic.coletado_por == ""
    vaga = session.get(VagaLab, 1)
    assert vaga.vagas_ocupadas == 1
    assert vaga.vagas_diretas_ocupadas == 0
    assert "Cancelamento administrativo" in (solic.observacao_laboratorio or "")

    logs = session.exec(select(AuditLog).where(AuditLog.entity_id == 310)).all()
    assert any(l.action == "LAB_SOLIC_CANCEL_ADMIN" for l in logs)
    historico = session.exec(
        select(PacienteHistorico).where(
            PacienteHistorico.paciente_id == 1,
            PacienteHistorico.tipo_evento == "LAUDO_EXAME_CANCELADO_ADMIN",
        )
    ).all()
    assert len(historico) == 1
