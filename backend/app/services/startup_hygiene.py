"""Higienização pesada executada em segundo plano após o boot.

Roda apenas em um processo (advisory lock) e no processo de background — nunca
nos workers web, para que uma deduplicação grande não dispute CPU com login e
buscas. Tem throttle persistente: mesmo com a API reiniciando várias vezes no
mesmo dia, a rotina pesada roda no máximo uma vez por intervalo.
"""

import logging
import os
import threading
import time
from datetime import datetime, timedelta

from sqlmodel import Session

from app.db.advisory import advisory_lock
from app.db.session import engine

logger = logging.getLogger("startup_hygiene")

LOCK_HIGIENIZACAO = 847291989


def _habilitada() -> bool:
    return os.getenv("STARTUP_HYGIENE_ENABLED", "true").strip().lower() in (
        "1",
        "true",
        "yes",
        "sim",
        "on",
    )


def _intervalo() -> timedelta:
    try:
        horas = int(os.getenv("STARTUP_HYGIENE_INTERVAL_HOURS", "24"))
    except ValueError:
        horas = 24
    return timedelta(hours=max(1, horas))


def _ja_executou_recentemente() -> bool:
    try:
        from app.models.settings import SystemSettings

        with Session(engine) as db:
            cfg = db.get(SystemSettings, 1)
            ultima = getattr(cfg, "higienizacao_executada_em", None) if cfg else None
            if ultima is None:
                return False
            return (datetime.utcnow() - ultima) < _intervalo()
    except Exception:
        return False


def _marcar_execucao() -> None:
    try:
        from app.models.settings import SystemSettings

        with Session(engine) as db:
            cfg = db.get(SystemSettings, 1)
            if cfg is None:
                cfg = SystemSettings(id=1)
            cfg.higienizacao_executada_em = datetime.utcnow()
            db.add(cfg)
            db.commit()
    except Exception as exc:
        logger.warning("Não foi possível registrar a higienização pós-boot: %s", exc)


def _executar(db: Session) -> bool:
    """Executa as rotinas de higienização. Retorna True se ao menos uma concluiu."""
    concluiu = False
    try:
        from app.services.sigtap_hierarquia import seed_arvore_sigtap

        seed_arvore_sigtap(db)
        concluiu = True
    except Exception as exc:
        logger.warning(f"Higienização SIGTAP pós-boot: {exc}")
        db.rollback()
    try:
        from app.services.cbo_normalizacao import unificar_cbos_duplicados

        unificar_cbos_duplicados(db)
        concluiu = True
    except Exception as exc:
        logger.warning(f"Unificação CBO pós-boot: {exc}")
        db.rollback()
    try:
        from app.services.pec_sync import consolidar_pacientes_duplicados

        res = consolidar_pacientes_duplicados(db, remover_inelegiveis_sem_vinculo=True)
        logger.info(f"Consolidação de pacientes pós-boot concluída: {res}")
        concluiu = True
    except Exception as exc:
        logger.warning(f"Consolidação de pacientes pós-boot: {exc}")
        db.rollback()
    return concluiu


def _run() -> None:
    time.sleep(5)

    with advisory_lock(engine, LOCK_HIGIENIZACAO) as lider:
        if not lider:
            logger.info("Higienização pós-boot já em execução em outro processo.")
            return

        # Índices de busca são idempotentes e não bloqueiam (CONCURRENTLY); criar
        # antes da higienização deixa as buscas rápidas já no primeiro boot.
        try:
            from app.db.indices_busca import garantir_indices_busca

            garantir_indices_busca(engine)
        except Exception as exc:
            logger.warning("Preparação dos índices de busca pós-boot: %s", exc)

        if _ja_executou_recentemente():
            logger.info(
                "Higienização pós-boot executada recentemente; pulando até o próximo intervalo."
            )
            return

        with Session(engine) as db:
            concluiu = _executar(db)
        if concluiu:
            _marcar_execucao()
        else:
            logger.warning(
                "Higienização pós-boot não concluiu nenhuma etapa; nova tentativa no próximo boot."
            )


def iniciar_higienizacao_startup() -> None:
    if os.environ.get("PYTEST_CURRENT_TEST") or not _habilitada():
        return
    threading.Thread(target=_run, daemon=True, name="startup_hygiene").start()
