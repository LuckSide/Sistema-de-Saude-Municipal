"""Faixa etária dos procedimentos conforme o SIGTAP.

No SIGTAP, ``idade_min``/``idade_max`` (VL_IDADE_MINIMA/VL_IDADE_MAXIMA) valem
``999`` quando não há restrição de idade — procedimentos coletivos, de
vigilância sanitária, órteses etc. Interpretar 999 como uma idade real de 999
anos bloqueia indevidamente esses procedimentos. Valores acima de 150 que não
sejam 999 estão expressos em meses.
"""

from __future__ import annotations

IDADE_SIGTAP_NAO_SE_APLICA = 999


def normalizar_limite_idade_sigtap(valor: int | None) -> int:
    """Normaliza um limite de idade do SIGTAP; 0 significa sem restrição."""
    try:
        numero = int(valor or 0)
    except (TypeError, ValueError):
        return 0
    if numero <= 0 or numero == IDADE_SIGTAP_NAO_SE_APLICA:
        return 0
    return numero


def faixa_etaria_sigtap_anos(idade_min: int | None, idade_max: int | None) -> tuple[int, int]:
    """Retorna ``(idade_min, idade_max)`` em anos; 0 = sem restrição no limite.

    Trata o sentinela ``999`` (não se aplica) e converte faixas registradas em
    meses (valores acima de 150, exceto o sentinela).
    """
    minimo = normalizar_limite_idade_sigtap(idade_min)
    maximo = normalizar_limite_idade_sigtap(idade_max)
    if maximo > 150:
        maximo //= 12
        minimo //= 12
    elif minimo > 150:
        minimo //= 12
    return minimo, maximo
