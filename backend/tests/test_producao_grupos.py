"""Testes dos grupos de pacientes do lançamento coletivo de produção (BPA-C).

Cobrem o cadastro reutilizável de grupos, a seleção de participantes, o
lançamento atômico por grupo (uma linha BPA-C por participante, com a idade de
cada um) e a separação da prévia de exportação entre transporte TFD e produção
dos pacientes.
"""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.deps import get_current_user, get_db
from app.main import app
from app.models.cadastros_saude import EquipeSaude, Medico, UnidadeSaude
from app.models.integracoes import IntegrationSettings
from app.models.lab_exames import SigtapProcedimento
from app.models.producao_ambulatorial import (
    ProducaoAmbulatorial,
    ProducaoGrupo,
    ProducaoGrupoPaciente,
)
from app.models.settings import SystemSettings
from app.models.tfd import Paciente
from app.models.user import User
from app.services.bpa_export_service import montar_preview_exportacao

BASE = "/api/v1/producoes-ambulatoriais"
GRUPOS = f"{BASE}/grupos"


@pytest.fixture
def ctx():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all([SystemSettings(id=1), IntegrationSettings(id=1)])

        unidade = UnidadeSaude(nome="UBS Centro", cnes="2146479", tipo="UBS", ativo=True)
        session.add(unidade)
        session.flush()

        equipe = EquipeSaude(
            unidade_saude_id=unidade.id,
            nome_equipe="ESF Centro",
            ine="0001234567",
            ativo=True,
        )
        session.add(equipe)

        medico = Medico(
            nome="Dra. Helena Prado",
            cns="700508575563459",
            cbo_codigo="225142",
            cbo_descricao="Médico da Estratégia de Saúde da Família",
            unidade_saude_id=unidade.id,
            ativo=True,
        )
        session.add(medico)

        admin = User(
            username="admin_grupos",
            password_hash="x",
            nome="Administrador Grupos",
            area="admin",
            telas="producao_profissional,usuarios,cfg_geral",
            acoes="{}",
            is_superuser=True,
            is_active=True,
            must_change_password=False,
        )
        session.add(admin)

        # Procedimento BPA-C que exige idade (faixa 20 a 79 anos).
        proc_bpac = SigtapProcedimento(
            codigo="0301010072",
            descricao="CONSULTA MEDICA EM ATENCAO ESPECIALIZADA",
            complexidade="MC",
            instrumento="BPA-C",
            instrumentos_permitidos="BPA-C",
            sexo="I",
            idade_min=20,
            idade_max=79,
            qtd_maxima=10,
            valor_sa=10.0,
            exige_idade_bpa=True,
        )
        # Procedimento exclusivo BPA-I (não pode ser lançado por grupo).
        proc_bpai = SigtapProcedimento(
            codigo="0205020143",
            descricao="ULTRASSONOGRAFIA OBSTETRICA",
            complexidade="MC",
            instrumento="BPA-I",
            instrumentos_permitidos="BPA-I",
            sexo="F",
            idade_min=10,
            idade_max=55,
            qtd_maxima=5,
            valor_sa=24.20,
        )
        session.add_all([proc_bpac, proc_bpai])

        pacientes = [
            Paciente(
                nome="Ana Clara Souza",
                cpf="52998224725",
                cns="700508575563459",
                sexo="F",
                nascimento=date(1990, 6, 15),
                telefone="35999991111",
                endereco="Rua das Flores",
                endereco_numero="120",
                bairro="Centro",
                municipio="Guapé",
                cep="37177000",
                situacao_cadastral="ativo",
            ),
            Paciente(
                nome="Bruno Martins Lima",
                cpf="11144477735",
                cns="898001160671234",
                sexo="M",
                nascimento=date(1975, 3, 2),
                telefone="35999992222",
                endereco="Av. Brasil",
                endereco_numero="45",
                bairro="São José",
                municipio="Guapé",
                cep="37177001",
                situacao_cadastral="ativo",
            ),
            Paciente(
                nome="Carla Dias Rocha",
                cpf="39053344705",
                cns="700000000000003",
                sexo="F",
                nascimento=date(1988, 9, 20),
                telefone="35999993333",
                endereco="Rua Sete",
                endereco_numero="9",
                bairro="Centro",
                municipio="Guapé",
                cep="37177002",
                situacao_cadastral="ativo",
            ),
        ]
        session.add_all(pacientes)
        session.commit()

        estado_user = {"atual": admin}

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
                "admin": admin,
                "unidade": unidade,
                "equipe": equipe,
                "medico": medico,
                "proc_bpac": proc_bpac,
                "proc_bpai": proc_bpai,
                "ana": pacientes[0],
                "bruno": pacientes[1],
                "carla": pacientes[2],
            }
        finally:
            app.dependency_overrides.clear()


def _payload_producao(ctx, procedimento, **extra):
    base = {
        "medico_id": ctx["medico"].id,
        "unidade_saude_id": ctx["unidade"].id,
        "equipe_id": ctx["equipe"].id,
        "procedimento_codigo": procedimento.codigo,
        "procedimento_nome": procedimento.descricao,
        "cbo_codigo": "225142",
        "data_atendimento": "2026-11-10",
        "instrumento_registro": "BPA-C",
        "quantidade": 1,
    }
    base.update(extra)
    return base


def _criar_grupo(client, nome, pacientes, descricao=""):
    resposta = client.post(
        GRUPOS,
        json={
            "nome": nome,
            "descricao": descricao,
            "paciente_ids": [p.id for p in pacientes],
        },
    )
    assert resposta.status_code == 201, resposta.text
    return resposta.json()


def test_criar_listar_editar_e_excluir_grupo(ctx):
    client: TestClient = ctx["client"]

    criado = _criar_grupo(client, "Hipertensos UBS Centro", [ctx["ana"], ctx["bruno"]])
    assert criado["nome"] == "Hipertensos UBS Centro"
    assert criado["total_pacientes"] == 2
    assert {p["nome"] for p in criado["pacientes"]} == {
        "Ana Clara Souza",
        "Bruno Martins Lima",
    }
    # A idade é calculada e devolvida para a conferência na tela.
    assert all(p["idade"] is not None for p in criado["pacientes"])

    listagem = client.get(GRUPOS)
    assert listagem.status_code == 200
    assert [g["id"] for g in listagem.json()] == [criado["id"]]

    # Edição: renomeia e troca os participantes.
    editado = client.put(
        f"{GRUPOS}/{criado['id']}",
        json={
            "nome": "Hipertensos Centro (manhã)",
            "descricao": "Atendimento mensal",
            "paciente_ids": [ctx["ana"].id, ctx["carla"].id],
        },
    )
    assert editado.status_code == 200, editado.text
    body = editado.json()
    assert body["nome"] == "Hipertensos Centro (manhã)"
    assert body["descricao"] == "Atendimento mensal"
    assert body["total_pacientes"] == 2
    assert {p["paciente_id"] for p in body["pacientes"]} == {
        ctx["ana"].id,
        ctx["carla"].id,
    }

    removido = client.delete(f"{GRUPOS}/{criado['id']}")
    assert removido.status_code == 204
    assert client.get(GRUPOS).json() == []
    assert ctx["session"].exec(select(ProducaoGrupoPaciente)).all() == []


def test_criar_grupo_rejeita_paciente_inexistente_e_inativo(ctx):
    client: TestClient = ctx["client"]

    inexistente = client.post(
        GRUPOS,
        json={"nome": "Inválido", "paciente_ids": [999999]},
    )
    assert inexistente.status_code == 422
    assert "não encontrado" in inexistente.json()["detail"]

    ctx["carla"].situacao_cadastral = "inativo"
    ctx["session"].add(ctx["carla"])
    ctx["session"].commit()

    inativo = client.post(
        GRUPOS,
        json={"nome": "Com inativo", "paciente_ids": [ctx["ana"].id, ctx["carla"].id]},
    )
    assert inativo.status_code == 422
    assert "Carla Dias Rocha" in inativo.json()["detail"]


def test_lancar_grupo_grava_uma_linha_bpa_c_por_participante(ctx):
    client: TestClient = ctx["client"]

    grupo = _criar_grupo(client, "Grupo Consulta", [ctx["ana"], ctx["bruno"]])
    resposta = client.post(
        f"{GRUPOS}/lancar",
        json={
            **_payload_producao(ctx, ctx["proc_bpac"]),
            "grupo_id": grupo["id"],
        },
    )
    assert resposta.status_code == 201, resposta.text
    body = resposta.json()
    assert body["ok"] is True
    assert body["total"] == 2
    assert len(body["ids"]) == 2

    registros = ctx["session"].exec(
        select(ProducaoAmbulatorial).order_by(ProducaoAmbulatorial.id)
    ).all()
    assert len(registros) == 2
    por_nome = {r.paciente_nome: r for r in registros}
    assert set(por_nome) == {"Ana Clara Souza", "Bruno Martins Lima"}

    for registro in registros:
        assert registro.instrumento_registro == "BPA-C"
        assert registro.origem == "LANCAMENTO_GRUPO"
        assert registro.quantidade == 1
        assert registro.paciente_id in (ctx["ana"].id, ctx["bruno"].id)
        # A idade de cada participante é apurada na data do atendimento.
        assert registro.idade_paciente_informada is not None

    # Confere a idade específica de cada membro (nascidos em anos diferentes).
    assert por_nome["Ana Clara Souza"].idade_paciente_informada == 36
    assert por_nome["Bruno Martins Lima"].idade_paciente_informada == 51


def test_lancar_grupo_rejeita_procedimento_bpa_i_sem_gravar_nada(ctx):
    client: TestClient = ctx["client"]

    grupo = _criar_grupo(client, "Grupo Exames", [ctx["ana"], ctx["bruno"]])
    resposta = client.post(
        f"{GRUPOS}/lancar",
        json={
            **_payload_producao(ctx, ctx["proc_bpai"]),
            "grupo_id": grupo["id"],
        },
    )
    assert resposta.status_code == 422
    assert "BPA-I" in resposta.json()["detail"]
    assert ctx["session"].exec(select(ProducaoAmbulatorial)).all() == []


def test_lancar_grupo_e_atomico_quando_um_participante_fica_inativo(ctx):
    client: TestClient = ctx["client"]

    grupo = _criar_grupo(client, "Grupo Misto", [ctx["ana"], ctx["bruno"]])
    # Bruno é inativado depois de entrar no grupo: o lançamento inteiro falha.
    ctx["bruno"].situacao_cadastral = "inativo"
    ctx["session"].add(ctx["bruno"])
    ctx["session"].commit()

    resposta = client.post(
        f"{GRUPOS}/lancar",
        json={
            **_payload_producao(ctx, ctx["proc_bpac"]),
            "grupo_id": grupo["id"],
        },
    )
    assert resposta.status_code == 422
    assert "Bruno Martins Lima" in resposta.json()["detail"]
    # Nenhuma linha parcial do grupo foi persistida.
    assert ctx["session"].exec(select(ProducaoAmbulatorial)).all() == []


def test_lancar_grupo_inexistente_ou_vazio(ctx):
    client: TestClient = ctx["client"]

    inexistente = client.post(
        f"{GRUPOS}/lancar",
        json={**_payload_producao(ctx, ctx["proc_bpac"]), "grupo_id": 123456},
    )
    assert inexistente.status_code == 404

    vazio = _criar_grupo(client, "Grupo vazio", [])
    resposta = client.post(
        f"{GRUPOS}/lancar",
        json={**_payload_producao(ctx, ctx["proc_bpac"]), "grupo_id": vazio["id"]},
    )
    assert resposta.status_code == 422
    assert "não possui pacientes" in resposta.json()["detail"]


def test_preview_exportacao_separa_transporte_tfd_e_producao_dos_pacientes():
    dados = {
        "itens_bpa_c": [
            {
                "procedimento": "0301010072",
                "quantidade": 4,
                "valor_total": 40.0,
            },
            {
                "procedimento": "0202010473",
                "quantidade": 10,
                "valor_total": 18.5,
            },
        ],
        "itens_bpa_i": [
            {
                "procedimento": "0803010125",
                "descricao": "DESLOCAMENTO DE USUARIO",
                "origem": "TFD - Deslocamento Usuário",
                "paciente_nome": "Ana Clara Souza",
                "paciente_cpf": "52998224725",
                "quantidade": 2,
                "valor_total": 9.9,
            },
            {
                "procedimento": "0803010109",
                "descricao": "DESLOCAMENTO DE ACOMPANHANTE",
                "origem": "TFD - Deslocamento Acompanhante",
                "paciente_nome": "João Acompanhante",
                "paciente_cpf": "11144477735",
                "quantidade": 1,
                "valor_total": 4.95,
            },
            {
                "procedimento": "0202031209",
                "descricao": "TESTE RAPIDO PARA HIV",
                "origem": "Laboratório",
                "paciente_nome": "Ana Clara Souza",
                "paciente_cpf": "52998224725",
                "quantidade": 1,
                "valor_total": 12.5,
            },
        ],
    }

    previa = montar_preview_exportacao(dados)

    assert previa["transporte_tfd"]["total_itens"] == 2
    assert previa["transporte_tfd"]["total_quantidade"] == 3
    assert previa["transporte_tfd"]["valor_total"] == pytest.approx(14.85)
    assert {i["origem"] for i in previa["transporte_tfd"]["itens"]} == {
        "TFD - Deslocamento Usuário",
        "TFD - Deslocamento Acompanhante",
    }

    assert previa["producao_pacientes"]["total_itens"] == 1
    assert previa["producao_pacientes"]["total_pacientes"] == 1
    assert previa["producao_consolidada"]["total_itens"] == 2
    assert previa["producao_consolidada"]["total_quantidade"] == 14

    # O mesmo paciente em transporte e em exame conta uma vez em cada seção.
    assert previa["total_geral_itens"] == 5
    assert previa["valor_total_geral"] == pytest.approx(85.85)

    origens = {o["origem"]: o for o in previa["por_origem"]}
    assert origens["TFD - Deslocamento Usuário"]["total_itens"] == 1
    assert origens["TFD - Deslocamento Acompanhante"]["total_itens"] == 1
    assert origens["Laboratório"]["total_itens"] == 1
