"""Unificação de procedimentos do catálogo (tfd_procedimentos).

Move os pedidos da fila (em andamento e histórico) do procedimento de origem
para o procedimento de destino, reunindo todos na mesma fila, atualiza as
referências de regras dos tipos de fila e exclui o procedimento de origem.
"""

from fastapi import HTTPException
from sqlalchemy import or_
from sqlmodel import Session, select

from app.models.tfd import ExameFila, ProcedimentoCatalogo, TipoFila
from app.services.busca import ilike_sem_acento
from app.services.relatorio_procedimentos_dia import (
    limpar_nome_procedimento,
    normalizar_procedimento,
)
from app.services.sigtap_hierarquia import parse_cbos_lista


def _resolver_fila(
    db: Session,
    fila_id: int | None,
    tipo_fila: str | None,
) -> tuple[int | None, str]:
    nome = (tipo_fila or "").strip()
    tf = db.get(TipoFila, fila_id) if fila_id else None
    if tf:
        return tf.id, (tf.nome or nome)
    if not nome:
        return fila_id, nome
    alvo = normalizar_procedimento(nome)
    for cand in db.exec(select(TipoFila)).all():
        if normalizar_procedimento(cand.nome) == alvo:
            return cand.id, (cand.nome or nome)
    return None, nome


def _exame_pertence_ao_procedimento(
    exame_fila: ExameFila,
    codigo: str,
    nome_norm: str,
) -> bool:
    cod_pedido = (exame_fila.codigo_procedimento or "").strip()
    if codigo and cod_pedido == codigo:
        return True
    txt = (exame_fila.exame or "").strip()
    if not txt:
        return False
    if codigo and txt.startswith(codigo):
        resto = txt[len(codigo) :]
        if not resto or not resto[0].isdigit():
            return True
    limpo = limpar_nome_procedimento(txt, cod_pedido or None)
    if normalizar_procedimento(limpo) == nome_norm:
        return True
    return normalizar_procedimento(txt) == nome_norm


def unificar_procedimentos(
    db: Session,
    destino_id: int,
    origem_ids: list[int],
) -> dict:
    """Unifica os procedimentos de origem no destino e exclui os de origem."""
    if not origem_ids:
        raise HTTPException(400, "Selecione ao menos um procedimento para unificar.")
    if destino_id in origem_ids:
        raise HTTPException(400, "O procedimento de destino não pode ser unificado com ele mesmo.")

    destino = db.get(ProcedimentoCatalogo, destino_id)
    if not destino:
        raise HTTPException(404, "Procedimento de destino não encontrado.")

    origens: list[ProcedimentoCatalogo] = []
    vistos: set[int] = set()
    for oid in origem_ids:
        if oid in vistos:
            continue
        vistos.add(oid)
        origem = db.get(ProcedimentoCatalogo, oid)
        if not origem:
            raise HTTPException(404, f"Procedimento de origem #{oid} não encontrado.")
        origens.append(origem)
    if not origens:
        raise HTTPException(400, "Selecione ao menos um procedimento para unificar.")

    codigo_destino = (destino.codigo or "").strip()
    nome_destino = (destino.nome or "").strip()
    exame_destino = f"{codigo_destino} - {nome_destino}" if codigo_destino else nome_destino
    registros_atualizados = 0
    origens_removidas: list[int] = []

    for origem in origens:
        codigo_origem = (origem.codigo or "").strip()
        nome_norm = normalizar_procedimento(origem.nome)

        conds = []
        if codigo_origem:
            conds.append(ExameFila.codigo_procedimento == codigo_origem)
            conds.append(ExameFila.exame.ilike(f"%{codigo_origem}%"))
        if origem.nome:
            conds.append(ilike_sem_acento(db, ExameFila.exame, origem.nome))
        candidatos = db.exec(select(ExameFila).where(or_(*conds))).all() if conds else []

        for exame in candidatos:
            if not _exame_pertence_ao_procedimento(exame, codigo_origem, nome_norm):
                continue
            tipo_base = (destino.tipo_fila or "").strip() or (exame.tipo_fila or "").strip()
            fila_base = destino.fila_id if (destino.tipo_fila or "").strip() else exame.fila_id
            fila_id, tipo_canon = _resolver_fila(db, fila_base, tipo_base)
            exame.exame = exame_destino
            exame.codigo_procedimento = codigo_destino
            exame.tipo_fila = (tipo_canon or tipo_base)[:80]
            exame.fila_id = fila_id
            if (destino.codigo_especialidade or "").strip():
                exame.codigo_especialidade = destino.codigo_especialidade.strip()[:10]
            if (destino.nome_especialidade or "").strip():
                nome_esp = destino.nome_especialidade.strip()
                exame.nome_especialidade = nome_esp[:120]
                exame.especialidade = nome_esp[:80]
            db.add(exame)
            registros_atualizados += 1

        # Mantém os códigos liberados explicitamente nas regras dos tipos de fila.
        if codigo_origem and codigo_origem != codigo_destino:
            for tipo in db.exec(select(TipoFila)).all():
                codigos = parse_cbos_lista(tipo.procedimentos_vinculados)
                limpos = [c.strip() for c in codigos if c.strip()]
                if codigo_origem not in limpos:
                    continue
                novos: list[str] = []
                vistos_cod: set[str] = set()
                for c in limpos:
                    alvo = codigo_destino if c == codigo_origem else c
                    if alvo and alvo not in vistos_cod:
                        vistos_cod.add(alvo)
                        novos.append(alvo)
                tipo.procedimentos_vinculados = ", ".join(novos)[:4000]
                db.add(tipo)

        db.flush()
        origens_removidas.append(int(origem.id))
        db.delete(origem)

    db.commit()
    try:
        from app.api.v1.tfd import _cache_limpar

        _cache_limpar()
    except Exception:
        pass

    return {
        "ok": True,
        "destino_id": int(destino.id),
        "destino_nome": destino.nome,
        "origem_ids": origens_removidas,
        "procedimentos_removidos": len(origens_removidas),
        "registros_fila_atualizados": registros_atualizados,
        "mensagem": (
            f"{len(origens_removidas)} procedimento(s) unificado(s) em '{destino.nome}'. "
            f"{registros_atualizados} pedido(s) da fila movido(s) para a mesma fila."
        ),
    }
