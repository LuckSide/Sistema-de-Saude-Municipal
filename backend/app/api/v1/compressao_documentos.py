"""API da compressão interna de documentos (Configurações → Importar dados)."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session

from app.core.deps import get_db
from app.models.user import User
from app.services.document_compression_worker import (
    ExecucaoAtivaError,
    SemDocumentosPendentesError,
    cancelar_run,
    criar_run_manual,
    obter_status,
    pausar_run,
    retomar_run,
    salvar_settings,
    serializar_run,
)
from app.services.permissoes import need_any_perm

router = APIRouter()

PERMISSOES_COMPRESSAO = ("cfg_importar", "cfg_filas", "cfg_dados")


class CompressaoConfigIn(BaseModel):
    habilitado: bool = True
    hora_inicio: str = Field(default="01:00", max_length=5)
    hora_fim: str = Field(default="05:00", max_length=5)
    ritmo: str = Field(default="EQUILIBRADO", max_length=20)
    limite_minutos: int = Field(default=90, ge=0, le=1440)


@router.get("/status")
def status_compressao(
    db: Session = Depends(get_db),
    _user: User = Depends(need_any_perm(*PERMISSOES_COMPRESSAO)),
):
    return obter_status(db)


@router.put("/configuracao")
def salvar_configuracao_compressao(
    payload: CompressaoConfigIn,
    db: Session = Depends(get_db),
    user: User = Depends(need_any_perm(*PERMISSOES_COMPRESSAO)),
):
    nome = (getattr(user, "nome", "") or getattr(user, "username", "") or "")[:120]
    try:
        salvar_settings(
            db,
            habilitado=payload.habilitado,
            hora_inicio=payload.hora_inicio,
            hora_fim=payload.hora_fim,
            ritmo=payload.ritmo,
            limite_minutos=payload.limite_minutos,
            usuario_nome=nome,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return obter_status(db)


@router.post("/executar")
def executar_compressao_manual(
    db: Session = Depends(get_db),
    user: User = Depends(need_any_perm(*PERMISSOES_COMPRESSAO)),
):
    try:
        run = criar_run_manual(db, user)
    except ExecucaoAtivaError as exc:
        raise HTTPException(
            status_code=409,
            detail=f"Já existe uma execução de compressão ativa (status: {exc.run.status}).",
        ) from exc
    except SemDocumentosPendentesError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "ok": True,
        "execucao": serializar_run(run),
        "status": obter_status(db),
    }


@router.post("/pausar")
def pausar_compressao(
    db: Session = Depends(get_db),
    _user: User = Depends(need_any_perm(*PERMISSOES_COMPRESSAO)),
):
    run = pausar_run(db)
    if run is None:
        raise HTTPException(status_code=404, detail="Nenhuma execução de compressão ativa.")
    return {"ok": True, "execucao": serializar_run(run), "status": obter_status(db)}


@router.post("/retomar")
def retomar_compressao(
    db: Session = Depends(get_db),
    _user: User = Depends(need_any_perm(*PERMISSOES_COMPRESSAO)),
):
    run = retomar_run(db)
    if run is None:
        raise HTTPException(status_code=404, detail="Nenhuma execução de compressão ativa.")
    return {"ok": True, "execucao": serializar_run(run), "status": obter_status(db)}


@router.post("/cancelar")
def cancelar_compressao(
    db: Session = Depends(get_db),
    _user: User = Depends(need_any_perm(*PERMISSOES_COMPRESSAO)),
):
    run = cancelar_run(db)
    if run is None:
        raise HTTPException(status_code=404, detail="Nenhuma execução de compressão ativa.")
    return {"ok": True, "execucao": serializar_run(run), "status": obter_status(db)}
