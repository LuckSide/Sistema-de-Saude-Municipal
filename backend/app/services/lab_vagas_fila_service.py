"""Vagas diárias por laboratório + tipo de fila de exame de sangue.

Módulo aditivo ao motor de vagas existente (``VagaLab``). Quando há uma linha
em ``LabVagaFila`` para ``laboratorio_id + data + tipo_fila_id``, ela é a fonte
de verdade da capacidade daquela fila no dia. Sem linha, o comportamento legado
(cota única de fila em ``VagaLab``) é preservado.

Todas as operações de escrita são transacionais: o chamador controla o commit e
as leituras usam ``with_for_update()`` quando o banco suporta.
"""

from __future__ import annotations

import re
from calendar import monthrange
from datetime import date, datetime
from typing import Any, Iterable

from fastapi import HTTPException
from sqlalchemy import text
from sqlmodel import Session, func, or_, select

from app.core.datas import hoje_local
from app.models.lab_fase6 import (
    FilaPsf,
    LabFeriadoBloqueio,
    Laboratorio,
    LabVagaFila,
    SolicitacaoMestre,
    VagaLab,
)
from app.models.tfd import TipoFila

NOMES_DIAS = (
    "Segunda-feira",
    "Terça-feira",
    "Quarta-feira",
    "Quinta-feira",
    "Sexta-feira",
    "Sábado",
    "Domingo",
)
STATUS_OCUPAM_VAGA = ("agendado", "coletado", "realizado", "recepcionado")


def normalizar_dias_funcionamento(valor: str | None) -> str:
    """Normaliza ``"0,1,2"`` para uma lista ordenada e sem duplicatas.

    Vazio/inválido cai no padrão histórico seg-sex (0..4). Domingo = 0 no
    padrão ISO usado por ``date.weekday()`` (0=segunda ... 6=domingo).
    """
    if not valor:
        return "0,1,2,3,4"
    dias: set[int] = set()
    for pedaco in re.split(r"[,\s;]+", str(valor).strip()):
        if not pedaco:
            continue
        try:
            dia = int(pedaco)
        except (TypeError, ValueError):
            continue
        if 0 <= dia <= 6:
            dias.add(dia)
    if not dias:
        return "0,1,2,3,4"
    return ",".join(str(d) for d in sorted(dias))


def dias_funcionamento_laboratorio(lab: Laboratorio | None) -> set[int]:
    if lab is None:
        return {1, 2, 3, 4, 5}
    raw = getattr(lab, "dias_funcionamento_semana", None) or "0,1,2,3,4"
    return {int(p) for p in normalizar_dias_funcionamento(raw).split(",") if p != ""}


def laboratorio_funciona_no_dia(lab: Laboratorio | None, dia: date) -> bool:
    return dia.weekday() in dias_funcionamento_laboratorio(lab)


def feriados_do_mes(
    db: Session,
    de: date,
    ate: date,
    laboratorio_id: int | None = None,
) -> dict[str, list[LabFeriadoBloqueio]]:
    filtros = [LabFeriadoBloqueio.data >= de, LabFeriadoBloqueio.data <= ate]
    if laboratorio_id is not None:
        filtros.append(
            or_(
                LabFeriadoBloqueio.laboratorio_id == None,  # noqa: E711
                LabFeriadoBloqueio.laboratorio_id == laboratorio_id,
            )
        )
    rows = db.exec(select(LabFeriadoBloqueio).where(*filtros)).all()
    mapa: dict[str, list[LabFeriadoBloqueio]] = {}
    for f in rows:
        mapa.setdefault(f.data.isoformat(), []).append(f)
    return mapa


def _info_feriado(lista: list[LabFeriadoBloqueio] | None) -> dict[str, Any]:
    if not lista:
        return {
            "feriado": False,
            "feriado_bloqueante": False,
            "feriado_descricao": "",
            "feriado_id": None,
        }
    bloqueantes = [f for f in lista if f.bloquear_agendamento]
    ref = (bloqueantes or lista)[0]
    return {
        "feriado": True,
        "feriado_bloqueante": bool(bloqueantes),
        "feriado_descricao": "; ".join(
            (f.descricao or "Feriado/Bloqueio") for f in lista
        ),
        "feriado_id": ref.id,
    }


def avaliar_dia(
    db: Session,
    laboratorio: Laboratorio | None,
    dia: date,
    *,
    feriados_por_dia: dict[str, list[LabFeriadoBloqueio]] | None = None,
) -> dict[str, Any]:
    """Classifica um dia como válido/inválido para coleta.

    Regras (todas bloqueantes): dia passado, sábado/domingo, feriado/bloqueio
    cadastrado com ``bloquear_agendamento`` e dia fora do funcionamento do
    laboratório. Feriado sem bloqueio apenas informa o nome no calendário.
    """
    info = _info_feriado((feriados_por_dia or {}).get(dia.isoformat()))
    fim_semana = dia.weekday() >= 5
    passado = dia < hoje_local()
    funciona = laboratorio_funciona_no_dia(laboratorio, dia)

    motivos: list[str] = []
    if passado:
        motivos.append("Dia passado: a cota está encerrada.")
    if fim_semana:
        motivos.append("Fim de semana: o laboratório não realiza coleta.")
    if info["feriado_bloqueante"]:
        motivos.append(f"Feriado/bloqueio: {info['feriado_descricao']}.")
    if not funciona:
        motivos.append("O laboratório não funciona neste dia da semana.")

    return {
        "dia_semana": NOMES_DIAS[dia.weekday()],
        "dia_semana_num": dia.weekday(),
        "fim_semana": fim_semana,
        "passado": passado,
        "laboratorio_funciona": funciona,
        "valido": not motivos,
        "motivo_bloqueio": " ".join(motivos).strip(),
        **info,
    }


def contar_agendados_fila(
    db: Session, laboratorio_id: int, dia: date, tipo_fila_id: int
) -> int:
    if not tipo_fila_id:
        return 0
    total = db.exec(
        select(func.count(SolicitacaoMestre.id))
        .join(FilaPsf, FilaPsf.id == SolicitacaoMestre.origem_fila_id)
        .where(
            SolicitacaoMestre.laboratorio_id == laboratorio_id,
            SolicitacaoMestre.data_agendada == dia,
            SolicitacaoMestre.status.in_(STATUS_OCUPAM_VAGA),
            FilaPsf.fila_id == tipo_fila_id,
        )
    ).one()
    return int(total or 0)


def obter_vaga_fila(
    db: Session, laboratorio_id: int, dia: date, tipo_fila_id: int, *, lock: bool = False
) -> LabVagaFila | None:
    stmt = select(LabVagaFila).where(
        LabVagaFila.laboratorio_id == laboratorio_id,
        LabVagaFila.data == dia,
        LabVagaFila.tipo_fila_id == tipo_fila_id,
    )
    if lock:
        stmt = stmt.with_for_update()
    return db.exec(stmt).first()


def capacidade_fila_dia(
    db: Session, laboratorio_id: int, dia: date, tipo_fila_id: int
) -> dict[str, Any]:
    """Capacidade efetiva da fila no dia, com fallback para a cota legada.

    ``configurada=False`` indica que ainda não existe cota própria da fila e o
    número exibido vem da cota única de fila em ``VagaLab`` (se houver).
    """
    row = obter_vaga_fila(db, laboratorio_id, dia, tipo_fila_id)
    agendados = contar_agendados_fila(db, laboratorio_id, dia, tipo_fila_id)
    if row is not None:
        ocupadas = max(int(row.vagas_ocupadas or 0), agendados)
        totais = max(int(row.vagas_totais or 0), ocupadas)
        return {
            "configurada": True,
            "vaga_fila_id": row.id,
            "vagas_totais": totais,
            "vagas_ocupadas": ocupadas,
            "vagas_disponiveis": max(0, totais - ocupadas),
        }

    legado = db.exec(
        select(VagaLab).where(
            VagaLab.laboratorio_id == laboratorio_id,
            VagaLab.data == dia,
        )
    ).first()
    if legado is None:
        return {
            "configurada": False,
            "vaga_fila_id": None,
            "vagas_totais": 0,
            "vagas_ocupadas": 0,
            "vagas_disponiveis": 0,
        }
    if (legado.vagas_diretas_totais or 0) + (legado.vagas_fila_totais or 0) > 0:
        totais = int(legado.vagas_fila_totais or 0)
        ocupadas = max(int(legado.vagas_fila_ocupadas or 0), agendados)
    else:
        totais = int(legado.vagas_totais or 0)
        ocupadas = max(int(legado.vagas_ocupadas or 0), agendados)
    return {
        "configurada": False,
        "vaga_fila_id": None,
        "vagas_totais": max(totais, ocupadas),
        "vagas_ocupadas": ocupadas,
        "vagas_disponiveis": max(0, totais - ocupadas),
    }


def calendario_fila(
    db: Session,
    mes: str,
    laboratorio_id: int | None,
    tipo_fila_id: int | None,
) -> dict[str, Any]:
    """Monta o calendário diário do mês para o laboratório + tipo de fila."""
    try:
        ano, mes_num = (int(p) for p in str(mes).split("-")[:2])
    except Exception:
        raise HTTPException(400, "Mês inválido. Use o formato AAAA-MM.")
    if not (1 <= mes_num <= 12):
        raise HTTPException(400, "Mês inválido. Use o formato AAAA-MM.")

    laboratorio = db.get(Laboratorio, laboratorio_id) if laboratorio_id else None
    tipo = db.get(TipoFila, tipo_fila_id) if tipo_fila_id else None
    if laboratorio_id and laboratorio is None:
        raise HTTPException(404, "Laboratório não encontrado.")
    if tipo_fila_id and tipo is None:
        raise HTTPException(404, "Tipo de fila não encontrado.")

    _, ndias = monthrange(ano, mes_num)
    de = date(ano, mes_num, 1)
    ate = date(ano, mes_num, ndias)
    feriados = feriados_do_mes(db, de, ate, laboratorio_id)

    rows = db.exec(
        select(LabVagaFila).where(
            LabVagaFila.data >= de,
            LabVagaFila.data <= ate,
            LabVagaFila.tipo_fila_id == tipo_fila_id if tipo_fila_id else False,
            LabVagaFila.laboratorio_id == laboratorio_id if laboratorio_id else False,
        )
    ).all()
    por_dia = {r.data.isoformat(): r for r in rows}

    dias: list[dict[str, Any]] = []
    for numero in range(1, ndias + 1):
        dia = date(ano, mes_num, numero)
        avaliacao = avaliar_dia(
            db,
            laboratorio,
            dia,
            feriados_por_dia=feriados,
        )
        if laboratorio_id and tipo_fila_id:
            cap = capacidade_fila_dia(db, laboratorio_id, dia, tipo_fila_id)
            row = por_dia.get(dia.isoformat())
            cap["vaga_fila_id"] = row.id if row is not None else cap["vaga_fila_id"]
            cap["tem_agendamentos"] = cap["vagas_ocupadas"] > 0
        else:
            cap = {
                "vagas_totais": 0,
                "vagas_ocupadas": 0,
                "vagas_disponiveis": 0,
                "vaga_fila_id": None,
                "tem_agendamentos": False,
            }
        dias.append(
            {
                "data": dia,
                "agendados": cap["vagas_ocupadas"],
                "vagas_padrao_dia": getattr(tipo, "vagas_padrao_dia", None),
                **avaliacao,
                **cap,
            }
        )

    return {
        "mes": f"{ano}-{mes_num:02d}",
        "laboratorio_id": laboratorio_id,
        "laboratorio_nome": laboratorio.nome if laboratorio else "",
        "tipo_fila_id": tipo_fila_id,
        "tipo_fila_nome": tipo.nome if tipo else "",
        "vagas_padrao_dia": getattr(tipo, "vagas_padrao_dia", None),
        "dias": dias,
        "total_liberadas": sum(d["vagas_totais"] for d in dias),
        "total_ocupadas": sum(d["vagas_ocupadas"] for d in dias),
        "total_disponiveis": sum(d["vagas_disponiveis"] for d in dias),
    }


def validar_tipo_fila_exame(db: Session, tipo_fila_id: int) -> TipoFila:
    tipo = db.get(TipoFila, tipo_fila_id)
    if tipo is None:
        raise HTTPException(404, "Tipo de fila não encontrado.")
    if str(getattr(tipo, "tipo_fila", "") or "").upper() != "EXAME_LABORATORIAL":
        raise HTTPException(
            400,
            "A liberação de vagas por data é exclusiva de tipos de fila de "
            "exame de sangue (categoria Exame Laboratorial).",
        )
    if not getattr(tipo, "ativo", True):
        raise HTTPException(400, "O tipo de fila está inativo.")
    return tipo


def liberar_vagas_fila(
    db: Session,
    *,
    laboratorio_id: int,
    tipo_fila_id: int,
    dias: Iterable[dict[str, Any]],
    complementar: bool = False,
    usuario: str = "",
) -> dict[str, Any]:
    """Cria/atualiza cotas diárias da fila em uma única transação.

    Não faz commit: o endpoint controla a transação atômica. Bloqueia datas
    passadas, fins de semana, feriados cadastrados e dias sem funcionamento do
    laboratório.
    """
    laboratorio = db.get(Laboratorio, laboratorio_id)
    if laboratorio is None:
        raise HTTPException(404, "Laboratório não encontrado.")
    if not laboratorio.ativo:
        raise HTTPException(400, "Laboratório inativo — reative antes de liberar vagas.")
    tipo = validar_tipo_fila_exame(db, tipo_fila_id)

    itens = list(dias)
    if not itens:
        raise HTTPException(400, "Informe ao menos um dia para liberar vagas.")

    datas = sorted({item["data"] if isinstance(item["data"], date) else date.fromisoformat(str(item["data"])) for item in itens})
    feriados = feriados_do_mes(db, datas[0], datas[-1], laboratorio_id)

    existentes = db.exec(
        select(LabVagaFila)
        .where(
            LabVagaFila.laboratorio_id == laboratorio_id,
            LabVagaFila.tipo_fila_id == tipo_fila_id,
            LabVagaFila.data.in_(datas),
        )
        .with_for_update()
    ).all()
    por_data = {v.data: v for v in existentes}

    resultado_dias: list[dict[str, Any]] = []
    total_liberadas = total_atualizadas = total_ignoradas = 0
    for item in itens:
        dia = item["data"] if isinstance(item["data"], date) else date.fromisoformat(str(item["data"]))
        quantidade = max(0, int(item.get("vagas") or 0))
        avaliacao = avaliar_dia(db, laboratorio, dia, feriados_por_dia=feriados)
        if not avaliacao["valido"]:
            resultado_dias.append(
                {
                    "data": dia,
                    "vagas_totais": 0,
                    "vagas_ocupadas": 0,
                    "vagas_disponiveis": 0,
                    "criado": False,
                    "atualizado": False,
                    "ignorado": True,
                    "motivo": avaliacao["motivo_bloqueio"],
                }
            )
            total_ignoradas += 1
            continue

        vaga = por_data.get(dia)
        if vaga is None:
            vaga = LabVagaFila(
                laboratorio_id=laboratorio_id,
                tipo_fila_id=tipo_fila_id,
                tipo_fila_nome=tipo.nome,
                data=dia,
                vagas_totais=quantidade,
                vagas_ocupadas=0,
                criado_por=usuario,
            )
            db.add(vaga)
            db.flush()
            por_data[dia] = vaga
            total_liberadas += 1
            criado, atualizado = True, False
        else:
            ocupadas = max(
                int(vaga.vagas_ocupadas or 0),
                contar_agendados_fila(db, laboratorio_id, dia, tipo_fila_id),
            )
            novo_total = (
                int(vaga.vagas_totais or 0) + quantidade
                if complementar
                else quantidade
            )
            if novo_total < ocupadas:
                resultado_dias.append(
                    {
                        "data": dia,
                        "vagas_totais": int(vaga.vagas_totais or 0),
                        "vagas_ocupadas": ocupadas,
                        "vagas_disponiveis": max(0, int(vaga.vagas_totais or 0) - ocupadas),
                        "criado": False,
                        "atualizado": False,
                        "ignorado": True,
                        "motivo": (
                            f"Não é possível reduzir para {quantidade}: há "
                            f"{ocupadas} vaga(s) já ocupada(s) neste dia."
                        ),
                    }
                )
                total_ignoradas += 1
                continue
            if int(vaga.vagas_totais or 0) != novo_total:
                vaga.vagas_totais = novo_total
                vaga.vagas_ocupadas = ocupadas
                vaga.tipo_fila_nome = tipo.nome
                vaga.updated_at = datetime.utcnow()
                db.add(vaga)
                total_atualizadas += 1
                criado, atualizado = False, True
            else:
                criado, atualizado = False, False

        ocupadas = max(
            int(vaga.vagas_ocupadas or 0),
            contar_agendados_fila(db, laboratorio_id, dia, tipo_fila_id),
        )
        vaga.vagas_ocupadas = ocupadas
        db.add(vaga)
        resultado_dias.append(
            {
                "data": dia,
                "vagas_totais": int(vaga.vagas_totais or 0),
                "vagas_ocupadas": ocupadas,
                "vagas_disponiveis": max(0, int(vaga.vagas_totais or 0) - ocupadas),
                "criado": criado,
                "atualizado": atualizado,
                "ignorado": False,
                "motivo": "",
            }
        )

    return {
        "laboratorio_id": laboratorio_id,
        "laboratorio_nome": laboratorio.nome,
        "tipo_fila_id": tipo_fila_id,
        "tipo_fila_nome": tipo.nome,
        "dias": resultado_dias,
        "total_liberadas": total_liberadas,
        "total_atualizadas": total_atualizadas,
        "total_ignoradas": total_ignoradas,
    }


def remover_vagas_fila(
    db: Session, laboratorio_id: int, tipo_fila_id: int, datas: Iterable[date]
) -> dict[str, int]:
    """Remove cotas diárias ainda sem ocupação; devolve o resumo da operação."""
    datas = list(datas)
    if not datas:
        return {"removidas": 0, "preservadas": 0}
    rows = db.exec(
        select(LabVagaFila)
        .where(
            LabVagaFila.laboratorio_id == laboratorio_id,
            LabVagaFila.tipo_fila_id == tipo_fila_id,
            LabVagaFila.data.in_(datas),
        )
        .with_for_update()
    ).all()
    removidas = preservadas = 0
    for row in rows:
        ocupadas = max(
            int(row.vagas_ocupadas or 0),
            contar_agendados_fila(db, laboratorio_id, row.data, tipo_fila_id),
        )
        if ocupadas > 0:
            row.vagas_totais = ocupadas
            row.vagas_ocupadas = ocupadas
            db.add(row)
            preservadas += 1
        else:
            db.delete(row)
            removidas += 1
    return {"removidas": removidas, "preservadas": preservadas}


def ocupar_vaga_fila(
    db: Session,
    laboratorio_id: int,
    dia: date,
    tipo_fila_id: int | None,
    quantidade: int = 1,
) -> bool:
    """Abate vagas na cota da fila, se ela existir.

    Retorna ``False`` quando não há cota própria da fila no dia (o chamador
    segue com a cota legada de ``VagaLab``). Levanta 400 quando a cota existe e
    não comporta a quantidade solicitada.
    """
    if not tipo_fila_id:
        return False
    row = obter_vaga_fila(db, laboratorio_id, dia, tipo_fila_id, lock=True)
    if row is None:
        return False
    quantidade = max(1, int(quantidade or 1))
    res = db.exec(
        text(
            "UPDATE lab_vagas_fila SET vagas_ocupadas = vagas_ocupadas + :qtd, "
            "updated_at = :agora "
            "WHERE id = :vid AND vagas_ocupadas + :qtd <= vagas_totais"
        ).bindparams(vid=row.id, qtd=quantidade, agora=datetime.utcnow())
    )
    rowcount = getattr(res, "rowcount", 1)
    if rowcount == 0:
        raise HTTPException(
            400,
            f"Sem vaga livre da fila em {dia.strftime('%d/%m/%Y')} para este laboratório.",
        )
    db.refresh(row)
    return True


def liberar_vaga_fila_legado_espelho(
    db: Session,
    laboratorio_id: int,
    dia: date,
    tipo_fila_id: int | None,
    quantidade: int = 1,
) -> None:
    """Mantém a cota agregada de ``VagaLab`` coerente com a cota por fila.

    A cota por fila é a fonte de verdade; este espelho preserva o total de fila
    usado por telas/relatórios antigos, sem permitir estouro.
    """
    if quantidade <= 0:
        return
    vaga = db.exec(
        select(VagaLab)
        .where(VagaLab.laboratorio_id == laboratorio_id, VagaLab.data == dia)
        .with_for_update()
    ).first()
    if vaga is None:
        return
    if (vaga.vagas_diretas_totais or 0) + (vaga.vagas_fila_totais or 0) > 0:
        vaga.vagas_fila_totais = int(vaga.vagas_fila_totais or 0) + int(quantidade)
        vaga.vagas_totais = int(vaga.vagas_diretas_totais or 0) + int(
            vaga.vagas_fila_totais or 0
        )
    else:
        vaga.vagas_totais = int(vaga.vagas_totais or 0) + int(quantidade)
    db.add(vaga)
