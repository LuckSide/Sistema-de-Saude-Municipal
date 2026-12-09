"""Regras de texto para descrições de procedimentos SIGTAP.

A base oficial (Tabela Unificada) traz o nome completo do procedimento. Já a
carga do SIA/BDSIA usa um campo de 60 caracteres e, em algumas competências,
pode substituir o nome completo por uma versão truncada. Estas funções evitam
que uma descrição mais completa seja perdida ao atualizar o catálogo.
"""

from __future__ import annotations

import re
import unicodedata


def normalizar_descricao(texto: str | None) -> str:
    """Normaliza para comparação: sem acentos, maiúsculas e espaços simples."""
    s = unicodedata.normalize("NFD", (texto or "").upper())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", s).strip()


def _peso_texto(texto: str) -> tuple[int, int]:
    """Quanto maior, mais informativa a descrição (tamanho e acentuação)."""
    return (len(texto), sum(1 for c in texto if ord(c) > 127))


def preservar_descricao_completa(atual: str | None, nova: str | None) -> str:
    """Escolhe a descrição mais completa entre a existente e a recebida.

    - Se a nova é apenas a versão truncada da atual, mantém a atual.
    - Se a atual é a versão truncada da nova, usa a nova (oficial completa).
    - Se são o mesmo texto sem acentos, mantém/prefere a versão acentuada.
    - Se o conteúdo é realmente diferente, aceita a nova (fonte mais recente).
    """
    a = (atual or "").strip()
    n = (nova or "").strip()
    if not n:
        return a
    if not a:
        return n
    if a == n:
        return a

    ba = normalizar_descricao(a)
    bn = normalizar_descricao(n)
    if ba == bn or ba.startswith(bn) or bn.startswith(ba):
        return n if _peso_texto(n) > _peso_texto(a) else a
    return n
