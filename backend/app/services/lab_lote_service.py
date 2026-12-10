import hashlib
import io
import json
import zipfile
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text
from sqlmodel import Session, and_, func, or_, select

from app.core.datas import hoje_local
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    FilaPsf,
    ItemSolic,
    LabContrato,
    LabFeriadoBloqueio,
    Laboratorio,
    LabLoteArtefato,
    LabLoteItem,
    LabLoteLiberacao,
    LabOrcamentoFila,
    LabOrcamentoMensal,
    LabTipoMarcacaoDireta,
    LabVagaFila,
    SolicitacaoMestre,
    VagaLab,
)
from app.models.cadastros_saude import Medico
from app.models.tfd import Paciente, TipoFila
from app.schemas.lab_fase6 import (
    LabFilaLiberacaoOut,
    LabLoteConsolidarIn,
    LabLoteDiaDistribuicaoOut,
    LabLoteItemOut,
    LabLoteLaboratorioResumoOut,
    LabLoteOut,
    LabLotePreviaIn,
    LabLotePreviaItemOut,
    LabLotePreviaOut,
    LabLotePreviaProcedimento,
    LabOrcamentoIn,
    LabOrcamentoOut,
)
from app.services.export_xlsx import gerar_xlsx
from app.services.geradores import obter_prontuario_real, gerar_protocolo_lab_aleatorio
from app.services.lab_orcamento_fila_service import (
    CENTAVO as CENTAVO_FILA,
    consumo_orcamento_fila,
    money as money_fila,
    resumo_orcamento_fila,
)
from app.services.lab_preparo import determinar_preparo
from app.services.lab_vagas_fila_service import (
    avaliar_dia,
    capacidade_fila_dia,
    ocupar_vaga_fila,
)


# ==============================================================================
# 1. GESTÃO DE ORÇAMENTO MENSAL
# ==============================================================================

def _intervalo_competencia(competencia: str) -> tuple[date, date]:
    ano, mes = (int(p) for p in competencia.split("-")[:2])
    inicio = date(ano, mes, 1)
    if mes == 12:
        proximo = date(ano + 1, 1, 1)
    else:
        proximo = date(ano, mes + 1, 1)
    return inicio, proximo - timedelta(days=1)


def consumo_orcamento_competencia(db: Session, competencia: str) -> float:
    """Soma o gasto real da fila de exames de sangue na competência.

    Inclui tanto as liberações em lote (vinculadas à competência do lote) quanto
    os agendamentos individuais feitos a partir da fila (vinculados à data de
    coleta). É a fonte de verdade do valor consumido exibido na tela.
    """
    de, ate = _intervalo_competencia(competencia)
    filtros_comuns = (
        or_(
            SolicitacaoMestre.status != "cancelado",
            SolicitacaoMestre.status.is_(None),
        ),
        or_(
            ItemSolic.status_auditoria != "removido_laboratorio",
            ItemSolic.status_auditoria.is_(None),
        ),
        (Paciente.eh_teste == False) | (Paciente.eh_teste.is_(None)),  # noqa: E712
    )

    total_lotes = db.exec(
        select(
            func.coalesce(
                func.sum(ItemSolic.quantidade * ItemSolic.valor_unitario_aplicado), 0.0
            )
        )
        .join(SolicitacaoMestre, SolicitacaoMestre.id == ItemSolic.solicitacao_id)
        .join(LabLoteLiberacao, LabLoteLiberacao.id == SolicitacaoMestre.lote_id)
        .join(Paciente, Paciente.id == SolicitacaoMestre.paciente_id, isouter=True)
        .where(
            LabLoteLiberacao.competencia == competencia,
            LabLoteLiberacao.status == "consolidado",
            *filtros_comuns,
        )
    ).one()

    total_individuais = db.exec(
        select(
            func.coalesce(
                func.sum(ItemSolic.quantidade * ItemSolic.valor_unitario_aplicado), 0.0
            )
        )
        .join(SolicitacaoMestre, SolicitacaoMestre.id == ItemSolic.solicitacao_id)
        .join(Paciente, Paciente.id == SolicitacaoMestre.paciente_id, isouter=True)
        .where(
            SolicitacaoMestre.origem_fila_id != None,  # noqa: E711
            SolicitacaoMestre.lote_id == None,  # noqa: E711
            SolicitacaoMestre.data_agendada >= de,
            SolicitacaoMestre.data_agendada <= ate,
            *filtros_comuns,
        )
    ).one()

    return round(float(total_lotes or 0.0) + float(total_individuais or 0.0), 2)


def sincronizar_consumo_orcamento(db: Session, competencia: str) -> LabOrcamentoMensal | None:
    """Recalcula o total consumido na competência a partir dos itens realmente lançados."""
    orc = db.exec(
        select(LabOrcamentoMensal).where(LabOrcamentoMensal.competencia == competencia)
    ).first()
    if not orc:
        return None

    orc.valor_consumido = consumo_orcamento_competencia(db, competencia)
    orc.updated_at = datetime.utcnow()
    db.add(orc)
    db.commit()
    db.refresh(orc)
    return orc


def definir_orcamento_mensal(
    db: Session,
    dados: LabOrcamentoIn,
    usuario_nome: str = "",
) -> LabOrcamentoOut:
    """Define ou atualiza o teto financeiro mensal da competência (AAAA-MM)."""
    comp = dados.competencia.strip()
    orc = db.exec(
        select(LabOrcamentoMensal).where(LabOrcamentoMensal.competencia == comp)
    ).first()

    if not orc:
        orc = LabOrcamentoMensal(
            competencia=comp,
            teto_mensal=round(float(dados.teto_mensal), 2),
            valor_consumido=0.0,
            observacoes=dados.observacoes.strip(),
            atualizado_por=usuario_nome or "Sistema",
        )
        db.add(orc)
        db.commit()
        db.refresh(orc)
    else:
        orc.teto_mensal = round(float(dados.teto_mensal), 2)
        orc.observacoes = dados.observacoes.strip()
        orc.atualizado_por = usuario_nome or orc.atualizado_por
        orc.updated_at = datetime.utcnow()
        db.add(orc)
        db.commit()
        db.refresh(orc)

    sincronizar_consumo_orcamento(db, comp)
    return formatar_orcamento_out(db, orc)


def obter_orcamento_competencia(db: Session, competencia: str) -> LabOrcamentoOut | None:
    """Retorna o orçamento da competência com totais atualizados."""
    orc = db.exec(
        select(LabOrcamentoMensal).where(LabOrcamentoMensal.competencia == competencia.strip())
    ).first()
    if not orc:
        return None
    return formatar_orcamento_out(db, orc)


def listar_orcamentos(db: Session, ano: int | None = None) -> list[LabOrcamentoOut]:
    """Lista todos os orçamentos mensais cadastrados, ordenados decrescente."""
    stmt = select(LabOrcamentoMensal).order_by(LabOrcamentoMensal.competencia.desc())
    if ano:
        stmt = stmt.where(LabOrcamentoMensal.competencia.like(f"{ano}-%"))
    rows = db.exec(stmt).all()
    return [formatar_orcamento_out(db, r) for r in rows]


def formatar_orcamento_out(db: Session, orc: LabOrcamentoMensal) -> LabOrcamentoOut:
    consumido = consumo_orcamento_competencia(db, orc.competencia)
    saldo = max(0.0, round(float(orc.teto_mensal - consumido), 2))
    pct = (
        round((consumido / orc.teto_mensal) * 100, 1)
        if orc.teto_mensal > 0
        else 0.0
    )
    qtd_lotes = (
        db.exec(
            select(func.count(LabLoteLiberacao.id)).where(
                LabLoteLiberacao.competencia == orc.competencia,
                LabLoteLiberacao.status == "consolidado",
            )
        ).one()
        or 0
    )
    return LabOrcamentoOut(
        id=orc.id or 0,
        competencia=orc.competencia,
        teto_mensal=float(orc.teto_mensal),
        valor_consumido=float(consumido),
        saldo_disponivel=float(saldo),
        percentual_consumido=float(pct),
        observacoes=orc.observacoes or "",
        atualizado_por=orc.atualizado_por or "",
        created_at=orc.created_at,
        updated_at=orc.updated_at,
        lotes_count=qtd_lotes,
    )


# ==============================================================================
# 2. MOTOR DE EXTRAÇÃO DE EXAMES E PREÇOS SIGTAP
# ==============================================================================

def extrair_sigtap_ids_fila(fila: FilaPsf) -> list[int]:
    """Extrai IDs do SIGTAP com fallback estruturado (JSON ou observacoes)."""
    if fila.sigtap_ids_json:
        try:
            parsed = json.loads(fila.sigtap_ids_json)
            if isinstance(parsed, list) and parsed:
                return [int(x) for x in parsed if isinstance(x, (int, str)) and str(x).isdigit()]
        except Exception:
            pass

    obs = fila.observacoes or ""
    if "SIGTAP_IDS:" in obs:
        try:
            trecho = obs.split("SIGTAP_IDS:")[1].split("|")[0].strip()
            parsed = json.loads(trecho)
            if isinstance(parsed, list) and parsed:
                return [int(x) for x in parsed if isinstance(x, (int, str)) and str(x).isdigit()]
        except Exception:
            pass

    return []


def calcular_custo_exames_fila(
    db: Session,
    sigtap_ids: list[int],
    cache_procs: dict[int, SigtapProcedimento],
    laboratorio_id: int | None = None,
    data_referencia: date | None = None,
) -> tuple[float, list[LabLotePreviaProcedimento]]:
    """Calcula o custo monetário considerando contrato do laboratório (se houver) ou SIGTAP.

    Usa exatamente a mesma resolução da consolidação (``resolver_preco_procedimento``)
    e a data agendada como referência, arredondando cada valor em ``Decimal``
    HALF_UP. Assim a prévia exibida é idêntica ao valor gravado depois.
    """
    from app.services.lab_contratos_service import money as money_contrato
    from app.services.lab_contratos_service import resolver_preco_procedimento
    from app.services.sigtap_competencia_service import resolver_valor_sigtap_competencia

    procs_out: list[LabLotePreviaProcedimento] = []

    # A fila codifica quantidade repetindo o mesmo sigtap_id. Agrega para que
    # o mesmo exame não seja cobrado/autorizado duas vezes (uma linha com
    # quantidade, em vez de N linhas iguais).
    qtd_por_sid: dict[int, int] = {}
    ordem_sids: list[int] = []
    for sid in sigtap_ids:
        if sid not in qtd_por_sid:
            qtd_por_sid[sid] = 0
            ordem_sids.append(sid)
        qtd_por_sid[sid] += 1

    ids_para_buscar = [sid for sid in ordem_sids if sid not in cache_procs]
    if ids_para_buscar:
        for p in db.exec(select(SigtapProcedimento).where(SigtapProcedimento.id.in_(ids_para_buscar))).all():
            if p.id is not None:
                cache_procs[p.id] = p

    dt_ref = data_referencia or hoje_local()
    custo_total = Decimal("0.00")

    for sid in ordem_sids:
        proc = cache_procs.get(sid)
        if not proc:
            continue
        qtd = qtd_por_sid.get(sid, 1)
        contrato_id: int | None = None
        if laboratorio_id:
            v_un, origem_preco, contrato_id = resolver_preco_procedimento(
                db, laboratorio_id, sid, dt_ref, proc_padrao=proc
            )
        else:
            v_comb = money_contrato(getattr(proc, "valor_combinado", 0.0))
            if v_comb > Decimal("0.00"):
                v_un = float(v_comb)
                origem_preco = "combinado_local"
            else:
                v_sa, v_sp, _ = resolver_valor_sigtap_competencia(
                    db, proc, dt_ref.strftime("%Y-%m")
                )
                v_un = float(money_contrato(v_sa) if v_sa else money_contrato(v_sp))
                origem_preco = "sigtap_padrao"
        v_un_dec = money_contrato(v_un)
        v_total_dec = money_contrato(v_un_dec * int(qtd))
        procs_out.append(
            LabLotePreviaProcedimento(
                sigtap_id=proc.id or sid,
                codigo=proc.codigo,
                descricao=proc.descricao,
                valor_unitario=float(v_un_dec),
                origem_preco=origem_preco,
                quantidade=qtd,
                valor_total=float(v_total_dec),
                contrato_id=contrato_id,
            )
        )
        custo_total += v_total_dec

    return float(money_contrato(custo_total)), procs_out


# ==============================================================================
# 3. CÁLCULO DE PRÉVIA DO LOTE (FILA + ORÇAMENTO + VAGAS + VÁRIOS LABS)
# ==============================================================================

def _resolver_ids_laboratorios(dados: Any) -> list[int]:
    """Aceita o formato antigo (um laboratório) e o novo (vários laboratórios)."""
    ids: list[int] = []
    for raw in getattr(dados, "laboratorio_ids", None) or []:
        try:
            valor = int(raw)
        except (TypeError, ValueError):
            continue
        if valor not in ids:
            ids.append(valor)
    legado = getattr(dados, "laboratorio_id", None)
    if legado:
        valor = int(legado)
        if valor not in ids:
            ids.insert(0, valor)
    return ids


def _carregar_laboratorios(db: Session, ids: list[int]) -> list[Laboratorio]:
    if not ids:
        raise HTTPException(400, "Selecione ao menos um laboratório para liberar os exames.")
    encontrados = {
        int(lab.id): lab
        for lab in db.exec(select(Laboratorio).where(Laboratorio.id.in_(ids))).all()
        if lab.id is not None
    }
    faltando = [str(i) for i in ids if i not in encontrados]
    if faltando:
        raise HTTPException(400, f"Laboratório(s) não encontrado(s): {', '.join(faltando)}.")
    inativos = [lab.nome for lab in encontrados.values() if not lab.ativo]
    if inativos:
        raise HTTPException(400, f"Laboratório(s) inativo(s): {', '.join(inativos)}.")
    return [encontrados[i] for i in ids]


# ==============================================================================
# 2.1 TIPO DE FILA DA LIBERAÇÃO (RBAC + LABORATÓRIOS AUTORIZADOS)
# ==============================================================================

def _normalizar_nome_fila(valor: str | None) -> str:
    return (valor or "").strip().upper()


def _resolver_fila_liberacao(
    db: Session, fila_id: int | None, tipo_fila: str | None
) -> TipoFila | None:
    """Resolve o tipo de fila selecionado, aceitando ``fila_id`` ou nome/código."""
    if fila_id is not None:
        fila = db.get(TipoFila, int(fila_id))
        if fila is None:
            raise HTTPException(404, "Tipo de fila selecionado não encontrado.")
        return fila

    nome = (tipo_fila or "").strip()
    if not nome:
        return None

    fila = db.exec(
        select(TipoFila).where(
            func.upper(func.trim(TipoFila.nome)) == _normalizar_nome_fila(nome)
        )
    ).first()
    if fila is None:
        fila = db.exec(
            select(TipoFila).where(
                func.upper(func.trim(TipoFila.codigo)) == _normalizar_nome_fila(nome)
            )
        ).first()
    if fila is None:
        raise HTTPException(404, f"Tipo de fila '{nome}' não encontrado.")
    return fila


def _condicao_pedido_do_tipo_fila(fila: TipoFila):
    """Identifica os pedidos que realmente pertencem ao tipo de fila.

    ``fila_id`` é a fonte de verdade. ``tipo_fila`` textual só é considerado em
    pedidos legados sem vínculo (``fila_id`` nulo), e ``especialidade`` apenas
    quando o pedido legado também não tem ``tipo_fila``. Isso evita que um
    pedido com ``especialidade`` antiga/incorreta seja contado em outra fila
    (ex.: pedido de Rotina aparecendo no teto/prévia de Ginecologia).
    """
    conds = [FilaPsf.fila_id == fila.id]
    nomes = {
        _normalizar_nome_fila(fila.nome),
        _normalizar_nome_fila(fila.codigo),
    }
    for valor in nomes - {""}:
        conds.append(
            and_(
                FilaPsf.fila_id.is_(None),
                or_(
                    func.upper(func.trim(FilaPsf.tipo_fila)) == valor,
                    and_(
                        func.trim(FilaPsf.tipo_fila) == "",
                        func.upper(func.trim(FilaPsf.especialidade)) == valor,
                    ),
                ),
            )
        )
    return or_(*conds)


def _condicao_pedido_do_tipo_fila_confere(fila: FilaPsf, tipo: TipoFila) -> bool:
    """Mesma regra da condição SQL, aplicada em memória a um pedido já carregado."""
    if fila.fila_id is not None and tipo.id is not None:
        return int(fila.fila_id) == int(tipo.id)
    alvo = {
        _normalizar_nome_fila(tipo.nome),
        _normalizar_nome_fila(tipo.codigo),
    } - {""}
    tipo_txt = _normalizar_nome_fila(getattr(fila, "tipo_fila", ""))
    if tipo_txt:
        return tipo_txt in alvo
    return _normalizar_nome_fila(getattr(fila, "especialidade", "")) in alvo


def _tipo_marcacao_espelho(db: Session, fila: TipoFila) -> LabTipoMarcacaoDireta | None:
    """Localiza a configuração de marcação direta espelhada pelo tipo de fila."""
    conds = []
    nome = _normalizar_nome_fila(fila.nome)
    codigo = _normalizar_nome_fila(fila.codigo)
    if nome:
        conds.append(func.upper(func.trim(LabTipoMarcacaoDireta.nome)) == nome)
    if codigo:
        conds.append(func.upper(func.trim(LabTipoMarcacaoDireta.codigo)) == codigo)
    if not conds:
        return None
    return db.exec(select(LabTipoMarcacaoDireta).where(or_(*conds))).first()


def laboratorios_permitidos_tipo_fila(db: Session, fila: TipoFila) -> list[Laboratorio]:
    """Laboratórios autorizados para o tipo de fila.

    Quando existe matriz de marcação direta espelhada, aplica exatamente as
    restrições já cadastradas nela. Sem espelho, mantém o comportamento legado:
    todos os laboratórios ativos podem atender a fila.
    """
    tipo = _tipo_marcacao_espelho(db, fila)
    if tipo is not None and tipo.id is not None:
        from app.services.marcacao_direta_service import laboratorios_permitidos_ids

        ids = laboratorios_permitidos_ids(db, int(tipo.id))
        if not ids:
            return []
        labs = db.exec(
            select(Laboratorio)
            .where(Laboratorio.id.in_(ids), Laboratorio.ativo == True)  # noqa: E712
            .order_by(Laboratorio.nome)
        ).all()
        return list(labs)

    return list(
        db.exec(
            select(Laboratorio)
            .where(Laboratorio.ativo == True)  # noqa: E712
            .order_by(Laboratorio.nome)
        ).all()
    )


def _validar_laboratorios_tipo_fila(
    db: Session, fila: TipoFila | None, laboratorios: list[Laboratorio]
) -> None:
    if fila is None:
        return
    permitidos = {
        int(lab.id)
        for lab in laboratorios_permitidos_tipo_fila(db, fila)
        if lab.id is not None
    }
    for lab in laboratorios:
        if int(lab.id) not in permitidos:  # type: ignore[arg-type]
            raise HTTPException(
                400,
                f"O laboratório '{lab.nome}' não está autorizado para a fila "
                f"'{fila.nome}'. Selecione apenas os laboratórios permitidos.",
            )


def listar_filas_liberacao(db: Session, usuario: Any = None) -> list[LabFilaLiberacaoOut]:
    """Lista os tipos de fila de exames de sangue permitidos para o usuário.

    A lista já vem filtrada pelo RBAC de tipos de fila do laboratório e traz o
    contador de pendentes por fila e os laboratórios autorizados para cada uma.
    """
    from app.services.users import tipos_fila_lab_autorizados_usuario

    autorizados = tipos_fila_lab_autorizados_usuario(db, usuario)
    stmt = (
        select(TipoFila)
        .where(
            TipoFila.ativo == True,  # noqa: E712
            func.upper(func.trim(TipoFila.tipo_fila)) == "EXAME_LABORATORIAL",
        )
        .order_by(TipoFila.nome)
    )
    if autorizados is not None:
        if not autorizados:
            return []
        stmt = stmt.where(TipoFila.id.in_(autorizados))

    resultado: list[LabFilaLiberacaoOut] = []
    for fila in db.exec(stmt).all():
        if fila.id is None:
            continue
        pendentes = (
            db.exec(
                select(func.count(FilaPsf.id))
                .join(Paciente, FilaPsf.paciente_id == Paciente.id)
                .where(
                    FilaPsf.status == "na_fila",
                    (Paciente.eh_teste == False)  # noqa: E712
                    | (Paciente.eh_teste.is_(None)),
                    _condicao_pedido_do_tipo_fila(fila),
                )
            ).one()
            or 0
        )
        labs = laboratorios_permitidos_tipo_fila(db, fila)
        resultado.append(
            LabFilaLiberacaoOut(
                fila_id=int(fila.id),
                nome=fila.nome,
                codigo=fila.codigo or "",
                pendentes=int(pendentes),
                laboratorio_ids=[int(lab.id) for lab in labs if lab.id is not None],
                laboratorio_nomes=[lab.nome for lab in labs],
            )
        )
    return resultado


def _livres_vaga(vaga: VagaLab | None) -> int:
    if vaga is None:
        return 0
    if (vaga.vagas_diretas_totais or 0) + (vaga.vagas_fila_totais or 0) > 0:
        return max(0, (vaga.vagas_fila_totais or 0) - (vaga.vagas_fila_ocupadas or 0))
    return max(0, (vaga.vagas_totais or 0) - (vaga.vagas_ocupadas or 0))


def _totais_vaga(vaga: VagaLab | None) -> tuple[int, int]:
    if vaga is None:
        return 0, 0
    if (vaga.vagas_diretas_totais or 0) + (vaga.vagas_fila_totais or 0) > 0:
        return vaga.vagas_fila_totais or 0, vaga.vagas_fila_ocupadas or 0
    return vaga.vagas_totais or 0, vaga.vagas_ocupadas or 0


def _montar_slots(
    db: Session,
    laboratorios: list[Laboratorio],
    datas: list[date],
    tipo_fila_id: int | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Cruza laboratórios e dias, devolvendo apenas combinações com vaga livre.

    Quando ``tipo_fila_id`` é informado e existe cota própria da fila
    (``LabVagaFila``) para o laboratório/dia, essa cota é a fonte de verdade da
    capacidade. Sem cota própria, mantém-se a cota legada de ``VagaLab``.
    """
    lab_ids = [int(lab.id) for lab in laboratorios if lab.id is not None]
    feriados = db.exec(
        select(LabFeriadoBloqueio).where(
            LabFeriadoBloqueio.data.in_(datas),
            LabFeriadoBloqueio.bloquear_agendamento == True,  # noqa: E712
            or_(
                LabFeriadoBloqueio.laboratorio_id == None,  # noqa: E711
                LabFeriadoBloqueio.laboratorio_id.in_(lab_ids),
            ),
        )
    ).all()
    feriados_globais = {
        f.data: (f.descricao or "Bloqueio/Feriado")
        for f in feriados
        if f.laboratorio_id is None
    }
    feriados_lab = {
        (int(f.laboratorio_id), f.data): (f.descricao or "Bloqueio/Feriado")
        for f in feriados
        if f.laboratorio_id is not None
    }

    vagas = db.exec(
        select(VagaLab).where(
            VagaLab.laboratorio_id.in_(lab_ids),
            VagaLab.data.in_(datas),
        )
    ).all()
    vagas_map = {(int(v.laboratorio_id), v.data): v for v in vagas}

    slots: list[dict[str, Any]] = []
    ignorados: list[str] = []
    for lab in laboratorios:
        lab_id = int(lab.id)  # type: ignore[arg-type]
        for d in datas:
            motivo_feriado = feriados_globais.get(d) or feriados_lab.get((lab_id, d))
            if motivo_feriado:
                ignorados.append(f"{d.strftime('%d/%m/%Y')} · {lab.nome} (Feriado: {motivo_feriado})")
                continue

            # Cota própria por fila tem precedência sobre a cota legada.
            if tipo_fila_id is not None:
                cap = capacidade_fila_dia(db, lab_id, d, int(tipo_fila_id))
                if cap["configurada"]:
                    # A cota própria só vale em dia útil, sem feriado bloqueante
                    # e com o laboratório em funcionamento.
                    avaliacao = avaliar_dia(db, lab, d)
                    if not avaliacao["valido"]:
                        ignorados.append(
                            f"{d.strftime('%d/%m/%Y')} · {lab.nome} "
                            f"({avaliacao['motivo_bloqueio']})"
                        )
                        continue
                    livres = int(cap["vagas_disponiveis"])
                    if livres <= 0:
                        ignorados.append(
                            f"{d.strftime('%d/%m/%Y')} · {lab.nome} (Vagas da fila esgotadas)"
                        )
                        continue
                    slots.append(
                        {
                            "laboratorio_id": lab_id,
                            "laboratorio_nome": lab.nome,
                            "data": d,
                            "capacidade": livres,
                            "alocados": 0,
                            "vagas_totais": int(cap["vagas_totais"]),
                            "vagas_ocupadas": int(cap["vagas_ocupadas"]),
                            "vaga": vagas_map.get((lab_id, d)),
                        }
                    )
                    continue

            vaga = vagas_map.get((lab_id, d))
            if vaga is None:
                ignorados.append(f"{d.strftime('%d/%m/%Y')} · {lab.nome} (Sem cota cadastrada)")
                continue
            livres = _livres_vaga(vaga)
            if livres <= 0:
                ignorados.append(f"{d.strftime('%d/%m/%Y')} · {lab.nome} (Vagas esgotadas)")
                continue
            totais, ocupadas = _totais_vaga(vaga)
            slots.append(
                {
                    "laboratorio_id": lab_id,
                    "laboratorio_nome": lab.nome,
                    "data": d,
                    "capacidade": livres,
                    "alocados": 0,
                    "vagas_totais": totais,
                    "vagas_ocupadas": ocupadas,
                    "vaga": vaga,
                }
            )
    return slots, ignorados


def _alocar_pacientes(
    db: Session,
    filas: list[FilaPsf],
    laboratorios: list[Laboratorio],
    datas: list[date],
    valor_limite: float,
    cache_procs: dict[int, SigtapProcedimento],
    tipo_fila_id: int | None = None,
) -> dict[str, Any]:
    """Distribui os pacientes entre laboratórios e dias, equilibrando a ocupação.

    A ordem de prioridade clínica/cronológica da fila é preservada. Dentro do
    primeiro dia com vaga, o paciente vai para o laboratório com menos pacientes
    já alocados; quando um laboratório enche, o próximo passa a receber. Assim
    nenhum laboratório ultrapassa sua cota e a carga fica distribuída.
    """
    slots, dias_ignorados = _montar_slots(
        db, laboratorios, datas, tipo_fila_id=tipo_fila_id
    )
    cache_custo: dict[tuple[int, date, tuple[int, ...]], tuple[float, list[LabLotePreviaProcedimento]]] = {}
    selecionados: list[dict[str, Any]] = []
    valor_total = Decimal("0.00")
    valor_limite_dec = money_fila(valor_limite)
    total_exames = 0
    total_filas = len(filas)
    parou_por_vagas = False
    parou_por_orcamento = False
    invalidos = 0
    restantes = 0

    for idx, fila in enumerate(filas):
        sids = extrair_sigtap_ids_fila(fila)
        if not sids:
            invalidos += 1
            continue

        candidatos = [s for s in slots if s["alocados"] < s["capacidade"]]
        if not candidatos:
            parou_por_vagas = True
            restantes = total_filas - idx
            break

        candidatos.sort(key=lambda s: (s["data"], s["alocados"], s["laboratorio_id"]))
        escolhido: dict[str, Any] | None = None
        custo_escolhido = Decimal("0.00")
        procs_escolhidos: list[LabLotePreviaProcedimento] = []
        encontrou_procs = False

        for slot in candidatos:
            chave = (int(slot["laboratorio_id"]), slot["data"], tuple(sids))
            if chave in cache_custo:
                custo, procs = cache_custo[chave]
            else:
                custo, procs = calcular_custo_exames_fila(
                    db,
                    sids,
                    cache_procs,
                    laboratorio_id=int(slot["laboratorio_id"]),
                    data_referencia=slot["data"],
                )
                cache_custo[chave] = (custo, procs)
            if not procs:
                continue
            encontrou_procs = True
            custo_dec = money_fila(custo)
            if valor_total + custo_dec > valor_limite_dec:
                continue
            escolhido = slot
            custo_escolhido = custo_dec
            procs_escolhidos = procs
            break

        if escolhido is None:
            if encontrou_procs:
                parou_por_orcamento = True
                restantes = total_filas - idx
                break
            invalidos += 1
            continue

        escolhido["alocados"] += 1
        selecionados.append(
            {
                "fila": fila,
                "laboratorio_id": int(escolhido["laboratorio_id"]),
                "laboratorio_nome": escolhido["laboratorio_nome"],
                "data_agendada": escolhido["data"],
                "custo": float(custo_escolhido),
                "procedimentos": procs_escolhidos,
            }
        )
        valor_total += custo_escolhido
        total_exames += sum(
            max(1, int(getattr(p, "quantidade", 1) or 1)) for p in procs_escolhidos
        )

    deficit_total = max(0, restantes) if parou_por_vagas else 0
    return {
        "selecionados": selecionados,
        "slots": slots,
        "valor_total": float(money_fila(valor_total)),
        "total_exames": total_exames,
        "tem_deficit_vagas": deficit_total > 0,
        "deficit_total_vagas": deficit_total,
        "parou_por_orcamento": parou_por_orcamento,
        "invalidos": invalidos,
        "dias_ignorados": dias_ignorados,
    }


def _contrato_laboratorio_na_data(
    db: Session, laboratorio_id: int, data_ref: date
) -> LabContrato | None:
    return db.exec(
        select(LabContrato).where(
            LabContrato.laboratorio_id == laboratorio_id,
            LabContrato.status == "ativo",
            LabContrato.data_inicio <= data_ref,
            LabContrato.data_fim >= data_ref,
        )
    ).first()


def _gasto_total_contrato(db: Session, contrato: LabContrato) -> float:
    """Soma o consumo real do contrato, sem depender do campo acumulado do cadastro."""
    total = db.exec(
        select(
            func.coalesce(
                func.sum(ItemSolic.quantidade * ItemSolic.valor_unitario_aplicado), 0.0
            )
        )
        .join(SolicitacaoMestre, SolicitacaoMestre.id == ItemSolic.solicitacao_id)
        .join(Paciente, Paciente.id == SolicitacaoMestre.paciente_id, isouter=True)
        .where(
            SolicitacaoMestre.laboratorio_id == contrato.laboratorio_id,
            SolicitacaoMestre.data_agendada >= contrato.data_inicio,
            SolicitacaoMestre.data_agendada <= contrato.data_fim,
            or_(
                SolicitacaoMestre.status != "cancelado",
                SolicitacaoMestre.status.is_(None),
            ),
            or_(
                ItemSolic.status_auditoria != "removido_laboratorio",
                ItemSolic.status_auditoria.is_(None),
            ),
            (Paciente.eh_teste == False) | (Paciente.eh_teste.is_(None)),  # noqa: E712
        )
    ).one()
    return float(money_fila(total or 0.0))


def _gasto_mes_laboratorio(db: Session, laboratorio_id: int, data_ref: date) -> float:
    inicio = date(data_ref.year, data_ref.month, 1)
    if data_ref.month == 12:
        proximo = date(data_ref.year + 1, 1, 1)
    else:
        proximo = date(data_ref.year, data_ref.month + 1, 1)
    total = db.exec(
        select(
            func.coalesce(
                func.sum(ItemSolic.quantidade * ItemSolic.valor_unitario_aplicado), 0.0
            )
        )
        .join(SolicitacaoMestre, SolicitacaoMestre.id == ItemSolic.solicitacao_id)
        .join(Paciente, Paciente.id == SolicitacaoMestre.paciente_id, isouter=True)
        .where(
            SolicitacaoMestre.laboratorio_id == laboratorio_id,
            SolicitacaoMestre.data_agendada >= inicio,
            SolicitacaoMestre.data_agendada < proximo,
            or_(
                SolicitacaoMestre.status != "cancelado",
                SolicitacaoMestre.status.is_(None),
            ),
            or_(
                ItemSolic.status_auditoria != "removido_laboratorio",
                ItemSolic.status_auditoria.is_(None),
            ),
            (Paciente.eh_teste == False) | (Paciente.eh_teste.is_(None)),  # noqa: E712
        )
    ).one()
    return float(money_fila(total or 0.0))


def calcular_previa_lote(db: Session, dados: LabLotePreviaIn) -> LabLotePreviaOut:
    """Calcula a prévia cruzando fila de exames de sangue, verba e vagas.

    Aceita um ou vários laboratórios. Os pacientes são distribuídos entre
    laboratórios e dias com cota livre, sempre usando o preço do contrato do
    laboratório escolhido (ou o valor combinado/SIGTAP quando não há contrato).
    """
    laboratorios = _carregar_laboratorios(db, _resolver_ids_laboratorios(dados))
    fila_liberacao = _resolver_fila_liberacao(
        db, getattr(dados, "fila_id", None), getattr(dados, "tipo_fila", None)
    )
    _validar_laboratorios_tipo_fila(db, fila_liberacao, laboratorios)

    comp = dados.competencia.strip()
    fila_tipo_id = (
        int(fila_liberacao.id)
        if fila_liberacao is not None and fila_liberacao.id is not None
        else None
    )
    orc = db.exec(
        select(LabOrcamentoMensal).where(LabOrcamentoMensal.competencia == comp)
    ).first()
    saldo_atual_dec = money_fila(0)
    if orc:
        consumido_atual_dec = money_fila(consumo_orcamento_competencia(db, comp))
        saldo_atual_dec = max(
            money_fila(0), money_fila(orc.teto_mensal) - consumido_atual_dec
        )

    # Teto próprio da fila (aditivo): quando configurado, substitui o teto
    # compartilhado apenas no cálculo desta liberação. Sem linha, o
    # comportamento legado de LabOrcamentoMensal é mantido integralmente.
    resumo_fila: dict[str, Any] | None = None
    if fila_tipo_id is not None:
        resumo_fila = resumo_orcamento_fila(db, comp, fila_tipo_id)
    fila_configurada = bool(resumo_fila and resumo_fila["configurado"])
    if fila_configurada and resumo_fila is not None:
        saldo_atual_dec = money_fila(resumo_fila["saldo_disponivel"])
    saldo_atual = float(saldo_atual_dec)

    motivos_bloqueio: list[str] = []
    bloqueado = False

    valor_solicitado_dec = money_fila(dados.valor_limite)
    limite_efetivo_dec = valor_solicitado_dec
    if (fila_configurada or orc) and valor_solicitado_dec > saldo_atual_dec:
        motivos_bloqueio.append(
            f"O valor solicitado (R$ {valor_solicitado_dec:,.2f}) excede o saldo "
            f"disponível no mês (R$ {saldo_atual_dec:,.2f}). O cálculo será limitado ao saldo."
        )
        bloqueado = True
        limite_efetivo_dec = min(limite_efetivo_dec, saldo_atual_dec)
    limite_efetivo = float(limite_efetivo_dec)
    if not orc and not fila_configurada:
        motivos_bloqueio.append(
            f"Nenhuma verba mensal definida para a competência {comp}. "
            "Defina o valor da verba antes de consolidar a liberação."
        )
        bloqueado = True

    datas_brutas = sorted({d for d in dados.datas_agendamento if d >= hoje_local()})
    if not datas_brutas:
        raise HTTPException(400, "Informe ao menos uma data futura válida para agendamento.")

    # Busca a fila pendente em ordem de prioridade clínica e cronológica.
    stmt_fila = (
        select(FilaPsf)
        .join(Paciente, FilaPsf.paciente_id == Paciente.id)
        .where(
            FilaPsf.status == "na_fila",
            (Paciente.eh_teste == False) | (Paciente.eh_teste.is_(None)),  # noqa: E712
        )
        .order_by(
            text("CASE WHEN prioridade = 'urgente' THEN 1 WHEN prioridade = 'alta' THEN 2 ELSE 3 END"),
            func.coalesce(FilaPsf.data_pedido, FilaPsf.data_solicitacao).asc(),
            FilaPsf.id.asc(),
        )
    )
    if dados.unidade_psf and dados.unidade_psf.strip():
        stmt_fila = stmt_fila.where(FilaPsf.unidade_psf.ilike(f"%{dados.unidade_psf.strip()}%"))
    if fila_liberacao is not None:
        stmt_fila = stmt_fila.where(_condicao_pedido_do_tipo_fila(fila_liberacao))

    filas_pendentes = list(db.exec(stmt_fila).all())
    pac_ids = {f.paciente_id for f in filas_pendentes if f.paciente_id}
    pacs_map = (
        {p.id: p for p in db.exec(select(Paciente).where(Paciente.id.in_(pac_ids))).all()}
        if pac_ids
        else {}
    )

    cache_procs: dict[int, SigtapProcedimento] = {}
    resultado = _alocar_pacientes(
        db,
        filas_pendentes,
        laboratorios,
        datas_brutas,
        limite_efetivo,
        cache_procs,
        tipo_fila_id=fila_tipo_id,
    )
    selecionados = resultado["selecionados"]
    valor_acumulado = float(resultado["valor_total"])
    total_exames = int(resultado["total_exames"])
    tem_deficit = bool(resultado["tem_deficit_vagas"])
    deficit_total = int(resultado["deficit_total_vagas"])
    dias_ignorados = list(resultado["dias_ignorados"])

    pacientes_selecionados: list[LabLotePreviaItemOut] = []
    for item in selecionados:
        f: FilaPsf = item["fila"]
        pac = pacs_map.get(f.paciente_id)
        pront = obter_prontuario_real(pac, pac.id if pac else None, db)
        pacientes_selecionados.append(
            LabLotePreviaItemOut(
                fila_id=f.id or 0,
                paciente_id=f.paciente_id,
                paciente_nome=pac.nome if pac else "Paciente não localizado",
                paciente_cpf=getattr(pac, "cpf", "") or "",
                paciente_prontuario=pront,
                data_solicitacao=f.data_solicitacao,
                prioridade=getattr(f, "prioridade", "rotina") or "rotina",
                unidade_psf=(
                    (getattr(f, "unidade_psf", "") or "").strip()
                    or (getattr(pac, "unidade_nome", "") or "").strip()
                    or "Secretaria de Saúde"
                ),
                acs_nome=(getattr(pac, "acs_nome", "") or "").strip(),
                medico_solicitante=f.medico_solicitante or "",
                justificativa=f.justificativa or "",
                laboratorio_id=item["laboratorio_id"],
                laboratorio_nome=item["laboratorio_nome"],
                data_agendada_sugerida=item["data_agendada"],
                procedimentos=item["procedimentos"],
                valor_total=item["custo"],
            )
        )

    if not pacientes_selecionados:
        motivos_bloqueio.append(
            "Nenhum paciente pendente com exames válidos pôde ser alocado nas datas/laboratórios escolhidos."
        )
        bloqueado = True

    if tem_deficit:
        bloqueado = True
        motivos_bloqueio.append(
            f"Faltam vagas para alocar todos os exames selecionados (déficit total de {deficit_total} vaga(s)). "
            "Aumente as cotas de vaga na agenda dos laboratórios ou inclua mais datas para prosseguir."
        )

    if resultado["parou_por_orcamento"] and pacientes_selecionados:
        motivos_bloqueio.append(
            f"A verba disponível (R$ {limite_efetivo:,.2f}) não cobre toda a fila. "
            "A prévia contempla somente os pacientes que cabem no valor definido."
        )

    # Distribuição por laboratório e dia, com o custo real de cada combinação.
    alocados_por_slot: dict[tuple[int, date], list[LabLotePreviaItemOut]] = {}
    for pac in pacientes_selecionados:
        chave = (int(pac.laboratorio_id or 0), pac.data_agendada_sugerida)  # type: ignore[arg-type]
        alocados_por_slot.setdefault(chave, []).append(pac)

    distribuicao_dias: list[LabLoteDiaDistribuicaoOut] = []
    for slot in resultado["slots"]:
        chave = (int(slot["laboratorio_id"]), slot["data"])
        alocados = alocados_por_slot.get(chave, [])
        qtd = len(alocados)
        v_livres = int(slot["capacidade"])
        deficit = max(0, qtd - v_livres)
        distribuicao_dias.append(
            LabLoteDiaDistribuicaoOut(
                data=slot["data"],
                laboratorio_id=int(slot["laboratorio_id"]),
                laboratorio_nome=slot["laboratorio_nome"],
                pacientes_alocados=qtd,
                valor_dia=float(money_fila(sum(money_fila(it.valor_total) for it in alocados))),
                vagas_totais=int(slot["vagas_totais"]),
                vagas_ocupadas=int(slot["vagas_ocupadas"]),
                vagas_livres=v_livres,
                vagas_restantes_apos=max(0, v_livres - qtd),
                deficit=deficit,
                status="deficit" if deficit > 0 else "ok",
            )
        )

    # Resumo por laboratório e validação do contrato usado em cada preço.
    resumo_labs: list[LabLoteLaboratorioResumoOut] = []
    for lab in laboratorios:
        lab_id = int(lab.id)  # type: ignore[arg-type]
        alocados = [p for p in pacientes_selecionados if int(p.laboratorio_id or 0) == lab_id]
        subtotal = float(money_fila(sum(money_fila(p.valor_total) for p in alocados)))
        datas_lab = sorted({p.data_agendada_sugerida for p in alocados if p.data_agendada_sugerida})
        contrato = None
        if datas_lab:
            contrato = _contrato_laboratorio_na_data(db, lab_id, datas_lab[0])
        contrato_numero = contrato.numero_contrato if contrato else ""
        contrato_saldo = None
        contrato_teto = None
        if contrato:
            total_gasto_contrato = _gasto_total_contrato(db, contrato)
            contrato_saldo = float(
                max(
                    money_fila(0),
                    money_fila(contrato.valor_total_contrato) - money_fila(total_gasto_contrato),
                )
            )
            contrato_teto = float(money_fila(contrato.valor_mensal_teto or 0.0))
            if contrato.valor_total_contrato > 0 and money_fila(subtotal) > money_fila(contrato_saldo):
                bloqueado = True
                motivos_bloqueio.append(
                    f"O valor de R$ {subtotal:,.2f} em {lab.nome} excede o saldo do contrato "
                    f"{contrato.numero_contrato} (R$ {contrato_saldo:,.2f})."
                )
            if contrato_teto > 0 and alocados:
                gasto_mes = _gasto_mes_laboratorio(db, lab_id, datas_lab[0])
                if money_fila(gasto_mes) + money_fila(subtotal) > money_fila(contrato_teto):
                    bloqueado = True
                    motivos_bloqueio.append(
                        f"O valor deste lote em {lab.nome} (R$ {subtotal:,.2f}) somado ao gasto "
                        f"do mês (R$ {gasto_mes:,.2f}) ultrapassa o teto mensal do contrato "
                        f"{contrato.numero_contrato} (R$ {contrato_teto:,.2f})."
                    )
        resumo_labs.append(
            LabLoteLaboratorioResumoOut(
                laboratorio_id=lab_id,
                laboratorio_nome=lab.nome,
                pacientes=len(alocados),
                exames=sum(
                    sum(max(1, int(getattr(p, "quantidade", 1) or 1)) for p in item.procedimentos)
                    for item in alocados
                ),
                valor=subtotal,
                datas=datas_lab,
                contrato_numero=contrato_numero,
                contrato_saldo=contrato_saldo,
                contrato_teto_mensal=contrato_teto,
            )
        )

    saldo_apos = (
        float(max(money_fila(0), saldo_atual_dec - money_fila(valor_acumulado)))
        if (orc or fila_configurada)
        else 0.0
    )

    sugestao = ""
    if tem_deficit:
        sugestao = (
            "Acesse 'Vagas e Agenda', abra novas cotas para os dias/laboratórios com déficit "
            "e recalcule a liberação."
        )
    elif not pacientes_selecionados:
        sugestao = "Verifique a 'Fila de exames' para confirmar novas solicitações aguardando agendamento."
    else:
        sugestao = "Verba, contratos e cotas validados. Prossiga para confirmar a distribuição."

    primeiro_lab = laboratorios[0]
    return LabLotePreviaOut(
        competencia=comp,
        fila_id=int(fila_liberacao.id) if fila_liberacao and fila_liberacao.id else None,
        fila_nome=fila_liberacao.nome if fila_liberacao else "",
        laboratorio_id=int(primeiro_lab.id),  # type: ignore[arg-type]
        laboratorio_nome=primeiro_lab.nome,
        laboratorios=resumo_labs,
        valor_solicitado=float(dados.valor_limite),
        valor_consumido_estimado=valor_acumulado,
        saldo_orcamento_atual=saldo_atual,
        saldo_orcamento_apos=saldo_apos,
        total_pacientes_contemplados=len(pacientes_selecionados),
        total_exames_contemplados=total_exames,
        pacientes=pacientes_selecionados,
        distribuicao_dias=distribuicao_dias,
        tem_deficit_vagas=tem_deficit,
        deficit_total_vagas=deficit_total,
        bloqueado=bloqueado,
        motivos_bloqueio=motivos_bloqueio,
        dias_ignorados_sem_vaga=dias_ignorados,
        motivo_dias_ignorados=(
            f"{len(dias_ignorados)} combinação(ões) de laboratório/dia foram ignoradas "
            "por não terem vaga aberta ou por serem feriado/bloqueio."
            if dias_ignorados
            else ""
        ),
        sugestao_acao=sugestao,
    )


# ==============================================================================
# 4. GERAÇÃO DE ARTEFATOS (PDF COMPROVANTES E EXCEL)
# ==============================================================================

def _escape_pdf(text_val: str) -> str:
    """Escapa caracteres especiais para strings em stream PDF."""
    clean = text_val.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    # WinAnsi/Latin-1 cobre os acentos do português; preserva o texto impresso.
    return "".join(c if 32 <= ord(c) <= 255 else "?" for c in clean)


def gerar_pdf_comprovante_bytes(dados: dict) -> bytes:
    """Gera comprovante PDF 1.4 oficial puro (sem bibliotecas nativas externas)."""
    protocolo = dados.get("protocolo", "—")
    pac_nome = dados.get("paciente_nome", "—")
    pac_cpf = dados.get("paciente_cpf", "—")
    pac_cns = dados.get("paciente_cns", "—")
    pac_pront = dados.get("paciente_prontuario", "—")
    dt_agendada = dados.get("data_agendada", "—")
    hora_agendada = dados.get("hora_agendada", "07:00")
    lab_nome = dados.get("laboratorio_nome", "—")
    unidade_psf = dados.get("unidade_psf", "Secretaria de Saúde")
    itens = dados.get("itens", [])
    preparo_lista = dados.get("preparo_instrucoes", [])
    agora_fmt = datetime.now().strftime("%d/%m/%Y %H:%M")

    lines = [
        "BT",
        "/F1 14 Tf",
        "50 800 Td",
        f"({_escape_pdf('MUNICÍPIO DE GUAPÉ - SECRETARIA MUNICIPAL DE SAÚDE')}) Tj",
        "/F1 11 Tf",
        "0 -22 Td",
        f"({_escape_pdf('COMPROVANTE OFICIAL DE AGENDAMENTO DE EXAMES DE SANGUE')}) Tj",
        "/F1 9 Tf",
        "0 -18 Td",
        f"({_escape_pdf(f'Protocolo: {protocolo}   ·   Emitido em: {agora_fmt}')}) Tj",
        "0 -22 Td",
        f"({_escape_pdf('------------------------------------------------------------------------------------------------------------------------')}) Tj",
        "/F1 10 Tf",
        "0 -18 Td",
        f"({_escape_pdf('DADOS DO PACIENTE:')}) Tj",
        "/F1 9 Tf",
        "0 -15 Td",
        f"({_escape_pdf(f'Nome: {pac_nome}')}) Tj",
        "0 -14 Td",
        f"({_escape_pdf(f'CPF: {pac_cpf}   |   CNS: {pac_cns}   |   Prontuário: {pac_pront}')}) Tj",
        "0 -20 Td",
        f"({_escape_pdf('DADOS DA COLETA / AGENDAMENTO:')}) Tj",
        "/F1 9 Tf",
        "0 -15 Td",
        f"({_escape_pdf(f'Data Agendada: {dt_agendada} às {hora_agendada}')}) Tj",
        "0 -14 Td",
        f"({_escape_pdf(f'Local / Laboratório: {lab_nome}')}) Tj",
        "0 -14 Td",
        f"({_escape_pdf(f'Unidade de Saúde Solicitante: {unidade_psf}')}) Tj",
        "0 -20 Td",
        "/F1 10 Tf",
        f"({_escape_pdf('EXAMES AUTORIZADOS:')}) Tj",
        "/F1 9 Tf",
    ]

    for it in itens[:18]:
        cod = it.get("procedimento_codigo", "")
        desc = it.get("procedimento_descricao", "")
        lines.append("0 -13 Td")
        lines.append(f"({_escape_pdf(f'• {cod} - {desc}')}) Tj")

    lines.append("0 -20 Td")
    lines.append("/F1 10 Tf")
    lines.append(f"({_escape_pdf('ORIENTAÇÕES DE PREPARO CLÍNICO:')}) Tj")
    lines.append("/F1 9 Tf")

    if preparo_lista:
        for p_txt in preparo_lista[:5]:
            lines.append("0 -13 Td")
            lines.append(f"({_escape_pdf(f'* {p_txt}')}) Tj")
    else:
        lines.append("0 -13 Td")
        lines.append(f"({_escape_pdf('* Jejum obrigatório de 8 a 12 horas. Água pode ser consumida com moderação.')}) Tj")

    lines.append("0 -35 Td")
    lines.append(f"({_escape_pdf('____________________________________________________')}) Tj")
    lines.append("0 -13 Td")
    lines.append(f"({_escape_pdf('Assinatura do Responsável / Secretaria Municipal de Saúde')}) Tj")
    lines.append("ET")

    stream_content = "\n".join(lines).encode("latin-1", "replace")
    stream_len = len(stream_content)

    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {stream_len} >>\nstream\n".encode("ascii") + stream_content + b"\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]

    out = b"%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objs, start=1):
        offsets.append(len(out))
        if isinstance(obj, str):
            out += f"{i} 0 obj\n{obj}\nendobj\n".encode("latin-1")
        else:
            out += f"{i} 0 obj\n".encode("ascii") + obj + b"\nendobj\n"
    xref_offset = len(out)
    out += b"xref\n"
    out += f"0 {len(objs) + 1}\n".encode("ascii")
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode("ascii")
    out += (
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n"
    ).encode("ascii")
    return out


def gerar_zip_comprovantes(itens_lote: list[dict]) -> bytes:
    """Gera arquivo ZIP contendo o comprovante PDF de cada paciente do lote."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for it in itens_lote:
            pdf_bytes = gerar_pdf_comprovante_bytes(it)
            pront = it.get("paciente_prontuario", "paciente").replace("/", "_")
            nome_arq = f"comprovante_{pront}_{it.get('paciente_id', 0)}.pdf"
            zf.writestr(nome_arq, pdf_bytes)
    return buf.getvalue()


def gerar_excel_lote_bytes(codigo_lote: str, usuario_nome: str, linhas_excel: list[dict]) -> bytes:
    """Gera relatório XLSX do lote utilizando o serviço oficial export_xlsx."""
    colunas = [
        {"chave": "prontuario", "rotulo": "Prontuário", "largura": 16},
        {"chave": "paciente_nome", "rotulo": "Nome do Paciente", "largura": 32},
        {"chave": "paciente_cpf", "rotulo": "CPF", "largura": 16},
        {"chave": "data_solicitacao", "rotulo": "Data Solicitação", "largura": 16, "formato": "data"},
        {"chave": "data_agendada", "rotulo": "Data Agendamento", "largura": 18, "formato": "data"},
        {"chave": "laboratorio", "rotulo": "Laboratório", "largura": 22},
        {"chave": "exames", "rotulo": "Procedimentos Liberados", "largura": 42},
        {"chave": "qtd_exames", "rotulo": "Qtd", "largura": 10, "formato": "numero"},
        {"chave": "valor_total", "rotulo": "Valor Consumido", "largura": 18, "formato": "moeda"},
    ]
    return gerar_xlsx(
        titulo=f"Relatório de Liberação em Lote - {codigo_lote}",
        usuario_nome=usuario_nome,
        colunas=colunas,
        linhas=linhas_excel,
    )


# ==============================================================================
# 5. MOTOR DE AGENDAMENTO ATÔMICO COM LOCK PESSIMISTA (ACID)
# ==============================================================================

def consolidar_lote_atomico(
    db: Session,
    dados: LabLoteConsolidarIn,
    usuario_nome: str = "",
) -> LabLoteOut:
    """Executa a liberação em lote com distribuição entre laboratórios e dias.

    A operação é atômica: se qualquer laboratório, vaga, contrato ou valor falhar,
    nada é gravado. Quando a liberação envolve mais de um laboratório, é criado um
    lote por laboratório, todos no mesmo commit, e o retorno traz o grupo em
    ``lotes``. Os agendamentos individuais guardam laboratório, data, contrato e
    preço usados, prontos para a coleta e o faturamento BPA.
    """
    laboratorios = _carregar_laboratorios(db, _resolver_ids_laboratorios(dados))
    fila_liberacao = _resolver_fila_liberacao(
        db, getattr(dados, "fila_id", None), getattr(dados, "tipo_fila", None)
    )
    _validar_laboratorios_tipo_fila(db, fila_liberacao, laboratorios)
    labs_map = {int(lab.id): lab for lab in laboratorios}  # type: ignore[arg-type]
    lab_ids = set(labs_map)

    medico_lote = None
    if getattr(dados, "medico_id", None):
        medico_lote = db.get(Medico, dados.medico_id)
        if not medico_lote:
            raise HTTPException(404, "Médico solicitante do lote não encontrado.")
        if not getattr(medico_lote, "ativo", True):
            raise HTTPException(400, "Médico solicitante do lote está inativo.")

    comp = dados.competencia.strip()
    fila_tipo_id = (
        int(fila_liberacao.id)
        if fila_liberacao is not None and fila_liberacao.id is not None
        else None
    )
    datas_alvo = sorted({d for d in dados.datas_agendamento if d >= hoje_local()})
    alocacoes = list(dados.alocacoes_confirmadas or [])
    if alocacoes:
        datas_alvo = sorted(set(datas_alvo) | {a.data_agendada for a in alocacoes})
    if not datas_alvo:
        raise HTTPException(400, "Nenhuma data futura informada para o agendamento.")

    if alocacoes:
        fila_ids = [int(a.fila_id) for a in alocacoes]
        if len(set(fila_ids)) != len(fila_ids):
            raise HTTPException(400, "Um mesmo paciente aparece mais de uma vez na alocação.")
        for a in alocacoes:
            if int(a.laboratorio_id) not in lab_ids:
                raise HTTPException(400, "A alocação contém laboratório fora da seleção.")
            if a.data_agendada < hoje_local():
                raise HTTPException(400, "A alocação contém data passada.")
    else:
        fila_ids = list(dados.fila_ids_confirmados or [])

    try:
        # 1. Lock pessimista na verba mensal compartilhada (legado).
        orc = db.exec(
            select(LabOrcamentoMensal)
            .where(LabOrcamentoMensal.competencia == comp)
            .with_for_update()
        ).first()

        # 1.1 Lock e validação do teto mensal próprio da fila (aditivo).
        # Quando a fila tem teto próprio, ele substitui o teto compartilhado na
        # validação (isolamento real); o legado segue apenas como registro.
        config_fila: LabOrcamentoFila | None = None
        if fila_tipo_id is not None:
            config_fila = db.exec(
                select(LabOrcamentoFila)
                .where(
                    LabOrcamentoFila.competencia == comp,
                    LabOrcamentoFila.tipo_fila_id == fila_tipo_id,
                )
                .with_for_update()
            ).first()
            if config_fila is not None:
                saldo_fila = money_fila(config_fila.teto_mensal) - consumo_orcamento_fila(
                    db, comp, fila_tipo_id
                )
                saldo_fila = max(money_fila(0), saldo_fila)
                if money_fila(dados.valor_solicitado) > saldo_fila + CENTAVO_FILA:
                    raise HTTPException(
                        400,
                        "Saldo insuficiente no teto mensal desta fila. "
                        f"Saldo disponível: R$ {saldo_fila:,.2f}, solicitado: "
                        f"R$ {money_fila(dados.valor_solicitado):,.2f}. "
                        "Ajuste o teto da fila na tela de Orçamento e Liberação de "
                        "Exames de Sangue.",
                    )

        if orc and config_fila is None:
            saldo_livre = max(
                money_fila(0),
                money_fila(orc.teto_mensal)
                - money_fila(consumo_orcamento_competencia(db, comp)),
            )
            if money_fila(dados.valor_solicitado) > saldo_livre + CENTAVO_FILA:
                raise HTTPException(
                    400,
                    f"Saldo orçamentário insuficiente. Saldo disponível: R$ {saldo_livre:,.2f}, "
                    f"solicitado: R$ {dados.valor_solicitado:,.2f}.",
                )

        # 2. Lock pessimista nas cotas de todos os laboratórios/dias envolvidos
        vagas_db = db.exec(
            select(VagaLab)
            .where(
                VagaLab.laboratorio_id.in_(list(lab_ids)),
                VagaLab.data.in_(datas_alvo),
            )
            .with_for_update()
        ).all()
        vagas_map = {(int(v.laboratorio_id), v.data): v for v in vagas_db}

        # 2.1 Lock nas cotas diárias próprias da fila, quando existirem.
        if fila_tipo_id is not None:
            db.exec(
                select(LabVagaFila)
                .where(
                    LabVagaFila.laboratorio_id.in_(list(lab_ids)),
                    LabVagaFila.data.in_(datas_alvo),
                    LabVagaFila.tipo_fila_id == fila_tipo_id,
                )
                .with_for_update()
            ).all()

        # 3. Lock pessimista nos pedidos da fila
        if fila_ids:
            stmt_filas = select(FilaPsf).where(FilaPsf.id.in_(fila_ids)).with_for_update()
        else:
            stmt_filas = (
                select(FilaPsf)
                .join(Paciente, FilaPsf.paciente_id == Paciente.id)
                .where(
                    FilaPsf.status == "na_fila",
                    (Paciente.eh_teste == False) | (Paciente.eh_teste.is_(None)),  # noqa: E712
                )
                .order_by(
                    text("CASE WHEN prioridade = 'urgente' THEN 1 WHEN prioridade = 'alta' THEN 2 ELSE 3 END"),
                    func.coalesce(FilaPsf.data_pedido, FilaPsf.data_solicitacao).asc(),
                    FilaPsf.id.asc(),
                )
                .with_for_update()
            )
            if fila_liberacao is not None:
                stmt_filas = stmt_filas.where(
                    _condicao_pedido_do_tipo_fila(fila_liberacao)
                )

        filas_candidatas = list(db.exec(stmt_filas).all())
        if fila_ids and len(filas_candidatas) != len(set(fila_ids)):
            raise HTTPException(400, "Um ou mais pacientes da lista não foram localizados na fila.")
        if fila_liberacao is not None:
            for f in filas_candidatas:
                if not _condicao_pedido_do_tipo_fila_confere(f, fila_liberacao):
                    raise HTTPException(
                        400,
                        f"O pedido #{f.id} não pertence ao tipo de fila "
                        f"'{fila_liberacao.nome}'. Recalcule a prévia antes de liberar.",
                    )
        for f in filas_candidatas:
            if f.status != "na_fila":
                raise HTTPException(
                    400,
                    f"O paciente da solicitação #{f.id} já foi agendado ou cancelado por outra transação.",
                )

        filas_por_id = {int(f.id): f for f in filas_candidatas if f.id is not None}
        pac_ids = {f.paciente_id for f in filas_candidatas if f.paciente_id}
        pacs_map = (
            {p.id: p for p in db.exec(select(Paciente).where(Paciente.id.in_(pac_ids))).all()}
            if pac_ids
            else {}
        )
        cache_procs: dict[int, SigtapProcedimento] = {}
        selecionados: list[dict[str, Any]] = []
        resultado_alocacao: dict[str, Any] | None = None

        if alocacoes:
            # Caminho preferencial: aplicar exatamente a distribuição aprovada na prévia.
            for a in alocacoes:
                f = filas_por_id.get(int(a.fila_id))
                if f is None:
                    raise HTTPException(400, f"Paciente da fila #{a.fila_id} não encontrado.")
                sids = extrair_sigtap_ids_fila(f)
                if not sids:
                    raise HTTPException(400, f"O pedido #{f.id} não possui exames válidos para liberar.")
                laboratorio_id = int(a.laboratorio_id)
                data_agendada = a.data_agendada
                custo, procs = calcular_custo_exames_fila(
                    db,
                    sids,
                    cache_procs,
                    laboratorio_id=laboratorio_id,
                    data_referencia=data_agendada,
                )
                if not procs:
                    raise HTTPException(400, f"O pedido #{f.id} não possui exames válidos para liberar.")
                pac = pacs_map.get(f.paciente_id)
                eh_teste = bool(pac and pac.eh_teste)
                if eh_teste:
                    custo = 0.0
                selecionados.append(
                    {
                        "fila": f,
                        "laboratorio_id": laboratorio_id,
                        "data_agendada": data_agendada,
                        "custo": float(custo),
                        "procedimentos": procs,
                        "eh_teste": eh_teste,
                    }
                )
        else:
            # Compatibilidade: recalcula a distribuição dentro da transação.
            resultado_alocacao = _alocar_pacientes(
                db,
                filas_candidatas,
                laboratorios,
                datas_alvo,
                float(dados.valor_solicitado),
                cache_procs,
                tipo_fila_id=fila_tipo_id,
            )
            for item in resultado_alocacao["selecionados"]:
                f = item["fila"]
                pac = pacs_map.get(f.paciente_id)
                eh_teste = bool(pac and pac.eh_teste)
                custo = 0.0 if eh_teste else float(item["custo"])
                selecionados.append({**item, "custo": custo, "eh_teste": eh_teste})

        if not selecionados:
            if resultado_alocacao and resultado_alocacao.get("parou_por_orcamento"):
                raise HTTPException(
                    400,
                    "O valor solicitado para este lote não cobre nem o próximo paciente da fila. "
                    "Aumente o valor a liberar ou reduza os exames por paciente.",
                )
            if not alocacoes and any(extrair_sigtap_ids_fila(f) for f in filas_candidatas):
                raise HTTPException(
                    400,
                    "Vagas insuficientes nos laboratórios/dias selecionados. "
                    "Abra novas cotas ou inclua mais datas para prosseguir. "
                    "A transação foi cancelada sem alterações.",
                )
            raise HTTPException(400, "Nenhum paciente pendente apto para agendamento neste lote.")

        valor_acumulado = float(
            money_fila(sum(money_fila(s["custo"]) for s in selecionados))
        )
        if money_fila(valor_acumulado) > money_fila(dados.valor_solicitado) + CENTAVO_FILA:
            raise HTTPException(
                400,
                f"O valor calculado (R$ {valor_acumulado:,.2f}) excede o valor solicitado "
                f"para este lote (R$ {dados.valor_solicitado:,.2f}).",
            )

        if orc and config_fila is None:
            saldo_livre = max(
                money_fila(0),
                money_fila(orc.teto_mensal)
                - money_fila(consumo_orcamento_competencia(db, comp)),
            )
            if money_fila(valor_acumulado) > saldo_livre + CENTAVO_FILA:
                raise HTTPException(
                    400,
                    f"Saldo orçamentário insuficiente. Saldo disponível: R$ {saldo_livre:,.2f}, "
                    f"solicitado: R$ {valor_acumulado:,.2f}.",
                )

        if config_fila is not None and fila_tipo_id is not None:
            saldo_fila = money_fila(config_fila.teto_mensal) - consumo_orcamento_fila(
                db, comp, fila_tipo_id
            )
            saldo_fila = max(money_fila(0), saldo_fila)
            if money_fila(valor_acumulado) > saldo_fila + CENTAVO_FILA:
                raise HTTPException(
                    400,
                    "O valor calculado para este lote excede o saldo do teto mensal "
                    f"desta fila. Saldo disponível: R$ {saldo_fila:,.2f}, calculado: "
                    f"R$ {money_fila(valor_acumulado):,.2f}. A transação foi cancelada "
                    "sem alterações.",
                )

        # 4. Confere vagas livres por laboratório/dia e feriados.
        feriados = db.exec(
            select(LabFeriadoBloqueio).where(
                LabFeriadoBloqueio.data.in_(datas_alvo),
                LabFeriadoBloqueio.bloquear_agendamento == True,  # noqa: E712
                or_(
                    LabFeriadoBloqueio.laboratorio_id == None,  # noqa: E711
                    LabFeriadoBloqueio.laboratorio_id.in_(list(lab_ids)),
                ),
            )
        ).all()
        feriados_globais = {f.data for f in feriados if f.laboratorio_id is None}
        feriados_lab = {(int(f.laboratorio_id), f.data) for f in feriados if f.laboratorio_id}

        alocacao_dia: dict[tuple[int, date], list[dict[str, Any]]] = {}
        capacidade_fila_cache: dict[tuple[int, date], dict[str, Any]] = {}
        for item in selecionados:
            chave = (int(item["laboratorio_id"]), item["data_agendada"])
            alocacao_dia.setdefault(chave, []).append(item)
            if chave[1] in feriados_globais or chave in feriados_lab:
                raise HTTPException(
                    400,
                    f"O dia {chave[1].strftime('%d/%m/%Y')} está bloqueado por feriado "
                    f"para o laboratório {labs_map[chave[0]].nome}.",
                )
            if fila_tipo_id is not None:
                cap = capacidade_fila_cache.get(chave)
                if cap is None:
                    cap = capacidade_fila_dia(db, chave[0], chave[1], fila_tipo_id)
                    capacidade_fila_cache[chave] = cap
                if cap["configurada"]:
                    avaliacao = avaliar_dia(db, labs_map[chave[0]], chave[1])
                    if not avaliacao["valido"]:
                        raise HTTPException(
                            400,
                            f"{chave[1].strftime('%d/%m/%Y')} indisponível para a fila no "
                            f"laboratório {labs_map[chave[0]].nome}: "
                            f"{avaliacao['motivo_bloqueio']}. A transação foi cancelada.",
                        )
                    disponiveis = int(cap["vagas_disponiveis"])
                    if len(alocacao_dia[chave]) > disponiveis:
                        raise HTTPException(
                            400,
                            f"Vagas insuficientes em {chave[1].strftime('%d/%m/%Y')} no laboratório "
                            f"{labs_map[chave[0]].nome} (Livres: {disponiveis}, Necessárias: "
                            f"{len(alocacao_dia[chave])}). A transação foi cancelada sem alterações.",
                        )
                    continue
            if chave not in vagas_map:
                raise HTTPException(
                    400,
                    f"Não há cota de vagas para {labs_map[chave[0]].nome} em "
                    f"{chave[1].strftime('%d/%m/%Y')}.",
                )
            vg = vagas_map[chave]
            livres = _livres_vaga(vg)
            if len(alocacao_dia[chave]) > livres:
                raise HTTPException(
                    400,
                    f"Vagas insuficientes em {chave[1].strftime('%d/%m/%Y')} no laboratório "
                    f"{labs_map[chave[0]].nome} (Livres: {livres}, Necessárias: "
                    f"{len(alocacao_dia[chave])}). A transação foi cancelada sem alterações.",
                )

        # 5. Resolve o contrato de cada alocação e valida os limites por contrato.
        # Usa o contrato efetivamente aplicado na resolução do preço; se o item
        # não tiver preço de contrato, mantém o contrato vigente daquela data.
        for item in selecionados:
            contrato_id_item = next(
                (
                    int(p.contrato_id)
                    for p in item["procedimentos"]
                    if getattr(p, "contrato_id", None) is not None
                ),
                None,
            )
            contrato_item = (
                db.get(LabContrato, contrato_id_item)
                if contrato_id_item is not None
                else None
            )
            item["contrato"] = contrato_item or _contrato_laboratorio_na_data(
                db, int(item["laboratorio_id"]), item["data_agendada"]
            )

        contratos_usados: dict[int, dict[str, Any]] = {}
        for item in selecionados:
            contrato = item.get("contrato")
            if not contrato:
                continue
            info = contratos_usados.setdefault(
                int(contrato.id),
                {"contrato": contrato, "subtotal": 0.0, "datas": []},
            )
            info["subtotal"] = float(
                money_fila(money_fila(info["subtotal"]) + money_fila(item["custo"]))
            )
            info["datas"].append(item["data_agendada"])

        for info in contratos_usados.values():
            contrato: LabContrato = info["contrato"]
            subtotal = float(money_fila(info["subtotal"]))
            total_gasto_antes = _gasto_total_contrato(db, contrato)
            info["total_gasto_antes"] = total_gasto_antes
            saldo_contrato = float(
                max(
                    money_fila(0),
                    money_fila(contrato.valor_total_contrato)
                    - money_fila(total_gasto_antes),
                )
            )
            if contrato.valor_total_contrato > 0 and money_fila(subtotal) > money_fila(saldo_contrato):
                raise HTTPException(
                    400,
                    f"O valor estimado do lote (R$ {subtotal:,.2f}) excede o saldo remanescente "
                    f"do contrato {contrato.numero_contrato} (Saldo: R$ {saldo_contrato:,.2f}). "
                    "Suplemente o contrato para prosseguir.",
                )
            if contrato.valor_mensal_teto > 0:
                ref = min(info["datas"])
                gasto_mes = _gasto_mes_laboratorio(db, contrato.laboratorio_id, ref)
                if money_fila(gasto_mes) + money_fila(subtotal) > money_fila(contrato.valor_mensal_teto):
                    raise HTTPException(
                        400,
                        f"O valor deste lote (R$ {subtotal:,.2f}) somado aos gastos do mês "
                        f"(R$ {gasto_mes:,.2f}) ultrapassa o teto mensal pactuado no contrato "
                        f"{contrato.numero_contrato} (Teto Mensal: R$ {contrato.valor_mensal_teto:,.2f}).",
                    )

        # 6. Cria um lote por laboratório, todos na mesma transação.
        labs_com_itens = [
            int(lab.id) for lab in laboratorios  # type: ignore[arg-type]
            if any(int(s["laboratorio_id"]) == int(lab.id) for s in selecionados)
        ]
        prefixo = f"LOTE-{datetime.now().strftime('%Y%m')}"
        base = (
            db.exec(
                select(func.count(LabLoteLiberacao.id)).where(
                    LabLoteLiberacao.codigo_lote.like(f"{prefixo}%")
                )
            ).one()
            or 0
        )

        lotes_por_lab: dict[int, LabLoteLiberacao] = {}
        for idx, lab_id in enumerate(labs_com_itens, start=1):
            itens_lab = [s for s in selecionados if int(s["laboratorio_id"]) == lab_id]
            subtotal = float(money_fila(sum(money_fila(s["custo"]) for s in itens_lab)))
            datas_resumo = []
            for d in sorted({s["data_agendada"] for s in itens_lab}):
                pacs_dia = [s for s in itens_lab if s["data_agendada"] == d]
                datas_resumo.append(
                    {
                        "data": d.isoformat(),
                        "pacientes": len(pacs_dia),
                        "valor": float(
                            money_fila(sum(money_fila(s["custo"]) for s in pacs_dia))
                        ),
                    }
                )
            lote = LabLoteLiberacao(
                codigo_lote=f"{prefixo}-{base + idx:04d}",
                orcamento_id=orc.id if orc else None,
                competencia=comp,
                fila_id=(
                    int(fila_liberacao.id)
                    if fila_liberacao is not None and fila_liberacao.id is not None
                    else None
                ),
                tipo_fila=fila_liberacao.nome if fila_liberacao is not None else "",
                laboratorio_id=lab_id,
                laboratorio_nome=labs_map[lab_id].nome,
                valor_solicitado=(
                    float(money_fila(dados.valor_solicitado))
                    if len(labs_com_itens) == 1
                    else subtotal
                ),
                valor_consumido=subtotal,
                qtd_pacientes=len(itens_lab),
                qtd_exames=sum(
                    sum(max(1, int(getattr(p, "quantidade", 1) or 1)) for p in s["procedimentos"])
                    for s in itens_lab
                ),
                datas_alocacao_json=json.dumps(datas_resumo),
                status="consolidado",
                observacoes=dados.observacoes.strip(),
                criado_por=usuario_nome or "Sistema",
            )
            db.add(lote)
            db.flush()
            lotes_por_lab[lab_id] = lote

        # 7. Agendamentos, itens, consumo de vagas e snapshots auditáveis.
        for lab_id, lote in lotes_por_lab.items():
            itens_lab = [s for s in selecionados if int(s["laboratorio_id"]) == lab_id]
            comprovantes_dados: list[dict] = []
            linhas_excel: list[dict] = []

            for ordem, item in enumerate(itens_lab, start=1):
                f: FilaPsf = item["fila"]
                dt_agenda: date = item["data_agendada"]
                custo_pac = float(money_fila(item["custo"]))
                procs: list[LabLotePreviaProcedimento] = item["procedimentos"]
                pac = pacs_map.get(f.paciente_id)
                pront = obter_prontuario_real(pac, pac.id if pac else None, db)
                contrato_obj = item.get("contrato")
                contrato_ativo_id = int(contrato_obj.id) if contrato_obj else None
                # Contrato realmente usado na resolução do preço (pode ser nulo).
                contrato_resolvido_id = next(
                    (
                        int(p.contrato_id)
                        for p in procs
                        if getattr(p, "contrato_id", None) is not None
                    ),
                    contrato_ativo_id,
                )

                import secrets as _secrets

                # Código único SL-XXXXXX: preserva o da fila; se ela ainda não
                # tiver, herda o da solicitação mestre já vinculada; só gera um
                # novo quando realmente não existe identificador.
                cod_fila = (getattr(f, "codigo_solicitacao", "") or "").strip()
                cod_herdado = ""
                if not cod_fila:
                    mestre_vinculado = db.exec(
                        select(SolicitacaoMestre)
                        .where(
                            SolicitacaoMestre.origem_fila_id == f.id,
                            SolicitacaoMestre.codigo_solicitacao != "",
                        )
                        .order_by(SolicitacaoMestre.id)
                    ).first()
                    if mestre_vinculado is not None:
                        cod_herdado = (mestre_vinculado.codigo_solicitacao or "").strip()
                cod_solic = (
                    cod_fila
                    or cod_herdado
                    or gerar_protocolo_lab_aleatorio(dt_agenda, db=db)
                )
                if (getattr(f, "codigo_solicitacao", "") or "").strip() != cod_solic:
                    f.codigo_solicitacao = cod_solic
                    db.add(f)
                pub_tok = (
                    (getattr(f, "public_token", "") or "").strip()
                    or _secrets.token_urlsafe(24)
                )

                # Preserva PSF/unidade e ACS do cadastro vigente (e-SUS/PEC) sem
                # sobrescrever o snapshot já gravado no pedido da fila.
                unidade_saude_id = (
                    f.unidade_saude_id
                    if getattr(f, "unidade_saude_id", None) is not None
                    else getattr(pac, "unidade_saude_id", None)
                )
                unidade_psf = (
                    (getattr(f, "unidade_psf", "") or "").strip()
                    or (getattr(pac, "unidade_nome", "") or "").strip()
                    or "Secretaria de Saúde"
                )
                acs_nome = (getattr(pac, "acs_nome", "") or "").strip()

                lab_snap = labs_map[lab_id]
                mestre = SolicitacaoMestre(
                    codigo_solicitacao=cod_solic,
                    public_token=pub_tok,
                    paciente_id=f.paciente_id,
                    data_agendada=dt_agenda,
                    hora_agendada=dados.hora_padrao or "07:00",
                    laboratorio_id=lab_id,
                    contrato_id=contrato_resolvido_id,
                    laboratorio_nome_snapshot=lab_snap.nome or "",
                    laboratorio_responsavel_snapshot=getattr(lab_snap, "responsavel_tecnico", "") or "",
                    laboratorio_horario_snapshot=getattr(lab_snap, "horario_funcionamento", "") or "",
                    laboratorio_cnpj_snapshot=getattr(lab_snap, "cnpj", "") or "",
                    laboratorio_cnes_snapshot=getattr(lab_snap, "cnes", "") or "",
                    laboratorio_telefone_snapshot=getattr(lab_snap, "telefone", "") or "",
                    laboratorio_endereco_snapshot=getattr(lab_snap, "endereco", "") or "",
                    status="agendado",
                    agendado_por=usuario_nome or "Liberação em Lote",
                    origem_fila_id=f.id,
                    lote_id=lote.id,
                    status_auditoria="pendente_conferencia",
                    medico_id=getattr(medico_lote, "id", None),
                    medico_solicitante=(
                        getattr(medico_lote, "nome", "")
                        or f.medico_solicitante
                        or ""
                    ),
                    medico_cbo_codigo=(getattr(f, "medico_cbo_codigo", "") or "")[:10],
                    medico_cbo_descricao=(getattr(f, "medico_cbo_descricao", "") or "")[:120],
                    unidade_saude_id=unidade_saude_id,
                    unidade_psf=unidade_psf,
                    acs_nome=acs_nome,
                    justificativa=f.justificativa or f"Agendamento via {lote.codigo_lote}",
                )
                db.add(mestre)
                db.flush()

                for p_info in procs:
                    val_un_item = (
                        0.0
                        if item["eh_teste"]
                        else float(money_fila(p_info.valor_unitario or 0.0))
                    )
                    item_contrato_id = (
                        int(p_info.contrato_id)
                        if getattr(p_info, "contrato_id", None) is not None
                        else contrato_ativo_id
                    )
                    db.add(
                        ItemSolic(
                            solicitacao_id=mestre.id,
                            sigtap_id=p_info.sigtap_id,
                            contrato_id=item_contrato_id,
                            quantidade=max(1, int(getattr(p_info, "quantidade", 1) or 1)),
                            valor_unitario_aplicado=val_un_item,
                            origem_preco=getattr(p_info, "origem_preco", None)
                            or ("contrato_custom" if item_contrato_id else "sigtap_padrao"),
                            status_auditoria="pendente_conferencia",
                        )
                    )

                consumiu_vaga_fila = False
                if fila_tipo_id is not None:
                    consumiu_vaga_fila = ocupar_vaga_fila(
                        db, lab_id, dt_agenda, fila_tipo_id, 1
                    )
                if not consumiu_vaga_fila:
                    vg = vagas_map.get((lab_id, dt_agenda))
                    if vg is None:
                        raise HTTPException(
                            400,
                            f"Não há cota de vagas para {labs_map[lab_id].nome} em "
                            f"{dt_agenda.strftime('%d/%m/%Y')}.",
                        )
                    vg.vagas_ocupadas = (vg.vagas_ocupadas or 0) + 1
                    if (vg.vagas_diretas_totais or 0) + (vg.vagas_fila_totais or 0) > 0:
                        vg.vagas_fila_ocupadas = (vg.vagas_fila_ocupadas or 0) + 1
                    db.add(vg)

                f.status = "agendado"
                f.lote_id = lote.id
                db.add(f)

                procs_dict_list = [p_info.model_dump() for p_info in procs]
                db.add(
                    LabLoteItem(
                        lote_id=lote.id,
                        fila_psf_id=f.id,
                        solicitacao_mestre_id=mestre.id,
                        paciente_id=f.paciente_id,
                        paciente_nome=pac.nome if pac else "?",
                        paciente_cpf=getattr(pac, "cpf", "") or "",
                        paciente_prontuario=pront,
                        data_agendada=dt_agenda,
                        ordem_selecao=ordem,
                        prioridade_fila=getattr(f, "prioridade", "rotina") or "rotina",
                        valor_consumido=custo_pac,
                        exames_snapshot_json=json.dumps(procs_dict_list, ensure_ascii=False),
                    )
                )

                nomes_procs = [p.descricao for p in procs]
                _, prep_inst, _ = determinar_preparo(nomes_procs)
                comprovantes_dados.append(
                    {
                        "protocolo": mestre.codigo_solicitacao,
                        "paciente_id": f.paciente_id,
                        "paciente_nome": pac.nome if pac else "?",
                        "paciente_cpf": getattr(pac, "cpf", "") or "",
                        "paciente_cns": getattr(pac, "cns", "") or "",
                        "paciente_prontuario": pront,
                        "data_agendada": dt_agenda.strftime("%d/%m/%Y"),
                        "hora_agendada": dados.hora_padrao or "07:00",
                        "laboratorio_nome": labs_map[lab_id].nome,
                        "unidade_psf": unidade_psf,
                        "paciente_acs": acs_nome,
                        "itens": [
                            {"procedimento_codigo": p.codigo, "procedimento_descricao": p.descricao}
                            for p in procs
                        ],
                        "preparo_instrucoes": prep_inst,
                    }
                )
                linhas_excel.append(
                    {
                        "prontuario": pront,
                        "paciente_nome": pac.nome if pac else "?",
                        "paciente_cpf": getattr(pac, "cpf", "") or "",
                        "data_solicitacao": f.data_solicitacao,
                        "data_agendada": dt_agenda,
                        "laboratorio": labs_map[lab_id].nome,
                        "exames": "; ".join(nomes_procs),
                        "qtd_exames": len(procs),
                        "valor_total": custo_pac,
                    }
                )

            # 8. Artefatos por lote
            zip_bytes = gerar_zip_comprovantes(comprovantes_dados)
            zip_nome = f"comprovantes_{lote.codigo_lote}.zip"
            zip_sha = hashlib.sha256(zip_bytes).hexdigest()
            xlsx_bytes = gerar_excel_lote_bytes(lote.codigo_lote, usuario_nome, linhas_excel)
            xlsx_nome = f"relatorio_{lote.codigo_lote}.xlsx"
            xlsx_sha = hashlib.sha256(xlsx_bytes).hexdigest()
            db.add(
                LabLoteArtefato(
                    lote_id=lote.id,
                    tipo="comprovantes_zip",
                    nome_arquivo=zip_nome,
                    mime_type="application/zip",
                    tamanho_bytes=len(zip_bytes),
                    sha256=zip_sha,
                    conteudo=zip_bytes,
                )
            )
            db.add(
                LabLoteArtefato(
                    lote_id=lote.id,
                    tipo="relatorio_xlsx",
                    nome_arquivo=xlsx_nome,
                    mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    tamanho_bytes=len(xlsx_bytes),
                    sha256=xlsx_sha,
                    conteudo=xlsx_bytes,
                )
            )
            lote.arquivo_comprovantes_nome = zip_nome
            lote.arquivo_comprovantes_sha256 = zip_sha
            lote.arquivo_excel_nome = xlsx_nome
            lote.arquivo_excel_sha256 = xlsx_sha
            db.add(lote)

        # 9. Consumo da verba mensal e dos contratos
        if orc:
            db.flush()
            orc.valor_consumido = consumo_orcamento_competencia(db, comp)
            orc.updated_at = datetime.utcnow()
            db.add(orc)
        if config_fila is not None and fila_tipo_id is not None:
            db.flush()
            config_fila.valor_consumido = consumo_orcamento_fila(db, comp, fila_tipo_id)
            config_fila.updated_at = datetime.utcnow()
            db.add(config_fila)
        for info in contratos_usados.values():
            contrato: LabContrato = info["contrato"]
            contrato.valor_total_gasto = float(
                money_fila(
                    money_fila(info.get("total_gasto_antes", 0.0))
                    + money_fila(info["subtotal"])
                )
            )
            contrato.updated_at = datetime.utcnow()
            db.add(contrato)

        db.commit()

        lotes_criados = [lotes_por_lab[lab_id] for lab_id in labs_com_itens]
        primeiro = lotes_criados[0]
        saida = obter_lote_detalhe(db, int(primeiro.id))
        if len(lotes_criados) > 1:
            saida.lotes = [obter_lote_detalhe(db, int(l.id)) for l in lotes_criados]
        return saida

    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            500,
            f"Erro interno durante a consolidação atômica do lote: {str(exc)}",
        ) from exc


# ==============================================================================
# 6. CONSULTAS E DOWNLOADS DE LOTES E ARTEFATOS
# ==============================================================================

def listar_lotes_liberacao(
    db: Session,
    competencia: str | None = None,
    laboratorio_id: int | None = None,
) -> list[LabLoteOut]:
    """Lista todos os lotes de exames emitidos no sistema."""
    stmt = select(LabLoteLiberacao).order_by(LabLoteLiberacao.created_at.desc(), LabLoteLiberacao.id.desc())
    if competencia:
        stmt = stmt.where(LabLoteLiberacao.competencia == competencia.strip())
    if laboratorio_id:
        stmt = stmt.where(LabLoteLiberacao.laboratorio_id == laboratorio_id)

    lotes = db.exec(stmt).all()
    resultado: list[LabLoteOut] = []
    for l in lotes:
        datas_dist = []
        try:
            datas_dist = json.loads(l.datas_alocacao_json or "[]")
        except Exception:
            datas_dist = []
        resultado.append(
            LabLoteOut(
                id=l.id or 0,
                codigo_lote=l.codigo_lote,
                orcamento_id=l.orcamento_id,
                competencia=l.competencia,
                fila_id=l.fila_id,
                tipo_fila=l.tipo_fila or "",
                laboratorio_id=l.laboratorio_id,
                laboratorio_nome=l.laboratorio_nome,
                valor_solicitado=float(l.valor_solicitado),
                valor_consumido=float(l.valor_consumido),
                qtd_pacientes=l.qtd_pacientes,
                qtd_exames=l.qtd_exames,
                datas_alocacao=datas_dist,
                status=l.status,
                observacoes=l.observacoes or "",
                arquivo_comprovantes_nome=l.arquivo_comprovantes_nome or "",
                arquivo_excel_nome=l.arquivo_excel_nome or "",
                tem_comprovantes=bool(l.arquivo_comprovantes_nome),
                tem_excel=bool(l.arquivo_excel_nome),
                criado_por=l.criado_por or "",
                created_at=l.created_at,
            )
        )
    return resultado


def obter_lote_detalhe(db: Session, lote_id: int) -> LabLoteOut:
    """Retorna dados detalhados do lote incluindo os itens e pacientes contemplados."""
    lote = db.get(LabLoteLiberacao, lote_id)
    if not lote:
        raise HTTPException(404, "Lote não encontrado.")

    itens_db = db.exec(
        select(LabLoteItem).where(LabLoteItem.lote_id == lote_id).order_by(LabLoteItem.ordem_selecao.asc())
    ).all()
    itens_out: list[LabLoteItemOut] = []

    for it in itens_db:
        exames_list = []
        try:
            exames_list = json.loads(it.exames_snapshot_json or "[]")
        except Exception:
            exames_list = []
        itens_out.append(
            LabLoteItemOut(
                id=it.id or 0,
                lote_id=it.lote_id,
                fila_psf_id=it.fila_psf_id,
                solicitacao_mestre_id=it.solicitacao_mestre_id,
                paciente_id=it.paciente_id,
                paciente_nome=it.paciente_nome,
                paciente_cpf=it.paciente_cpf,
                paciente_prontuario=it.paciente_prontuario,
                data_agendada=it.data_agendada,
                ordem_selecao=it.ordem_selecao,
                prioridade_fila=it.prioridade_fila,
                valor_consumido=float(it.valor_consumido),
                exames=exames_list,
            )
        )

    datas_dist = []
    try:
        datas_dist = json.loads(lote.datas_alocacao_json or "[]")
    except Exception:
        datas_dist = []

    return LabLoteOut(
        id=lote.id or 0,
        codigo_lote=lote.codigo_lote,
        orcamento_id=lote.orcamento_id,
        competencia=lote.competencia,
        fila_id=lote.fila_id,
        tipo_fila=lote.tipo_fila or "",
        laboratorio_id=lote.laboratorio_id,
        laboratorio_nome=lote.laboratorio_nome,
        valor_solicitado=float(lote.valor_solicitado),
        valor_consumido=float(lote.valor_consumido),
        qtd_pacientes=lote.qtd_pacientes,
        qtd_exames=lote.qtd_exames,
        datas_alocacao=datas_dist,
        status=lote.status,
        observacoes=lote.observacoes or "",
        arquivo_comprovantes_nome=lote.arquivo_comprovantes_nome or "",
        arquivo_excel_nome=lote.arquivo_excel_nome or "",
        tem_comprovantes=bool(lote.arquivo_comprovantes_nome),
        tem_excel=bool(lote.arquivo_excel_nome),
        criado_por=lote.criado_por or "",
        created_at=lote.created_at,
        itens=itens_out,
    )


def obter_artefato_lote(db: Session, lote_id: int, tipo: str) -> tuple[bytes, str, str]:
    """Retorna o binário, nome e mime_type do artefato solicitado."""
    art = db.exec(
        select(LabLoteArtefato).where(
            LabLoteArtefato.lote_id == lote_id,
            LabLoteArtefato.tipo == tipo,
        )
    ).first()
    if not art:
        raise HTTPException(404, f"Artefato do tipo '{tipo}' não encontrado para este lote.")
    return art.conteudo, art.nome_arquivo, art.mime_type
