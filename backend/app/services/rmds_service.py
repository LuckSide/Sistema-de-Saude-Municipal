"""Conector RMDS — Rede Mineira de Dados em Saúde (SES-MG, Res. 11.569/2026).

A RMDS é **complementar** à RNDS: cobre domínios estaduais/municipais
(Regulação/TFD, Assistência Farmacêutica, Encaminhamentos/Teleconsultoria e
Devolutiva da Linha do Tempo do Cuidado). Registros já aceitos pela RNDS
(ex.: resultados laboratoriais REL) são marcados e **não reenviados** em
duplicidade.

Dois modos de interoperabilidade são suportados:

* **API (push/sync)** — cliente HTTP autenticado (Token/mTLS/OAuth2
  parametrizável) e worker periódico protegido por ``pg_advisory_lock``.
* **Exportação em lote** — ZIP com ``dados.json``, ``registros.csv``,
  ``manifest.json`` e SHA-256 por arquivo/pacote, para envio manual por
  competência enquanto a API estadual ainda está em Plano de Trabalho.

Toda consulta/ingestão gera trilha auditável com hash de integridade e
minimização de dados (LGPD).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import ssl
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlmodel import Session, select

from app.core.security import validar_url_externa_segura
from app.models.audit import AuditLog
from app.services.rnds_service import (
    RndsConfig,
    construir_contexto_ssl,
    info_certificado,
    validar_chave_privada,
)
from app.services.validacoes import so_digitos, valida_cns, valida_cpf

logger = logging.getLogger("rmds")

DOMINIOS_VALIDOS = (
    "regulacao_tfd",
    "farmacia",
    "encaminhamentos",
    "devolutiva",
)
DOMINIOS_ROTULOS = {
    "regulacao_tfd": "Regulação e Acesso a Serviços (TFD)",
    "farmacia": "Assistência Farmacêutica (Dispensações)",
    "encaminhamentos": "Atendimentos e Encaminhamentos APS/Especialidades",
    "devolutiva": "Devolutiva da Linha do Tempo do Cuidado",
}
STATUS_ADESAO = ("nao_aderido", "em_plano_de_trabalho", "ativo")

_ENV_AUTH = {
    "homologacao": "https://rmds-hmg.saude.mg.gov.br/api",
    "producao": "https://rmds.saude.mg.gov.br/api",
}


# ------------------------------------------------------------------- config


@dataclass(frozen=True)
class RmdsConfig:
    habilitado: bool
    adesao_status: str
    termo_adesao: str
    ponto_focal_titular: str
    ponto_focal_suplente: str
    unidade_regional: str
    ambiente: str
    endpoint_url: str
    auth_url: str
    auth_tipo: str
    client_id: str
    secret: str
    cert_pem: str
    key_pem: str
    dominios: dict[str, bool]
    envio_automatico: bool
    intervalo_horas: int
    ultima_execucao: datetime | None
    ultimo_status: str
    ultima_competencia: str
    ultimo_erro: str
    ignorar_ja_enviado_rnds: bool


def _campo(conf: Any, nome: str, padrao: str = "") -> str:
    return (getattr(conf, nome, None) or padrao or "").strip()


def _ler_dominios(raw: str) -> dict[str, bool]:
    try:
        dados = json.loads(raw or "{}")
    except Exception:
        dados = {}
    if not isinstance(dados, dict):
        dados = {}
    return {d: bool(dados.get(d, True)) for d in DOMINIOS_VALIDOS}


def carregar_config(db: Session | None = None) -> RmdsConfig:
    conf = None
    if db is not None:
        from app.models.integracoes import IntegrationSettings

        conf = db.exec(
            select(IntegrationSettings).where(IntegrationSettings.id == 1)
        ).first()
    return carregar_config_from(conf)


def carregar_config_from(conf: Any) -> RmdsConfig:
    ambiente = (_campo(conf, "rmds_ambiente") or "homologacao").lower()
    if ambiente not in ("homologacao", "producao"):
        ambiente = "homologacao"
    adesao = (_campo(conf, "rmds_adesao_status") or "nao_aderido").lower()
    if adesao not in STATUS_ADESAO:
        adesao = "nao_aderido"

    return RmdsConfig(
        habilitado=bool(getattr(conf, "rmds_habilitado", False)),
        adesao_status=adesao,
        termo_adesao=_campo(conf, "rmds_termo_adesao"),
        ponto_focal_titular=_campo(conf, "rmds_ponto_focal_titular"),
        ponto_focal_suplente=_campo(conf, "rmds_ponto_focal_suplente"),
        unidade_regional=_campo(conf, "rmds_unidade_regional") or "SRS Passos",
        ambiente=ambiente,
        endpoint_url=(
            _campo(conf, "rmds_endpoint_url")
            or os.getenv("RMDS_ENDPOINT_URL", "")
        ),
        auth_url=(
            _campo(conf, "rmds_auth_url") or os.getenv("RMDS_AUTH_URL", "")
        ),
        auth_tipo=_campo(conf, "rmds_auth_tipo") or "oauth2_mtls",
        client_id=_campo(conf, "rmds_client_id") or os.getenv("RMDS_CLIENT_ID", ""),
        secret=_campo(conf, "rmds_secret") or os.getenv("RMDS_SECRET", ""),
        cert_pem=_campo(conf, "rmds_cert_pem") or os.getenv("RMDS_CERT_PEM", ""),
        key_pem=_campo(conf, "rmds_key_pem") or os.getenv("RMDS_KEY_PEM", ""),
        dominios=_ler_dominios(getattr(conf, "rmds_dominios_json", "{}")),
        envio_automatico=bool(getattr(conf, "rmds_envio_automatico", False)),
        intervalo_horas=int(getattr(conf, "rmds_intervalo_horas", 24) or 24),
        ultima_execucao=getattr(conf, "rmds_ultima_execucao", None),
        ultimo_status=_campo(conf, "rmds_ultimo_status"),
        ultima_competencia=_campo(conf, "rmds_ultima_competencia"),
        ultimo_erro=_campo(conf, "rmds_ultimo_erro"),
        ignorar_ja_enviado_rnds=bool(
            getattr(conf, "rmds_ignorar_ja_enviado_rnds", True)
        ),
    )


def validar_configuracao(db: Session) -> dict[str, Any]:
    cfg = carregar_config(db)
    pendencias: list[str] = []
    itens: list[dict[str, Any]] = []

    def item(chave: str, rotulo: str, ok: bool, detalhe: str = "") -> None:
        itens.append({"chave": chave, "rotulo": rotulo, "ok": bool(ok), "detalhe": detalhe})
        if not ok:
            pendencias.append(f"{rotulo}: {detalhe}" if detalhe else rotulo)

    item(
        "habilitado",
        "Adesão municipal ativa (Termo de Adesão/Plano de Trabalho)",
        cfg.adesao_status in ("em_plano_de_trabalho", "ativo"),
        f"Status de adesão: {cfg.adesao_status}",
    )
    item("termo", "Número do Termo de Adesão informado", bool(cfg.termo_adesao))
    item("ponto_focal", "Ponto Focal Municipal (titular) informado", bool(cfg.ponto_focal_titular))
    item("unidade_regional", "Unidade Regional de Saúde (SRS) informada", bool(cfg.unidade_regional))
    item("endpoint", "Endpoint da RMDS configurado", bool(cfg.endpoint_url))
    if cfg.endpoint_url:
        try:
            validar_url_externa_segura(cfg.endpoint_url, exigir_https=True)
            item("endpoint_seguro", "Endpoint RMDS com HTTPS válido", True)
        except Exception as exc:
            item("endpoint_seguro", "Endpoint RMDS com HTTPS válido", False, str(exc)[:200])
    item("dominios", "Pelo menos um domínio de envio habilitado", any(cfg.dominios.values()))

    cert = info_certificado(cfg.cert_pem)
    chave_ok = validar_chave_privada(cfg.key_pem)
    if cfg.auth_tipo in ("oauth2", "oauth2_mtls", "token"):
        item("client_id", "Client ID SES-MG configurado", bool(cfg.client_id))
        item("secret", "Secret/token SES-MG configurado", bool(cfg.secret))
    if cfg.auth_tipo == "oauth2_mtls" or cfg.cert_pem:
        item(
            "certificado",
            "Certificado X.509 RMDS válido",
            bool(cert.get("configurado")) and not cert.get("ilegivel") and not cert.get("expirado"),
            f"Válido até {cert.get('valido_ate')}" if cert.get("configurado") else "Não enviado",
        )
        item("chave", "Chave privada RMDS válida", chave_ok)

    item(
        "anti_duplicidade",
        "Política anti-duplicidade com a RNDS ativa",
        cfg.ignorar_ja_enviado_rnds,
        "Resultados REL já aceitos pela RNDS não são reenviados à RMDS",
    )

    return {
        "ok": not pendencias,
        "habilitado": cfg.habilitado,
        "adesao_status": cfg.adesao_status,
        "ambiente": cfg.ambiente,
        "dominios": cfg.dominios,
        "itens": itens,
        "pendencias": pendencias,
        "certificado": cert,
        "chave_ok": chave_ok,
    }


# ------------------------------------------------------------------- HTTP/S


def _cliente_http(cfg: RmdsConfig):
    import httpx

    ctx: ssl.SSLContext | bool = True
    if cfg.cert_pem and cfg.key_pem:
        rnds_cfg = RndsConfig(
            ambiente=cfg.ambiente,
            client_id=cfg.client_id,
            secret=cfg.secret,
            cert_pem=cfg.cert_pem,
            key_pem=cfg.key_pem,
            auth_url=cfg.auth_url,
            services_url=cfg.endpoint_url,
        )
        ctx = construir_contexto_ssl(rnds_cfg)
    return httpx.Client(
        verify=ctx, timeout=httpx.Timeout(20.0, connect=10.0), follow_redirects=False
    )


def _token_rmds(cfg: RmdsConfig, client: Any = None) -> str | None:
    """Obtém token OAuth2/token conforme o tipo configurado (best-effort)."""
    if not cfg.auth_url or not cfg.client_id or not cfg.secret:
        return None
    proprio = client is None
    http = client or _cliente_http(cfg)
    try:
        if cfg.auth_tipo == "token":
            resposta = http.get(
                cfg.auth_url, headers={"Authorization": cfg.secret}
            )
        else:
            resposta = http.post(
                cfg.auth_url,
                data={"grant_type": "client_credentials"},
                auth=(cfg.client_id, cfg.secret),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        if resposta.status_code >= 400:
            raise RuntimeError(f"RMDS Auth HTTP {resposta.status_code}")
        try:
            corpo = resposta.json()
        except Exception:
            corpo = {}
        return str(corpo.get("access_token") or corpo.get("token") or "").strip() or None
    finally:
        if proprio:
            try:
                http.close()
            except Exception:
                pass


def testar_conexao(db: Session, client: Any = None) -> dict[str, Any]:
    cfg = carregar_config(db)
    check = validar_configuracao(db)
    if cfg.adesao_status == "nao_aderido":
        return {
            "ok": False,
            "ambiente": cfg.ambiente,
            "link": "pendente",
            "adesao_status": cfg.adesao_status,
            "detalhe": (
                "Município ainda não aderido à RMDS. Formalize o Termo de Adesão "
                "com a SRS Passos antes de habilitar o envio automático."
            ),
            "pendencias": check["pendencias"],
        }
    if not cfg.endpoint_url:
        return {
            "ok": False,
            "ambiente": cfg.ambiente,
            "link": "pendente",
            "adesao_status": cfg.adesao_status,
            "detalhe": "Endpoint da RMDS não configurado.",
            "pendencias": check["pendencias"],
        }
    if check["pendencias"]:
        return {
            "ok": False,
            "ambiente": cfg.ambiente,
            "link": "pendente",
            "adesao_status": cfg.adesao_status,
            "detalhe": "Configuração incompleta: " + "; ".join(check["pendencias"][:5]),
            "pendencias": check["pendencias"],
        }
    import time

    inicio = time.monotonic()
    proprio = client is None
    http = client or _cliente_http(cfg)
    try:
        token = _token_rmds(cfg, client=http)
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        resposta = http.get(cfg.endpoint_url, headers=headers)
        ms = int((time.monotonic() - inicio) * 1000)
        if resposta.status_code >= 500:
            return {
                "ok": False,
                "ambiente": cfg.ambiente,
                "link": "pendente",
                "adesao_status": cfg.adesao_status,
                "detalhe": f"Endpoint RMDS respondeu HTTP {resposta.status_code}.",
                "pendencias": check["pendencias"],
                "latencia_ms": ms,
            }
        return {
            "ok": True,
            "ambiente": cfg.ambiente,
            "link": "configurado",
            "adesao_status": cfg.adesao_status,
            "detalhe": (
                "Conexão com a RMDS (SES-MG) validada com sucesso "
                f"(HTTP {resposta.status_code}, {ms} ms)."
            ),
            "pendencias": [],
            "latencia_ms": ms,
            "auth_tipo": cfg.auth_tipo,
        }
    except Exception as exc:
        return {
            "ok": False,
            "ambiente": cfg.ambiente,
            "link": "pendente",
            "adesao_status": cfg.adesao_status,
            "detalhe": f"Falha ao conectar na RMDS: {str(exc)[:400]}",
            "pendencias": check["pendencias"],
        }
    finally:
        if proprio:
            try:
                http.close()
            except Exception:
                pass


# ---------------------------------------------------------------- coleta LGPD


def _periodo(competencia: str) -> tuple[date, date]:
    try:
        ano, mes = competencia.split("-")
        inicio = date(int(ano), int(mes), 1)
        fim = (
            date(int(ano) + (1 if int(mes) == 12 else 0), 1 if int(mes) == 12 else int(mes) + 1, 1)
            - timedelta(days=1)
        )
        return inicio, fim
    except Exception:
        hoje = date.today()
        inicio = date(hoje.year, hoje.month, 1)
        fim = hoje
        return inicio, fim


def _competencia_atual() -> str:
    return date.today().strftime("%Y-%m")


def competencia_atual() -> str:
    return _competencia_atual()


def _paciente_minimo(paciente: Any) -> dict[str, Any]:
    """Minimização: somente o necessário p/ continuidade do cuidado e linkage."""
    if paciente is None:
        return {}
    return {
        "cpf": so_digitos(getattr(paciente, "cpf", "") or ""),
        "cns": so_digitos(getattr(paciente, "cns", "") or ""),
        "nome": (getattr(paciente, "nome", "") or "")[:150],
        "nome_social": (getattr(paciente, "nome_social", "") or "")[:150],
        "nascimento": (
            getattr(paciente, "nascimento").isoformat()
            if getattr(paciente, "nascimento", None)
            else None
        ),
        "sexo": (getattr(paciente, "sexo", "") or "")[:20],
        "municipio": (getattr(paciente, "municipio", "") or "")[:100],
        "unidade_cnes": so_digitos(getattr(paciente, "unidade_cnes", "") or ""),
        "equipe_ine": (getattr(paciente, "equipe_ine", "") or "")[:20],
    }


def _rnds_aceitou(db: Session, *, tipo: str, recurso_id: int | None = None) -> bool:
    from app.models.integracoes import RndsEnvioLog

    if not recurso_id:
        return False
    return (
        db.exec(
            select(RndsEnvioLog.id)
            .where(RndsEnvioLog.tipo_recurso == tipo)
            .where(RndsEnvioLog.recurso_id == recurso_id)
            .where(RndsEnvioLog.status == "ENVIADO")
        ).first()
        is not None
    )


def _coletar_regulacao_tfd(db: Session, inicio: date, fim: date) -> list[dict[str, Any]]:
    from app.models.tfd import Paciente, Viagem, ViagemPaciente

    registros: list[dict[str, Any]] = []
    viagens = db.exec(
        select(Viagem)
        .where(Viagem.data_viagem >= inicio)
        .where(Viagem.data_viagem <= fim)
        .order_by(Viagem.data_viagem, Viagem.id)
    ).all()
    for viagem in viagens:
        passageiros = db.exec(
            select(ViagemPaciente).where(ViagemPaciente.viagem_id == viagem.id)
        ).all()
        if not passageiros:
            passageiros = [None]  # type: ignore[list-item]
        for passageiro in passageiros:
            paciente = (
                db.get(Paciente, passageiro.paciente_id) if passageiro is not None else None
            )
            registros.append(
                {
                    "dominio": "regulacao_tfd",
                    "tipo": "viagem_tfd",
                    "chave": f"tfd-viagem-{viagem.id}-pac-{getattr(passageiro, 'paciente_id', 0)}",
                    "data_evento": viagem.data_viagem.isoformat(),
                    "status": viagem.status,
                    "procedimento": viagem.finalidade,
                    "destino": viagem.destino,
                    "estabelecimento_destino": viagem.unidade,
                    "municipio_destino": viagem.destino,
                    "unidade_solicitante": viagem.departamento or viagem.ponto_saida,
                    "profissional": "",
                    "cbo_codigo": "",
                    "paciente": _paciente_minimo(paciente),
                    "origem_rnds": False,
                }
            )
    return registros


def _cpf_cns_do_texto(*valores: str) -> tuple[str, str]:
    cpf = cns = ""
    for valor in valores:
        d = so_digitos(valor or "")
        if not cpf and len(d) == 11 and valida_cpf(d)[0]:
            cpf = d
        elif not cns and len(d) == 15 and valida_cns(d)[0]:
            cns = d
    return cpf, cns


def _coletar_farmacia(db: Session, inicio: date, fim: date) -> list[dict[str, Any]]:
    from app.models.farmacia import MovimentacaoMedicamento
    from app.models.tfd import Paciente

    ini_dt = datetime.combine(inicio, datetime.min.time())
    fim_dt = datetime.combine(fim + timedelta(days=1), datetime.min.time())
    movs = db.exec(
        select(MovimentacaoMedicamento)
        .where(MovimentacaoMedicamento.tipo == "SAIDA_DISPENSACAO")
        .where(MovimentacaoMedicamento.created_at >= ini_dt)
        .where(MovimentacaoMedicamento.created_at < fim_dt)
        .order_by(MovimentacaoMedicamento.id)
    ).all()
    registros: list[dict[str, Any]] = []
    for mov in movs:
        cpf, cns = _cpf_cns_do_texto(mov.paciente_cpf, mov.paciente_cns)
        paciente = None
        if cns:
            paciente = db.exec(select(Paciente).where(Paciente.cns == cns)).first()
        if paciente is None and cpf:
            paciente = db.exec(select(Paciente).where(Paciente.cpf == cpf)).first()
        dados_paciente = _paciente_minimo(paciente) if paciente else {
            "cpf": cpf,
            "cns": cns,
            "nome": (mov.paciente_nome or "")[:150],
        }
        registros.append(
            {
                "dominio": "farmacia",
                "tipo": "dispensacao_medicamento",
                "chave": f"farm-dispensacao-{mov.id}",
                "data_evento": mov.created_at.date().isoformat(),
                "status": "DISPENSADO",
                "procedimento": (mov.medicamento_nome or "")[:200],
                "quantidade": mov.quantidade,
                "documento_referencia": (mov.documento_referencia or "")[:100],
                "profissional": (mov.prescritor_nome or "")[:150],
                "cbo_codigo": "",
                "paciente": dados_paciente,
                "origem_rnds": False,
            }
        )
    return registros


def _coletar_encaminhamentos(db: Session, inicio: date, fim: date) -> list[dict[str, Any]]:
    from app.models.lab_fase6 import SolicitacaoMestre
    from app.models.tfd import ExameFila, Paciente

    exames = db.exec(
        select(ExameFila)
        .where(ExameFila.data_pedido >= inicio)
        .where(ExameFila.data_pedido <= fim)
        .where(ExameFila.ativo == True)  # noqa: E712
        .order_by(ExameFila.id)
    ).all()
    registros: list[dict[str, Any]] = []
    for exame in exames:
        paciente = db.get(Paciente, exame.paciente_id)
        # Anti-duplicidade: se o pedido virou solicitação laboratorial já
        # transmitida à RNDS (REL), não reenvia o mesmo evento à RMDS.
        master = db.exec(
            select(SolicitacaoMestre).where(SolicitacaoMestre.origem_fila_id == exame.id)
        ).first()
        if master is not None and _rnds_aceitou(db, tipo="REL", recurso_id=master.id):
            registros.append(
                {
                    "dominio": "encaminhamentos",
                    "tipo": "encaminhamento_exame",
                    "chave": f"encaminhamento-exame-{exame.id}",
                    "data_evento": exame.data_pedido.isoformat() if exame.data_pedido else None,
                    "status": exame.status,
                    "procedimento": (exame.exame or "")[:200],
                    "estabelecimento_destino": (exame.unidade_nome or "")[:200],
                    "profissional": (exame.medico_nome or exame.medico_solicitante or "")[:150],
                    "cbo_codigo": so_digitos(exame.medico_cbo_codigo or ""),
                    "paciente": _paciente_minimo(paciente),
                    "origem_rnds": True,
                }
            )
            continue
        registros.append(
            {
                "dominio": "encaminhamentos",
                "tipo": "encaminhamento_exame",
                "chave": f"encaminhamento-exame-{exame.id}",
                "data_evento": exame.data_pedido.isoformat() if exame.data_pedido else None,
                "status": exame.status,
                "procedimento": (exame.exame or "")[:200],
                "estabelecimento_destino": (exame.unidade_nome or "")[:200],
                "profissional": (exame.medico_nome or exame.medico_solicitante or "")[:150],
                "cbo_codigo": so_digitos(exame.medico_cbo_codigo or ""),
                "paciente": _paciente_minimo(paciente),
                "origem_rnds": False,
            }
        )
    return registros


def coletar_registros(
    db: Session, competencia: str, dominios: list[str] | None = None
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Coleta e normaliza registros estaduais/municipais da competência."""
    inicio, fim = _periodo(competencia)
    selecionados = [d for d in (dominios or list(DOMINIOS_VALIDOS)) if d in DOMINIOS_VALIDOS]
    registros: list[dict[str, Any]] = []
    resumo = {"coletados": 0, "ignorados_rnds": 0, "por_dominio": {}}
    if "regulacao_tfd" in selecionados:
        registros.extend(_coletar_regulacao_tfd(db, inicio, fim))
    if "farmacia" in selecionados:
        registros.extend(_coletar_farmacia(db, inicio, fim))
    if "encaminhamentos" in selecionados:
        registros.extend(_coletar_encaminhamentos(db, inicio, fim))

    finais = []
    for reg in registros:
        if reg.get("origem_rnds") and carregar_config(db).ignorar_ja_enviado_rnds:
            resumo["ignorados_rnds"] += 1
            continue
        finais.append(reg)
        resumo["por_dominio"][reg["dominio"]] = resumo["por_dominio"].get(reg["dominio"], 0) + 1
    resumo["coletados"] = len(finais)
    return finais, resumo


# --------------------------------------------------------- pacote de remessa


def _serializar_csv(registros: list[dict[str, Any]]) -> bytes:
    campos = [
        "dominio",
        "tipo",
        "chave",
        "data_evento",
        "status",
        "procedimento",
        "quantidade",
        "estabelecimento_destino",
        "municipio_destino",
        "unidade_solicitante",
        "profissional",
        "cbo_codigo",
        "paciente_cpf",
        "paciente_cns",
        "paciente_nome",
        "paciente_nascimento",
        "paciente_sexo",
        "paciente_municipio",
        "paciente_unidade_cnes",
        "paciente_equipe_ine",
        "origem_rnds",
    ]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=campos, extrasaction="ignore")
    writer.writeheader()
    for reg in registros:
        pac = reg.get("paciente") or {}
        writer.writerow(
            {
                "dominio": reg.get("dominio"),
                "tipo": reg.get("tipo"),
                "chave": reg.get("chave"),
                "data_evento": reg.get("data_evento"),
                "status": reg.get("status"),
                "procedimento": reg.get("procedimento"),
                "quantidade": reg.get("quantidade", ""),
                "estabelecimento_destino": reg.get("estabelecimento_destino", ""),
                "municipio_destino": reg.get("municipio_destino", ""),
                "unidade_solicitante": reg.get("unidade_solicitante", ""),
                "profissional": reg.get("profissional", ""),
                "cbo_codigo": reg.get("cbo_codigo", ""),
                "paciente_cpf": pac.get("cpf", ""),
                "paciente_cns": pac.get("cns", ""),
                "paciente_nome": pac.get("nome", ""),
                "paciente_nascimento": pac.get("nascimento", ""),
                "paciente_sexo": pac.get("sexo", ""),
                "paciente_municipio": pac.get("municipio", ""),
                "paciente_unidade_cnes": pac.get("unidade_cnes", ""),
                "paciente_equipe_ine": pac.get("equipe_ine", ""),
                "origem_rnds": "SIM" if reg.get("origem_rnds") else "NAO",
            }
        )
    return buf.getvalue().encode("utf-8-sig")


def _sha256(bytes_: bytes) -> str:
    return hashlib.sha256(bytes_).hexdigest()


def gerar_pacote(
    db: Session,
    competencia: str,
    dominios: list[str],
    *,
    usuario: str = "",
    persistir: bool = True,
) -> tuple[bytes, Any, dict[str, Any]]:
    """Gera ZIP RMDS com dados.json, registros.csv, manifesto e SHA-256."""
    from app.models.integracoes import RmdsRemessa

    cfg = carregar_config(db)
    registros, resumo = coletar_registros(db, competencia, dominios)

    dados = {
        "versao": "1.0",
        "padrao": "RMDS-SES-MG",
        "resolucao": "SES/MG nº 11.569/2026",
        "orgao_gestor": {
            "municipio": "Guapé",
            "uf": "MG",
            "unidade_regional": cfg.unidade_regional,
            "ponto_focal_titular": cfg.ponto_focal_titular,
            "ponto_focal_suplente": cfg.ponto_focal_suplente,
            "termo_adesao": cfg.termo_adesao,
        },
        "competencia": competencia,
        "gerado_em": datetime.now(timezone.utc).isoformat(),
        "dominios": dominios,
        "total_registros": len(registros),
        "resumo": resumo,
        "politica_anti_duplicidade": {
            "rnds_complementar": True,
            "ignorar_ja_enviado_rnds": cfg.ignorar_ja_enviado_rnds,
            "total_ignorados_rnds": resumo.get("ignorados_rnds", 0),
        },
        "minimizacao_lgpd": [
            "Somente dados necessários à continuidade do cuidado e ao planejamento",
            "Sem diagnóstico clínico, sem resultado de exame e sem dados sensíveis além do necessário",
            "Eventos laboratoriais já aceitos pela RNDS não são reenviados",
        ],
        "registros": registros,
    }
    dados_json = json.dumps(dados, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
    registros_csv = _serializar_csv(registros)

    arquivos = [
        {"nome": "dados.json", "sha256": _sha256(dados_json), "tamanho_bytes": len(dados_json)},
        {"nome": "registros.csv", "sha256": _sha256(registros_csv), "tamanho_bytes": len(registros_csv)},
    ]
    manifesto = {
        "padrao": "RMDS-SES-MG",
        "resolucao": "SES/MG nº 11.569/2026",
        "competencia": competencia,
        "gerado_em": datetime.now(timezone.utc).isoformat(),
        "total_registros": len(registros),
        "arquivos": arquivos,
        "algoritmo_integridade": "SHA-256",
    }
    manifesto_json = json.dumps(manifesto, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
    manifesto["sha256_manifesto"] = _sha256(manifesto_json)
    manifesto_final = json.dumps(manifesto, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")

    nome = f"RMDS_GUAPE_{competencia.replace('-', '_')}.zip"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for nome_arq, conteudo in (
            ("dados.json", dados_json),
            ("registros.csv", registros_csv),
            ("manifest.json", manifesto_final),
        ):
            info = zipfile.ZipInfo(nome_arq, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, conteudo)
    conteudo_zip = buf.getvalue()
    sha_zip = _sha256(conteudo_zip)

    remessa = None
    if persistir:
        remessa = RmdsRemessa(
            competencia=competencia,
            dominios_json=json.dumps(dominios),
            nome_arquivo=nome,
            sha256=sha_zip,
            tamanho_bytes=len(conteudo_zip),
            total_registros=len(registros),
            status="GERADO",
            conteudo=conteudo_zip,
            criado_por=(usuario or "")[:120],
        )
        db.add(remessa)
        db.commit()
        db.refresh(remessa)
        _auditar(
            db,
            usuario=usuario,
            acao="RMDS_REMESSA_GERADA",
            entidade="RMDS_REMESSA",
            entidade_id=remessa.id,
            detalhes={
                "competencia": competencia,
                "dominios": dominios,
                "total_registros": len(registros),
                "sha256": sha_zip,
                "ignorados_rnds": resumo.get("ignorados_rnds", 0),
            },
        )

    resultado = {
        "nome_arquivo": nome,
        "sha256": sha_zip,
        "tamanho_bytes": len(conteudo_zip),
        "total_registros": len(registros),
        "resumo": resumo,
        "manifesto": manifesto,
    }
    return conteudo_zip, remessa, resultado


def enviar_remessa_api(
    db: Session, remessa_id: int, *, client: Any = None
) -> dict[str, Any]:
    """Push/sync de uma remessa já gerada (quando a API SES-MG está liberada)."""
    from app.models.integracoes import RmdsEnvioLog, RmdsRemessa

    cfg = carregar_config(db)
    remessa = db.get(RmdsRemessa, remessa_id)
    if remessa is None:
        raise ValueError("Remessa RMDS não encontrada.")
    if not cfg.endpoint_url:
        raise ValueError("Endpoint RMDS não configurado.")

    log = RmdsEnvioLog(
        remessa_id=remessa.id,
        competencia=remessa.competencia,
        status="PENDENTE",
        criado_por="sistema",
    )
    db.add(log)
    db.commit()
    db.refresh(log)

    proprio = client is None
    http = client or _cliente_http(cfg)
    try:
        token = _token_rmds(cfg, client=http)
        headers = {"Content-Type": "application/zip"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        resposta = http.post(
            f"{cfg.endpoint_url.rstrip('/')}/remessas",
            headers=headers,
            content=remessa.conteudo,
        )
        log.http_status = int(resposta.status_code)
        if resposta.status_code < 400:
            log.status = "ENVIADO"
            remessa.status = "ENVIADO"
            detalhe = "Remessa aceita pela RMDS."
        else:
            log.status = "REJEITADO"
            detalhe = f"RMDS respondeu HTTP {resposta.status_code}."
        log.detalhe = detalhe[:2000]
        log.finalizado_em = datetime.utcnow()
        db.add(log)
        db.add(remessa)
        db.commit()
        return {"ok": log.status == "ENVIADO", "status": log.status, "detalhe": detalhe}
    except Exception as exc:
        log.status = "ERRO_TRANSPORTE"
        log.detalhe = str(exc)[:2000]
        log.finalizado_em = datetime.utcnow()
        db.add(log)
        db.commit()
        return {"ok": False, "status": log.status, "detalhe": str(exc)[:400]}
    finally:
        if proprio:
            try:
                http.close()
            except Exception:
                pass


# ------------------------------------------------------- devolutiva / timeline


def _canonical_hash(payload: dict[str, Any]) -> str:
    canon = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def _encontrar_paciente_unificado(db: Session, cpf: str, cns: str):
    from app.models.tfd import Paciente

    if cns:
        pac = db.exec(
            select(Paciente)
            .where(Paciente.cns == cns)
            .order_by(Paciente.id)
        ).first()
        if pac is not None:
            return pac
    if cpf:
        pac = db.exec(
            select(Paciente)
            .where(Paciente.cpf == cpf)
            .order_by(Paciente.id)
        ).first()
        if pac is not None:
            return pac
    return None


def _auditar(
    db: Session,
    *,
    usuario: str,
    acao: str,
    entidade: str,
    entidade_id: int | None,
    detalhes: dict[str, Any],
) -> None:
    try:
        db.add(
            AuditLog(
                user_name=(usuario or "")[:120],
                action=acao[:60],
                entity=entidade[:40],
                entity_id=entidade_id,
                details=json.dumps(detalhes, ensure_ascii=False)[:20000],
                timestamp=datetime.utcnow(),
            )
        )
        db.commit()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass


def receber_devolutiva(
    db: Session, payload: dict[str, Any], *, usuario: str = "", client_ip: str = ""
) -> dict[str, Any]:
    """Ingere evento da devolutiva RMDS e vincula ao paciente unificado do PEC.

    Nunca cria paciente novo: quando não há CPF/CNS correspondente, o evento é
    preservado como ``nao_vinculado`` para conciliação manual.
    """
    from app.models.integracoes import RmdsDevolutivaEvento

    if not isinstance(payload, dict):
        raise ValueError("Payload da devolutiva deve ser um objeto JSON.")

    eventos = payload.get("eventos") if isinstance(payload.get("eventos"), list) else [payload]
    resultados: list[dict[str, Any]] = []
    for evento in eventos:
        if not isinstance(evento, dict):
            continue
        dados = evento.get("dados") if isinstance(evento.get("dados"), dict) else evento
        cpf, cns = _cpf_cns_do_texto(
            str(dados.get("cpf") or ""),
            str(dados.get("cns") or ""),
            str(dados.get("paciente", {}).get("cpf") if isinstance(dados.get("paciente"), dict) else ""),
            str(dados.get("paciente", {}).get("cns") if isinstance(dados.get("paciente"), dict) else ""),
        )
        paciente = _encontrar_paciente_unificado(db, cpf, cns)
        hash_calc = _canonical_hash(evento)
        hash_informado = str(evento.get("hash_integridade") or dados.get("hash_integridade") or "").strip()
        if hash_informado and hash_informado.lower() != hash_calc.lower():
            raise ValueError(
                "Hash de integridade da devolutiva não confere com o payload recebido."
            )
        chave = str(
            evento.get("chave_externa")
            or dados.get("chave_externa")
            or dados.get("id_evento")
            or hash_calc
        )[:120]

        existente = db.exec(
            select(RmdsDevolutivaEvento).where(RmdsDevolutivaEvento.chave_externa == chave)
        ).first()

        data_evento = None
        for chave_data in ("data_evento", "data", "data_atendimento", "data_realizacao"):
            valor = dados.get(chave_data)
            if valor:
                try:
                    data_evento = date.fromisoformat(str(valor)[:10])
                except Exception:
                    data_evento = None
                break

        campos = dict(
            paciente_id=(paciente.id if paciente is not None else None),
            cpf=cpf,
            cns=cns,
            nome=str(dados.get("nome") or dados.get("paciente_nome") or (getattr(paciente, "nome", "") if paciente else ""))[:200],
            tipo_evento=str(dados.get("tipo_evento") or dados.get("tipo") or evento.get("tipo") or "atendimento")[:40],
            data_evento=data_evento,
            estabelecimento=str(dados.get("estabelecimento") or dados.get("unidade") or "")[:200],
            municipio=str(dados.get("municipio") or "")[:120],
            profissional=str(dados.get("profissional") or dados.get("medico") or "")[:150],
            cbo_codigo=so_digitos(str(dados.get("cbo_codigo") or dados.get("cbo") or ""))[:10],
            descricao=str(dados.get("descricao") or dados.get("resumo") or "")[:5000],
            origem=str(evento.get("origem") or payload.get("origem") or "RMDS")[:80],
            status="vinculado" if paciente is not None else "nao_vinculado",
            payload_json=json.dumps(evento, ensure_ascii=False)[:200000],
            hash_integridade=hash_calc,
            recebido_por=(usuario or "")[:120],
        )

        if existente is not None:
            for k, v in campos.items():
                setattr(existente, k, v)
            existente.processado_em = datetime.utcnow()
            db.add(existente)
            db.commit()
            db.refresh(existente)
            registro = existente
        else:
            registro = RmdsDevolutivaEvento(chave_externa=chave, **campos)
            db.add(registro)
            db.commit()
            db.refresh(registro)

        _auditar(
            db,
            usuario=usuario,
            acao="RMDS_DEVOLUTIVA_INGESTAO",
            entidade="RMDS_DEVOLUTIVA",
            entidade_id=registro.id,
            detalhes={
                "chave_externa": chave,
                "paciente_id": registro.paciente_id,
                "tipo_evento": registro.tipo_evento,
                "hash_integridade": hash_calc,
                "status": registro.status,
                "client_ip": client_ip,
            },
        )
        resultados.append(
            {
                "id": registro.id,
                "chave_externa": chave,
                "paciente_id": registro.paciente_id,
                "status": registro.status,
                "hash_integridade": hash_calc,
            }
        )

    return {
        "ok": True,
        "total": len(resultados),
        "vinculados": sum(1 for r in resultados if r["status"] == "vinculado"),
        "nao_vinculados": sum(1 for r in resultados if r["status"] == "nao_vinculado"),
        "eventos": resultados,
    }


def linha_tempo_paciente(
    db: Session, paciente_id: int, *, usuario: str = "", client_ip: str = ""
) -> dict[str, Any]:
    from app.models.integracoes import RmdsDevolutivaEvento
    from app.models.tfd import Paciente

    paciente = db.get(Paciente, paciente_id)
    if paciente is None:
        raise ValueError("Paciente não encontrado.")
    eventos = db.exec(
        select(RmdsDevolutivaEvento)
        .where(RmdsDevolutivaEvento.paciente_id == paciente_id)
        .order_by(
            RmdsDevolutivaEvento.data_evento.desc(),
            RmdsDevolutivaEvento.recebido_em.desc(),
        )
    ).all()
    _auditar(
        db,
        usuario=usuario,
        acao="RMDS_LINHA_TEMPO_CONSULTA",
        entidade="RMDS_DEVOLUTIVA",
        entidade_id=paciente_id,
        detalhes={
            "paciente_id": paciente_id,
            "total_eventos": len(eventos),
            "client_ip": client_ip,
        },
    )
    return {
        "paciente_id": paciente_id,
        "paciente_nome": paciente.nome,
        "fonte": "RMDS / SES-MG",
        "total": len(eventos),
        "eventos": [
            {
                "id": e.id,
                "tipo_evento": e.tipo_evento,
                "data_evento": e.data_evento.isoformat() if e.data_evento else None,
                "estabelecimento": e.estabelecimento,
                "municipio": e.municipio,
                "profissional": e.profissional,
                "cbo_codigo": e.cbo_codigo,
                "descricao": e.descricao,
                "origem": e.origem,
                "status": e.status,
                "hash_integridade": e.hash_integridade,
                "recebido_em": e.recebido_em.isoformat() if e.recebido_em else None,
            }
            for e in eventos
        ],
    }
