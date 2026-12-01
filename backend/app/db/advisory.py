"""Locks distribuídos (advisory locks) seguros para jobs de background.

No PostgreSQL o advisory lock é de **sessão**: deve ser liberado na MESMA
conexão que o adquiriu. Usar a `Session` do SQLAlchemy para adquirir e liberar
é frágil com pool de conexões: a sessão pode ser reciclada no meio do job, e o
`pg_advisory_unlock` acaba executando em outra conexão — o PostgreSQL então
emite ``WARNING: you don't own a lock of type ExclusiveLock`` e o lock fica
preso em uma conexão do pool.

Este helper segura uma conexão dedicada fora do pool durante todo o job,
garantindo que a liberação aconteça exatamente onde o lock foi adquirido.
"""

from contextlib import contextmanager

from sqlalchemy import text


@contextmanager
def advisory_lock(engine, lock_id: int, *, bloqueante: bool = False):
    """Adquire um advisory lock em conexão dedicada.

    Yields ``True`` quando o lock foi obtido e ``False`` quando outro processo
    já está com ele (comportamento de ``pg_try_advisory_lock``). Em bancos que
    não são PostgreSQL (SQLite nos testes) sempre yields ``True``.
    """
    if getattr(engine.dialect, "name", "") != "postgresql":
        yield True
        return

    conn = engine.connect()
    adquirido = False
    try:
        sql = (
            "SELECT pg_advisory_lock(CAST(:lock_id AS bigint))"
            if bloqueante
            else "SELECT pg_try_advisory_lock(CAST(:lock_id AS bigint))"
        )
        adquirido = bool(
            conn.execute(text(sql), {"lock_id": int(lock_id)}).scalar()
        )
        conn.commit()
        yield adquirido
    finally:
        if adquirido:
            try:
                conn.execute(
                    text("SELECT pg_advisory_unlock(CAST(:lock_id AS bigint))"),
                    {"lock_id": int(lock_id)},
                )
                conn.commit()
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
        try:
            conn.close()
        except Exception:
            pass
