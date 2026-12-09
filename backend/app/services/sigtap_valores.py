"""Sincronização do Valor Contrato Local entre catálogo e configurações.

O Valor Contrato Local é único por código de procedimento: o mesmo valor vale
para todos os tipos de fila/serviço em que o exame aparece. Este módulo mantém
alinhados os dois lugares onde o valor é persistido:

* ``sigtap_procedimentos.valor_combinado`` (usado no faturamento e nos lotes);
* ``system_settings.valores_combinados_sigtap_json`` (usado pela tela de
  Procedimentos / Exames Permitidos).

Sem essa sincronização, uma edição feita em uma tela poderia deixar outra tela
(ou outro tipo de fila) exibindo um valor antigo.
"""

from __future__ import annotations

import json

from sqlmodel import Session, select

from app.models.lab_exames import SigtapProcedimento
from app.models.settings import SystemSettings


def _valor_normalizado(valor: float | int | str | None) -> float:
    try:
        numero = float(valor or 0.0)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, round(numero, 2))


def _carregar_mapa(settings: SystemSettings) -> dict[str, float]:
    try:
        mapa = json.loads(getattr(settings, "valores_combinados_sigtap_json", "{}") or "{}")
    except Exception:
        mapa = {}
    if not isinstance(mapa, dict):
        return {}
    resultado: dict[str, float] = {}
    for codigo, valor in mapa.items():
        cod_limpo = str(codigo or "").strip()
        if not cod_limpo:
            continue
        normalizado = _valor_normalizado(valor)
        if normalizado > 0:
            resultado[cod_limpo] = normalizado
    return resultado


def definir_valor_combinado(
    db: Session,
    codigo: str,
    valor: float | int | str | None,
    *,
    codigo_anterior: str | None = None,
    settings: SystemSettings | None = None,
    atualizar_procedimentos: bool = True,
) -> float:
    """Define o valor combinado de um código para todos os tipos de fila.

    Retorna o valor normalizado gravado (0,00 remove o valor do mapa).
    O commit continua sendo responsabilidade de quem chama, para preservar a
    transação original da operação.
    """
    cod_limpo = str(codigo or "").strip()
    cod_anterior = str(codigo_anterior or "").strip()
    normalizado = _valor_normalizado(valor)

    if atualizar_procedimentos and cod_limpo:
        # O código é único em ``sigtap_procedimentos``, mas usamos ``all()``
        # para que qualquer legado duplicado também receba o mesmo valor.
        for procedimento in db.exec(
            select(SigtapProcedimento).where(SigtapProcedimento.codigo == cod_limpo)
        ).all():
            if float(getattr(procedimento, "valor_combinado", 0.0) or 0.0) != normalizado:
                procedimento.valor_combinado = normalizado
                db.add(procedimento)

    if settings is None:
        settings = db.exec(select(SystemSettings)).first()
    if settings is None:
        return normalizado

    mapa = _carregar_mapa(settings)
    if cod_anterior and cod_anterior != cod_limpo:
        mapa.pop(cod_anterior, None)
    if normalizado > 0 and cod_limpo:
        mapa[cod_limpo] = normalizado
    else:
        mapa.pop(cod_limpo, None)

    settings.valores_combinados_sigtap_json = json.dumps(mapa, ensure_ascii=False)
    db.add(settings)
    return normalizado
