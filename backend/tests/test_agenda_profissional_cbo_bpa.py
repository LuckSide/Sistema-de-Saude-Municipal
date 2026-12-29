"""Testes de Agenda do Profissional, Recepção Individual/Lote, Trava Estrita por CBO e Integração BPA."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.deps import get_current_user, get_db
from app.main import app
from app.models.cadastros_saude import Medico, UnidadeMedico, UnidadeSaude
from app.models.integracoes import IntegrationSettings
from app.models.lab_exames import SigtapCbo, SigtapProcedimento
from app.models.producao_ambulatorial import ProducaoAmbulatorial
from app.models.settings import SystemSettings
from app.models.tfd import Paciente
from app.models.user import User
from app.services.bpa_export_service import gerar_bpa_completo_municipio


@pytest.fixture
def ctx():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    with Session(engine) as session:
        session.add(IntegrationSettings(id=1))
        session.add(SystemSettings(id=1))

        unidade = UnidadeSaude(
            nome="UBS Centro",
            cnes="2146479",
            tipo_estabelecimento="02",
            ativo=True,
        )
        session.add(unidade)
        session.flush()

        medico_a = Medico(
            nome="Dr. Carlos Andrade",
            cns="700508575563459",
            cbo_codigo="225142",
            cbo_descricao="Médico da Estratégia de Saúde da Família",
            conselho_tipo="CRM",
            crm="12345",
            ativo=True,
        )
        enf_b = Medico(
            nome="Enf. Ana Paula",
            cns="700001122334455",
            cbo_codigo="223505",
            cbo_descricao="Enfermeiro",
            conselho_tipo="COREN",
            crm="54321",
            ativo=True,
        )
        session.add(medico_a)
        session.add(enf_b)
        session.flush()

        session.add(UnidadeMedico(unidade_saude_id=unidade.id, medico_id=medico_a.id, ativo=True))
        session.add(UnidadeMedico(unidade_saude_id=unidade.id, medico_id=enf_b.id, ativo=True))

        user_medico_a = User(
            username="dr_carlos",
            password_hash="x",
            nome="Dr. Carlos Andrade",
            area="painel",
            telas="producao_profissional",
            acoes='{"producao_profissional": ["ver", "criar", "editar", "excluir"]}',
            medico_id=medico_a.id,
            unidade_saude_id=unidade.id,
            is_superuser=False,
            is_active=True,
            must_change_password=False,
        )
        user_enf_b = User(
            username="enf_ana",
            password_hash="x",
            nome="Enf. Ana Paula",
            area="painel",
            telas="producao_profissional",
            acoes='{"producao_profissional": ["ver", "criar", "editar", "excluir"]}',
            medico_id=enf_b.id,
            unidade_saude_id=unidade.id,
            is_superuser=False,
            is_active=True,
            must_change_password=False,
        )
        user_admin = User(
            username="admin_geral",
            password_hash="x",
            nome="Administrador Geral",
            area="painel",
            telas="producao_profissional,usuarios,cfg_geral",
            is_superuser=True,
            is_active=True,
            must_change_password=False,
        )
        session.add(user_medico_a)
        session.add(user_enf_b)
        session.add(user_admin)

        pac1 = Paciente(
            nome="Maria da Silva",
            cpf="52998224725",
            cns="700508575563459",
            sexo="F",
            nascimento=date(1985, 5, 10),
            municipio="312810",
            telefone="35999990001",
        )
        pac2 = Paciente(
            nome="José Pereira",
            cpf="11144477735",
            cns="700508575563459",
            sexo="M",
            nascimento=date(1978, 3, 20),
            municipio="312810",
            telefone="35999990002",
        )
        pac3 = Paciente(
            nome="Clara Souza",
            cpf="52998224725",
            cns="700508575563459",
            sexo="F",
            nascimento=date(1992, 8, 15),
            municipio="312810",
            telefone="35999990003",
        )
        session.add(pac1)
        session.add(pac2)
        session.add(pac3)

        # Procedimento exclusivo médico (BPA-I)
        proc_medico = SigtapProcedimento(
            codigo="0301010072",
            descricao="CONSULTA MEDICA EM ATENCAO ESPECIALIZADA",
            complexidade="MC",
            instrumento="BPA-I",
            instrumentos_permitidos="BPA-I",
            sexo="I",
            idade_min=0,
            idade_max=130,
            qtd_maxima=10,
            valor_sa=0.0,
            valor_sp=10.0,
        )
        # Procedimento exclusivo enfermeiro (BPA-C)
        proc_enf = SigtapProcedimento(
            codigo="0301010048",
            descricao="CONSULTA DE PROFISSIONAIS DE NIVEL SUPERIOR NA ATENCAO PRIMARIA (EXCETO MEDICO)",
            complexidade="AB",
            instrumento="BPA-C",
            instrumentos_permitidos="BPA-C,BPA-I",
            sexo="I",
            idade_min=0,
            idade_max=130,
            qtd_maxima=20,
            valor_sa=0.0,
            valor_sp=6.30,
        )
        session.add(proc_medico)
        session.add(proc_enf)
        session.flush()

        session.add(
            SigtapCbo(
                procedimento_codigo="0301010072",
                cbo="225142",
                descricao="Médico da Estratégia de Saúde da Família",
            )
        )
        session.add(
            SigtapCbo(
                procedimento_codigo="0301010048",
                cbo="223505",
                descricao="Enfermeiro",
            )
        )
        session.commit()

        state = {
            "session": session,
            "current_user": user_medico_a,
            "unidade": unidade,
            "medico_a": medico_a,
            "enf_b": enf_b,
            "user_medico_a": user_medico_a,
            "user_enf_b": user_enf_b,
            "user_admin": user_admin,
            "pac1": pac1,
            "pac2": pac2,
            "pac3": pac3,
            "proc_medico": proc_medico,
            "proc_enf": proc_enf,
        }

        def _get_db():
            yield session

        def _get_user():
            return state["current_user"]

        app.dependency_overrides[get_db] = _get_db
        app.dependency_overrides[get_current_user] = _get_user
        try:
            state["client"] = TestClient(app)
            yield state
        finally:
            app.dependency_overrides.clear()


def test_agendamento_recepcao_individual_e_lote_gera_bpa_sem_duplicidade(ctx):
    client: TestClient = ctx["client"]
    session: Session = ctx["session"]
    ctx["current_user"] = ctx["user_medico_a"]

    # 1. Perfil do profissional autenticado
    r_perfil = client.get("/api/v1/producoes-ambulatoriais/meu-perfil-profissional")
    assert r_perfil.status_code == 200
    perfil = r_perfil.json()
    assert perfil["vinculado"] is True
    assert perfil["medico_id"] == ctx["medico_a"].id
    assert perfil["cbo_codigo"] == "225142"
    assert perfil["unidade_saude_id"] == ctx["unidade"].id

    # 2. Cria agenda semanal omitindo medico_id e unidade_saude_id (auto-preenchimento)
    data_consulta = date.today() + timedelta(days=1)
    r_agenda = client.post(
        "/api/v1/producoes-ambulatoriais/agendas",
        json={
            "dia_semana": data_consulta.weekday(),
            "hora_inicio": "08:00",
            "hora_fim": "11:00",
            "duracao_minutos": 30,
            "procedimento_id": ctx["proc_medico"].id,
        },
    )
    assert r_agenda.status_code == 201, r_agenda.text
    agenda_id = r_agenda.json()["id"]
    assert r_agenda.json()["medico_id"] == ctx["medico_a"].id
    assert r_agenda.json()["unidade_saude_id"] == ctx["unidade"].id

    # 3. Horários disponíveis sem informar medico_id (usa profissional logado)
    r_hor = client.get(
        "/api/v1/producoes-ambulatoriais/agendas/horarios",
        params={"data": data_consulta.isoformat()},
    )
    assert r_hor.status_code == 200
    assert len(r_hor.json()) == 6

    # 4. Marca 3 agendamentos (omitindo medico_id e unidade_saude_id)
    agendamentos = []
    for pac, hora in [
        (ctx["pac1"], "08:00"),
        (ctx["pac2"], "08:30"),
        (ctx["pac3"], "09:00"),
    ]:
        r_ag = client.post(
            "/api/v1/producoes-ambulatoriais/agendamentos-profissionais",
            json={
                "agenda_id": agenda_id,
                "paciente_id": pac.id,
                "data": data_consulta.isoformat(),
                "hora": hora,
            },
        )
        assert r_ag.status_code == 201, r_ag.text
        ag_json = r_ag.json()
        assert ag_json["faturado_bpa"] is False
        assert ag_json["pronto_para_bpa"] is False
        assert ag_json["producao_id"] is None
        agendamentos.append(ag_json)

    # 5. Recepção individual do primeiro agendamento
    ag1_id = agendamentos[0]["id"]
    r_rec1 = client.post(f"/api/v1/producoes-ambulatoriais/agendamentos-profissionais/{ag1_id}/recepcionar")
    assert r_rec1.status_code == 200, r_rec1.text
    rec1 = r_rec1.json()
    assert rec1["ja_faturado"] is False
    prod1_id = rec1["producao_id"]
    assert prod1_id is not None
    assert rec1["agendamento"]["faturado_bpa"] is True
    assert rec1["agendamento"]["pronto_para_bpa"] is True
    assert rec1["agendamento"]["instrumento_registro"] == "BPA-I"

    # 6. Idempotência: chamar recepcionar de novo ou PATCH status='atendido' NÃO duplica produção
    r_rec1_dup = client.post(f"/api/v1/producoes-ambulatoriais/agendamentos-profissionais/{ag1_id}/recepcionar")
    assert r_rec1_dup.status_code == 200
    assert r_rec1_dup.json()["ja_faturado"] is True
    assert r_rec1_dup.json()["producao_id"] == prod1_id

    r_status_atendido = client.patch(
        f"/api/v1/producoes-ambulatoriais/agendamentos-profissionais/{ag1_id}/status",
        json={"status": "atendido"},
    )
    assert r_status_atendido.status_code == 200
    assert r_status_atendido.json()["status"] == "atendido"
    assert r_status_atendido.json()["producao_id"] == prod1_id

    # 7. Recepção em lote dos 3 agendamentos (1 já faturado + 2 novos)
    r_lote = client.post(
        "/api/v1/producoes-ambulatoriais/agendamentos-profissionais/recepcionar-lote",
        json={
            "agendamento_ids": [a["id"] for a in agendamentos],
            "cid10": "I10",
            "status_final": "atendido",
        },
    )
    assert r_lote.status_code == 200, r_lote.text
    lote_data = r_lote.json()
    assert lote_data["total_processados"] == 3
    assert lote_data["total_recepcionados"] == 2
    assert lote_data["ja_faturados"] == 1
    assert len(set(lote_data["producao_ids"])) == 3

    # Verifica exatamente 3 registros em ProducaoAmbulatorial (sem duplicidade)
    prods = list(session.exec(select(ProducaoAmbulatorial)).all())
    assert len(prods) == 3
    assert all(p.instrumento_registro == "BPA-I" for p in prods)
    assert all(p.origem == "AGENDA_PROFISSIONAL" for p in prods)

    # 8. Verifica que os registros compõem a exportação oficial BPA da competência
    comp = data_consulta.strftime("%Y-%m")
    bpa = gerar_bpa_completo_municipio(
        session,
        comp,
        unidade_saude_id=ctx["unidade"].id,
        forcar=True,
        verificar_criticas=False,
    )
    assert bpa["total_ambulatorial"] == 3
    assert len(bpa["itens_bpa_i"]) == 3


def test_trava_estrita_por_cbo_busca_agendamento_e_producao(ctx):
    client: TestClient = ctx["client"]
    ctx["current_user"] = ctx["user_enf_b"]

    # 1. Busca de procedimentos SIGTAP para o enfermeiro (CBO 223505) traz apenas o procedimento de enfermagem
    r_sigtap_enf = client.get(
        "/api/v1/producoes-ambulatoriais/procedimentos-sigtap",
        params={"termo": "CONSULTA"},
    )
    assert r_sigtap_enf.status_code == 200
    codigos_enf = [item["codigo"] for item in r_sigtap_enf.json()]
    assert "0301010048" in codigos_enf
    assert "0301010072" not in codigos_enf

    # 2. Busca por CBO sem procedimentos compatíveis retorna lista vazia (admin consultando)
    ctx["current_user"] = ctx["user_admin"]
    r_sigtap_vazio = client.get(
        "/api/v1/producoes-ambulatoriais/procedimentos-sigtap",
        params={"termo": "CONSULTA", "cbo": "999999"},
    )
    assert r_sigtap_vazio.status_code == 200
    assert r_sigtap_vazio.json() == []

    # 3. Enfermeiro tentando lançar procedimento médico na produção -> 422 bloqueado
    ctx["current_user"] = ctx["user_enf_b"]
    r_prod_block = client.post(
        "/api/v1/producoes-ambulatoriais",
        json={
            "procedimento_codigo": "0301010072",
            "data_atendimento": date.today().isoformat(),
            "quantidade": 1,
            "paciente_id": ctx["pac1"].id,
        },
    )
    assert r_prod_block.status_code == 422
    assert "não é compatível com o CBO (223505)" in r_prod_block.json()["detail"]

    # 4. Enfermeiro tentando burlar informando CBO médico no payload -> 422 bloqueado
    r_burla = client.post(
        "/api/v1/producoes-ambulatoriais",
        json={
            "procedimento_codigo": "0301010072",
            "cbo_codigo": "225142",
            "data_atendimento": date.today().isoformat(),
            "quantidade": 1,
            "paciente_id": ctx["pac1"].id,
        },
    )
    assert r_burla.status_code == 422

    # 5. Enfermeiro tentando agendar procedimento médico -> 422 bloqueado
    data_futura = date.today() + timedelta(days=2)
    r_ag_block = client.post(
        "/api/v1/producoes-ambulatoriais/agendamentos-profissionais",
        json={
            "paciente_id": ctx["pac1"].id,
            "data": data_futura.isoformat(),
            "hora": "10:00",
            "procedimento_id": ctx["proc_medico"].id,
        },
    )
    assert r_ag_block.status_code == 422
    assert "CBO" in r_ag_block.json()["detail"]

    # 6. Enfermeiro agenda e recepciona procedimento compatível com seu CBO (223505) -> BPA-C OK
    r_ag_ok = client.post(
        "/api/v1/producoes-ambulatoriais/agendamentos-profissionais",
        json={
            "paciente_id": ctx["pac1"].id,
            "data": data_futura.isoformat(),
            "hora": "10:30",
            "procedimento_id": ctx["proc_enf"].id,
        },
    )
    assert r_ag_ok.status_code == 201, r_ag_ok.text
    ag_ok_id = r_ag_ok.json()["id"]

    r_rec_ok = client.post(
        f"/api/v1/producoes-ambulatoriais/agendamentos-profissionais/{ag_ok_id}/recepcionar"
    )
    assert r_rec_ok.status_code == 200, r_rec_ok.text
    assert r_rec_ok.json()["agendamento"]["instrumento_registro"] == "BPA-C"


def test_isolamento_acesso_entre_profissionais(ctx):
    client: TestClient = ctx["client"]
    data_futura = date.today() + timedelta(days=3)

    # Enfermeiro B cria sua agenda, agendamento e produção
    ctx["current_user"] = ctx["user_enf_b"]
    r_ag_b = client.post(
        "/api/v1/producoes-ambulatoriais/agendas",
        json={
            "dia_semana": data_futura.weekday(),
            "hora_inicio": "13:00",
            "hora_fim": "16:00",
            "duracao_minutos": 30,
            "procedimento_id": ctx["proc_enf"].id,
        },
    )
    assert r_ag_b.status_code == 201
    agenda_b_id = r_ag_b.json()["id"]

    r_marca_b = client.post(
        "/api/v1/producoes-ambulatoriais/agendamentos-profissionais",
        json={
            "agenda_id": agenda_b_id,
            "paciente_id": ctx["pac2"].id,
            "data": data_futura.isoformat(),
            "hora": "13:00",
        },
    )
    assert r_marca_b.status_code == 201
    agendamento_b_id = r_marca_b.json()["id"]

    r_prod_b = client.post(
        "/api/v1/producoes-ambulatoriais",
        json={
            "procedimento_codigo": "0301010048",
            "data_atendimento": date.today().isoformat(),
            "quantidade": 2,
        },
    )
    assert r_prod_b.status_code == 201
    prod_b_id = r_prod_b.json()["id"]

    # Agora Médico A tenta acessar/alterar recursos do Enfermeiro B -> 403 em tudo!
    ctx["current_user"] = ctx["user_medico_a"]

    assert client.get(
        "/api/v1/producoes-ambulatoriais/agendas",
        params={"medico_id": ctx["enf_b"].id},
    ).status_code == 403

    assert client.post(
        "/api/v1/producoes-ambulatoriais/agendas",
        json={
            "medico_id": ctx["enf_b"].id,
            "unidade_saude_id": ctx["unidade"].id,
            "dia_semana": data_futura.weekday(),
            "hora_inicio": "08:00",
            "hora_fim": "10:00",
        },
    ).status_code == 403

    assert client.put(
        f"/api/v1/producoes-ambulatoriais/agendas/{agenda_b_id}",
        json={
            "dia_semana": data_futura.weekday(),
            "hora_inicio": "13:00",
            "hora_fim": "15:00",
        },
    ).status_code == 403

    assert client.delete(
        f"/api/v1/producoes-ambulatoriais/agendas/{agenda_b_id}"
    ).status_code == 403

    assert client.get(
        "/api/v1/producoes-ambulatoriais/agendamentos-profissionais",
        params={"medico_id": ctx["enf_b"].id},
    ).status_code == 403

    assert client.post(
        "/api/v1/producoes-ambulatoriais/agendamentos-profissionais",
        json={
            "medico_id": ctx["enf_b"].id,
            "paciente_id": ctx["pac1"].id,
            "data": data_futura.isoformat(),
            "hora": "14:00",
            "procedimento_id": ctx["proc_enf"].id,
        },
    ).status_code == 403

    assert client.post(
        f"/api/v1/producoes-ambulatoriais/agendamentos-profissionais/{agendamento_b_id}/recepcionar"
    ).status_code == 403

    assert client.post(
        "/api/v1/producoes-ambulatoriais/agendamentos-profissionais/recepcionar-lote",
        json={"agendamento_ids": [agendamento_b_id]},
    ).status_code == 403

    assert client.get(
        "/api/v1/producoes-ambulatoriais",
        params={"medico_id": ctx["enf_b"].id},
    ).status_code == 403

    assert client.post(
        "/api/v1/producoes-ambulatoriais",
        json={
            "medico_id": ctx["enf_b"].id,
            "procedimento_codigo": "0301010072",
            "data_atendimento": date.today().isoformat(),
            "quantidade": 1,
            "paciente_id": ctx["pac1"].id,
        },
    ).status_code == 403

    assert client.put(
        f"/api/v1/producoes-ambulatoriais/{prod_b_id}",
        json={"quantidade": 5},
    ).status_code == 403

    assert client.delete(
        f"/api/v1/producoes-ambulatoriais/{prod_b_id}"
    ).status_code == 403

    # Listagens sem filtro retornam vazio para Médico A (não vaza dados do Enfermeiro B)
    assert client.get("/api/v1/producoes-ambulatoriais/agendas").json() == []
    assert client.get("/api/v1/producoes-ambulatoriais/agendamentos-profissionais").json() == []
    assert client.get("/api/v1/producoes-ambulatoriais").json()["itens"] == []


def test_busca_sigtap_encontra_codigo_sem_zero_a_esquerda_e_procedimento_sem_cbo(ctx):
    """Regressão VISA: código de 9 dígitos da planilha e procedimentos 'não exige CBO'.

    A planilha de produção da Vigilância Sanitária perde o zero à esquerda dos
    códigos SIGTAP (102010170 em vez de 0102010170) e os procedimentos de
    vigilância sanitária não possuem vínculo em sigtap_cbos (não exigem CBO).
    """
    client: TestClient = ctx["client"]
    session: Session = ctx["session"]

    visa = SigtapProcedimento(
        codigo="0102010170",
        descricao="INSPECAO DOS ESTABELECIMENTOS SUJEITOS A VIGILANCIA SANITARIA",
        complexidade="NA",
        instrumento="BPA-C",
        instrumentos_permitidos="BPA-C",
    )
    session.add(visa)
    session.commit()

    ctx["current_user"] = ctx["user_enf_b"]

    # 1) Código exatamente como aparece na planilha (9 dígitos, sem o zero à esquerda)
    r_nine = client.get(
        "/api/v1/producoes-ambulatoriais/procedimentos-sigtap",
        params={"termo": "102010170"},
    )
    assert r_nine.status_code == 200, r_nine.text
    assert "0102010170" in [item["codigo"] for item in r_nine.json()]

    # 2) Código oficial de 10 dígitos continua funcionando
    r_ten = client.get(
        "/api/v1/producoes-ambulatoriais/procedimentos-sigtap",
        params={"termo": "0102010170"},
    )
    assert r_ten.status_code == 200, r_ten.text
    assert "0102010170" in [item["codigo"] for item in r_ten.json()]

    # 3) A trava por CBO continua valendo para procedimentos com restrição
    r_consulta = client.get(
        "/api/v1/producoes-ambulatoriais/procedimentos-sigtap",
        params={"termo": "CONSULTA"},
    )
    codigos = [item["codigo"] for item in r_consulta.json()]
    assert "0301010048" in codigos
    assert "0301010072" not in codigos
