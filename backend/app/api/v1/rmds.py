"""Endpoints da RMDS (SES-MG / Resolução SES/MG nº 11.569/2026).

Cobre configuração/governança, teste de conexão, geração de pacote ZIP por
competência, histórico de remessas, ingestão da devolutiva e linha do tempo do
cidadão. Segredos nunca retornam em claro.
"""

from __future__ import annotations

import json
import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.core.deps import get_db
from app.models.integracoes import (
    IntegrationSettings,
    RmdsDevolutivaEvento,
    RmdsRemessa,
)
from app.models.user import User
from app.services import rmds_service
from app.services.permissoes import need_any_perm, need_perm

router = APIRouter()

URL_RE = re.compile(r"^https?://")


class RmdsIn(BaseModel):
    model_config = {"extra": "forbid"}

    rmds_habilitado: bool | None = None
    rmds_adesao_status: str | None = Field(
        default=None, pattern="^(nao_aderido|em_plano_de_trabalho|ativo)$"
    )
    rmds_termo_adesao: str | None = Field(default=None, max_length=80)
    rmds_ponto_focal_titular: str | None = Field(default=None, max_length=150)
    rmds_ponto_focal_suplente: str | None = Field(default=None, max_length=150)
    rmds_unidade_regional: str | None = Field(default=None, max_length=120)
    rmds_ambiente: str | None = Field(default=None, pattern="^(homologacao|producao)$")
    rmds_endpoint_url: str | None = Field(default=None, max_length=500)
    rmds_auth_url: str | None = Field(default=None, max_length=500)
    rmds_auth_tipo: str | None = Field(
        default=None, pattern="^(token|oauth2|oauth2_mtls)$"
    )
    rmds_client_id: str | None = Field(default=None, max_length=120)
    rmds_secret: str | None = Field(default=None, max_length=500)
    rmds_cert_pem: str | None = Field(default=None, max_length=8000)
    rmds_key_pem: str | None = Field(default=None, max_length=8000)
    rmds_dominios: dict[str, bool] | None = None
    rmds_envio_automatico: bool | None = None
    rmds_intervalo_horas: int | None = Field(default=None, ge=1, le=168)
    rmds_ignorar_ja_enviado_rnds: bool | None = None


def _get_conf(db: Session) -> IntegrationSettings:
    conf = db.exec(
        select(IntegrationSettings).where(IntegrationSettings.id == 1)
    ).first()
    if conf is None:
        conf = IntegrationSettings(id=1)
        db.add(conf)
        db.commit()
        db.refresh(conf)
    return conf


def _resumo_cert(pem: str) -> str:
    info = rmds_service.info_certificado(pem)
    if not info.get("configurado"):
        return ""
    if info.get("ilegivel"):
        return "certificado ilegível"
    return f"{info.get('subject', '')[:120]} (até {info.get('valido_ate')})"


def _out(conf: IntegrationSettings) -> dict:
    cfg = rmds_service.carregar_config_from(conf)
    return {
        "rmds_habilitado": cfg.habilitado,
        "rmds_adesao_status": cfg.adesao_status,
        "rmds_termo_adesao": cfg.termo_adesao,
        "rmds_ponto_focal_titular": cfg.ponto_focal_titular,
        "rmds_ponto_focal_suplente": cfg.ponto_focal_suplente,
        "rmds_unidade_regional": cfg.unidade_regional,
        "rmds_ambiente": cfg.ambiente,
        "rmds_endpoint_url": cfg.endpoint_url,
        "rmds_auth_url": cfg.auth_url,
        "rmds_auth_tipo": cfg.auth_tipo,
        "rmds_client_id": cfg.client_id,
        "rmds_secret_configurado": bool(cfg.secret),
        "rmds_cert_configurado": bool(cfg.cert_pem),
        "rmds_cert_resumo": _resumo_cert(cfg.cert_pem),
        "rmds_key_configurada": bool(cfg.key_pem),
        "rmds_dominios": cfg.dominios,
        "rmds_envio_automatico": cfg.envio_automatico,
        "rmds_intervalo_horas": cfg.intervalo_horas,
        "rmds_ultima_execucao": cfg.ultima_execucao,
        "rmds_ultimo_status": cfg.ultimo_status,
        "rmds_ultima_competencia": cfg.ultima_competencia,
        "rmds_ultimo_erro": cfg.ultimo_erro,
        "rmds_ignorar_ja_enviado_rnds": cfg.ignorar_ja_enviado_rnds,
    }


@router.get("/integracoes/rmds")
def ler_rmds(
    db: Session = Depends(get_db),
    user: User = Depends(need_any_perm("cfg_rmds", "integracoes")),
):
    _ = user
    conf = _get_conf(db)
    return {**_out(conf), "validacao": rmds_service.validar_configuracao(db)}


@router.put("/integracoes/rmds")
def salvar_rmds(
    data: RmdsIn,
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_rmds", "editar")),
):
    _ = user
    conf = _get_conf(db)
    for campo in (
        "rmds_habilitado",
        "rmds_adesao_status",
        "rmds_termo_adesao",
        "rmds_ponto_focal_titular",
        "rmds_ponto_focal_suplente",
        "rmds_unidade_regional",
        "rmds_ambiente",
        "rmds_auth_tipo",
        "rmds_client_id",
        "rmds_envio_automatico",
        "rmds_intervalo_horas",
        "rmds_ignorar_ja_enviado_rnds",
    ):
        valor = getattr(data, campo)
        if valor is not None:
            setattr(conf, campo, valor.strip() if isinstance(valor, str) else valor)

    for campo_url, rotulo in (
        ("rmds_endpoint_url", "Endpoint"),
        ("rmds_auth_url", "Auth URL"),
    ):
        valor = getattr(data, campo_url)
        if valor is not None:
            texto = valor.strip()
            if texto:
                if not URL_RE.match(texto):
                    raise HTTPException(400, f"{rotulo} RMDS inválida (use https://...)")
                from app.core.security import validar_url_externa_segura

                try:
                    texto = validar_url_externa_segura(texto, exigir_https=True)
                except ValueError as exc:
                    raise HTTPException(400, f"{rotulo} RMDS bloqueada: {exc}")
            setattr(conf, campo_url, texto)

    if data.rmds_secret is not None:
        conf.rmds_secret = data.rmds_secret
    if data.rmds_cert_pem is not None:
        pem = data.rmds_cert_pem.strip()
        if pem and "BEGIN CERTIFICATE" not in pem:
            raise HTTPException(
                400, "Certificado RMDS inválido (esperado PEM com BEGIN CERTIFICATE)"
            )
        conf.rmds_cert_pem = pem
    if data.rmds_key_pem is not None:
        key = data.rmds_key_pem.strip()
        if key and "PRIVATE KEY" not in key:
            raise HTTPException(
                400, "Chave privada RMDS inválida (esperado PEM com PRIVATE KEY)"
            )
        conf.rmds_key_pem = key
    if data.rmds_dominios is not None:
        invalidos = set(data.rmds_dominios) - set(rmds_service.DOMINIOS_VALIDOS)
        if invalidos:
            raise HTTPException(400, f"Domínios RMDS inválidos: {', '.join(sorted(invalidos))}")
        conf.rmds_dominios_json = json.dumps(
            {d: bool(data.rmds_dominios.get(d, False)) for d in rmds_service.DOMINIOS_VALIDOS}
        )

    db.add(conf)
    db.commit()
    db.refresh(conf)
    return {**_out(conf), "validacao": rmds_service.validar_configuracao(db)}


@router.post("/integracoes/rmds/testar")
def testar_rmds(
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_rmds", "editar")),
):
    _ = user
    return rmds_service.testar_conexao(db)


@router.post("/integracoes/rmds/remessa/gerar")
def gerar_remessa_rmds(
    competencia: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    dominios: str | None = Query(default=None, max_length=200),
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_rmds", "editar")),
):
    """Gera e devolve o ZIP RMDS (dados.json + registros.csv + manifesto SHA-256)."""
    ator = getattr(user, "nome", "") or getattr(user, "username", "") or ""
    comp = competencia or rmds_service.competencia_atual()
    cfg = rmds_service.carregar_config(db)
    escolhidos = (
        [d.strip() for d in dominios.split(",") if d.strip()]
        if dominios
        else [d for d, ativo in cfg.dominios.items() if ativo]
    )
    invalidos = set(escolhidos) - set(rmds_service.DOMINIOS_VALIDOS)
    if invalidos:
        raise HTTPException(400, f"Domínios inválidos: {', '.join(sorted(invalidos))}")
    conteudo, remessa, resumo = rmds_service.gerar_pacote(
        db, comp, escolhidos, usuario=ator
    )
    return Response(
        content=conteudo,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{resumo["nome_arquivo"]}"',
            "X-RMDS-SHA256": resumo["sha256"],
            "X-RMDS-Total-Registros": str(resumo["total_registros"]),
            "X-RMDS-Remessa-Id": str(remessa.id if remessa else ""),
            "Access-Control-Expose-Headers": "X-RMDS-SHA256, X-RMDS-Total-Registros, X-RMDS-Remessa-Id, Content-Disposition",
        },
    )


@router.get("/integracoes/rmds/remessas")
def listar_remessas_rmds(
    limite: int = Query(default=30, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(need_any_perm("cfg_rmds", "integracoes")),
):
    _ = user
    remessas = db.exec(
        select(RmdsRemessa).order_by(RmdsRemessa.id.desc()).limit(limite)
    ).all()
    return [
        {
            "id": r.id,
            "competencia": r.competencia,
            "dominios": json.loads(r.dominios_json or "[]"),
            "nome_arquivo": r.nome_arquivo,
            "sha256": r.sha256,
            "tamanho_bytes": r.tamanho_bytes,
            "total_registros": r.total_registros,
            "status": r.status,
            "criado_em": r.criado_em,
            "criado_por": r.criado_por,
        }
        for r in remessas
    ]


@router.get("/integracoes/rmds/remessas/{remessa_id}/download")
def baixar_remessa_rmds(
    remessa_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(need_any_perm("cfg_rmds", "integracoes")),
):
    _ = user
    remessa = db.get(RmdsRemessa, remessa_id)
    if remessa is None:
        raise HTTPException(404, "Remessa RMDS não encontrada.")
    return Response(
        content=remessa.conteudo,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{remessa.nome_arquivo}"',
            "X-RMDS-SHA256": remessa.sha256,
        },
    )


@router.post("/integracoes/rmds/remessas/{remessa_id}/enviar")
def enviar_remessa_rmds(
    remessa_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_rmds", "editar")),
):
    _ = user
    try:
        return rmds_service.enviar_remessa_api(db, remessa_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.post("/integracoes/rmds/devolutiva")
def receber_devolutiva_rmds(
    payload: dict,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_rmds", "editar")),
):
    """Ingestão segura de eventos externos da rede (RMDS)."""
    ator = getattr(user, "nome", "") or getattr(user, "username", "") or ""
    client_ip = request.client.host if request.client else ""
    try:
        return rmds_service.receber_devolutiva(
            db, payload, usuario=ator, client_ip=client_ip
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get("/integracoes/rmds/status")
def status_rmds(
    db: Session = Depends(get_db),
    user: User = Depends(need_any_perm("cfg_rmds", "integracoes")),
):
    _ = user
    total_remessas = len(db.exec(select(RmdsRemessa.id)).all())
    total_eventos = len(db.exec(select(RmdsDevolutivaEvento.id)).all())
    nao_vinculados = len(
        db.exec(
            select(RmdsDevolutivaEvento.id).where(
                RmdsDevolutivaEvento.status == "nao_vinculado"
            )
        ).all()
    )
    return {
        "validacao": rmds_service.validar_configuracao(db),
        "total_remessas": total_remessas,
        "total_eventos_devolutiva": total_eventos,
        "eventos_nao_vinculados": nao_vinculados,
        "gerado_em": datetime.utcnow(),
    }


@router.get("/tfd/pacientes/{paciente_id}/rmds/linha-tempo")
def linha_tempo_rmds_paciente(
    paciente_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(
        need_any_perm("tfd_pacientes", "tfd_medico", "cfg_rmds")
    ),
):
    ator = getattr(user, "nome", "") or getattr(user, "username", "") or ""
    try:
        return rmds_service.linha_tempo_paciente(db, paciente_id, usuario=ator)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
