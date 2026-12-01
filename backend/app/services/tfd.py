from datetime import date
import time
import unicodedata
import weakref

from sqlalchemy import text
from sqlmodel import Session, func, select

from app.models.tfd import (
    ExameFila,
    Faturamento,
    Paciente,
    Veiculo,
    Viagem,
    ViagemPaciente,
)

_ACENTOS_DE = "ÁÀÃÂÄÉÈÊËÍÌÎÏÓÒÕÔÖÚÙÛÜÇÑÝŸáàãâäéèêëíìîïóòõôöúùûüçñýÿ"
_ACENTOS_PARA = "AAAAAEEEEIIIIOOOOOUUUUCNYYaaaaaeeeeiiiiooooouuuucnyy"
# modo de normalização por engine ("sa" | "unaccent" | "translate") + timestamp
_PG_NORM_CACHE: weakref.WeakKeyDictionary[object, tuple[str, float]] = weakref.WeakKeyDictionary()
_PG_NORM_RECHECK_TTL = 60.0


def remover_acentos(texto: str) -> str:
    """Remove marcas diacríticas de strings para comparação textual normalizada."""
    if not texto:
        return ""
    nfkd = unicodedata.normalize("NFKD", str(texto))
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def _expressao_normalizada(coluna, modo: str):
    if modo == "sa":
        return func.sa_search_norm(coluna)
    if modo == "unaccent":
        return func.unaccent(coluna)
    return func.translate(coluna, _ACENTOS_DE, _ACENTOS_PARA)


def coluna_sem_acento(db: Session, coluna):
    """Retorna expressão SQL normalizada para acentos (PostgreSQL) ou a coluna (SQLite).

    Quando a função ``sa_search_norm`` existe (criada junto com os índices GIN de
    trigram), ela é usada — assim a consulta casa exatamente com o índice e a
    busca por trecho deixa de varrer a tabela inteira.
    """
    try:
        bind = db.get_bind()
        dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
    except Exception:
        return coluna

    if dialect_name != "postgresql":
        return coluna

    alvo = getattr(bind, "engine", bind)
    agora = time.monotonic()
    try:
        cached = _PG_NORM_CACHE.get(alvo)
    except TypeError:
        cached = None
    if cached is not None:
        modo, ts = cached
        # "sa" é estável; os fallbacks são reavaliados para pegar os índices
        # criados em segundo plano logo após o boot.
        if modo == "sa" or (agora - ts) < _PG_NORM_RECHECK_TTL:
            return _expressao_normalizada(coluna, modo)

    try:
        modo = (
            db.execute(
                text(
                    "SELECT CASE "
                    "WHEN EXISTS(SELECT 1 FROM pg_proc WHERE proname = 'sa_search_norm') THEN 'sa' "
                    "WHEN EXISTS(SELECT 1 FROM pg_proc WHERE proname = 'unaccent') THEN 'unaccent' "
                    "ELSE 'translate' END"
                )
            ).scalar()
            or "translate"
        )
    except Exception:
        modo = "translate"

    try:
        _PG_NORM_CACHE[alvo] = (modo, agora)
    except TypeError:
        pass
    return _expressao_normalizada(coluna, modo)


def resumo_tfd(db: Session, competencia: str) -> dict:
    try:
        ano, mes = map(int, competencia.split("-"))
        dt_ini = date(ano, mes, 1)
        dt_fim = date(ano + 1, 1, 1) if mes == 12 else date(ano, mes + 1, 1)
        filtro_viagem = [Viagem.data_viagem >= dt_ini, Viagem.data_viagem < dt_fim]
    except Exception:
        filtro_viagem = []

    viagens = db.exec(
        select(func.count(Viagem.id)).where(*filtro_viagem)
    ).one()
    passageiros = db.exec(
        select(func.count(ViagemPaciente.id))
        .join(Viagem, Viagem.id == ViagemPaciente.viagem_id)
        .where(*filtro_viagem)
    ).one()
    exames_ag = db.exec(
        select(func.count(ExameFila.id)).where(ExameFila.status == "aguardando")
    ).one()
    exames_urg = db.exec(
        select(func.count(ExameFila.id)).where(
            ExameFila.status == "aguardando", ExameFila.prioridade == "urgente"
        )
    ).one()
    valor = (
        db.exec(
            select(func.coalesce(func.sum(Faturamento.valor * Faturamento.quantidade), 0))
            .join(Paciente, Faturamento.paciente_id == Paciente.id)
            .where(
                Faturamento.competencia == competencia,
                (Paciente.eh_teste == False) | (Paciente.eh_teste.is_(None)),
            )
        ).one()
        or 0
    )
    cap_total = (
        db.exec(
            select(func.coalesce(func.sum(Veiculo.capacidade), 0))
            .join(Viagem, Viagem.veiculo_id == Veiculo.id)
            .where(*filtro_viagem)
        ).one()
        or 0
    )
    ocup = round((passageiros / cap_total * 100) if cap_total else 0, 1)
    return {
        "viagens_mes": viagens or 0,
        "passageiros_mes": passageiros or 0,
        "exames_aguardando": exames_ag or 0,
        "exames_urgentes": exames_urg or 0,
        "valor_competencia": float(valor),
        "ocupacao_media": ocup,
    }


def hoje_str() -> str:
    return date.today().strftime("%Y-%m")
