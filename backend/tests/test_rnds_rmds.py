"""Testes de integração RNDS (FHIR R4/mTLS) e RMDS (SES-MG).

Cobrem headers obrigatórios, idempotência EHR-ERR866, vínculo CNES/CBO
EHR-ERR906, anti-duplicidade RNDS↔RMDS, pacote ZIP+manifesto SHA-256,
ingestão da devolutiva vinculada ao paciente PEC e RBAC/redação de segredos.
"""

from __future__ import annotations

import io
import json
import time
import zipfile
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.api.v1 import rmds as rmds_api
from app.api.v1 import rnds as rnds_api
from app.core.audit import redigir
from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.cadastros_saude import Medico, UnidadeSaude
from app.models.farmacia import MovimentacaoMedicamento
from app.models.integracoes import (
    IntegrationSettings,
    RmdsDevolutivaEvento,
    RmdsRemessa,
    RndsEnvioLog,
)
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    ItemSolic,
    Laboratorio,
    SolicitacaoMestre,
)
from app.models.tfd import ExameFila, Paciente
from app.models.user import User
from app.services import rmds_service, rnds_service


# --------------------------------------------------------------- fixtures


def _certificado_autoassinado(cn: str = "Guape Teste RNDS") -> tuple[str, str]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    agora = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(nome)
        .issuer_name(nome)
        .public_key(chave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(agora - timedelta(days=1))
        .not_valid_after(agora + timedelta(days=365))
        .sign(chave, hashes.SHA256())
    )
    pem_cert = cert.public_bytes(serialization.Encoding.PEM).decode()
    pem_key = chave.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    ).decode()
    return pem_cert, pem_key


def _pfx_autoassinado(senha: str = "senha123") -> bytes:
    """Gera um PKCS#12 (A1) de teste protegido por senha."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID

    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Guape Teste RNDS A1")])
    agora = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(nome)
        .issuer_name(nome)
        .public_key(chave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(agora - timedelta(days=1))
        .not_valid_after(agora + timedelta(days=365))
        .sign(chave, hashes.SHA256())
    )
    return pkcs12.serialize_key_and_certificates(
        name=b"Guape Teste RNDS A1",
        key=chave,
        cert=cert,
        cas=None,
        encryption_algorithm=serialization.BestAvailableEncryption(
            senha.encode("utf-8")
        ),
    )


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    cert, key = _certificado_autoassinado()
    with Session(engine) as db:
        db.add(
            IntegrationSettings(
                id=1,
                rnds_ambiente="homologacao",
                rnds_identificador_solicitante="BR-SOL-2026-001",
                rnds_cnes_autorizado="2146479",
                rnds_cert_pem=cert,
                rnds_key_pem=key,
                rnds_enviar_resultados_automatico=True,
                rmds_habilitado=True,
                rmds_adesao_status="ativo",
                rmds_termo_adesao="TERMO-2026/001",
                rmds_ponto_focal_titular="Ponto Focal Titular",
                rmds_unidade_regional="SRS Passos",
                rmds_endpoint_url="https://rmds.exemplo.mg.gov.br/api",
                rmds_client_id="cliente-rmds",
                rmds_secret="segredo-rmds",
                rmds_cert_pem=cert,
                rmds_key_pem=key,
                rmds_auth_tipo="token",
            )
        )
        paciente = Paciente(
            id=1,
            nome="MARIA APARECIDA DA SILVA",
            cpf="52998224725",
            cns="703403201915616",
            nascimento=date(1975, 4, 12),
            sexo="FEMININO",
            nome_mae="BENEDITA DA SILVA",
            municipio="Guapé",
            unidade_cnes="2146479",
            codigo_prontuario="PR-10001",
        )
        medico = Medico(
            id=1,
            nome="DR. JOAO CARLOS",
            cpf="11144477735",
            cns="700508575563459",
            cbo_codigo="225142",
            cbo_descricao="MÉDICO CLÍNICO",
            crm="123456",
            ativo=True,
        )
        unidade = UnidadeSaude(
            id=1, nome="UBS CENTRAL", cnes="2146479", ativo=True
        )
        proc = SigtapProcedimento(
            id=1, codigo="0202010120", descricao="HEMOGRAMA COMPLETO", ativo=True
        )
        lab = Laboratorio(id=1, nome="LAB MUNICIPAL", cnes="2146479", ativo=True)
        solicitacao = SolicitacaoMestre(
            id=1,
            codigo_solicitacao="SL-2601-000001",
            paciente_id=1,
            data_agendada=date.today(),
            laboratorio_id=1,
            medico_id=1,
            unidade_saude_id=1,
            status="realizado",
        )
        item = ItemSolic(
            id=1,
            solicitacao_id=1,
            sigtap_id=1,
            quantidade=1,
            observacao="Hemoglobina 13,5 g/dL",
        )
        db.add_all(
            [paciente, medico, unidade, proc, lab, solicitacao, item]
        )
        db.commit()
        yield db


def _bundle(db: Session) -> dict:
    bundle, _, _ = rnds_service.montar_rel_para_solicitacao(db, 1)
    return bundle


class _Resposta:
    def __init__(
        self,
        status_code: int,
        corpo: dict | None = None,
        texto: str = "",
        headers: dict[str, str] | None = None,
    ):
        self.status_code = status_code
        self._corpo = corpo or {}
        self.text = texto or json.dumps(self._corpo)
        self.headers = headers or {}

    def json(self):
        return self._corpo


class _ClienteFake:
    def __init__(self, token_status=200, fhir_status=201, fhir_corpo=None):
        self.token_status = token_status
        self.fhir_status = fhir_status
        self.fhir_corpo = fhir_corpo or {"resourceType": "Bundle", "id": "bundle-1"}
        self.chamadas: list[tuple[str, dict]] = []
        self.fechado = False

    def get(self, url, **kwargs):
        self.chamadas.append((url, kwargs))
        if url.endswith("/token"):
            return _Resposta(
                self.token_status,
                {"access_token": "jwt-token", "expires_in": 1_800_000},
            )
        if url.endswith("/metadata"):
            return _Resposta(
                200,
                {
                    "resourceType": "CapabilityStatement",
                    "fhirVersion": "4.0.1",
                    "software": {"name": "RNDS FHIR R4 TEST Server", "version": "1.0"},
                },
            )
        if "/PractitionerRole/" in url:
            return _Resposta(
                200,
                {
                    "resourceType": "PractitionerRole",
                    "practitioner": {"reference": "Practitioner/700508575563459"},
                    "organization": {"reference": "Organization/2146479"},
                },
            )
        if "/Practitioner/" in url:
            return _Resposta(200, {"resourceType": "Practitioner", "id": "700508575563459"})
        return _Resposta(200, {"ok": True})

    def post(self, url, **kwargs):
        self.chamadas.append((url, kwargs))
        if url.endswith("/token"):
            return _Resposta(self.token_status, {"access_token": "jwt-token", "expires_in": 3600})
        return _Resposta(
            self.fhir_status,
            self.fhir_corpo,
            headers={"Location": "https://rnds.exemplo/fhir/r4/Bundle/bundle-1"},
        )

    def close(self):
        self.fechado = True


# ------------------------------------------------------------------- RNDS


def test_rnds_extrai_certificado_e_chave_de_pfx():
    pfx = _pfx_autoassinado("senha123")
    cert_pem, key_pem, info = rnds_service.extrair_pfx_pem(pfx, "senha123")
    assert cert_pem.startswith("-----BEGIN " + "CERTIFICATE-----")
    assert ("-----BEGIN " + "PRIVATE KEY-----") in key_pem
    assert info["configurado"] is True
    assert info["expirado"] is False
    assert rnds_service._cert_key_compativeis(cert_pem, key_pem)

    # Senha errada não expõe detalhes internos e falha como configuração.
    with pytest.raises(rnds_service.RndsErroConfiguracao):
        rnds_service.extrair_pfx_pem(pfx, "senha-errada")


def test_api_rnds_importa_pfx_e_salva_sem_senha(session: Session):
    pfx = _pfx_autoassinado("senha123")
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user_senha_ok] = lambda: _usuario("cfg_rnds")
    try:
        client = TestClient(app)
        resp = client.post(
            "/api/integracoes/rnds/certificado/pfx",
            files={"file": ("certificado.pfx", pfx, "application/x-pkcs12")},
            data={"senha": "senha123"},
        )
        assert resp.status_code == 200, resp.text
        corpo = resp.json()
        assert corpo["ok"] is True
        assert corpo["cadeia"] == 1
        assert corpo["certificado"]["configurado"] is True
        assert corpo["certificado"]["expirado"] is False

        cfg = session.get(IntegrationSettings, 1)
        assert cfg is not None
        assert "BEGIN CERTIFICATE" in (cfg.rnds_cert_pem or "")
        assert "BEGIN PRIVATE KEY" in (cfg.rnds_key_pem or "")
        # A chave privada não é gravada dentro do campo do certificado.
        assert "PRIVATE KEY" not in (cfg.rnds_cert_pem or "")

        falha = client.post(
            "/api/integracoes/rnds/certificado/pfx",
            files={"file": ("certificado.pfx", pfx, "application/x-pkcs12")},
            data={"senha": "errada"},
        )
        assert falha.status_code == 400
        assert "pfx" in falha.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()


def test_rnds_headers_exatos_e_cns_modulo_11():
    headers = rnds_service.cabecalhos_fhir("abc.def", "703403201915616")
    assert headers["X-Authorization-Server"] == "Bearer abc.def"
    assert headers["Authorization"] == "703403201915616"
    assert headers["Content-Type"] == "application/fhir+json"
    assert headers["Accept"] == "application/fhir+json"

    with pytest.raises(rnds_service.RndsErroValidacao) as exc:
        rnds_service.cabecalhos_fhir("abc", "123")
    assert exc.value.codigo == "EHR-ERR906"


def test_rnds_bundle_fhir_r4_e_identifier_brrnds(session: Session):
    bundle = _bundle(session)
    assert bundle["resourceType"] == "Bundle"
    assert bundle["type"] == "document"
    assert "/BRRNDS-BR-SOL-2026-001" in bundle["identifier"]["system"]
    assert bundle["identifier"]["value"] == "REL-SL-2601-000001"
    # O identificador do solicitante não é o CNES.
    assert "2146479" not in bundle["identifier"]["system"]
    tipos = {e["resource"]["resourceType"] for e in bundle["entry"]}
    assert {"Composition", "Patient", "Organization", "Practitioner", "Observation", "Specimen"} <= tipos
    paciente = next(e["resource"] for e in bundle["entry"] if e["resource"]["resourceType"] == "Patient")
    assert paciente["meta"]["profile"] == [rnds_service.PROFILE_INDIVIDUO]
    assert any(i["value"] == "703403201915616" for i in paciente["identifier"])
    org = next(e["resource"] for e in bundle["entry"] if e["resource"]["resourceType"] == "Organization")
    assert org["identifier"][0]["value"] == "2146479"
    prac = next(e["resource"] for e in bundle["entry"] if e["resource"]["resourceType"] == "Practitioner")
    assert prac["qualification"][0]["code"]["coding"][0]["code"] == "225142"


def test_rnds_validacao_cnes_cbo_ehr_err906(session: Session):
    from app.models.cadastros_saude import Medico

    medico = session.get(Medico, 1)
    medico.cbo_codigo = ""
    session.add(medico)
    session.commit()
    with pytest.raises(rnds_service.RndsErroValidacao) as exc:
        rnds_service.montar_rel_para_solicitacao(session, 1)
    assert exc.value.codigo == "EHR-ERR906"


def test_rnds_token_mtls_get_cache_renovacao_e_envio_idempotente(session: Session, monkeypatch):
    rnds_service.limpar_cache_token()
    cfg = rnds_service.carregar_config(session)
    cliente = _ClienteFake()
    token = rnds_service.obter_token(cfg, client=cliente)
    assert token == "jwt-token"
    # A RNDS autentica por GET + certificado, sem client_id/secret.
    url, kwargs = cliente.chamadas[0]
    assert url.endswith("/token")
    assert "data" not in kwargs and "auth" not in kwargs
    # Segunda chamada usa cache e não refaz GET /token
    antes = len(cliente.chamadas)
    assert rnds_service.obter_token(cfg, client=cliente) == "jwt-token"
    assert len(cliente.chamadas) == antes

    bundle = _bundle(session)
    log = rnds_service.enviar_bundle(
        session, bundle, tipo_recurso="REL", recurso_id=1, paciente_id=1,
        usuario="teste", medico_id=1, client=cliente,
    )
    assert log.status == rnds_service.STATUS_ENVIADO
    assert log.enviado_em is not None
    assert log.rnds_id == "bundle-1"
    assert log.rnds_location.endswith("/Bundle/bundle-1")
    assert log.cns_profissional == "700508575563459"
    assert log.medico_id == 1

    # Cabeçalhos realmente enviados ao FHIR
    url, kwargs = [c for c in cliente.chamadas if "/fhir/r4/Bundle" in c[0]][-1]
    assert kwargs["headers"]["X-Authorization-Server"].startswith("Bearer ")
    assert kwargs["headers"]["Authorization"] == "700508575563459"
    assert kwargs["headers"]["Content-Type"] == "application/fhir+json"

    with pytest.raises(rnds_service.RndsErroDuplicidade) as exc:
        rnds_service.enviar_bundle(
            session, bundle, tipo_recurso="REL", recurso_id=1, paciente_id=1,
            usuario="teste", client=cliente,
        )
    assert exc.value.codigo == "EHR-ERR866"
    # Nenhuma segunda chamada FHIR do mesmo bundle
    assert len([c for c in cliente.chamadas if "/fhir/r4/Bundle" in c[0]]) == 1


def test_rnds_expiracao_token_aceita_expires_in_em_milissegundos():
    agora = time.time()
    expira = rnds_service._expiracao_token("jwt-sem-exp", 1_800_000)
    assert agora + 1700 < expira < agora + 1900


def test_rnds_extrai_cpf_do_titular_do_ecpf():
    cert, _ = _certificado_autoassinado("FULANO DE TAL:12345678909")
    assert rnds_service._cpf_titular_certificado(cert) == "12345678909"
    cert_pj, _ = _certificado_autoassinado("EMPRESA LTDA:12345678000199")
    assert rnds_service._cpf_titular_certificado(cert_pj) == ""


def test_rnds_resolver_recusa_profissional_de_outro_titular(session: Session):
    from dataclasses import replace

    cert, _ = _certificado_autoassinado("OUTRO TITULAR:12345678909")
    cfg = replace(rnds_service.carregar_config(session), cert_pem=cert)
    with pytest.raises(rnds_service.RndsErroValidacao) as exc:
        rnds_service.resolver_cns_profissional(session, 1, cfg=cfg)
    assert exc.value.codigo == "EHR-ERR906"
    assert "titular do certificado" in exc.value.mensagem


def test_rnds_testar_conexao_consulta_metadata(session: Session, monkeypatch):
    rnds_service.limpar_cache_token()
    cliente = _ClienteFake()
    monkeypatch.setattr(rnds_service, "_novo_http_client", lambda cfg: cliente)
    resultado = rnds_service.testar_conexao(session)
    assert resultado["ok"] is True
    assert resultado["metadata_ok"] is True
    assert "RNDS FHIR R4 TEST Server" in resultado["servidor"]
    assert resultado["token_obtido"] is True
    assert resultado["profissional_verificado"] is True
    assert resultado["vinculo_verificado"] is True
    urls = [c[0] for c in cliente.chamadas]
    assert any(u.endswith("/token") for u in urls)
    assert any(u.endswith("/fhir/r4/metadata") for u in urls)
    assert any("/PractitionerRole/700508575563459-2146479" in u for u in urls)
    assert not any("/fhir/r4/Bundle" in u for u in urls)


def test_rnds_operation_outcome_vira_erro_validacao(session: Session):
    rnds_service.limpar_cache_token()
    cliente = _ClienteFake(
        fhir_status=422,
        fhir_corpo={
            "resourceType": "OperationOutcome",
            "issue": [
                {"severity": "error", "code": "invalid", "diagnostics": "CNES inválido (EHR-ERR906)"}
            ],
        },
    )
    bundle = _bundle(session)
    with pytest.raises(rnds_service.RndsErroRejeicao):
        rnds_service.enviar_bundle(
            session, bundle, tipo_recurso="REL", recurso_id=1, paciente_id=1,
            usuario="teste", client=cliente,
        )
    log = session.exec(select(RndsEnvioLog).order_by(RndsEnvioLog.id.desc())).first()
    assert log.status == rnds_service.STATUS_ERRO_VALIDACAO
    assert "EHR-ERR906" in log.operation_outcome


def test_rnds_enfileirar_resultado_automatico(session: Session):
    log = rnds_service.enfileirar_resultado_laboratorial(session, 1, usuario="sistema")
    assert log is not None
    assert log.status == rnds_service.STATUS_PENDENTE
    assert log.tipo_recurso == "REL"
    assert log.medico_id == 1
    assert log.cns_profissional == ""  # CNS só é resolvido no envio
    # Idempotente: não duplica fila
    assert rnds_service.enfileirar_resultado_laboratorial(session, 1) is None


# ------------------------------------------------------------------- RMDS


def _competencia() -> str:
    return date.today().strftime("%Y-%m")


def test_rmds_anti_duplicidade_nao_reenvia_rel_da_rnds(session: Session):
    session.add(
        ExameFila(
            id=10,
            paciente_id=1,
            exame="HEMOGRAMA COMPLETO",
            especialidade="LABORATORIAL",
            data_pedido=date.today(),
            status="realizado",
            medico_id=1,
            unidade_saude_id=1,
            unidade_nome="UBS CENTRAL",
            medico_nome="DR. JOAO CARLOS",
            ativo=True,
        )
    )
    session.add(
        SolicitacaoMestre(
            id=2,
            codigo_solicitacao="SL-2601-000002",
            paciente_id=1,
            data_agendada=date.today(),
            laboratorio_id=1,
            medico_id=1,
            unidade_saude_id=1,
            status="realizado",
            origem_fila_id=10,
        )
    )
    session.add(
        RndsEnvioLog(
            tipo_recurso="REL",
            recurso_id=2,
            paciente_id=1,
            bundle_identifier="SYS|UNICO",
            status=rnds_service.STATUS_ENVIADO,
        )
    )
    session.commit()

    registros, resumo = rmds_service.coletar_registros(
        session, _competencia(), ["encaminhamentos"]
    )
    assert all(r["origem_rnds"] is True for r in registros)
    assert resumo["ignorados_rnds"] >= 1
    assert resumo["coletados"] == 0


def test_rmds_pacote_zip_manifesto_e_sha256(session: Session):
    session.add(
        MovimentacaoMedicamento(
            medicamento_id=1,
            medicamento_nome="LOSARTANA 50MG",
            tipo="SAIDA_DISPENSACAO",
            quantidade=30,
            paciente_nome="MARIA APARECIDA DA SILVA",
            paciente_cpf="52998224725",
            paciente_cns="703403201915616",
            created_at=datetime.utcnow(),
        )
    )
    session.commit()
    conteudo, remessa, resumo = rmds_service.gerar_pacote(
        session, _competencia(), ["farmacia"], usuario="teste"
    )
    assert isinstance(remessa, RmdsRemessa)
    assert remessa.sha256 == resumo["sha256"]
    assert remessa.tamanho_bytes == len(conteudo)
    with zipfile.ZipFile(io.BytesIO(conteudo)) as zf:
        nomes = set(zf.namelist())
        assert {"dados.json", "registros.csv", "manifest.json"} == nomes
        manifesto = json.loads(zf.read("manifest.json"))
        dados = json.loads(zf.read("dados.json"))
        assert manifesto["sha256_manifesto"]
        assert {a["nome"] for a in manifesto["arquivos"]} == {"dados.json", "registros.csv"}
        assert dados["politica_anti_duplicidade"]["ignorar_ja_enviado_rnds"] is True
        assert dados["resolucao"] == "SES/MG nº 11.569/2026"
        for arq in manifesto["arquivos"]:
            import hashlib

            assert hashlib.sha256(zf.read(arq["nome"])).hexdigest() == arq["sha256"]


def test_rmds_devolutiva_vincula_paciente_pec_sem_duplicar(session: Session):
    payload = {
        "origem": "RMDS",
        "evento": "consulta_especializada",
        "chave_externa": "RMDS-EVT-001",
        "cpf": "52998224725",
        "cns": "703403201915616",
        "tipo_evento": "consulta_especializada",
        "data_evento": date.today().isoformat(),
        "estabelecimento": "HOSPITAL REGIONAL PASSO",
        "municipio": "Passos",
        "profissional": "DRA. ANA",
        "descricao": "Consulta cardiológica realizada",
    }
    antes = len(session.exec(select(Paciente)).all())
    resultado = rmds_service.receber_devolutiva(session, payload, usuario="teste")
    assert resultado["vinculados"] == 1
    evento = session.exec(select(RmdsDevolutivaEvento)).first()
    assert evento.paciente_id == 1
    assert evento.status == "vinculado"
    assert len(session.exec(select(Paciente)).all()) == antes

    # Reingestão idempotente pela chave externa
    rmds_service.receber_devolutiva(session, payload, usuario="teste")
    assert len(session.exec(select(RmdsDevolutivaEvento)).all()) == 1

    linha = rmds_service.linha_tempo_paciente(session, 1)
    assert linha["total"] == 1
    assert linha["eventos"][0]["tipo_evento"] == "consulta_especializada"


def test_rmds_devolutiva_sem_paciente_nao_cria_cadastro(session: Session):
    payload = {
        "chave_externa": "RMDS-EVT-ORFAO",
        "cpf": "12345678909",
        "tipo_evento": "internacao",
        "data_evento": date.today().isoformat(),
    }
    antes = len(session.exec(select(Paciente)).all())
    resultado = rmds_service.receber_devolutiva(session, payload, usuario="teste")
    assert resultado["nao_vinculados"] == 1
    assert len(session.exec(select(Paciente)).all()) == antes


def test_rmds_hash_integridade_invalido_rejeita(session: Session):
    with pytest.raises(ValueError):
        rmds_service.receber_devolutiva(
            session,
            {"chave_externa": "X", "hash_integridade": "invalido", "cpf": "52998224725"},
            usuario="teste",
        )


# ------------------------------------------------------------ RBAC e LGPD


def _usuario(telas: str) -> User:
    return User(
        id=99,
        username="op_teste",
        password_hash="x",
        nome="Operador Teste",
        telas=telas,
        acoes="{}",
        is_superuser=False,
        is_active=True,
        must_change_password=False,
    )


def test_rbac_rnds_e_rmds_sem_permissao(session: Session):
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user_senha_ok] = lambda: _usuario("tfd_exames")
    try:
        client = TestClient(app)
        assert client.get("/api/integracoes/rnds/prontidao").status_code == 403
        assert client.get("/api/integracoes/rmds").status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_rbac_rmds_com_permissao(session: Session):
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user_senha_ok] = lambda: _usuario("cfg_rmds")
    try:
        client = TestClient(app)
        resp = client.get("/api/integracoes/rmds")
        assert resp.status_code == 200
        corpo = resp.json()
        assert corpo["rmds_adesao_status"] == "ativo"
        assert "rmds_secret" not in corpo
        assert "rmds_cert_pem" not in corpo
        assert "rmds_key_pem" not in corpo
        assert corpo["rmds_secret_configurado"] is True
    finally:
        app.dependency_overrides.clear()


def test_auditoria_redige_segredos_rnds_rmds():
    red = redigir(
        {
            "rnds_secret": "a",
            "rnds_key_pem": "b",
            "rmds_secret": "c",
            "rmds_cert_pem": "d",
            "cpf": "52998224725",
        }
    )
    assert red["rnds_secret"] == "***"
    assert red["rnds_key_pem"] == "***"
    assert red["rmds_secret"] == "***"
    assert red["rmds_cert_pem"] == "***"
    assert red["cpf"].startswith("529")
