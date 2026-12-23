"""Testes do sino de notificações: envio por administradores, caixa/histórico,
eventos automáticos de laudos, ajustes e chamados de suporte."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.api.v1.lab_fase6 import get_db as get_db_lab
from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import Laboratorio, SolicitacaoMestre
from app.models.notificacoes import Notificacao
from app.models.suporte import TicketSuporte
from app.models.tfd import Paciente
from app.models.user import User
from app.schemas.lab_fase6 import LabDecisaoSecretariaIn


@pytest.fixture(name="ctx")
def ctx_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        admin = User(
            id=1,
            username="admin",
            password_hash="x",
            nome="Administrador",
            is_active=True,
            is_superuser=True,
            must_change_password=False,
            telas="admin_tickets,usuarios",
        )
        lab1 = Laboratorio(id=1, nome="Pro Análise", ativo=True)
        lab2 = Laboratorio(id=2, nome="Med Labor", ativo=True)
        lab_user = User(
            id=2,
            username="lab1",
            password_hash="x",
            nome="Operador Lab 1",
            is_active=True,
            must_change_password=False,
            laboratorio_id=1,
            telas="lab,lab_recepcao",
        )
        lab_user2 = User(
            id=3,
            username="lab2",
            password_hash="x",
            nome="Operador Lab 2",
            is_active=True,
            must_change_password=False,
            laboratorio_id=2,
            telas="lab,lab_recepcao",
        )
        comum = User(
            id=4,
            username="psf",
            password_hash="x",
            nome="Operador PSF",
            is_active=True,
            must_change_password=False,
            telas="tfd",
        )
        pac = Paciente(
            nome="Maria Teste da Silva",
            cpf="12345678901",
            cns="700000000000099",
            sexo="F",
            nascimento=date(1990, 1, 1),
            telefone="35999998888",
            endereco="Rua A",
            endereco_numero="10",
            bairro="Centro",
            municipio="312810",
            cep="37177000",
        )
        proc = SigtapProcedimento(
            codigo="0202010473",
            descricao="HEMOGRAMA COMPLETO",
            instrumento="BPA-C",
            valor_sa=4.11,
        )
        session.add_all([admin, lab1, lab2, lab_user, lab_user2, comum, pac, proc])
        session.commit()

        atual = {"user": admin}

        def get_db_override():
            yield session

        def get_user_override():
            return atual["user"]

        app.dependency_overrides[get_db] = get_db_override
        app.dependency_overrides[get_db_lab] = get_db_override
        app.dependency_overrides[get_current_user_senha_ok] = get_user_override

        client = TestClient(app)
        try:
            yield {
                "client": client,
                "session": session,
                "admin": admin,
                "lab_user": lab_user,
                "lab_user2": lab_user2,
                "comum": comum,
                "pac": pac,
                "proc": proc,
                "como": lambda u: atual.update({"user": u}),
            }
        finally:
            app.dependency_overrides.clear()


def _notificacoes(session: Session, usuario_id: int) -> list[Notificacao]:
    return list(
        session.exec(
            select(Notificacao)
            .where(Notificacao.usuario_id == usuario_id)
            .order_by(Notificacao.id)
        ).all()
    )


def test_admin_envia_para_laboratorio_e_apenas_ele_ve(ctx):
    client: TestClient = ctx["client"]
    session: Session = ctx["session"]

    r = client.post(
        "/api/notificacoes/enviar",
        json={
            "titulo": "Coleta suspensa amanhã",
            "mensagem": "Não haverá coleta no feriado municipal.",
            "grupos": ["laboratorios"],
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["total"] == 2  # contas dos dois laboratórios

    # Laboratório 1 vê a mensagem e o sino acende.
    ctx["como"](ctx["lab_user"])
    lista = client.get("/api/notificacoes", params={"aba": "caixa"}).json()
    assert [n["titulo"] for n in lista] == ["Coleta suspensa amanhã"]
    assert lista[0]["lida"] is False
    assert lista[0]["remetente_nome"] == "Administrador"

    resumo = client.get("/api/notificacoes/resumo").json()
    assert resumo == {"nao_lidas": 1, "caixa": 1, "historico": 0}

    # Usuário comum (sem vínculo) não recebeu nada.
    ctx["como"](ctx["comum"])
    assert client.get("/api/notificacoes", params={"aba": "caixa"}).json() == []
    assert client.get("/api/notificacoes/resumo").json()["nao_lidas"] == 0


def test_envio_para_usuario_especifico_e_um_laboratorio(ctx):
    client: TestClient = ctx["client"]

    r = client.post(
        "/api/notificacoes/enviar",
        json={
            "titulo": "Aviso individual",
            "mensagem": "Mensagem só para o operador do PSF.",
            "usuarios_ids": [ctx["comum"].id],
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["total"] == 1

    r2 = client.post(
        "/api/notificacoes/enviar",
        json={
            "titulo": "Aviso Med Labor",
            "mensagem": "Somente contas do Med Labor.",
            "laboratorios_ids": [2],
        },
    )
    assert r2.status_code == 201, r2.text
    assert r2.json()["total"] == 1

    ctx["como"](ctx["lab_user2"])
    titulos = [n["titulo"] for n in client.get("/api/notificacoes").json()]
    assert titulos == ["Aviso Med Labor"]

    ctx["como"](ctx["lab_user"])
    assert client.get("/api/notificacoes").json() == []


def test_envio_sem_destinatario_e_bloqueado_para_nao_admin(ctx):
    client: TestClient = ctx["client"]

    ctx["como"](ctx["lab_user"])
    r = client.post(
        "/api/notificacoes/enviar",
        json={"titulo": "Tentativa", "mensagem": "Sem permissão.", "todos": True},
    )
    assert r.status_code == 403

    ctx["como"](ctx["admin"])
    r2 = client.post(
        "/api/notificacoes/enviar",
        json={"titulo": "Vazio", "mensagem": "Sem destinatários."},
    )
    assert r2.status_code == 400


def test_marcar_lida_limpar_caixa_e_historico(ctx):
    client: TestClient = ctx["client"]
    session: Session = ctx["session"]

    for i in range(2):
        client.post(
            "/api/notificacoes/enviar",
            json={
                "titulo": f"Mensagem {i}",
                "mensagem": "Conteúdo",
                "usuarios_ids": [ctx["lab_user"].id],
            },
        )

    ctx["como"](ctx["lab_user"])
    lista = client.get("/api/notificacoes").json()
    assert len(lista) == 2

    r = client.post(f"/api/notificacoes/{lista[0]['id']}/lida")
    assert r.status_code == 200
    assert r.json()["lida"] is True
    assert client.get("/api/notificacoes/resumo").json()["nao_lidas"] == 1

    # Limpar manda tudo para o histórico, sem apagar.
    resumo = client.post("/api/notificacoes/limpar").json()
    assert resumo == {"nao_lidas": 0, "caixa": 0, "historico": 2}
    assert client.get("/api/notificacoes", params={"aba": "caixa"}).json() == []
    hist = client.get("/api/notificacoes", params={"aba": "historico"}).json()
    assert len(hist) == 2
    assert all(n["arquivada_em"] for n in hist)

    # O histórico pode ser limpo de vez quando o usuário quiser.
    assert client.post("/api/notificacoes/historico/limpar").json()["historico"] == 0
    assert _notificacoes(session, ctx["lab_user"].id) == []


def test_ticket_aberto_acende_sino_dos_admins_e_resposta_avisa_usuario(ctx):
    client: TestClient = ctx["client"]
    session: Session = ctx["session"]

    ctx["como"](ctx["comum"])
    r = client.post(
        "/api/suporte/tickets",
        json={
            "tipo": "bug",
            "descricao": "A tela de produção não abre no celular.",
            "pagina_url": "/producao-ambulatorial",
        },
    )
    assert r.status_code == 201, r.text
    ticket_id = r.json()["id"]

    # Administrador recebe o chamado no sino.
    ctx["como"](ctx["admin"])
    notif_admin = client.get("/api/notificacoes").json()
    assert len(notif_admin) == 1
    assert notif_admin[0]["tipo"] == "ticket_aberto"
    assert notif_admin[0]["link"] == "/admin/tickets"
    assert notif_admin[0]["dados"]["ticket"] == ticket_id

    # Resposta da administração chega para quem abriu.
    r2 = client.patch(
        f"/api/suporte/tickets/{ticket_id}/status",
        json={"status": "resolvido", "resposta_admin": "Corrigido na versão de hoje."},
    )
    assert r2.status_code == 200, r2.text

    ctx["como"](ctx["comum"])
    notif_usuario = client.get("/api/notificacoes").json()
    assert len(notif_usuario) == 1
    assert notif_usuario[0]["tipo"] == "ticket_resposta"
    assert "Corrigido na versão de hoje." in notif_usuario[0]["mensagem"]
    assert notif_usuario[0]["dados"]["status"] == "resolvido"

    # Mudança simples de status sem resposta não gera nova notificação.
    ctx["como"](ctx["admin"])
    client.patch(f"/api/suporte/tickets/{ticket_id}/status", json={"status": "em_analise"})
    ctx["como"](ctx["comum"])
    assert len(client.get("/api/notificacoes").json()) == 1


def test_decisao_do_laudo_notifica_laboratorio_com_link_para_o_pedido(ctx):
    """Rejeição/aprovação da Secretaria aparece no sino do laboratório com o
    link direto para o pedido na recepção e coleta."""
    from app.api.v1.lab_fase6 import decidir_auditoria_laudo

    from app.models.lab_fase6 import ItemSolic

    session: Session = ctx["session"]
    mestre = SolicitacaoMestre(
        paciente_id=ctx["pac"].id,
        data_agendada=date.today(),
        laboratorio_id=1,
        status="em_revisao_secretaria",
        status_auditoria="inconsistencia_detectada",
        agendado_por="regulacao",
        justificativa="Laudo com divergência",
    )
    session.add(mestre)
    session.commit()
    session.refresh(mestre)
    session.add(
        ItemSolic(
            solicitacao_id=mestre.id,
            sigtap_id=ctx["proc"].id,
            quantidade=1,
            valor_unitario_aplicado=4.11,
        )
    )
    session.commit()

    decidir_auditoria_laudo(
        mid=mestre.id,
        dados=LabDecisaoSecretariaIn(
            acao="rejeitar", parecer="Faltou o exame de urina no PDF enviado."
        ),
        db=session,
        user=ctx["admin"],
    )

    notificacoes = _notificacoes(session, ctx["lab_user"].id)
    assert len(notificacoes) == 1
    n = notificacoes[0]
    assert n.tipo == "laudo_rejeitado"
    assert "Faltou o exame de urina" in n.mensagem
    assert n.link == f"/lab/recepcao?q={mestre.id}"
    assert n.remetente_nome == "Administrador"

    # Laboratório de outro contrato não é avisado.
    assert _notificacoes(session, ctx["lab_user2"].id) == []
    # E o pedido voltou para a recepção aguardando novo PDF.
    session.refresh(mestre)
    assert mestre.status == "recepcionado"


def test_analise_do_ajuste_notifica_laboratorio(ctx):
    """Aprovação/rejeição de contestação de exames também chega no sino do lab."""
    import json

    from app.models.lab_fase6 import LabPedidoAjuste

    client: TestClient = ctx["client"]
    session: Session = ctx["session"]

    mestre = SolicitacaoMestre(
        paciente_id=ctx["pac"].id,
        data_agendada=date.today(),
        laboratorio_id=1,
        status="coletado",
        agendado_por="regulacao",
        justificativa="Pedido com divergência cadastral",
    )
    session.add(mestre)
    session.commit()
    session.refresh(mestre)

    ajuste = LabPedidoAjuste(
        solicitacao_id=mestre.id,
        laboratorio_id=1,
        tipo_ajuste="divergencia_dados",
        justificativa="Nome do paciente divergente no pedido físico.",
        itens_propostos=json.dumps(
            {"alteracoes": [], "antes": [], "depois": [], "informativos": []}
        ),
        status="pendente",
        solicitado_por="Operador Lab 1",
    )
    session.add(ajuste)
    session.commit()
    session.refresh(ajuste)

    r = client.post(
        f"/api/exames/pedidos-ajuste/{ajuste.id}/analisar",
        json={"aprovado": False, "resposta": "Corrija o cadastro e envie novamente."},
    )
    assert r.status_code == 200, r.text

    notificacoes = _notificacoes(session, ctx["lab_user"].id)
    assert len(notificacoes) == 1
    n = notificacoes[0]
    assert n.tipo == "ajuste_rejeitado"
    assert "Corrija o cadastro" in n.mensagem
    assert n.link == f"/lab/recepcao?q={mestre.id}"
