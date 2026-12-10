"""Regras da agenda do profissional: grade semanal, feriados e disponibilidade.

O módulo é aditivo ao fluxo existente: reaproveita o molde semanal
(``AgendaProfissional``) e o calendário de feriados nacionais globais
(``LabFeriadoBloqueio`` com ``laboratorio_id`` nulo).
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlmodel import Session, select

from app.models.agenda_profissional import AgendaProfissional
from app.models.lab_fase6 import LabFeriadoBloqueio


def _hhmm_min(valor: str) -> int:
    horas, minutos = (valor or "00:00").split(":")
    return int(horas) * 60 + int(minutos)


def _min_to_hhmm(total: int) -> str:
    return f"{total // 60:02d}:{total % 60:02d}"


def slots_na_faixa(
    hora_inicio: str,
    hora_fim: str,
    duracao_minutos: int,
    vagas_por_dia: int | None = None,
) -> list[str]:
    """Gera os horários (HH:MM) de uma faixa de atendimento.

    Quando ``vagas_por_dia`` é informado (> 0), distribui exatamente essa
    quantidade de horários na faixa. Caso contrário, mantém o comportamento
    legado de avançar por ``max(5, duracao_minutos)`` até o fim da faixa.
    """
    inicio = _hhmm_min(hora_inicio)
    fim = _hhmm_min(hora_fim)
    if fim <= inicio:
        return []

    vagas = int(vagas_por_dia or 0)
    if vagas > 0:
        passo = max(5, (fim - inicio) // vagas)
        slots: list[str] = []
        slot = inicio
        while slot < fim and len(slots) < vagas:
            slots.append(_min_to_hhmm(slot))
            slot += passo
        return slots

    passo = max(5, int(duracao_minutos or 30))
    slots = []
    slot = inicio
    while slot < fim:
        slots.append(_min_to_hhmm(slot))
        slot += passo
    return slots


def datas_feriado(db: Session, data_de: date, data_ate: date) -> set[date]:
    """Retorna as datas de feriado global que bloqueiam agendamento."""
    if data_ate < data_de:
        return set()
    linhas = db.exec(
        select(LabFeriadoBloqueio.data).where(
            LabFeriadoBloqueio.data >= data_de,
            LabFeriadoBloqueio.data <= data_ate,
            LabFeriadoBloqueio.bloquear_agendamento == True,  # noqa: E712
            LabFeriadoBloqueio.laboratorio_id == None,  # noqa: E711
        )
    ).all()
    return {d for d in linhas if d is not None}


def _datas_no_intervalo(data_inicio: date, data_fim: date) -> list[date]:
    total = (data_fim - data_inicio).days
    return [data_inicio + timedelta(days=offset) for offset in range(total + 1)]


def gerar_grade_semanal(
    db: Session,
    *,
    medico_id: int,
    unidade_saude_id: int,
    dias_semana: list[int],
    hora_inicio: str,
    hora_fim: str,
    duracao_minutos: int,
    vagas_por_dia: int | None,
    procedimento_id: int | None,
    cbo_codigo: str,
    observacoes: str,
    data_inicio: date,
    data_fim: date,
    criado_por: str = "",
) -> dict:
    """Cria/atualiza, sem duplicar, uma linha de agenda por dia da semana.

    A operação não comita: o endpoint chamador controla a transação. Retorna os
    contadores do resumo e a lista de linhas afetadas em ``agendas``.
    """
    if data_fim < data_inicio:
        raise ValueError("A data final deve ser maior ou igual à data inicial.")
    if (data_fim - data_inicio).days + 1 > 366:
        raise ValueError("O período da grade semanal não pode exceder 366 dias.")
    if _hhmm_min(hora_fim) <= _hhmm_min(hora_inicio):
        raise ValueError("Horário final deve ser maior que o horário inicial.")
    if vagas_por_dia and int(vagas_por_dia) * 5 > (_hhmm_min(hora_fim) - _hhmm_min(hora_inicio)):
        raise ValueError(
            "A quantidade de vagas por dia excede a capacidade da faixa "
            "(é necessário ao menos 5 minutos por atendimento)."
        )

    dias = sorted({int(d) for d in dias_semana})
    if not dias or any(d < 0 or d > 6 for d in dias):
        raise ValueError("Informe ao menos um dia da semana entre 0 (segunda) e 6 (domingo).")

    slots = slots_na_faixa(hora_inicio, hora_fim, duracao_minutos, vagas_por_dia)
    vagas_por_semana = len(slots) * len(dias)

    feriados = datas_feriado(db, data_inicio, data_fim)
    datas_ignoradas_feriado = sorted(
        d.isoformat() for d in feriados if d.weekday() in dias
    )

    vagas_no_periodo = 0
    for dia in _datas_no_intervalo(data_inicio, data_fim):
        if dia.weekday() in dias and dia not in feriados:
            vagas_no_periodo += len(slots)

    criados = 0
    atualizados = 0
    agendas: list[AgendaProfissional] = []
    for dia_semana in dias:
        existente = db.exec(
            select(AgendaProfissional)
            .where(
                AgendaProfissional.medico_id == medico_id,
                AgendaProfissional.unidade_saude_id == unidade_saude_id,
                AgendaProfissional.dia_semana == dia_semana,
                AgendaProfissional.hora_inicio == hora_inicio,
                AgendaProfissional.hora_fim == hora_fim,
            )
            .order_by(AgendaProfissional.ativo.desc(), AgendaProfissional.id)
            .with_for_update()
        ).first()

        if existente:
            existente.duracao_minutos = duracao_minutos
            existente.vagas_por_dia = vagas_por_dia
            existente.procedimento_id = procedimento_id
            existente.cbo_codigo = cbo_codigo
            existente.observacoes = observacoes
            existente.ativo = True
            db.add(existente)
            agendas.append(existente)
            atualizados += 1
            continue

        nova = AgendaProfissional(
            medico_id=medico_id,
            unidade_saude_id=unidade_saude_id,
            dia_semana=dia_semana,
            hora_inicio=hora_inicio,
            hora_fim=hora_fim,
            duracao_minutos=duracao_minutos,
            vagas_por_dia=vagas_por_dia,
            procedimento_id=procedimento_id,
            cbo_codigo=cbo_codigo,
            observacoes=observacoes,
            ativo=True,
            criado_por=criado_por,
        )
        db.add(nova)
        agendas.append(nova)
        criados += 1

    db.flush()

    return {
        "criados": criados,
        "atualizados": atualizados,
        "dias_configurados": len(dias),
        "vagas_por_semana": vagas_por_semana,
        "vagas_no_periodo": vagas_no_periodo,
        "datas_ignoradas_feriado": datas_ignoradas_feriado,
        "agendas": agendas,
    }
