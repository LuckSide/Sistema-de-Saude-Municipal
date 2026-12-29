"""Testes das telas/API do REL (RNDS) e do mapeamento LOINC/GAL no SIGTAP."""

from __future__ import annotations

from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.cadastros_saude import Medico, UnidadeSaude
from app.models.integracoes import IntegrationSettings
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import ItemSolic, Laboratorio, SolicitacaoMestre
from app.models.tfd import Paciente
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
        db.add(
            IntegrationSettings(
                id=1,
                rnds_ambiente="producao",
                rnds_identificador_solicitante="64998",
                rnds_enviar_resultados_automatico=False,
            )
        )
        db.add(
            Paciente(
                id=1,
                nome="MARIA APARECIDA DA SILVA",
                cpf="52998224725",
                cns="703403201915616",
                nascimento=date(1975, 4, 12),
                sexo="FEMININO",
                municipio="Guapé",
            )
        )
        db.add(
            Medico(
                id=1,
                nome="DR. JOAO CARLOS",
                cpf="11144477735",
                cns="700508575563459",
                cbo_codigo="225142",
                cbo_descricao="MÉDICO CLÍNICO",
                ativo=True,
            )
        )
        db.add(
            UnidadeSaude(
                id=1,
                nome="UBS CENTRAL",
                cnes="2146479",
                cnpj="18239616000185",
                ativo=True,
            )
        )
        db.add(
            Laboratorio(
                id=1,
                nome="LAB MUNICIPAL",
                cnes="2146479",
                cnpj="11222333000181",
                responsavel_tecnico_cns="700508575563459",
                ativo=True,
            )
        )
        db.add(
            SigtapProcedimento(
                id=1,
                codigo="0202010120",
                descricao="HEMOGRAMA COMPLETO",
                subgrupo_codigo="0202",
                instrumento="BPA-C",
                complexidade="MC",
                ativo=True,
            )
        )
        db.add(
            SolicitacaoMestre(
                id=1,
                codigo_solicitacao="SL-2601-000001",
                paciente_id=1,
                data_agendada=date(2026, 1, 10),
                laboratorio_id=1,
                medico_id=1,
                unidade_saude_id=1,
                status="realizado",
                coletado_em=datetime(2026, 1, 10, 7, 30),
            )
        )
        db.add(
            ItemSolic(
                id=1,
                solicitacao_id=1,
                sigtap_id=1,
                quantidade=1,
            )
        )
        db.commit()
        yield db


def _superuser() -> User:
    return User(
        id=1,
        username="admin_rel",
        password_hash="x",
        nome="Admin REL",
        telas="lab,integracoes",
        acoes="{}",
        is_superuser=True,
        is_active=True,
        must_change_password=False,
    )


def _client(session: Session) -> TestClient:
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user_senha_ok] = _superuser
    return TestClient(app)


def test_rel_catalogo_oficial_e_salvamento_estruturado(session: Session):
    client = _client(session)
    try:
        resp = client.get("/api/exames/rel/catalogo")
        assert resp.status_code == 200, resp.text
        cat = resp.json()
        assert any(c["codigo"] == "A90" for c in cat["cids"])
        assert any(c["codigo"] == "80619-0" for c in cat["loinc"])
        assert any(c["codigo"] == "DENGM" for c in cat["gal"])
        assert any(a["codigo"] == "SGHEM" for a in cat["amostras"])
        assert any(p["codigo"] == "09" for p in cat["patogenos"])

        pend = client.get("/api/exames/solicitacoes/1/rel")
        assert pend.status_code == 200, pend.text
        assert any("CID" in p for p in pend.json()["pendencias"])
        assert any("LOINC/GAL" in p for p in pend.json()["pendencias"])

        # Mapeia o procedimento para LOINC/GAL pelo SIGTAP.
        put_proc = client.put(
            "/api/lab/sigtap/1",
            json={
                "codigo": "0202010120",
                "descricao": "HEMOGRAMA COMPLETO",
                "complexidade": "MC",
                "instrumento": "BPA-C",
                "loinc_codigo": "80619-0",
                "gal_codigo": "DENGM",
            },
        )
        assert put_proc.status_code == 200, put_proc.text
        assert put_proc.json()["loinc_codigo"] == "80619-0"
        assert put_proc.json()["gal_codigo"] == "DENGM"

        salvo = client.put(
            "/api/exames/solicitacoes/1/rel",
            json={
                "cid_suspeita_codigo": "A90",
                "resultado_em": "2026-01-10T15:30:00",
                "itens": [
                    {
                        "item_id": 1,
                        "resultado_tipo": "qualitativo",
                        "resultado_qualitativo_sistema": (
                            "http://www.saude.gov.br/fhir/r4/CodeSystem/BRTipoResultadoDTNT"
                        ),
                        "resultado_qualitativo_codigo": "2",
                        "metodo_analise": "Imunocromatografia",
                        "faixa_referencia": "Não detectável",
                        "tipo_amostra_sistema": (
                            "http://www.saude.gov.br/fhir/r4/CodeSystem/BRTipoAmostraGAL"
                        ),
                        "tipo_amostra_codigo": "SGHEM",
                        "patogeno_codigo": "09",
                        "observacao": "Amostra dentro do prazo.",
                    }
                ],
            },
        )
        assert salvo.status_code == 200, salvo.text
        corpo = salvo.json()
        assert corpo["cid_suspeita_codigo"] == "A90"
        assert corpo["cid_suspeita_descricao"].startswith("Dengue")
        assert corpo["pendencias"] == []
        assert corpo["itens"][0]["resultado_qualitativo_codigo"] == "2"

        # O que foi salvo pela tela gera um Bundle REL válido (sem enviar ao RNDS).
        from app.services import rnds_service

        bundle, _, _ = rnds_service.montar_rel_para_solicitacao(session, 1)
        assert {e["resource"]["resourceType"] for e in bundle["entry"]} == {
            "Composition",
            "Condition",
            "Observation",
            "Specimen",
        }
        obs = next(
            e["resource"]
            for e in bundle["entry"]
            if e["resource"]["resourceType"] == "Observation"
        )
        assert obs["valueCodeableConcept"]["coding"][0]["code"] == "2"
        assert obs["method"]["text"] == "Imunocromatografia"
        assert obs["referenceRange"][0]["text"] == "Não detectável"
        assert obs["extension"][0]["valueCodeableConcept"]["coding"][0]["code"] == "09"
    finally:
        app.dependency_overrides.clear()


def test_rel_recusa_cid_e_codigos_fora_do_ig(session: Session):
    client = _client(session)
    try:
        # CID fora da VS BRTerminologiaSuspeitaDiagnostica
        r = client.put(
            "/api/exames/solicitacoes/1/rel",
            json={"cid_suspeita_codigo": "E11", "itens": []},
        )
        assert r.status_code == 400
        assert "BRTerminologiaSuspeitaDiagnostica" in r.json()["detail"]

        # LOINC inválido no cadastro SIGTAP
        r2 = client.put(
            "/api/lab/sigtap/1",
            json={
                "codigo": "0202010120",
                "descricao": "HEMOGRAMA COMPLETO",
                "complexidade": "MC",
                "instrumento": "BPA-C",
                "loinc_codigo": "INVALIDO",
            },
        )
        assert r2.status_code == 400
        assert "BRNomeExameLOINC" in r2.json()["detail"]

        # Amostra fora do ValueSet no salvamento do REL
        r3 = client.put(
            "/api/exames/solicitacoes/1/rel",
            json={
                "cid_suspeita_codigo": "A90",
                "itens": [
                    {
                        "item_id": 1,
                        "resultado_tipo": "qualitativo",
                        "tipo_amostra_codigo": "NAOEXISTE",
                    }
                ],
            },
        )
        assert r3.status_code == 400
        assert "BRTipoAmostra" in r3.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_envio_automatico_rnds_desligado_por_padrao():
    assert IntegrationSettings().rnds_enviar_resultados_automatico is False
