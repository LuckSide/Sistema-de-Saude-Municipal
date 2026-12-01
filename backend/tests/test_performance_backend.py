"""Testes das otimizações de desempenho (índices de busca, locks e workers)."""

from sqlalchemy import create_engine

from app.db.advisory import advisory_lock
from app.db.indices_busca import garantir_indices_busca


def test_advisory_lock_e_noop_em_sqlite():
    engine = create_engine("sqlite://")
    with advisory_lock(engine, 123456) as lider:
        assert lider is True


def test_indices_busca_e_noop_em_sqlite():
    engine = create_engine("sqlite://")
    # Não deve levantar nem tentar DDL de PostgreSQL.
    garantir_indices_busca(engine)


def test_gunicorn_limita_workers_e_usa_preload():
    import gunicorn_conf

    assert 2 <= gunicorn_conf.default_workers <= 4
    assert isinstance(gunicorn_conf.preload_app, bool)
    # init_db no master roda antes do fork e zera o pool.
    assert callable(gunicorn_conf.on_starting)


def test_system_settings_tem_marcador_de_higienizacao():
    from app.models.settings import SystemSettings

    assert "higienizacao_executada_em" in SystemSettings.model_fields
