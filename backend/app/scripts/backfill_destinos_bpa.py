"""Backfill manual e idempotente dos destinos TFD para faturamento no BPA.

O mesmo procedimento roda automaticamente no boot (``init_db`` -> ``seed_deslocamento``),
protegido pelo advisory lock do PostgreSQL. Este script existe para operadores
que precisem reaplicá-lo sob demanda, por exemplo após uma importação manual.

Uso (a partir da pasta ``backend``):

    python -m app.scripts.backfill_destinos_bpa
"""

from sqlalchemy import text
from sqlmodel import Session

from app.db.session import engine
from app.services.seed_deslocamento import seed_deslocamento

# Mesmo lock usado por init_db: evita corrida entre o script manual, o boot
# e múltiplos workers Gunicorn.
LOCK_INIT_DB = 847291988


def main() -> None:
    lock_conn = None
    if engine.dialect.name == "postgresql":
        lock_conn = engine.connect()
        lock_conn.execute(text(f"SELECT pg_advisory_lock({LOCK_INIT_DB})"))
        lock_conn.commit()

    try:
        with Session(engine) as db:
            resultado = seed_deslocamento(db)
    finally:
        if lock_conn is not None:
            try:
                lock_conn.execute(text(f"SELECT pg_advisory_unlock({LOCK_INIT_DB})"))
                lock_conn.commit()
            finally:
                lock_conn.close()

    print("Backfill de deslocamento TFD concluído:")
    for chave, valor in resultado.items():
        print(f"  {chave}: {valor}")


if __name__ == "__main__":
    main()
