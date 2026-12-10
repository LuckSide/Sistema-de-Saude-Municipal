"""Testes do comprovante formal de produção ambulatorial por profissional.

Cobrem payload completo/totalização, isolamento estrito de acesso, gestão por
faturamento/administração e resolução de período (dia, competência, intervalo
e seleção por IDs para impressão imediata).
"""

import re
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.deps import get_current_user, get_db
from app.main import app
from app.models.agenda_profissional import AgendamentoProfissional
from app.models.audit import AuditLog
from app.models.cadastros_saude import EquipeSaude, Medico, UnidadeSaude
from app.models.producao_ambulatorial import ProducaoAmbulatorial
from app.models.settings import SystemSettings
from app.models.user import User

ENDPOINT = "/api/v1/producoes-ambulatoriais/comprovante-profissional"


@pytest.fixture
def ctx():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(
            SystemSettings(
                id=1,
                cidade="Guapé",
                uf="MG",
                subtitulo="Secretaria Municipal de Saúde",
                brasao_url="https://exemplo/brasao.png",
            )
        )

        unidade = UnidadeSaude(nome="UBS Centro", cnes="2146479", ativo=True)
        unidade2 = UnidadeSaude(nome="UBS Bairro", cnes="123", ativo=True)
        session.add_all([unidade, unidade2])
        session.flush()

        equipe = EquipeSaude(
            unidade_saude_id=unidade.id,
            ine="0001234567",
            nome_equipe="ESF Centro",
            ativo=True,
        )
        session.add(equipe)
        session.flush()

        medico = Medico(
            nome="Dra. Helena Prado",
            cns="700508575563459",
            crm="12345",
            conselho_tipo="CRM",
            conselho_uf="MG",
            cbo_codigo="225142",
            cbo_descricao="Médico da Estratégia de Saúde da Família",
            especialidade="Clínica Geral",
            ativo=True,
        )
        medico2 = Medico(
            nome="Dr. Outro Profissional",
            cns="700000000000002",
            crm="99999",
            conselho_tipo="CRM",
            conselho_uf="MG",
            cbo_codigo="225142",
            ativo=True,
        )
        session.add_all([medico, medico2])
        session.flush()

        user_prof = User(
            username="prof_helena",
            password_hash="x",
            nome="Helena Prado",
            area="painel",
            telas="producao_ambulatorial",
            acoes="{}",
            medico_id=medico.id,
            is_superuser=False,
            is_active=True,
            must_change_password=False,
        )
        user_sem_vinculo = User(
            username="sem_vinculo",
            password_hash="x",
            nome="Usuário Sem Vínculo",
            area="painel",
            telas="producao_ambulatorial",
            acoes="{}",
            is_superuser=False,
            is_active=True,
            must_change_password=False,
        )
        user_gestor = User(
            username="gestor",
            password_hash="x",
            nome="Gestor Faturamento",
            area="admin",
            telas="usuarios,cfg_geral",
            acoes="{}",
            is_superuser=True,
            is_active=True,
            must_change_password=False,
        )
        user_gestor_bpa = User(
            username="gestor_bpa",
            password_hash="x",
            nome="Gestor BPA",
            area="painel",
            telas="faturamento_bpa",
            acoes="{}",
            is_superuser=False,
            is_active=True,
            must_change_password=False,
        )
        session.add_all([user_prof, user_sem_vinculo, user_gestor, user_gestor_bpa])
        session.flush()

        p1 = ProducaoAmbulatorial(
            unidade_saude_id=unidade.id,
            medico_id=medico.id,
            equipe_id=equipe.id,
            procedimento_id=1,
            procedimento_codigo="0301010072",
            procedimento_nome="CONSULTA MEDICA EM ATENCAO ESPECIALIZADA",
            cbo_codigo="225142",
            competencia="202612",
            data_atendimento=date(2026, 12, 10),
            instrumento_registro="BPA-I",
            quantidade=1,
            valor_unitario=10.0,
            valor_total=10.0,
            paciente_nome="Ana Clara Souza",
            paciente_cpf="52998224725",
            paciente_cns="700508575563459",
            paciente_sexo="F",
            paciente_data_nascimento=date(1990, 6, 15),
            paciente_municipio_ibge="312810",
            carater_atendimento="01",
            cid10="J00",
            status="VALIDADO",
            criado_em=datetime(2026, 12, 10, 8, 0),
            atualizado_em=datetime(2026, 12, 10, 8, 0),
        )
        p2 = ProducaoAmbulatorial(
            unidade_saude_id=unidade.id,
            medico_id=medico.id,
            equipe_id=equipe.id,
            procedimento_id=1,
            procedimento_codigo="0301010072",
            procedimento_nome="CONSULTA MEDICA EM ATENCAO ESPECIALIZADA",
            cbo_codigo="225142",
            competencia="202612",
            data_atendimento=date(2026, 12, 10),
            instrumento_registro="BPA-I",
            quantidade=2,
            valor_unitario=10.0,
            valor_total=20.0,
            paciente_nome="Bruno Lima",
            paciente_cpf="11144477735",
            paciente_cns="700000000000003",
            paciente_sexo="M",
            paciente_data_nascimento=date(1985, 3, 20),
            carater_atendimento="01",
            status="VALIDADO",
            criado_em=datetime(2026, 12, 10, 9, 30),
            atualizado_em=datetime(2026, 12, 10, 9, 30),
        )
        p3 = ProducaoAmbulatorial(
            unidade_saude_id=unidade.id,
            medico_id=medico.id,
            equipe_id=equipe.id,
            procedimento_id=2,
            procedimento_codigo="0205020143",
            procedimento_nome="ULTRASSONOGRAFIA OBSTETRICA",
            cbo_codigo="225142",
            competencia="202612",
            data_atendimento=date(2026, 12, 11),
            instrumento_registro="BPA-C",
            quantidade=1,
            valor_unitario=24.20,
            valor_total=24.20,
            cid10="Z340",
            status="VALIDADO",
            criado_em=datetime(2026, 12, 11, 10, 15),
            atualizado_em=datetime(2026, 12, 11, 10, 15),
        )
        p4 = ProducaoAmbulatorial(
            unidade_saude_id=unidade2.id,
            medico_id=medico2.id,
            procedimento_id=1,
            procedimento_codigo="0301010072",
            procedimento_nome="CONSULTA MEDICA EM ATENCAO ESPECIALIZADA",
            cbo_codigo="225142",
            competencia="202612",
            data_atendimento=date(2026, 12, 5),
            instrumento_registro="BPA-I",
            quantidade=1,
            valor_unitario=10.0,
            valor_total=10.0,
            paciente_nome="Paciente de Outro",
            status="VALIDADO",
            criado_em=datetime(2026, 12, 5, 7, 45),
            atualizado_em=datetime(2026, 12, 5, 7, 45),
        )
        session.add_all([p1, p2, p3, p4])
        session.flush()

        # Horário real do agendamento prevalece sobre o fallback de criado_em.
        session.add(
            AgendamentoProfissional(
                medico_id=medico.id,
                unidade_saude_id=unidade.id,
                paciente_id=1,
                procedimento_id=1,
                data=date(2026, 12, 10),
                hora="14:45",
                status="recepcionado",
                producao_id=p1.id,
            )
        )
        session.commit()

        estado_user = {"atual": user_prof}

        def _override_db():
            yield session

        def _override_user():
            return estado_user["atual"]

        app.dependency_overrides[get_db] = _override_db
        app.dependency_overrides[get_current_user] = _override_user

        try:
            yield {
                "session": session,
                "client": TestClient(app),
                "estado_user": estado_user,
                "user_prof": user_prof,
                "user_sem_vinculo": user_sem_vinculo,
                "user_gestor": user_gestor,
                "user_gestor_bpa": user_gestor_bpa,
                "medico": medico,
                "medico2": medico2,
                "unidade": unidade,
                "unidade2": unidade2,
                "equipe": equipe,
                "p1": p1,
                "p2": p2,
                "p3": p3,
                "p4": p4,
            }
        finally:
            app.dependency_overrides.clear()


def test_comprovante_payload_completo_e_auditoria(ctx):
    client: TestClient = ctx["client"]
    session: Session = ctx["session"]
    medico: Medico = ctx["medico"]
    p1 = ctx["p1"]
    p2 = ctx["p2"]
    p3 = ctx["p3"]

    resp = client.get(
        ENDPOINT,
        params={"data_inicio": "2026-12-10", "data_fim": "2026-12-11"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()

    # Cabeçalho institucional e do profissional
    assert data["municipio"] == "Guapé"
    assert data["uf"] == "MG"
    assert data["secretaria"] == "Secretaria Municipal de Saúde"
    assert data["brasao_url"] == "https://exemplo/brasao.png"
    assert data["medico_id"] == medico.id
    assert data["profissional_nome"] == "Dra. Helena Prado"
    assert data["profissional_cns"] == "700508575563459"
    assert data["profissional_cbo"] == "225142"
    assert data["profissional_cbo_descricao"] == "Médico da Estratégia de Saúde da Família"
    assert data["profissional_especialidade"] == "Clínica Geral"
    assert data["conselho_tipo"] == "CRM"
    assert data["conselho_numero"] == "12345"
    assert data["conselho_uf"] == "MG"
    assert data["unidade_nome"] == "UBS Centro"
    assert data["unidade_cnes"] == "2146479"
    assert data["equipe_nome"] == "ESF Centro"
    assert data["equipe_ine"] == "0001234567"

    # Período
    assert data["tipo_periodo"] == "intervalo"
    assert data["data_inicio"] == "2026-12-10"
    assert data["data_fim"] == "2026-12-11"
    assert data["data_referencia"] is None
    assert data["competencia"] == "202612"
    assert data["periodo_label"] == "Período 10/12/2026 a 11/12/2026"

    # Ordem cronológica e sequencial
    assert [i["producao_id"] for i in data["itens"]] == [p1.id, p2.id, p3.id]
    assert [i["sequencial"] for i in data["itens"]] == [1, 2, 3]

    # Horário: agendamento prevalece; demais usam criado_em
    assert data["itens"][0]["hora_atendimento"] == "14:45"
    assert data["itens"][1]["hora_atendimento"] == "09:30"
    assert data["itens"][2]["hora_atendimento"] == "10:15"

    # Paciente / idade / CID
    item_ana = data["itens"][0]
    assert item_ana["paciente_nome"] == "Ana Clara Souza"
    assert item_ana["paciente_cns"] == "700508575563459"
    assert item_ana["paciente_cpf"] == "52998224725"
    assert item_ana["paciente_data_nascimento"] == "1990-06-15"
    assert item_ana["paciente_idade"] == 36
    assert item_ana["paciente_sexo"] == "F"
    assert item_ana["cid10"] == "J00"
    assert item_ana["carater_atendimento"] == "01"
    assert item_ana["unidade_nome"] == "UBS Centro"
    assert item_ana["unidade_cnes"] == "2146479"
    assert item_ana["equipe_ine"] == "0001234567"

    # BPA-C sem paciente continua com campos vazios (frontend imprime "consolidado")
    assert data["itens"][2]["paciente_nome"] == ""
    assert data["itens"][2]["instrumento_registro"] == "BPA-C"
    assert data["itens"][2]["cid10"] == "Z340"

    # Totalização exata por procedimento/instrumento
    resumo = {
        (r["procedimento_codigo"], r["instrumento_registro"]): r
        for r in data["resumo_procedimentos"]
    }
    assert resumo[("0301010072", "BPA-I")]["lancamentos"] == 2
    assert resumo[("0301010072", "BPA-I")]["quantidade"] == 3
    assert resumo[("0205020143", "BPA-C")]["lancamentos"] == 1
    assert resumo[("0205020143", "BPA-C")]["quantidade"] == 1
    # Ordenação por código do procedimento
    assert [r["procedimento_codigo"] for r in data["resumo_procedimentos"]] == [
        "0205020143",
        "0301010072",
    ]

    assert data["total_lancamentos"] == 3
    assert data["total_procedimentos"] == 4
    assert data["total_valor"] == 54.20
    assert data["observacoes"] == ""

    # Código verificador estável no formato PRD-AAAAMMDD-HASH12
    assert re.fullmatch(r"PRD-\d{8}-[0-9A-F]{12}", data["codigo_verificador"])
    assert len(data["hash_verificador"]) == 64

    # Auditoria explícita com o mesmo código/hash
    logs = session.exec(
        select(AuditLog).where(AuditLog.action == "PRODUCAO_COMPROVANTE")
    ).all()
    assert len(logs) == 1
    assert logs[0].entity == "PRODUCAO_AMBULATORIAL"
    assert logs[0].entity_id == medico.id
    assert logs[0].user_id == ctx["user_prof"].id
    assert data["codigo_verificador"] in logs[0].details
    assert data["hash_verificador"] in logs[0].details


def test_comprovante_isolamento_estrito_do_profissional(ctx):
    client: TestClient = ctx["client"]
    estado = ctx["estado_user"]
    p4 = ctx["p4"]
    medico2: Medico = ctx["medico2"]

    # Profissional autenticado recebe o próprio relatório, sem informar medico_id.
    estado["atual"] = ctx["user_prof"]
    ok = client.get(ENDPOINT, params={"competencia": "202612"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["medico_id"] == ctx["medico"].id
    assert all(i["producao_id"] != p4.id for i in ok.json()["itens"])

    # Tentar consultar outro profissional é 403.
    outro = client.get(
        ENDPOINT,
        params={"competencia": "202612", "medico_id": medico2.id},
    )
    assert outro.status_code == 403

    # IDs contendo lançamento de outro profissional é 403 (não descarta em silêncio).
    alheio = client.get(ENDPOINT, params={"ids": [p4.id]})
    assert alheio.status_code == 403

    # Usuário sem vínculo e sem permissão de gestão é 403.
    estado["atual"] = ctx["user_sem_vinculo"]
    sem_vinculo = client.get(ENDPOINT, params={"competencia": "202612"})
    assert sem_vinculo.status_code == 403


def test_comprovante_gestor_faturamento(ctx):
    client: TestClient = ctx["client"]
    estado = ctx["estado_user"]
    medico2: Medico = ctx["medico2"]

    # Superuser consulta outro profissional desde que informe medico_id.
    estado["atual"] = ctx["user_gestor"]
    ok = client.get(
        ENDPOINT,
        params={"competencia": "202612", "medico_id": medico2.id},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["medico_id"] == medico2.id
    assert [i["paciente_nome"] for i in ok.json()["itens"]] == ["Paciente de Outro"]

    # Gestor sem medico_id é 422.
    sem_medico = client.get(ENDPOINT, params={"competencia": "202612"})
    assert sem_medico.status_code == 422

    # Tela de faturamento BPA também pode emitir para outro profissional.
    estado["atual"] = ctx["user_gestor_bpa"]
    bpa = client.get(
        ENDPOINT,
        params={"data": "2026-12-05", "medico_id": medico2.id},
    )
    assert bpa.status_code == 200, bpa.text
    assert bpa.json()["total_lancamentos"] == 1


def test_comprovante_resolucao_de_periodo(ctx):
    client: TestClient = ctx["client"]
    p1 = ctx["p1"]
    p2 = ctx["p2"]
    p3 = ctx["p3"]

    # Dia específico
    dia = client.get(ENDPOINT, params={"data": "2026-12-10"})
    assert dia.status_code == 200, dia.text
    body = dia.json()
    assert body["tipo_periodo"] == "dia"
    assert body["data_inicio"] == "2026-12-10"
    assert body["data_fim"] == "2026-12-10"
    assert body["data_referencia"] == "2026-12-10"
    assert body["periodo_label"] == "Dia 10/12/2026"
    assert [i["producao_id"] for i in body["itens"]] == [p1.id, p2.id]

    # Competência
    comp = client.get(ENDPOINT, params={"competencia": "202612"})
    assert comp.status_code == 200, comp.text
    body = comp.json()
    assert body["tipo_periodo"] == "competencia"
    assert body["data_inicio"] == "2026-12-01"
    assert body["data_fim"] == "2026-12-31"
    assert body["data_referencia"] is None
    assert body["periodo_label"] == "Competência 12/2026"
    assert body["total_lancamentos"] == 3

    # Intervalo com apenas uma das pontas: usa a mesma data nas duas pontas
    inicio = client.get(ENDPOINT, params={"data_inicio": "2026-12-11"})
    assert inicio.status_code == 200, inicio.text
    body = inicio.json()
    assert body["tipo_periodo"] == "intervalo"
    assert body["data_inicio"] == "2026-12-11"
    assert body["data_fim"] == "2026-12-11"
    assert [i["producao_id"] for i in body["itens"]] == [p3.id]

    # Impressão imediata só por IDs: limites derivados dos registros
    selecao = client.get(ENDPOINT, params={"ids": [p3.id]})
    assert selecao.status_code == 200, selecao.text
    body = selecao.json()
    assert body["tipo_periodo"] == "selecao"
    assert body["periodo_label"] == "Lançamentos selecionados"
    assert body["data_inicio"] == "2026-12-11"
    assert body["data_fim"] == "2026-12-11"
    assert body["data_referencia"] == "2026-12-11"
    assert [i["producao_id"] for i in body["itens"]] == [p3.id]

    # IDs + filtro de data aplicado
    selecao_dia = client.get(
        ENDPOINT,
        params={"ids": [p1.id, p2.id], "data": "2026-12-10"},
    )
    assert selecao_dia.status_code == 200, selecao_dia.text
    body = selecao_dia.json()
    assert body["tipo_periodo"] == "selecao"
    assert body["data_inicio"] == "2026-12-10"
    assert body["data_fim"] == "2026-12-10"
    assert [i["producao_id"] for i in body["itens"]] == [p1.id, p2.id]

    # Sem nenhum parâmetro de período é 422.
    sem_periodo = client.get(ENDPOINT)
    assert sem_periodo.status_code == 422
