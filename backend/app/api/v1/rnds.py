"""Endpoints administrativos da RNDS (FHIR R4 / mTLS / EHR Auth)."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.core.deps import get_db
from app.models.integracoes import RndsEnvioLog
from app.models.user import User
from app.services import rnds_service
from app.services.permissoes import need_perm

router = APIRouter()


class EnvioRndsIn(BaseModel):
    model_config = {"extra": "forbid"}

    solicitacao_id: int | None = Field(default=None, ge=1)
    tipo_recurso: str = Field(default="REL", pattern="^(REL|RAC|RIRA)$")
    medico_id: int | None = Field(default=None, ge=1)
    forcar: bool = False


def _erro_http(exc: rnds_service.RndsErro) -> HTTPException:
    status = exc.http_status or 400
    if isinstance(exc, rnds_service.RndsErroDuplicidade):
        status = 409
    elif status < 400:
        status = 422
    return HTTPException(
        status_code=status,
        detail={"codigo": exc.codigo or "RNDS_ERRO", "mensagem": exc.mensagem},
    )


def _log_dict(log: RndsEnvioLog) -> dict:
    outcome = None
    if log.operation_outcome:
        try:
            outcome = json.loads(log.operation_outcome)
        except Exception:
            outcome = {"raw": log.operation_outcome[:2000]}
    return {
        "id": log.id,
        "criado_em": log.criado_em,
        "enviado_em": log.enviado_em,
        "finalizado_em": log.finalizado_em,
        "tipo_recurso": log.tipo_recurso,
        "recurso_id": log.recurso_id,
        "paciente_id": log.paciente_id,
        "medico_id": log.medico_id,
        "cns_profissional": log.cns_profissional,
        "bundle_identifier": log.bundle_identifier,
        "ambiente": log.ambiente,
        "status": log.status,
        "http_status": log.http_status,
        "rnds_id": log.rnds_id,
        "rnds_location": log.rnds_location,
        "operation_outcome": outcome,
        "resposta_resumo": log.resposta_resumo,
        "erro": log.erro,
        "tentativas": log.tentativas,
        "hash_payload": log.hash_payload,
        "criado_por": log.criado_por,
    }


@router.get("/integracoes/rnds/prontidao")
def prontidao_rnds(
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_rnds")),
):
    _ = user
    return rnds_service.prontidao(db)


@router.post("/integracoes/rnds/testar")
def testar_rnds(
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_rnds", "editar")),
):
    """Executa o fluxo real: mTLS + token + ``/fhir/r4/metadata`` (somente GET)."""
    _ = user
    return rnds_service.testar_conexao(db)


@router.get("/integracoes/rnds/envios")
def listar_envios_rnds(
    status: str | None = Query(default=None, max_length=40),
    tipo_recurso: str | None = Query(default=None, max_length=10),
    limite: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_rnds")),
):
    _ = user
    stmt = select(RndsEnvioLog).order_by(RndsEnvioLog.id.desc()).limit(limite)
    if status:
        stmt = stmt.where(RndsEnvioLog.status == status.strip().upper())
    if tipo_recurso:
        stmt = stmt.where(RndsEnvioLog.tipo_recurso == tipo_recurso.strip().upper())
    return [_log_dict(log) for log in db.exec(stmt).all()]


@router.get("/integracoes/rnds/envios/{envio_id}")
def detalhar_envio_rnds(
    envio_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_rnds")),
):
    _ = user
    log = db.get(RndsEnvioLog, envio_id)
    if log is None:
        raise HTTPException(404, "Envio RNDS não encontrado.")
    return _log_dict(log)


@router.post("/integracoes/rnds/enviar")
def enviar_rnds(
    payload: EnvioRndsIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_rnds", "editar")),
):
    """Monta o Bundle FHIR e transmite à RNDS com idempotência persistida."""
    if not payload.solicitacao_id:
        raise HTTPException(422, "Informe a solicitação laboratorial para o envio.")
    ator = getattr(user, "nome", "") or getattr(user, "username", "") or ""
    try:
        if payload.tipo_recurso == "REL":
            bundle, solicitacao, paciente_id = rnds_service.montar_rel_para_solicitacao(
                db, payload.solicitacao_id
            )
        elif payload.tipo_recurso in ("RAC", "RIRA"):
            bundle, solicitacao, paciente_id = (
                rnds_service.montar_solicitacao_para_regulacao(
                    db, payload.solicitacao_id, tipo=payload.tipo_recurso
                )
            )
        else:
            raise rnds_service.RndsErroValidacao(
                "Tipo de recurso RNDS inválido (use REL, RAC ou RIRA)."
            )
        log = rnds_service.enviar_bundle(
            db,
            bundle,
            tipo_recurso=payload.tipo_recurso,
            recurso_id=payload.solicitacao_id,
            paciente_id=paciente_id,
            usuario=ator,
            medico_id=payload.medico_id or solicitacao.medico_id,
        )
    except rnds_service.RndsErro as exc:
        raise _erro_http(exc)
    _ = request
    return {"ok": True, "envio": _log_dict(log)}


@router.post("/integracoes/rnds/envios/{envio_id}/reprocessar")
def reprocessar_envio_rnds(
    envio_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_rnds", "editar")),
):
    log = db.get(RndsEnvioLog, envio_id)
    if log is None:
        raise HTTPException(404, "Envio RNDS não encontrado.")
    if log.status == rnds_service.STATUS_ENVIADO:
        raise HTTPException(409, "Envio já aceito pela RNDS; não há o que reprocessar.")
    try:
        bundle = json.loads(log.bundle_json or "{}")
    except Exception:
        raise HTTPException(422, "Payload do bundle indisponível para reprocessamento.")
    if not bundle:
        raise HTTPException(422, "Payload do bundle indisponível para reprocessamento.")
    ator = getattr(user, "nome", "") or getattr(user, "username", "") or ""
    log.status = "REPROCESSANDO"
    db.add(log)
    db.commit()
    try:
        novo = rnds_service.enviar_bundle(
            db,
            bundle,
            tipo_recurso=log.tipo_recurso,
            recurso_id=log.recurso_id,
            paciente_id=log.paciente_id,
            usuario=ator,
            medico_id=log.medico_id,
        )
    except rnds_service.RndsErro as exc:
        raise _erro_http(exc)
    return {"ok": True, "envio": _log_dict(novo)}


@router.get("/integracoes/rnds/status")
def status_rnds(
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_rnds")),
):
    _ = user
    logs = db.exec(select(RndsEnvioLog)).all()
    contagem: dict[str, int] = {}
    for log in logs:
        contagem[log.status] = contagem.get(log.status, 0) + 1
    check = rnds_service.prontidao(db)
    return {
        "pronto": check["ok"],
        "ambiente": check["ambiente"],
        "total_envios": len(logs),
        "por_status": contagem,
        "ultimo_envio": (
            _log_dict(max(logs, key=lambda l: l.id or 0)) if logs else None
        ),
    }
