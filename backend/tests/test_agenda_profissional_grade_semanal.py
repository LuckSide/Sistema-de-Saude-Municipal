"""Testes da grade semanal da Agenda do Profissional, disponibilidade e cancelamento.

Cobrem geração em lote idempotente, bloqueio por feriado, BPA único na
recepção, validação de CBO, cancelamento com justificativa/estorno e
consulta de disponibilidade por dia (SQLite in-memory).
"""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.deps import get_current_user, get_db
from app.main import app
from app.models.agenda_profissional import AgendaProfissional, AgendamentoProfissional
from app.models.cadastros_saude import Medico, UnidadeMedico, UnidadeSaude
from app.models.integracoes import IntegrationSettings
from app.models.lab_exames import SigtapCbo, SigtapProcedimento
from app.models.lab_fase6 import LabFeriadoBloqueio
from app.models.producao_ambulatorial import ProducaoAmbulatorial
from app.models.settings import SystemSettings
from app.models.tfd import Paciente
from app.models.user import User

BASE = "/api/v1/producoes-ambulatoriais"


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
        session.add(pac1)
        session.add(pac2)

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
            "user_admin": user_admin,
            "pac1": pac1,
            "pac2": pac2,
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


def _data_futura(weekday: int, delta_min: int = 1) -> date:
    atual = date.today() + timedelta(days=delta_min)
    while atual.weekday() != weekday:
        atual += timedelta(days=1)
    return atual


def _criar_grade(client: TestClient, ctx: dict, dia: date, **overrides) -> dict:
    payload = {
        "dias_semana": [dia.weekday()],
        "hora_inicio": "08:00",
        "hora_fim": "10:00",
        "duracao_minutos": 30,
        "procedimento_id": ctx["proc_medico"].id,
        "data_inicio": dia.isoformat(),
        "data_fim": dia.isoformat(),
    }
    payload.update(overrides)
    resposta = client.post(f"{BASE}/agendas/grade-semanal", json=payload)
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


def _marcar(
    client: TestClient,
    ctx: dict,
    *,
    agenda_id: int,
    paciente_id: int,
    dia: date,
    hora: str,
    procedimento_id: int | None = None,
):
    payload = {
        "agenda_id": agenda_id,
        "paciente_id": paciente_id,
        "data": dia.isoformat(),
        "hora": hora,
    }
    if procedimento_id is not None:
        payload["procedimento_id"] = procedimento_id
    return client.post(f"{BASE}/agendamentos-profissionais", json=payload)


def test_grade_semanal_idempotente_e_feriado_bloqueia_agendamento(ctx):
    client: TestClient = ctx["client"]
    session: Session = ctx["session"]
    ctx["current_user"] = ctx["user_medico_a"]

    data_inicio = date.today() + timedelta(days=1)
    data_fim = data_inicio + timedelta(days=27)
    dia_a = data_inicio.weekday()
    dia_b = (dia_a + 2) % 7
    dias = sorted({dia_a, dia_b})

    feriado = data_inicio
    while feriado.weekday() not in dias:
        feriado += timedelta(days=1)
    session.add(
        LabFeriadoBloqueio(
            data=feriado,
            descricao="Feriado municipal de teste",
            bloquear_agendamento=True,
            laboratorio_id=None,
        )
    )
    session.commit()

    payload = {
        "dias_semana": dias,
        "hora_inicio": "08:00",
        "hora_fim": "11:00",
        "duracao_minutos": 30,
        "vagas_por_dia": 3,
        "procedimento_id": ctx["proc_medico"].id,
        "data_inicio": data_inicio.isoformat(),
        "data_fim": data_fim.isoformat(),
        "observacoes": "Grade da UBS Centro",
    }
    r_grade = client.post(f"{BASE}/agendas/grade-semanal", json=payload)
    assert r_grade.status_code == 200, r_grade.text
    resumo = r_grade.json()

    assert resumo["ok"] is True
    assert resumo["criados"] == 2
    assert resumo["atualizados"] == 0
    assert resumo["dias_configurados"] == 2
    assert resumo["vagas_por_semana"] == 6  # 3 vagas x 2 dias
    assert feriado.isoformat() in resumo["datas_ignoradas_feriado"]
    assert len(resumo["agendas"]) == 2
    assert all(a["vagas_por_dia"] == 3 for a in resumo["agendas"])

    dias_uteis = [
        data_inicio + timedelta(days=i)
        for i in range((data_fim - data_inicio).days + 1)
        if (data_inicio + timedelta(days=i)).weekday() in dias
    ]
    esperado_no_periodo = (len(dias_uteis) - 1) * 3  # exclui o feriado
    assert resumo["vagas_no_periodo"] == esperado_no_periodo

    # Segunda chamada é idempotente: nada é duplicado, tudo é atualizado.
    r_grade2 = client.post(f"{BASE}/agendas/grade-semanal", json=payload)
    assert r_grade2.status_code == 200, r_grade2.text
    resumo2 = r_grade2.json()
    assert resumo2["criados"] == 0
    assert resumo2["atualizados"] == 2
    assert len(resumo2["agendas"]) == 2
    assert len(session.exec(select(AgendaProfissional)).all()) == 2

    # Feriado bloqueia os horários e a marcação.
    r_horarios = client.get(f"{BASE}/agendas/horarios", params={"data": feriado.isoformat()})
    assert r_horarios.status_code == 200
    assert r_horarios.json() == []

    agenda_feriado = next(
        a for a in resumo["agendas"] if a["dia_semana"] == feriado.weekday()
    )
    r_marcar = _marcar(
        client,
        ctx,
        agenda_id=agenda_feriado["id"],
        paciente_id=ctx["pac1"].id,
        dia=feriado,
        hora="08:00",
    )
    assert r_marcar.status_code == 400, r_marcar.text
    assert "feriado" in r_marcar.json()["detail"].lower()
    assert session.exec(select(AgendamentoProfissional)).all() == []


def test_recepcao_gera_um_unico_bpa_e_valida_cbo(ctx):
    client: TestClient = ctx["client"]
    session: Session = ctx["session"]
    ctx["current_user"] = ctx["user_medico_a"]

    dia = _data_futura(1)  # próxima terça-feira
    _criar_grade(client, ctx, dia)
    agenda_id = session.exec(select(AgendaProfissional)).one().id

    # CBO estrito: enfermeiro/médico não pode agendar procedimento incompatível.
    r_bloqueado = _marcar(
        client,
        ctx,
        agenda_id=agenda_id,
        paciente_id=ctx["pac1"].id,
        dia=dia,
        hora="08:30",
        procedimento_id=ctx["proc_enf"].id,
    )
    assert r_bloqueado.status_code == 422, r_bloqueado.text
    assert "CBO" in r_bloqueado.json()["detail"]

    r_marcar = _marcar(
        client,
        ctx,
        agenda_id=agenda_id,
        paciente_id=ctx["pac1"].id,
        dia=dia,
        hora="08:00",
    )
    assert r_marcar.status_code == 201, r_marcar.text
    aid = r_marcar.json()["id"]

    r_rec1 = client.post(f"{BASE}/agendamentos-profissionais/{aid}/recepcionar")
    assert r_rec1.status_code == 200, r_rec1.text
    primeiro = r_rec1.json()
    assert primeiro["ja_faturado"] is False
    assert primeiro["producao_id"] is not None

    r_rec2 = client.post(f"{BASE}/agendamentos-profissionais/{aid}/recepcionar")
    assert r_rec2.status_code == 200, r_rec2.text
    segundo = r_rec2.json()
    assert segundo["ja_faturado"] is True
    assert segundo["producao_id"] == primeiro["producao_id"]

    producoes = list(session.exec(select(ProducaoAmbulatorial)).all())
    assert len(producoes) == 1
    assert producoes[0].instrumento_registro == "BPA-I"
    assert producoes[0].cbo_codigo == "225142"
    assert primeiro["agendamento"]["faturado_bpa"] is True


def test_cancelamento_exige_justificativa_estorna_producao_e_libera_horario(ctx):
    client: TestClient = ctx["client"]
    session: Session = ctx["session"]
    ctx["current_user"] = ctx["user_medico_a"]

    dia = _data_futura(2)  # próxima quarta-feira
    resumo = _criar_grade(client, ctx, dia)
    agenda_id = resumo["agendas"][0]["id"]

    r_marcar = _marcar(
        client,
        ctx,
        agenda_id=agenda_id,
        paciente_id=ctx["pac1"].id,
        dia=dia,
        hora="08:00",
    )
    assert r_marcar.status_code == 201, r_marcar.text
    aid = r_marcar.json()["id"]

    # Justificativa obrigatória (mínimo 3 caracteres) -> 422.
    r_sem_motivo = client.post(
        f"{BASE}/agendamentos-profissionais/{aid}/cancelar",
        json={"motivo": "ab"},
    )
    assert r_sem_motivo.status_code == 422, r_sem_motivo.text

    r_cancelar = client.post(
        f"{BASE}/agendamentos-profissionais/{aid}/cancelar",
        json={"motivo": "Paciente desistiu da consulta"},
    )
    assert r_cancelar.status_code == 200, r_cancelar.text
    cancelado = r_cancelar.json()
    assert cancelado["ok"] is True
    assert cancelado["producao_estornada"] is False
    assert cancelado["agendamento"]["status"] == "cancelado"
    assert "Paciente desistiu da consulta" in cancelado["agendamento"]["observacoes"]

    # Horário volta a ficar disponível e pode ser remarcado.
    r_horarios = client.get(f"{BASE}/agendas/horarios", params={"data": dia.isoformat()})
    assert r_horarios.status_code == 200
    horarios_liberados = [h["hora"] for h in r_horarios.json()]
    assert "08:00" in horarios_liberados

    r_remarcar = _marcar(
        client,
        ctx,
        agenda_id=agenda_id,
        paciente_id=ctx["pac2"].id,
        dia=dia,
        hora="08:00",
    )
    assert r_remarcar.status_code == 201, r_remarcar.text
    novo_aid = r_remarcar.json()["id"]

    # Recepção gera produção VALIDADO; cancelar estorna (remove) o registro.
    r_rec = client.post(f"{BASE}/agendamentos-profissionais/{novo_aid}/recepcionar")
    assert r_rec.status_code == 200, r_rec.text
    producao_id = r_rec.json()["producao_id"]
    assert producao_id is not None

    r_cancelar2 = client.post(
        f"{BASE}/agendamentos-profissionais/{novo_aid}/cancelar",
        json={"motivo": "Remarcação solicitada pela unidade"},
    )
    assert r_cancelar2.status_code == 200, r_cancelar2.text
    final = r_cancelar2.json()
    assert final["producao_estornada"] is True
    assert final["agendamento"]["producao_id"] is None
    assert final["agendamento"]["status"] == "cancelado"

    session.expire_all()
    assert session.get(ProducaoAmbulatorial, producao_id) is None
    assert session.exec(select(ProducaoAmbulatorial)).all() == []


def test_disponibilidade_por_dia_com_feriado_e_limite_de_intervalo(ctx):
    client: TestClient = ctx["client"]
    session: Session = ctx["session"]
    ctx["current_user"] = ctx["user_medico_a"]

    dia = _data_futura(3)  # próxima quinta-feira
    _criar_grade(client, ctx, dia, hora_fim="10:00", duracao_minutos=30)
    agenda_id = session.exec(select(AgendaProfissional)).one().id

    for paciente, hora in [(ctx["pac1"], "08:00"), (ctx["pac2"], "08:30")]:
        r = _marcar(
            client,
            ctx,
            agenda_id=agenda_id,
            paciente_id=paciente.id,
            dia=dia,
            hora=hora,
        )
        assert r.status_code == 201, r.text

    r_disp = client.get(
        f"{BASE}/agendas/disponibilidade",
        params={"data_de": dia.isoformat(), "data_ate": dia.isoformat()},
    )
    assert r_disp.status_code == 200, r_disp.text
    itens = r_disp.json()
    assert len(itens) == 1
    item = itens[0]
    assert item["data"] == dia.isoformat()
    assert item["dia_semana"] == dia.weekday()
    assert item["vagas_totais"] == 4  # 08:00-10:00 em passos de 30min
    assert item["vagas_ocupadas"] == 2
    assert item["feriado"] is False
    assert item["bloqueado"] is False

    feriado = _data_futura(dia.weekday(), delta_min=8)
    session.add(
        LabFeriadoBloqueio(
            data=feriado,
            descricao="Feriado de teste",
            bloquear_agendamento=True,
            laboratorio_id=None,
        )
    )
    session.commit()

    r_feriado = client.get(
        f"{BASE}/agendas/disponibilidade",
        params={"data_de": feriado.isoformat(), "data_ate": feriado.isoformat()},
    )
    assert r_feriado.status_code == 200, r_feriado.text
    item_feriado = r_feriado.json()[0]
    assert item_feriado["feriado"] is True
    assert item_feriado["bloqueado"] is True
    assert item_feriado["vagas_totais"] == 0
    assert item_feriado["vagas_ocupadas"] == 0

    r_longo = client.get(
        f"{BASE}/agendas/disponibilidade",
        params={
            "data_de": dia.isoformat(),
            "data_ate": (dia + timedelta(days=62)).isoformat(),
        },
    )
    assert r_longo.status_code == 400, r_longo.text
    assert "62 dias" in r_longo.json()["detail"]
