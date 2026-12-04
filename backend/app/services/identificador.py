"""Identificador canônico de pedidos: ``numero_pedido``.

O sistema manteve, por compatibilidade histórica, dois campos paralelos em
``tfd_exames_fila`` (``codigo_curto`` e ``numero_pedido``) e um campo legado
``codigo_solicitacao`` no laboratório. A partir da unificação, o número do
pedido é gerado **uma única vez** e replicado nos campos legados, sem que
agendamento, recepção, edição ou comprovantes criem um segundo número.

Padrão único de exibição/digitação: ``SL-XXXXXX`` (6 caracteres). Códigos no
formato antigo com ano/mês ficam em ``codigo_legado`` apenas para leitura.
"""

from __future__ import annotations

from typing import Any

from sqlmodel import Session

from app.services.geradores import gerar_numero_pedido_aleatorio


def normalizar_numero(valor: Any) -> str:
    """Normaliza um identificador para comparação/exibição (sem alterar o valor oficial)."""
    return str(valor or "").strip().upper()


def escolher_numero_pedido(numero_pedido: Any = None, codigo_curto: Any = None) -> str:
    """Escolhe o identificador já existente priorizando ``numero_pedido`` (canônico)."""
    return normalizar_numero(numero_pedido) or normalizar_numero(codigo_curto)


def garantir_numero_pedido(
    numero_pedido: Any = None,
    codigo_curto: Any = None,
    *,
    db: Session | None = None,
    gerar: bool = False,
    usados: set[str] | None = None,
) -> str:
    """Retorna o número do pedido, gerando-o apenas quando ambos os campos estão vazios.

    Quando qualquer um dos campos vier preenchido (inclusive payloads antigos
    que só enviavam ``codigo_curto``), o valor existente é reutilizado.
    """
    codigo = escolher_numero_pedido(numero_pedido, codigo_curto)
    if not codigo and gerar:
        codigo = gerar_numero_pedido_aleatorio(db=db, usados=usados)
    return codigo


def aplicar_numero_pedido(
    obj: Any,
    numero_pedido: Any = None,
    codigo_curto: Any = None,
    *,
    db: Session | None = None,
    gerar: bool = False,
    usados: set[str] | None = None,
) -> str:
    """Sincroniza ``numero_pedido`` e ``codigo_curto`` de um registro com o MESMO valor."""
    codigo = garantir_numero_pedido(
        numero_pedido if numero_pedido is not None else getattr(obj, "numero_pedido", None),
        codigo_curto if codigo_curto is not None else getattr(obj, "codigo_curto", None),
        db=db,
        gerar=gerar,
        usados=usados,
    )
    if codigo:
        obj.numero_pedido = codigo
        obj.codigo_curto = codigo
    return codigo
