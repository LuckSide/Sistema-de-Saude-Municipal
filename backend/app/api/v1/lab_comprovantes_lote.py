"""Endpoints de comprovantes estruturados em lote pós-liberação (somente leitura)."""

from fastapi import APIRouter, Depends, Query, Response
from sqlmodel import Session

from app.core.deps import get_db
from app.services.lab_comprovantes_lote_service import (
    gerar_pacote_zip_comprovantes_lote,
    montar_comprovantes_lote,
)
from app.services.permissoes import need_any_perm

router = APIRouter()

_PERMISSAO = need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios")


@router.get("/lotes/comprovantes-lote")
def api_comprovantes_lote(
    lote_ids: list[int] = Query(default=[]),
    solicitacao_ids: list[int] = Query(default=[]),
    unidade_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(_PERMISSAO),
):
    """Retorna lotes + pacientes agrupados por PSF/unidade, com códigos SIGTAP.

    Aceita repetição do parâmetro: ``?lote_ids=1&lote_ids=2`` ou
    ``?solicitacao_ids=10&solicitacao_ids=11`` (pedidos recém-marcados).
    """
    return montar_comprovantes_lote(
        db,
        lote_ids,
        unidade_id,
        solicitacao_ids=solicitacao_ids or None,
    )


@router.get("/lotes/comprovantes-lote/pacote.zip")
def api_comprovantes_lote_pacote_zip(
    lote_ids: list[int] = Query(default=[]),
    solicitacao_ids: list[int] = Query(default=[]),
    unidade_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(_PERMISSAO),
):
    """Baixa o ZIP com resumo geral, resumos por PSF e comprovantes por paciente."""
    conteudo, nome_arquivo = gerar_pacote_zip_comprovantes_lote(
        db, lote_ids, unidade_id, solicitacao_ids=solicitacao_ids or None
    )
    return Response(
        content=conteudo,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{nome_arquivo}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/lotes/{lote_id}/comprovantes-lote")
def api_comprovantes_lote_por_lote(
    lote_id: int,
    unidade_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(_PERMISSAO),
):
    """Conveniência: mesmo payload do endpoint de lote único."""
    return montar_comprovantes_lote(db, [lote_id], unidade_id)
