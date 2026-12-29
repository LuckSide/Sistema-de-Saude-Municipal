"""Unificação de tipos de fila do catálogo (tfd_tipos_fila).

Move pedidos (em andamento e histórico), procedimentos do catálogo,
permissões, vagas e orçamentos do tipo de origem para o tipo de destino,
preserva as regras de liberação de procedimentos e exclui o tipo de origem.
"""

from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import and_, or_, update as sa_update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, func, select

from app.models.lab_fase6 import (
    FilaPsf,
    LabLoteLiberacao,
    LabOrcamentoFila,
    LabVagaFila,
)
from app.models.tfd import ExameFila, ProcedimentoCatalogo, TipoFila
from app.models.user import UsuarioTipoFila
from app.services.busca import igual_sem_acento
from app.services.sigtap_hierarquia import parse_cbos_lista


def _unir_lista_txt(a: str | None, b: str | None, limite: int) -> str:
    itens: list[str] = []
    vistos: set[str] = set()
    for valor in (a, b):
        for item in parse_cbos_lista(valor):
            chave = item.strip().upper()
            if chave and chave not in vistos:
                vistos.add(chave)
                itens.append(item.strip())
    return ", ".join(itens)[:limite]


def _categoria(tipo: TipoFila) -> str:
    return (tipo.tipo_fila or "REGULACAO_GERAL").strip().upper()


def unificar_tipos_fila(
    db: Session,
    destino_id: int,
    origem_ids: list[int],
) -> dict:
    """Unifica os tipos de origem no tipo de destino e remove os de origem."""
    if not origem_ids:
        raise HTTPException(400, "Selecione ao menos um tipo de fila para unificar.")
    if destino_id in origem_ids:
        raise HTTPException(400, "O tipo de destino não pode ser unificado com ele mesmo.")

    destino = db.get(TipoFila, destino_id)
    if not destino:
        raise HTTPException(404, "Tipo de fila de destino não encontrado.")

    origens: list[TipoFila] = []
    vistos: set[int] = set()
    for oid in origem_ids:
        if oid in vistos:
            continue
        vistos.add(oid)
        origem = db.get(TipoFila, oid)
        if not origem:
            raise HTTPException(404, f"Tipo de fila de origem #{oid} não encontrado.")
        if _categoria(origem) != _categoria(destino):
            raise HTTPException(
                400,
                f"Não é possível unificar '{origem.nome}' ({origem.tipo_fila}) com "
                f"'{destino.nome}' ({destino.tipo_fila}): categorias diferentes.",
            )
        origens.append(origem)

    if not origens:
        raise HTTPException(400, "Selecione ao menos um tipo de fila para unificar.")

    registros_tfd = 0
    registros_lab = 0
    procedimentos_atualizados = 0
    tipos_removidos = 0
    origem_ids_removidos: list[int] = []

    try:
        for origem in origens:
            # Regras de catálogo: mantém os procedimentos/prefixos das duas filas
            # no tipo de destino após a unificação.
            destino.procedimentos_vinculados = _unir_lista_txt(
                destino.procedimentos_vinculados,
                origem.procedimentos_vinculados,
                4000,
            )
            destino.prefixos_sigtap = _unir_lista_txt(
                destino.prefixos_sigtap,
                origem.prefixos_sigtap,
                500,
            )
            destino.sinonimos = _unir_lista_txt(
                destino.sinonimos,
                origem.sinonimos,
                1000,
            )
            db.add(destino)

            # Pedidos da fila TFD (inclusive em andamento): vão todos para o destino.
            cond_exame = or_(
                ExameFila.fila_id == origem.id,
                igual_sem_acento(db, ExameFila.tipo_fila, origem.nome),
            )
            res = db.execute(
                sa_update(ExameFila)
                .where(cond_exame)
                .values(fila_id=destino.id, tipo_fila=destino.nome)
            )
            registros_tfd += int(res.rowcount or 0)

            # Fila de exames de sangue / laboratório (PSF): mesmo destino único.
            cond_psf = or_(
                FilaPsf.fila_id == origem.id,
                igual_sem_acento(db, FilaPsf.tipo_fila, origem.nome),
                and_(
                    func.trim(func.coalesce(FilaPsf.tipo_fila, "")) == "",
                    igual_sem_acento(db, FilaPsf.especialidade, origem.nome),
                ),
            )
            res = db.execute(
                sa_update(FilaPsf)
                .where(cond_psf)
                .values(fila_id=destino.id, tipo_fila=destino.nome)
            )
            registros_lab += int(res.rowcount or 0)

            # Procedimentos do catálogo: passam a pertencer ao tipo de destino.
            cond_proc = or_(
                ProcedimentoCatalogo.fila_id == origem.id,
                igual_sem_acento(db, ProcedimentoCatalogo.tipo_fila, origem.nome),
            )
            res = db.execute(
                sa_update(ProcedimentoCatalogo)
                .where(cond_proc)
                .values(fila_id=destino.id, tipo_fila=destino.nome[:80])
            )
            procedimentos_atualizados += int(res.rowcount or 0)

            # Lotes de laboratório vinculados ao tipo.
            res = db.execute(
                sa_update(LabLoteLiberacao)
                .where(
                    or_(
                        LabLoteLiberacao.fila_id == origem.id,
                        igual_sem_acento(db, LabLoteLiberacao.tipo_fila, origem.nome),
                    )
                )
                .values(fila_id=destino.id, tipo_fila=destino.nome)
            )
            registros_lab += int(res.rowcount or 0)

            # Permissões de usuário (allowlist) — evita duplicidade no par usuário+tipo.
            for vinculo in db.exec(
                select(UsuarioTipoFila).where(UsuarioTipoFila.tipo_fila_id == origem.id)
            ).all():
                ja_existe = db.exec(
                    select(UsuarioTipoFila).where(
                        UsuarioTipoFila.usuario_id == vinculo.usuario_id,
                        UsuarioTipoFila.tipo_fila_id == destino.id,
                    )
                ).first()
                if ja_existe:
                    db.delete(vinculo)
                else:
                    vinculo.tipo_fila_id = destino.id
                    db.add(vinculo)

            # Cotas diárias por laboratório: soma quando já existe cota do destino no dia.
            for vaga in db.exec(
                select(LabVagaFila).where(LabVagaFila.tipo_fila_id == origem.id)
            ).all():
                alvo = db.exec(
                    select(LabVagaFila).where(
                        LabVagaFila.laboratorio_id == vaga.laboratorio_id,
                        LabVagaFila.data == vaga.data,
                        LabVagaFila.tipo_fila_id == destino.id,
                    )
                ).first()
                if alvo:
                    alvo.vagas_totais = int(alvo.vagas_totais or 0) + int(vaga.vagas_totais or 0)
                    alvo.vagas_ocupadas = int(alvo.vagas_ocupadas or 0) + int(vaga.vagas_ocupadas or 0)
                    alvo.tipo_fila_nome = destino.nome
                    db.add(alvo)
                    db.delete(vaga)
                else:
                    vaga.tipo_fila_id = destino.id
                    vaga.tipo_fila_nome = destino.nome
                    db.add(vaga)

            # Orçamentos mensais por tipo: soma teto/consumo na mesma competência.
            for orc in db.exec(
                select(LabOrcamentoFila).where(LabOrcamentoFila.tipo_fila_id == origem.id)
            ).all():
                alvo = db.exec(
                    select(LabOrcamentoFila).where(
                        LabOrcamentoFila.competencia == orc.competencia,
                        LabOrcamentoFila.tipo_fila_id == destino.id,
                    )
                ).first()
                if alvo:
                    alvo.teto_mensal = (alvo.teto_mensal or Decimal("0")) + (
                        orc.teto_mensal or Decimal("0")
                    )
                    alvo.valor_consumido = (alvo.valor_consumido or Decimal("0")) + (
                        orc.valor_consumido or Decimal("0")
                    )
                    alvo.tipo_fila_nome = destino.nome
                    db.add(alvo)
                    db.delete(orc)
                else:
                    orc.tipo_fila_id = destino.id
                    orc.tipo_fila_nome = destino.nome
                    db.add(orc)

            db.flush()
            origem_ids_removidos.append(int(origem.id))
            db.delete(origem)
            tipos_removidos += 1

        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409,
            "Não foi possível unificar os tipos de fila porque há vínculos ainda não migrados. "
            "Atualize a página e tente novamente.",
        ) from None

    try:
        from app.api.v1.tfd import _cache_limpar

        _cache_limpar()
    except Exception:
        pass

    return {
        "ok": True,
        "destino_id": int(destino.id),
        "destino_nome": destino.nome,
        "origem_ids": origem_ids_removidos,
        "tipos_removidos": tipos_removidos,
        "registros_tfd": registros_tfd,
        "registros_lab": registros_lab,
        "procedimentos_atualizados": procedimentos_atualizados,
        "mensagem": (
            f"Tipo(s) {tipos_removidos} unificado(s) em '{destino.nome}': "
            f"{registros_tfd} pedido(s) da fila TFD, {registros_lab} registro(s) de "
            f"laboratório e {procedimentos_atualizados} procedimento(s) do catálogo movidos."
        ),
    }
