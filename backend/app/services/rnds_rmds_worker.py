"""Worker periódico RNDS/RMDS.

* Processa a fila ``rnds_envio_logs`` (resultados laboratoriais enfileirados
  automaticamente) quando ``rnds_enviar_resultados_automatico`` está ligado.
* Gera a remessa RMDS da competência corrente quando ``rmds_envio_automatico``
  está ligado e ainda não existe remessa do mês.

A eleição de líder usa ``pg_advisory_lock`` em conexão dedicada, então só um
processo do cluster executa as rotinas.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime

from sqlmodel import Session, select

from app.db.advisory import advisory_lock
from app.db.session import engine
from app.models.integracoes import IntegrationSettings, RmdsRemessa

logger = logging.getLogger("rnds_rmds_worker")

SCHEDULER_LEADER_LOCK = 847291992
_STOP_EVENT = threading.Event()
_WORKER_THREAD: threading.Thread | None = None


def _loop() -> None:
    logger.info("Worker RNDS/RMDS iniciado.")
    _STOP_EVENT.wait(20)
    while not _STOP_EVENT.is_set():
        try:
            with advisory_lock(engine, SCHEDULER_LEADER_LOCK) as lider:
                if lider:
                    _executar_ciclo()
        except Exception as exc:
            logger.error("Erro no worker RNDS/RMDS: %s", exc, exc_info=True)
        _STOP_EVENT.wait(60)


def _executar_ciclo() -> None:
    from app.services import rmds_service, rnds_service

    with Session(engine) as db:
        try:
            conf = db.exec(
                select(IntegrationSettings).where(IntegrationSettings.id == 1)
            ).first()
            if conf is None:
                return

            if bool(getattr(conf, "rnds_enviar_resultados_automatico", False)):
                enviados = rnds_service.processar_envios_pendentes(db, limite=20)
                if enviados:
                    logger.info("Worker RNDS processou %s envio(s).", enviados)

            if bool(getattr(conf, "rmds_envio_automatico", False)):
                cfg = rmds_service.carregar_config(db)
                competencia = rmds_service.competencia_atual()
                ja_existe = db.exec(
                    select(RmdsRemessa.id)
                    .where(RmdsRemessa.competencia == competencia)
                    .where(RmdsRemessa.status.in_(["GERADO", "ENVIADO"]))
                ).first()
                if not ja_existe:
                    dominios = [d for d, ativo in cfg.dominios.items() if ativo]
                    if dominios:
                        _, remessa, resumo = rmds_service.gerar_pacote(
                            db, competencia, dominios, usuario="worker"
                        )
                        conf.rmds_ultima_execucao = datetime.utcnow()
                        conf.rmds_ultimo_status = "SUCESSO"
                        conf.rmds_ultima_competencia = competencia
                        conf.rmds_ultimo_erro = ""
                        db.add(conf)
                        db.commit()
                        logger.info(
                            "Remessa RMDS %s gerada (%s registros).",
                            competencia,
                            resumo.get("total_registros"),
                        )
                        if remessa is not None and cfg.endpoint_url and cfg.habilitado:
                            rmds_service.enviar_remessa_api(db, remessa.id)
        finally:
            try:
                db.rollback()
            except Exception:
                pass


def iniciar_worker_rnds_rmds() -> None:
    global _WORKER_THREAD, _STOP_EVENT
    if _WORKER_THREAD is not None and _WORKER_THREAD.is_alive():
        return
    _STOP_EVENT.clear()
    _WORKER_THREAD = threading.Thread(
        target=_loop, daemon=True, name="rnds_rmds_worker"
    )
    _WORKER_THREAD.start()


def parar_worker_rnds_rmds() -> None:
    global _STOP_EVENT, _WORKER_THREAD
    _STOP_EVENT.set()
    if _WORKER_THREAD is not None and _WORKER_THREAD.is_alive():
        _WORKER_THREAD.join(timeout=3)
    _WORKER_THREAD = None
