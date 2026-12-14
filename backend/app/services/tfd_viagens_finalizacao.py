"""Encerramento automático das viagens do TFD cuja data já passou.

Uma viagem marcada para ontem não pode continuar como ``agendada`` nem manter
passageiros como ``pendente``: isso faz o quadro exibir pacientes "aguardando"
em viagens que já aconteceram. O encerramento é idempotente e roda no worker
dedicado (além do boot), sem disputar CPU com as buscas da API.
"""

from __future__ import annotations

import logging
import threading
from datetime import date

from sqlmodel import Session, select

from app.core.datas import hoje_local
from app.db.advisory import advisory_lock
from app.db.session import engine
from app.models.tfd import Viagem, ViagemPaciente

logger = logging.getLogger("tfd_viagens_finalizacao")

VIAGENS_FINALIZACAO_LOCK = 847291998
_STOP_EVENT = threading.Event()
_WORKER_THREAD: threading.Thread | None = None

STATUS_ENCERRAVEIS = ("agendada", "andamento")


def finalizar_viagens_passadas(db: Session, hoje: date | None = None) -> dict:
    """Conclui viagens anteriores a hoje e confirma passageiros pendentes.

    - Viagens ``agendada``/``andamento`` com data anterior a hoje passam para
      ``concluida`` (exibida como "realizada").
    - Passageiros ainda ``pendente`` nessas viagens passam para ``confirmado``,
      deixando de aparecer como aguardando dentro da viagem.
    - Viagens ``cancelada`` e viagens de hoje/futuras não são tocadas.

    Retorna ``{"viagens": n, "passageiros": n}`` com o total atualizado.
    """
    referencia = hoje or hoje_local()
    viagens = list(
        db.exec(
            select(Viagem).where(
                Viagem.data_viagem < referencia,
                Viagem.status.in_(STATUS_ENCERRAVEIS),
            )
        ).all()
    )
    if not viagens:
        return {"viagens": 0, "passageiros": 0}

    total_passageiros = 0
    for viagem in viagens:
        viagem.status = "concluida"
        db.add(viagem)

        pendentes = list(
            db.exec(
                select(ViagemPaciente).where(
                    ViagemPaciente.viagem_id == viagem.id,
                    ViagemPaciente.status_confirmacao == "pendente",
                )
            ).all()
        )
        for passageiro in pendentes:
            passageiro.status_confirmacao = "confirmado"
            passageiro.presente = True
            db.add(passageiro)
            total_passageiros += 1

    db.commit()
    return {"viagens": len(viagens), "passageiros": total_passageiros}


def _viagens_finalizacao_loop() -> None:
    logger.info("Worker de encerramento de viagens passadas iniciado.")
    # Pequena espera após o boot para não competir com a inicialização da API.
    _STOP_EVENT.wait(20)

    while not _STOP_EVENT.is_set():
        try:
            with advisory_lock(engine, VIAGENS_FINALIZACAO_LOCK) as lider:
                if lider:
                    with Session(engine) as db:
                        try:
                            res = finalizar_viagens_passadas(db)
                            if res["viagens"]:
                                logger.info(
                                    "Viagens passadas encerradas: %s viagem(ns), "
                                    "%s passageiro(s) confirmado(s).",
                                    res["viagens"],
                                    res["passageiros"],
                                )
                        finally:
                            try:
                                db.rollback()
                            except Exception:
                                pass
        except Exception as exc:  # pragma: no cover - depende do banco real
            logger.error("Erro ao encerrar viagens passadas: %s", exc, exc_info=True)

        # Reavalia a cada hora; a virada do dia é capturada no próximo ciclo.
        _STOP_EVENT.wait(3600)

    logger.info("Worker de encerramento de viagens passadas finalizado.")


def iniciar_worker_viagens() -> None:
    """Inicia a thread que encerra viagens passadas periodicamente."""
    global _WORKER_THREAD, _STOP_EVENT
    if _WORKER_THREAD is not None and _WORKER_THREAD.is_alive():
        return

    _STOP_EVENT.clear()
    _WORKER_THREAD = threading.Thread(
        target=_viagens_finalizacao_loop,
        daemon=True,
        name="tfd_viagens_finalizacao",
    )
    _WORKER_THREAD.start()


def parar_worker_viagens() -> None:
    """Para o worker de encerramento de viagens de forma graciosa."""
    global _STOP_EVENT, _WORKER_THREAD
    _STOP_EVENT.set()
    if _WORKER_THREAD is not None and _WORKER_THREAD.is_alive():
        _WORKER_THREAD.join(timeout=3)
    _WORKER_THREAD = None
