"""Fila, agendamento e execução da compressão interna de documentos.

Roda no serviço dedicado ``compressor`` (ou manualmente em testes). Garante:
- no máximo uma execução ativa (``ativa_marker`` único + advisory lock no
  processo dedicado);
- cada documento é reivindicado atomicamente (status PENDENTE/ERRO retentável
  -> PROCESSANDO com run_id) e nunca processado de novo após estado terminal;
- progresso, contadores e estimativa persistidos em ``document_compression_runs``;
- execução dentro da janela configurável e com limite de tempo por execução,
  ritmo (duty cycle) e recuperação de interrupções.
"""

from __future__ import annotations

import logging
import resource
import threading
import time
from datetime import datetime, time as dtime, timedelta, timezone
from pathlib import Path
from typing import Optional, Tuple
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app.db.session import engine
from app.models.compressao_documentos import (
    DocumentCompressionRun,
    DocumentCompressionSettings,
    RITMOS_COMPRESSAO,
)
from app.models.lab_fase6 import LabResultadoArquivo
from app.models.paciente_documento import PacienteDocumento
from app.services.document_classifier import (
    CLASSIFICADOR_VERSAO,
    PERFIL_DOCUMENTO,
    PERFIL_PRESERVAR,
    classificar_documento,
)
from app.services.document_compression import (
    POLITICA_VERSAO,
    STATUS_COMPRIMIDO,
    STATUS_ERRO,
    STATUS_IGNORADO,
    STATUS_PENDENTE,
    STATUS_PROCESSANDO,
    STATUS_SEM_GANHO,
    STATUS_TERMINAIS,
    CompressionError,
    ResultadoCompressao,
    processar_arquivo,
    sha256_arquivo,
)

logger = logging.getLogger("document_compression_worker")

TZ_SP = ZoneInfo("America/Sao_Paulo")
MAX_TENTATIVAS = 3
ACTIVE_LOCK_ID = 947261833

# Metas de uso de CPU (núcleos) por ritmo; o container do compressor tem
# limite de 0,75 CPU, então "RAPIDO" aproveita o teto sem estourar o host.
RITMO_TARGET_CPU = {"ECONOMICO": 0.30, "EQUILIBRADO": 0.50, "RAPIDO": 0.75}

# Estimativas iniciais (ms) para ETA antes de medir os primeiros arquivos.
_ESTIMATIVA_MS = {"imagem": 450.0, "pdf": 650.0, "laudo": 550.0}


class ExecucaoAtivaError(RuntimeError):
    def __init__(self, run: DocumentCompressionRun):
        super().__init__("Já existe uma execução de compressão ativa.")
        self.run = run


class SemDocumentosPendentesError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Configuração / janela / serialização
# ---------------------------------------------------------------------------

def _parse_hora(valor: str) -> dtime:
    texto = (valor or "").strip()
    try:
        hh, mm = texto.split(":")
        h, m = int(hh), int(mm)
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ValueError
        return dtime(hour=h, minute=m)
    except Exception as exc:
        raise ValueError(f"Horário inválido '{valor}'. Use HH:MM.") from exc


def obter_settings(db: Session) -> DocumentCompressionSettings:
    cfg = db.get(DocumentCompressionSettings, 1)
    if cfg is None:
        cfg = DocumentCompressionSettings(id=1)
        db.add(cfg)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            cfg = db.get(DocumentCompressionSettings, 1)
        if cfg is not None:
            db.refresh(cfg)
    return cfg


def salvar_settings(
    db: Session,
    *,
    habilitado: bool,
    hora_inicio: str,
    hora_fim: str,
    ritmo: str,
    limite_minutos: int,
    usuario_nome: str = "",
) -> DocumentCompressionSettings:
    inicio = _parse_hora(hora_inicio)
    fim = _parse_hora(hora_fim)
    if inicio == fim:
        raise ValueError("Horário de início e fim não podem ser iguais.")
    ritmo_norm = (ritmo or "").strip().upper()
    if ritmo_norm not in RITMOS_COMPRESSAO:
        raise ValueError(
            "Ritmo inválido. Use ECONOMICO, EQUILIBRADO ou RAPIDO."
        )
    try:
        limite = int(limite_minutos)
    except Exception as exc:
        raise ValueError("Limite de tempo inválido.") from exc
    if limite < 0 or limite > 1440:
        raise ValueError("Limite de tempo deve estar entre 0 e 1440 minutos (0 = sem limite).")
    cfg = obter_settings(db)
    cfg.habilitado = bool(habilitado)
    cfg.hora_inicio = inicio.strftime("%H:%M")
    cfg.hora_fim = fim.strftime("%H:%M")
    cfg.ritmo = ritmo_norm
    cfg.limite_minutos = limite
    cfg.atualizado_em = datetime.utcnow()
    cfg.atualizado_por_nome = (usuario_nome or "")[:120]
    db.add(cfg)
    db.commit()
    db.refresh(cfg)
    return cfg


def _como_local(agora_utc: datetime | None = None) -> datetime:
    agora = agora_utc or datetime.utcnow()
    if agora.tzinfo is None:
        agora = agora.replace(tzinfo=timezone.utc)
    return agora.astimezone(TZ_SP)


def janela_info(
    cfg: DocumentCompressionSettings, agora_utc: datetime | None = None
) -> dict:
    """Calcula se está dentro da janela e a referência/data e próxima abertura."""
    agora_local = _como_local(agora_utc)
    inicio = _parse_hora(cfg.hora_inicio)
    fim = _parse_hora(cfg.hora_fim)
    hoje = agora_local.date()
    t = agora_local.timetz().replace(tzinfo=None)

    if inicio <= fim:
        dentro = inicio <= t < fim
        if dentro:
            inicio_dt = datetime.combine(hoje, inicio, tzinfo=TZ_SP)
            fim_dt = datetime.combine(hoje, fim, tzinfo=TZ_SP)
        elif t < inicio:
            inicio_dt = datetime.combine(hoje, inicio, tzinfo=TZ_SP)
            fim_dt = datetime.combine(hoje, fim, tzinfo=TZ_SP)
        else:
            amanha = hoje + timedelta(days=1)
            inicio_dt = datetime.combine(amanha, inicio, tzinfo=TZ_SP)
            fim_dt = datetime.combine(amanha, fim, tzinfo=TZ_SP)
    else:
        # Janela que cruza a meia-noite (ex.: 23:00 -> 05:00).
        if t >= inicio:
            dentro = True
            inicio_dt = datetime.combine(hoje, inicio, tzinfo=TZ_SP)
            fim_dt = datetime.combine(hoje + timedelta(days=1), fim, tzinfo=TZ_SP)
        elif t < fim:
            dentro = True
            inicio_dt = datetime.combine(hoje - timedelta(days=1), inicio, tzinfo=TZ_SP)
            fim_dt = datetime.combine(hoje, fim, tzinfo=TZ_SP)
        else:
            dentro = False
            inicio_dt = datetime.combine(hoje, inicio, tzinfo=TZ_SP)
            fim_dt = datetime.combine(hoje + timedelta(days=1), fim, tzinfo=TZ_SP)
    return {
        "dentro": dentro,
        "inicio_local": inicio_dt,
        "fim_local": fim_dt,
        "janela_ref": inicio_dt.date().isoformat(),
    }


# ---------------------------------------------------------------------------
# Elegibilidade / fila / execução
# ---------------------------------------------------------------------------

def _elegivel_paciente():
    return and_(
        PacienteDocumento.ativo == True,  # noqa: E712
        or_(
            PacienteDocumento.status_compressao == STATUS_PENDENTE,
            and_(
                PacienteDocumento.status_compressao == STATUS_ERRO,
                PacienteDocumento.compressao_tentativas < MAX_TENTATIVAS,
            ),
        ),
    )


def _elegivel_lab():
    return and_(
        LabResultadoArquivo.ativo == True,  # noqa: E712
        or_(
            LabResultadoArquivo.status_compressao == STATUS_PENDENTE,
            and_(
                LabResultadoArquivo.status_compressao == STATUS_ERRO,
                LabResultadoArquivo.compressao_tentativas < MAX_TENTATIVAS,
            ),
        ),
    )


def informacoes_fila(db: Session) -> dict:
    def _contar(model, cond):
        row = db.execute(
            select(
                func.count(model.id),
                func.coalesce(func.sum(model.tamanho_bytes), 0),
            ).where(cond)
        ).one()
        return int(row[0] or 0), int(row[1] or 0)

    docs_qtd, docs_bytes = _contar(PacienteDocumento, _elegivel_paciente())
    labs_qtd, labs_bytes = _contar(LabResultadoArquivo, _elegivel_lab())

    # Mix para estimativa inicial (imagem vs PDF vs laudo).
    img_qtd = int(
        db.execute(
            select(func.count(PacienteDocumento.id)).where(
                _elegivel_paciente(),
                PacienteDocumento.mime_type.in_(["image/jpeg", "image/png"]),
            )
        ).scalar()
        or 0
    )
    pdf_docs = max(0, docs_qtd - img_qtd)
    estimativa_ms = (
        img_qtd * _ESTIMATIVA_MS["imagem"]
        + pdf_docs * _ESTIMATIVA_MS["pdf"]
        + labs_qtd * _ESTIMATIVA_MS["laudo"]
    )
    total = docs_qtd + labs_qtd
    return {
        "paciente_documentos": docs_qtd,
        "laudos_laboratorio": labs_qtd,
        "total": total,
        "bytes": docs_bytes + labs_bytes,
        "media_estimada_ms": (estimativa_ms / total) if total else 0.0,
    }


def obter_run_ativo(db: Session) -> Optional[DocumentCompressionRun]:
    return db.execute(
        select(DocumentCompressionRun)
        .where(DocumentCompressionRun.ativa_marker == 1)
        .order_by(DocumentCompressionRun.id.desc())
        .limit(1)
    ).scalars().first()


def _ultima_execucao(db: Session) -> Optional[DocumentCompressionRun]:
    return db.execute(
        select(DocumentCompressionRun)
        .where(DocumentCompressionRun.ativa_marker.is_(None))
        .order_by(DocumentCompressionRun.id.desc())
        .limit(1)
    ).scalars().first()


def serializar_run(run: Optional[DocumentCompressionRun], agora_utc: datetime | None = None) -> Optional[dict]:
    if run is None:
        return None
    agora = agora_utc or datetime.utcnow()
    total = int(run.total_arquivos or 0)
    processados = int(run.processados or 0)
    restantes = max(0, total - processados)
    eta_seg = None
    if run.ativa_marker == 1 and run.status in ("SOLICITADO", "EM_ANDAMENTO", "PAUSADA"):
        media = float(run.media_ms or 0)
        eta_seg = int(round(restantes * media / 1000.0)) if restantes > 0 else 0
    decorrido = None
    if run.iniciado_em:
        decorrido = max(0, int((agora - run.iniciado_em).total_seconds()))
    limite_restante = None
    if run.ativa_marker == 1 and int(run.limite_minutos or 0) > 0 and decorrido is not None:
        limite_restante = max(0, int(run.limite_minutos) * 60 - decorrido)
    return {
        "id": run.id,
        "origem": run.origem,
        "status": run.status,
        "total_arquivos": total,
        "processados": processados,
        "comprimidos": run.comprimidos,
        "sem_ganho": run.sem_ganho,
        "ignorados": run.ignorados,
        "erros": run.erros,
        "percentual": round((processados / total * 100.0), 1) if total else (100.0 if run.status in ("CONCLUIDA",) else 0.0),
        "restantes": restantes,
        "bytes_antes": run.bytes_antes,
        "bytes_depois": run.bytes_depois,
        "bytes_economizados": max(0, int(run.bytes_antes or 0) - int(run.bytes_depois or 0)),
        "media_ms": run.media_ms,
        "eta_segundos": eta_seg,
        "arquivo_atual": run.arquivo_atual,
        "ritmo": run.ritmo,
        "limite_minutos": run.limite_minutos,
        "decorrido_segundos": decorrido,
        "limite_restante_segundos": limite_restante,
        "motivo_pausa": run.motivo_pausa,
        "mensagem_erro": run.mensagem_erro,
        "solicitado_por_nome": run.solicitado_por_nome,
        "criado_em": run.criado_em.isoformat() if run.criado_em else None,
        "iniciado_em": run.iniciado_em.isoformat() if run.iniciado_em else None,
        "finalizado_em": run.finalizado_em.isoformat() if run.finalizado_em else None,
        "ultima_atualizacao": run.ultima_atualizacao.isoformat() if run.ultima_atualizacao else None,
        "ativa": run.ativa_marker == 1,
        "origem_label": "Manual" if run.origem == "MANUAL" else "Agendada",
        "status_label": {
            "SOLICITADO": "Solicitada",
            "EM_ANDAMENTO": "Em andamento",
            "PAUSADA": "Pausada",
            "CONCLUIDA": "Concluída",
            "PARCIAL": "Parcial",
            "CANCELADA": "Cancelada",
            "ERRO": "Erro",
        }.get(run.status, run.status),
    }


def serializar_settings(cfg: DocumentCompressionSettings) -> dict:
    return {
        "habilitado": cfg.habilitado,
        "hora_inicio": cfg.hora_inicio,
        "hora_fim": cfg.hora_fim,
        "ritmo": cfg.ritmo,
        "limite_minutos": cfg.limite_minutos,
        "atualizado_em": cfg.atualizado_em.isoformat() if cfg.atualizado_em else None,
        "atualizado_por_nome": cfg.atualizado_por_nome,
    }


def obter_status(db: Session, agora_utc: datetime | None = None) -> dict:
    agora = agora_utc or datetime.utcnow()
    cfg = obter_settings(db)
    fila = informacoes_fila(db)
    run_ativa = obter_run_ativo(db)
    ultima = _ultima_execucao(db)
    janela = janela_info(cfg, agora)
    proxima_iso = None
    if cfg.habilitado and fila["total"] > 0:
        # Se já existe execução automática nesta janela, mostra a próxima.
        auto_na_janela = None
        if janela["dentro"]:
            auto_na_janela = db.execute(
                select(DocumentCompressionRun)
                .where(
                    DocumentCompressionRun.origem == "AUTO",
                    DocumentCompressionRun.janela_ref == janela["janela_ref"],
                )
                .limit(1)
            ).scalars().first()
        if janela["dentro"] and auto_na_janela is None and run_ativa is None:
            proxima_iso = agora.replace(microsecond=0).isoformat() + "+00:00"
        else:
            alvo = janela["inicio_local"]
            if janela["dentro"]:
                alvo = janela["inicio_local"] + timedelta(days=1)
            proxima_iso = alvo.astimezone(timezone.utc).replace(microsecond=0).isoformat()
    return {
        "config": serializar_settings(cfg),
        "fila": fila,
        "execucao_ativa": serializar_run(run_ativa, agora),
        "ultima_execucao": serializar_run(ultima, agora),
        "janela_aberta": janela["dentro"],
        "proxima_execucao": proxima_iso,
        "ritmos": [{"codigo": k, "rotulo": v} for k, v in RITMOS_COMPRESSAO.items()],
        "versoes": {"classificador": CLASSIFICADOR_VERSAO, "politica": POLITICA_VERSAO},
        "servidor": {
            "limite_cpu_container": 0.75,
            "alvos_cpu_por_ritmo": RITMO_TARGET_CPU,
        },
    }


# ---------------------------------------------------------------------------
# Criação / controle de execuções
# ---------------------------------------------------------------------------

def criar_run_manual(db: Session, user) -> DocumentCompressionRun:
    ativa = obter_run_ativo(db)
    if ativa is not None:
        raise ExecucaoAtivaError(ativa)
    fila = informacoes_fila(db)
    if fila["total"] <= 0:
        raise SemDocumentosPendentesError("Não há documentos pendentes para comprimir.")
    cfg = obter_settings(db)
    run = DocumentCompressionRun(
        origem="MANUAL",
        status="SOLICITADO",
        ativa_marker=1,
        total_arquivos=fila["total"],
        media_ms=float(fila["media_estimada_ms"] or 700.0),
        ritmo=cfg.ritmo,
        limite_minutos=cfg.limite_minutos,
        solicitado_por_id=getattr(user, "id", None),
        solicitado_por_nome=(getattr(user, "nome", "") or getattr(user, "username", "") or "")[:120],
    )
    db.add(run)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        ativa = obter_run_ativo(db)
        if ativa is not None:
            raise ExecucaoAtivaError(ativa) from exc
        raise
    db.refresh(run)
    return run


def _criar_run_automatica(
    db: Session, cfg: DocumentCompressionSettings, janela: dict, fila: dict, agora: datetime
) -> DocumentCompressionRun:
    run = DocumentCompressionRun(
        origem="AUTO",
        status="SOLICITADO",
        ativa_marker=1,
        total_arquivos=fila["total"],
        media_ms=float(fila["media_estimada_ms"] or 700.0),
        ritmo=cfg.ritmo,
        limite_minutos=cfg.limite_minutos,
        janela_ref=janela["janela_ref"],
        solicitado_por_nome="Rotina automática",
    )
    db.add(run)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return obter_run_ativo(db)
    db.refresh(run)
    return run


def pausar_run(db: Session) -> Optional[DocumentCompressionRun]:
    run = obter_run_ativo(db)
    if not run:
        return None
    if run.status == "SOLICITADO":
        run.status = "PAUSADA"
        run.motivo_pausa = "Pausado manualmente"
        run.pausa_solicitada = True
        run.ultima_atualizacao = datetime.utcnow()
        db.add(run)
        db.commit()
        db.refresh(run)
        return run
    if run.status == "EM_ANDAMENTO":
        run.pausa_solicitada = True
        run.ultima_atualizacao = datetime.utcnow()
        db.add(run)
        db.commit()
        db.refresh(run)
        return run
    return run


def retomar_run(db: Session) -> Optional[DocumentCompressionRun]:
    run = obter_run_ativo(db)
    if not run:
        return None
    if run.status != "PAUSADA":
        return run
    run.status = "SOLICITADO"
    run.pausa_solicitada = False
    run.motivo_pausa = ""
    run.ultima_atualizacao = datetime.utcnow()
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def cancelar_run(db: Session) -> Optional[DocumentCompressionRun]:
    run = obter_run_ativo(db)
    if not run:
        return None
    agora = datetime.utcnow()
    if run.status in ("SOLICITADO", "PAUSADA"):
        run.status = "CANCELADA"
        run.cancelamento_solicitado = True
        run.ativa_marker = None
        run.finalizado_em = agora
        run.arquivo_atual = ""
        run.motivo_pausa = "Cancelado pelo usuário"
        run.ultima_atualizacao = agora
        db.add(run)
        db.commit()
        db.refresh(run)
        return run
    run.cancelamento_solicitado = True
    run.ultima_atualizacao = agora
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


# ---------------------------------------------------------------------------
# Processamento
# ---------------------------------------------------------------------------

def _rusage_cpu() -> float:
    s = resource.getrusage(resource.RUSAGE_SELF)
    c = resource.getrusage(resource.RUSAGE_CHILDREN)
    return float(s.ru_utime + s.ru_stime + c.ru_utime + c.ru_stime)


def _recuperar_processando(db: Session, run_id: int) -> int:
    """Devolve à fila itens PROCESSANDO de uma execução interrompida."""
    total = 0
    for model in (PacienteDocumento, LabResultadoArquivo):
        itens = db.execute(
            select(model).where(
                model.status_compressao == STATUS_PROCESSANDO,
                model.compressao_run_id == run_id,
            )
        ).scalars().all()
        for item in itens:
            item.status_compressao = STATUS_PENDENTE if int(item.compressao_tentativas or 0) <= 1 else STATUS_ERRO
            if int(item.compressao_tentativas or 0) <= 1:
                item.compressao_tentativas = 0
            else:
                item.compressao_tentativas = max(0, int(item.compressao_tentativas or 0) - 1)
            item.compressao_iniciada_em = None
            item.compressao_run_id = None
            db.add(item)
            total += 1
    if total:
        db.commit()
    return total


def _cond_claim_paciente(run_id: int):
    # Um item que falhou nesta mesma execução não é reivindicado de novo nela;
    # a retentativa (até 3) acontece em execuções posteriores.
    return and_(
        _elegivel_paciente(),
        or_(
            PacienteDocumento.compressao_run_id.is_(None),
            PacienteDocumento.compressao_run_id != run_id,
        ),
    )


def _cond_claim_lab(run_id: int):
    return and_(
        _elegivel_lab(),
        or_(
            LabResultadoArquivo.compressao_run_id.is_(None),
            LabResultadoArquivo.compressao_run_id != run_id,
        ),
    )


def _claim_paciente(db: Session, run_id: int) -> Optional[Tuple[str, int]]:
    cond = _cond_claim_paciente(run_id)
    stmt = (
        select(PacienteDocumento.id, PacienteDocumento.compressao_tentativas)
        .where(cond)
        .order_by(PacienteDocumento.id)
        .limit(1)
    )
    if db.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)
    row = db.execute(stmt).first()
    if not row:
        return None
    doc_id, tentativas = row
    agora = datetime.utcnow()
    res = db.execute(
        update(PacienteDocumento)
        .where(PacienteDocumento.id == doc_id, cond)
        .values(
            status_compressao=STATUS_PROCESSANDO,
            compressao_run_id=run_id,
            compressao_iniciada_em=agora,
            compressao_tentativas=int(tentativas or 0) + 1,
            compressao_erro="",
            compressao_motivo="",
        )
    )
    if (res.rowcount or 0) != 1:
        db.rollback()
        return None
    db.commit()
    return ("documento", int(doc_id))


def _claim_lab(db: Session, run_id: int) -> Optional[Tuple[str, int]]:
    cond = _cond_claim_lab(run_id)
    stmt = (
        select(LabResultadoArquivo.id, LabResultadoArquivo.compressao_tentativas)
        .where(cond)
        .order_by(LabResultadoArquivo.id)
        .limit(1)
    )
    if db.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)
    row = db.execute(stmt).first()
    if not row:
        return None
    arq_id, tentativas = row
    agora = datetime.utcnow()
    res = db.execute(
        update(LabResultadoArquivo)
        .where(LabResultadoArquivo.id == arq_id, cond)
        .values(
            status_compressao=STATUS_PROCESSANDO,
            compressao_run_id=run_id,
            compressao_iniciada_em=agora,
            compressao_tentativas=int(tentativas or 0) + 1,
            compressao_erro="",
            compressao_motivo="",
        )
    )
    if (res.rowcount or 0) != 1:
        db.rollback()
        return None
    db.commit()
    return ("laudo", int(arq_id))


def _claim_proximo(db: Session, run_id: int, prefer_lab: bool) -> Optional[Tuple[str, int]]:
    ordem = [
        ("laudo", _claim_lab),
        ("documento", _claim_paciente),
    ]
    if not prefer_lab:
        ordem.reverse()
    for _tipo, fn in ordem:
        claimed = fn(db, run_id)
        if claimed:
            return claimed
    return None


def _duracao_com_pacing(
    duracao_engine_s: float,
    cpu_s: float,
    ritmo: str,
    stop_event: Optional[threading.Event],
    sleep_fn,
) -> float:
    """Dosa o uso de CPU com pausas curtas para respeitar o ritmo escolhido."""
    if cpu_s <= 0 or duracao_engine_s <= 0:
        return duracao_engine_s
    alvo = RITMO_TARGET_CPU.get((ritmo or "").upper(), 0.50)
    if alvo <= 0:
        return duracao_engine_s
    pausa = max(0.0, cpu_s / alvo - duracao_engine_s)
    pausa = min(pausa, 2.0)  # mantém progresso responsivo mesmo em arquivos pesados
    if pausa > 0.02:
        if stop_event is not None:
            # pausa curta e interrompível
            restante = pausa
            while restante > 0 and not stop_event.is_set():
                passo = min(0.2, restante)
                sleep_fn(passo)
                restante -= passo
        else:
            sleep_fn(pausa)
        return duracao_engine_s + pausa
    return duracao_engine_s


def _obter_caminho(record, tipo: str) -> Optional[Path]:
    if tipo == "documento":
        from app.api.v1.paciente_documentos import obter_caminho_documento

        return obter_caminho_documento(record)
    from app.services.laudo_storage import obter_caminho_arquivo_laudo

    return obter_caminho_arquivo_laudo(record)


def _caminho_ainda_referenciado(
    db: Session, tipo: str, item_id: int, caminho: Path
) -> bool:
    """Indica se outro registro ativo ainda aponta para o mesmo arquivo físico."""
    caminho_str = str(caminho)
    for model, tipo_registro in (
        (PacienteDocumento, "documento"),
        (LabResultadoArquivo, "laudo"),
    ):
        conds = [
            model.ativo == True,  # noqa: E712
            model.caminho_storage == caminho_str,
        ]
        if tipo_registro == tipo:
            conds.append(model.id != item_id)
        if db.exec(select(model.id).where(*conds).limit(1)).first() is not None:
            return True
    return False


def _processar_item(
    db: Session,
    tipo: str,
    item_id: int,
    run_id: int,
    *,
    stop_event: Optional[threading.Event] = None,
    sleep_fn=time.sleep,
) -> None:
    model = PacienteDocumento if tipo == "documento" else LabResultadoArquivo
    record = db.get(model, item_id)
    run = db.get(DocumentCompressionRun, run_id)
    if record is None or run is None:
        return
    caminho_antigo: Optional[Path] = None
    caminho_novo: Optional[Path] = None
    resultado: Optional[ResultadoCompressao] = None
    erro_msg = ""
    classificacao = None
    duracao_ms = 0

    try:
        if not record.ativo:
            raise CompressionError("documento removido/inativo durante o processamento")
        origem = _obter_caminho(record, tipo)
        if origem is None:
            raise CompressionError("arquivo não encontrado no storage")
        caminho_antigo = origem
        mime_atual = (record.mime_type or "").lower().strip()
        esperado = (getattr(record, "sha256_arquivo_atual", "") or getattr(record, "sha256_hash", "") or "").lower()
        atual = sha256_arquivo(origem)
        if esperado and atual != esperado:
            raise CompressionError("hash do arquivo armazenado diverge do registro")

        perfil = PERFIL_PRESERVAR
        if tipo == "documento":
            if (getattr(record, "classificador_versao", "") or "") != CLASSIFICADOR_VERSAO:
                classificacao = classificar_documento(origem, mime_atual)
                perfil = classificacao.perfil if classificacao.perfil == PERFIL_DOCUMENTO else PERFIL_PRESERVAR
            else:
                perfil = (
                    PERFIL_DOCUMENTO
                    if getattr(record, "perfil_compressao", "") == PERFIL_DOCUMENTO
                    else PERFIL_PRESERVAR
                )

        t0 = time.perf_counter()
        cpu0 = _rusage_cpu()
        try:
            resultado = processar_arquivo(origem, mime_atual, perfil)
        except Exception as exc:  # falha do processamento vira ERRO com retentativa
            erro_msg = f"{type(exc).__name__}: {exc}"[:1000]
            resultado = None
        cpu1 = _rusage_cpu()
        duracao_engine_s = max(0.0, time.perf_counter() - t0)
        duracao_total_s = _duracao_com_pacing(
            duracao_engine_s,
            max(0.0, cpu1 - cpu0),
            run.ritmo,
            stop_event,
            sleep_fn,
        )
        duracao_ms = int(round(duracao_total_s * 1000))
        if resultado is not None and resultado.destino is not None:
            caminho_novo = resultado.destino
    except Exception as exc:
        erro_msg = f"{type(exc).__name__}: {exc}"[:1000]
        resultado = None

    agora = datetime.utcnow()
    db.expire_all()
    record = db.get(model, item_id)
    run = db.get(DocumentCompressionRun, run_id)
    if record is None or run is None:
        if caminho_novo is not None:
            try:
                caminho_novo.unlink(missing_ok=True)
            except OSError:
                pass
        return

    # A classificação é registrada mesmo quando a compactação não gera ganho.
    if classificacao is not None and tipo == "documento":
        record.perfil_compressao = classificacao.perfil
        record.classificacao_confianca = float(classificacao.confianca)
        record.classificacao_motivo = (classificacao.motivo or "")[:255]
        record.classificador_versao = classificacao.versao

    if not record.ativo:
        # Removido durante o processamento: descarta o candidato e não troca nada.
        if caminho_novo is not None:
            try:
                caminho_novo.unlink(missing_ok=True)
            except OSError:
                pass
        record.status_compressao = STATUS_IGNORADO
        record.compressao_motivo = "documento removido durante o processamento"
        record.comprimido_em = agora
        record.compressao_duracao_ms = duracao_ms
        db.add(record)
        if run.ativa_marker == 1:
            run.processados = int(run.processados or 0) + 1
            run.ignorados = int(run.ignorados or 0) + 1
            run.arquivo_atual = ""
            run.ultima_atualizacao = agora
            db.add(run)
        db.commit()
        return

    old_size = int(record.tamanho_bytes or 0)
    if not int(getattr(record, "tamanho_original_bytes", 0) or 0):
        record.tamanho_original_bytes = old_size

    status_final = STATUS_ERRO
    deve_apagar_novo = True
    if erro_msg:
        record.status_compressao = STATUS_ERRO
        record.compressao_erro = erro_msg
        record.comprimido_em = agora
        status_final = STATUS_ERRO
    elif resultado is not None:
        status_final = resultado.status
        if resultado.status == STATUS_COMPRIMIDO and resultado.destino is not None:
            record.caminho_storage = str(resultado.destino)
            record.nome_arquivo_sistema = resultado.destino.name
            record.mime_type = resultado.mime_type
            record.tamanho_bytes = int(resultado.tamanho_bytes)
            record.sha256_arquivo_atual = resultado.sha256
            record.comprimido_em = agora
            record.compressao_versao = POLITICA_VERSAO
            record.compressao_motivo = ""
            record.compressao_erro = ""
            deve_apagar_novo = False
        elif resultado.status == STATUS_IGNORADO:
            record.status_compressao = STATUS_IGNORADO
            record.comprimido_em = agora
            record.compressao_versao = POLITICA_VERSAO
            record.compressao_motivo = (resultado.motivo or "")[:255]
            record.compressao_erro = ""
        else:
            record.status_compressao = STATUS_SEM_GANHO
            record.comprimido_em = agora
            record.compressao_versao = POLITICA_VERSAO
            record.compressao_motivo = (resultado.motivo or "")[:255]
            record.compressao_erro = ""
            if not record.sha256_arquivo_atual:
                record.sha256_arquivo_atual = record.sha256_hash or ""
        record.status_compressao = status_final
    record.compressao_duracao_ms = duracao_ms
    db.add(record)

    if run.ativa_marker == 1:
        run.processados = int(run.processados or 0) + 1
        if status_final == STATUS_COMPRIMIDO and resultado is not None:
            run.comprimidos = int(run.comprimidos or 0) + 1
            run.bytes_antes = int(run.bytes_antes or 0) + old_size
            run.bytes_depois = int(run.bytes_depois or 0) + int(resultado.tamanho_bytes)
        elif status_final == STATUS_ERRO:
            run.erros = int(run.erros or 0) + 1
        elif status_final == STATUS_IGNORADO:
            run.ignorados = int(run.ignorados or 0) + 1
        else:
            run.sem_ganho = int(run.sem_ganho or 0) + 1
        processados_antes = max(0, int(run.processados or 0) - 1)
        if processados_antes <= 0:
            run.media_ms = float(duracao_ms)
        else:
            # EMA suave após os primeiros itens.
            peso = 0.25 if processados_antes >= 5 else (1.0 / (processados_antes + 1))
            run.media_ms = round(
                float(run.media_ms or duracao_ms) * (1 - peso) + float(duracao_ms) * peso, 1
            )
        run.arquivo_atual = ""
        run.ultima_atualizacao = agora
        db.add(run)

    try:
        db.commit()
    except Exception:
        db.rollback()
        if caminho_novo is not None:
            try:
                caminho_novo.unlink(missing_ok=True)
            except OSError:
                pass
        raise

    # Novo arquivo já persistido no banco: remove o antigo somente agora,
    # e apenas se nenhum outro registro ativo (ex.: laudo duplicado na mesma
    # solicitação) ainda depender do mesmo caminho físico.
    if (
        status_final == STATUS_COMPRIMIDO
        and caminho_antigo is not None
        and caminho_novo is not None
        and caminho_antigo != caminho_novo
    ):
        if _caminho_ainda_referenciado(db, tipo, item_id, caminho_antigo):
            logger.info(
                "Arquivo antigo %s mantido: outro registro ativo referencia o mesmo caminho.",
                caminho_antigo,
            )
        else:
            try:
                caminho_antigo.unlink(missing_ok=True)
            except OSError as exc:
                logger.warning("Não foi possível remover arquivo antigo %s: %s", caminho_antigo, exc)
    elif deve_apagar_novo and caminho_novo is not None and caminho_novo.exists():
        try:
            caminho_novo.unlink(missing_ok=True)
        except OSError:
            pass


def _finalizar_run(
    db: Session, run_id: int, status: str, *, motivo: str = "", ativa_marker: Optional[int] = None
) -> Optional[DocumentCompressionRun]:
    db.expire_all()
    run = db.get(DocumentCompressionRun, run_id)
    if run is None:
        return None
    agora = datetime.utcnow()
    run.status = status
    if status == "CONCLUIDA" and int(run.processados or 0) < int(run.total_arquivos or 0):
        # Itens removidos/inativados durante a execução saem do denominador
        # para a barra de progresso terminar em 100%.
        run.total_arquivos = int(run.processados or 0)
    run.finalizado_em = agora if status in ("CONCLUIDA", "PARCIAL", "CANCELADA", "ERRO") else run.finalizado_em
    run.arquivo_atual = ""
    run.ultima_atualizacao = agora
    if motivo:
        run.motivo_pausa = motivo[:255]
    if status == "PAUSADA":
        run.pausa_solicitada = True
    if ativa_marker is not None:
        run.ativa_marker = ativa_marker
    elif status in ("CONCLUIDA", "PARCIAL", "CANCELADA", "ERRO"):
        run.ativa_marker = None
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def processar_run(
    db: Session,
    run_id: int,
    *,
    stop_event: Optional[threading.Event] = None,
    sleep_fn=time.sleep,
    max_items: Optional[int] = None,
    inicio_monotonic: Optional[float] = None,
) -> DocumentCompressionRun | None:
    """Processa a fila de uma execução até concluir, pausar, cancelar ou estourar limite."""
    db.expire_all()
    run = db.get(DocumentCompressionRun, run_id)
    if run is None:
        return None
    if run.ativa_marker != 1:
        return run

    recuperados = _recuperar_processando(db, run_id)
    if recuperados:
        logger.info("Recuperados %d itens PROCESSANDO da execução #%s.", recuperados, run_id)

    agora = datetime.utcnow()
    if run.status in ("SOLICITADO",):
        run.status = "EM_ANDAMENTO"
        # Reinicia o relógio da sessão ativa ao iniciar/retomar (o horário do
        # pedido original fica em criado_em), mantendo o limite de tempo justo.
        run.iniciado_em = agora
        run.pausa_solicitada = False
        run.ultima_atualizacao = agora
        run.arquivo_atual = ""
        db.add(run)
        db.commit()
    elif run.status != "EM_ANDAMENTO":
        return run

    t_inicio = inicio_monotonic if inicio_monotonic is not None else time.monotonic()
    itens_nesta_chamada = 0
    while True:
        if stop_event is not None and stop_event.is_set():
            # Deixa a execução retomável no próximo boot; itens já concluídos
            # estão persistidos e os PROCESSANDO são recuperados depois.
            return db.get(DocumentCompressionRun, run_id)

        db.expire_all()
        run = db.get(DocumentCompressionRun, run_id)
        if run is None:
            return None
        if run.ativa_marker != 1:
            return run
        if run.cancelamento_solicitado:
            return _finalizar_run(db, run_id, "CANCELADA", motivo="Cancelado pelo usuário", ativa_marker=None)
        if run.pausa_solicitada or run.status == "PAUSADA":
            return _finalizar_run(
                db, run_id, "PAUSADA", motivo=run.motivo_pausa or "Pausado manualmente"
            )
        if run.status not in ("SOLICITADO", "EM_ANDAMENTO"):
            return run

        # Limite de tempo da execução (0 = sem limite).
        limite_min = int(run.limite_minutos or 0)
        if limite_min > 0 and (time.monotonic() - t_inicio) >= limite_min * 60:
            return _finalizar_run(
                db,
                run_id,
                "PARCIAL",
                motivo=f"Limite de {limite_min} min da execução atingido; continua na próxima execução.",
                ativa_marker=None,
            )

        # Execução automática respeita o fim da janela configurada.
        if run.origem == "AUTO":
            cfg = db.get(DocumentCompressionSettings, 1)
            if cfg is not None:
                janela = janela_info(cfg, datetime.utcnow())
                if not janela["dentro"]:
                    return _finalizar_run(
                        db,
                        run_id,
                        "PARCIAL",
                        motivo="Fim da janela agendada; continua na próxima execução.",
                        ativa_marker=None,
                    )

        # Alterna levemente o tipo preferido para não deixar laudos esperando.
        claimed = _claim_proximo(db, run_id, prefer_lab=(int(run.processados or 0) % 2 == 1))
        if claimed is None:
            return _finalizar_run(db, run_id, "CONCLUIDA", ativa_marker=None)
        tipo, item_id = claimed

        # Registra o arquivo atual para o painel de progresso.
        run = db.get(DocumentCompressionRun, run_id)
        if run is not None and run.ativa_marker == 1:
            run.arquivo_atual = f"{'Laudo' if tipo == 'laudo' else 'Documento'} #{item_id}"
            run.ultima_atualizacao = datetime.utcnow()
            db.add(run)
            db.commit()

        _processar_item(
            db, tipo, item_id, run_id, stop_event=stop_event, sleep_fn=sleep_fn
        )
        itens_nesta_chamada += 1
        if max_items is not None and itens_nesta_chamada >= max_items:
            return db.get(DocumentCompressionRun, run_id)


def executar_ciclo(
    db: Session,
    *,
    agora_utc: datetime | None = None,
    stop_event: Optional[threading.Event] = None,
    sleep_fn=time.sleep,
    max_items: Optional[int] = None,
) -> Optional[DocumentCompressionRun]:
    """Executa um ciclo do compressor: retoma execução ativa ou agenda uma nova."""
    agora = agora_utc or datetime.utcnow()
    ativa = obter_run_ativo(db)
    if ativa is not None:
        if ativa.status in ("SOLICITADO", "EM_ANDAMENTO"):
            return processar_run(
                db, ativa.id or 0, stop_event=stop_event, sleep_fn=sleep_fn, max_items=max_items
            )
        return ativa

    cfg = obter_settings(db)
    if not cfg.habilitado:
        return None
    janela = janela_info(cfg, agora)
    if not janela["dentro"]:
        return None
    ja_rodou = db.execute(
        select(DocumentCompressionRun.id).where(
            DocumentCompressionRun.origem == "AUTO",
            DocumentCompressionRun.janela_ref == janela["janela_ref"],
        ).limit(1)
    ).first()
    if ja_rodou:
        return None
    fila = informacoes_fila(db)
    if fila["total"] <= 0:
        return None
    run = _criar_run_automatica(db, cfg, janela, fila, agora)
    if run is None or run.id is None:
        return run
    if run.status in ("SOLICITADO", "EM_ANDAMENTO"):
        return processar_run(
            db, run.id, stop_event=stop_event, sleep_fn=sleep_fn, max_items=max_items
        )
    return run


def iniciar_worker_compressao(stop_event: threading.Event) -> None:  # pragma: no cover
    """Loop de longa duração usado pelo processo ``compressor`` dedicado."""
    from app.db.advisory import advisory_lock

    logger.info("Processo compressor de documentos iniciado.")
    while not stop_event.is_set():
        try:
            with advisory_lock(engine, ACTIVE_LOCK_ID) as sou_lider:
                if not sou_lider:
                    stop_event.wait(5)
                    continue
                while not stop_event.is_set():
                    try:
                        with Session(engine) as db:
                            run = executar_ciclo(db, stop_event=stop_event)
                        # Se processou uma execução, verifica logo em seguida se
                        # outra foi solicitada; se ocioso, faz polling leve.
                        stop_event.wait(0.5 if run is not None and run.ativa_marker == 1 else 2.0)
                    except Exception:
                        logger.exception("Erro no ciclo do compressor de documentos.")
                        stop_event.wait(5)
        except Exception:
            logger.exception("Erro no lock do compressor de documentos.")
            stop_event.wait(5)
    logger.info("Processo compressor de documentos encerrado.")


# Fallback para iniciar dentro do worker existente quando necessário (não usado
# no compose de produção, que sobe o serviço compressor dedicado).
_WORKER_THREAD: threading.Thread | None = None
_WORKER_STOP: threading.Event | None = None


def iniciar_thread_compressao() -> None:
    global _WORKER_THREAD, _WORKER_STOP
    if _WORKER_THREAD is not None and _WORKER_THREAD.is_alive():
        return
    _WORKER_STOP = threading.Event()
    _WORKER_THREAD = threading.Thread(
        target=iniciar_worker_compressao,
        args=(_WORKER_STOP,),
        daemon=True,
        name="document_compression_worker",
    )
    _WORKER_THREAD.start()


def parar_thread_compressao() -> None:
    global _WORKER_THREAD, _WORKER_STOP
    if _WORKER_STOP is not None:
        _WORKER_STOP.set()
    if _WORKER_THREAD is not None and _WORKER_THREAD.is_alive():
        _WORKER_THREAD.join(timeout=5)
    _WORKER_THREAD = None
