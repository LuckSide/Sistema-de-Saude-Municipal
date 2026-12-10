"""Serviço de versionamento mensal da Tabela SIGTAP por competência (AAAA-MM).

Garante que atualizações futuras da tabela SIGTAP (ex.: competência 2026-12)
não alterem os valores de referência usados em apurações, recálculos ou
relatórios de competências anteriores (ex.: competência 2026-11).
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Mapping, Optional

from sqlmodel import Session, select

from app.models.lab_exames import SigtapProcedimento, SigtapProcedimentoCompetencia


_CENTAVO = Decimal("0.01")


def _money(valor) -> float:
    """Arredonda dinheiro em 2 casas com HALF_UP (nunca banker's rounding)."""
    try:
        return float(Decimal(str(valor if valor is not None else 0)).quantize(
            _CENTAVO, rounding=ROUND_HALF_UP
        ))
    except (InvalidOperation, ValueError, TypeError):
        return 0.0


def normalizar_competencia_sigtap(competencia: Optional[str]) -> str:
    """Normaliza competência para o formato 'AAAA-MM'. Retorna '' se inválida."""
    raw = (competencia or "").strip()
    if not raw:
        return ""
    digs = re.sub(r"\D", "", raw)
    if len(digs) >= 6:
        return f"{digs[:4]}-{digs[4:6]}"
    if re.match(r"^\d{4}-\d{2}$", raw):
        return raw
    return ""


def registrar_competencia_sigtap(
    db: Session,
    competencia: str,
    pend_proc: Mapping[str, Mapping],
    existentes: Mapping[str, SigtapProcedimento],
) -> None:
    """Snapshot dos valores anteriores (se ainda não versionados) e gravação da competência importada.

    Chame antes ou durante a gravação de `SigtapProcedimento` na carga SIGTAP/SIA.
    """
    comp_nova = normalizar_competencia_sigtap(competencia)
    if not comp_nova or not pend_proc:
        return

    codigos = list(pend_proc.keys())
    # Busca registros já existentes em sigtap_procedimentos_competencia para evitar duplicatas
    comps_alvo = {comp_nova}
    for obj in existentes.values():
        c_prev = normalizar_competencia_sigtap(getattr(obj, "competencia", ""))
        if c_prev and c_prev != comp_nova:
            comps_alvo.add(c_prev)

    hist_rows = db.exec(
        select(SigtapProcedimentoCompetencia).where(
            SigtapProcedimentoCompetencia.competencia.in_(list(comps_alvo)),
            SigtapProcedimentoCompetencia.codigo.in_(codigos),
        )
    ).all() if len(codigos) <= 2000 else db.exec(
        select(SigtapProcedimentoCompetencia).where(
            SigtapProcedimentoCompetencia.competencia.in_(list(comps_alvo)),
        )
    ).all()

    hist_map: dict[tuple[str, str], SigtapProcedimentoCompetencia] = {
        (r.codigo, r.competencia): r for r in hist_rows
    }

    for cod, dados in pend_proc.items():
        obj = existentes.get(cod)
        if obj:
            comp_prev = normalizar_competencia_sigtap(getattr(obj, "competencia", ""))
            if comp_prev and comp_prev != comp_nova and (cod, comp_prev) not in hist_map:
                snap = SigtapProcedimentoCompetencia(
                    codigo=cod,
                    competencia=comp_prev,
                    valor_sa=round(float(obj.valor_sa or 0.0), 2),
                    valor_sp=round(float(obj.valor_sp or 0.0), 2),
                    valor_sh=round(float(obj.valor_sh or 0.0), 2),
                )
                db.add(snap)
                hist_map[(cod, comp_prev)] = snap

        v_sa = round(float(dados.get("valor_sa", 0.0) or 0.0), 2)
        v_sp = round(float(dados.get("valor_sp", 0.0) or 0.0), 2)
        v_sh = round(float(dados.get("valor_sh", 0.0) or 0.0), 2)
        existente_hist = hist_map.get((cod, comp_nova))
        if existente_hist:
            existente_hist.valor_sa = v_sa
            existente_hist.valor_sp = v_sp
            existente_hist.valor_sh = v_sh
            db.add(existente_hist)
        else:
            novo_hist = SigtapProcedimentoCompetencia(
                codigo=cod,
                competencia=comp_nova,
                valor_sa=v_sa,
                valor_sp=v_sp,
                valor_sh=v_sh,
            )
            db.add(novo_hist)
            hist_map[(cod, comp_nova)] = novo_hist


def deve_atualizar_mestre_sigtap(comp_atual_obj: Optional[str], comp_nova: Optional[str]) -> bool:
    """Retorna True se a carga importada deve atualizar a tabela mestre `sigtap_procedimentos`.

    Evita que a importação retroativa de uma competência antiga (ex.: 2026-10)
    sobrescreva os valores vigentes de uma competência mais recente já carregada (ex.: 2026-12).
    """
    c_nova = normalizar_competencia_sigtap(comp_nova)
    c_atual = normalizar_competencia_sigtap(comp_atual_obj)
    if not c_atual or not c_nova:
        return True
    return c_nova >= c_atual


def carregar_mapa_sigtap_competencia(
    db: Session,
    competencia: Optional[str],
) -> dict[str, tuple[float, float, float]]:
    """Carrega o mapa `{codigo: (valor_sa, valor_sp, valor_sh)}` vigente até `competencia`.

    Se existir carga da própria `competencia`, usa ela; caso contrário, usa a carga
    histórica mais recente anterior (`<= competencia`), nunca uma competência futura.
    """
    comp_norm = normalizar_competencia_sigtap(competencia)
    if not comp_norm:
        return {}

    rows = db.exec(
        select(SigtapProcedimentoCompetencia)
        .where(SigtapProcedimentoCompetencia.competencia <= comp_norm)
        .order_by(SigtapProcedimentoCompetencia.competencia.asc())
    ).all()

    mapa: dict[str, tuple[float, float, float]] = {}
    for r in rows:
        mapa[r.codigo] = (
            _money(r.valor_sa),
            _money(r.valor_sp),
            _money(r.valor_sh),
        )
    return mapa


def resolver_valor_sigtap_competencia(
    db: Session,
    proc: Optional[SigtapProcedimento],
    competencia: Optional[str],
    mapa_comp: Optional[Mapping[str, tuple[float, float, float]]] = None,
) -> tuple[float, float, float]:
    """Retorna `(valor_sa, valor_sp, valor_sh)` de `proc` na competência informada.

    Ordem de resolução:
    1. `mapa_comp` (se fornecido) ou `SigtapProcedimentoCompetencia` mais recente `<= competencia`.
    2. Valores atuais de `proc` (`SigtapProcedimento`).
    """
    if not proc:
        return 0.0, 0.0, 0.0

    cod = (proc.codigo or "").strip()
    comp_norm = normalizar_competencia_sigtap(competencia)

    if comp_norm and cod:
        if mapa_comp is not None:
            if cod in mapa_comp:
                return mapa_comp[cod]
        else:
            row = db.exec(
                select(SigtapProcedimentoCompetencia)
                .where(
                    SigtapProcedimentoCompetencia.codigo == cod,
                    SigtapProcedimentoCompetencia.competencia <= comp_norm,
                )
                .order_by(SigtapProcedimentoCompetencia.competencia.desc())
            ).first()
            if row:
                return (
                    _money(row.valor_sa),
                    _money(row.valor_sp),
                    _money(row.valor_sh),
                )

    return (
        _money(getattr(proc, "valor_sa", 0.0)),
        _money(getattr(proc, "valor_sp", 0.0)),
        _money(getattr(proc, "valor_sh", 0.0)),
    )
