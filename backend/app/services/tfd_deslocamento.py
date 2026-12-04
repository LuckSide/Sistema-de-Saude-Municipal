"""Regras comuns de deslocamento TFD (paciente e acompanhante).

O BPA-I usa dois códigos oficiais distintos:
- 0803010125: deslocamento de paciente por transporte terrestre (cada 50 km)
- 0803010109: deslocamento de acompanhante por transporte terrestre (cada 50 km)

O código local 99... nunca vai ao BPA. Ele pode existir como alias histórico,
mas o faturamento sempre usa um dos códigos oficiais acima.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

COD_DESLOC_PACIENTE = "0803010125"
COD_DESLOC_ACOMPANHANTE = "0803010109"
VALOR_UNITARIO_DESLOCAMENTO = 4.95


def _normalizar(valor: str | None) -> str:
    texto = unicodedata.normalize("NFKD", (valor or "").strip().upper())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texto).strip()


def viagem_paciente_eh_acompanhante(vp: Any) -> bool:
    """Identifica uma linha de ``ViagemPaciente`` que representa o acompanhante.

    A importação antiga criou acompanhantes como passageiros separados, usando
    ``tratamento='Acompanhante'``. Também aceita um futuro campo ``papel`` sem
    quebrar os registros atuais.
    """
    papel = _normalizar(getattr(vp, "papel", ""))
    if papel == "ACOMPANHANTE":
        return True

    tratamento = _normalizar(getattr(vp, "tratamento", ""))
    if not tratamento:
        return False
    tokens = {t for t in re.split(r"[^A-Z0-9]+", tratamento) if t}
    return "ACOMPANHANTE" in tokens or "ACOMPANHANTES" in tokens


def descricao_deslocamento(destino: str | None, acompanhante: bool) -> str:
    papel = "ACOMPANHANTE" if acompanhante else "USUARIO"
    nome_destino = _normalizar(destino) or "DESTINO"
    return f"DESLOCAMENTO DE {papel} - {nome_destino}"[:150]
