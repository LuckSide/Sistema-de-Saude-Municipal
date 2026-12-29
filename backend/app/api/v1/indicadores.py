"""Indicadores / Dashboard — agregados fila TFD + agenda lab (somente leitura agregada)."""

from calendar import monthrange
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlmodel import Session, select

from app.core.deps import get_db
from app.services.permissoes import need_perm
from app.models.lab_fase6 import Laboratorio, SolicitacaoMestre
from app.models.tfd import ExameFila, Paciente

router = APIRouter()

MESES_PT = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


def _parse_data(s: str | None, fallback: date) -> date:
    if not s:
        return fallback
    try:
        y, m, d = map(int, s.split("-"))
        return date(y, m, d)
    except Exception:
        return fallback


def _bucket_mes(d: date) -> str:
    return d.strftime("%Y-%m")


def _label_mes(key: str) -> str:
    try:
        y, m = key.split("-")
        return f"{MESES_PT[int(m) - 1]}/{y[2:]}"
    except Exception:
        return key


def _bucket_semana(d: date) -> str:
    iso_ano, iso_sem, _ = d.isocalendar()
    return f"{iso_ano}-S{iso_sem:02d}"


def _label_semana(key: str, inicio: date) -> str:
    return f"{inicio.day:02d}/{inicio.month:02d}"


def _iter_meses(de: date, ate: date) -> list[str]:
    out: list[str] = []
    y, m = de.year, de.month
    while (y, m) <= (ate.year, ate.month):
        out.append(f"{y}-{m:02d}")
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return out


def _iter_semanas(de: date, ate: date) -> list[tuple[str, date, date]]:
    # semanas ISO seg–dom cobrindo [de, ate]
    ini = de - timedelta(days=de.weekday())
    out: list[tuple[str, date, date]] = []
    cur = ini
    while cur <= ate:
        fim = cur + timedelta(days=6)
        out.append((_bucket_semana(cur), cur, fim))
        cur += timedelta(days=7)
    return out


def _nome_tipo(e: ExameFila) -> str:
    t = (e.tipo_fila or "").strip().upper()
    if t:
        return t
    return "SEM TIPO"


def _nome_proc(e: ExameFila) -> str:
    """Nome limpo do procedimento p/ agrupar: 'COD - NOME' -> 'NOME' (upper)."""
    import re as _re

    s = (e.exame or "").strip()
    m = _re.match(r"^[0-9.\-]{4,}\s*-\s*(.+)$", s)
    nome = (m.group(1) if m else s).strip()
    return (nome or s or "SEM PROCEDIMENTO").upper()


def _match_proc(e: ExameFila, termo: str) -> bool:
    t = (termo or "").strip().lower()
    if not t:
        return False
    hay = f"{e.exame or ''} {e.tipo_fila or ''} {e.codigo_procedimento or ''} {_nome_proc(e)}".lower()
    return t in hay


def _metade(d_de: date, d_ate: date) -> date:
    delta = (d_ate - d_de).days
    return d_de + timedelta(days=delta // 2)


_EXAME_CAMPOS = (
    ExameFila.exame,
    ExameFila.tipo_fila,
    ExameFila.codigo_procedimento,
    ExameFila.status,
    ExameFila.prioridade,
    ExameFila.data_pedido,
    ExameFila.data_agendada,
)


def _exames_ativos(db: Session, *filtros):
    """Carrega apenas as colunas usadas nos agregados (evita hidratar modelos inteiros)."""
    return list(
        db.exec(
            select(*_EXAME_CAMPOS).where(ExameFila.ativo == True, *filtros)  # noqa: E712
        ).all()
    )


@router.get("/indicadores/procedimentos-top")
def procedimentos_top(
    de: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ate: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    limit: int = Query(default=8, ge=1, le=20),
    db: Session = Depends(get_db),
    _=Depends(need_perm("dash_indicadores")),
):
    return procs_top_impl(db, de, ate, limit)


def procs_top_impl(db: Session, de: str | None, ate: str | None, limit: int) -> dict:
    hoje = date.today()
    d_ate = _parse_data(ate, hoje)
    prim = date(d_ate.year, d_ate.month, 1)
    m = prim.month - 5
    y = prim.year
    while m <= 0:
        m += 12
        y -= 1
    d_de = _parse_data(de, date(y, m, 1))
    meio = _metade(d_de, d_ate)
    exames = _exames_ativos(db)
    grupos: dict[str, dict] = {}
    for e in exames:
        k = _nome_proc(e)
        g = grupos.setdefault(k, {
            "procedimento": k, "codigo": (e.codigo_procedimento or "").strip(),
            "total_fila": 0, "aguardando": 0, "agendados": 0, "urgentes": 0,
            "novos_pri": 0, "novos_seg": 0, "novos_periodo": 0, "realizados_periodo": 0,
        })
        if e.status in ("aguardando", "agendado"):
            g["total_fila"] += 1
            if e.status == "agendado":
                g["agendados"] += 1
            else:
                g["aguardando"] += 1
            if e.prioridade == "urgente":
                g["urgentes"] += 1
        if e.data_pedido and d_de <= e.data_pedido <= d_ate:
            g["novos_periodo"] += 1
            if e.data_pedido <= meio:
                g["novos_pri"] += 1
            else:
                g["novos_seg"] += 1
        if e.status == "realizado" and e.data_agendada and d_de <= e.data_agendada <= d_ate:
            g["realizados_periodo"] += 1
    itens = []
    for g in grupos.values():
        if g["total_fila"] == 0 and g["novos_periodo"] == 0:
            continue
        pri, seg = g.pop("novos_pri"), g.pop("novos_seg")
        if pri > 0:
            var = round((seg - pri) / pri * 100, 1)
        else:
            var = 100.0 if seg > 0 else 0.0
        g["variacao_pct"] = var
        g["tendencia"] = "alta" if var > 10 else ("queda" if var < -10 else "estavel")
        itens.append(g)
    itens.sort(key=lambda g: g["total_fila"], reverse=True)
    return {"de": d_de.isoformat(), "ate": d_ate.isoformat(), "total": len(itens), "itens": itens[:limit]}


@router.get("/indicadores/procedimentos-evolucao")
def procedimentos_evolucao(
    de: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ate: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    granularidade: str = Query(default="mes", pattern="^(mes|semana)$"),
    procedimentos: str = Query(default="", max_length=500),
    top: int = Query(default=4, ge=1, le=6),
    db: Session = Depends(get_db),
    _=Depends(need_perm("dash_indicadores")),
):
    return procs_evolucao_impl(db, de, ate, granularidade, procedimentos, top)


def procs_evolucao_impl(
    db: Session, de: str | None, ate: str | None,
    granularidade: str, procedimentos: str, top: int,
) -> dict:
    hoje = date.today()
    d_ate = _parse_data(ate, hoje)
    prim = date(d_ate.year, d_ate.month, 1)
    m = prim.month - 5
    y = prim.year
    while m <= 0:
        m += 12
        y -= 1
    d_de = _parse_data(de, date(y, m, 1))
    exames = _exames_ativos(db)
    termos = [t.strip() for t in (procedimentos or "").split(",") if t.strip()]
    if not termos:
        prev = procs_top_impl(db, d_de.isoformat(), d_ate.isoformat(), top)
        termos = [g["procedimento"] for g in prev["itens"][:top]]
    series = termos[:top]

    def _bucket_da_data(d: date) -> str:
        return _bucket_semana(d) if granularidade == "semana" else _bucket_mes(d)

    if granularidade == "semana":
        buckets = _iter_semanas(d_de, d_ate)
    else:
        buckets = []
        for k in _iter_meses(d_de, d_ate):
            y_, m_ = map(int, k.split("-"))
            _, nd = monthrange(y_, m_)
            buckets.append((k, date(y_, m_, 1), date(y_, m_, nd)))
    contagens = {k: {s: 0 for s in series} for k, _, _ in buckets}
    for e in exames:
        if not e.data_pedido:
            continue
        k = _bucket_da_data(e.data_pedido)
        alvo = contagens.get(k)
        if alvo is None:
            continue
        for s in series:
            if _match_proc(e, s):
                alvo[s] += 1
    pontos = []
    for k, ini, fim in buckets:
        row: dict = {
            "periodo": k,
            "label": _label_semana(k, ini) if granularidade == "semana" else _label_mes(k),
            "inicio": ini.isoformat(),
            "fim": (min(fim, d_ate).isoformat() if granularidade == "semana" else fim.isoformat()),
        }
        tot = 0
        for s in series:
            n = contagens[k][s]
            row[s] = n
            tot += n
        row["total"] = tot
        pontos.append(row)
    return {
        "granularidade": granularidade, "de": d_de.isoformat(), "ate": d_ate.isoformat(),
        "series": series, "pontos": pontos,
    }


@router.get("/indicadores/resumo")
def resumo(
    de: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ate: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    db: Session = Depends(get_db),
    _=Depends(need_perm("dash_indicadores")),
):
    return resumo_impl(db, de, ate)


def resumo_impl(db: Session, de: str | None, ate: str | None) -> dict:
    hoje = date.today()
    d_ate = _parse_data(ate, hoje)
    d_de = _parse_data(de, date(d_ate.year, d_ate.month, 1))

    def _contar_exames(*filtros) -> int:
        return int(
            db.exec(
                select(func.count(ExameFila.id)).where(
                    ExameFila.ativo == True, *filtros  # noqa: E712
                )
            ).one()
            or 0
        )

    em_fila = _contar_exames(ExameFila.status.in_(("aguardando", "agendado")))
    urgentes = _contar_exames(
        ExameFila.status.in_(("aguardando", "agendado")),
        ExameFila.prioridade == "urgente",
    )
    novos = _contar_exames(
        ExameFila.data_pedido >= d_de,
        ExameFila.data_pedido <= d_ate,
    )
    agendados = _contar_exames(ExameFila.status == "agendado")
    realizados = _contar_exames(
        ExameFila.status == "realizado",
        ExameFila.data_agendada >= d_de,
        ExameFila.data_agendada <= d_ate,
    )
    conf_mes = int(
        db.exec(
            select(func.count(SolicitacaoMestre.id)).where(
                SolicitacaoMestre.data_agendada >= d_de,
                SolicitacaoMestre.data_agendada <= d_ate,
                SolicitacaoMestre.status == "agendado",
            )
        ).one()
        or 0
    )
    real_mes = int(
        db.exec(
            select(func.count(SolicitacaoMestre.id)).where(
                SolicitacaoMestre.data_agendada >= d_de,
                SolicitacaoMestre.data_agendada <= d_ate,
                SolicitacaoMestre.status == "realizado",
            )
        ).one()
        or 0
    )
    # tempo médio espera (dias) dos realizados com pedido+agendada
    esperas_rows = db.exec(
        select(ExameFila.data_pedido, ExameFila.data_agendada).where(
            ExameFila.ativo == True,  # noqa: E712
            ExameFila.status == "realizado",
            ExameFila.data_pedido.is_not(None),
            ExameFila.data_agendada >= d_de,
            ExameFila.data_agendada <= d_ate,
        )
    ).all()
    esperas = [
        (ag - ped).days
        for ped, ag in esperas_rows
        if ped and ag and (ag - ped).days >= 0
    ]
    tempo_medio = round(sum(esperas) / len(esperas), 1) if esperas else 0
    return {
        "de": d_de.isoformat(), "ate": d_ate.isoformat(),
        "em_fila": em_fila, "urgentes": urgentes,
        "novos_periodo": novos, "agendados": agendados,
        "realizados_periodo": realizados,
        "agenda_confirmados": conf_mes, "agenda_realizados": real_mes,
        "tempo_medio_espera_dias": tempo_medio,
    }


@router.get("/indicadores/filas-evolucao")
def filas_evolucao(
    de: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ate: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    granularidade: str = Query(default="mes", pattern="^(mes|semana)$"),
    tipo_fila: str = Query(default="", max_length=80),
    db: Session = Depends(get_db),
    _=Depends(need_perm("dash_indicadores")),
):
    return evolucao_impl(db, de, ate, granularidade, tipo_fila)


def evolucao_impl(db: Session, de: str | None, ate: str | None, granularidade: str, tipo_fila: str) -> dict:
    hoje = date.today()
    d_ate = _parse_data(ate, hoje)
    # default: últimos 6 meses completos
    prim = date(d_ate.year, d_ate.month, 1)
    m = prim.month - 5
    y = prim.year
    while m <= 0:
        m += 12
        y -= 1
    d_de = _parse_data(de, date(y, m, 1))
    exames = _exames_ativos(db)
    if tipo_fila:
        tf = tipo_fila.strip().lower()
        exames = [e for e in exames if tf in (_nome_tipo(e)).lower() or tf in (e.exame or "").lower()]

    if granularidade == "semana":
        buckets = _iter_semanas(d_de, d_ate)
    else:
        buckets = []
        for k in _iter_meses(d_de, d_ate):
            y_, m_ = map(int, k.split("-"))
            _, nd = monthrange(y_, m_)
            buckets.append((k, date(y_, m_, 1), date(y_, m_, nd)))
    criados = {k: 0 for k, _, _ in buckets}
    concluidos = {k: 0 for k, _, _ in buckets}
    agendados = {k: 0 for k, _, _ in buckets}
    urgentes = {k: 0 for k, _, _ in buckets}

    def _chave_bucket(d: date) -> str:
        return _bucket_semana(d) if granularidade == "semana" else _bucket_mes(d)

    for e in exames:
        if e.data_pedido:
            k = _chave_bucket(e.data_pedido)
            if k in criados:
                criados[k] += 1
                if e.prioridade == "urgente":
                    urgentes[k] += 1
        if e.data_agendada:
            k = _chave_bucket(e.data_agendada)
            if k in concluidos:
                if e.status == "realizado":
                    concluidos[k] += 1
                elif e.status == "agendado":
                    agendados[k] += 1
    pontos = []
    for k, ini, fim in buckets:
        pontos.append({
            "periodo": k,
            "label": _label_semana(k, ini) if granularidade == "semana" else _label_mes(k),
            "inicio": ini.isoformat(),
            "fim": min(fim, d_ate).isoformat() if granularidade == "semana" else fim.isoformat(),
            "total": criados[k],
            "realizados": concluidos[k],
            "agendados": agendados[k],
            "urgentes": urgentes[k],
        })
    return {
        "granularidade": granularidade, "de": d_de.isoformat(), "ate": d_ate.isoformat(),
        "tipo_fila": tipo_fila, "pontos": pontos,
    }


@router.get("/indicadores/filas-volume")
def filas_volume(
    de: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ate: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    status: str = Query(default="aguardando,agendado", max_length=60),
    db: Session = Depends(get_db),
    _=Depends(need_perm("dash_indicadores")),
):
    return volume_impl(db, de, ate, status)


def volume_impl(db: Session, de: str | None, ate: str | None, status: str) -> dict:
    hoje = date.today()
    d_ate = _parse_data(ate, hoje)
    prim = date(d_ate.year, d_ate.month, 1)
    m = prim.month - 5
    y = prim.year
    while m <= 0:
        m += 12
        y -= 1
    d_de = _parse_data(de, date(y, m, 1))
    wanted = {s.strip() for s in (status or "").split(",") if s.strip()} or {"aguardando", "agendado"}
    exames = _exames_ativos(
        db,
        ExameFila.status.in_(wanted),
        ExameFila.data_pedido >= d_de,
        ExameFila.data_pedido <= d_ate,
    )
    # fallback: sem filtro de período quando nada cai no intervalo (base legada concentrada)
    if not exames:
        exames = _exames_ativos(db, ExameFila.status.in_(wanted))
    grupos: dict[str, dict] = {}
    for e in exames:
        t = _nome_tipo(e)
        g = grupos.setdefault(t, {"tipo": t, "total": 0, "urgentes": 0, "agendados": 0, "aguardando": 0})
        g["total"] += 1
        if e.prioridade == "urgente":
            g["urgentes"] += 1
        if e.status == "agendado":
            g["agendados"] += 1
        elif e.status == "aguardando":
            g["aguardando"] += 1
    itens = sorted(grupos.values(), key=lambda g: g["total"], reverse=True)[:20]
    total = sum(g["total"] for g in itens)
    for g in itens:
        g["perc"] = round(g["total"] / total * 100, 1) if total else 0
    return {"de": d_de.isoformat(), "ate": d_ate.isoformat(), "status": sorted(wanted), "total": total, "itens": itens}


@router.get("/indicadores/agenda")
def agenda(
    de: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ate: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    laboratorio_id: int | None = None,
    db: Session = Depends(get_db),
    _=Depends(need_perm("dash_indicadores")),
):
    return agenda_impl(db, de, ate, laboratorio_id)


def agenda_impl(db: Session, de: str | None, ate: str | None, laboratorio_id: int | None) -> dict:
    hoje = date.today()
    d_de = _parse_data(de, date(hoje.year, hoje.month, 1))
    _, nd = monthrange(d_de.year, d_de.month)
    d_ate = _parse_data(ate, date(d_de.year, d_de.month, nd))
    labs = {l.id: l.nome for l in db.exec(select(Laboratorio.id, Laboratorio.nome)).all()}
    dias: dict[str, dict] = {}
    cur = d_de
    while cur <= d_ate:
        dias[cur.isoformat()] = {
            "data": cur.isoformat(), "confirmados": 0, "realizados": 0,
            "cancelados": 0, "total": 0, "itens": [],
        }
        cur += timedelta(days=1)
    filtros_mestres = [
        SolicitacaoMestre.data_agendada >= d_de,
        SolicitacaoMestre.data_agendada <= d_ate,
    ]
    if laboratorio_id:
        filtros_mestres.append(SolicitacaoMestre.laboratorio_id == laboratorio_id)
    mestres = list(
        db.exec(
            select(
                SolicitacaoMestre.id,
                SolicitacaoMestre.paciente_id,
                SolicitacaoMestre.laboratorio_id,
                SolicitacaoMestre.status,
                SolicitacaoMestre.data_agendada,
            ).where(*filtros_mestres)
        ).all()
    )
    exames = list(
        db.exec(
            select(
                ExameFila.id,
                ExameFila.paciente_id,
                ExameFila.exame,
                ExameFila.status,
                ExameFila.data_agendada,
                ExameFila.destino,
            ).where(
                ExameFila.ativo == True,  # noqa: E712
                ExameFila.data_agendada >= d_de,
                ExameFila.data_agendada <= d_ate,
                ExameFila.status.in_(("agendado", "realizado")),
            )
        ).all()
    )
    pac_ids = {m.paciente_id for m in mestres} | {e.paciente_id for e in exames}
    pacs = (
        {
            p.id: p.nome
            for p in db.exec(select(Paciente.id, Paciente.nome).where(Paciente.id.in_(pac_ids))).all()
        }
        if pac_ids
        else {}
    )
    for m in mestres:
        if not m.data_agendada:
            continue
        k = m.data_agendada.isoformat()
        d = dias.get(k)
        if not d:
            continue
        d["total"] += 1
        if m.status == "agendado":
            d["confirmados"] += 1
        elif m.status == "realizado":
            d["realizados"] += 1
        elif m.status == "cancelado":
            d["cancelados"] += 1
        if len(d["itens"]) < 30:
            d["itens"].append({
                "origem": "lab", "id": m.id,
                "titulo": pacs.get(m.paciente_id) or f"Pedido #{m.id}",
                "status": m.status,
                "local": labs.get(m.laboratorio_id, ""),
            })
    for e in exames:
        if not e.data_agendada:
            continue
        k = e.data_agendada.isoformat()
        d = dias.get(k)
        if not d:
            continue
        d["total"] += 1
        if e.status == "agendado":
            d["confirmados"] += 1
        else:
            d["realizados"] += 1
        if len(d["itens"]) < 30:
            d["itens"].append({
                "origem": "tfd", "id": e.id,
                "titulo": f"{pacs.get(e.paciente_id) or '?'} · {(e.exame or '')[:40]}",
                "status": e.status,
                "local": e.destino or "",
            })
    lista = [dias[k] for k in sorted(dias)]
    return {
        "de": d_de.isoformat(), "ate": d_ate.isoformat(),
        "laboratorios": [{"id": i, "nome": n} for i, n in sorted(labs.items(), key=lambda x: x[1])],
        "dias": lista,
        "tot_confirmados": sum(d["confirmados"] for d in lista),
        "tot_realizados": sum(d["realizados"] for d in lista),
        "tot_cancelados": sum(d["cancelados"] for d in lista),
    }
