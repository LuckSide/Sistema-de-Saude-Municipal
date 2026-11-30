"""Validação prévia e limpeza de cache na restauração de backup."""

import pytest
from sqlalchemy import text
from sqlmodel import Session, SQLModel, create_engine, select

from app.models.tfd import Paciente
from app.models.user import User
from app.services.backup_service import restaurar_dump_dados


def _engine():
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    return engine


def _dump(**tabelas):
    return {
        "versao": "1.1",
        "tabelas": {
            "usuarios": [
                {
                    "id": 1,
                    "username": "admin",
                    "password_hash": "hash",
                    "is_superuser": True,
                    "is_active": True,
                    "must_change_password": False,
                }
            ],
            "tfd_pacientes": [{"id": 10, "nome": "Paciente Válido"}],
            **tabelas,
        },
    }


def test_dump_vazio_nao_apaga_dados_existentes():
    engine = _engine()
    with Session(engine) as db:
        db.add(Paciente(id=1, nome="Paciente Original"))
        db.commit()

        with pytest.raises(ValueError, match="vazio"):
            restaurar_dump_dados(
                db,
                {"versao": "1.0", "total_registros": 5, "tabelas": {}},
                autor_id=0,
            )

    with Session(engine) as db:
        assert db.exec(select(Paciente)).one().nome == "Paciente Original"


def test_dump_sem_tabelas_centrais_e_rejeitado():
    engine = _engine()
    with Session(engine) as db:
        with pytest.raises(ValueError, match="central"):
            restaurar_dump_dados(
                db,
                {"versao": "1.0", "tabelas": {"sigtap_cbos": []}},
                autor_id=0,
            )


def test_total_de_registros_inconsistente_e_rejeitado():
    engine = _engine()
    with Session(engine) as db:
        dump = _dump()
        dump["total_registros"] = 999
        with pytest.raises(ValueError, match="inconsistente"):
            restaurar_dump_dados(db, dump, autor_id=0)


def test_restore_limpa_cache_de_diagnostico():
    engine = _engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE gerenciamento_dados_cache ("
                "chave VARCHAR(40) PRIMARY KEY, "
                "payload_json TEXT NOT NULL, "
                "atualizado_em TIMESTAMP NOT NULL)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO gerenciamento_dados_cache VALUES "
                "('todos', '{}', '2026-11-30 00:00:00')"
            )
        )

    with Session(engine) as db:
        restaurar_dump_dados(db, _dump(), autor_id=0)
        total = db.execute(
            text("SELECT COUNT(*) FROM gerenciamento_dados_cache")
        ).scalar()
        assert total == 0

    with Session(engine) as db:
        assert db.exec(select(User)).one().username == "admin"
        assert db.exec(select(Paciente)).one().nome == "Paciente Válido"
