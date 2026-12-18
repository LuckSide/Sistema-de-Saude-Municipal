"""Integrações (admin): e-SUS APS/PEC, RNDS e importação de filas (CSV/XLSX).

Tudo restrito a superuser com senha OK. Segredos nunca retornam em claro.
"""

import logging
import os
import re
import time
from datetime import datetime

logger = logging.getLogger(__name__)

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.core.deps import get_db, require_senha_ok, require_superuser
from app.services.permissoes import need_any_perm, need_perm
from app.models.integracoes import IntegrationSettings
from app.models.user import User
from app.services.importacao_filas import MAX_BYTES, MAX_LINHAS, ler_csv, ler_xlsx, ler_xml, processar_linhas

router = APIRouter()

FONTES_PEC = ("auto", "postgres", "files", "mock")
AMBIENTES_RNDS = ("homologacao", "producao")
MAX_PFX_BYTES = 4 * 1024 * 1024
URL_RE = re.compile(r"^https?://[A-Za-z0-9._:-]{1,200}(/[A-Za-z0-9._~:/?#@!$&'()*+,;=-]{0,200})?$")


def get_conf(db: Session) -> IntegrationSettings:
    obj = db.exec(select(IntegrationSettings).where(IntegrationSettings.id == 1)).first()
    if not obj:
        obj = IntegrationSettings(id=1)
        db.add(obj)
        db.commit()
        db.refresh(obj)
    return obj


def mascarar_dsn(dsn: str) -> str:
    """Mostra só esquema + host + banco (sem usuário/senha)."""
    if not dsn:
        return ""
    m = re.match(r"^(\w+://)([^@]*@)?([^/]+)(/.*)?$", dsn.strip())
    if not m:
        return "configurado"
    return f"{m.group(1)}****@{m.group(3)}{m.group(4) or ''}"


def resumo_cert(pem: str) -> str:
    try:
        from cryptography import x509
        from cryptography.hazmat.backends import default_backend

        cert = x509.load_pem_x509_certificate(pem.encode(), default_backend())
        subj = cert.subject.rfc4514_string()
        return subj[:160]
    except Exception:
        return ""


def pec_efetivo(db: Session | None = None) -> tuple[str, str]:
    """(fonte, dsn) — banco prevalece quando preenchido; senão env."""
    fonte = (os.getenv("PEC_FONTE", "auto") or "auto").strip().lower()
    dsn = (os.getenv("PEC_DATABASE_URL", "") or "").strip()
    try:
        if db is None:
            from sqlmodel import Session as S

            from app.db.session import engine

            with S(engine) as s:
                c = s.exec(select(IntegrationSettings).where(IntegrationSettings.id == 1)).first()
        else:
            c = db.exec(select(IntegrationSettings).where(IntegrationSettings.id == 1)).first()
        if c:
            if (c.pec_fonte or "").strip() in FONTES_PEC:
                fonte = c.pec_fonte.strip()
            # Se SSH estiver habilitado e host configurado, garante o túnel e aponta p/ a porta local
            if c.pec_ssh_habilitado and (c.pec_ssh_host or "").strip():
                from app.services.pec_tunnel import garantir_tunel_db

                ativo, dsn_tunel = garantir_tunel_db(c)
                if ativo and dsn_tunel:
                    dsn = dsn_tunel
            elif (c.pec_database_url or "").strip():
                dsn = c.pec_database_url.strip()
            elif (c.pec_usuario or "").strip() and (c.pec_senha or "").strip() and (c.pec_servidor_url or "").strip():
                from urllib.parse import quote_plus
                host = c.pec_servidor_url.replace("http://", "").replace("https://", "").split(":")[0].split("/")[0]
                banco = c.pec_banco_nome or "esus"
                dsn = f"postgresql://{quote_plus(c.pec_usuario)}:{quote_plus(c.pec_senha)}@{host}:5432/{quote_plus(banco)}"
    except Exception:
        pass
    if fonte not in FONTES_PEC:
        fonte = "auto"
    return fonte, dsn


class IntegracoesOut(BaseModel):
    model_config = {"extra": "forbid"}

    pec_fonte: str = "auto"
    pec_servidor_url: str = ""
    pec_banco_nome: str = "esus"
    pec_usuario: str = ""
    pec_senha_configurada: bool = False
    pec_database_configurada: bool = False
    pec_database_resumo: str = ""
    # SSH Tunnel
    pec_ssh_habilitado: bool = False
    pec_ssh_host: str = ""
    pec_ssh_porta: int = 22
    pec_ssh_usuario: str = ""
    pec_ssh_senha_configurada: bool = False
    pec_ssh_chave_configurada: bool = False
    pec_porta_local: int = 5433
    pec_ssh_tunel_ativo: bool = False

    # Sincronização Periódica de Pacientes
    pec_sync_automatica: bool = True
    pec_sync_intervalo_horas: int = 6
    pec_sync_ultima_execucao: datetime | None = None
    pec_sync_ultimo_status: str = ""
    pec_sync_total_pacientes: int = 0
    pec_sync_em_execucao: bool = False

    rnds_ambiente: str = "homologacao"
    rnds_identificador_solicitante: str = ""
    rnds_cnes_autorizado: str = ""
    rnds_auth_url: str = ""
    rnds_services_url: str = ""
    rnds_cert_configurado: bool = False
    rnds_cert_resumo: str = ""
    rnds_key_configurada: bool = False
    rnds_enviar_resultados_automatico: bool = False
    rnds_sync_intervalo_minutos: int = 15
    rnds_ultima_execucao: datetime | None = None
    rnds_ultimo_status: str = ""

    # --- RMDS (SES-MG / Res. 11.569/2026) ---
    rmds_habilitado: bool = False
    rmds_adesao_status: str = "nao_aderido"
    rmds_termo_adesao: str = ""
    rmds_ponto_focal_titular: str = ""
    rmds_ponto_focal_suplente: str = ""
    rmds_unidade_regional: str = "SRS Passos"
    rmds_ambiente: str = "homologacao"
    rmds_endpoint_url: str = ""
    rmds_auth_url: str = ""
    rmds_auth_tipo: str = "oauth2_mtls"
    rmds_client_id: str = ""
    rmds_secret_configurado: bool = False
    rmds_cert_configurado: bool = False
    rmds_cert_resumo: str = ""
    rmds_key_configurada: bool = False
    rmds_dominios_json: str = "{}"
    rmds_envio_automatico: bool = False
    rmds_intervalo_horas: int = 24
    rmds_ultima_execucao: datetime | None = None
    rmds_ultimo_status: str = ""
    rmds_ultima_competencia: str = ""
    rmds_ultimo_erro: str = ""
    rmds_ignorar_ja_enviado_rnds: bool = True


class PecIn(BaseModel):
    model_config = {"extra": "forbid"}

    pec_fonte: str | None = Field(default=None, pattern="^(auto|postgres|files|mock)$")
    pec_servidor_url: str | None = Field(default=None, max_length=255)
    pec_banco_nome: str | None = Field(default=None, max_length=80)
    pec_usuario: str | None = Field(default=None, max_length=120)
    pec_senha: str | None = Field(default=None, max_length=255)
    pec_database_url: str | None = Field(default=None, max_length=500)
    # SSH Tunnel
    pec_ssh_habilitado: bool | None = Field(default=None)
    pec_ssh_host: str | None = Field(default=None, max_length=150)
    pec_ssh_porta: int | None = Field(default=None)
    pec_ssh_usuario: str | None = Field(default=None, max_length=120)
    pec_ssh_senha: str | None = Field(default=None, max_length=255)
    pec_ssh_chave_privada: str | None = Field(default=None, max_length=8000)
    pec_porta_local: int | None = Field(default=None)


class PecSyncConfigIn(BaseModel):
    model_config = {"extra": "forbid"}

    pec_sync_automatica: bool | None = None
    pec_sync_intervalo_horas: int | None = Field(default=None, ge=1, le=168)


class RndsIn(BaseModel):
    model_config = {"extra": "forbid"}

    rnds_ambiente: str | None = Field(default=None, pattern="^(homologacao|producao)$")
    rnds_identificador_solicitante: str | None = Field(default=None, max_length=60)
    rnds_cnes_autorizado: str | None = Field(default=None, max_length=10)
    rnds_auth_url: str | None = Field(default=None, max_length=500)
    rnds_services_url: str | None = Field(default=None, max_length=500)
    rnds_cert_pem: str | None = Field(default=None, max_length=8000)
    rnds_key_pem: str | None = Field(default=None, max_length=8000)
    rnds_enviar_resultados_automatico: bool | None = None
    rnds_sync_intervalo_minutos: int | None = Field(default=None, ge=1, le=1440)


def _out(c: IntegrationSettings) -> IntegracoesOut:
    from app.services.pec_tunnel import status_tunel
    from app.services.pec_sync import is_sync_running

    tunel_st = status_tunel(c.pec_porta_local or 5433)
    banco_configurado = bool((c.pec_database_url or "").strip()) or bool(
        c.pec_ssh_habilitado and (c.pec_ssh_host or "").strip() and (c.pec_usuario or "").strip()
    ) or bool(
        (c.pec_servidor_url or "").strip() and (c.pec_usuario or "").strip() and (c.pec_senha or "").strip()
    )
    resumo_banco = mascarar_dsn(c.pec_database_url or "")
    if not resumo_banco and c.pec_ssh_habilitado and (c.pec_ssh_host or "").strip():
        resumo_banco = f"Túnel SSH ({c.pec_ssh_usuario or 'master'}@{c.pec_ssh_host} -> 127.0.0.1:{c.pec_porta_local or 5433}/{c.pec_banco_nome or 'esus'})"
    elif not resumo_banco and c.pec_servidor_url:
        resumo_banco = f"{c.pec_servidor_url} ({c.pec_banco_nome or 'esus'})"

    return IntegracoesOut(
        pec_fonte=c.pec_fonte or "auto",
        pec_servidor_url=c.pec_servidor_url or "",
        pec_banco_nome=c.pec_banco_nome or "esus",
        pec_usuario=c.pec_usuario or "",
        pec_senha_configurada=bool((c.pec_senha or "").strip()),
        pec_database_configurada=banco_configurado,
        pec_database_resumo=resumo_banco,
        pec_ssh_habilitado=bool(c.pec_ssh_habilitado),
        pec_ssh_host=c.pec_ssh_host or "",
        pec_ssh_porta=c.pec_ssh_porta or 22,
        pec_ssh_usuario=c.pec_ssh_usuario or "",
        pec_ssh_senha_configurada=bool((c.pec_ssh_senha or "").strip()),
        pec_ssh_chave_configurada=bool((c.pec_ssh_chave_privada or "").strip()),
        pec_porta_local=c.pec_porta_local or 5433,
        pec_ssh_tunel_ativo=tunel_st.get("ativo", False),
        pec_sync_automatica=bool(c.pec_sync_automatica),
        pec_sync_intervalo_horas=c.pec_sync_intervalo_horas or 6,
        pec_sync_ultima_execucao=c.pec_sync_ultima_execucao,
        pec_sync_ultimo_status=c.pec_sync_ultimo_status or "",
        pec_sync_total_pacientes=c.pec_sync_total_pacientes or 0,
        pec_sync_em_execucao=is_sync_running(),
        rnds_ambiente=c.rnds_ambiente or "homologacao",
        rnds_identificador_solicitante=c.rnds_identificador_solicitante or "",
        rnds_cnes_autorizado=c.rnds_cnes_autorizado or "",
        rnds_auth_url=c.rnds_auth_url or "",
        rnds_services_url=c.rnds_services_url or "",
        rnds_cert_configurado=bool((c.rnds_cert_pem or "").strip()),
        rnds_cert_resumo=resumo_cert(c.rnds_cert_pem or "") if (c.rnds_cert_pem or "").strip() else "",
        rnds_key_configurada=bool((c.rnds_key_pem or "").strip()),
        rnds_enviar_resultados_automatico=bool(c.rnds_enviar_resultados_automatico),
        rnds_sync_intervalo_minutos=c.rnds_sync_intervalo_minutos or 15,
        rnds_ultima_execucao=c.rnds_ultima_execucao,
        rnds_ultimo_status=c.rnds_ultimo_status or "",
        rmds_habilitado=bool(c.rmds_habilitado),
        rmds_adesao_status=c.rmds_adesao_status or "nao_aderido",
        rmds_termo_adesao=c.rmds_termo_adesao or "",
        rmds_ponto_focal_titular=c.rmds_ponto_focal_titular or "",
        rmds_ponto_focal_suplente=c.rmds_ponto_focal_suplente or "",
        rmds_unidade_regional=c.rmds_unidade_regional or "SRS Passos",
        rmds_ambiente=c.rmds_ambiente or "homologacao",
        rmds_endpoint_url=c.rmds_endpoint_url or "",
        rmds_auth_url=c.rmds_auth_url or "",
        rmds_auth_tipo=c.rmds_auth_tipo or "oauth2_mtls",
        rmds_client_id=c.rmds_client_id or "",
        rmds_secret_configurado=bool((c.rmds_secret or "").strip()),
        rmds_cert_configurado=bool((c.rmds_cert_pem or "").strip()),
        rmds_cert_resumo=resumo_cert(c.rmds_cert_pem or "") if (c.rmds_cert_pem or "").strip() else "",
        rmds_key_configurada=bool((c.rmds_key_pem or "").strip()),
        rmds_dominios_json=c.rmds_dominios_json or "{}",
        rmds_envio_automatico=bool(c.rmds_envio_automatico),
        rmds_intervalo_horas=c.rmds_intervalo_horas or 24,
        rmds_ultima_execucao=c.rmds_ultima_execucao,
        rmds_ultimo_status=c.rmds_ultimo_status or "",
        rmds_ultima_competencia=c.rmds_ultima_competencia or "",
        rmds_ultimo_erro=c.rmds_ultimo_erro or "",
        rmds_ignorar_ja_enviado_rnds=bool(c.rmds_ignorar_ja_enviado_rnds),
    )


@router.get("/integracoes", response_model=IntegracoesOut)
def ler_integracoes(db: Session = Depends(get_db), user: User = Depends(need_any_perm("cfg_filas", "cfg_pec", "cfg_rnds"))):
    _ = user
    return _out(get_conf(db))


@router.put("/integracoes/pec", response_model=IntegracoesOut)
def salvar_pec(data: PecIn, db: Session = Depends(get_db), user: User = Depends(need_perm("cfg_pec", "editar"))):
    _ = user
    c = get_conf(db)
    if data.pec_fonte is not None:
        c.pec_fonte = data.pec_fonte
    if data.pec_servidor_url is not None:
        url = data.pec_servidor_url.strip()
        if url and not URL_RE.match(url):
            raise HTTPException(status_code=400, detail="URL do servidor PEC inválida (use http(s)://...)")
        if url:
            from app.core.security import validar_url_externa_segura
            try:
                url = validar_url_externa_segura(url, permitir_rede_privada=True)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=f"URL do servidor PEC bloqueada: {e}")
        c.pec_servidor_url = url
    if data.pec_banco_nome is not None:
        c.pec_banco_nome = data.pec_banco_nome.strip()
    if data.pec_usuario is not None:
        c.pec_usuario = data.pec_usuario.strip()
    if data.pec_senha is not None:
        c.pec_senha = data.pec_senha  # "" limpa; omitido mantém
    if data.pec_database_url is not None:
        c.pec_database_url = data.pec_database_url.strip()
    # SSH Tunnel
    if data.pec_ssh_habilitado is not None:
        c.pec_ssh_habilitado = data.pec_ssh_habilitado
    if data.pec_ssh_host is not None:
        c.pec_ssh_host = data.pec_ssh_host.strip()
    if data.pec_ssh_porta is not None:
        c.pec_ssh_porta = data.pec_ssh_porta
    if data.pec_ssh_usuario is not None:
        c.pec_ssh_usuario = data.pec_ssh_usuario.strip()
    if data.pec_ssh_senha is not None:
        c.pec_ssh_senha = data.pec_ssh_senha
    if data.pec_ssh_chave_privada is not None:
        c.pec_ssh_chave_privada = data.pec_ssh_chave_privada.strip()
    if data.pec_porta_local is not None:
        c.pec_porta_local = data.pec_porta_local

    db.add(c)
    db.commit()
    db.refresh(c)
    try:
        from app.services import pec as svc
        svc.limpar_cache()
    except Exception:
        pass
    return _out(c)


@router.put("/integracoes/rnds", response_model=IntegracoesOut)
def salvar_rnds(data: RndsIn, db: Session = Depends(get_db), user: User = Depends(need_perm("cfg_rnds", "editar"))):
    _ = user
    c = get_conf(db)
    if data.rnds_ambiente is not None:
        c.rnds_ambiente = data.rnds_ambiente
    if data.rnds_identificador_solicitante is not None:
        import re as _re

        identificador = _re.sub(
            r"[^0-9A-Za-z._-]", "", data.rnds_identificador_solicitante.strip()
        )
        c.rnds_identificador_solicitante = identificador[:60]
    if data.rnds_cnes_autorizado is not None:
        from app.services.validacoes import so_digitos, valida_cnes

        cnes = so_digitos(data.rnds_cnes_autorizado)
        if cnes and not valida_cnes(cnes)[0]:
            raise HTTPException(
                status_code=400,
                detail="CNES autorizado inválido (informe 7 dígitos)",
            )
        c.rnds_cnes_autorizado = cnes
    if data.rnds_auth_url is not None:
        url = data.rnds_auth_url.strip()
        if url:
            from app.core.security import validar_url_externa_segura
            try:
                url = validar_url_externa_segura(url, exigir_https=True)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=f"Auth URL RNDS bloqueada: {e}")
        c.rnds_auth_url = url
    if data.rnds_services_url is not None:
        url = data.rnds_services_url.strip()
        if url:
            from app.core.security import validar_url_externa_segura
            try:
                url = validar_url_externa_segura(url, exigir_https=True)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=f"Services URL RNDS bloqueada: {e}")
        c.rnds_services_url = url
    if data.rnds_cert_pem is not None:
        pem = data.rnds_cert_pem.strip()
        if pem and "BEGIN CERTIFICATE" not in pem:
            raise HTTPException(status_code=400, detail="Certificado inválido (esperado PEM com BEGIN CERTIFICATE)")
        c.rnds_cert_pem = pem
    if data.rnds_key_pem is not None:
        key = data.rnds_key_pem.strip()
        if key and "PRIVATE KEY" not in key:
            raise HTTPException(status_code=400, detail="Chave privada inválida (esperado PEM com PRIVATE KEY)")
        c.rnds_key_pem = key
    if data.rnds_enviar_resultados_automatico is not None:
        c.rnds_enviar_resultados_automatico = data.rnds_enviar_resultados_automatico
    if data.rnds_sync_intervalo_minutos is not None:
        c.rnds_sync_intervalo_minutos = data.rnds_sync_intervalo_minutos
    db.add(c)
    db.commit()
    db.refresh(c)
    try:
        from app.services import pec as svc
        svc.limpar_cache()
    except Exception:
        pass
    return _out(c)


@router.post("/integracoes/rnds/certificado/pfx")
def importar_certificado_rnds_pfx(
    file: UploadFile = File(...),
    senha: str = Form(default=""),
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_rnds", "editar")),
):
    """Importa certificado A1 (.pfx/.p12), extrai o par PEM e salva para o mTLS.

    O arquivo e a senha não ficam armazenados: apenas o certificado e a chave
    privada já convertidos para PEM sem senha (exigência do ``ssl`` do Python).
    """
    _ = user
    from app.services import rnds_service

    nome = (file.filename or "").strip()
    ext = nome.rsplit(".", 1)[-1].lower() if "." in nome else ""
    if ext and ext not in ("pfx", "p12", "pkcs12"):
        raise HTTPException(status_code=400, detail="Envie um arquivo .pfx ou .p12")
    conteudo = file.file.read(MAX_PFX_BYTES + 1)
    if not conteudo:
        raise HTTPException(status_code=400, detail="Arquivo .pfx vazio")
    if len(conteudo) > MAX_PFX_BYTES:
        raise HTTPException(
            status_code=400, detail="Arquivo .pfx acima do limite de tamanho permitido"
        )
    try:
        cert_pem, key_pem, info = rnds_service.extrair_pfx_pem(conteudo, senha)
    except rnds_service.RndsErroConfiguracao as exc:
        raise HTTPException(status_code=400, detail=exc.mensagem)

    c = get_conf(db)
    c.rnds_cert_pem = cert_pem
    c.rnds_key_pem = key_pem
    db.add(c)
    db.commit()
    db.refresh(c)
    rnds_service.limpar_cache_token()
    return {
        "ok": True,
        "arquivo": nome[:120],
        "cadeia": cert_pem.count("BEGIN CERTIFICATE"),
        "certificado": info,
        "detalhe": "Certificado A1 importado; certificado e chave já estão configurados.",
    }


@router.post("/integracoes/pec/testar")
def testar_pec(db: Session = Depends(get_db), user: User = Depends(need_perm("cfg_pec"))):
    """Testa conexão PEC efetiva (banco > env). Suporta Túnel SSH e Conexão Direta."""
    _ = user
    from app.services import pec as svc

    c = get_conf(db)
    fonte, dsn = pec_efetivo(db)
    if fonte == "mock":
        return {"ok": True, "fonte_efetiva": "mock", "detalhe": "Mock ativo (sem banco PEC)"}
    if fonte == "files":
        base_ok = (svc.DATA_DIR / "painel.json").exists() or (svc.DATA_DIR / "painel.csv").exists()
        return {
            "ok": base_ok,
            "fonte_efetiva": "files",
            "detalhe": "Arquivos locais encontrados" if base_ok else "Nenhum painel.json/csv em app/data/pec",
        }
    if not dsn:
        if (svc.DATA_DIR / "painel.json").exists() or (svc.DATA_DIR / "painel.csv").exists():
            return {"ok": True, "fonte_efetiva": "files", "detalhe": "Auto: sem banco configurado, usando arquivos locais"}
        return {"ok": True, "fonte_efetiva": "mock", "detalhe": "Auto: sem banco nem arquivos, usando mock"}
    t0 = time.monotonic()
    try:
        from sqlalchemy import create_engine, text

        eng = create_engine(dsn, pool_pre_ping=True, connect_args={"connect_timeout": 6})
        try:
            with eng.connect() as conn:
                row_db = conn.execute(text("SELECT current_database(), current_user, version()")).first()
                total_cid = 0
                total_cid_ativos = 0
                try:
                    row_cid = conn.execute(text("SELECT count(*) FROM tb_cidadao")).scalar()
                    total_cid = int(row_cid or 0)
                except Exception:
                    pass
                try:
                    row_at = conn.execute(
                        text(
                            "SELECT count(*) FROM tb_cidadao "
                            "WHERE COALESCE(st_ativo::text, '1') IN ('1', 'true', 't', 'TRUE') "
                            "AND COALESCE(st_faleceu::text, '0') NOT IN ('1', 'true', 't', 'TRUE') "
                            "AND dt_obito IS NULL"
                        )
                    ).scalar()
                    total_cid_ativos = int(row_at or 0)
                except Exception:
                    total_cid_ativos = total_cid
                from app.services.pec_sync import _filtrar_tabelas_acessiveis_pec, _inspecionar_colunas_pec

                cols_pec_raw = _inspecionar_colunas_pec(conn)
                _, tabelas_sem_permissao = _filtrar_tabelas_acessiveis_pec(conn, cols_pec_raw)
        finally:
            eng.dispose()
        from app.models.tfd import Paciente as _Pac
        total_locais_ativos = len(
            db.exec(select(_Pac.id).where(_Pac.situacao_cadastral.in_(["ativo", "mudanca_territorio"]))).all()
        )
        ms = int((time.monotonic() - t0) * 1000)
        db_nome = row_db[0] if row_db else (c.pec_banco_nome or "esus")
        user_nome = row_db[1] if row_db else (c.pec_usuario or "painel_readonly")
        tunel_info = "via Túnel SSH Seguro" if c.pec_ssh_habilitado else "Conexão Direta"
        aviso_perm = (
            f" ATENÇÃO: usuário '{user_nome}' sem permissão SELECT em: {', '.join(tabelas_sem_permissao)}."
            if tabelas_sem_permissao
            else ""
        )
        msg = (
            f"Conexão com e-SUS PEC realizada com sucesso ({tunel_info})! Banco '{db_nome}', usuário '{user_nome}', "
            f"{total_cid_ativos:,} cidadãos ativos/vivos de {total_cid:,} registros brutos no PEC "
            f"({total_locais_ativos:,} ativos locais) ({ms}ms).{aviso_perm}"
        )
        return {
            "ok": True,
            "fonte_efetiva": "postgres",
            "latencia_ms": ms,
            "banco": db_nome,
            "usuario": user_nome,
            "total_cidadaos": total_cid,
            "total_cidadaos_ativos": total_cid_ativos,
            "total_pacientes_locais": total_locais_ativos,
            "tunel_ssh": c.pec_ssh_habilitado,
            "tabelas_sem_permissao": tabelas_sem_permissao,
            "detalhe": msg,
        }
    except Exception as e:
        msg = "Erro interno de conexão. Verifique as configurações e os logs."
        return {"ok": False, "fonte_efetiva": "postgres", "detalhe": f"Falha de conexão com e-SUS PEC: {msg}"}


@router.post("/integracoes/pec/sincronizar")
def sincronizar_pec(
    background: bool = Query(default=True),
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_pec", "editar")),
):
    """Dispara a sincronização e consolidação de pacientes e prontuários do e-SUS PEC."""
    _ = user
    from app.services.pec_sync import is_sync_running, sincronizar_pacientes_pec
    from app.services.pec_worker import sincronizar_em_segundo_plano

    if is_sync_running():
        return {
            "ok": True,
            "status": "EM_EXECUCAO",
            "mensagem": "A sincronização de pacientes já está em andamento em segundo plano.",
        }

    if background:
        sincronizar_em_segundo_plano(origem="manual")
        return {
            "ok": True,
            "status": "EM_EXECUCAO",
            "mensagem": "Sincronização iniciada com sucesso em segundo plano.",
        }
    else:
        log = sincronizar_pacientes_pec(db, origem="manual")
        return {
            "ok": log.status == "SUCESSO",
            "status": log.status,
            "mensagem": log.mensagem,
            "total_lidos": log.total_lidos,
            "total_inseridos": log.total_inseridos,
            "total_atualizados": log.total_atualizados,
            "total_duplicados_mesclados": log.total_duplicados_mesclados,
            "total_baixas_fila": getattr(log, "total_baixas_fila", 0) or 0,
            "total_ignorados_pec": getattr(log, "total_ignorados_pec", 0) or 0,
            "total_removidos_inativos": getattr(log, "total_removidos_inativos", 0) or 0,
            "duracao_segundos": log.duracao_segundos,
        }


class PecResetRessincronizarIn(BaseModel):
    limpar_vinculos_operacionais: bool = False
    disparar_sync: bool = True
    senha: str = ""
    confirmacao_explicita: bool = False


@router.get("/integracoes/pec/sync/reset-preview")
def preview_reset_pacientes_pec(
    db: Session = Depends(get_db),
    admin: User = Depends(require_superuser),
):
    """Prévia (dry-run) da limpeza da base de pacientes antes da ressincronização com o e-SUS PEC."""
    _ = admin
    from app.services.pec_sync import obter_preview_reset_pacientes_pec

    return obter_preview_reset_pacientes_pec(db)


@router.post("/integracoes/pec/sync/reset-ressincronizar")
def executar_reset_ressincronizar_pec(
    payload: PecResetRessincronizarIn,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_superuser),
    _senha_guard: User = Depends(require_senha_ok),
):
    """Limpa os pacientes do banco de dados (com senha de superusuário) e dispara ressincronização com o PEC."""
    from app.services.pec_sync import resetar_e_ressincronizar_pacientes_pec

    client_ip = request.client.host if request.client else ""
    user_agent = request.headers.get("user-agent", "")
    return resetar_e_ressincronizar_pacientes_pec(
        db,
        limpar_vinculos_operacionais=payload.limpar_vinculos_operacionais,
        disparar_sync=payload.disparar_sync,
        admin=admin,
        senha=payload.senha,
        confirmacao_explicita=payload.confirmacao_explicita,
        client_ip=client_ip,
        user_agent=user_agent,
    )


@router.post("/integracoes/pec/limpar-duplicados")
def limpar_duplicados_pec(
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_pec", "editar")),
):
    """Unifica cidadãos duplicados em `tfd_pacientes` e remove cadastros fantasmas PEC inelegíveis sem vínculo."""
    _ = user
    from app.services.pec_sync import consolidar_pacientes_duplicados

    return consolidar_pacientes_duplicados(db, remover_inelegiveis_sem_vinculo=True)


@router.post("/integracoes/pec/sincronizar-enderecos")
def sincronizar_enderecos_pec(
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_pec", "editar")),
):
    """Atualiza os endereços dos pacientes locais a partir dos domicílios e cadastros territoriais do e-SUS PEC."""
    _ = user
    from app.services.pec_sync import atualizar_enderecos_pacientes_pec
    return atualizar_enderecos_pacientes_pec(db)


@router.get("/integracoes/pec/sync/status")
def status_sync_pec(db: Session = Depends(get_db), user: User = Depends(need_perm("cfg_pec"))):
    """Consulta o status atual do job de sincronização e o resumo da última execução."""
    _ = user
    from app.models.integracoes import PecSyncLog
    from app.services.pec_sync import is_sync_running

    c = get_conf(db)
    ultimo_log = db.exec(select(PecSyncLog).order_by(PecSyncLog.iniciado_em.desc())).first()

    return {
        "em_execucao": is_sync_running(),
        "automatica": bool(c.pec_sync_automatica),
        "intervalo_horas": c.pec_sync_intervalo_horas or 6,
        "ultima_execucao": c.pec_sync_ultima_execucao,
        "ultimo_status": c.pec_sync_ultimo_status or "",
        "total_pacientes": c.pec_sync_total_pacientes or 0,
        "ultimo_log": {
            "id": ultimo_log.id,
            "iniciado_em": ultimo_log.iniciado_em,
            "finalizado_em": ultimo_log.finalizado_em,
            "status": ultimo_log.status,
            "total_lidos": ultimo_log.total_lidos,
            "total_inseridos": ultimo_log.total_inseridos,
            "total_atualizados": ultimo_log.total_atualizados,
            "total_duplicados_mesclados": ultimo_log.total_duplicados_mesclados,
            "total_baixas_fila": getattr(ultimo_log, "total_baixas_fila", 0) or 0,
            "total_ignorados_pec": getattr(ultimo_log, "total_ignorados_pec", 0) or 0,
            "total_removidos_inativos": getattr(ultimo_log, "total_removidos_inativos", 0) or 0,
            "duracao_segundos": ultimo_log.duracao_segundos,
            "mensagem": ultimo_log.mensagem,
            "origem": ultimo_log.origem,
        } if ultimo_log else None,
    }


@router.get("/integracoes/pec/sync/logs")
def listar_logs_sync_pec(
    limite: int = Query(default=15, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_pec")),
):
    """Retorna os logs recentes de auditoria das sincronizações com o e-SUS PEC."""
    _ = user
    from app.models.integracoes import PecSyncLog

    logs = db.exec(select(PecSyncLog).order_by(PecSyncLog.iniciado_em.desc()).limit(limite)).all()
    return logs


@router.put("/integracoes/pec/sync/config")
def atualizar_config_sync_pec(
    data: PecSyncConfigIn,
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_pec", "editar")),
):
    """Atualiza as configurações do agendamento periódico da sincronização PEC."""
    _ = user
    c = get_conf(db)
    if data.pec_sync_automatica is not None:
        c.pec_sync_automatica = data.pec_sync_automatica
    if data.pec_sync_intervalo_horas is not None:
        c.pec_sync_intervalo_horas = data.pec_sync_intervalo_horas
    db.add(c)
    db.commit()
    db.refresh(c)
    return {
        "ok": True,
        "pec_sync_automatica": c.pec_sync_automatica,
        "pec_sync_intervalo_horas": c.pec_sync_intervalo_horas,
    }


@router.post("/integracoes/rnds/validar")
def validar_rnds(db: Session = Depends(get_db), user: User = Depends(need_perm("cfg_rnds"))):
    """Valida configuração RNDS (campos + certificado). Sem chamada externa."""
    _ = user
    c = get_conf(db)
    pendencias: list[str] = []
    identificador = (c.rnds_identificador_solicitante or "").strip()
    if not identificador:
        pendencias.append(
            "Identificador do solicitante (DATASUS) não configurado — não use o CNES"
        )
    from app.services.validacoes import so_digitos, valida_cnes

    cnes_autorizado = so_digitos(c.rnds_cnes_autorizado or "")
    if not cnes_autorizado:
        pendencias.append("CNES autorizado pela credencial DATASUS não informado")
    elif not valida_cnes(cnes_autorizado)[0]:
        pendencias.append("CNES autorizado inválido (7 dígitos)")
    cert_info: dict = {"configurado": False}
    pem = (c.rnds_cert_pem or "").strip()
    if not pem:
        pendencias.append("Certificado X.509 não enviado")
    else:
        try:
            from cryptography import x509
            from cryptography.hazmat.backends import default_backend

            cert = x509.load_pem_x509_certificate(pem.encode(), default_backend())
            from datetime import datetime, timezone

            agora = datetime.now(timezone.utc)
            # cryptography retorna naive UTC; normaliza
            ini = cert.not_valid_before_utc if hasattr(cert, "not_valid_before_utc") else cert.not_valid_before.replace(tzinfo=timezone.utc)
            fim = cert.not_valid_after_utc if hasattr(cert, "not_valid_after_utc") else cert.not_valid_after.replace(tzinfo=timezone.utc)
            dias = (fim - agora).days
            cert_info = {
                "configurado": True,
                "subject": cert.subject.rfc4514_string()[:160],
                "issuer": cert.issuer.rfc4514_string()[:160],
                "valido_de": ini.date().isoformat(),
                "valido_ate": fim.date().isoformat(),
                "dias_restantes": dias,
                "expirado": dias < 0,
            }
            if dias < 0:
                pendencias.append("Certificado expirado")
            elif dias < 30:
                pendencias.append(f"Certificado expira em {dias} dias — renovar")
        except Exception:
            pendencias.append("Certificado ilegível (PEM inválido)")
    if (c.rnds_key_pem or "").strip():
        try:
            from cryptography.hazmat.backends import default_backend
            from cryptography.hazmat.primitives import serialization

            serialization.load_pem_private_key(
                c.rnds_key_pem.strip().encode(), password=None, backend=default_backend()
            )
            chave_ok = True
        except Exception:
            chave_ok = False
            pendencias.append("Chave privada ilegível (ou protegida por senha — envie sem senha)")
    else:
        chave_ok = False
    return {
        "ok": not pendencias,
        "ambiente": c.rnds_ambiente or "homologacao",
        "link": "configurado" if not pendencias else "pendente",
        "certificado": cert_info,
        "chave_configurada": chave_ok,
        "pendencias": pendencias,
    }


@router.post("/integracoes/filas/importar")
def importar_filas(
    file: UploadFile = File(...),
    simular: bool = Query(default=False),
    criar_pacientes_novos: bool = Query(default=True),
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_filas", "criar")),
):
    """Carga massiva de fila de espera (CSV/XLSX/XML). `simular=true` não grava."""
    _ = user
    nome = (file.filename or "").strip()
    ext = nome.rsplit(".", 1)[-1].lower() if "." in nome else ""
    if ext not in ("csv", "xlsx", "xlsm", "xml"):
        raise HTTPException(status_code=400, detail="Envie .csv, .xlsx ou .xml")
    conteudo = file.file.read(MAX_BYTES + 1)
    if not conteudo:
        raise HTTPException(status_code=400, detail="Arquivo vazio")
    if len(conteudo) > MAX_BYTES:
        raise HTTPException(status_code=400, detail="Arquivo acima do limite de tamanho permitido")
    try:
        raw_start = conteudo.lstrip()[:100].lower()
        if ext == "xml" or raw_start.startswith(b"<?xml") or raw_start.startswith(b"<exames") or raw_start.startswith(b"<root"):
            linhas = ler_xml(conteudo)
        elif ext == "csv":
            linhas = ler_csv(conteudo)
        else:
            linhas = ler_xlsx(conteudo)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not linhas:
        raise HTTPException(status_code=400, detail="Nenhuma linha de dados")
    if len(linhas) > MAX_LINHAS:
        raise HTTPException(status_code=400, detail=f"Acima de {MAX_LINHAS} linhas — divida o arquivo")
    try:
        resumo = processar_linhas(
            linhas,
            db,
            simular=simular,
            criar_pacientes_novos=criar_pacientes_novos,
        )
        if simular:
            db.rollback()
        else:
            db.commit()
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Erro durante importação de filas: %s", e)
        try:
            db.rollback()
        except Exception:
            pass
        raise HTTPException(status_code=500, detail=f"Falha ao importar: {str(e)}")
    return {"simulacao": simular, "arquivo": nome[:120], **resumo}


@router.post("/integracoes/viagens-carro/importar")
def importar_viagens_carro(
    file: UploadFile = File(...),
    simular: bool = Query(default=False),
    criar_pacientes_novos: bool = Query(default=True),
    gerar_faturamento: bool = Query(default=True),
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_filas", "criar")),
):
    """Carga em lote de viagens de carro TFD (.csv ou .json). `simular=true` não grava."""
    from app.services.importacao_viagens_carro import (
        MAX_BYTES_VIAGENS,
        MAX_LINHAS_VIAGENS,
        ler_viagens_carro,
        processar_viagens_carro,
    )

    nome = (file.filename or "").strip()
    ext = nome.rsplit(".", 1)[-1].lower() if "." in nome else ""
    if ext not in ("csv", "json"):
        raise HTTPException(status_code=400, detail="Envie um arquivo .csv ou .json")
    conteudo = file.file.read(MAX_BYTES_VIAGENS + 1)
    if not conteudo:
        raise HTTPException(status_code=400, detail="Arquivo vazio")
    if len(conteudo) > MAX_BYTES_VIAGENS:
        raise HTTPException(status_code=400, detail="Arquivo acima do limite de tamanho permitido")
    try:
        linhas = ler_viagens_carro(conteudo, ext)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not linhas:
        raise HTTPException(status_code=400, detail="Nenhuma linha de dados")
    if len(linhas) > MAX_LINHAS_VIAGENS:
        raise HTTPException(status_code=400, detail=f"Acima de {MAX_LINHAS_VIAGENS} linhas — divida o arquivo")

    ator_nome = (user.nome or user.username or "").strip()
    try:
        resumo = processar_viagens_carro(
            linhas,
            db,
            simular=simular,
            criar_pacientes_novos=criar_pacientes_novos,
            gerar_faturamento=gerar_faturamento,
            ator_nome=ator_nome,
        )
        if simular:
            db.rollback()
        else:
            db.commit()
    except HTTPException:
        raise
    except ValueError as e:
        try:
            db.rollback()
        except Exception:
            pass
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("Erro durante importação de viagens de carro: %s", e)
        try:
            db.rollback()
        except Exception:
            pass
        raise HTTPException(status_code=500, detail=f"Falha ao importar viagens de carro: {str(e)}")
    return {"simulacao": simular, "arquivo": nome[:120], **resumo}
