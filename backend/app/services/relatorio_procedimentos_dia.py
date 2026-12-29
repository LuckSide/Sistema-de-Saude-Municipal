"""Resumo diário de procedimentos realizados para envio ao prestador.

Agrupa os atendimentos por procedimento informando quantas pessoas foram
atendidas e o total de procedimentos. Procedimentos bilaterais/ambos os lados
(ex.: raio X de ambos os braços) contam como 2 procedimentos para 1 pessoa.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

_RE_PREFIXO_COD = re.compile(r"^(\d{4,10})(?:\s*[·.\-/])+\s*")
_RE_COD_INICIO = re.compile(r"^(\d{4,10})\b")
_RE_BILATERAL = re.compile(
    r"\b(?:AMBOS|AMBAS|BILATERAL|BILATERAIS|BILAT|DOIS LADOS|"
    r"DIREITO E ESQUERDO|ESQUERDO E DIREITO|DIREITA E ESQUERDA|ESQUERDA E DIREITA)\b"
)


def normalizar_procedimento(texto: str | None) -> str:
    """Remove acentos, caixa e espaços extras para agrupar/comparar nomes."""
    if not texto:
        return ""
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFKD", str(texto)) if not unicodedata.combining(c)
    )
    return re.sub(r"\s+", " ", sem_acento).strip().upper()


def limpar_nome_procedimento(exame: str | None, codigo: str | None = None) -> str:
    """Remove prefixos numéricos de código do texto do procedimento."""
    txt = (exame or "").strip()
    cod = (codigo or "").strip()
    while txt:
        m = _RE_PREFIXO_COD.match(txt)
        if not m:
            break
        if cod and m.group(1) != cod:
            break
        resto = txt[m.end() :].strip()
        if not resto:
            break
        txt = resto
    return txt or (exame or "").strip()


def multiplicidade_procedimento(nome: str | None) -> int:
    """Retorna 2 para procedimentos de ambos os lados/bilaterais; 1 para os demais."""
    norm = normalizar_procedimento(nome)
    if not norm:
        return 1
    return 2 if _RE_BILATERAL.search(norm) else 1


def _chave_paciente(item: Any) -> Any:
    pid = getattr(item, "paciente_id", None)
    if pid is not None:
        return int(pid)
    return f"item:{id(item)}"


def agrupar_procedimentos_realizados(itens: list[Any]) -> dict:
    """Agrupa procedimentos realizados por nome, com contagem de pessoas e total."""
    lista = list(itens or [])
    pacientes_geral: set[Any] = set()
    grupos: dict[str, dict] = {}
    total_procedimentos = 0

    for item in lista:
        paciente = _chave_paciente(item)
        pacientes_geral.add(paciente)

        exame_bruto = getattr(item, "exame", "") or ""
        codigo = (getattr(item, "codigo_procedimento", "") or "").strip()
        if not codigo:
            m = _RE_COD_INICIO.match(exame_bruto.strip())
            if m:
                codigo = m.group(1)
        nome = limpar_nome_procedimento(exame_bruto, codigo) or "PROCEDIMENTO"
        chave = normalizar_procedimento(nome) or normalizar_procedimento(codigo) or "PROCEDIMENTO"
        multiplicidade = multiplicidade_procedimento(nome)
        total_procedimentos += multiplicidade

        grupo = grupos.get(chave)
        if grupo is None:
            grupo = {
                "procedimento": nome.strip() or "PROCEDIMENTO",
                "codigos": set(),
                "pacientes": set(),
                "total_procedimentos": 0,
                "bilateral": False,
            }
            grupos[chave] = grupo
        if codigo:
            grupo["codigos"].add(codigo)
        grupo["pacientes"].add(paciente)
        grupo["total_procedimentos"] += multiplicidade
        if multiplicidade > 1:
            grupo["bilateral"] = True

    procedimentos = []
    for grupo in sorted(grupos.values(), key=lambda g: normalizar_procedimento(g["procedimento"])):
        bilateral = bool(grupo["bilateral"])
        procedimentos.append(
            {
                "procedimento": grupo["procedimento"],
                "codigo": ", ".join(sorted(grupo["codigos"])),
                "pessoas": len(grupo["pacientes"]),
                "total_procedimentos": int(grupo["total_procedimentos"]),
                "bilateral": bilateral,
                "observacoes": "Procedimento bilateral (2 lados)" if bilateral else "",
            }
        )

    return {
        "total_pessoas": len(pacientes_geral),
        "total_procedimentos": total_procedimentos,
        "total_atendimentos": len(lista),
        "procedimentos": procedimentos,
    }
