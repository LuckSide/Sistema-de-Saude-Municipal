"""Comprovantes estruturados em lote e resumo operacional por PSF.

Cobertura:
- agrupamento por PSF/unidade e ordenação;
- pedido SL-XXXXXX (mestre com fallback para a fila PSF);
- códigos SIGTAP por paciente e nos totais por código;
- totais de pacientes/exames/valor;
- filtro por unidade_id;
- pacote ZIP com resumo geral, resumos por PSF e comprovantes;
- 404 para lote inexistente e payload vazio coerente.
"""

import io
import json
import zipfile
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.api.v1.auth import get_current_user
from app.core.deps import get_db
from app.main import app
from app.models.cadastros_saude import UnidadeSaude
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    FilaPsf,
    Laboratorio,
    LabLoteItem,
    LabLoteLiberacao,
    SolicitacaoMestre,
)
from app.models.tfd import Paciente
from app.models.user import User


DATA_COLETA = date(2026, 12, 15)
COMPETENCIA = "2026-12"


def _criar_db_memoria() -> Session:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _snapshot(*exames: tuple[int, str, str, int, float]) -> str:
    """Monta o snapshot no mesmo formato de LabLoteItem.exames_snapshot_json."""
    dados = []
    for sigtap_id, codigo, descricao, quantidade, valor_unitario in exames:
        dados.append(
            {
                "sigtap_id": sigtap_id,
                "codigo": codigo,
                "descricao": descricao,
                "quantidade": quantidade,
                "valor_unitario": valor_unitario,
                "valor_total": round(quantidade * valor_unitario, 2),
                "origem_preco": "sigtap_padrao",
            }
        )
    return json.dumps(dados, ensure_ascii=False)


def _seed(db: Session) -> dict:
    unidade_a = UnidadeSaude(nome="ESF Cidade Nova", cnes="1111111")
    unidade_b = UnidadeSaude(nome="ESF Central", cnes="2222222")
    lab = Laboratorio(nome="Laboratório Central", ativo=True)
    db.add_all([unidade_a, unidade_b, lab])
    db.flush()

    hemograma = SigtapProcedimento(
        codigo="0202010473",
        descricao="HEMOGRAMA COMPLETO",
        instrumento="BPA-C",
        valor_sa=4.11,
    )
    glicose = SigtapProcedimento(
        codigo="0202020380",
        descricao="GLICOSE",
        instrumento="BPA-C",
        valor_sa=1.50,
    )
    db.add_all([hemograma, glicose])
    db.flush()

    maria = Paciente(
        nome="Maria Silva",
        cpf="111.111.111-11",
        cns="000000000001",
        nascimento=date(1990, 1, 1),
        codigo_prontuario="PR-001",
        acs_nome="Ana Costa",
        unidade_saude_id=unidade_a.id,
        unidade_nome="ESF Cidade Nova",
    )
    joao = Paciente(
        nome="João Souza",
        cpf="222.222.222-22",
        cns="000000000002",
        nascimento=date(1985, 5, 20),
        codigo_prontuario="PR-002",
        acs_nome="Ana Costa",
        unidade_saude_id=unidade_a.id,
        unidade_nome="ESF Cidade Nova",
    )
    pedro = Paciente(
        nome="Pedro Alves",
        cpf="333.333.333-33",
        cns="000000000003",
        nascimento=date(1978, 9, 10),
        codigo_prontuario="PR-003",
        acs_nome="Carlos Lima",
        unidade_saude_id=unidade_b.id,
        unidade_nome="ESF Central",
    )
    db.add_all([maria, joao, pedro])
    db.flush()

    fila_maria = FilaPsf(
        codigo_solicitacao="SL-000001",
        paciente_id=maria.id,
        unidade_psf="ESF Cidade Nova",
        unidade_saude_id=unidade_a.id,
        data_solicitacao=date(2026, 12, 1),
        data_agendada=DATA_COLETA,
        hora_agendada="07:00",
        tipo_fila="ROTINA",
        status="agendado",
    )
    fila_joao = FilaPsf(
        codigo_solicitacao="SL-000002",
        paciente_id=joao.id,
        unidade_psf="ESF Cidade Nova",
        unidade_saude_id=unidade_a.id,
        data_solicitacao=date(2026, 12, 1),
        data_agendada=DATA_COLETA,
        hora_agendada="07:30",
        tipo_fila="ROTINA",
        status="agendado",
    )
    fila_pedro = FilaPsf(
        # Fallback: sem código no mestre, o pedido vem da fila.
        codigo_solicitacao="SL-000003",
        paciente_id=pedro.id,
        unidade_psf="ESF Central",
        unidade_saude_id=unidade_b.id,
        data_solicitacao=date(2026, 12, 1),
        data_agendada=DATA_COLETA,
        hora_agendada="08:00",
        tipo_fila="ROTINA",
        status="agendado",
    )
    db.add_all([fila_maria, fila_joao, fila_pedro])
    db.flush()

    mestre_maria = SolicitacaoMestre(
        codigo_solicitacao="SL-000001",
        paciente_id=maria.id,
        data_agendada=DATA_COLETA,
        laboratorio_id=lab.id,
        unidade_saude_id=unidade_a.id,
        unidade_psf="ESF Cidade Nova",
        hora_agendada="07:00",
        laboratorio_nome_snapshot="Laboratório Central",
        status="agendado",
    )
    mestre_joao = SolicitacaoMestre(
        codigo_solicitacao="SL-000002",
        paciente_id=joao.id,
        data_agendada=DATA_COLETA,
        laboratorio_id=lab.id,
        unidade_saude_id=unidade_a.id,
        unidade_psf="ESF Cidade Nova",
        hora_agendada="07:30",
        laboratorio_nome_snapshot="Laboratório Central",
        status="agendado",
    )
    mestre_pedro = SolicitacaoMestre(
        # Sem código e sem unidade_psf: usa fila para ambos.
        codigo_solicitacao="",
        paciente_id=pedro.id,
        data_agendada=DATA_COLETA,
        laboratorio_id=lab.id,
        unidade_saude_id=unidade_b.id,
        unidade_psf="",
        hora_agendada="08:00",
        laboratorio_nome_snapshot="Laboratório Central",
        status="agendado",
    )
    db.add_all([mestre_maria, mestre_joao, mestre_pedro])
    db.flush()

    lote = LabLoteLiberacao(
        codigo_lote="LOTE-202612-0001",
        competencia=COMPETENCIA,
        tipo_fila="ROTINA",
        laboratorio_id=lab.id,
        laboratorio_nome="Laboratório Central",
        valor_solicitado=100.0,
        valor_consumido=12.72,
        qtd_pacientes=3,
        qtd_exames=5,
        datas_alocacao_json=json.dumps([DATA_COLETA.isoformat()]),
        status="consolidado",
        criado_por="Teste",
    )
    lote_vazio = LabLoteLiberacao(
        codigo_lote="LOTE-202612-0002",
        competencia=COMPETENCIA,
        tipo_fila="ROTINA",
        laboratorio_id=lab.id,
        laboratorio_nome="Laboratório Central",
        status="consolidado",
        criado_por="Teste",
    )
    db.add_all([lote, lote_vazio])
    db.flush()

    db.add_all(
        [
            LabLoteItem(
                lote_id=lote.id,
                fila_psf_id=fila_maria.id,
                solicitacao_mestre_id=mestre_maria.id,
                paciente_id=maria.id,
                paciente_nome="Maria Silva",
                paciente_cpf="111.111.111-11",
                paciente_prontuario="PR-001",
                data_agendada=DATA_COLETA,
                ordem_selecao=1,
                prioridade_fila="rotina",
                valor_consumido=7.11,
                exames_snapshot_json=_snapshot(
                    (hemograma.id, "0202010473", "HEMOGRAMA COMPLETO", 1, 4.11),
                    (glicose.id, "0202020380", "GLICOSE", 2, 1.50),
                ),
            ),
            LabLoteItem(
                lote_id=lote.id,
                fila_psf_id=fila_joao.id,
                solicitacao_mestre_id=mestre_joao.id,
                paciente_id=joao.id,
                paciente_nome="João Souza",
                paciente_cpf="222.222.222-22",
                paciente_prontuario="PR-002",
                data_agendada=DATA_COLETA,
                ordem_selecao=2,
                prioridade_fila="rotina",
                valor_consumido=4.11,
                exames_snapshot_json=_snapshot(
                    (hemograma.id, "0202010473", "HEMOGRAMA COMPLETO", 1, 4.11),
                ),
            ),
            LabLoteItem(
                lote_id=lote.id,
                fila_psf_id=fila_pedro.id,
                solicitacao_mestre_id=mestre_pedro.id,
                paciente_id=pedro.id,
                paciente_nome="Pedro Alves",
                paciente_cpf="333.333.333-33",
                paciente_prontuario="PR-003",
                data_agendada=DATA_COLETA,
                ordem_selecao=3,
                prioridade_fila="rotina",
                valor_consumido=1.50,
                exames_snapshot_json=_snapshot(
                    (glicose.id, "0202020380", "GLICOSE", 1, 1.50),
                ),
            ),
        ]
    )

    db.commit()
    return {
        "lote": lote,
        "lote_vazio": lote_vazio,
        "unidade_a": unidade_a,
        "unidade_b": unidade_b,
        "maria": maria,
        "joao": joao,
        "pedro": pedro,
        "mestre_maria": mestre_maria,
        "mestre_joao": mestre_joao,
        "mestre_pedro": mestre_pedro,
    }


@pytest.fixture()
def ambiente():
    db = _criar_db_memoria()
    dados = _seed(db)

    usuario = User(
        id=90,
        username="operador_lab",
        password_hash="x",
        nome="Operador Lab",
        is_superuser=False,
        telas="lab_orcamento",
        must_change_password=False,
    )
    db.add(usuario)
    db.commit()

    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: usuario
    client = TestClient(app)
    try:
        yield client, dados
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_payload_agrupa_por_psf_e_traz_codigos_sigtap(ambiente):
    client, dados = ambiente
    lote_id = dados["lote"].id

    resp = client.get(f"/api/lab/lotes/comprovantes-lote?lote_ids={lote_id}")
    assert resp.status_code == 200, resp.text
    payload = resp.json()

    assert [l["id"] for l in payload["lotes"]] == [lote_id]
    lote = payload["lotes"][0]
    assert lote["codigo_lote"] == "LOTE-202612-0001"
    assert lote["competencia"] == COMPETENCIA
    assert lote["tipo_fila"] == "ROTINA"
    assert lote["laboratorio_nome"] == "Laboratório Central"
    assert lote["valor_consumido"] == "12.72"
    assert lote["qtd_pacientes"] == 3
    assert lote["qtd_exames"] == 5
    assert lote["datas_coleta"] == ["2026-12-15"]

    # PSFs ordenados por nome: ESF Central antes de ESF Cidade Nova.
    assert [p["unidade_nome"] for p in payload["psfs"]] == [
        "ESF Central",
        "ESF Cidade Nova",
    ]
    central, cidade_nova = payload["psfs"]
    assert central["unidade_id"] == dados["unidade_b"].id
    assert central["qtd_pacientes"] == 1
    assert central["qtd_exames"] == 1
    assert central["valor_consumido"] == "1.50"
    assert central["acs_nomes"] == ["Carlos Lima"]

    assert cidade_nova["unidade_id"] == dados["unidade_a"].id
    assert cidade_nova["qtd_pacientes"] == 2
    assert cidade_nova["qtd_exames"] == 4
    assert cidade_nova["valor_consumido"] == "11.22"
    assert cidade_nova["acs_nomes"] == ["Ana Costa"]
    # Pacientes ordenados por nome.
    assert [p["paciente_nome"] for p in cidade_nova["pacientes"]] == [
        "João Souza",
        "Maria Silva",
    ]

    maria = next(p for p in cidade_nova["pacientes"] if p["paciente_nome"] == "Maria Silva")
    assert maria["pedido"] == "SL-000001"
    assert maria["paciente_cpf"] == "111.111.111-11"
    assert maria["paciente_cns"] == "000000000001"
    assert maria["paciente_data_nascimento"] == "1990-01-01"
    assert maria["paciente_prontuario"] == "PR-001"
    assert maria["unidade_nome"] == "ESF Cidade Nova"
    assert maria["acs_nome"] == "Ana Costa"
    assert maria["data_agendada"] == "2026-12-15"
    assert maria["hora_agendada"] == "07:00"
    assert maria["tipo_fila"] == "ROTINA"
    assert maria["qtd_exames"] == 3
    assert maria["valor_total"] == "7.11"

    codigos_maria = {e["codigo"] for e in maria["exames"]}
    assert codigos_maria == {"0202010473", "0202020380"}
    hemograma = next(e for e in maria["exames"] if e["codigo"] == "0202010473")
    assert hemograma["sigla"]  # sigla derivada da descrição SIGTAP
    assert hemograma["quantidade"] == 1
    assert hemograma["valor_unitario"] == "4.11"
    assert hemograma["valor_total"] == "4.11"

    totais_cidade = {t["codigo"]: t["quantidade"] for t in cidade_nova["totais_por_codigo"]}
    assert totais_cidade == {"0202010473": 2, "0202020380": 2}
    assert all(t["sigla"] for t in cidade_nova["totais_por_codigo"])

    # Fallback do pedido e da unidade_psf para a fila PSF.
    pedro = central["pacientes"][0]
    assert pedro["pedido"] == "SL-000003"
    assert pedro["unidade_nome"] == "ESF Central"

    assert payload["totais_gerais"] == {
        "qtd_pacientes": 3,
        "qtd_exames": 5,
        "valor_consumido": "12.72",
    }


def test_aceita_solicitacao_ids_como_alternativa_ao_lote(ambiente):
    client, dados = ambiente
    mestre_id = dados["mestre_maria"].id

    resp = client.get(
        f"/api/lab/lotes/comprovantes-lote?solicitacao_ids={mestre_id}"
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert [l["id"] for l in payload["lotes"]] == [dados["lote"].id]
    pedidos = {
        p["pedido"]
        for psf in payload["psfs"]
        for p in psf["pacientes"]
    }
    assert pedidos == {"SL-000001"}

    zip_resp = client.get(
        f"/api/lab/lotes/comprovantes-lote/pacote.zip?solicitacao_ids={mestre_id}"
    )
    assert zip_resp.status_code == 200, zip_resp.text
    with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as zf:
        nomes = set(zf.namelist())
    assert any(nome.startswith("por_psf/") for nome in nomes)


def test_filtra_por_unidade_id(ambiente):
    client, dados = ambiente
    lote_id = dados["lote"].id
    unidade_id = dados["unidade_a"].id

    resp = client.get(
        f"/api/lab/lotes/comprovantes-lote?lote_ids={lote_id}&unidade_id={unidade_id}"
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()

    assert len(payload["psfs"]) == 1
    assert payload["psfs"][0]["unidade_id"] == unidade_id
    assert payload["psfs"][0]["qtd_pacientes"] == 2
    assert payload["totais_gerais"] == {
        "qtd_pacientes": 2,
        "qtd_exames": 4,
        "valor_consumido": "11.22",
    }


def test_conveniencia_lote_unico_e_lote_inexistente(ambiente):
    client, dados = ambiente
    lote_id = dados["lote"].id

    resp = client.get(f"/api/lab/lotes/{lote_id}/comprovantes-lote")
    assert resp.status_code == 200, resp.text
    assert resp.json()["totais_gerais"]["qtd_pacientes"] == 3

    resp = client.get("/api/lab/lotes/999999/comprovantes-lote")
    assert resp.status_code == 404
    assert "não encontrado" in resp.json()["detail"].lower()


def test_lote_sem_itens_devolve_payload_vazio_coerente(ambiente):
    client, dados = ambiente
    vazio_id = dados["lote_vazio"].id

    resp = client.get(f"/api/lab/lotes/comprovantes-lote?lote_ids={vazio_id}")
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert len(payload["lotes"]) == 1
    assert payload["psfs"] == []
    assert payload["totais_gerais"] == {
        "qtd_pacientes": 0,
        "qtd_exames": 0,
        "valor_consumido": "0.00",
    }


def test_aceita_repeticao_do_parametro_lote_ids(ambiente):
    client, dados = ambiente
    lote_id = dados["lote"].id
    vazio_id = dados["lote_vazio"].id

    resp = client.get(
        f"/api/lab/lotes/comprovantes-lote?lote_ids={lote_id}&lote_ids={vazio_id}"
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert [l["id"] for l in payload["lotes"]] == [lote_id, vazio_id]
    assert payload["totais_gerais"] == {
        "qtd_pacientes": 3,
        "qtd_exames": 5,
        "valor_consumido": "12.72",
    }


def test_pacote_zip_contem_resumos_e_comprovantes(ambiente):
    client, dados = ambiente
    lote_id = dados["lote"].id

    resp = client.get(f"/api/lab/lotes/comprovantes-lote/pacote.zip?lote_ids={lote_id}")
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("application/zip")

    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        nomes = set(zf.namelist())
        assert "resumo_geral.pdf" in nomes
        assert "por_psf/esf-central/resumo_esf-central.pdf" in nomes
        assert "por_psf/esf-cidade-nova/resumo_esf-cidade-nova.pdf" in nomes
        assert (
            "por_psf/esf-central/comprovantes/SL-000003_Pedro_Alves.pdf" in nomes
        )
        assert (
            "por_psf/esf-cidade-nova/comprovantes/SL-000001_Maria_Silva.pdf" in nomes
        )
        assert (
            "por_psf/esf-cidade-nova/comprovantes/SL-000002_Joao_Souza.pdf" in nomes
        )

        for nome in nomes:
            if nome.endswith(".pdf"):
                conteudo = zf.read(nome)
                assert conteudo.startswith(b"%PDF-1.4")
                assert len(conteudo) > 200

        from pypdf import PdfReader

        comprovante = zf.read(
            "por_psf/esf-cidade-nova/comprovantes/SL-000001_Maria_Silva.pdf"
        )
        texto = PdfReader(io.BytesIO(comprovante)).pages[0].extract_text()
        assert "PREFEITURA MUNICIPAL DE GUAPÉ" in texto
        assert "IDENTIFICAÇÃO DO PACIENTE" in texto
        assert "HEMOGRAMA COMPLETO" in texto

    # Filtro também se aplica ao pacote.
    resp = client.get(
        f"/api/lab/lotes/comprovantes-lote/pacote.zip?lote_ids={lote_id}"
        f"&unidade_id={dados['unidade_b'].id}"
    )
    assert resp.status_code == 200, resp.text
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        nomes = set(zf.namelist())
    assert "por_psf/esf-central/resumo_esf-central.pdf" in nomes
    assert not any("esf-cidade-nova" in nome for nome in nomes)


def test_exige_ao_menos_um_lote_id(ambiente):
    client, _ = ambiente
    resp = client.get("/api/lab/lotes/comprovantes-lote")
    assert resp.status_code == 422


def test_zip_do_artefato_usa_padrao_oficial_e_pastas_por_psf():
    """O ZIP gravado na consolidação deve ter o mesmo padrão visual do sistema.

    Regressão: antes ele gerava PDFs de texto soltos na raiz do ZIP, o que
    obrigava baixar paciente por paciente e não seguia o comprovante oficial.
    """
    from pypdf import PdfReader

    from app.services.lab_lote_service import gerar_zip_comprovantes

    itens = [
        {
            "protocolo": "SL-000001",
            "status": "agendado",
            "paciente_id": 1,
            "paciente_nome": "Maria Silva",
            "paciente_cpf": "111.111.111-11",
            "paciente_cns": "000000000001",
            "paciente_prontuario": "PR-001",
            "paciente_nascimento": date(1990, 1, 1),
            "data_agendada": DATA_COLETA,
            "hora_agendada": "07:00",
            "laboratorio_nome": "Laboratório Central",
            "unidade_id": 10,
            "unidade_psf": "ESF Cidade Nova",
            "tipo_fila": "ROTINA",
            "itens": [
                {
                    "codigo": "0202010473",
                    "descricao": "HEMOGRAMA COMPLETO",
                    "quantidade": 1,
                }
            ],
            "preparo_instrucoes": ["Jejum de 8 a 12 horas."],
        },
        {
            "protocolo": "SL-000002",
            "status": "agendado",
            "paciente_id": 2,
            "paciente_nome": "João Souza",
            "paciente_cpf": "222.222.222-22",
            "paciente_cns": "000000000002",
            "paciente_prontuario": "PR-002",
            "data_agendada": DATA_COLETA,
            "hora_agendada": "07:30",
            "laboratorio_nome": "Laboratório Central",
            "unidade_id": 10,
            "unidade_psf": "ESF Cidade Nova",
            "tipo_fila": "ROTINA",
            "itens": [
                {
                    "codigo": "0202020380",
                    "descricao": "GLICOSE",
                    "quantidade": 1,
                }
            ],
        },
        {
            "protocolo": "SL-000003",
            "status": "agendado",
            "paciente_id": 3,
            "paciente_nome": "Pedro Alves",
            "paciente_prontuario": "PR-003",
            "data_agendada": DATA_COLETA,
            "hora_agendada": "08:00",
            "laboratorio_nome": "Laboratório Central",
            "unidade_id": 20,
            "unidade_psf": "ESF Central",
            "itens": [],
        },
    ]

    conteudo = gerar_zip_comprovantes(itens)
    with zipfile.ZipFile(io.BytesIO(conteudo)) as zf:
        nomes = set(zf.namelist())
        assert nomes == {
            "por_psf/esf-cidade-nova/comprovantes/SL-000001_Maria_Silva.pdf",
            "por_psf/esf-cidade-nova/comprovantes/SL-000002_Joao_Souza.pdf",
            "por_psf/esf-central/comprovantes/SL-000003_Pedro_Alves.pdf",
        }
        pdf = zf.read(
            "por_psf/esf-cidade-nova/comprovantes/SL-000001_Maria_Silva.pdf"
        )
        texto = PdfReader(io.BytesIO(pdf)).pages[0].extract_text()
        assert "PREFEITURA MUNICIPAL DE GUAPÉ" in texto
        assert "IDENTIFICAÇÃO DO PACIENTE" in texto
        assert "PROCEDIMENTOS / EXAMES SOLICITADOS" in texto
        assert "HEMOGRAMA COMPLETO" in texto
