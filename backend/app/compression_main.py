"""Entrada do serviço dedicado de compressão de documentos.

Roda em container próprio (limite de CPU/memória próprio), sem disputar
recursos com API e demais workers. Pode ser iniciado com:

    python -m app.compression_main
"""

import logging
import os
import signal
import sys
import threading

from app.services.document_compression_worker import iniciar_worker_compressao


def _configurar_log() -> None:
    nivel = os.getenv("COMPRESSION_LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        level=getattr(logging, nivel, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
        force=True,
    )


def main() -> int:
    _configurar_log()
    log = logging.getLogger("document_compression_main")
    parar = threading.Event()

    def _sinal(signum, _frame):
        log.info("Sinal %s recebido; encerrando compressor de documentos...", signum)
        parar.set()

    signal.signal(signal.SIGTERM, _sinal)
    signal.signal(signal.SIGINT, _sinal)
    try:
        iniciar_worker_compressao(parar)
    except KeyboardInterrupt:
        parar.set()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
