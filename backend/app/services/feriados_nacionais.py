"""Feriados nacionais brasileiros para a agenda laboratorial.

Os feriados são calculados por ano (inclusive os móveis, como Sexta-feira
Santa) e semeados de forma idempotente na tabela ``lab_feriados_bloqueios``.
O ano semeado fica registrado em ``SystemSettings`` para que feriados
excluídos pelo usuário não sejam recriados no próximo reinício.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Iterable

from sqlmodel import Session, select

from app.models.lab_fase6 import LabFeriadoBloqueio
from app.models.settings import SystemSettings


def calcular_pascoa(ano: int) -> date:
    """Domingo de Páscoa pelo algoritmo gregoriano de Meeus/Jones/Butcher."""
    a = ano % 19
    b = ano // 100
    c = ano % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = ((h + l - 7 * m + 114) % 31) + 1
    return date(ano, mes, dia)


def feriados_nacionais(ano: int) -> list[tuple[date, str]]:
    """Lista oficial de feriados nacionais brasileiros do ano informado."""
    pascoa = calcular_pascoa(ano)
    feriados: list[tuple[date, str]] = [
        (date(ano, 1, 1), "Confraternização Universal"),
        (pascoa - timedelta(days=2), "Sexta-feira Santa"),
        (date(ano, 4, 21), "Tiradentes"),
        (date(ano, 5, 1), "Dia do Trabalho"),
        (date(ano, 9, 7), "Independência do Brasil"),
        (date(ano, 10, 12), "Nossa Senhora Aparecida"),
        (date(ano, 11, 2), "Finados"),
        (date(ano, 11, 15), "Proclamação da República"),
        (date(ano, 12, 25), "Natal"),
    ]
    # Feriado nacional desde a Lei 14.759/2023 (primeira vigência em 2024).
    if ano >= 2024:
        feriados.append((date(ano, 11, 20), "Dia Nacional de Zumbi e da Consciência Negra"))
    return sorted(feriados, key=lambda item: item[0])


def _settings_para_lock(db: Session) -> SystemSettings:
    cfg = db.get(SystemSettings, 1)
    if cfg is None:
        cfg = SystemSettings(id=1)
        db.add(cfg)
        db.flush()
    # Serializa importações concorrentes no PostgreSQL; SQLite ignora o lock.
    try:
        return db.exec(
            select(SystemSettings).where(SystemSettings.id == 1).with_for_update()
        ).one()
    except Exception:
        return cfg


def _anos_semeados(cfg: SystemSettings) -> set[int]:
    try:
        valores = json.loads(getattr(cfg, "feriados_nacionais_anos_json", "[]") or "[]")
    except Exception:
        return set()
    if not isinstance(valores, list):
        return set()
    return {int(v) for v in valores if str(v).strip().isdigit()}


def garantir_feriados_nacionais(
    db: Session,
    anos: Iterable[int] | None = None,
    *,
    forcar: bool = False,
) -> dict[int, dict[str, int]]:
    """Insere os feriados nacionais que ainda faltam para os anos indicados.

    ``forcar=True`` reimporta um ano já semeado (usado pelo botão manual),
    mas nunca duplica datas existentes. Retorna ``{ano: {criados, existentes,
    total}}``. A operação é idempotente e preserva exclusões do usuário quando
    o ano já consta como semeado e ``forcar`` é falso.
    """
    hoje = date.today()
    alvos = sorted({int(a) for a in (anos or [hoje.year, hoje.year + 1])})
    if not alvos:
        return {}

    cfg = _settings_para_lock(db)
    semeados = _anos_semeados(cfg)
    resultado: dict[int, dict[str, int]] = {}

    for ano in alvos:
        if ano in semeados and not forcar:
            continue
        criados = existentes = 0
        for dia, descricao in feriados_nacionais(ano):
            existente = db.exec(
                select(LabFeriadoBloqueio).where(
                    LabFeriadoBloqueio.data == dia,
                    LabFeriadoBloqueio.laboratorio_id == None,  # noqa: E711
                )
            ).first()
            if existente is not None:
                existentes += 1
                continue
            db.add(
                LabFeriadoBloqueio(
                    data=dia,
                    descricao=descricao,
                    bloquear_agendamento=True,
                    laboratorio_id=None,
                )
            )
            criados += 1
        semeados.add(ano)
        resultado[ano] = {
            "criados": criados,
            "existentes": existentes,
            "total": criados + existentes,
        }

    cfg.feriados_nacionais_anos_json = json.dumps(sorted(semeados))
    db.add(cfg)
    db.commit()
    return resultado
