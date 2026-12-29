"""Regras de negócio dos tipos de marcação direta e seus tetos mensais.

Este módulo concentra:
- resolução do limite efetivo (padrão recorrente x ajuste da competência);
- consumo mensal por tipo e por tipo+prestador;
- bloqueio atômico antes de concluir um lançamento direto;
- alerta idempotente aos administradores quando o teto é atingido;
- matriz de laboratórios permitidos por tipo de marcação.

Todos os valores monetários são tratados com ``Decimal``/NUMERIC. As travas
usam ``SELECT ... FOR UPDATE`` no tipo de marcação, serializando lançamentos
concorrentes do mesmo tipo sem tocar em tabelas legadas.
"""

from __future__ import annotations

import json
import re
import unicodedata
from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

from fastapi import HTTPException
from sqlalchemy import and_, case, func, or_
from sqlmodel import Session, select

from app.core.datas import hoje_local
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    ItemSolic,
    LabAlertaLimite,
    Laboratorio,
    LabTipoMarcacaoDireta,
    LabTipoMarcacaoLaboratorio,
    LabTipoMarcacaoLimite,
    SolicitacaoMestre,
)
from app.models.suporte import TicketSuporte
from app.models.tfd import Paciente, ProcedimentoCatalogo, TipoFila
from app.models.user import User


ZERO = Decimal("0.00")
CENT = Decimal("0.01")


def dec(valor: Any) -> Decimal:
    """Converte valores do banco (float/str/None) para Decimal com 2 casas."""
    if valor is None or valor == "":
        return ZERO
    if isinstance(valor, Decimal):
        return valor.quantize(CENT)
    try:
        return Decimal(str(valor)).quantize(CENT)
    except (InvalidOperation, ValueError, TypeError):
        return ZERO


def competencia_de(data_ref: date) -> str:
    return f"{data_ref.year:04d}-{data_ref.month:02d}"


def intervalo_competencia(competencia: str) -> tuple[date, date]:
    try:
        ano_s, mes_s = competencia.split("-")
        ano, mes = int(ano_s), int(mes_s)
        if not (2000 <= ano <= 2100 and 1 <= mes <= 12):
            raise ValueError
    except Exception:
        raise HTTPException(400, "Competência inválida. Use o formato AAAA-MM.")
    ultimo = monthrange(ano, mes)[1]
    return date(ano, mes, 1), date(ano, mes, ultimo)


# ---------------------------------------------------------------------------
# Configuração e limites
# ---------------------------------------------------------------------------
def obter_laboratorio(db: Session, laboratorio_id: int) -> Laboratorio:
    lab = db.get(Laboratorio, laboratorio_id)
    if not lab:
        raise HTTPException(404, "Laboratório não encontrado.")
    return lab


def obter_tipo(db: Session, tipo_id: int, *, para_atualizar: bool = False) -> LabTipoMarcacaoDireta:
    stmt = select(LabTipoMarcacaoDireta).where(LabTipoMarcacaoDireta.id == tipo_id)
    if para_atualizar:
        stmt = stmt.with_for_update()
    tipo = db.exec(stmt).first()
    if not tipo:
        raise HTTPException(404, "Tipo de marcação direta não encontrado.")
    return tipo


def limites_competencia(
    db: Session, tipo_id: int, competencia: str
) -> list[LabTipoMarcacaoLimite]:
    return list(
        db.exec(
            select(LabTipoMarcacaoLimite).where(
                LabTipoMarcacaoLimite.tipo_marcacao_id == tipo_id,
                LabTipoMarcacaoLimite.competencia == competencia,
            )
        ).all()
    )


def limite_tipo_efetivo(
    db: Session, tipo: LabTipoMarcacaoDireta, competencia: str
) -> Decimal | None:
    """Teto do tipo: ajuste do mês ou limite padrão recorrente."""
    ajuste = db.exec(
        select(LabTipoMarcacaoLimite).where(
            LabTipoMarcacaoLimite.tipo_marcacao_id == tipo.id,
            LabTipoMarcacaoLimite.competencia == competencia,
            LabTipoMarcacaoLimite.laboratorio_id == None,  # noqa: E711
        )
    ).first()
    if ajuste is not None:
        return dec(ajuste.limite_mensal)
    if tipo.limite_padrao_mensal is None:
        return None
    return dec(tipo.limite_padrao_mensal)


def limite_laboratorio_efetivo(
    db: Session, tipo: LabTipoMarcacaoDireta, laboratorio_id: int, competencia: str
) -> Decimal | None:
    """Teto do prestador dentro do tipo: ajuste do mês ou padrão da matriz."""
    ajuste = db.exec(
        select(LabTipoMarcacaoLimite).where(
            LabTipoMarcacaoLimite.tipo_marcacao_id == tipo.id,
            LabTipoMarcacaoLimite.competencia == competencia,
            LabTipoMarcacaoLimite.laboratorio_id == laboratorio_id,
        )
    ).first()
    if ajuste is not None:
        return dec(ajuste.limite_mensal)

    cfg = db.exec(
        select(LabTipoMarcacaoLaboratorio).where(
            LabTipoMarcacaoLaboratorio.tipo_marcacao_id == tipo.id,
            LabTipoMarcacaoLaboratorio.laboratorio_id == laboratorio_id,
        )
    ).first()
    if cfg is not None and cfg.limite_mensal_padrao is not None:
        return dec(cfg.limite_mensal_padrao)
    return None


def laboratorios_permitidos_ids(db: Session, tipo_id: int) -> list[int]:
    """Lista de laboratórios liberados para o tipo.

    Sem qualquer linha de restrição, mantém o comportamento legado de liberar
    todos os laboratórios ativos. Com linhas, apenas ``permitido=True``.
    """
    configs = list(
        db.exec(
            select(LabTipoMarcacaoLaboratorio).where(
                LabTipoMarcacaoLaboratorio.tipo_marcacao_id == tipo_id
            )
        ).all()
    )
    if not configs:
        return [
            int(r)
            for r in db.exec(
                select(Laboratorio.id).where(Laboratorio.ativo == True)  # noqa: E712
            ).all()
            if r is not None
        ]
    permitidos = [int(c.laboratorio_id) for c in configs if c.permitido]
    return sorted(set(permitidos))


def validar_laboratorio_permitido(db: Session, tipo_id: int, laboratorio_id: int) -> None:
    configs = list(
        db.exec(
            select(LabTipoMarcacaoLaboratorio).where(
                LabTipoMarcacaoLaboratorio.tipo_marcacao_id == tipo_id
            )
        ).all()
    )
    if not configs:
        return
    permitidos = {int(c.laboratorio_id) for c in configs if c.permitido}
    if laboratorio_id not in permitidos:
        tipo = db.get(LabTipoMarcacaoDireta, tipo_id)
        nome = tipo.nome if tipo else f"#{tipo_id}"
        lab = db.get(Laboratorio, laboratorio_id)
        lab_nome = lab.nome if lab else f"#{laboratorio_id}"
        raise HTTPException(
            400,
            f"O laboratório '{lab_nome}' não está autorizado para a marcação direta '{nome}'. "
            "Selecione um laboratório permitido ou ajuste a matriz em Orçamento > Tipos de Marcação Direta.",
        )


# ---------------------------------------------------------------------------
# Consumo
# ---------------------------------------------------------------------------
def _valor_unitario_efetivo_expr():
    """Valor do item, com fallback para a tabela SIGTAP em pedidos importados.

    Pedidos antigos/importados foram gravados com ``valor_unitario_aplicado=0``.
    Para que o consumo histórico apareça sem exigir reprocessamento manual,
    usamos o valor combinado local ou o valor ambulatorial do SIGTAP quando o
    valor gravado é zero.
    """
    return case(
        (ItemSolic.valor_unitario_aplicado > 0, ItemSolic.valor_unitario_aplicado),
        else_=func.coalesce(
            func.nullif(SigtapProcedimento.valor_combinado, 0.0),
            SigtapProcedimento.valor_sa,
            SigtapProcedimento.valor_sp,
            0.0,
        ),
    )


def _condicao_consumo_tipo(db: Session, tipo: LabTipoMarcacaoDireta):
    """Pedidos explícitos do tipo + pedidos diretos da unidade vinculada.

    A segunda parte recupera automaticamente pedidos importados antes da
    criação do tipo de marcação (que ficaram sem ``tipo_marcacao_direta_id``).
    Só é aplicada quando a unidade tem um único tipo ativo, evitando contar o
    mesmo pedido em duas verbas.
    """
    condicoes = [SolicitacaoMestre.tipo_marcacao_direta_id == int(tipo.id)]
    if tipo.unidade_saude_id:
        qtd_tipos_unidade = db.exec(
            select(func.count(LabTipoMarcacaoDireta.id)).where(
                LabTipoMarcacaoDireta.unidade_saude_id == int(tipo.unidade_saude_id),
                LabTipoMarcacaoDireta.ativo == True,  # noqa: E712
            )
        ).one() or 0
        if int(qtd_tipos_unidade) <= 1:
            condicoes.append(
                and_(
                    SolicitacaoMestre.tipo_marcacao_direta_id == None,  # noqa: E711
                    SolicitacaoMestre.unidade_saude_id == int(tipo.unidade_saude_id),
                )
            )
    return or_(*condicoes)


def consumo_tipo(
    db: Session,
    tipo_id: int,
    competencia: str,
    *,
    laboratorio_id: int | None = None,
    excluir_solicitacao_id: int | None = None,
) -> Decimal:
    tipo = db.get(LabTipoMarcacaoDireta, tipo_id)
    if tipo is None:
        return ZERO
    de, ate = intervalo_competencia(competencia)
    stmt = (
        select(
            func.coalesce(
                func.sum(ItemSolic.quantidade * _valor_unitario_efetivo_expr()), 0.0
            )
        )
        .join(SolicitacaoMestre, SolicitacaoMestre.id == ItemSolic.solicitacao_id)
        .join(Paciente, Paciente.id == SolicitacaoMestre.paciente_id)
        .join(
            SigtapProcedimento,
            SigtapProcedimento.id == ItemSolic.sigtap_id,
            isouter=True,
        )
        .where(
            _condicao_consumo_tipo(db, tipo),
            SolicitacaoMestre.origem_fila_id == None,  # noqa: E711
            SolicitacaoMestre.status != "cancelado",
            SolicitacaoMestre.data_agendada >= de,
            SolicitacaoMestre.data_agendada <= ate,
            (Paciente.eh_teste == False) | (Paciente.eh_teste.is_(None)),  # noqa: E712
        )
    )
    if laboratorio_id is not None:
        stmt = stmt.where(SolicitacaoMestre.laboratorio_id == laboratorio_id)
    if excluir_solicitacao_id is not None:
        stmt = stmt.where(SolicitacaoMestre.id != excluir_solicitacao_id)
    total = db.exec(stmt).one()
    return dec(total)


def valor_estimado_itens(
    db: Session, laboratorio_id: int, data_agendada: date, itens: dict[int, int]
) -> Decimal:
    from app.services.lab_contratos_service import resolver_preco_procedimento

    total = ZERO
    for sid, qtd in itens.items():
        proc = db.get(SigtapProcedimento, sid)
        valor, _, _ = resolver_preco_procedimento(
            db, laboratorio_id, sid, data_agendada, proc_padrao=proc
        )
        total += dec(valor) * int(qtd)
    return dec(total)


def valor_total_solicitacao(db: Session, solicitacao_id: int) -> Decimal:
    total = db.exec(
        select(
            func.coalesce(
                func.sum(ItemSolic.quantidade * _valor_unitario_efetivo_expr()), 0.0
            )
        )
        .join(
            SigtapProcedimento,
            SigtapProcedimento.id == ItemSolic.sigtap_id,
            isouter=True,
        )
        .where(ItemSolic.solicitacao_id == solicitacao_id)
    ).one()
    return dec(total)


def competencias_disponiveis(db: Session) -> list[str]:
    """Competências com movimento/configuração + meses próximos para o seletor."""
    meses: set[str] = set()

    for data_ref in db.exec(
        select(SolicitacaoMestre.data_agendada)
        .where(SolicitacaoMestre.data_agendada != None)  # noqa: E711
        .distinct()
    ).all():
        if data_ref:
            meses.add(f"{data_ref.year:04d}-{data_ref.month:02d}")

    for comp in db.exec(
        select(LabTipoMarcacaoLimite.competencia).distinct()
    ).all():
        if comp:
            meses.add(str(comp)[:7])

    hoje = hoje_local()
    ano, mes = hoje.year, hoje.month
    # Próximos meses (planejamento) e 24 meses anteriores (histórico).
    for deslocamento in range(-24, 4):
        alvo = mes + deslocamento
        ano_alvo = ano + (alvo - 1) // 12
        mes_alvo = (alvo - 1) % 12 + 1
        meses.add(f"{ano_alvo:04d}-{mes_alvo:02d}")

    return sorted(meses, reverse=True)


def reprocessar_pedidos_importados(
    db: Session,
    *,
    competencia: str | None = None,
    tipo_id: int | None = None,
    usuario_nome: str = "",
) -> dict[str, Any]:
    """Reprecifica pedidos antigos e atribui o tipo de marcação pela unidade.

    A operação é idempotente e não altera pedidos já precificados/tipados.
    Serve para que importações antigas passem a aparecer no consumo dos tetos.
    """
    from app.services.lab_contratos_service import resolver_preco_procedimento

    de = ate = None
    if competencia:
        de, ate = intervalo_competencia(competencia)

    stmt = select(SolicitacaoMestre).where(
        SolicitacaoMestre.origem_fila_id == None,  # noqa: E711
        SolicitacaoMestre.status != "cancelado",
    )
    if de is not None and ate is not None:
        stmt = stmt.where(
            SolicitacaoMestre.data_agendada >= de,
            SolicitacaoMestre.data_agendada <= ate,
        )
    if tipo_id is not None:
        tipo_alvo = obter_tipo(db, tipo_id)
        condicoes = [SolicitacaoMestre.tipo_marcacao_direta_id == tipo_id]
        if tipo_alvo.unidade_saude_id:
            condicoes.append(
                and_(
                    SolicitacaoMestre.tipo_marcacao_direta_id == None,  # noqa: E711
                    SolicitacaoMestre.unidade_saude_id == int(tipo_alvo.unidade_saude_id),
                )
            )
        stmt = stmt.where(or_(*condicoes))

    pedidos = list(db.exec(stmt).all())
    tipos = list(
        db.exec(
            select(LabTipoMarcacaoDireta).where(
                LabTipoMarcacaoDireta.ativo == True  # noqa: E712
            )
        ).all()
    )
    tipos_por_unidade: dict[int, list[LabTipoMarcacaoDireta]] = {}
    labs_permitidos: dict[int, set[int] | None] = {}
    for tipo in tipos:
        if tipo.unidade_saude_id:
            tipos_por_unidade.setdefault(int(tipo.unidade_saude_id), []).append(tipo)

    def _permite_lab(tipo: LabTipoMarcacaoDireta, lab_id: int) -> bool:
        if int(tipo.id) not in labs_permitidos:
            configs = list(
                db.exec(
                    select(LabTipoMarcacaoLaboratorio).where(
                        LabTipoMarcacaoLaboratorio.tipo_marcacao_id == tipo.id
                    )
                ).all()
            )
            labs_permitidos[int(tipo.id)] = (
                {int(c.laboratorio_id) for c in configs if c.permitido}
                if configs
                else None
            )
        permitidos = labs_permitidos[int(tipo.id)]
        return permitidos is None or lab_id in permitidos

    cache_sigtap: dict[int, SigtapProcedimento] = {}
    cache_preco: dict[tuple[int, int, date], tuple[float, str, int | None]] = {}

    pedidos_analisados = 0
    tipos_atribuidos = 0
    pedidos_sem_tipo = 0
    itens_reprecificados = 0
    valor_total = ZERO

    for pedido in pedidos:
        pedidos_analisados += 1
        if pedido.tipo_marcacao_direta_id is None and pedido.unidade_saude_id:
            candidatos_unidade = tipos_por_unidade.get(
                int(pedido.unidade_saude_id), []
            )
            if len(candidatos_unidade) == 1:
                # Unidade com uma única verba: o histórico pertence a ela,
                # mesmo que a matriz atual já não permita o laboratório.
                candidatos = candidatos_unidade
            elif len(candidatos_unidade) > 1:
                candidatos = [
                    t
                    for t in candidatos_unidade
                    if _permite_lab(t, int(pedido.laboratorio_id))
                ]
            else:
                candidatos = []
            if len(candidatos) == 1:
                pedido.tipo_marcacao_direta_id = int(candidatos[0].id)
                db.add(pedido)
                tipos_atribuidos += 1
            else:
                pedidos_sem_tipo += 1
        elif pedido.tipo_marcacao_direta_id is None:
            pedidos_sem_tipo += 1

        itens = list(
            db.exec(
                select(ItemSolic).where(ItemSolic.solicitacao_id == pedido.id)
            ).all()
        )
        for item in itens:
            valor = dec(item.valor_unitario_aplicado)
            if valor <= ZERO and item.sigtap_id:
                chave = (int(pedido.laboratorio_id), int(item.sigtap_id), pedido.data_agendada)
                if chave not in cache_preco:
                    proc = cache_sigtap.get(int(item.sigtap_id))
                    if proc is None:
                        proc = db.get(SigtapProcedimento, int(item.sigtap_id))
                        if proc is not None:
                            cache_sigtap[int(item.sigtap_id)] = proc
                    cache_preco[chave] = resolver_preco_procedimento(
                        db,
                        int(pedido.laboratorio_id),
                        int(item.sigtap_id),
                        pedido.data_agendada,
                        proc_padrao=proc,
                    )
                preco, origem, contrato_id = cache_preco[chave]
                valor = dec(preco)
                if valor > ZERO:
                    item.valor_unitario_aplicado = float(valor)
                    item.origem_preco = origem
                    if contrato_id is not None:
                        item.contrato_id = contrato_id
                    db.add(item)
                    itens_reprecificados += 1
            valor_total += valor * int(item.quantidade or 1)

    if pedidos_analisados:
        db.commit()

    return {
        "competencia": competencia or "",
        "tipo_id": tipo_id,
        "pedidos_analisados": pedidos_analisados,
        "tipos_atribuidos": tipos_atribuidos,
        "pedidos_sem_tipo": pedidos_sem_tipo,
        "itens_reprecificados": itens_reprecificados,
        "valor_total_recalculado": valor_total,
        "usuario": usuario_nome,
    }


# ---------------------------------------------------------------------------
# Alertas e tickets idempotentes
# ---------------------------------------------------------------------------
def _chave_alerta(tipo_id: int, laboratorio_id: int | None, competencia: str, escopo: str) -> str:
    if escopo == "laboratorio" and laboratorio_id is not None:
        return f"tipo:{tipo_id}:lab:{laboratorio_id}:comp:{competencia}"
    return f"tipo:{tipo_id}:comp:{competencia}"


def _descricao_ticket(
    tipo: LabTipoMarcacaoDireta,
    laboratorio: Laboratorio | None,
    competencia: str,
    escopo: str,
    limite: Decimal,
    consumido: Decimal,
    *,
    excedente: Decimal = ZERO,
    tentativa_bloqueada: bool = False,
) -> str:
    alvo = (
        f"no prestador/laboratório {laboratorio.nome}"
        if escopo == "laboratorio" and laboratorio
        else "no total do tipo de marcação"
    )
    linhas = [
        "ALERTA AUTOMÁTICO DE TETO ORÇAMENTÁRIO — MARCAÇÃO DIRETA",
        "",
        f"Tipo de marcação: {tipo.nome} ({tipo.codigo})",
    ]
    if laboratorio:
        linhas.append(f"Prestador/Laboratório: {laboratorio.nome}")
    linhas += [
        f"Competência: {competencia}",
        f"Escopo do limite atingido: {alvo}",
        f"Teto mensal: R$ {limite:.2f}",
        f"Valor consumido: R$ {consumido:.2f}",
        f"Saldo disponível: R$ {max(ZERO, limite - consumido):.2f}",
    ]
    if excedente > 0:
        linhas.append(f"Valor excedente da tentativa: R$ {excedente:.2f}")
    if tentativa_bloqueada:
        linhas.append(
            "Um lançamento foi BLOQUEADO por ultrapassar o teto. "
            "Oriente o lançador a entrar em contato com a Secretaria de Saúde."
        )
    else:
        linhas.append(
            "O teto foi atingido. Novos lançamentos diretos deste tipo/prestador "
            "serão bloqueados até a revisão da Secretaria de Saúde."
        )
    linhas += [
        "",
        "Acesse o controle orçamentário pelo botão abaixo para revisar o teto,",
        "o consumo ou a matriz de laboratórios permitidos.",
    ]
    return "\n".join(linhas)


def registrar_alerta_limite(
    db: Session,
    *,
    tipo: LabTipoMarcacaoDireta,
    laboratorio_id: int | None,
    competencia: str,
    escopo: str,
    limite: Decimal,
    consumido: Decimal,
    excedente: Decimal = ZERO,
    tentativa_bloqueada: bool = False,
) -> LabAlertaLimite | None:
    """Cria alerta + ticket uma única vez por tipo/escopo/competência."""
    chave = _chave_alerta(int(tipo.id), laboratorio_id, competencia, escopo)
    existente = db.exec(
        select(LabAlertaLimite).where(LabAlertaLimite.chave == chave)
    ).first()
    if existente:
        return existente

    laboratorio = db.get(Laboratorio, laboratorio_id) if laboratorio_id else None
    try:
        with db.begin_nested():
            alerta = LabAlertaLimite(
                chave=chave,
                tipo_marcacao_id=int(tipo.id),
                laboratorio_id=laboratorio_id,
                competencia=competencia,
                escopo=escopo,
                valor_limite=dec(limite),
                valor_consumido=dec(consumido),
            )
            db.add(alerta)
            db.flush()
            ticket = TicketSuporte(
                usuario_id=None,
                usuario_nome="Administradores — Limite de Marcação Direta",
                tipo="alerta_limite_marcacao",
                descricao=_descricao_ticket(
                    tipo,
                    laboratorio,
                    competencia,
                    escopo,
                    dec(limite),
                    dec(consumido),
                    excedente=dec(excedente),
                    tentativa_bloqueada=tentativa_bloqueada,
                ),
                pagina_url=(
                    f"/lab/tipos-marcacao?competencia={competencia}&tipo={tipo.id}"
                ),
                status="aberto",
            )
            db.add(ticket)
            db.flush()
            alerta.ticket_id = ticket.id
            db.add(alerta)
        return alerta
    except Exception:
        # Corrida com outro worker: o índice único garante um único ticket.
        return db.exec(
            select(LabAlertaLimite).where(LabAlertaLimite.chave == chave)
        ).first()


def eh_usuario_admin(user: User | None) -> bool:
    """Admin (superuser): único perfil que enxerga valores/limites da marcação direta."""
    return bool(user is not None and getattr(user, "is_superuser", False))


MENSAGEM_LIMITE_ATINGIDO = (
    "O limite mensal foi atingido. O lançamento está bloqueado — "
    "entre em contato com a Secretaria de Saúde."
)


def _mensagem_bloqueio(
    tipo: LabTipoMarcacaoDireta,
    competencia: str,
    escopo: str,
    limite: Decimal,
    consumido: Decimal,
    valor_novo: Decimal,
    *,
    mostrar_valores: bool = False,
) -> str:
    # Usuário comum (não admin): nenhuma mensagem com valores — apenas o aviso
    # genérico de limite atingido. Admin mantém o detalhamento orçamentário.
    if not mostrar_valores:
        return MENSAGEM_LIMITE_ATINGIDO
    alvo = "deste tipo de marcação" if escopo == "tipo" else "deste prestador/laboratório"
    return (
        f"Teto mensal de {tipo.nome} {alvo} atingido na competência {competencia}. "
        f"Limite: R$ {limite:.2f} | Consumido: R$ {consumido:.2f} | "
        f"Lançamento solicitado: R$ {valor_novo:.2f}. "
        "O lançamento foi bloqueado. Entre em contato com a Secretaria de Saúde "
        "para revisar o teto orçamentário ou liberar verba adicional."
    )


# ---------------------------------------------------------------------------
# Validação atômica (chamada antes de criar/editar a solicitação)
# ---------------------------------------------------------------------------
def validar_acesso_tipo_usuario(
    db: Session, user: User | None, tipo_id: int
) -> None:
    """Aplica as travas de tipo de marcação direta do usuário.

    - Contas com "tipos de marcação direta" autorizados (N:N) só lançam nos
      tipos escolhidos, independentemente da unidade.
    - Contas restritas à própria unidade (sem lista explícita) só lançam nos
      tipos vinculados a ela.
    """
    if user is None:
        return
    if getattr(user, "is_superuser", False):
        return
    from app.services.users import tipos_marcacao_autorizados_usuario

    autorizados = tipos_marcacao_autorizados_usuario(db, user)
    if autorizados is not None:
        if not autorizados:
            raise HTTPException(
                403,
                "Sua conta ainda não possui tipo de marcação direta autorizado. "
                "Entre em contato com a Secretaria de Saúde para configurar o acesso.",
            )
        if int(tipo_id) not in autorizados:
            raise HTTPException(
                403,
                "O tipo de marcação direta selecionado não está autorizado para sua conta.",
            )
        return

    from app.services.users import ids_unidades_autorizadas_usuario

    restrito = bool(getattr(user, "restringir_psf_unidade_medico", False))
    unidades_aut = ids_unidades_autorizadas_usuario(db, user) if restrito else []
    if not restrito or not unidades_aut:
        return
    vinculados = [
        int(r)
        for r in db.exec(
            select(LabTipoMarcacaoDireta.id).where(
                LabTipoMarcacaoDireta.unidade_saude_id.in_(unidades_aut),
                LabTipoMarcacaoDireta.ativo == True,  # noqa: E712
            )
        ).all()
        if r is not None
    ]
    if not vinculados:
        # A unidade ainda não foi configurada: se já existem tipos ativos,
        # bloqueia até a Secretaria vincular a verba correta à unidade.
        existe_tipo = db.exec(
            select(LabTipoMarcacaoDireta.id)
            .where(LabTipoMarcacaoDireta.ativo == True)  # noqa: E712
            .limit(1)
        ).first()
        if existe_tipo:
            raise HTTPException(
                403,
                "Sua unidade de saúde ainda não possui tipo de marcação direta vinculado. "
                "Entre em contato com a Secretaria de Saúde para configurar a verba.",
            )
        return
    if tipo_id not in vinculados:
        raise HTTPException(
            403,
            "Sua conta está restrita a uma unidade de saúde. "
            "O tipo de marcação direta selecionado não pertence a essa unidade.",
        )


def validar_lancamento_direto(
    db: Session,
    *,
    tipo_marcacao_id: int,
    laboratorio_id: int,
    data_agendada: date,
    valor_novo: Decimal | float | str,
    usuario_nome: str = "",
    excluir_solicitacao_id: int | None = None,
    usuario_admin: bool = False,
) -> dict[str, Any]:
    """Trava o tipo, valida restrição/laboratório e confere os tetos mensais.

    O bloqueio é **preventivo** e vale para os dois tetos configurados: o
    limite mensal do tipo (ajuste da competência ou limite padrão) e o limite
    específico do laboratório escolhido. Se o valor do lançamento somado ao
    já consumido ultrapassar qualquer um dos tetos, o lançamento é recusado
    (409) antes de gravar qualquer registro — nunca se autoriza um exame que
    o saldo mensal não consegue pagar. O alerta é persistido e comitado antes
    da exceção para que o administrador receba o ticket mesmo com o
    lançamento bloqueado.
    """
    tipo = obter_tipo(db, tipo_marcacao_id, para_atualizar=True)
    obter_laboratorio(db, laboratorio_id)
    validar_laboratorio_permitido(db, tipo_marcacao_id, laboratorio_id)

    competencia = competencia_de(data_agendada)
    valor = dec(valor_novo)
    consumido_tipo = consumo_tipo(
        db,
        tipo_marcacao_id,
        competencia,
        excluir_solicitacao_id=excluir_solicitacao_id,
    )
    consumido_lab = consumo_tipo(
        db,
        tipo_marcacao_id,
        competencia,
        laboratorio_id=laboratorio_id,
        excluir_solicitacao_id=excluir_solicitacao_id,
    )
    limite_lab = limite_laboratorio_efetivo(db, tipo, laboratorio_id, competencia)
    limite_tipo = limite_tipo_efetivo(db, tipo, competencia)

    teto_estourado: tuple[str, Decimal, Decimal] | None = None
    if limite_lab is not None and consumido_lab + valor > limite_lab:
        teto_estourado = ("laboratorio", limite_lab, consumido_lab)
    elif limite_tipo is not None and consumido_tipo + valor > limite_tipo:
        teto_estourado = ("tipo", limite_tipo, consumido_tipo)

    if teto_estourado is not None:
        escopo, limite, consumido = teto_estourado
        registrar_alerta_limite(
            db,
            tipo=tipo,
            laboratorio_id=laboratorio_id if escopo == "laboratorio" else None,
            competencia=competencia,
            escopo=escopo,
            limite=limite,
            consumido=consumido,
            excedente=(consumido + valor - limite),
            tentativa_bloqueada=True,
        )
        db.commit()
        raise HTTPException(
            409,
            _mensagem_bloqueio(
                tipo,
                competencia,
                escopo,
                limite,
                consumido,
                valor,
                mostrar_valores=usuario_admin,
            ),
        )

    return {
        "tipo": tipo,
        "competencia": competencia,
        "limite_tipo": limite_tipo,
        "limite_laboratorio": limite_lab,
        "consumido_tipo": consumido_tipo,
        "consumido_laboratorio": consumido_lab,
        "valor_novo": valor,
        "saldo_tipo": (
            max(ZERO, limite_tipo - consumido_tipo)
            if limite_tipo is not None
            else None
        ),
        "saldo_laboratorio": (
            max(ZERO, limite_lab - consumido_lab) if limite_lab is not None else None
        ),
    }


def alertar_se_limite_atingido(
    db: Session,
    *,
    tipo_marcacao_id: int,
    laboratorio_id: int,
    competencia: str,
) -> None:
    """Após o commit do lançamento, cria o ticket se algum teto foi alcançado.

    Cobre o teto do laboratório e o teto mensal do tipo (consumo total do
    tipo na competência), um ticket idempotente por escopo.
    """
    tipo = db.get(LabTipoMarcacaoDireta, tipo_marcacao_id)
    if not tipo:
        return
    consumido_lab = consumo_tipo(
        db, tipo_marcacao_id, competencia, laboratorio_id=laboratorio_id
    )
    limite_lab = limite_laboratorio_efetivo(db, tipo, laboratorio_id, competencia)
    if limite_lab is not None and limite_lab > ZERO and consumido_lab >= limite_lab:
        if registrar_alerta_limite(
            db,
            tipo=tipo,
            laboratorio_id=laboratorio_id,
            competencia=competencia,
            escopo="laboratorio",
            limite=limite_lab,
            consumido=consumido_lab,
        ):
            db.commit()
    limite_tipo = limite_tipo_efetivo(db, tipo, competencia)
    if limite_tipo is not None and limite_tipo > ZERO:
        consumido_tipo = consumo_tipo(db, tipo_marcacao_id, competencia)
        if consumido_tipo >= limite_tipo:
            if registrar_alerta_limite(
                db,
                tipo=tipo,
                laboratorio_id=None,
                competencia=competencia,
                escopo="tipo",
                limite=limite_tipo,
                consumido=consumido_tipo,
            ):
                db.commit()


# ---------------------------------------------------------------------------
# Painel/contexto para telas
# ---------------------------------------------------------------------------
def _serializar_tipo(
    db: Session,
    tipo: LabTipoMarcacaoDireta,
    competencia: str,
    *,
    incluir_detalhes: bool = True,
    ocultar_valores_bloqueados: bool = False,
) -> dict[str, Any]:
    from app.models.cadastros_saude import UnidadeSaude

    unidade = db.get(UnidadeSaude, tipo.unidade_saude_id) if tipo.unidade_saude_id else None
    configs = list(
        db.exec(
            select(LabTipoMarcacaoLaboratorio)
            .where(LabTipoMarcacaoLaboratorio.tipo_marcacao_id == tipo.id)
            .order_by(LabTipoMarcacaoLaboratorio.laboratorio_id)
        ).all()
    )
    cfg_por_lab = {int(c.laboratorio_id): c for c in configs}
    # Sem qualquer restrição cadastrada, todos os laboratórios ativos seguem
    # liberados (compatibilidade com o comportamento legado).
    sem_restricao = len(configs) == 0

    consumido = consumo_tipo(db, int(tipo.id), competencia)
    labs_status: list[dict[str, Any]] = []
    if incluir_detalhes:
        laboratorios = list(
            db.exec(
                select(Laboratorio)
                .where(Laboratorio.ativo == True)  # noqa: E712
                .order_by(Laboratorio.nome)
            ).all()
        )
        for lab in laboratorios:
            cfg = cfg_por_lab.get(int(lab.id))
            permitido = bool(cfg.permitido) if cfg is not None else sem_restricao
            limite_lab = limite_laboratorio_efetivo(
                db, tipo, int(lab.id), competencia
            )
            consumido_lab = consumo_tipo(
                db, int(tipo.id), competencia, laboratorio_id=int(lab.id)
            )
            saldo_lab = (
                max(ZERO, limite_lab - consumido_lab)
                if limite_lab is not None
                else None
            )
            labs_status.append(
                {
                    "id": int(cfg.id) if cfg is not None else 0,
                    "laboratorio_id": int(lab.id),
                    "laboratorio_nome": lab.nome,
                    "permitido": permitido,
                    "limite_mensal_padrao": (
                        cfg.limite_mensal_padrao if cfg is not None else None
                    ),
                    "limite_efetivo": limite_lab,
                    "valor_consumido": consumido_lab,
                    "saldo_disponivel": saldo_lab,
                    "bloqueado": bool(limite_lab is not None and consumido_lab >= limite_lab),
                }
            )

    permitidos = [s for s in labs_status if s["permitido"]]
    com_limite = [s for s in permitidos if s["limite_efetivo"] is not None]
    limite_somado = (
        sum((dec(s["limite_efetivo"]) for s in com_limite), ZERO)
        if com_limite
        else None
    )
    saldo_somado = (
        sum(
            (max(ZERO, dec(s["limite_efetivo"]) - dec(s["valor_consumido"])) for s in com_limite),
            ZERO,
        )
        if com_limite
        else None
    )
    # Teto mensal do tipo (ajuste da competência ou limite padrão): quando
    # configurado, é o limitador geral — o bloqueio é preventivo, antes de
    # autorizar qualquer valor que o saldo do tipo não consiga pagar.
    limite_tipo = limite_tipo_efetivo(db, tipo, competencia)
    bloqueado_pelo_tipo = bool(
        limite_tipo is not None and consumido >= limite_tipo
    )
    if limite_tipo is not None:
        limite_efetivo_tipo = limite_tipo
        saldo_tipo = max(ZERO, limite_tipo - consumido)
    else:
        limite_efetivo_tipo = limite_somado
        saldo_tipo = saldo_somado
    # Só fica "sem saldo" quando o teto do tipo esgotou ou quando todo
    # laboratório permitido tem limite e já o esgotou; se algum permitido
    # estiver ilimitado (e sem teto do tipo), ainda há como lançar.
    bloqueado = bloqueado_pelo_tipo or (bool(permitidos) and all(
        s["limite_efetivo"] is not None and s["bloqueado"] for s in permitidos
    ))
    limites = limites_competencia(db, int(tipo.id), competencia)

    # Usuário comum (não admin): quando o limite de um laboratório/tipo foi
    # atingido, os valores (limite, consumido, saldo e ajustes) saem da
    # resposta — resta apenas o sinalizador ``bloqueado`` para a tela mostrar
    # o aviso genérico. Laboratórios não bloqueados mantêm seus valores.
    limite_padrao_out: Any = tipo.limite_padrao_mensal
    limite_efetivo_out: Any = limite_efetivo_tipo
    valor_consumido_out: Any = consumido
    saldo_out: Any = saldo_tipo
    if ocultar_valores_bloqueados:
        labs_bloqueados = {
            int(s["laboratorio_id"])
            for s in labs_status
            if s["bloqueado"] and s["permitido"]
        }
        for s in labs_status:
            if s["bloqueado"]:
                s["limite_mensal_padrao"] = None
                s["limite_efetivo"] = None
                s["valor_consumido"] = None
                s["saldo_disponivel"] = None
        if labs_bloqueados or bloqueado_pelo_tipo:
            # Os agregados incorporariam o limite/consumo do laboratório
            # bloqueado; com qualquer bloqueio, o tipo não expõe valores.
            limite_efetivo_out = None
            valor_consumido_out = None
            saldo_out = None
            limites = [
                l for l in limites if int(l.laboratorio_id or 0) not in labs_bloqueados
            ]
        if bloqueado:
            limite_padrao_out = None
            limites = []

    return {
        "id": tipo.id,
        "nome": tipo.nome,
        "codigo": tipo.codigo,
        "unidade_saude_id": tipo.unidade_saude_id,
        "unidade_saude_nome": unidade.nome if unidade else "",
        "limite_padrao_mensal": limite_padrao_out,
        "observacoes": tipo.observacoes,
        "ativo": tipo.ativo,
        "competencia": competencia,
        "limite_efetivo": limite_efetivo_out,
        "valor_consumido": valor_consumido_out,
        "saldo_disponivel": saldo_out,
        "bloqueado": bloqueado,
        "laboratorios_permitidos_ids": laboratorios_permitidos_ids(db, int(tipo.id)),
        "laboratorios": labs_status if incluir_detalhes else [],
        "limites": [
            {
                "id": int(l.id),
                "competencia": l.competencia,
                "laboratorio_id": l.laboratorio_id,
                "limite_mensal": l.limite_mensal,
                "atualizado_por": l.atualizado_por,
                "updated_at": l.updated_at,
            }
            for l in limites
        ]
        if incluir_detalhes
        else [],
    }


def listar_tipos_painel(
    db: Session, competencia: str, *, somente_ativos: bool = False
) -> dict[str, Any]:
    intervalo_competencia(competencia)
    stmt = select(LabTipoMarcacaoDireta).order_by(
        LabTipoMarcacaoDireta.nome, LabTipoMarcacaoDireta.id
    )
    if somente_ativos:
        stmt = stmt.where(LabTipoMarcacaoDireta.ativo == True)  # noqa: E712
    tipos = list(db.exec(stmt).all())
    itens = [_serializar_tipo(db, t, competencia) for t in tipos]
    total_limite = sum(
        (dec(i["limite_efetivo"]) for i in itens if i["limite_efetivo"] is not None),
        ZERO,
    )
    total_consumido = sum((dec(i["valor_consumido"]) for i in itens), ZERO)
    total_saldo = sum(
        (dec(i["saldo_disponivel"]) for i in itens if i["saldo_disponivel"] is not None),
        ZERO,
    )
    alertas = db.exec(
        select(func.count(LabAlertaLimite.id)).where(
            LabAlertaLimite.competencia == competencia
        )
    ).one() or 0
    return {
        "competencia": competencia,
        "tipos": itens,
        "total_limite": total_limite,
        "total_consumido": total_consumido,
        "total_saldo": total_saldo,
        "alertas_abertos": int(alertas),
    }


def contexto_usuario(db: Session, user: User | None, competencia: str) -> dict[str, Any]:
    intervalo_competencia(competencia)
    tipos = list(
        db.exec(
            select(LabTipoMarcacaoDireta)
            .where(LabTipoMarcacaoDireta.ativo == True)  # noqa: E712
            .order_by(LabTipoMarcacaoDireta.nome)
        ).all()
    )
    unidade_id = getattr(user, "unidade_saude_id", None) if user else None
    tipos_autorizados: set[int] | None = None
    if (
        user
        and not getattr(user, "is_superuser", False)
        and getattr(user, "restringir_tipos_marcacao_direta", False)
    ):
        from app.services.users import ids_tipos_marcacao_usuario

        tipos_autorizados = set(
            ids_tipos_marcacao_usuario(db, getattr(user, "id", None))
        )
    from app.services.users import ids_unidades_autorizadas_usuario

    unidades_aut = ids_unidades_autorizadas_usuario(db, user) if user else []
    restrito = bool(
        user
        and not getattr(user, "is_superuser", False)
        and tipos_autorizados is None
        and getattr(user, "restringir_psf_unidade_medico", False)
        and unidades_aut
    )
    if tipos_autorizados is not None:
        # Lista explícita da conta governa os tipos disponíveis.
        tipos = [t for t in tipos if int(t.id) in tipos_autorizados]
    elif restrito:
        set_u = set(unidades_aut)
        vinculados = [t for t in tipos if t.unidade_saude_id in set_u]
        # Com verbas configuradas, a unidade só enxerga as suas; se nenhuma
        # estiver vinculada, a tela orienta a Secretaria em vez de liberar tudo.
        tipos = vinculados
    itens = [
        _serializar_tipo(
            db,
            t,
            competencia,
            ocultar_valores_bloqueados=not eh_usuario_admin(user),
        )
        for t in tipos
    ]
    permitidos: set[int] = set()
    for item in itens:
        permitidos.update(int(x) for x in item["laboratorios_permitidos_ids"])
    return {
        "competencia": competencia,
        "tipos": itens,
        "unidade_saude_id": unidade_id,
        "restrito_unidade": restrito,
        "restrito_tipos": tipos_autorizados is not None,
        "laboratorios_permitidos_ids": sorted(permitidos),
    }


def atualizar_matriz_laboratorios(
    db: Session,
    tipo_id: int,
    itens: Iterable[dict[str, Any]],
    usuario_nome: str = "",
) -> list[LabTipoMarcacaoLaboratorio]:
    tipo = obter_tipo(db, tipo_id, para_atualizar=True)
    existentes = {
        int(c.laboratorio_id): c
        for c in db.exec(
            select(LabTipoMarcacaoLaboratorio).where(
                LabTipoMarcacaoLaboratorio.tipo_marcacao_id == tipo_id
            )
        ).all()
    }
    vistos: set[int] = set()
    for item in itens:
        lab_id = int(item["laboratorio_id"])
        if not db.get(Laboratorio, lab_id):
            raise HTTPException(404, f"Laboratório #{lab_id} não encontrado.")
        vistos.add(lab_id)
        cfg = existentes.get(lab_id)
        if cfg is None:
            cfg = LabTipoMarcacaoLaboratorio(
                tipo_marcacao_id=tipo_id,
                laboratorio_id=lab_id,
                permitido=bool(item.get("permitido", True)),
                limite_mensal_padrao=(
                    dec(item["limite_mensal_padrao"])
                    if item.get("limite_mensal_padrao") is not None
                    else None
                ),
            )
        else:
            cfg.permitido = bool(item.get("permitido", True))
            cfg.limite_mensal_padrao = (
                dec(item["limite_mensal_padrao"])
                if item.get("limite_mensal_padrao") is not None
                else None
            )
        db.add(cfg)
    for lab_id, cfg in existentes.items():
        if lab_id not in vistos:
            db.delete(cfg)
    db.add(tipo)
    db.commit()
    return list(
        db.exec(
            select(LabTipoMarcacaoLaboratorio).where(
                LabTipoMarcacaoLaboratorio.tipo_marcacao_id == tipo_id
            )
        ).all()
    )


def definir_limite_competencia(
    db: Session,
    tipo_id: int,
    competencia: str,
    limite: Decimal | float | str | None,
    *,
    laboratorio_id: int | None = None,
    usuario_nome: str = "",
) -> LabTipoMarcacaoLimite | None:
    """Define/remove o ajuste do mês. ``limite=None`` volta ao padrão."""
    intervalo_competencia(competencia)
    obter_tipo(db, tipo_id, para_atualizar=True)
    if laboratorio_id is not None:
        obter_laboratorio(db, laboratorio_id)
    ajuste = db.exec(
        select(LabTipoMarcacaoLimite).where(
            LabTipoMarcacaoLimite.tipo_marcacao_id == tipo_id,
            LabTipoMarcacaoLimite.competencia == competencia,
            LabTipoMarcacaoLimite.laboratorio_id == laboratorio_id,
        )
    ).first()
    if limite is None:
        if ajuste:
            db.delete(ajuste)
            db.commit()
        return None
    valor = dec(limite)
    if valor < ZERO:
        raise HTTPException(400, "O limite mensal não pode ser negativo.")
    if ajuste is None:
        ajuste = LabTipoMarcacaoLimite(
            tipo_marcacao_id=tipo_id,
            laboratorio_id=laboratorio_id,
            competencia=competencia,
            limite_mensal=valor,
            atualizado_por=usuario_nome,
        )
    else:
        ajuste.limite_mensal = valor
        ajuste.atualizado_por = usuario_nome
    db.add(ajuste)
    db.commit()
    db.refresh(ajuste)

    # Ao reduzir o teto abaixo do já consumido, avisa os administradores.
    tipo = db.get(LabTipoMarcacaoDireta, tipo_id)
    if tipo is not None and valor > ZERO:
        consumido = consumo_tipo(
            db, tipo_id, competencia, laboratorio_id=laboratorio_id
        )
        if consumido >= valor:
            escopo = "laboratorio" if laboratorio_id is not None else "tipo"
            if registrar_alerta_limite(
                db,
                tipo=tipo,
                laboratorio_id=laboratorio_id,
                competencia=competencia,
                escopo=escopo,
                limite=valor,
                consumido=consumido,
            ):
                db.commit()
    return ajuste


# ---------------------------------------------------------------------------
# Unificação dos tipos de marcação direta em tfd_tipos_fila
# ---------------------------------------------------------------------------
TIPO_FILA_MARCACAO_DIRETA = "MARCACAO_DIRETA"


def _localizar_tipo_fila_marcacao(
    db: Session, *, nome: str = "", codigo: str = ""
) -> TipoFila | None:
    """Localiza o TipoFila espelho de um tipo de marcação direta.

    Prioriza a categoria MARCACAO_DIRETA, mas aceita um registro homônimo
    (mesmo nome/código) para adotá-lo e evitar violação de unicidade do nome.
    """
    nome_limpo = (nome or "").strip()
    codigo_limpo = (codigo or "").strip()[:10]
    conds = []
    if nome_limpo:
        conds.append(func.lower(TipoFila.nome) == nome_limpo.lower())
    if codigo_limpo:
        conds.append(func.lower(TipoFila.codigo) == codigo_limpo.lower())
    if not conds:
        return None

    marcacao = db.exec(
        select(TipoFila).where(
            TipoFila.tipo_fila == TIPO_FILA_MARCACAO_DIRETA, or_(*conds)
        )
    ).first()
    if marcacao is not None:
        return marcacao
    return db.exec(select(TipoFila).where(or_(*conds))).first()


def _sincronizar_tipo_fila_marcacao(
    db: Session,
    tipo: LabTipoMarcacaoDireta,
    *,
    nome_anterior: str = "",
    commit: bool = True,
) -> TipoFila:
    """Cria/atualiza o TipoFila (tfd_tipos_fila) correspondente ao tipo direto."""
    nome_novo = (tipo.nome or "").strip()[:80]
    codigo_novo = (tipo.codigo or "").strip()[:10]

    alvo = None
    if nome_anterior:
        alvo = _localizar_tipo_fila_marcacao(db, nome=nome_anterior)
    if alvo is None:
        alvo = _localizar_tipo_fila_marcacao(db, nome=nome_novo, codigo=codigo_novo)

    if alvo is None:
        alvo = TipoFila(
            codigo=codigo_novo,
            nome=nome_novo,
            tipo_fila=TIPO_FILA_MARCACAO_DIRETA,
            ativo=bool(tipo.ativo),
        )
    else:
        alvo.codigo = codigo_novo
        alvo.nome = nome_novo
        alvo.tipo_fila = TIPO_FILA_MARCACAO_DIRETA
        alvo.ativo = bool(tipo.ativo)

    db.add(alvo)
    if commit:
        db.commit()
        db.refresh(alvo)
    return alvo


def sincronizar_tipos_marcacao_direta_tfd(db: Session) -> dict[str, int]:
    """Backfill idempotente de todos os tipos de marcação direta em tfd_tipos_fila.

    Retorna contadores de criação/atualização para log e testes. Não remove
    registros; apenas garante o espelho com ``tipo_fila=MARCACAO_DIRETA``.
    """
    criados = 0
    atualizados = 0
    tipos = list(db.exec(select(LabTipoMarcacaoDireta)).all())
    for tipo in tipos:
        antes = _localizar_tipo_fila_marcacao(
            db, nome=(tipo.nome or "").strip(), codigo=(tipo.codigo or "").strip()
        )
        _sincronizar_tipo_fila_marcacao(db, tipo, commit=False)
        if antes is None:
            criados += 1
        else:
            atualizados += 1
    if criados or atualizados:
        db.commit()
    return {"criados": criados, "atualizados": atualizados, "total": len(tipos)}


def criar_tipo(db: Session, dados: Any) -> LabTipoMarcacaoDireta:
    codigo = (dados.codigo or "").strip().upper().replace(" ", "_")
    if not codigo:
        raise HTTPException(400, "Informe o código do tipo de marcação direta.")
    duplicado = db.exec(
        select(LabTipoMarcacaoDireta).where(
            func.upper(LabTipoMarcacaoDireta.codigo) == codigo
        )
    ).first()
    if duplicado:
        raise HTTPException(409, f"Já existe um tipo de marcação com o código '{codigo}'.")
    if dados.unidade_saude_id is not None:
        from app.models.cadastros_saude import UnidadeSaude

        if not db.get(UnidadeSaude, dados.unidade_saude_id):
            raise HTTPException(404, "Unidade de saúde não encontrada.")
    tipo = LabTipoMarcacaoDireta(
        nome=dados.nome.strip(),
        codigo=codigo,
        unidade_saude_id=dados.unidade_saude_id,
        limite_padrao_mensal=(
            dec(dados.limite_padrao_mensal)
            if dados.limite_padrao_mensal is not None
            else None
        ),
        observacoes=(dados.observacoes or "").strip(),
        ativo=bool(dados.ativo),
    )
    db.add(tipo)
    db.commit()
    db.refresh(tipo)
    # Espelha em tfd_tipos_fila (categoria MARCACAO_DIRETA) de forma idempotente.
    _sincronizar_tipo_fila_marcacao(db, tipo)
    return tipo


def atualizar_tipo(db: Session, tipo_id: int, dados: Any) -> LabTipoMarcacaoDireta:
    tipo = obter_tipo(db, tipo_id, para_atualizar=True)
    nome_anterior = (tipo.nome or "").strip()
    codigo = (dados.codigo or "").strip().upper().replace(" ", "_")
    duplicado = db.exec(
        select(LabTipoMarcacaoDireta).where(
            func.upper(LabTipoMarcacaoDireta.codigo) == codigo,
            LabTipoMarcacaoDireta.id != tipo_id,
        )
    ).first()
    if duplicado:
        raise HTTPException(409, f"Já existe um tipo de marcação com o código '{codigo}'.")
    if dados.unidade_saude_id is not None:
        from app.models.cadastros_saude import UnidadeSaude

        if not db.get(UnidadeSaude, dados.unidade_saude_id):
            raise HTTPException(404, "Unidade de saúde não encontrada.")
    tipo.nome = dados.nome.strip()
    tipo.codigo = codigo
    tipo.unidade_saude_id = dados.unidade_saude_id
    tipo.limite_padrao_mensal = (
        dec(dados.limite_padrao_mensal)
        if dados.limite_padrao_mensal is not None
        else None
    )
    tipo.observacoes = (dados.observacoes or "").strip()
    tipo.ativo = bool(dados.ativo)
    from datetime import datetime

    tipo.updated_at = datetime.utcnow()
    db.add(tipo)
    db.commit()
    db.refresh(tipo)
    # Mantém o TipoFila espelho sincronizado, inclusive em renomeações.
    _sincronizar_tipo_fila_marcacao(db, tipo, nome_anterior=nome_anterior)
    return tipo


def excluir_tipo(db: Session, tipo_id: int) -> LabTipoMarcacaoDireta:
    """Desativação lógica do tipo de marcação direta e do TipoFila espelho.

    Preserva lançamentos/alertas históricos; nunca apaga registros com uso.
    """
    tipo = obter_tipo(db, tipo_id, para_atualizar=True)
    tipo.ativo = False
    db.add(tipo)
    db.commit()
    db.refresh(tipo)
    espelho = _localizar_tipo_fila_marcacao(
        db, nome=(tipo.nome or "").strip(), codigo=(tipo.codigo or "").strip()
    )
    if espelho is not None:
        espelho.ativo = False
        db.add(espelho)
        db.commit()
    return tipo


def localizar_tipo_fila_espelho(
    db: Session, *, nome: str = "", codigo: str = ""
) -> TipoFila | None:
    """Wrapper público para localizar o TipoFila espelho de um tipo de marcação direta."""
    return _localizar_tipo_fila_marcacao(db, nome=nome, codigo=codigo)


@dataclass(frozen=True)
class FiltroExamesTipo:
    """Regra efetiva de exames permitidos para uma fila/tipo de lançamento."""

    tem_restricao: bool
    codigos: frozenset[str] = frozenset()
    prefixos: tuple[str, ...] = ()
    excluir_prefixos: tuple[str, ...] = ()
    adicionais: frozenset[str] = frozenset()
    nome_exibicao: str = ""
    origem: str = ""  # "lista" | "prefixos" | "global" | ""

    def permite(self, codigo: str | None) -> bool:
        cod = (codigo or "").strip()
        if not self.tem_restricao:
            return True
        if not cod:
            return False
        # Exames vinculados explicitamente ao serviço sempre são liberados,
        # mesmo quando não casam com os prefixos SIGTAP da fila (ex.: exames
        # locais sem código SIGTAP cadastrados com código 99...).
        if cod in self.adicionais:
            return True
        if self.codigos:
            return cod in self.codigos
        if self.prefixos:
            if any(cod.startswith(p) for p in self.excluir_prefixos):
                return False
            return any(cod.startswith(p) for p in self.prefixos)
        # Lista configurada vazia: nenhum exame liberado.
        return False


def _parse_prefixos(raw: str | None) -> tuple[str, ...]:
    import re

    return tuple(
        p for p in re.split(r"[,;\s]+", (raw or "").strip()) if p
    )


def _parse_codigos_vinculados(raw: str | None) -> frozenset[str]:
    """Códigos de exames liberados explicitamente no serviço (JSON ou CSV)."""
    texto = (raw or "").strip()
    if not texto:
        return frozenset()
    if texto.startswith("["):
        try:
            parsed = json.loads(texto)
            if isinstance(parsed, list):
                return frozenset(
                    str(item).strip() for item in parsed if str(item).strip()
                )
        except Exception:
            pass
    return frozenset(p for p in re.split(r"[,;\s]+", texto) if p)


def _codigos_locais_laboratoriais_permitidos(
    db: Session, candidatos: Iterable[str | None]
) -> frozenset[str]:
    """Exames locais de laboratório (código 99...) liberados no contexto informado.

    Exames como CA 15-3, CA 19-9 e D-Dímero não existem na tabela SIGTAP
    oficial e, por isso, nunca estão nas listas de códigos por fila. Para que
    continuem lançáveis pelo contrato local, liberamos os procedimentos com
    código local (``99...``) do grupo laboratorial quando:

    - o exame não tem fila restrita (``tipos_fila_permitidos`` vazio); ou
    - a fila atual está entre as filas permitidas do exame.

    Deslocamentos TFD também usam códigos 99..., mas têm de-para 0803... e não
    são exames de sangue; ficam de fora.

    A comparação é normalizada (sem acentos/caixa) e tolera o nome curto da
    fila dentro do nome completo, ex.: ``SECRETARIA`` em ``EX. LAB. SECRETARIA``.
    """
    candidatos_norm = {
        _normalizar_nome_fila(c) for c in candidatos if (c or "").strip()
    }

    locais = db.exec(
        select(SigtapProcedimento).where(SigtapProcedimento.codigo.like("99%"))
    ).all()

    liberados: set[str] = set()
    for proc in locais:
        codigo = (proc.codigo or "").strip()
        if not codigo:
            continue

        mapa = (proc.codigo_faturamento_sigtap or "").strip()
        descricao = (proc.descricao or "").strip().upper()
        # Deslocamento TFD não é exame laboratorial.
        if mapa.startswith("0803") or descricao.startswith("DESLOCAMENTO"):
            continue

        # Somente grupo laboratorial (02) ou códigos locais legados (99).
        if (proc.grupo_codigo or "") not in ("02", "99") and (
            proc.subgrupo_codigo or ""
        ) != "0202":
            continue

        permitidas = [
            _normalizar_nome_fila(nome)
            for nome in re.split(r"[,;]+", proc.tipos_fila_permitidos or "")
            if (nome or "").strip()
        ]
        if not permitidas or not candidatos_norm:
            liberados.add(codigo)
            continue

        if any(
            per == cand or per in cand or cand in per
            for per in permitidas
            for cand in candidatos_norm
        ):
            liberados.add(codigo)

    return frozenset(liberados)


def resolver_filtro_exames_tipo_lancamento(
    db: Session,
    *,
    tipo_marcacao_id: int | None = None,
    tipo_fila_nome: str | None = None,
    tipo_fila_id: int | None = None,
) -> FiltroExamesTipo:
    """Resolve a regra de exames de uma fila/tipo de lançamento.

    Precedência:
    1. lista explícita em ``SystemSettings.exames_por_tipo_fila_json``
       (inclusive lista vazia = nenhum exame liberado);
    2. prefixos/regras do ``TipoFila`` (``prefixos_sigtap`` e
       ``excluir_prefixos_sigtap``);
    3. catálogo global ``exames_habilitados_sigtap``.
    """
    import json
    from app.models.settings import SystemSettings

    candidatos: list[str] = []
    nome_exibicao = (tipo_fila_nome or "").strip()
    fila_obj: TipoFila | None = None

    if tipo_fila_id:
        fila_obj = db.get(TipoFila, int(tipo_fila_id))
        if fila_obj is None:
            raise HTTPException(404, "Fila/tipo de serviço não encontrado.")
        nome = (fila_obj.nome or "").strip()
        if nome:
            candidatos.append(nome)
            if not nome_exibicao:
                nome_exibicao = nome

    if tipo_marcacao_id:
        tp = db.get(LabTipoMarcacaoDireta, int(tipo_marcacao_id))
        if tp:
            nome_tp = (tp.nome or "").strip()
            if nome_tp and nome_tp not in candidatos:
                candidatos.append(nome_tp)
                if not nome_exibicao:
                    nome_exibicao = nome_tp
            espelho = _localizar_tipo_fila_marcacao(
                db, nome=nome_tp, codigo=(tp.codigo or "").strip()
            )
            if espelho:
                fila_obj = fila_obj or espelho
                nome_esp = (espelho.nome or "").strip()
                if nome_esp and nome_esp not in candidatos:
                    candidatos.append(nome_esp)

    if tipo_fila_nome and tipo_fila_nome.strip():
        nome = tipo_fila_nome.strip()
        if nome not in candidatos:
            candidatos.append(nome)
        if fila_obj is None:
            fila_obj = db.exec(
                select(TipoFila).where(func.lower(TipoFila.nome) == nome.lower())
            ).first()
            if fila_obj is None:
                fila_obj = db.exec(
                    select(TipoFila).where(
                        func.lower(TipoFila.codigo) == nome.lower()
                    )
                ).first()

    cfg = db.get(SystemSettings, 1)
    mapa_filas: dict = {}
    vinculados: frozenset[str] = (
        _parse_codigos_vinculados(
            getattr(fila_obj, "procedimentos_vinculados", "")
        )
        if fila_obj is not None
        else frozenset()
    )
    # Exames locais de laboratório (99..., sem SIGTAP) não estão nas listas
    # oficiais por fila. Eles entram como adicionais para continuarem
    # lançáveis pelo contrato local, sem virar código de faturamento SUS.
    locais_lab = _codigos_locais_laboratoriais_permitidos(
        db, [*candidatos, nome_exibicao]
    )
    adicionais_locais = vinculados | locais_lab
    if cfg:
        try:
            parsed = json.loads(
                getattr(cfg, "exames_por_tipo_fila_json", "{}") or "{}"
            )
            if isinstance(parsed, dict):
                mapa_filas = parsed
        except Exception:
            mapa_filas = {}

    if mapa_filas and candidatos:
        cand_upper = [c.upper() for c in candidatos if c]
        chave_match = None
        for cu in cand_upper:
            for k in mapa_filas:
                if str(k).strip().upper() == cu:
                    chave_match = k
                    break
            if chave_match is not None:
                break
        if chave_match is None:
            for cu in cand_upper:
                for k in mapa_filas:
                    ku = str(k).strip().upper()
                    if ku and (cu in ku or ku in cu):
                        chave_match = k
                        break
                if chave_match is not None:
                    break
        if chave_match is not None:
            cods = mapa_filas.get(chave_match)
            if isinstance(cods, list):
                permitidos = frozenset(
                    str(c).strip() for c in cods if str(c).strip()
                )
                return FiltroExamesTipo(
                    tem_restricao=True,
                    codigos=permitidos,
                    # Lista vazia = nenhum exame liberado; nesse caso não
                    # incluímos nem os locais. Com lista real, os exames
                    # locais do contrato continuam disponíveis.
                    adicionais=(
                        adicionais_locais if permitidos else vinculados
                    ),
                    nome_exibicao=nome_exibicao or str(chave_match),
                    origem="lista",
                )

    if fila_obj is not None:
        prefixos = _parse_prefixos(getattr(fila_obj, "prefixos_sigtap", ""))
        excluir = _parse_prefixos(
            getattr(fila_obj, "excluir_prefixos_sigtap", "")
        )
        if prefixos:
            return FiltroExamesTipo(
                tem_restricao=True,
                prefixos=prefixos,
                excluir_prefixos=excluir,
                adicionais=adicionais_locais,
                nome_exibicao=nome_exibicao or (fila_obj.nome or ""),
                origem="prefixos",
            )

    if cfg:
        raw_habilitados = getattr(cfg, "exames_habilitados_sigtap", "") or ""
        codigos_globais = frozenset(
            c.strip() for c in raw_habilitados.split(",") if c.strip()
        )
        if codigos_globais:
            return FiltroExamesTipo(
                tem_restricao=True,
                codigos=codigos_globais,
                adicionais=adicionais_locais,
                nome_exibicao=nome_exibicao or "Catálogo Geral",
                origem="global",
            )

    return FiltroExamesTipo(tem_restricao=False, nome_exibicao=nome_exibicao)


def resolver_codigos_autorizados_tipo_lancamento(
    db: Session,
    *,
    tipo_marcacao_id: int | None = None,
    tipo_fila_nome: str | None = None,
    tipo_fila_id: int | None = None,
) -> tuple[bool, set[str], str]:
    """Compatibilidade: retorna ``(tem_restricao, codigos, nome_exibicao)``.

    Em regras por prefixo, expande os prefixos para os códigos existentes no
    catálogo SIGTAP carregado.
    """
    filtro = resolver_filtro_exames_tipo_lancamento(
        db,
        tipo_marcacao_id=tipo_marcacao_id,
        tipo_fila_nome=tipo_fila_nome,
        tipo_fila_id=tipo_fila_id,
    )
    if not filtro.tem_restricao:
        return False, set(), filtro.nome_exibicao
    if filtro.codigos or filtro.adicionais:
        return (
            True,
            set(filtro.codigos) | set(filtro.adicionais),
            filtro.nome_exibicao,
        )
    codigos = {
        (cod or "").strip()
        for cod in db.exec(select(SigtapProcedimento.codigo)).all()
        if cod and filtro.permite(cod)
    }
    return True, codigos, filtro.nome_exibicao


def validar_exames_autorizados_tipo_lancamento(
    db: Session,
    sigtap_ids: list[int] | set[int],
    *,
    tipo_marcacao_id: int | None = None,
    tipo_fila_nome: str | None = None,
    tipo_fila_id: int | None = None,
) -> None:
    """Bloqueia no backend qualquer exame não autorizado para o tipo de lançamento."""
    ids_limpos = [int(sid) for sid in sigtap_ids if sid]
    if not ids_limpos:
        return

    filtro = resolver_filtro_exames_tipo_lancamento(
        db,
        tipo_marcacao_id=tipo_marcacao_id,
        tipo_fila_nome=tipo_fila_nome,
        tipo_fila_id=tipo_fila_id,
    )
    if not filtro.tem_restricao:
        return

    procs = list(
        db.exec(
            select(SigtapProcedimento).where(SigtapProcedimento.id.in_(ids_limpos))
        ).all()
    )
    nao_autorizados = [
        f"{p.codigo} ({p.descricao})"
        for p in procs
        if not filtro.permite(p.codigo)
    ]
    if nao_autorizados:
        ctx = f" '{filtro.nome_exibicao}'" if filtro.nome_exibicao else ""
        raise HTTPException(
            422,
            f"Exame(s) não autorizado(s) para o tipo de lançamento{ctx}: "
            f"{', '.join(nao_autorizados[:5])}.",
        )


def _normalizar_nome_fila(valor: str | None) -> str:
    """Normaliza nome de fila para comparação sem caixa, acento ou espaços extras."""
    texto = unicodedata.normalize("NFKD", (valor or "").strip())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texto).strip().upper()


def _codigo_local_tfd(codigo: str | None) -> bool:
    """Código local/legado que não é um código SIGTAP de 10 dígitos."""
    cod = (codigo or "").strip()
    return bool(cod) and (
        cod.startswith("99") or not (len(cod) == 10 and cod.isdigit())
    )


def _fila_catalogo_compativel(
    proc: ProcedimentoCatalogo,
    fila: TipoFila | None,
    nome_fila: str | None,
) -> bool:
    """Verifica se o procedimento do catálogo pertence à fila resolvida.

    Prefere ``fila_id`` quando preenchido. No caso legado (sem id), compara o
    ``tipo_fila`` textual de forma normalizada e também pelo nome canônico
    (ex.: USG/ULTRASSONOGRAFIA, RNM/RESSONÂNCIA MAGNÉTICA).
    """
    if fila is not None and getattr(proc, "fila_id", None):
        try:
            return int(proc.fila_id) == int(fila.id)
        except (TypeError, ValueError):
            return False

    proc_tipo = getattr(proc, "tipo_fila", "") or ""
    alvo = nome_fila or (getattr(fila, "nome", "") if fila is not None else "")
    proc_norm = _normalizar_nome_fila(proc_tipo)
    alvo_norm = _normalizar_nome_fila(alvo)
    if not proc_norm or not alvo_norm:
        return False
    if proc_norm == alvo_norm:
        return True

    from app.services.sigtap_hierarquia import normalizar_tipo_fila

    proc_canonico, _ = normalizar_tipo_fila(proc_tipo)
    alvo_canonico, _ = normalizar_tipo_fila(alvo)
    return (
        bool(proc_canonico)
        and _normalizar_nome_fila(proc_canonico)
        == _normalizar_nome_fila(alvo_canonico)
    )


def validar_codigo_exame_autorizado_fila_tfd(
    db: Session,
    *,
    codigo_procedimento: str | None,
    tipo_fila_nome: str | None,
    fila_id: int | None = None,
    tipo_marcacao_id: int | None = None,
) -> None:
    """Valida código SIGTAP no lançamento da fila TFD.

    A regra é resolvida por ``fila_id`` (preferencial), nome/tipo de fila e
    tipo de marcação direta. Só bloqueia quando existe lista explícita por
    fila ou prefixos configurados no ``TipoFila`` — o catálogo global
    laboratorial não deve bloquear filas TFD não laboratoriais.
    """
    cod = (codigo_procedimento or "").strip()
    tf = (tipo_fila_nome or "").strip()
    if not cod:
        return
    if not tf and not fila_id and not tipo_marcacao_id:
        return

    filtro = resolver_filtro_exames_tipo_lancamento(
        db,
        tipo_fila_nome=tf or None,
        tipo_fila_id=fila_id,
        tipo_marcacao_id=tipo_marcacao_id,
    )
    if not filtro.tem_restricao or filtro.origem not in ("lista", "prefixos"):
        return
    if filtro.permite(cod):
        return

    # Hotfix operacional: códigos locais que aparecem no catálogo da própria
    # fila podem ser lançados mesmo sem vínculo explícito. O faturamento segue
    # protegido, pois o BPA só usa código SIGTAP oficial com de-para aprovado;
    # sem de-para o item é tratado como não faturável e não é exportado.
    if _codigo_local_tfd(cod):
        fila_ref: TipoFila | None = None
        if fila_id:
            try:
                fila_ref = db.get(TipoFila, int(fila_id))
            except (TypeError, ValueError):
                fila_ref = None
        if fila_ref is None and tf:
            fila_ref = db.exec(
                select(TipoFila).where(func.lower(TipoFila.nome) == tf.lower())
            ).first()
            if fila_ref is None:
                fila_ref = db.exec(
                    select(TipoFila).where(func.lower(TipoFila.codigo) == tf.lower())
                ).first()

        nome_ref = (fila_ref.nome if fila_ref is not None else tf) or ""
        procedimentos = db.exec(
            select(ProcedimentoCatalogo).where(
                ProcedimentoCatalogo.codigo == cod,
                ProcedimentoCatalogo.ativo == True,  # noqa: E712
            )
        ).all()
        if any(
            _fila_catalogo_compativel(p, fila_ref, nome_ref)
            for p in procedimentos
        ):
            return

    ctx = f" '{filtro.nome_exibicao}'" if filtro.nome_exibicao else ""
    raise HTTPException(
        422,
        f"Exame '{cod}' não está autorizado para o tipo de fila{ctx}.",
    )
