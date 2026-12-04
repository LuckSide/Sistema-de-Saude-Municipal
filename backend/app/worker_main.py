"""Processo dedicado aos jobs de background.

Antes, cada worker do Gunicorn subia três threads de rotinas periódicas
(sincronização PEC, SIGTAP/SIA, lembretes de WhatsApp) e a higienização
pós-boot. Em produção com 4 workers isso significava 4 processos acordando
para consultar o banco e, quando uma sincronização rodava, disputando CPU com
login e buscas.

Agora a API sobe com ``BACKGROUND_WORKERS_ENABLED=false`` e este processo
(um só, com limite próprio de CPU/memória) executa as rotinas. Os locks
distribuídos continuam garantindo que nada rode em duplicidade.
"""

import logging
import os
import signal
import sys
import threading

from app.services.pec_worker import iniciar_worker_pec, parar_worker_pec
from app.services.rnds_rmds_worker import (
    iniciar_worker_rnds_rmds,
    parar_worker_rnds_rmds,
)
from app.services.sigtap_worker import iniciar_worker_sigtap, parar_worker_sigtap
from app.services.startup_hygiene import iniciar_higienizacao_startup
from app.services.whatsapp_reminder_worker import (
    iniciar_worker_lembretes_whatsapp,
    parar_worker_lembretes_whatsapp,
)


def _configurar_log() -> None:
    nivel = os.getenv("BACKGROUND_LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        level=getattr(logging, nivel, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
        force=True,
    )


def main() -> int:
    _configurar_log()
    log = logging.getLogger("background_worker")

    parar = threading.Event()

    def _sinal(signum, _frame):
        log.info("Sinal %s recebido; encerrando jobs de background...", signum)
        parar.set()

    signal.signal(signal.SIGTERM, _sinal)
    signal.signal(signal.SIGINT, _sinal)

    log.info("Iniciando processo de jobs de background.")
    iniciar_worker_pec()
    iniciar_worker_sigtap()
    iniciar_worker_lembretes_whatsapp()
    iniciar_worker_rnds_rmds()
    iniciar_higienizacao_startup()

    while not parar.is_set():
        parar.wait(60)

    parar_worker_pec()
    parar_worker_sigtap()
    parar_worker_lembretes_whatsapp()
    parar_worker_rnds_rmds()
    try:
        from app.services.pec_tunnel import parar_tunel

        parar_tunel()
    except Exception:
        pass
    log.info("Jobs de background encerrados.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
