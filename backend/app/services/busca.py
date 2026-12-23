"""Utilidades de busca textual sem distinção de acentos.

As buscas do sistema devem encontrar "Médico" quando o usuário digita "medico"
e "João" quando digita "joao". Para filtros em Python use ``normalizar_busca``
/ ``contem_busca``; para filtros SQL use ``ilike_sem_acento`` / ``prefixo_sem_acento``
(que usam a mesma expressão normalizada dos índices GIN no PostgreSQL e uma
normalização equivalente via ``replace`` no SQLite dos testes).
"""

from __future__ import annotations

from sqlalchemy import func

from app.services.tfd import coluna_sem_acento, remover_acentos

_ACENTOS_DE = "ÁÀÃÂÄÉÈÊËÍÌÎÏÓÒÕÔÖÚÙÛÜÇÑÝŸáàãâäéèêëíìîïóòõôöúùûüçñýÿ"
_ACENTOS_PARA = "AAAAAEEEEIIIIOOOOOUUUUCNYYaaaaaeeeeiiiiooooouuuucnyy"


def normalizar_busca(texto: object | None) -> str:
    """Minúsculas e sem acentos, para comparação de texto em Python."""
    return remover_acentos(str(texto or "")).lower()


def contem_busca(texto: object | None, termo: object | None) -> bool:
    """True quando ``texto`` contém ``termo`` ignorando acentos e caixa."""
    alvo = normalizar_busca(termo)
    if not alvo:
        return True
    return alvo in normalizar_busca(texto)


def contem_todos_termos(
    campos: list[object | None] | tuple[object | None, ...],
    termo: object | None,
) -> bool:
    """True quando todas as palavras do termo aparecem nos campos informados."""
    palavras = [p for p in normalizar_busca(termo).split() if p]
    if not palavras:
        return True
    texto = normalizar_busca(" ".join(str(c or "") for c in campos))
    return all(p in texto for p in palavras)


def _expressao_busca(db, coluna):
    """Expressão SQL normalizada (sem acento e minúscula) para a coluna."""
    try:
        dialect_name = getattr(getattr(db.get_bind(), "dialect", None), "name", "")
    except Exception:
        dialect_name = ""
    if dialect_name == "postgresql":
        return coluna_sem_acento(db, coluna)
    expr = coluna
    for de, para in zip(_ACENTOS_DE, _ACENTOS_PARA):
        if de != para:
            expr = func.replace(expr, de, para)
    return func.lower(expr)


def ilike_sem_acento(db, coluna, termo: object | None):
    """Condição ``coluna ILIKE %termo%`` ignorando acentos."""
    alvo = normalizar_busca(termo).strip()
    return _expressao_busca(db, coluna).ilike(f"%{alvo}%")


def prefixo_sem_acento(db, coluna, termo: object | None):
    """Condição ``coluna ILIKE termo%`` ignorando acentos."""
    alvo = normalizar_busca(termo).strip()
    return _expressao_busca(db, coluna).ilike(f"{alvo}%")


def igual_sem_acento(db, coluna, termo: object | None):
    """Condição ``coluna = termo`` ignorando acentos e caixa."""
    alvo = normalizar_busca(termo).strip()
    return _expressao_busca(db, coluna) == alvo
