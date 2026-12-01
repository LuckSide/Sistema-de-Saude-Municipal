from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlmodel import Session

from app.api.v1.apac import router as apac_router
from app.api.v1.auth import router as auth_router
from app.api.v1.auditoria import router as auditoria_router
from app.api.v1.backup import router as backup_router
from app.api.v1.cadastros_saude import router as cadastros_saude_router
from app.api.v1.dashboard import router as dashboard_router
from app.api.v1.gerenciamento_dados import router as gerenciamento_dados_router
from app.api.v1.indicadores import router as indicadores_router
from app.api.v1.integracoes import router as integracoes_router
from app.api.v1.lab import router as lab_router
from app.api.v1.lab_fase6 import router as lab_fase6_router
from app.api.v1.oxigenio import router as oxigenio_router
from app.api.v1.paciente_documentos import router as paciente_documentos_router
from app.api.v1.farmacia import router as farmacia_router
from app.api.v1.faturamento_bpa import router as faturamento_bpa_router
from app.api.v1.producao_ambulatorial import router as producao_ambulatorial_router
from app.api.v1.pec import router as pec_router
from app.api.v1.settings import router as settings_router
from app.api.v1.tfd import router as tfd_router
from app.api.v1.update import router as update_router
from app.api.v1.users import router as users_router
from app.api.v1.suporte import router as suporte_router
from app.api.v1.whatsapp import router as whatsapp_router
from app.core.config import settings
from app.core.audit import AuditMiddleware
from app.db.session import engine, init_db
from app.services.users import ensure_first_superuser
from app.services.pec_worker import iniciar_worker_pec, parar_worker_pec
from app.services.sigtap_worker import iniciar_worker_sigtap, parar_worker_sigtap
from app.services.whatsapp_reminder_worker import (
    iniciar_worker_lembretes_whatsapp,
    parar_worker_lembretes_whatsapp,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    import os
    import logging
    logger = logging.getLogger("uvicorn.error")
    is_prod = (
        os.getenv("ENV", "").lower() in ("production", "prod")
        or os.getenv("PRODUCAO", "").lower() in ("1", "true")
    )
    if settings.SECRET_KEY == "troque-esta-chave-em-producao-32chars-min":
        if is_prod:
            raise RuntimeError(
                "CRITICAL SECURITY FAILURE: Execução em produção bloqueada! "
                "SECRET_KEY padrão detectada. Defina uma chave secreta com no mínimo 32 caracteres hexadecimais no .env "
                "(gerada com 'openssl rand -hex 32')."
            )
        else:
            logger.warning(
                "⚠️  [ALERTA DE SEGURANÇA] SECRET_KEY padrão em uso. Configure uma chave segura no .env para ambientes de produção."
            )
    init_db()
    with Session(engine) as db:
        ensure_first_superuser(
            db, settings.FIRST_SUPERUSER, settings.FIRST_SUPERUSER_PASSWORD
        )
    iniciar_worker_pec()
    iniciar_worker_sigtap()
    iniciar_worker_lembretes_whatsapp()
    _iniciar_higienizacao_startup()
    try:
        yield
    finally:
        parar_worker_pec()
        parar_worker_sigtap()
        parar_worker_lembretes_whatsapp()
        try:
            from app.services.pec_tunnel import parar_tunel
            parar_tunel()
        except Exception:
            pass


def _iniciar_higienizacao_startup() -> None:
    """Executa unificação pesada (SIGTAP/CBOs e deduplicação global de pacientes) em segundo
    plano após a API responder ao healthcheck, evitando timeout de startup em bases grandes.
    """
    import logging
    import os
    import threading
    import time

    from sqlalchemy import text

    if os.environ.get("PYTEST_CURRENT_TEST"):
        return

    def _run():
        log = logging.getLogger("startup_hygiene")
        time.sleep(5)
        lock_conn = None
        eh_lider = False
        if engine.dialect.name == "postgresql":
            try:
                lock_conn = engine.connect()
                eh_lider = bool(lock_conn.execute(text("SELECT pg_try_advisory_lock(847291989)")).scalar())
                lock_conn.commit()
            except Exception:
                eh_lider = True
                if lock_conn is not None:
                    try:
                        lock_conn.close()
                    except Exception:
                        pass
                    lock_conn = None
        else:
            eh_lider = True

        try:
            if not eh_lider:
                return
            with Session(engine) as db:
                try:
                    from app.services.sigtap_hierarquia import seed_arvore_sigtap

                    seed_arvore_sigtap(db)
                except Exception as exc:
                    log.warning(f"Higienização SIGTAP pós-boot: {exc}")
                    db.rollback()
                try:
                    from app.services.cbo_normalizacao import unificar_cbos_duplicados

                    unificar_cbos_duplicados(db)
                except Exception as exc:
                    log.warning(f"Unificação CBO pós-boot: {exc}")
                    db.rollback()
                try:
                    from app.services.pec_sync import consolidar_pacientes_duplicados

                    res = consolidar_pacientes_duplicados(db, remover_inelegiveis_sem_vinculo=True)
                    log.info(f"Consolidação de pacientes pós-boot concluída: {res}")
                except Exception as exc:
                    log.warning(f"Consolidação de pacientes pós-boot: {exc}")
                    db.rollback()
        finally:
            if lock_conn is not None:
                if eh_lider:
                    try:
                        lock_conn.execute(text("SELECT pg_advisory_unlock(847291989)"))
                        lock_conn.commit()
                    except Exception:
                        pass
                try:
                    lock_conn.close()
                except Exception:
                    pass

    threading.Thread(target=_run, daemon=True, name="startup_hygiene").start()


import os as _os

_IS_PROD_ENV = (
    _os.getenv("ENV", "").lower() in ("production", "prod")
    or _os.getenv("PRODUCAO", "").lower() in ("1", "true")
)

app = FastAPI(
    title="Sistema de Saúde — API",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None if _IS_PROD_ENV else "/docs",
    redoc_url=None if _IS_PROD_ENV else "/redoc",
    openapi_url=None if _IS_PROD_ENV else "/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def security_headers(request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains; preload"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    resp.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=(), payment=(), usb=()"
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return resp


# Auditoria global de escritas (roda por fora; nunca quebra a requisição).
app.add_middleware(AuditMiddleware)

app.include_router(cadastros_saude_router, prefix="/api", tags=["cadastros_saude"])
app.include_router(auth_router, prefix="/api", tags=["auth"])
app.include_router(auditoria_router, prefix="/api", tags=["auditoria"])
app.include_router(dashboard_router, prefix="/api", tags=["dashboard"])
app.include_router(users_router, prefix="/api/usuarios", tags=["usuarios"])
app.include_router(tfd_router, prefix="/api/tfd", tags=["tfd"])
app.include_router(apac_router, prefix="/api/apac", tags=["apac"])
app.include_router(oxigenio_router, prefix="/api/oxigenio", tags=["oxigenio"])
app.include_router(farmacia_router, prefix="/api/farmacia", tags=["farmacia"])
app.include_router(lab_router, prefix="/api/lab", tags=["lab"])
app.include_router(lab_fase6_router, prefix="/api", tags=["fase6"])
app.include_router(indicadores_router, prefix="/api", tags=["indicadores"])
app.include_router(integracoes_router, prefix="/api", tags=["integracoes"])
app.include_router(pec_router, prefix="/api", tags=["pec"])
app.include_router(settings_router, prefix="/api", tags=["settings"])
app.include_router(update_router, prefix="/api/update", tags=["update"])
app.include_router(backup_router, prefix="/api/backup", tags=["backup"])
app.include_router(suporte_router, prefix="/api/suporte", tags=["suporte"])
app.include_router(whatsapp_router, prefix="/api", tags=["whatsapp"])
app.include_router(gerenciamento_dados_router, prefix="/api/v1/gerenciamento-dados", tags=["gerenciamento_dados"])
app.include_router(gerenciamento_dados_router, prefix="/api/gerenciamento-dados", tags=["gerenciamento_dados"])
app.include_router(faturamento_bpa_router, prefix="/api/v1/faturamento-bpa", tags=["faturamento_bpa"])
app.include_router(faturamento_bpa_router, prefix="/api/faturamento-bpa", tags=["faturamento_bpa"])
app.include_router(faturamento_bpa_router, prefix="/api/v1/bpa", tags=["faturamento_bpa"])
app.include_router(faturamento_bpa_router, prefix="/api/bpa", tags=["faturamento_bpa"])
app.include_router(producao_ambulatorial_router, prefix="/api/v1/producoes-ambulatoriais", tags=["producao_ambulatorial"])
app.include_router(producao_ambulatorial_router, prefix="/api/producoes-ambulatoriais", tags=["producao_ambulatorial"])
app.include_router(paciente_documentos_router, prefix="/api/v1/paciente-documentos", tags=["paciente_documentos"])
app.include_router(paciente_documentos_router, prefix="/api/paciente-documentos", tags=["paciente_documentos"])


# Compatibilidade de rotas legadas/diretas p/ fila de procedimentos e pacientes
@app.get("/api/fila", include_in_schema=False)
@app.get("/api/procedimentos", include_in_schema=False)
@app.get("/api/procedimentos/fila", include_in_schema=False)
def alias_fila(request: Request):
    from starlette.responses import RedirectResponse
    url = f"/api/tfd/exames?{request.query_params}" if request.query_params else "/api/tfd/exames"
    return RedirectResponse(url=url, status_code=307)


@app.get("/api/pacientes", include_in_schema=False)
@app.get("/api/pacientes/buscar", include_in_schema=False)
def alias_pacientes(request: Request):
    from starlette.responses import RedirectResponse
    destino = "/api/tfd/pacientes/buscar" if "buscar" in request.url.path else "/api/tfd/pacientes"
    url = f"{destino}?{request.query_params}" if request.query_params else destino
    return RedirectResponse(url=url, status_code=307)


@app.get("/health")
@app.get("/api/health")
def health():
    from app.core.version import APP_VERSION, commit_curto

    return {"status": "ok", "versao": APP_VERSION, "commit": commit_curto()}
