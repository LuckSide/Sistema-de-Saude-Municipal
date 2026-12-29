"""Integração RNDS (Rede Nacional de Dados em Saúde) — FHIR R4 sobre mTLS.

Centraliza:

* resolução de configuração (banco administrativo > variáveis de ambiente);
* validação do certificado ICP-Brasil e da chave privada PEM;
* obtenção/cache/renovação do ``access_token`` JWT no EHR Auth;
* cabeçalhos obrigatórios dos EHR Services
  (``X-Authorization-Server``, ``Authorization`` e ``Content-Type``);
* construção de Bundles FHIR R4 (REL, RAC e RIRA) a partir do cadastro
  unificado do PEC (Paciente/Profissional/Estabelecimento);
* fila e trilha de auditoria (``RndsEnvioLog``) com idempotência
  (``EHR-ERR866``) e validação de vínculo CNES/CBO (``EHR-ERR906``).

Nenhum segredo é logado ou retornado por este módulo.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import ssl
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any
from uuid import uuid4

from sqlmodel import Session, select

from app.services.validacoes import so_digitos, valida_cnes, valida_cns
from app.services import rel_catalogo

logger = logging.getLogger("rnds")

# ---------------------------------------------------------------- constantes

AMBIENTES = ("homologacao", "producao")

URLS_AUTH = {
    "homologacao": "https://ehr-auth-hmg.saude.gov.br/api",
    "producao": "https://ehr-auth.saude.gov.br/api",
}
URLS_SERVICES = {
    "homologacao": "https://ehr-services-hmg.saude.gov.br/api",
    "producao": "https://mg-ehr-services.saude.gov.br/api",
}

NOMING_SYSTEM_BASE = "http://www.saude.gov.br/fhir/r4/NamingSystem"
PROFILE_INDIVIDUO = "http://www.saude.gov.br/fhir/r4/StructureDefinition/BRIndividuo-1.0"
PROFILE_ESTABELECIMENTO = (
    "http://www.saude.gov.br/fhir/r4/StructureDefinition/BREstabelecimentoSaude-1.0"
)
PROFILE_PROFISSIONAL = (
    "http://www.saude.gov.br/fhir/r4/StructureDefinition/BRProfissional-1.0"
)

# --- REL (IG REL v1.0.0): perfis, CodeSystems e referências lógicas ----------
# O Bundle oficial contém apenas Composition, Condition, Observation e
# Specimen. Patient/Practitioner/Organization NÃO entram no documento:
# sujeito/autor/executores são referências lógicas por identificador
# (CNS, CNES, CNPJ), como no exemplo example-bundle-rel-loinc do IG.
PROFILE_REL_COMPOSITION = (
    "http://www.saude.gov.br/fhir/r4/StructureDefinition/"
    "BRResultadoExameLaboratorial-3.2.1"
)
PROFILE_REL_CONDICAO = (
    "http://www.saude.gov.br/fhir/r4/StructureDefinition/BRCondicaoSaude"
)
PROFILE_REL_OBSERVATION = (
    "http://www.saude.gov.br/fhir/r4/StructureDefinition/"
    "BRDiagnosticoLaboratorioClinico-3.2.1"
)
PROFILE_REL_SPECIMEN = (
    "http://www.saude.gov.br/fhir/r4/StructureDefinition/BRAmostraBiologica-1.0"
)
CS_REL_TIPO_DOCUMENTO = "http://www.saude.gov.br/fhir/r4/CodeSystem/BRTipoDocumento"
CS_REL_CID10 = "http://www.saude.gov.br/fhir/r4/CodeSystem/BRCID10"
CS_REL_CATEGORIA = "http://www.saude.gov.br/fhir/r4/CodeSystem/BRSubgrupoTabelaSUS"
CS_REL_LOINC = "http://www.saude.gov.br/fhir/r4/CodeSystem/BRNomeExameLOINC"
CS_REL_GAL = "http://www.saude.gov.br/fhir/r4/CodeSystem/BRNomeExameGAL"
CS_REL_PATOGENO = "http://www.saude.gov.br/fhir/r4/CodeSystem/BRTerminologiaPatogeno"
EXT_REL_PATOGENO = "http://www.saude.gov.br/fhir/r4/StructureDefinition/BRPatogeno"
SISTEMA_ESTABELECIMENTO = (
    "http://www.saude.gov.br/fhir/r4/StructureDefinition/BREstabelecimentoSaude-1.0"
)
SISTEMA_PESSOA_JURIDICA = (
    "http://www.saude.gov.br/fhir/r4/StructureDefinition/"
    "BRPessoaJuridicaProfissionalLiberal-1.0"
)
SISTEMA_LOTACAO_PROFISSIONAL = (
    "http://www.saude.gov.br/fhir/r4/StructureDefinition/BRLotacaoProfissional-1.0"
)

# CIDs admitidos na VS BRTerminologiaSuspeitaDiagnostica (Condition.code do
# REL): conjunto fechado de arboviroses e doenças investigáveis. Exames de
# rotina sem CID elegível NÃO se enquadram no REL.
CIDS_REL_ELEGIVEIS = {
    "A00", "A009", "A37", "A369", "A379", "A90", "A920", "A923", "A928",
    "A930", "A938", "A95", "A950", "A951", "A959", "B01", "B03", "B04",
    "B05", "B059", "B06", "B15", "B16", "B171", "B172", "B19", "B20",
    "B24", "B342", "B974", "J10", "J11", "P350", "Z114",
}  # mantido para compatibilidade; a validação usa rel_catalogo

STATUS_PENDENTE = "PENDENTE"
STATUS_ENVIADO = "ENVIADO"
STATUS_ERRO_VALIDACAO = "ERRO_VALIDACAO"
STATUS_REJEITADO = "REJEITADO_RNDS"
STATUS_ERRO_TRANSPORTE = "ERRO_TRANSPORTE"

_TOKEN_CACHE: dict[str, tuple[str, float]] = {}
_TOKEN_LOCK = threading.Lock()
_RENOVAR_ANTES_SEGUNDOS = 90


# ------------------------------------------------------------------ exceções


class RndsErro(Exception):
    def __init__(self, mensagem: str, *, codigo: str = "", http_status: int = 0):
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.codigo = codigo
        self.http_status = http_status


class RndsErroConfiguracao(RndsErro):
    pass


class RndsErroValidacao(RndsErro):
    pass


class RndsErroRejeicao(RndsErro):
    pass


class RndsErroDuplicidade(RndsErro):
    pass


# ---------------------------------------------------------------- configuração


@dataclass(frozen=True)
class RndsConfig:
    ambiente: str
    cert_pem: str
    key_pem: str
    auth_url: str
    services_url: str
    identificador_solicitante: str = ""

    @property
    def token_url(self) -> str:
        return f"{self.auth_url.rstrip('/')}/token"

    @property
    def fhir_base(self) -> str:
        return f"{self.services_url.rstrip('/')}/fhir/r4"


def _campo(conf: Any, nome: str, padrao: str = "") -> str:
    return (getattr(conf, nome, None) or padrao or "").strip()


def carregar_config(db: Session | None = None) -> RndsConfig:
    """Resolve configuração RNDS: administração (banco) prevalece sobre env."""
    conf = None
    if db is not None:
        from app.models.integracoes import IntegrationSettings

        conf = db.exec(
            select(IntegrationSettings).where(IntegrationSettings.id == 1)
        ).first()

    ambiente = (
        _campo(conf, "rnds_ambiente") or os.getenv("RNDS_AMBIENTE", "homologacao")
    ).strip().lower()
    if ambiente not in AMBIENTES:
        ambiente = "homologacao"

    cert_pem = _campo(conf, "rnds_cert_pem") or os.getenv("RNDS_CERT_PEM", "")
    key_pem = _campo(conf, "rnds_key_pem") or os.getenv("RNDS_KEY_PEM", "")
    identificador_solicitante = _campo(
        conf, "rnds_identificador_solicitante"
    ) or os.getenv("RNDS_IDENTIFICADOR_SOLICITANTE", "")

    auth_url = (
        _campo(conf, "rnds_auth_url")
        or os.getenv("RNDS_AUTH_URL", "").strip()
        or URLS_AUTH[ambiente]
    )
    services_url = (
        _campo(conf, "rnds_services_url")
        or os.getenv("RNDS_SERVICES_URL", "").strip()
        or URLS_SERVICES[ambiente]
    )

    return RndsConfig(
        ambiente=ambiente,
        cert_pem=cert_pem.strip(),
        key_pem=key_pem.strip(),
        auth_url=auth_url,
        services_url=services_url,
        identificador_solicitante=identificador_solicitante.strip(),
    )


# ------------------------------------------------------- certificado e mTLS


def _normalizar_pem(pem: str) -> str:
    """Aceita PEM com quebras reais, ``\\n`` literais ou blob colado."""
    texto = (pem or "").strip()
    if "\\n" in texto and "\n" not in texto:
        texto = texto.replace("\\n", "\n")
    return texto


def info_certificado(pem: str) -> dict[str, Any]:
    """Valida e resume o certificado X.509 (nunca retorna a chave privada)."""
    texto = _normalizar_pem(pem)
    if not texto:
        return {"configurado": False}
    try:
        from cryptography import x509
        from cryptography.hazmat.backends import default_backend

        cert = x509.load_pem_x509_certificate(texto.encode(), default_backend())
        agora = datetime.now(timezone.utc)
        ini = (
            cert.not_valid_before_utc
            if hasattr(cert, "not_valid_before_utc")
            else cert.not_valid_before.replace(tzinfo=timezone.utc)
        )
        fim = (
            cert.not_valid_after_utc
            if hasattr(cert, "not_valid_after_utc")
            else cert.not_valid_after.replace(tzinfo=timezone.utc)
        )
        dias = (fim - agora).days
        return {
            "configurado": True,
            "subject": cert.subject.rfc4514_string()[:200],
            "issuer": cert.issuer.rfc4514_string()[:200],
            "valido_de": ini.date().isoformat(),
            "valido_ate": fim.date().isoformat(),
            "dias_restantes": dias,
            "expirado": dias < 0,
        }
    except Exception:
        return {"configurado": True, "ilegivel": True, "expirado": False}


def validar_chave_privada(key_pem: str) -> bool:
    texto = _normalizar_pem(key_pem)
    if not texto:
        return False
    try:
        from cryptography.hazmat.backends import default_backend
        from cryptography.hazmat.primitives import serialization

        serialization.load_pem_private_key(
            texto.encode(), password=None, backend=default_backend()
        )
        return True
    except Exception:
        return False


def _cert_key_compativeis(cert_pem: str, key_pem: str) -> bool:
    """Confere se a chave privada corresponde ao certificado (evita mTLS quebrado)."""
    try:
        from cryptography import x509
        from cryptography.hazmat.backends import default_backend
        from cryptography.hazmat.primitives import serialization

        cert = x509.load_pem_x509_certificate(
            _normalizar_pem(cert_pem).encode(), default_backend()
        )
        chave = serialization.load_pem_private_key(
            _normalizar_pem(key_pem).encode(), password=None, backend=default_backend()
        )
        return cert.public_key().public_numbers() == chave.public_key().public_numbers()
    except Exception:
        return False


def extrair_pfx_pem(conteudo: bytes, senha: str) -> tuple[str, str, dict[str, Any]]:
    """Extrai certificado + chave de um arquivo PKCS#12 (.pfx/.p12).

    Certificados A1 da ICP-Brasil são distribuídos nesse formato, com senha.
    O mTLS da RNDS precisa do par em PEM sem senha, então convertemos aqui e
    devolvemos ``(cert_pem, key_pem, info)``. A cadeia intermediária, quando
    presente, acompanha o certificado no mesmo PEM.
    """
    if not conteudo:
        raise RndsErroConfiguracao("Arquivo .pfx vazio.")
    try:
        from cryptography.hazmat.primitives.serialization import (
            Encoding,
            NoEncryption,
            PrivateFormat,
            pkcs12,
        )

        senha_bytes = senha.encode("utf-8") if senha else b""
        chave, cert, adicionais = pkcs12.load_key_and_certificates(
            conteudo, senha_bytes
        )
    except ImportError:
        raise RndsErroConfiguracao(
            "Suporte a PKCS#12 indisponível no servidor (instale 'cryptography')."
        )
    except Exception:
        raise RndsErroConfiguracao(
            "Não foi possível abrir o .pfx. Verifique a senha e se o arquivo é "
            "um certificado A1 válido (.pfx/.p12)."
        )

    if chave is None or cert is None:
        raise RndsErroConfiguracao(
            "O .pfx não contém certificado e chave privada no mesmo arquivo."
        )

    cert_pem = cert.public_bytes(Encoding.PEM).decode("ascii")
    if adicionais:
        cert_pem += "".join(
            c.public_bytes(Encoding.PEM).decode("ascii") for c in adicionais
        )
    try:
        key_pem = chave.private_bytes(
            Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
        ).decode("ascii")
    except Exception:
        raise RndsErroConfiguracao(
            "Não foi possível converter a chave privada do .pfx para PEM."
        )

    if not _cert_key_compativeis(cert_pem, key_pem):
        raise RndsErroConfiguracao(
            "O certificado e a chave privada do .pfx não correspondem entre si."
        )

    info = info_certificado(cert_pem)
    if not info.get("configurado") or info.get("ilegivel"):
        raise RndsErroConfiguracao("Certificado do .pfx ilegível.")
    if info.get("expirado"):
        raise RndsErroConfiguracao(
            "O certificado do .pfx está expirado. Use um certificado válido."
        )
    return cert_pem, key_pem, info


def construir_contexto_ssl(cfg: RndsConfig) -> ssl.SSLContext:
    """Cria SSLContext com verificação do servidor e certificado cliente (two-way SSL)."""
    cert = _normalizar_pem(cfg.cert_pem)
    key = _normalizar_pem(cfg.key_pem)
    if not cert or not key:
        raise RndsErroConfiguracao(
            "Certificado e chave privada PEM são obrigatórios para mTLS (two-way SSL)."
        )
    info = info_certificado(cert)
    if not info.get("configurado") or info.get("ilegivel"):
        raise RndsErroConfiguracao("Certificado X.509 ilegível. Envie um PEM válido.")
    if info.get("expirado"):
        raise RndsErroConfiguracao("Certificado X.509 expirado. Renove antes de conectar.")
    if not validar_chave_privada(key):
        raise RndsErroConfiguracao(
            "Chave privada PEM inválida ou protegida por senha (envie sem senha)."
        )
    if not _cert_key_compativeis(cert, key):
        raise RndsErroConfiguracao(
            "A chave privada não corresponde ao certificado apresentado."
        )

    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED

    cert_path = key_path = ""
    try:
        with tempfile.NamedTemporaryFile(
            "w", suffix=".pem", delete=False, encoding="utf-8"
        ) as fc:
            fc.write(cert + "\n")
            cert_path = fc.name
        with tempfile.NamedTemporaryFile(
            "w", suffix=".key", delete=False, encoding="utf-8"
        ) as fk:
            fk.write(key + "\n")
            key_path = fk.name
        try:
            os.chmod(cert_path, 0o600)
            os.chmod(key_path, 0o600)
        except Exception:
            pass
        ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)
    finally:
        for caminho in (cert_path, key_path):
            if caminho:
                try:
                    os.unlink(caminho)
                except Exception:
                    pass
    return ctx


def _novo_http_client(cfg: RndsConfig):
    from app.services.http_client import HttpClient

    return HttpClient(ssl_context=construir_contexto_ssl(cfg), timeout=20.0)


# -------------------------------------------------------------- token / auth


def _chave_cache_token(cfg: RndsConfig) -> str:
    """Cache isolado por ambiente + certificado (evita reutilizar token de outro e-CPF)."""
    impressao = hashlib.sha256(_normalizar_pem(cfg.cert_pem).encode("utf-8")).hexdigest()[:16]
    return f"{cfg.ambiente}:{impressao}"


def _expiracao_token(access_token: str, expires_in: Any = None) -> float:
    """Calcula o instante de expiração do JWT.

    A RNDS devolve ``expires_in`` em **milissegundos** (ex.: ``1800000`` para
    30 minutos) no token de produção. Quando o JWT traz ``exp``, ele é a fonte
    de verdade; só então usamos ``expires_in`` convertendo ms para segundos.
    """
    try:
        import jwt

        payload = jwt.decode(access_token, options={"verify_signature": False})
        exp = payload.get("exp")
        if exp:
            return float(exp)
    except Exception:
        pass
    if expires_in:
        try:
            valor = float(expires_in)
            # expires_in > 24h só faz sentido em milissegundos.
            if valor > 86400:
                valor = valor / 1000.0
            return time.time() + max(valor, 60.0)
        except Exception:
            pass
    return time.time() + 300


def obter_token(
    cfg: RndsConfig, *, client: Any = None, force: bool = False
) -> str:
    """Obtém/cacheia o JWT do EHR Auth via mTLS (GET, sem client_id/secret).

    O credenciamento da RNDS autentica exclusivamente pelo certificado
    ICP-Brasil apresentado no handshake mTLS: não há ``client_id``/``secret``.
    """
    chave = _chave_cache_token(cfg)
    if not force:
        with _TOKEN_LOCK:
            cache = _TOKEN_CACHE.get(chave)
        if cache and cache[1] - _RENOVAR_ANTES_SEGUNDOS > time.time():
            return cache[0]

    proprio = client is None
    http = client or _novo_http_client(cfg)
    try:
        resposta = http.get(
            cfg.token_url,
            headers={"Accept": "application/json"},
        )
        if resposta.status_code >= 400:
            raise RndsErroConfiguracao(
                "EHR Auth recusou a autenticação "
                f"(HTTP {resposta.status_code}). Verifique o certificado mTLS e o ambiente."
            )
        try:
            corpo = resposta.json()
        except Exception:
            raise RndsErroConfiguracao("EHR Auth retornou resposta inválida (não JSON).")
        token = str(corpo.get("access_token") or "").strip()
        if not token:
            raise RndsErroConfiguracao("EHR Auth não retornou access_token.")
        expira = _expiracao_token(token, corpo.get("expires_in"))
        with _TOKEN_LOCK:
            _TOKEN_CACHE[chave] = (token, expira)
        return token
    finally:
        if proprio:
            try:
                http.close()
            except Exception:
                pass


def limpar_cache_token() -> None:
    with _TOKEN_LOCK:
        _TOKEN_CACHE.clear()


def _cpf_titular_certificado(cert_pem: str) -> str:
    """Extrai o CPF do titular de um e-CPF (vazio para e-CNPJ/ilegível).

    O CN dos certificados ICP-Brasil de pessoa física termina em ``:CPF``.
    """
    texto = _normalizar_pem(cert_pem)
    if not texto:
        return ""
    try:
        from cryptography import x509
        from cryptography.hazmat.backends import default_backend

        cert = x509.load_pem_x509_certificate(texto.encode(), default_backend())
        cn = ""
        for attr in cert.subject:
            if attr.oid.dotted_string == "2.5.4.3":
                cn = str(attr.value or "")
                break
        m = re.search(r":(\d{11})$", cn.strip())
        return m.group(1) if m else ""
    except Exception:
        return ""


def resolver_cns_profissional(
    db: Session,
    medico_id: int | None = None,
    *,
    cfg: RndsConfig | None = None,
) -> tuple[str, str]:
    """Retorna ``(cns, nome)`` de um profissional habilitado, validado no módulo 11.

    Quando o certificado é um e-CPF, o profissional escolhido precisa ser o
    próprio titular (CPF do certificado), pois é o CNS dele que autentica o
    header ``Authorization``. Para e-CNPJ não há CPF no certificado e a escolha
    fica com o ``medico_id`` do pedido.
    """
    from app.models.cadastros_saude import Medico

    cpf_titular = _cpf_titular_certificado(cfg.cert_pem) if cfg else ""
    medico = None
    if medico_id:
        medico = db.get(Medico, medico_id)
    if medico is None and cpf_titular:
        candidatos = db.exec(
            select(Medico)
            .where(Medico.cpf != "")
            .where(Medico.ativo == True)  # noqa: E712
            .order_by(Medico.id)
        ).all()
        medico = next(
            (m for m in candidatos if so_digitos(m.cpf or "") == cpf_titular), None
        )
        if medico is None:
            raise RndsErroValidacao(
                "O certificado pertence ao CPF "
                f"{cpf_titular[:3]}***{cpf_titular[-2:]}, que não está cadastrado "
                "como profissional ativo com CNS. Confira o CPF do cadastro do "
                "profissional (aba Profissionais) ou use o certificado correto.",
                codigo="EHR-ERR906",
            )
    if medico is None:
        medico = db.exec(
            select(Medico)
            .where(Medico.cns != "")
            .where(Medico.ativo == True)  # noqa: E712
            .order_by(Medico.id)
        ).first()
    if medico is None:
        raise RndsErroValidacao(
            "Nenhum profissional com CNS cadastrado para autenticar na RNDS.",
            codigo="EHR-ERR906",
        )
    if cpf_titular:
        cpf_medico = so_digitos(medico.cpf or "")
        if cpf_medico and cpf_medico != cpf_titular:
            raise RndsErroValidacao(
                f"O profissional '{medico.nome}' (CPF {cpf_medico[:3]}***) não é "
                "o titular do certificado apresentado. O header Authorization "
                "exige o CNS do titular do e-CPF.",
                codigo="EHR-ERR906",
            )
    cns = so_digitos(medico.cns)
    ok, msg = valida_cns(cns)
    if not ok:
        raise RndsErroValidacao(
            f"CNS do profissional '{medico.nome}' inválido: {msg}", codigo="EHR-ERR906"
        )
    return cns, (medico.nome or "")


def cabecalhos_fhir(
    token: str, cns_profissional: str, *, content_type: str = "application/fhir+json"
) -> dict[str, str]:
    """Cabeçalhos exatos exigidos pelos EHR Services."""
    cns = so_digitos(cns_profissional)
    ok, msg = valida_cns(cns)
    if not ok:
        raise RndsErroValidacao(
            f"CNS do profissional inválido para o header Authorization: {msg}",
            codigo="EHR-ERR906",
        )
    return {
        "X-Authorization-Server": f"Bearer {token}",
        "Authorization": cns,
        "Content-Type": content_type,
        "Accept": content_type,
    }


def identificador_solicitante(cfg: RndsConfig) -> str:
    """Identificador do solicitante fornecido pelo DATASUS (não é o CNES).

    É o sufixo do ``Bundle.identifier.system`` (``BRRNDS-<identificador>``).
    """
    valor = re.sub(r"[^0-9A-Za-z._-]", "", (cfg.identificador_solicitante or "").strip())
    if not valor:
        raise RndsErroConfiguracao(
            "Identificador do solicitante (fornecido pelo DATASUS) não configurado. "
            "O Bundle.identifier exige o system "
            "'http://www.saude.gov.br/fhir/r4/NamingSystem/BRRNDS-<identificador>'."
        )
    return valor


def consultar_metadata(
    cfg: RndsConfig, token: str, *, client: Any = None
) -> dict[str, Any]:
    """Lê o CapabilityStatement dos EHR Services (somente leitura)."""
    proprio = client is None
    http = client or _novo_http_client(cfg)
    try:
        resposta = http.get(
            f"{cfg.fhir_base}/metadata",
            headers={
                "X-Authorization-Server": f"Bearer {token}",
                "Accept": "application/fhir+json",
            },
        )
        if resposta.status_code >= 400:
            raise RndsErroConfiguracao(
                f"EHR Services recusou a consulta de metadados (HTTP {resposta.status_code})."
            )
        try:
            corpo = resposta.json()
        except Exception:
            raise RndsErroConfiguracao("EHR Services retornou metadados inválidos (não JSON).")
        if not isinstance(corpo, dict) or corpo.get("resourceType") != "CapabilityStatement":
            raise RndsErroConfiguracao(
                "EHR Services não retornou um CapabilityStatement FHIR válido."
            )
        return corpo
    finally:
        if proprio:
            try:
                http.close()
            except Exception:
                pass


def consultar_profissional(
    cfg: RndsConfig, token: str, cns: str, *, client: Any = None
) -> dict[str, Any]:
    """Consulta o Practitioner pelo CNS (somente leitura; valida o vínculo)."""
    cns_d = so_digitos(cns)
    ok, msg = valida_cns(cns_d)
    if not ok:
        raise RndsErroValidacao(f"CNS do profissional inválido: {msg}", codigo="EHR-ERR906")
    proprio = client is None
    http = client or _novo_http_client(cfg)
    try:
        resposta = http.get(
            f"{cfg.fhir_base}/Practitioner/{cns_d}",
            headers={
                "X-Authorization-Server": f"Bearer {token}",
                "Authorization": cns_d,
                "Accept": "application/fhir+json",
            },
        )
        if resposta.status_code >= 400:
            raise RndsErroValidacao(
                "RNDS não reconheceu o profissional "
                f"(HTTP {resposta.status_code}). Verifique CNS e vínculo com o CNES.",
                codigo="EHR-ERR906",
                http_status=resposta.status_code,
            )
        try:
            corpo = resposta.json()
        except Exception:
            raise RndsErroConfiguracao("RNDS retornou Practitioner inválido (não JSON).")
        if not isinstance(corpo, dict) or corpo.get("resourceType") != "Practitioner":
            raise RndsErroValidacao("RNDS não retornou um Practitioner válido.")
        return corpo
    finally:
        if proprio:
            try:
                http.close()
            except Exception:
                pass


def consultar_vinculo_profissional(
    cfg: RndsConfig,
    token: str,
    cns: str,
    cnes: str,
    *,
    client: Any = None,
) -> dict[str, Any]:
    """Consulta ``PractitionerRole/<CNS>-<CNES>`` (somente leitura).

    É a prova de que o profissional está lotado no estabelecimento autorizado,
    com CBO registrado no SCNES — exatamente o vínculo exigido no header
    ``Authorization``.
    """
    cns_d = so_digitos(cns)
    cnes_d = so_digitos(cnes)
    ok, msg = valida_cns(cns_d)
    if not ok:
        raise RndsErroValidacao(f"CNS do profissional inválido: {msg}", codigo="EHR-ERR906")
    ok, msg = valida_cnes(cnes_d)
    if not ok:
        raise RndsErroValidacao(f"CNES inválido para consulta de vínculo: {msg}", codigo="EHR-ERR906")
    proprio = client is None
    http = client or _novo_http_client(cfg)
    try:
        resposta = http.get(
            f"{cfg.fhir_base}/PractitionerRole/{cns_d}-{cnes_d}",
            headers={
                "X-Authorization-Server": f"Bearer {token}",
                "Authorization": cns_d,
                "Accept": "application/fhir+json",
            },
        )
        if resposta.status_code >= 400:
            raise RndsErroValidacao(
                "RNDS não encontrou vínculo do profissional com o CNES "
                f"{cnes_d} (HTTP {resposta.status_code}).",
                codigo="EHR-ERR906",
                http_status=resposta.status_code,
            )
        try:
            corpo = resposta.json()
        except Exception:
            raise RndsErroConfiguracao("RNDS retornou PractitionerRole inválido (não JSON).")
        if not isinstance(corpo, dict) or corpo.get("resourceType") != "PractitionerRole":
            raise RndsErroValidacao("RNDS não retornou um PractitionerRole válido.")
        return corpo
    finally:
        if proprio:
            try:
                http.close()
            except Exception:
                pass


# ------------------------------------------------------------- validação CNES/CBO


def validar_vinculo_cnes_cbo(
    *, cnes: str, cbo_codigo: str, profissional: str = "", estabelecimento: str = ""
) -> None:
    """Garante o vínculo profissional/estabelecimento (EHR-ERR906)."""
    cnes_d = so_digitos(cnes)
    ok_cnes, msg_cnes = valida_cnes(cnes_d)
    if not ok_cnes:
        raise RndsErroValidacao(
            f"CNES inválido{' de ' + estabelecimento if estabelecimento else ''}: {msg_cnes}",
            codigo="EHR-ERR906",
        )
    cbo = so_digitos(cbo_codigo)
    ok_cbo = False
    if cbo:
        try:
            ok_cbo = len(cbo) == 6
        except Exception:
            ok_cbo = False
    if not ok_cbo:
        raise RndsErroValidacao(
            "CBO do profissional requisitante ausente ou inválido"
            f"{' (' + profissional + ')' if profissional else ''}: EHR-ERR906.",
            codigo="EHR-ERR906",
        )


# ------------------------------------------------------------------ helpers FHIR


def _data_iso(valor: Any) -> str | None:
    if isinstance(valor, (date, datetime)):
        return valor.isoformat()[:10]
    texto = str(valor or "").strip()
    return texto[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", texto) else None


def _sexo_fhir(sexo: str | None) -> str:
    s = (sexo or "").strip().upper()
    if s.startswith("MASC") or s in ("M", "MALE", "1"):
        return "male"
    if s.startswith("FEM") or s in ("F", "FEMALE", "2"):
        return "female"
    return "unknown"


def _nome_partes(nome: str) -> tuple[str, list[str]]:
    partes = [p for p in re.split(r"\s+", (nome or "").strip()) if p]
    if not partes:
        return "", []
    if len(partes) == 1:
        return "", partes
    return partes[-1], partes[:-1]


def _full_url() -> tuple[str, str]:
    uid = str(uuid4())
    return f"urn:uuid:{uid}", uid


def _patient_resource(paciente: Any) -> dict[str, Any]:
    familia, dados = _nome_partes(getattr(paciente, "nome", "") or "")
    identificadores = []
    cpf = so_digitos(getattr(paciente, "cpf", "") or "")
    if cpf:
        identificadores.append(
            {"system": f"{NOMING_SYSTEM_BASE}/BRCPF", "value": cpf}
        )
    cns = so_digitos(getattr(paciente, "cns", "") or "")
    if cns:
        identificadores.append(
            {"system": f"{NOMING_SYSTEM_BASE}/BRCNS", "value": cns}
        )
    if not identificadores:
        raise RndsErroValidacao(
            "Paciente sem CPF ou CNS válido para envio à RNDS.", codigo="EHR-ERR906"
        )
    recurso: dict[str, Any] = {
        "resourceType": "Patient",
        "meta": {"profile": [PROFILE_INDIVIDUO]},
        "identifier": identificadores,
        "name": [{"text": getattr(paciente, "nome", "") or "", "family": familia, "given": dados}],
        "gender": _sexo_fhir(getattr(paciente, "sexo", None)),
    }
    nasc = _data_iso(getattr(paciente, "nascimento", None))
    if nasc:
        recurso["birthDate"] = nasc
    mae = (getattr(paciente, "nome_mae", "") or "").strip()
    if mae:
        recurso["extension"] = [
            {
                "url": "http://www.saude.gov.br/fhir/r4/StructureDefinition/BRNomeMae-1.0",
                "valueString": mae[:150],
            }
        ]
    endereco = getattr(paciente, "endereco", "") or ""
    if endereco:
        recurso["address"] = [
            {
                "line": [endereco[:200]],
                "city": (getattr(paciente, "municipio", "") or "")[:100],
                "district": (getattr(paciente, "bairro", "") or "")[:100],
                "postalCode": (getattr(paciente, "cep", "") or "")[:10],
            }
        ]
    return recurso


def _organization_resource(unidade: Any) -> dict[str, Any]:
    cnes = so_digitos(getattr(unidade, "cnes", "") or "")
    ok, msg = valida_cnes(cnes)
    if not ok:
        raise RndsErroValidacao(
            f"CNES do estabelecimento inválido: {msg}", codigo="EHR-ERR906"
        )
    return {
        "resourceType": "Organization",
        "meta": {"profile": [PROFILE_ESTABELECIMENTO]},
        "identifier": [
            {"system": f"{NOMING_SYSTEM_BASE}/BRCNES", "value": cnes}
        ],
        "active": bool(getattr(unidade, "ativo", True)),
        "name": (getattr(unidade, "nome", "") or "")[:150],
    }


def _practitioner_resource(medico: Any) -> dict[str, Any]:
    cns = so_digitos(getattr(medico, "cns", "") or "")
    ok, msg = valida_cns(cns)
    if not ok:
        raise RndsErroValidacao(
            f"CNS do profissional inválido: {msg}", codigo="EHR-ERR906"
        )
    cbo = so_digitos(getattr(medico, "cbo_codigo", "") or "")
    if not cbo:
        raise RndsErroValidacao(
            "CBO do profissional ausente (EHR-ERR906).", codigo="EHR-ERR906"
        )
    familia, dados = _nome_partes(getattr(medico, "nome", "") or "")
    return {
        "resourceType": "Practitioner",
        "meta": {"profile": [PROFILE_PROFISSIONAL]},
        "identifier": [{"system": f"{NOMING_SYSTEM_BASE}/BRCNS", "value": cns}],
        "active": bool(getattr(medico, "ativo", True)),
        "name": [{"text": getattr(medico, "nome", "") or "", "family": familia, "given": dados}],
        "qualification": [
            {
                "code": {
                    "coding": [
                        {
                            "system": "http://www.saude.gov.br/fhir/r4/CodeSystem/BRCBO",
                            "code": cbo,
                            "display": (getattr(medico, "cbo_descricao", "") or "")[:120],
                        }
                    ]
                }
            }
        ],
    }


def _data_hora_iso(valor: Any) -> str | None:
    """ISO 8601 completo para dateTime/instant FHIR (fuso -03:00 se naive)."""
    from datetime import timedelta

    fuso = timezone(timedelta(hours=-3))
    if isinstance(valor, datetime):
        dt = valor if valor.tzinfo else valor.replace(tzinfo=fuso)
        return dt.isoformat()
    if isinstance(valor, date):
        return f"{valor.isoformat()}T07:00:00-03:00"
    texto = str(valor or "").strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", texto):
        return texto.replace(" ", "T")
    if re.match(r"^\d{4}-\d{2}-\d{2}$", texto):
        return f"{texto}T07:00:00-03:00"
    return None


def _ref_identificador(system: str, value: str) -> dict[str, Any]:
    """Referência lógica (identifier) — formato dos perfis BR no REL."""
    return {"identifier": {"system": system, "value": value}}


def _categoria_rel(sigtap: Any) -> str:
    """Subgrupo SIGTAP (4 dígitos) para Observation.category (BRCategoriaExame)."""
    subgrupo = so_digitos(getattr(sigtap, "subgrupo_codigo", "") or "")
    if len(subgrupo) == 4:
        return subgrupo
    codigo = so_digitos(getattr(sigtap, "codigo", "") or "")
    return codigo[:4] if len(codigo) >= 4 else ""


def _norm_cid(codigo: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (codigo or "").strip().upper())


def _specimen_resource(
    tipo_sistema: str, tipo_codigo: str
) -> tuple[str, str, dict[str, Any]]:
    full, uid = _full_url()
    return full, uid, {
        "resourceType": "Specimen",
        "id": uid,
        "meta": {"profile": [PROFILE_REL_SPECIMEN]},
        "type": {"coding": [{"system": tipo_sistema, "code": tipo_codigo}]},
    }


def build_bundle_rel(
    *,
    paciente: Any,
    solicitacao: Any,
    itens: list[Any],
    procs_por_id: dict[int, Any],
    laboratorio: Any,
    medico: Any,
    unidade: Any,
    id_solicitante: str,
    tipo: str = "REL",
) -> dict[str, Any]:
    """Monta o Bundle REL conforme o IG REL v1.0.0 (pacote oficial).

    Estrutura (exemplo ``example-bundle-rel-loinc`` do IG):
    ``Composition`` (BRResultadoExameLaboratorial-3.2.1) +
    ``Condition`` (BRCondicaoSaude, suspeita CID-10) +
    ``Observation``/``Specimen`` por item. Sujeito, autor e executores são
    referências lógicas por identificador (CNS/CNES/CNPJ), sem recursos
    Patient/Practitioner/Organization no documento.

    Toda ausência de dado obrigatório do IG é coletada e levantada como
    ``RndsErroValidacao`` (EHR-ERR906) ANTES de qualquer transmissão —
    o envio nunca monta um Bundle inválido para a RNDS.
    """
    if not itens:
        raise RndsErroValidacao(
            "Solicitação sem itens de exame para envio à RNDS.", codigo="EHR-ERR906"
        )
    cnes_unidade = so_digitos(getattr(unidade, "cnes", "") or "")
    cbo = so_digitos(getattr(medico, "cbo_codigo", "") or "")
    validar_vinculo_cnes_cbo(
        cnes=cnes_unidade,
        cbo_codigo=cbo,
        profissional=getattr(medico, "nome", "") or "",
        estabelecimento=getattr(unidade, "nome", "") or "",
    )

    # --- estabelecimento executante (laboratório) -------------------------
    cnes_exec = so_digitos(
        getattr(laboratorio, "cnes", "")
        or getattr(solicitacao, "laboratorio_cnes_snapshot", "")
        or cnes_unidade
    )
    cnpj_exec = so_digitos(
        getattr(laboratorio, "cnpj", "")
        or getattr(solicitacao, "laboratorio_cnpj_snapshot", "")
    )
    rt_cns = so_digitos(getattr(laboratorio, "responsavel_tecnico_cns", "") or "")

    cns_paciente = so_digitos(getattr(paciente, "cns", "") or "")
    cid = _norm_cid(getattr(solicitacao, "cid_suspeita_codigo", "") or "")

    coleta_iso = _data_hora_iso(
        getattr(solicitacao, "coletado_em", None)
        or getattr(solicitacao, "data_agendada", None)
    )
    if not getattr(solicitacao, "coletado_em", None) and getattr(
        solicitacao, "data_agendada", None
    ):
        hora = str(getattr(solicitacao, "hora_agendada", "") or "").strip()
        if re.match(r"^\d{2}:\d{2}", hora):
            coleta_iso = f"{coleta_iso[:10]}T{hora[:5]}:00-03:00"
    resultado_ref = (
        getattr(solicitacao, "resultado_em", None)
        or getattr(solicitacao, "coletado_em", None)
        or getattr(solicitacao, "data_agendada", None)
    )
    emitido_iso = _data_hora_iso(resultado_ref) or coleta_iso

    problemas: list[str] = []
    ok_cns, msg_cns = valida_cns(cns_paciente)
    if not ok_cns:
        problemas.append(f"CNS do paciente inválido: {msg_cns}")
    if not cid:
        problemas.append(
            "suspeita diagnóstica (CID-10) ausente na solicitação — o REL "
            "exige Condition com CID da VS BRTerminologiaSuspeitaDiagnostica"
        )
    elif not rel_catalogo.cid_valido(cid):
        problemas.append(
            f"CID {cid} fora da VS BRTerminologiaSuspeitaDiagnostica do REL "
            "(exames de rotina sem suspeita elegível não se enquadram no REL)"
        )
    ok_cnes, msg_cnes = valida_cnes(cnes_exec)
    if not ok_cnes:
        problemas.append(f"CNES do laboratório executante inválido: {msg_cnes}")
    if cnpj_exec and len(cnpj_exec) != 14:
        problemas.append("CNPJ do laboratório executante inválido")
    if rt_cns:
        ok_rt, msg_rt = valida_cns(rt_cns)
        if not ok_rt:
            problemas.append(f"CNS do responsável técnico inválido: {msg_rt}")
    if not coleta_iso:
        problemas.append("data/hora da coleta ausente (Observation.effectiveDateTime)")

    sujeito = _ref_identificador(PROFILE_INDIVIDUO, cns_paciente)
    executores: list[dict[str, Any]] = [
        _ref_identificador(SISTEMA_ESTABELECIMENTO, cnes_exec)
    ]
    if len(cnpj_exec) == 14:
        executores.append(_ref_identificador(SISTEMA_PESSOA_JURIDICA, cnpj_exec))
    if rt_cns:
        executores.append(
            _ref_identificador(
                SISTEMA_LOTACAO_PROFISSIONAL, f"{rt_cns}-{cnes_exec}"
            )
        )

    entries_obs: list[dict[str, Any]] = []
    obs_refs: list[str] = []
    for item in itens:
        problemas_antes = len(problemas)
        sigtap = procs_por_id.get(getattr(item, "sigtap_id", 0)) or item
        rotulo = (
            (getattr(sigtap, "descricao", "") or "exame")[:60]
            or f"item {getattr(item, 'id', '?')}"
        )
        loinc = (getattr(sigtap, "loinc_codigo", "") or "").strip()
        gal = (getattr(sigtap, "gal_codigo", "") or "").strip()
        categoria = _categoria_rel(sigtap)
        tipo_res = (getattr(item, "resultado_tipo", "") or "").strip().lower()

        if not loinc and not gal:
            problemas.append(
                f"{rotulo}: sem mapeamento LOINC/GAL no procedimento SIGTAP"
            )
        elif loinc and not rel_catalogo.loinc_valido(loinc):
            problemas.append(f"{rotulo}: LOINC {loinc} fora do ValueSet BRNomeExameLOINC")
        elif gal and not loinc and not rel_catalogo.gal_valido(gal):
            problemas.append(f"{rotulo}: GAL {gal} fora do ValueSet BRNomeExameGAL")
        if len(categoria) != 4:
            problemas.append(f"{rotulo}: subgrupo SIGTAP inválido para a categoria")
        elif not rel_catalogo.subgrupo_valido(categoria):
            problemas.append(
                f"{rotulo}: subgrupo {categoria} fora do ValueSet BRCategoriaExame"
            )

        quantidade = getattr(item, "resultado_quantidade", None)
        unidade_medida = (getattr(item, "resultado_unidade", "") or "").strip()
        qual_codigo = (
            getattr(item, "resultado_qualitativo_codigo", "") or ""
        ).strip()
        qual_sistema = (
            getattr(item, "resultado_qualitativo_sistema", "") or ""
        ).strip()
        int_codigo = (getattr(item, "interpretacao_codigo", "") or "").strip()
        int_sistema = (getattr(item, "interpretacao_sistema", "") or "").strip()
        metodo = (getattr(item, "metodo_analise", "") or "").strip()
        faixa = (getattr(item, "faixa_referencia", "") or "").strip()
        amostra_sistema = (
            getattr(item, "tipo_amostra_sistema", "") or ""
        ).strip()
        amostra_codigo = (getattr(item, "tipo_amostra_codigo", "") or "").strip()

        if tipo_res not in ("quantitativo", "qualitativo"):
            problemas.append(
                f"{rotulo}: resultado estruturado ausente "
                "(defina resultado_tipo quantitativo/qualitativo; "
                "texto livre não é aceito pelo REL)"
            )
        elif tipo_res == "quantitativo":
            if quantidade is None:
                problemas.append(f"{rotulo}: resultado quantitativo sem valor")
            if not unidade_medida:
                problemas.append(f"{rotulo}: resultado quantitativo sem unidade")
            if not int_codigo:
                problemas.append(
                    f"{rotulo}: resultado quantitativo sem interpretação (RN2 do IG)"
                )
        else:
            if not qual_codigo:
                problemas.append(f"{rotulo}: resultado qualitativo sem código")
            elif not rel_catalogo.resultado_qualitativo_valido(
                qual_sistema
                or "http://www.saude.gov.br/fhir/r4/CodeSystem/BRResultadoQualitativoExame",
                qual_codigo,
            ):
                problemas.append(
                    f"{rotulo}: resultado qualitativo ({qual_sistema or 'padrão'} / "
                    f"{qual_codigo}) fora do ValueSet BRResultadoQualitativoExame"
                )
        if int_codigo and not rel_catalogo.interpretacao_valida(int_sistema, int_codigo):
            problemas.append(
                f"{rotulo}: interpretação {int_codigo} fora do ValueSet "
                "BRResultadoQualitativoExame-1.0"
            )
        if not metodo:
            problemas.append(f"{rotulo}: método de análise ausente")
        if not faixa:
            problemas.append(f"{rotulo}: faixa de referência ausente")
        if not amostra_codigo:
            problemas.append(f"{rotulo}: tipo de amostra ausente")
        elif not rel_catalogo.amostra_valida(amostra_sistema, amostra_codigo):
            problemas.append(
                f"{rotulo}: amostra ({amostra_sistema} / {amostra_codigo}) fora do "
                "ValueSet BRTipoAmostra"
            )
        patogeno_cod = (getattr(item, "patogeno_codigo", "") or "").strip()
        if patogeno_cod and not rel_catalogo.patogeno_valido(patogeno_cod):
            problemas.append(
                f"{rotulo}: patógeno {patogeno_cod} fora do ValueSet BRTerminologiaPatogeno"
            )

        if len(problemas) > problemas_antes:
            continue

        spec_full, _spec_uid, specimen = _specimen_resource(
            amostra_sistema, amostra_codigo
        )
        obs_full, obs_uid = _full_url()
        if loinc:
            exame_coding = {"system": CS_REL_LOINC, "code": loinc}
        else:
            exame_coding = {"system": CS_REL_GAL, "code": gal}
        observacao: dict[str, Any] = {
            "resourceType": "Observation",
            "id": obs_uid,
            "meta": {"profile": [PROFILE_REL_OBSERVATION]},
            "status": "final",
            "category": [{"coding": [{"system": CS_REL_CATEGORIA, "code": categoria}]}],
            "code": {"coding": [exame_coding]},
            "subject": dict(sujeito),
            "effectiveDateTime": coleta_iso,
            "issued": emitido_iso,
            "performer": [dict(p) for p in executores],
            "method": {"text": metodo[:500]},
            "specimen": {"reference": spec_full},
            "referenceRange": [{"text": faixa[:500]}],
        }
        patogeno = (getattr(item, "patogeno_codigo", "") or "").strip()
        if patogeno:
            observacao["extension"] = [
                {
                    "url": EXT_REL_PATOGENO,
                    "valueCodeableConcept": {
                        "coding": [{"system": CS_REL_PATOGENO, "code": patogeno}]
                    },
                }
            ]
        if tipo_res == "quantitativo":
            valor_q: dict[str, Any] = {"value": float(quantidade)}
            if unidade_medida:
                valor_q["unit"] = unidade_medida[:50]
            observacao["valueQuantity"] = valor_q
            observacao["interpretation"] = [
                {
                    "coding": [
                        {
                            "system": int_sistema
                            or "http://www.saude.gov.br/fhir/r4/CodeSystem/BRResultadoQualitativoExame",
                            "code": int_codigo,
                        }
                    ]
                }
            ]
        else:
            observacao["valueCodeableConcept"] = {
                "coding": [
                    {
                        "system": qual_sistema
                        or "http://www.saude.gov.br/fhir/r4/CodeSystem/BRResultadoQualitativoExame",
                        "code": qual_codigo,
                    }
                ]
            }
            if int_codigo:
                observacao["interpretation"] = [
                    {
                        "coding": [
                            {
                                "system": int_sistema
                                or "http://www.saude.gov.br/fhir/r4/CodeSystem/BRResultadoQualitativoExame",
                                "code": int_codigo,
                            }
                        ]
                    }
                ]
        nota = (getattr(item, "observacao", "") or "").strip()
        if nota:
            observacao["note"] = [{"text": nota[:2000]}]

        entries_obs.append({"fullUrl": obs_full, "resource": observacao})
        entries_obs.append({"fullUrl": spec_full, "resource": specimen})
        obs_refs.append(obs_full)

    if problemas:
        raise RndsErroValidacao(
            "REL não pode ser montado (EHR-ERR906): " + "; ".join(problemas),
            codigo="EHR-ERR906",
        )

    cond_full, cond_uid = _full_url()
    condition = {
        "resourceType": "Condition",
        "id": cond_uid,
        "meta": {"profile": [PROFILE_REL_CONDICAO]},
        "verificationStatus": {
            "coding": [
                {
                    "system": "http://terminology.hl7.org/CodeSystem/condition-ver-status",
                    "code": "confirmed",
                }
            ]
        },
        "code": {"coding": [{"system": CS_REL_CID10, "code": cid}]},
        "subject": dict(sujeito),
        "stage": [{"assessment": [{"reference": ref} for ref in obs_refs]}],
    }

    comp_full, comp_uid = _full_url()
    if len(cnpj_exec) == 14:
        autor = _ref_identificador(SISTEMA_PESSOA_JURIDICA, cnpj_exec)
    else:
        autor = _ref_identificador(SISTEMA_ESTABELECIMENTO, cnes_exec)
    composition = {
        "resourceType": "Composition",
        "id": comp_uid,
        "meta": {"profile": [PROFILE_REL_COMPOSITION]},
        "status": "final",
        "type": {
            "coding": [{"system": CS_REL_TIPO_DOCUMENTO, "code": "REL"}]
        },
        "subject": dict(sujeito),
        "date": emitido_iso or datetime.now(timezone.utc).isoformat(),
        "author": [autor],
        "title": "Resultado de Exame Laboratorial",
        "section": [
            {
                "entry": [
                    {"reference": cond_full},
                    *[{"reference": ref} for ref in obs_refs],
                ]
            }
        ],
    }

    id_num = (id_solicitante or "").strip()
    if not id_num:
        raise RndsErroConfiguracao(
            "Identificador do solicitante (DATASUS) ausente para montar o Bundle REL."
        )
    codigo_solicitacao = (
        getattr(solicitacao, "codigo_solicitacao", "") or comp_uid
    ).strip()
    return {
        "resourceType": "Bundle",
        "identifier": {
            "system": f"{NOMING_SYSTEM_BASE}/BRRNDS-{id_num}",
            "value": f"{tipo}-{codigo_solicitacao}",
        },
        "type": "document",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "entry": [
            {"fullUrl": comp_full, "resource": composition},
            {"fullUrl": cond_full, "resource": condition},
            *entries_obs,
        ],
    }


def build_bundle_rac(
    *,
    paciente: Any,
    solicitacao: Any | None = None,
    itens: list[Any],
    procs_por_id: dict[int, Any],
    medico: Any,
    unidade: Any,
    id_solicitante: str,
    tipo: str = "RAC",
) -> dict[str, Any]:
    """Bundle de solicitação/regulação (RAC/RIRA) com ServiceRequest."""
    cnes = so_digitos(getattr(unidade, "cnes", "") or "")
    validar_vinculo_cnes_cbo(
        cnes=cnes,
        cbo_codigo=so_digitos(getattr(medico, "cbo_codigo", "") or ""),
        profissional=getattr(medico, "nome", "") or "",
        estabelecimento=getattr(unidade, "nome", "") or "",
    )
    patient_full, _ = _full_url()
    org_full, _ = _full_url()
    pract_full, _ = _full_url()
    entries = [
        {"fullUrl": patient_full, "resource": _patient_resource(paciente)},
        {"fullUrl": org_full, "resource": _organization_resource(unidade)},
        {"fullUrl": pract_full, "resource": _practitioner_resource(medico)},
    ]
    req_refs = []
    for item in itens:
        sigtap = procs_por_id.get(getattr(item, "sigtap_id", 0)) or item
        full, _ = _full_url()
        req_refs.append(full)
        entries.append(
            {
                "fullUrl": full,
                "resource": {
                    "resourceType": "ServiceRequest",
                    "status": "active",
                    "intent": "order",
                    "subject": {"reference": patient_full},
                    "requester": {"reference": pract_full},
                    "performer": [{"reference": org_full}],
                    "code": {
                        "coding": [
                            {
                                "system": "http://www.saude.gov.br/fhir/r4/CodeSystem/BRProcedimento",
                                "code": so_digitos(getattr(sigtap, "codigo", "") or ""),
                                "display": (getattr(sigtap, "descricao", "") or "")[:200],
                            }
                        ],
                        "text": (getattr(sigtap, "descricao", "") or "")[:200],
                    },
                    "authoredOn": datetime.now(timezone.utc).isoformat(),
                },
            }
        )
    comp_full, comp_uid = _full_url()
    composition = {
        "resourceType": "Composition",
        "status": "final",
        "type": {
            "coding": [
                {"system": "http://loinc.org", "code": "34133-9", "display": "Summary of episode note"}
            ],
            "text": "Solicitação de Regulação",
        },
        "subject": {"reference": patient_full},
        "date": datetime.now(timezone.utc).isoformat(),
        "author": [{"reference": pract_full}],
        "title": "Solicitação de Regulação",
        "section": [{"title": "Procedimentos solicitados", "entry": [{"reference": r} for r in req_refs]}],
    }
    id_num = (id_solicitante or "").strip()
    if not id_num:
        raise RndsErroConfiguracao(
            "Identificador do solicitante (DATASUS) ausente para montar o Bundle."
        )
    codigo_solicitacao = (
        getattr(solicitacao, "codigo_solicitacao", "") or comp_uid
    ).strip()
    return {
        "resourceType": "Bundle",
        "identifier": {
            "system": f"{NOMING_SYSTEM_BASE}/BRRNDS-{id_num}",
            "value": f"{tipo}-{codigo_solicitacao}",
        },
        "type": "document",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "entry": [{"fullUrl": comp_full, "resource": composition}, *entries],
    }


# --------------------------------------------------------------- envio / fila


def _hash_bundle(bundle: dict[str, Any]) -> str:
    canon = json.dumps(bundle, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def _extrair_operation_outcome(corpo: Any) -> tuple[str, list[dict[str, Any]]]:
    if not isinstance(corpo, dict):
        return "", []
    if corpo.get("resourceType") != "OperationOutcome":
        return "", []
    issues = corpo.get("issue") or []
    normalizadas: list[dict[str, Any]] = []
    for issue in issues if isinstance(issues, list) else []:
        if not isinstance(issue, dict):
            continue
        detalhes = issue.get("details") or {}
        texto = str(
            issue.get("diagnostics")
            or (detalhes.get("text") if isinstance(detalhes, dict) else "")
            or ""
        )
        normalizadas.append(
            {
                "severity": issue.get("severity") or "",
                "code": issue.get("code") or "",
                "diagnostics": texto[:2000],
                "expression": [str(x)[:300] for x in (issue.get("expression") or [])][:10],
            }
        )
    return json.dumps({"resourceType": "OperationOutcome", "issue": normalizadas}, ensure_ascii=False), normalizadas


def _resumo_operation_outcome(issues: list[dict[str, Any]]) -> str:
    if not issues:
        return ""
    linhas = []
    for i in issues[:5]:
        prefixo = f"[{i.get('code')}] " if i.get("code") else ""
        linhas.append(prefixo + (i.get("diagnostics") or i.get("severity") or "")[:300])
    return " | ".join(linhas)[:1500]


def _classificar_resposta(http_status: int, issues: list[dict[str, Any]], texto: str) -> str:
    blob = (texto or "") + " " + json.dumps(issues, ensure_ascii=False)
    if http_status < 400:
        severidades = {str(i.get("severity") or "").lower() for i in issues}
        if "error" in severidades or "fatal" in severidades:
            return STATUS_ERRO_VALIDACAO
        if "EHR-ERR866" in blob or "duplicat" in blob.lower():
            return STATUS_REJEITADO
        return STATUS_ENVIADO
    if http_status in (409,) or "EHR-ERR866" in blob or "duplicat" in blob.lower():
        return STATUS_REJEITADO
    severidades = {str(i.get("severity") or "").lower() for i in issues}
    codigos = {str(i.get("code") or "").lower() for i in issues}
    if "error" in severidades or "fatal" in severidades:
        if http_status in (400, 422) and codigos & {
            "invalid",
            "required",
            "value",
            "structure",
            "not-supported",
            "business-rule",
        }:
            return STATUS_ERRO_VALIDACAO
        return STATUS_REJEITADO
    if http_status in (400, 422):
        return STATUS_ERRO_VALIDACAO
    return STATUS_REJEITADO


def _bundle_identifier_valor(bundle: dict[str, Any]) -> tuple[str, str]:
    identificador = bundle.get("identifier") or {}
    return str(identificador.get("system") or ""), str(identificador.get("value") or "")


def _validar_identifier(bundle: dict[str, Any]) -> None:
    sistema, valor = _bundle_identifier_valor(bundle)
    if f"/BRRNDS-" not in sistema or not valor:
        raise RndsErroValidacao(
            "Bundle.identifier inválido: exige system "
            "'http://www.saude.gov.br/fhir/r4/NamingSystem/BRRNDS-<id_solicitante>' "
            "e value único (EHR-ERR866).",
            codigo="EHR-ERR866",
        )


def _criar_log(
    db: Session,
    bundle: dict[str, Any],
    *,
    tipo_recurso: str,
    recurso_id: int | None,
    paciente_id: int | None,
    ambiente: str,
    usuario: str,
    status: str = STATUS_PENDENTE,
    medico_id: int | None = None,
) -> Any:
    from app.models.integracoes import RndsEnvioLog

    sistema, valor = _bundle_identifier_valor(bundle)
    log = RndsEnvioLog(
        tipo_recurso=tipo_recurso[:10],
        recurso_id=recurso_id,
        paciente_id=paciente_id,
        medico_id=medico_id,
        bundle_identifier=f"{sistema}|{valor}"[:500],
        bundle_id=str(bundle.get("id") or valor)[:100],
        ambiente=ambiente,
        status=status,
        hash_payload=_hash_bundle(bundle),
        bundle_json=json.dumps(bundle, ensure_ascii=False),
        criado_por=(usuario or "")[:120],
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    return log


def _buscar_envio_existente(db: Session, bundle_identifier: str) -> Any:
    from app.models.integracoes import RndsEnvioLog

    return db.exec(
        select(RndsEnvioLog)
        .where(RndsEnvioLog.bundle_identifier == bundle_identifier)
        .where(RndsEnvioLog.status == STATUS_ENVIADO)
        .order_by(RndsEnvioLog.id.desc())
    ).first()


def _extrair_id_rnds(
    resposta: Any, corpo: Any = None
) -> tuple[str, str]:
    """Lê o ID RNDS do 201 (``Location``/``Content-Location`` ou corpo do Bundle)."""
    headers = getattr(resposta, "headers", None) or {}
    normalizados = {str(k).lower(): str(v) for k, v in dict(headers).items()}
    location = (
        normalizados.get("location")
        or normalizados.get("content-location")
        or ""
    ).strip()
    id_rnds = ""
    if location:
        id_rnds = location.rstrip("/").rsplit("/", 1)[-1].split("?")[0]
    if not id_rnds and isinstance(corpo, dict):
        id_rnds = str(corpo.get("id") or "").strip()
    return id_rnds[:200], location[:500]


def enviar_bundle(
    db: Session,
    bundle: dict[str, Any],
    *,
    tipo_recurso: str,
    recurso_id: int | None = None,
    paciente_id: int | None = None,
    usuario: str = "",
    medico_id: int | None = None,
    client: Any = None,
    log_existente: Any = None,
) -> Any:
    """Envia um Bundle à RNDS e persiste a trilha em ``RndsEnvioLog``.

    A checagem de idempotência (``EHR-ERR866``) acontece antes da chamada e é
    reforçada por ``UniqueConstraint(bundle_identifier, status)`` no banco.
    """
    from app.models.integracoes import RndsEnvioLog

    _validar_identifier(bundle)
    if medico_id is None and log_existente is not None:
        medico_id = getattr(log_existente, "medico_id", None)
    sistema, valor = _bundle_identifier_valor(bundle)
    chave = f"{sistema}|{valor}"[:500]
    existente = _buscar_envio_existente(db, chave)
    if existente is not None:
        raise RndsErroDuplicidade(
            "Bundle já transmitido com sucesso à RNDS (EHR-ERR866). "
            "Gere um novo identificador apenas se houver retificação.",
            codigo="EHR-ERR866",
            http_status=409,
        )

    cfg = carregar_config(db)
    log = log_existente or _criar_log(
        db,
        bundle,
        tipo_recurso=tipo_recurso,
        recurso_id=recurso_id,
        paciente_id=paciente_id,
        ambiente=cfg.ambiente,
        usuario=usuario,
        medico_id=medico_id,
    )

    try:
        cns, _nome = resolver_cns_profissional(db, medico_id, cfg=cfg)
        token = obter_token(cfg, client=client)
        headers = cabecalhos_fhir(token, cns)
        log.cns_profissional = cns
        log.medico_id = medico_id
        conf = _config_banco(db)
        cnes_autorizado = so_digitos(
            str(getattr(conf, "rnds_cnes_autorizado", "") or "")
        )
        if cnes_autorizado:
            # Pré-voo somente leitura: evita EHR-ERR906 antes de transmitir.
            consultar_vinculo_profissional(
                cfg, token, cns, cnes_autorizado, client=client
            )
    except RndsErro as exc:
        log.status = STATUS_ERRO_VALIDACAO
        log.erro = exc.mensagem[:1000]
        log.operation_outcome = json.dumps(
            {
                "resourceType": "OperationOutcome",
                "issue": [
                    {
                        "severity": "error",
                        "code": "security",
                        "diagnostics": exc.mensagem[:500],
                    }
                ],
            },
            ensure_ascii=False,
        )
        log.finalizado_em = datetime.utcnow()
        db.add(log)
        db.commit()
        db.refresh(log)
        raise

    proprio = client is None
    http = client or _novo_http_client(cfg)
    inicio = time.monotonic()
    try:
        resposta = http.post(f"{cfg.fhir_base}/Bundle", headers=headers, json=bundle)
        http_status = int(resposta.status_code)
        try:
            corpo = resposta.json()
        except Exception:
            corpo = None
        texto = resposta.text if hasattr(resposta, "text") else ""
        operation_outcome, issues = _extrair_operation_outcome(corpo)
        status = _classificar_resposta(http_status, issues, texto)

        log.tentativas = int(getattr(log, "tentativas", 0) or 0) + 1
        log.http_status = http_status
        log.operation_outcome = operation_outcome or (texto[:20000] if texto else "")
        log.resposta_resumo = (
            _resumo_operation_outcome(issues) or (texto or "")[:1500]
        )
        log.status = status
        log.ultima_tentativa_em = datetime.utcnow()
        log.finalizado_em = datetime.utcnow()
        if status == STATUS_ENVIADO:
            log.enviado_em = datetime.utcnow()
            log.erro = ""
            id_rnds, location = _extrair_id_rnds(resposta, corpo)
            if id_rnds:
                log.rnds_id = id_rnds
            if location:
                log.rnds_location = location
        else:
            log.erro = (log.resposta_resumo or f"HTTP {http_status}")[:1000]
        db.add(log)
        db.commit()
        db.refresh(log)

        if status == STATUS_REJEITADO and (
            "EHR-ERR866" in (log.operation_outcome or "")
            or "EHR-ERR866" in (log.resposta_resumo or "")
        ):
            raise RndsErroDuplicidade(
                "RNDS rejeitou como duplicidade (EHR-ERR866).",
                codigo="EHR-ERR866",
                http_status=http_status,
            )
        if status != STATUS_ENVIADO:
            raise RndsErroRejeicao(
                f"RNDS não aceitou o envio (HTTP {http_status}): {log.erro}",
                codigo="EHR-ERR866" if status == STATUS_ERRO_VALIDACAO else "",
                http_status=http_status,
            )
        _ = inicio
        return log
    except RndsErro:
        raise
    except Exception as exc:
        log.tentativas = int(getattr(log, "tentativas", 0) or 0) + 1
        log.ultima_tentativa_em = datetime.utcnow()
        log.finalizado_em = datetime.utcnow()
        log.status = STATUS_ERRO_TRANSPORTE
        log.erro = f"Falha de transporte: {str(exc)[:900]}"
        db.add(log)
        db.commit()
        db.refresh(log)
        logger.warning("Falha de transporte na RNDS: %s", exc)
        raise RndsErro("Falha de comunicação com a RNDS. Tente novamente.", codigo="") from exc
    finally:
        if proprio:
            try:
                http.close()
            except Exception:
                pass


def processar_envios_pendentes(db: Session, limite: int = 20) -> int:
    """Processa logs PENDENTE (fila criada por resultados automáticos)."""
    from app.models.integracoes import RndsEnvioLog

    pendentes = db.exec(
        select(RndsEnvioLog)
        .where(RndsEnvioLog.status == STATUS_PENDENTE)
        .order_by(RndsEnvioLog.id)
        .limit(max(1, min(limite, 200)))
    ).all()
    enviados = 0
    for log in pendentes:
        try:
            payload = json.loads(log.bundle_json or "{}")
        except Exception:
            log.status = STATUS_ERRO_VALIDACAO
            log.erro = "Payload do bundle ilegível na fila."
            log.finalizado_em = datetime.utcnow()
            db.add(log)
            db.commit()
            continue
        try:
            atualizado = enviar_bundle(
                db,
                payload,
                tipo_recurso=log.tipo_recurso,
                recurso_id=log.recurso_id,
                paciente_id=log.paciente_id,
                usuario=log.criado_por or "worker",
                medico_id=log.medico_id,
                log_existente=log,
            )
            # O log da fila é o mesmo registro do envio: reutilizado acima.
            _ = atualizado
            enviados += 1
        except RndsErro as exc:
            # enviar_bundle já atualizou o log PENDENTE em caso de falha de
            # validação/transporte; duplicidade mantém a fila original.
            if "EHR-ERR866" in (exc.mensagem or ""):
                log.status = STATUS_REJEITADO
                log.erro = exc.mensagem[:1000]
                log.finalizado_em = datetime.utcnow()
                db.add(log)
                db.commit()
    return enviados


def montar_rel_para_solicitacao(
    db: Session, solicitacao_id: int
) -> tuple[dict[str, Any], Any, int | None]:
    """Monta o bundle REL de uma ``SolicitacaoMestre`` concluída."""
    from app.models.cadastros_saude import Medico, UnidadeSaude
    from app.models.lab_fase6 import (
        ItemSolic,
        Laboratorio,
        SolicitacaoMestre,
    )
    from app.models.lab_exames import SigtapProcedimento
    from app.models.tfd import Paciente

    solicitacao = db.get(SolicitacaoMestre, solicitacao_id)
    if solicitacao is None:
        raise RndsErroValidacao("Solicitação laboratorial não encontrada.")
    paciente = db.get(Paciente, solicitacao.paciente_id)
    if paciente is None:
        raise RndsErroValidacao("Paciente da solicitação não encontrado.")
    laboratorio = db.get(Laboratorio, solicitacao.laboratorio_id)
    unidade = (
        db.get(UnidadeSaude, solicitacao.unidade_saude_id)
        if solicitacao.unidade_saude_id
        else None
    )
    if unidade is None and laboratorio is not None:
        unidade = laboratorio
    medico = db.get(Medico, solicitacao.medico_id) if solicitacao.medico_id else None
    if medico is None:
        raise RndsErroValidacao(
            "Solicitação sem profissional requisitante com CBO (EHR-ERR906).",
            codigo="EHR-ERR906",
        )
    itens = db.exec(
        select(ItemSolic).where(ItemSolic.solicitacao_id == solicitacao_id)
    ).all()
    if not itens:
        raise RndsErroValidacao("Solicitação sem itens para envio.")
    procs = db.exec(
        select(SigtapProcedimento).where(
            SigtapProcedimento.id.in_([i.sigtap_id for i in itens])
        )
    ).all()
    procs_por_id = {p.id: p for p in procs}
    cfg = carregar_config(db)
    bundle = build_bundle_rel(
        paciente=paciente,
        solicitacao=solicitacao,
        itens=itens,
        procs_por_id=procs_por_id,
        laboratorio=laboratorio,
        medico=medico,
        unidade=unidade,
        id_solicitante=identificador_solicitante(cfg),
    )
    return bundle, solicitacao, paciente.id


def montar_solicitacao_para_regulacao(
    db: Session, solicitacao_id: int, tipo: str = "RAC"
) -> tuple[dict[str, Any], Any, int | None]:
    """Monta Bundle RAC/RIRA (regulação) de uma solicitação laboratorial."""
    from app.models.cadastros_saude import Medico, UnidadeSaude
    from app.models.lab_fase6 import ItemSolic, Laboratorio, SolicitacaoMestre
    from app.models.lab_exames import SigtapProcedimento
    from app.models.tfd import Paciente

    solicitacao = db.get(SolicitacaoMestre, solicitacao_id)
    if solicitacao is None:
        raise RndsErroValidacao("Solicitação laboratorial não encontrada.")
    paciente = db.get(Paciente, solicitacao.paciente_id)
    if paciente is None:
        raise RndsErroValidacao("Paciente da solicitação não encontrado.")
    laboratorio = db.get(Laboratorio, solicitacao.laboratorio_id)
    unidade = (
        db.get(UnidadeSaude, solicitacao.unidade_saude_id)
        if solicitacao.unidade_saude_id
        else None
    ) or laboratorio
    medico = db.get(Medico, solicitacao.medico_id) if solicitacao.medico_id else None
    if medico is None:
        raise RndsErroValidacao(
            "Solicitação sem profissional requisitante com CBO (EHR-ERR906).",
            codigo="EHR-ERR906",
        )
    itens = db.exec(
        select(ItemSolic).where(ItemSolic.solicitacao_id == solicitacao_id)
    ).all()
    procs = db.exec(
        select(SigtapProcedimento).where(
            SigtapProcedimento.id.in_([i.sigtap_id for i in itens])
        )
    ).all()
    cfg = carregar_config(db)
    bundle = build_bundle_rac(
        paciente=paciente,
        solicitacao=solicitacao,
        itens=itens,
        procs_por_id={p.id: p for p in procs},
        medico=medico,
        unidade=unidade,
        id_solicitante=identificador_solicitante(cfg),
        tipo=tipo,
    )
    return bundle, solicitacao, paciente.id


def enfileirar_resultado_laboratorial(
    db: Session, solicitacao_id: int, *, usuario: str = "sistema"
) -> Any | None:
    """Enfileira REL de uma solicitação REALIZADA quando a automação está ligada.

    Não levanta exceção externa: a conclusão do laudo nunca pode falhar por
    indisponibilidade da RNDS. Duplicidades são ignoradas silenciosamente.
    """
    try:
        from app.models.integracoes import IntegrationSettings, RndsEnvioLog

        conf = db.exec(
            select(IntegrationSettings).where(IntegrationSettings.id == 1)
        ).first()
        if conf is None or not bool(conf.rnds_enviar_resultados_automatico):
            return None
        bundle, solicitacao, paciente_id = montar_rel_para_solicitacao(
            db, solicitacao_id
        )
        sistema, valor = _bundle_identifier_valor(bundle)
        chave = f"{sistema}|{valor}"[:500]
        if _buscar_envio_existente(db, chave) is not None:
            return None
        if db.exec(
            select(RndsEnvioLog)
            .where(RndsEnvioLog.recurso_id == solicitacao_id)
            .where(RndsEnvioLog.tipo_recurso == "REL")
            .where(RndsEnvioLog.status.in_([STATUS_PENDENTE, STATUS_ENVIADO]))
        ).first():
            return None
        return _criar_log(
            db,
            bundle,
            tipo_recurso="REL",
            recurso_id=solicitacao_id,
            paciente_id=paciente_id,
            ambiente=carregar_config(db).ambiente,
            usuario=usuario,
            medico_id=getattr(solicitacao, "medico_id", None),
        )
    except Exception as exc:
        logger.warning("Não foi possível enfileirar REL da solicitação %s: %s", solicitacao_id, exc)
        try:
            db.rollback()
        except Exception:
            pass
        return None


# ------------------------------------------------------------------- prontidão


def prontidao(db: Session) -> dict[str, Any]:
    """Checklist operacional de prontidão para a RNDS (sem chamada externa).

    Este checklist é local: certificado, chave, identificador do solicitante,
    CNES autorizado e dados mínimos. A prova de conectividade real é feita por
    ``testar_conexao`` (token + ``/fhir/r4/metadata``).
    """
    from app.models.cadastros_saude import Medico, UnidadeSaude

    cfg = carregar_config(db)
    cert = info_certificado(cfg.cert_pem)
    chave_ok = validar_chave_privada(cfg.key_pem)

    itens: list[dict[str, Any]] = []

    def item(chave: str, rotulo: str, ok: bool, detalhe: str = "") -> None:
        itens.append({"chave": chave, "rotulo": rotulo, "ok": bool(ok), "detalhe": detalhe})

    item(
        "ambiente",
        "Ambiente configurado (Homologação/Produção MG)",
        cfg.ambiente in AMBIENTES,
        f"Ambiente atual: {cfg.ambiente}",
    )
    urls_ok = (
        cfg.auth_url.startswith("https://")
        and cfg.services_url.startswith("https://")
        and "/fhir/r4" not in cfg.services_url
    )
    item(
        "urls",
        "URLs oficiais do ambiente (auth e FHIR)",
        urls_ok,
        f"Auth: {cfg.auth_url} · FHIR: {cfg.services_url}",
    )
    try:
        identificador_ok = bool(identificador_solicitante(cfg))
    except RndsErroConfiguracao:
        identificador_ok = False
    item(
        "identificador_solicitante",
        "Identificador do solicitante (DATASUS) configurado",
        identificador_ok,
        "Sufixo do Bundle.identifier (BRRNDS-<identificador>); não é o CNES",
    )
    item(
        "certificado",
        "Certificado ICP-Brasil válido e no prazo",
        bool(cert.get("configurado")) and not cert.get("ilegivel") and not cert.get("expirado"),
        (
            f"Válido até {cert.get('valido_ate')} ({cert.get('dias_restantes')} dias)"
            if cert.get("configurado") and not cert.get("ilegivel")
            else "Certificado não enviado ou ilegível"
        ),
    )
    item("chave", "Chave privada PEM válida", chave_ok)
    item(
        "cns_profissional",
        "CNS de profissional válido (módulo 11)",
        _algum_cns_valido(db),
        "Necessário para o header Authorization dos EHR Services",
    )
    unidades = db.exec(select(UnidadeSaude).where(UnidadeSaude.ativo == True)).all()  # noqa: E712
    cnes_ok = any(valida_cnes(so_digitos(u.cnes or ""))[0] for u in unidades)
    item("cnes", "CNES de estabelecimento válido (7 dígitos)", cnes_ok)
    cnes_autorizado = so_digitos(
        str(getattr(_config_banco(db), "rnds_cnes_autorizado", "") or "")
    )
    item(
        "cnes_autorizado",
        "CNES autorizado pela credencial DATASUS",
        bool(cnes_autorizado) and valida_cnes(cnes_autorizado)[0],
        (
            f"CNES autorizado: {cnes_autorizado}"
            if cnes_autorizado
            else "Informe em Configurações → RNDS o CNES vinculado ao credenciamento"
        ),
    )
    medicos = db.exec(select(Medico).where(Medico.ativo == True)).all()  # noqa: E712
    cbo_ok = any(so_digitos(m.cbo_codigo or "") for m in medicos)
    item("cbo", "CBO preenchido nos profissionais requisitantes", cbo_ok)
    item(
        "vinculo_profissional",
        "Profissional com CNS/CBO vinculado a uma unidade",
        _vinculo_profissional_ok(db),
        "O RNDS exige profissional lotado no estabelecimento autorizado (EHR-ERR906)",
    )
    item(
        "anti_duplicidade",
        "Identificador único por Bundle (anti EHR-ERR866)",
        True,
        "Bundle.identifier persistido em rnds_envio_logs",
    )

    return {
        "ok": all(i["ok"] for i in itens),
        "ambiente": cfg.ambiente,
        "link": "configurado" if all(i["ok"] for i in itens) else "pendente",
        "certificado": cert,
        "chave_configurada": chave_ok,
        "itens": itens,
        "pendencias": [f"{i['rotulo']}: {i['detalhe']}" for i in itens if not i["ok"]],
    }


def _config_banco(db: Session) -> Any:
    from app.models.integracoes import IntegrationSettings

    return db.exec(
        select(IntegrationSettings).where(IntegrationSettings.id == 1)
    ).first()


def _algum_cns_valido(db: Session) -> bool:
    from app.models.cadastros_saude import Medico

    for medico in db.exec(select(Medico).where(Medico.ativo == True)).all():  # noqa: E712
        if valida_cns(so_digitos(medico.cns or ""))[0]:
            return True
    return False


def _vinculo_profissional_ok(db: Session) -> bool:
    """Verifica ao menos um vínculo profissional ↔ unidade no cadastro local."""
    from app.models.cadastros_saude import Medico, UnidadeMedico, UnidadeSaude

    if db.exec(select(UnidadeMedico).where(UnidadeMedico.ativo == True)).first():  # noqa: E712
        return True
    if db.exec(
        select(UnidadeSaude).where(
            UnidadeSaude.ativo == True,  # noqa: E712
            UnidadeSaude.medico_id.is_not(None),
        )
    ).first():
        return True
    for medico in db.exec(select(Medico).where(Medico.ativo == True)).all():  # noqa: E712
        if so_digitos(medico.cns or "") and (medico.unidades_ids or "").strip():
            return True
    return False


def testar_conexao(db: Session) -> dict[str, Any]:
    """Executa o fluxo real: mTLS + token + ``/fhir/r4/metadata`` (somente GET).

    Não envia Bundle nem altera dados. O teste não é bloqueado por pendências
    de cadastro (identificador, CNES autorizado): elas aparecem como avisos e
    o envio continua bloqueado até serem resolvidas.
    """
    cfg = carregar_config(db)
    check = prontidao(db)
    pendencias = list(check["pendencias"])
    cert = check["certificado"]

    if not cfg.cert_pem or not cfg.key_pem or cert.get("expirado") or cert.get("ilegivel"):
        return {
            "ok": False,
            "ambiente": cfg.ambiente,
            "link": "pendente",
            "detalhe": "Certificado e chave privada válidos são obrigatórios para o mTLS.",
            "pendencias": pendencias,
            "certificado": cert,
            "chave_configurada": check["chave_configurada"],
            "token_obtido": False,
            "metadata_ok": False,
            "latencia_ms": None,
        }

    inicio = time.monotonic()
    try:
        token = obter_token(cfg, force=True)
        metadata = consultar_metadata(cfg, token, client=None)
    except Exception as exc:
        pendencias.append(str(exc)[:500])
        return {
            "ok": False,
            "ambiente": cfg.ambiente,
            "link": "pendente",
            "detalhe": f"Falha ao autenticar/consultar a RNDS: {str(exc)[:400]}",
            "pendencias": pendencias,
            "certificado": cert,
            "chave_configurada": check["chave_configurada"],
            "token_obtido": False,
            "metadata_ok": False,
            "latencia_ms": int((time.monotonic() - inicio) * 1000),
        }

    servidor = (metadata.get("software") or {}).get("name") or ""
    versao = (metadata.get("software") or {}).get("version") or ""
    fhir_version = str(metadata.get("fhirVersion") or "")
    profissional = ""
    vinculo = ""
    try:
        cns, nome = resolver_cns_profissional(db, cfg=cfg)
        consultar_profissional(cfg, token, cns, client=None)
        profissional = f"{nome} (CNS {cns})"
        conf = _config_banco(db)
        cnes_autorizado = so_digitos(str(getattr(conf, "rnds_cnes_autorizado", "") or ""))
        if cnes_autorizado:
            consultar_vinculo_profissional(cfg, token, cns, cnes_autorizado, client=None)
            vinculo = f"CNES {cnes_autorizado}"
    except Exception as exc:
        pendencias.append(f"Profissional: {str(exc)[:300]}")
    ms = int((time.monotonic() - inicio) * 1000)
    return {
        "ok": True,
        "ambiente": cfg.ambiente,
        "link": "conectado",
        "detalhe": (
            "Handshake mTLS, token JWT e CapabilityStatement FHIR concluídos "
            f"({ms} ms). Servidor: {servidor} {versao} (FHIR {fhir_version})."
            + (f" Profissional verificado: {profissional}." if profissional else "")
            + (f" Vínculo verificado: {vinculo}." if vinculo else "")
        ),
        "pendencias": pendencias,
        "certificado": cert,
        "chave_configurada": check["chave_configurada"],
        "token_obtido": True,
        "metadata_ok": True,
        "servidor": f"{servidor} {versao}".strip(),
        "fhir_version": fhir_version,
        "profissional_verificado": bool(profissional),
        "vinculo_verificado": bool(vinculo),
        "latencia_ms": ms,
    }
