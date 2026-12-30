from datetime import date, datetime
from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import Integer, String, event as sa_event, literal
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, and_, case, desc, func, not_, or_, select
import os
import secrets
import threading
import time
import urllib.parse
import weakref
from calendar import monthrange

import re as _re

from app.core.config import app_url_publica
from app.core.datas import agora_local_naive
from app.core.deps import get_current_user_senha_ok as get_current_user, get_db
from app.models.cadastros_saude import Medico, UnidadeSaude
from app.models.lab_exames import SigtapCid
from app.models.tfd import (
    Destino,
    Especialidade,
    ExameFila,
    ExameObrigatorio,
    Faturamento,
    Motorista,
    Paciente,
    PacienteHistorico,
    PacienteUnidade,
    ProcedimentoCatalogo,
    TipoFila,
    Veiculo,
    Viagem,
    ViagemFila,
    ViagemPaciente,
    ViagemRecorrente,
    ViagemRecorrentePaciente,
)
from app.models.user import User
from app.core.pagination import Pagina, paginar
from app.schemas.tfd import (
    AnalisePedidosInelegiveisOut,
    BaixaPedidosInelegiveisIn,
    PedidoInelegivelItem,
    DemandaItemOut,
    DestinoIn,
    DestinoOut,
    EspecialidadeIn,
    EspecialidadeOut,
    ExameIn,
    ExameLoteCriarIn,
    ExameLoteCriarItemIn,
    ExameLoteCriarOut,
    ExameLoteIn,
    ExameLoteOut,
    CandidatoObrigatorioOut,
    ExameObrigatorioItemOut,
    ExameObrigatorioStatusIn,
    ExameObrigatorioVincularIn,
    ExamesObrigatoriosOut,
    ExameOut,
    ExamePublicoOut,
    ExameUpdateIn,
    FaturaIn,
    FaturaOut,
    FiltrosOpcoesOut,
    MotoristaIn,
    MotoristaOut,
    OpcaoFiltro,
    PacienteIn,
    PacienteHistoricoOut,
    PacienteOut,
    PacientePerfilOut,
    PedidoDuplicadoTfdOut,
    PrioridadeIn,
    ProcedimentoIn,
    ProcedimentoOut,
    ProcedimentoRealizadoResumoOut,
    ProcedimentosRealizadosDiaOut,
    ResumoOut,
    TipoFilaIn,
    TipoFilaOut,
    UnificarProcedimentosIn,
    UnificarProcedimentosOut,
    UnificarTiposFilaIn,
    UnificarTiposFilaOut,
    ValidarCboIn,
    ValidarCboOut,
    VeiculoIn,
    VeiculoOut,
    VeiculoManutencaoIn,
    VerificarDuplicidadeTfdOut,
    ViagemIn,
    ViagemOut,
    ViagemFilaIn,
    ViagemFilaLoteIn,
    ViagemFilaOut,
    ViagemPacienteIn,
    ViagemPacienteOut,
    ViagemConfirmacaoPublicaOut,
    ViagemConfirmarIn,
    ViagemStatusConfirmacaoIn,
    ViagemRecorrenteIn,
    ViagemRecorrenteOut,
    ViagemRecorrentePacienteOut,
    ViagemRecorrenteGerarIn,
    ImportarViagensWordPreviewOut,
    ImportarViagensWordConfirmIn,
    ImportarViagensWordConfirmOut,
)
from app.services import exames_obrigatorios as _ex_obrig
from app.services.busca import (
    igual_sem_acento,
    ilike_sem_acento,
    normalizar_busca,
    prefixo_sem_acento,
)
from app.services.tfd import coluna_sem_acento, hoje_str, remover_acentos, resumo_tfd
from app.services.geradores import (
    gerar_prontuario_aleatorio,
    gerar_exame_curto_aleatorio,
    gerar_numero_pedido_aleatorio,
    gerar_protocolo_lab_aleatorio,
)
from app.services.identificador import (
    aplicar_numero_pedido,
    escolher_numero_pedido,
    garantir_numero_pedido,
)

router = APIRouter()


from app.services.permissoes import exige_sem_retroativo, need_any_perm, need_perm, pode_cancelar_pedido, tem_acao, tem_tela


JUSTIFICATIVA_MIN = 12

RETRO_MSG = "Seu perfil não possui permissão para realizar lançamentos com datas retroativas."
VIAGEM_PASSADA_MSG = "Seu perfil não possui permissão para alterar viagens de datas passadas."


def _viagem_em_data_passada(valor) -> bool:
    """True quando a data informada é anterior ao dia local (Brasília)."""
    from datetime import date as _date

    from app.core.datas import hoje_local

    if valor is None:
        return False
    try:
        if isinstance(valor, str):
            valor = _date.fromisoformat(valor[:10])
        return valor < hoje_local()
    except Exception:
        return False


def exige_permissao_viagem_passada(user: User, valor) -> None:
    """Edição dos dados da viagem passada (motorista, veículo, status, horários).

    A permissão de lançamento retroativo (`permite_retroativo`) já basta: quem
    gerencia a frota precisa conseguir informar depois qual motorista/veículo
    fez a viagem. A tela exclusiva ``tfd_viagens_passadas`` também libera.
    """
    if not _viagem_em_data_passada(valor):
        return
    if bool(getattr(user, "is_superuser", False)):
        return
    if getattr(user, "permite_retroativo", True) is not False:
        return
    if tem_tela(user, "tfd_viagens_passadas"):
        return
    raise HTTPException(403, RETRO_MSG)


def exige_permissao_passageiros_viagem_passada(user: User, valor) -> None:
    """Alterar passageiros de uma viagem passada exige a tela exclusiva.

    Remover quem já viajou (ou excluir a viagem) continua bloqueado — o
    sistema deve reclamar —, mas a simples edição do motorista/veículo não.
    """
    if not _viagem_em_data_passada(valor):
        return
    if bool(getattr(user, "is_superuser", False)):
        return
    if not tem_tela(user, "tfd_viagens_passadas"):
        raise HTTPException(403, VIAGEM_PASSADA_MSG)
    if getattr(user, "permite_retroativo", True) is False:
        raise HTTPException(403, RETRO_MSG)


def medico_do_usuario(db: Session, user: User) -> Medico | None:
    """Cadastro de médico vinculado à conta (perfil Médico)."""
    mid = getattr(user, "medico_id", None)
    if not mid:
        return None
    try:
        return db.get(Medico, mid)
    except Exception:
        return None


def valida_justificativa(texto: str | None) -> str:
    return (texto or "").strip()


def exige_ator_prioridade(db: Session, user: User, exame: ExameFila) -> Medico | None:
    """Permite alteração de prioridade/justificativa para:
    - superuser;
    - perfil Médico Regulador (`tfd_medico` com ação `editar`);
    - médico vinculado ativo (`user.medico_id`) quando envolvido no pedido (`exame.medico_id == med.id`).
    """
    if bool(getattr(user, "is_superuser", False)):
        return medico_do_usuario(db, user)
    med = medico_do_usuario(db, user)
    if tem_tela(user, "tfd_medico"):
        if not tem_acao(user, "tfd_medico", "editar"):
            raise HTTPException(403, "Sem permissão para alterar prioridade na Regulação Médica.")
        return med
    if med and med.ativo:
        if (exame.medico_id or None) != med.id:
            raise HTTPException(403, "Somente o médico envolvido na solicitação/atendimento pode alterar a prioridade.")
        return med
    if getattr(user, "medico_id", None):
        raise HTTPException(403, "Conta sem médico vinculado ativo.")
    raise HTTPException(403, "Somente o perfil Médico ou médico envolvido pode alterar prioridade.")


def preencher_snapshot(obj: ExameFila, med: Medico, uni: UnidadeSaude) -> None:
    obj.medico_id = med.id
    obj.unidade_saude_id = uni.id
    obj.medico_nome = med.nome or ""
    obj.medico_cpf = med.cpf or ""
    obj.medico_cbo_codigo = getattr(med, "cbo_codigo", "") or ""
    obj.medico_cbo_descricao = getattr(med, "cbo_descricao", "") or ""
    obj.unidade_nome = uni.nome or ""
    obj.unidade_cnes = uni.cnes or ""
    obj.unidade_endereco = uni.endereco or ""
    obj.unidade_numero = getattr(uni, "numero", "") or ""
    obj.unidade_bairro = uni.bairro or ""
    obj.unidade_municipio = getattr(uni, "municipio", "") or ""
    obj.unidade_cep = getattr(uni, "cep", "") or ""


def resolver_medico_unidade(db: Session, medico_id, unidade_id) -> tuple[Medico, UnidadeSaude]:
    med = None
    if medico_id and medico_id not in (0, -1):
        med = db.get(Medico, medico_id)

    if not med:
        med = db.exec(
            select(Medico).where(Medico.nome == "Médico da Unidade / Responsável Técnico")
        ).first()

    if not med:
        med = Medico(
            nome="Médico da Unidade / Responsável Técnico",
            crm="RESP. TÉCNICO",
            cbo_codigo="225125",
            cbo_descricao="Médico da Unidade / Responsável Técnico",
            especialidades="Clínica Geral,Saúde da Família",
            ativo=True,
        )
        db.add(med)
        db.commit()
        db.refresh(med)

    uni = db.get(UnidadeSaude, unidade_id) if unidade_id else None
    if not uni:
        uni = db.exec(select(UnidadeSaude).where(UnidadeSaude.ativo != False)).first()  # noqa: E712
        if not uni:
            raise HTTPException(404, "Unidade de atendimento não encontrada")
    return med, uni


def preencher_unidade_snapshot(obj: ExameFila, uni: UnidadeSaude) -> None:
    obj.unidade_saude_id = uni.id
    obj.unidade_nome = uni.nome or ""
    obj.unidade_cnes = uni.cnes or ""
    obj.unidade_endereco = uni.endereco or ""
    obj.unidade_numero = getattr(uni, "numero", "") or ""
    obj.unidade_bairro = uni.bairro or ""
    obj.unidade_municipio = getattr(uni, "municipio", "") or ""
    obj.unidade_cep = getattr(uni, "cep", "") or ""


def aplicar_medico_unidade_agendamento(
    db: Session,
    obj: ExameFila,
    medico_id: int | None,
    medico_nome: str | None,
    unidade_id: int | None,
) -> None:
    """Preenche médico executante (cadastrado ou nome digitado manualmente) + unidade no agendamento."""
    nome_livre = (medico_nome or "").strip()
    if medico_id and medico_id not in (0, -1):
        med, uni = resolver_medico_unidade(db, medico_id, unidade_id)
        preencher_snapshot(obj, med, uni)
        return
    if nome_livre:
        uni = db.get(UnidadeSaude, unidade_id) if unidade_id else None
        if not uni:
            uni = db.exec(select(UnidadeSaude).where(UnidadeSaude.ativo != False)).first()  # noqa: E712
            if not uni:
                raise HTTPException(404, "Unidade de atendimento não encontrada")
        preencher_unidade_snapshot(obj, uni)
        obj.medico_id = None
        obj.medico_nome = nome_livre[:150]
        obj.medico_cpf = ""
        obj.medico_cbo_codigo = ""
        obj.medico_cbo_descricao = ""
        return
    med, uni = resolver_medico_unidade(db, medico_id, unidade_id)
    preencher_snapshot(obj, med, uni)


# ---------- Resumo ----------
@router.get("/resumo", response_model=ResumoOut)
def resumo(
    competencia: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    db: Session = Depends(get_db),
    _=Depends(need_perm("tfd_resumo")),
):
    return resumo_tfd(db, competencia or hoje_str())


_PERMS_PACIENTES_LEITURA = (
    "tfd_pacientes",
    "tfd_exames",
    "tfd_fila_lancamento",
    "tfd_agenda",
    "tfd_agendamentos",
    "tfd_viagens",
    "tfd_medico",
    "lab_marcacao",
    "lab_fila",
    "lab_vagas",
    "lab_recepcao",
    "lab_audit",
    "lab_auditoria_laudos",
    "lab_faturamento",
    "tfd_faturamento",
    "oxigenio_emprestimos",
    "oxigenio",
    "apac_solicitacao",
    "apac",
    "tfd",
    "lab",
    "usuarios",
)


def _parse_data_nascimento_termo(termo: str) -> date | None:
    """Converte termos DD/MM/AAAA ou DDMMAAAA (1900..2100) em date válido."""
    s = (termo or "").strip()
    if not s:
        return None
    m = _re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", s)
    if not m:
        m = _re.fullmatch(r"(\d{2})(\d{2})(\d{4})", s)
    if not m:
        return None
    dia, mes, ano = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1900 <= ano <= 2100 and 1 <= mes <= 12 and 1 <= dia <= 31):
        return None
    try:
        return date(ano, mes, dia)
    except ValueError:
        return None


def _montar_filtros_busca_paciente(
    db: Session, termo_limpo: str
) -> tuple[list[Paciente] | None, object | None, object | None]:
    """Resolve busca exata prioritária ou retorna filtros/ordenação para pesquisa sob demanda de pacientes."""
    so_num = "".join(c for c in termo_limpo if c.isdigit())

    # 1. Busca EXATA prioritária (quando o usuário digita CPF, CNS ou Prontuário Exato)
    exatos: list[Paciente] = []
    if len(so_num) == 11:
        cpf_fmt = f"{so_num[:3]}.{so_num[3:6]}.{so_num[6:9]}-{so_num[9:]}"
        exatos = db.exec(
            select(Paciente).where(or_(Paciente.cpf == so_num, Paciente.cpf == cpf_fmt))
        ).all()
    elif len(so_num) == 15:
        exatos = db.exec(select(Paciente).where(Paciente.cns == so_num)).all()
    elif termo_limpo.upper().startswith("PR-"):
        exatos = db.exec(select(Paciente).where(Paciente.codigo_prontuario.ilike(termo_limpo.upper()))).all()
    elif termo_limpo.isdigit() and len(termo_limpo) == 5:
        exatos = db.exec(select(Paciente).where(Paciente.codigo_prontuario.ilike(f"PR-{termo_limpo}"))).all()

    if exatos:
        if len(so_num) == 11:
            exatos.sort(key=lambda p: (bool(p.endereco), bool(p.cns), p.id or 0), reverse=True)
            vistos: set[str] = set()
            unicos: list[Paciente] = []
            for p in exatos:
                c_clean = (p.cpf or "").strip()
                if c_clean not in vistos:
                    vistos.add(c_clean)
                    unicos.append(p)
            exatos = unicos
        return exatos, None, None

    # 2. Busca multi-palavras inteligente e sem distinção de acentos (inclui data de nascimento DD/MM/AAAA ou DDMMAAAA)
    palavras = [p for p in termo_limpo.split() if p]
    if not palavras:
        return [], None, None

    nome_campo = coluna_sem_acento(db, Paciente.nome)
    cpf_sem_mascara = func.replace(func.replace(Paciente.cpf, ".", ""), "-", "")

    lista_and = []
    for w in palavras:
        w_clean = remover_acentos(w)
        w_digits = "".join(c for c in w if c.isdigit())
        data_w = _parse_data_nascimento_termo(w)
        if data_w is not None and "/" in w:
            # Data com barras explícitas (DD/MM/AAAA): filtra diretamente pela data de nascimento
            lista_and.append(Paciente.nascimento == data_w)
            continue
        conds = [
            nome_campo.ilike(f"%{w_clean}%"),
            Paciente.cpf.ilike(f"%{w}%"),
            Paciente.cns.ilike(f"%{w}%"),
            Paciente.codigo_prontuario.ilike(f"%{w}%"),
        ]
        if data_w is not None:
            conds.append(Paciente.nascimento == data_w)
        if w_digits:
            if len(w_digits) <= 9 and int(w_digits) <= 2147483647:
                conds.append(Paciente.id == int(w_digits))
            conds.append(Paciente.codigo_prontuario.ilike(f"%{w_digits}%"))
            conds.append(Paciente.cpf.ilike(f"%{w_digits}%"))
            conds.append(cpf_sem_mascara.ilike(f"%{w_digits}%"))
            conds.append(Paciente.cns.ilike(f"%{w_digits}%"))
        lista_and.append(or_(*conds))

    primeira_w = remover_acentos(palavras[0])
    data_primeira = _parse_data_nascimento_termo(palavras[0])
    regras_ordem = [
        (nome_campo.ilike(f"{primeira_w}%"), 0),
        (Paciente.codigo_prontuario.ilike(f"{palavras[0]}%"), 0),
    ]
    if data_primeira is not None:
        regras_ordem.append((Paciente.nascimento == data_primeira, 0))
    ordem_relevancia = case(*regras_ordem, else_=1)
    return None, and_(*lista_and), ordem_relevancia


def _prioridade_paciente_listagem(p: Paciente, limpar_cpf_fn, limpar_cns_fn) -> tuple:
    sit = (getattr(p, "situacao_cadastral", None) or "ativo").strip().lower()
    return (
        1 if sit in ("ativo", "") else 0,
        1 if getattr(p, "co_seq_cidadao_pec", None) else 0,
        1 if limpar_cpf_fn(p.cpf) else 0,
        1 if limpar_cns_fn(p.cns) else 0,
        1 if getattr(p, "nascimento", None) else 0,
        1 if getattr(p, "codigo_prontuario", "") else 0,
        -(p.id or 0),
    )


def _deduplicar_lista_pacientes(rows: list[Paciente]) -> list[Paciente]:
    """Garante unicidade na listagem/autocomplete priorizando o cidadão ativo do PEC."""
    from app.services.pec_sync import limpar_cns, limpar_cpf, normalizar_nome_sem_prep

    ordem_chaves: list[str] = []
    melhor_por_chave: dict[str, tuple[tuple, Paciente]] = {}
    for p in rows:
        cpf_c = limpar_cpf(p.cpf)
        cns_c = limpar_cns(p.cns)
        n_sp = normalizar_nome_sem_prep(p.nome)
        chave = (
            f"cpf:{cpf_c}"
            if cpf_c
            else (
                f"cns:{cns_c}"
                if cns_c
                else (f"nn:{n_sp}|{p.nascimento}" if n_sp and p.nascimento else f"id:{p.id}")
            )
        )
        prio = _prioridade_paciente_listagem(p, limpar_cpf, limpar_cns)
        if chave not in melhor_por_chave:
            ordem_chaves.append(chave)
            melhor_por_chave[chave] = (prio, p)
        elif prio > melhor_por_chave[chave][0]:
            melhor_por_chave[chave] = (prio, p)
    return [melhor_por_chave[k][1] for k in ordem_chaves]


def _mapa_siblings_cpf_cns(db: Session, pacs: list[Paciente]) -> dict[int, int]:
    """Mapeia IDs de eventuais cadastros irmãos (mesmo CPF/CNS limpos, co_seq_cidadao_pec ou chave demográfica) para o ID principal exibido."""
    from app.services.pec_sync import limpar_cns, limpar_cpf, normalizar_nome_sem_prep

    sibling_to_canon: dict[int, int] = {}
    cpf_canon: dict[str, int] = {}
    cns_canon: dict[str, int] = {}
    pec_canon: dict[int, int] = {}
    nn_canon: dict[tuple[str, str], int] = {}
    cpf_variantes: set[str] = set()
    cns_variantes: set[str] = set()
    pec_ids: set[int] = set()

    for p in pacs:
        if not p.id:
            continue
        sibling_to_canon[p.id] = p.id
        c = limpar_cpf(p.cpf)
        if c:
            cpf_canon.setdefault(c, p.id)
            cpf_variantes.add(c)
            cpf_variantes.add(f"{c[:3]}.{c[3:6]}.{c[6:9]}-{c[9:]}")
        n = limpar_cns(p.cns)
        if n:
            cns_canon.setdefault(n, p.id)
            cns_variantes.add(n)
        if p.co_seq_cidadao_pec:
            pec_canon.setdefault(p.co_seq_cidadao_pec, p.id)
            pec_ids.add(p.co_seq_cidadao_pec)
        n_sp = normalizar_nome_sem_prep(p.nome)
        if n_sp and p.nascimento:
            nn_canon.setdefault((n_sp, str(p.nascimento)), p.id)

    conds = []
    if cpf_variantes:
        conds.append(Paciente.cpf.in_(cpf_variantes))
    if cns_variantes:
        conds.append(Paciente.cns.in_(cns_variantes))
    if pec_ids:
        conds.append(Paciente.co_seq_cidadao_pec.in_(pec_ids))

    if conds:
        for outro in db.exec(select(Paciente).where(or_(*conds))).all():
            if not outro.id or outro.id in sibling_to_canon:
                continue
            oc = limpar_cpf(outro.cpf)
            on = limpar_cns(outro.cns)
            opec = outro.co_seq_cidadao_pec
            on_sp = normalizar_nome_sem_prep(outro.nome)
            onasc = str(outro.nascimento) if outro.nascimento else ""

            if opec and opec in pec_canon:
                sibling_to_canon[outro.id] = pec_canon[opec]
            elif oc and oc in cpf_canon:
                sibling_to_canon[outro.id] = cpf_canon[oc]
            elif on and on in cns_canon:
                sibling_to_canon[outro.id] = cns_canon[on]
            elif on_sp and onasc and (on_sp, onasc) in nn_canon:
                sibling_to_canon[outro.id] = nn_canon[(on_sp, onasc)]

    if nn_canon:
        for (nome_sp, dt_nasc_str), canon_id in nn_canon.items():
            for cand in db.exec(select(Paciente).where(Paciente.nascimento == dt_nasc_str)).all():
                if not cand.id or cand.id in sibling_to_canon:
                    continue
                if normalizar_nome_sem_prep(cand.nome) == nome_sp:
                    sibling_to_canon[cand.id] = canon_id

    return sibling_to_canon


def _resolver_unidades_pacientes(db: Session, pacs: list[Paciente]) -> dict[int, tuple[str, str]]:
    """Resolve (unidade_nome, unidade_cnes) em lote a partir de UnidadeSaude quando ausente no paciente."""
    u_ids = {p.unidade_saude_id for p in pacs if p.unidade_saude_id and (not p.unidade_nome or not p.unidade_cnes)}
    cnes_busca = {(p.unidade_cnes or "").strip() for p in pacs if not p.unidade_nome and (p.unidade_cnes or "").strip()}
    by_id: dict[int, UnidadeSaude] = {}
    by_cnes: dict[str, UnidadeSaude] = {}
    if u_ids:
        for u in db.exec(select(UnidadeSaude).where(UnidadeSaude.id.in_(u_ids))).all():
            if u.id is not None:
                by_id[u.id] = u
    if cnes_busca:
        for u in db.exec(select(UnidadeSaude).where(UnidadeSaude.cnes.in_(cnes_busca))).all():
            if u.cnes:
                by_cnes[u.cnes.strip()] = u

    res: dict[int, tuple[str, str]] = {}
    for p in pacs:
        if not p.id:
            continue
        u_obj = by_id.get(p.unidade_saude_id) if p.unidade_saude_id else None
        if not u_obj and p.unidade_cnes:
            u_obj = by_cnes.get(p.unidade_cnes.strip())
        u_nome = (p.unidade_nome or "").strip() or (u_obj.nome if u_obj else "")
        u_cnes = (p.unidade_cnes or "").strip() or (u_obj.cnes if u_obj else "")
        res[p.id] = (u_nome, u_cnes)
    return res


def _enriquecer_pacientes_com_fila(db: Session, pacs: list[Paciente]) -> list[PacienteOut]:
    if not pacs:
        return []
    unidades_resolvidas = _resolver_unidades_pacientes(db, pacs)
    sibling_to_canon = _mapa_siblings_cpf_cns(db, pacs)
    todos_ids = list(sibling_to_canon.keys())
    contagens: dict[int, dict[str, int]] = {}
    if todos_ids:
        linhas = db.exec(
            select(ExameFila.paciente_id, ExameFila.status, func.count(ExameFila.id))
            .where(ExameFila.paciente_id.in_(todos_ids), ExameFila.ativo == True)  # noqa: E712
            .group_by(ExameFila.paciente_id, ExameFila.status)
        ).all()
        for pac_id, st, qtd in linhas:
            canon_id = sibling_to_canon.get(pac_id, pac_id)
            bucket = contagens.setdefault(canon_id, {"aguardando": 0, "agendado": 0, "total": 0})
            st_l = (st or "").strip().lower()
            n_qtd = int(qtd or 0)
            bucket["total"] += n_qtd
            if st_l == "aguardando":
                bucket["aguardando"] += n_qtd
            elif st_l == "agendado":
                bucket["agendado"] += n_qtd

        try:
            from app.models.lab_fase6 import FilaPsf
            linhas_lab = db.exec(
                select(FilaPsf.paciente_id, FilaPsf.status, func.count(FilaPsf.id))
                .where(FilaPsf.paciente_id.in_(todos_ids))
                .group_by(FilaPsf.paciente_id, FilaPsf.status)
            ).all()
            for pac_id, st, qtd in linhas_lab:
                canon_id = sibling_to_canon.get(pac_id, pac_id)
                bucket = contagens.setdefault(canon_id, {"aguardando": 0, "agendado": 0, "total": 0})
                st_l = (st or "").strip().lower()
                n_qtd = int(qtd or 0)
                bucket["total"] += n_qtd
                if st_l in ("na_fila", "aguardando"):
                    bucket["aguardando"] += n_qtd
                elif st_l == "agendado":
                    bucket["agendado"] += n_qtd
        except Exception:
            pass

    out_lista: list[PacienteOut] = []
    for p in pacs:
        item = PacienteOut.model_validate(p, from_attributes=True)
        u_nome, u_cnes = unidades_resolvidas.get(p.id or 0, ("", ""))
        if not item.unidade_nome and u_nome:
            item.unidade_nome = u_nome
        if not item.unidade_cnes and u_cnes:
            item.unidade_cnes = u_cnes
        b = contagens.get(p.id or 0, {})
        item.fila_aguardando_qtd = b.get("aguardando", 0)
        item.fila_agendado_qtd = b.get("agendado", 0)
        item.fila_total_qtd = b.get("total", 0)
        out_lista.append(item)
    return out_lista


# ---------- Pacientes ----------
def _sincronizar_unidades_paciente(
    db: Session, paciente: Paciente, ids: list[int] | None
) -> None:
    """Sincroniza vínculos N:N do paciente; a unidade principal permanece no cadastro."""
    if ids is None:
        return
    from app.models.cadastros_saude import UnidadeSaude

    desejados = {int(i) for i in ids if int(i) > 0}
    if paciente.unidade_saude_id:
        desejados.add(int(paciente.unidade_saude_id))
    validos = {
        int(u.id)
        for u in db.exec(select(UnidadeSaude).where(UnidadeSaude.id.in_(desejados))).all()
        if u.id
    }
    existentes = list(
        db.exec(
            select(PacienteUnidade).where(PacienteUnidade.paciente_id == paciente.id)
        ).all()
    )
    por_unidade = {int(v.unidade_saude_id): v for v in existentes}
    for uid in validos:
        principal = bool(paciente.unidade_saude_id and int(paciente.unidade_saude_id) == uid)
        if uid not in por_unidade:
            db.add(
                PacienteUnidade(
                    paciente_id=paciente.id,
                    unidade_saude_id=uid,
                    principal=principal,
                )
            )
        else:
            if por_unidade[uid].principal != principal:
                por_unidade[uid].principal = principal
                db.add(por_unidade[uid])
    for uid, vinculo in por_unidade.items():
        if uid not in validos:
            db.delete(vinculo)


def _unidades_vinculadas_paciente(db: Session, paciente: Paciente) -> list[dict]:
    from app.models.cadastros_saude import UnidadeSaude

    ids = [int(v.unidade_saude_id) for v in db.exec(
        select(PacienteUnidade).where(PacienteUnidade.paciente_id == paciente.id)
    ).all()]
    if paciente.unidade_saude_id and int(paciente.unidade_saude_id) not in ids:
        ids.insert(0, int(paciente.unidade_saude_id))
    if not ids:
        return []
    unidades = {
        int(u.id): u
        for u in db.exec(select(UnidadeSaude).where(UnidadeSaude.id.in_(ids))).all()
        if u.id
    }
    return [
        {
            "id": uid,
            "nome": unidades[uid].nome if uid in unidades else f"Unidade #{uid}",
            "principal": bool(paciente.unidade_saude_id and int(paciente.unidade_saude_id) == uid),
        }
        for uid in ids
        if uid in unidades
    ]


@router.get("/pacientes", response_model=Pagina[PacienteOut])
def listar_pacientes(
    q: str = "",
    incluir_inativos: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=100000),
    request: Request = None,
    db: Session = Depends(get_db),
    ator: User | None = Depends(need_any_perm(*_PERMS_PACIENTES_LEITURA)),
):
    if not isinstance(page, int):
        page = getattr(page, "default", 1)
    if not isinstance(limit, int):
        limit = getattr(limit, "default", 100)
    p_incluir_inativos = incluir_inativos if isinstance(incluir_inativos, bool) else False

    q_limpo = (q or "").strip()
    if not q_limpo:
        # Busca Sob Demanda (Item 2): não exibe nenhum resultado automático ao abrir sem pesquisa
        return {"data": [], "total": 0, "page": 1, "pages": 1}

    exatos, filtro_and, ordem_relevancia = _montar_filtros_busca_paciente(db, q_limpo)
    filtro_visivel = or_(
        Paciente.situacao_cadastral.is_(None),
        Paciente.situacao_cadastral != "inativo",
    )

    if exatos is not None:
        if not p_incluir_inativos:
            exatos = [
                p
                for p in exatos
                if (p.situacao_cadastral or "").strip().lower() != "inativo"
            ]
        # Inativos aparecem com a situação + motivo quando incluir_inativos=true;
        # o bloqueio de lançamento continua valendo.
        exatos = _deduplicar_lista_pacientes(exatos)
        for p in exatos:
            if not getattr(p, "codigo_prontuario", ""):
                p.codigo_prontuario = gerar_prontuario_aleatorio(db, p.id)
        try:
            from app.core.audit import registrar_log_pesquisa
            u_id = ator.id if ator else None
            u_nome = (ator.nome or ator.username) if ator else ""
            ua = request.headers.get("user-agent", "") if request else ""
            registrar_log_pesquisa("pacientes", q_limpo, u_id, u_nome, ua, len(exatos))
        except Exception:
            pass
        return {"data": _enriquecer_pacientes_com_fila(db, exatos), "total": len(exatos), "page": 1, "pages": 1}

    where_cond = filtro_and if p_incluir_inativos else and_(filtro_and, filtro_visivel)
    base = select(Paciente).where(where_cond).order_by(ordem_relevancia, Paciente.nome)
    total = db.exec(select(func.count()).select_from(base.subquery())).one() or 0
    meta = paginar(total, page, limit)
    rows = _deduplicar_lista_pacientes(list(db.exec(base.offset(meta["offset"]).limit(limit)).all()))
    # Garante prontuário curto em cada paciente
    for p in rows:
        if not getattr(p, "codigo_prontuario", ""):
            p.codigo_prontuario = gerar_prontuario_aleatorio(db, p.id)

    try:
        from app.core.audit import registrar_log_pesquisa
        u_id = ator.id if ator else None
        u_nome = (ator.nome or ator.username) if ator else ""
        ua = request.headers.get("user-agent", "") if request else ""
        registrar_log_pesquisa("pacientes", q_limpo, u_id, u_nome, ua, total)
    except Exception:
        pass

    return {"data": _enriquecer_pacientes_com_fila(db, rows), "total": total, "page": meta["page"], "pages": meta["pages"]}


@router.get("/pacientes/buscar")
def buscar_pacientes_pec(
    termo: str = Query(default="", max_length=80),
    request: Request = None,
    db: Session = Depends(get_db),
    ator: User | None = Depends(need_any_perm(*_PERMS_PACIENTES_LEITURA)),
):
    """Busca paciente local ativo (nome/CNS/CPF/prontuário) para autocomplete sob demanda."""
    termo_limpo = (termo or "").strip()
    if not termo_limpo:
        # Busca Sob Demanda: não exibe pacientes automáticos ao abrir o campo
        return {"fonte": "local", "termo": "", "total": 0, "resultados": []}

    exatos, filtro_and, ordem_relevancia = _montar_filtros_busca_paciente(db, termo_limpo)
    filtro_visivel = or_(
        Paciente.situacao_cadastral.is_(None),
        Paciente.situacao_cadastral != "inativo",
    )

    if exatos is not None:
        locais = [
            p
            for p in exatos
            if (p.situacao_cadastral or "").strip().lower() != "inativo"
        ]
    else:
        locais = db.exec(
            select(Paciente)
            .where(and_(filtro_and, filtro_visivel))
            .order_by(ordem_relevancia, Paciente.nome)
            .limit(40)
        ).all()
    locais = _deduplicar_lista_pacientes(list(locais))[:20]
    unidades_resolvidas = _resolver_unidades_pacientes(db, locais)
    out = []
    for p in locais:
        u_nome, u_cnes = unidades_resolvidas.get(p.id or 0, (p.unidade_nome or "", p.unidade_cnes or ""))
        out.append({
            "id": p.id,
            "origem": "local",
            "nome": p.nome,
            "cns": p.cns,
            "cpf": p.cpf,
            "prontuario": p.codigo_prontuario or (gerar_prontuario_aleatorio(None, p.id) if p.id else str(p.co_seq_cidadao_pec or "")),
            "nascimento": p.nascimento.isoformat() if p.nascimento else None,
            "unidade_saude_id": p.unidade_saude_id,
            "unidade_nome": u_nome,
            "ubs": u_nome,
            "unidade_cnes": u_cnes,
            "equipe": p.equipe_esf or "",
            "microarea": p.microarea or "",
            "nome_mae": p.nome_mae or "",
            "nome_pai": getattr(p, "nome_pai", "") or "",
            "telefone": p.telefone or "",
            "endereco": p.endereco or "",
            "endereco_numero": p.endereco_numero or "",
            "complemento": p.complemento or "",
            "bairro": p.bairro or "",
            "municipio": p.municipio or "",
            "cep": p.cep or "",
            "situacao_cadastral": p.situacao_cadastral or "ativo",
            "motivo_situacao": p.motivo_situacao or "",
        })
    if termo_limpo:
        try:
            from app.core.audit import registrar_log_pesquisa
            u_id = ator.id if ator else None
            u_nome = (ator.nome or ator.username) if ator else ""
            ua = request.headers.get("user-agent", "") if request else ""
            registrar_log_pesquisa("pacientes_autocomplete", termo_limpo, u_id, u_nome, ua, len(out))
        except Exception:
            pass
    return {"fonte": "local", "termo": termo, "resultados": out[:20]}


# ---------- Destinos ----------
@router.get("/destinos", response_model=Pagina[DestinoOut])
def listar_destinos(
    ativos: bool | None = None,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=100000),
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("tfd_destinos", "tfd_viagens", "tfd_frota_gestao")),
):
    base = select(Destino).order_by(Destino.nome_destino)
    if ativos is not None:
        base = select(Destino).where(Destino.ativo == ativos).order_by(Destino.nome_destino)
    total = db.exec(select(func.count()).select_from(base.subquery())).one() or 0
    meta = paginar(total, page, limit)
    rows = db.exec(base.offset(meta["offset"]).limit(limit)).all()
    return {"data": rows, "total": total, "page": meta["page"], "pages": meta["pages"]}


@router.post("/destinos", response_model=DestinoOut, status_code=201)
def criar_destino(data: DestinoIn, db: Session = Depends(get_db), _=Depends(need_perm("tfd_destinos", "criar"))):
    nome = data.nome_destino.strip()
    if db.exec(select(Destino).where(Destino.nome_destino == nome)).first():
        raise HTTPException(400, "Destino já cadastrado")
    d_dados = data.model_dump()
    d_dados["nome_destino"] = nome
    # Padronização SIGTAP oficial para faturamento no BPA
    if not (d_dados.get("procedimento_sigtap") or "").strip():
        d_dados["procedimento_sigtap"] = "0803010125"
    if not (d_dados.get("codigo_desloc_pac") or "").strip():
        d_dados["codigo_desloc_pac"] = "0803010125"
    if not (d_dados.get("codigo_desloc_acomp") or "").strip():
        d_dados["codigo_desloc_acomp"] = "0803010109"
    if not d_dados.get("qtd_desloc_pac") or d_dados["qtd_desloc_pac"] <= 0:
        d_dados["qtd_desloc_pac"] = 1
    if not d_dados.get("qtd_desloc_acomp") or d_dados["qtd_desloc_acomp"] <= 0:
        d_dados["qtd_desloc_acomp"] = d_dados["qtd_desloc_pac"]
    obj = Destino(**d_dados)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj



@router.put("/destinos/{did}", response_model=DestinoOut)
def atualizar_destino(did: int, data: DestinoIn, db: Session = Depends(get_db), _=Depends(need_perm("tfd_destinos", "editar"))):
    obj = db.get(Destino, did)
    if not obj:
        raise HTTPException(404, "Destino não encontrado")
    nome = data.nome_destino.strip()
    dup = db.exec(select(Destino).where(Destino.nome_destino == nome, Destino.id != did)).first()
    if dup:
        raise HTTPException(400, "Destino já cadastrado")
    d_dados = data.model_dump()
    d_dados["nome_destino"] = nome
    if not (d_dados.get("procedimento_sigtap") or "").strip():
        d_dados["procedimento_sigtap"] = "0803010125"
    if not (d_dados.get("codigo_desloc_pac") or "").strip():
        d_dados["codigo_desloc_pac"] = "0803010125"
    if not (d_dados.get("codigo_desloc_acomp") or "").strip():
        d_dados["codigo_desloc_acomp"] = "0803010109"
    if not d_dados.get("qtd_desloc_pac") or d_dados["qtd_desloc_pac"] <= 0:
        d_dados["qtd_desloc_pac"] = obj.qtd_desloc_pac or 1
    if not d_dados.get("qtd_desloc_acomp") or d_dados["qtd_desloc_acomp"] <= 0:
        d_dados["qtd_desloc_acomp"] = obj.qtd_desloc_acomp or d_dados["qtd_desloc_pac"]
    for k, v in d_dados.items():
        setattr(obj, k, v.strip() if isinstance(v, str) and k != "procedimento_sigtap" else v)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj



@router.delete("/destinos/{did}", status_code=204)
def excluir_destino(did: int, db: Session = Depends(get_db), _=Depends(need_perm("tfd_destinos", "excluir"))):
    obj = db.get(Destino, did)
    if not obj:
        raise HTTPException(404, "Destino não encontrado")
    db.delete(obj)
    db.commit()


@router.post("/pacientes", response_model=PacienteOut, status_code=201)
def criar_paciente(
    data: PacienteIn, db: Session = Depends(get_db), _=Depends(need_perm("tfd_pacientes", "criar"))
):
    from app.services.pec_sync import encontrar_paciente_duplicado

    dup = encontrar_paciente_duplicado(
        db,
        nome=data.nome,
        cpf=data.cpf,
        cns=data.cns,
        nascimento=data.nascimento,
        nome_mae=getattr(data, "nome_mae", "") or "",
    )
    if dup:
        pront_dup = dup.codigo_prontuario or f"PR-{dup.id:05d}"
        raise HTTPException(
            400,
            f"Cidadão já cadastrado no sistema ({dup.nome} · Prontuário {pront_dup}). Utilize a busca para evitar duplicidade.",
        )

    if data.unidade_saude_id is not None:
        from app.models.cadastros_saude import UnidadeSaude

        if not db.get(UnidadeSaude, data.unidade_saude_id):
            raise HTTPException(404, "Unidade de saúde não encontrada")
    obj = Paciente(**data.model_dump(exclude={"unidades_vinculadas"}))
    db.add(obj)
    db.flush()
    _sincronizar_unidades_paciente(db, obj, data.unidades_vinculadas)
    if not obj.codigo_prontuario:
        obj.codigo_prontuario = gerar_prontuario_aleatorio(db, obj.id)
        db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj



@router.get("/pacientes/exportar")
def exportar_pacientes(
    q: str = "",
    request: Request = None,
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_pacientes")),
):
    """Cadastro de pacientes em XLSX respeitando a busca ativa com endereço completo e prontuário."""
    from app.services.export_xlsx import resposta_xlsx

    base = select(Paciente).order_by(Paciente.nome)
    if q:
        q_limpo = q.strip()
        so_num = "".join(c for c in q_limpo if c.isdigit())
        exatos_exp = []
        if len(so_num) == 11:
            cpf_fmt = f"{so_num[:3]}.{so_num[3:6]}.{so_num[6:9]}-{so_num[9:]}"
            exatos_exp = db.exec(
                select(Paciente).where(or_(Paciente.cpf == so_num, Paciente.cpf == cpf_fmt))
            ).all()
        elif len(so_num) == 15:
            exatos_exp = db.exec(select(Paciente).where(Paciente.cns == so_num)).all()
        else:
            q_upper = q_limpo.upper()
            filtros_pront = [Paciente.codigo_prontuario.ilike(q_upper)]
            if q_upper.startswith("PR-") or q_upper.startswith("PR"):
                digits = "".join(c for c in q_upper if c.isdigit())
                if digits:
                    val_id = int(digits)
                    filtros_pront.append(Paciente.id == val_id)
                    filtros_pront.append(Paciente.codigo_prontuario.ilike(f"PR-{val_id:05d}"))
            exatos_p = db.exec(select(Paciente).where(or_(*filtros_pront))).all()
            if exatos_p:
                exatos_exp = exatos_p

        if exatos_exp:
            base = select(Paciente).where(Paciente.id.in_([p.id for p in exatos_exp]))
        else:
            like = f"%{q_limpo}%"
            ordem_relevancia = case(
                (prefixo_sem_acento(db, Paciente.nome, q_limpo), 0),
                (Paciente.codigo_prontuario.ilike(f"{q_limpo}%"), 0),
                else_=1,
            )
            base = select(Paciente).where(
                (ilike_sem_acento(db, Paciente.nome, q_limpo))
                | (Paciente.cpf.ilike(like))
                | (Paciente.cns.ilike(like))
                | (Paciente.codigo_prontuario.ilike(like))
            ).order_by(ordem_relevancia, Paciente.nome)

    linhas = []
    for p in list(db.exec(base).all())[:20000]:
        linhas.append({
            "codigo_prontuario": p.codigo_prontuario or (gerar_prontuario_aleatorio(None, p.id) if p.id else ""),
            "nome": p.nome,
            "cpf": p.cpf or "",
            "cns": p.cns or "",
            "nascimento": p.nascimento,
            "nome_mae": getattr(p, "nome_mae", "") or "",
            "nome_pai": getattr(p, "nome_pai", "") or "",
            "telefone": p.telefone or "",
            "endereco_completo": _endereco_completo(p),
            "logradouro": p.endereco or "",
            "numero": p.endereco_numero or "",
            "complemento": getattr(p, "complemento", "") or "",
            "bairro": p.bairro or "",
            "municipio": getattr(p, "municipio", "Guapé") or "Guapé",
            "cep": p.cep or "",
            "unidade": p.unidade_nome or "",
            "equipe": p.equipe_esf or "",
            "acs": p.acs_nome or "",
        })
    return resposta_xlsx(
        "Pacientes", ator.nome or ator.username,
        [
            {"chave": "codigo_prontuario", "rotulo": "Prontuário", "largura": 16},
            {"chave": "nome", "rotulo": "Nome completo", "largura": 34},
            {"chave": "cpf", "rotulo": "CPF", "largura": 18, "formato": "texto"},
            {"chave": "cns", "rotulo": "CNS", "largura": 22},
            {"chave": "nascimento", "rotulo": "Nascimento", "largura": 14, "formato": "data"},
            {"chave": "nome_mae", "rotulo": "Nome da mãe", "largura": 32},
            {"chave": "nome_pai", "rotulo": "Nome do pai", "largura": 32},
            {"chave": "telefone", "rotulo": "Telefone", "largura": 16},
            {"chave": "endereco_completo", "rotulo": "Endereço completo", "largura": 44},
            {"chave": "logradouro", "rotulo": "Logradouro", "largura": 32},
            {"chave": "numero", "rotulo": "Número", "largura": 12, "formato": "texto"},
            {"chave": "complemento", "rotulo": "Complemento", "largura": 18},
            {"chave": "bairro", "rotulo": "Bairro", "largura": 22},
            {"chave": "municipio", "rotulo": "Município", "largura": 20},
            {"chave": "cep", "rotulo": "CEP", "largura": 14, "formato": "texto"},
            {"chave": "equipe", "rotulo": "Equipe (eSF)", "largura": 16},
            {"chave": "acs", "rotulo": "ACS", "largura": 24},
        ],
        linhas, "pacientes",
        user_id=ator.id if ator else None,
        filtros={"busca": q} if q else {},
        request=request,
    )


@router.get("/pacientes/{pid}", response_model=PacienteOut)
def obter_paciente(
    pid: int,
    db: Session = Depends(get_db),
    ator: User | None = Depends(need_any_perm(*_PERMS_PACIENTES_LEITURA)),
):
    """Busca dados cadastrais de um paciente por ID."""
    obj = db.get(Paciente, pid)
    if not obj:
        raise HTTPException(404, "Paciente não encontrado")
    if not getattr(obj, "codigo_prontuario", ""):
        obj.codigo_prontuario = gerar_prontuario_aleatorio(db, obj.id)
    return obj


@router.put("/pacientes/{pid}", response_model=PacienteOut)
def atualizar_paciente(
    pid: int, data: PacienteIn, db: Session = Depends(get_db), _=Depends(need_perm("tfd_pacientes", "editar"))
):
    from app.services.pec_sync import encontrar_paciente_duplicado

    obj = db.get(Paciente, pid)
    if not obj:
        raise HTTPException(404, "Paciente não encontrado")
    dup = encontrar_paciente_duplicado(
        db,
        nome=data.nome,
        cpf=data.cpf,
        cns=data.cns,
        nascimento=data.nascimento,
        nome_mae=getattr(data, "nome_mae", "") or "",
        exclude_id=pid,
    )
    if dup:
        pront_dup = dup.codigo_prontuario or f"PR-{dup.id:05d}"
        raise HTTPException(
            400,
            f"CPF/CNS ou dados já pertencem a outro cadastro ({dup.nome} · Prontuário {pront_dup}).",
        )
    if data.unidade_saude_id is not None:
        from app.models.cadastros_saude import UnidadeSaude

        if not db.get(UnidadeSaude, data.unidade_saude_id):
            raise HTTPException(404, "Unidade de saúde não encontrada")
    for k, v in data.model_dump(exclude={"unidades_vinculadas"}).items():
        if k == "codigo_prontuario" and not v:
            continue
        setattr(obj, k, v)
    _sincronizar_unidades_paciente(db, obj, data.unidades_vinculadas)
    if not obj.codigo_prontuario:
        obj.codigo_prontuario = gerar_prontuario_aleatorio(db, obj.id)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj



@router.get("/pacientes/{pid}/unidades")
def listar_unidades_paciente(
    pid: int,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm(*_PERMS_PACIENTES_LEITURA)),
):
    obj = db.get(Paciente, pid)
    if not obj:
        raise HTTPException(404, "Paciente não encontrado")
    return _unidades_vinculadas_paciente(db, obj)


class PacienteUnidadesIn(BaseModel):
    unidades_ids: list[int] = []


@router.put("/pacientes/{pid}/unidades")
def definir_unidades_paciente(
    pid: int,
    data: PacienteUnidadesIn,
    db: Session = Depends(get_db),
    _=Depends(need_perm("tfd_pacientes", "editar")),
):
    obj = db.get(Paciente, pid)
    if not obj:
        raise HTTPException(404, "Paciente não encontrado")
    _sincronizar_unidades_paciente(db, obj, data.unidades_ids)
    db.commit()
    db.refresh(obj)
    return _unidades_vinculadas_paciente(db, obj)


@router.get("/pacientes/{pid}/familia")
def familia_paciente(
    pid: int,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm(*_PERMS_PACIENTES_LEITURA)),
):
    """Composição familiar read-only consultada no e-SUS PEC (LGPD: acesso autenticado)."""
    obj = db.get(Paciente, pid)
    if not obj:
        raise HTTPException(404, "Paciente não encontrado")
    from app.services.pec_familia import buscar_familia_pec

    return buscar_familia_pec(obj)


@router.get("/pacientes/{pid}/perfil", response_model=PacientePerfilOut)
def perfil_paciente(
    pid: int, db: Session = Depends(get_db), _=Depends(need_perm("tfd_pacientes"))
):
    """Perfil do paciente: dados pessoais + territorialização APS + demanda reprimida.

    Demanda: solicitações ativas (aguardando/agendado) em ordem cronológica
    de inclusão, com posição dinâmica na fila do tipo de fila e na fila
    específica (especialidade/procedimento), no critério do Complexo
    Regulador: risco + antiguidade do pedido.
    """
    obj = db.get(Paciente, pid)
    if not obj:
        raise HTTPException(404, "Paciente não encontrado")
    unidade_nome = ""
    if obj.unidade_saude_id:
        try:
            from app.models.cadastros_saude import UnidadeSaude

            u = db.get(UnidadeSaude, obj.unidade_saude_id)
            unidade_nome = u.nome if u else ""
        except Exception:
            unidade_nome = ""
    # Mesmo critério da Fila de Exames: risco + data do pedido. A "fila geral"
    # é a do serviço: por especialidade para consultas especializadas
    # (cardiologia ≠ neurologia) e por tipo de serviço para os demais
    # (Tomografia, Ultrassonografia...); a específica é a do exame marcado.
    rank_tipo, rank_esp = _calcular_duplo_rank(db)
    ids_relacionados = list(_mapa_siblings_cpf_cns(db, [obj]).keys()) or [pid]
    itens = list(
        db.exec(
            select(ExameFila)
            .where(
                ExameFila.paciente_id.in_(ids_relacionados),
                # Mantém a demanda ativa e também os cancelados (soft delete),
                # para que o perfil mostre o motivo do cancelamento.
                or_(
                    ExameFila.ativo == True,  # noqa: E712
                    ExameFila.status == "cancelado",
                ),
            )
            .order_by(ExameFila.created_at.desc(), ExameFila.data_pedido.desc(), ExameFila.id.desc())
        ).all()
    )
    demanda = []
    for e in itens:
        st = (e.status or "").lower()
        if st == "aguardando":
            pos, total_esp, _ = rank_esp.get(e.id, (None, None, ""))
            pos_g, total_g, _ = rank_tipo.get(e.id, (None, None, ""))
        else:
            pos, total_esp = None, None
            pos_g, total_g = None, None

        realizado_em = None
        if e.recepcionado_em:
            realizado_em = e.recepcionado_em.date()
        elif e.data_agendada and st == "realizado":
            realizado_em = e.data_agendada

        demanda.append(
            DemandaItemOut(
                id=e.id or 0,
                exame=e.exame or "",
                especialidade=e.especialidade or "",
                nome_especialidade=e.nome_especialidade or "",
                tipo_fila=e.tipo_fila or "",
                prioridade=e.prioridade or "",
                classificacao_risco=_risco_rotulo(e.prioridade),
                data_pedido=e.data_pedido,
                data_inclusao=_data_inclusao_iso(e),
                posicao_especialidade=pos,
                total_fila_especialidade=total_esp,
                posicao_fila_geral=pos_g,
                total_fila_geral=total_g,
                codigo_solicitacao_origem=getattr(e, "codigo_solicitacao_origem", "") or "",
                status=e.status or "",
                status_rotulo=_status_rotulo(e),
                data_agendada=e.data_agendada,
                hora_agendada=e.hora_agendada or "",
                medico_nome=e.medico_nome or "",
                unidade_nome=e.unidade_nome or "",
                resultado=e.resultado or "",
                realizado_em=realizado_em,
                motivo_cancelamento=e.motivo_remocao or "",
                cancelado_em=e.removido_em,
                cancelado_por=e.removido_por or "",
                link_destino=f"/fila-exames?registro={e.id}&q={e.id}",
            )
        )

    # Agrega também solicitações da Fila de Sangue do PSF (Laboratório Municipal)
    try:
        import json
        from app.models.lab_fase6 import FilaPsf, LabSigtapItem

        itens_psf = list(
            db.exec(
                select(FilaPsf)
                .where(FilaPsf.paciente_id.in_(ids_relacionados))
                .order_by(FilaPsf.data_solicitacao.desc(), FilaPsf.id.desc())
            ).all()
        )
        from app.services.lab_fase6 import extrair_motivo_cancelamento

        for fp in itens_psf:
            st = (fp.status or "").lower()
            st_unificado = "aguardando" if st in ("na_fila", "aguardando") else ("agendado" if st == "agendado" else ("realizado" if st in ("coletado", "concluido", "realizado") else st))

            desc_exames = "Exames Laboratoriais (Sangue)"
            if fp.sigtap_ids_json:
                try:
                    s_ids = json.loads(fp.sigtap_ids_json)
                    if isinstance(s_ids, list) and s_ids:
                        nomes_procs = []
                        for sid in s_ids[:5]:
                            sig_item = db.get(LabSigtapItem, sid) if isinstance(sid, int) else None
                            if sig_item:
                                nomes_procs.append(sig_item.nome)
                        if nomes_procs:
                            desc_exames = ", ".join(nomes_procs)
                            if len(s_ids) > 5:
                                desc_exames += f" (+{len(s_ids) - 5} exames)"
                except Exception:
                    pass

            demanda.append(
                DemandaItemOut(
                    id=fp.id or 0,
                    exame=desc_exames[:120],
                    especialidade="Patologia Clínica / Análises Clínicas",
                    nome_especialidade="Laboratório Municipal PSF",
                    tipo_fila="EXAMES DE SANGUE (PSF)",
                    prioridade=fp.prioridade or "rotina",
                    classificacao_risco=_risco_rotulo(fp.prioridade or "rotina"),
                    data_pedido=fp.data_solicitacao,
                    data_inclusao=fp.data_solicitacao.strftime("%d/%m/%Y") if fp.data_solicitacao else "",
                    posicao_especialidade=None,
                    total_fila_especialidade=None,
                    posicao_fila_geral=None,
                    total_fila_geral=None,
                    status=st_unificado,
                    status_rotulo="Na Fila" if st_unificado == "aguardando" else ("Agendado" if st_unificado == "agendado" else st_unificado.capitalize()),
                    data_agendada=fp.data_agendada,
                    hora_agendada=fp.hora_agendada or "",
                    medico_nome=fp.medico_solicitante or "",
                    unidade_nome=fp.unidade_psf or "Laboratório Municipal",
                    resultado="Realizado" if st == "realizado" else "",
                    realizado_em=fp.data_agendada if st in ("realizado", "coletado") else None,
                    motivo_cancelamento=(
                        (fp.motivo_cancelamento or "")
                        or extrair_motivo_cancelamento(fp.observacoes)
                        if st == "cancelado"
                        else ""
                    ),
                    link_destino=f"/lab/fila?q={fp.id}",
                )
            )
    except Exception:
        pass

    # Agrega também pedidos diretos do laboratório (SolicitacaoMestre)
    try:
        from app.models.lab_exames import SigtapProcedimento
        from app.models.lab_fase6 import ItemSolic, SolicitacaoMestre

        mestres = list(
            db.exec(
                select(SolicitacaoMestre)
                .where(SolicitacaoMestre.paciente_id.in_(ids_relacionados))
                .order_by(SolicitacaoMestre.data_agendada.desc(), SolicitacaoMestre.id.desc())
            ).all()
        )
        mestre_ids = [sm.id for sm in mestres if sm.id is not None]
        itens_por_mestre: dict[int, list[ItemSolic]] = {}
        procs_map: dict[int, SigtapProcedimento] = {}
        if mestre_ids:
            todos_itens_sm = list(
                db.exec(select(ItemSolic).where(ItemSolic.solicitacao_id.in_(mestre_ids))).all()
            )
            sigtap_ids = {it.sigtap_id for it in todos_itens_sm if it.sigtap_id}
            if sigtap_ids:
                for sp in db.exec(select(SigtapProcedimento).where(SigtapProcedimento.id.in_(sigtap_ids))).all():
                    if sp.id is not None:
                        procs_map[sp.id] = sp
            for it in todos_itens_sm:
                itens_por_mestre.setdefault(it.solicitacao_id, []).append(it)

        for sm in mestres:
            st = (sm.status or "").lower()
            st_unificado = (
                "aguardando" if st in ("solicitado", "na_fila", "aguardando")
                else ("agendado" if st in ("agendado", "coletado", "aguardando_conferencia", "em_revisao_secretaria")
                else ("realizado" if st in ("realizado", "concluido") else st))
            )
            itens_sm = itens_por_mestre.get(sm.id or 0, [])
            nomes = [
                (procs_map[it.sigtap_id].descricao or procs_map[it.sigtap_id].codigo)
                for it in itens_sm
                if it.sigtap_id in procs_map
            ]
            desc_mestres = ", ".join(nomes[:5]) if nomes else "Exames Laboratoriais"
            if len(nomes) > 5:
                desc_mestres += f" (+{len(nomes) - 5} exames)"

            dt_pedido_sm = sm.data_agendada
            realizado_d = None
            if st == "realizado":
                realizado_d = (
                    sm.resultado_em.date()
                    if getattr(sm, "resultado_em", None)
                    else (sm.coletado_em.date() if getattr(sm, "coletado_em", None) else sm.data_agendada)
                )
            rotulo_st = {
                "realizado": "Realizado",
                "recepcionado": "Recepcionado",
                "coletado": "Coletado",
                "em_revisao_secretaria": "Em Auditoria",
                "cancelado": "Cancelado",
            }.get(st, "Agendado")
            tem_laudo = bool(getattr(sm, "laudo_arquivo_id", None))
            demanda.append(
                DemandaItemOut(
                    id=sm.id or 0,
                    exame=desc_mestres[:120],
                    especialidade="Análises Clínicas / Laboratório",
                    nome_especialidade="Laboratório Municipal",
                    tipo_fila="EXAMES DE SANGUE (LABORATÓRIO)",
                    prioridade="rotina",
                    classificacao_risco=_risco_rotulo("rotina"),
                    data_pedido=dt_pedido_sm,
                    data_inclusao=dt_pedido_sm.strftime("%d/%m/%Y") if dt_pedido_sm else "",
                    posicao_especialidade=None,
                    total_fila_especialidade=None,
                    posicao_fila_geral=None,
                    total_fila_geral=None,
                    status=st_unificado,
                    status_rotulo=rotulo_st,
                    data_agendada=sm.data_agendada,
                    hora_agendada=sm.hora_agendada or "",
                    medico_nome=sm.medico_solicitante or "",
                    unidade_nome=getattr(sm, "laboratorio_nome_snapshot", "") or sm.unidade_psf or "Laboratório",
                    resultado="Laudo Oficial (PDF)" if tem_laudo else ("Realizado" if st == "realizado" else ""),
                    tem_laudo=tem_laudo,
                    realizado_em=realizado_d,
                    motivo_cancelamento=(sm.observacao_laboratorio or "") if st == "cancelado" else "",
                    link_destino=f"/lab/recepcao?q={sm.id}",
                )
            )
    except Exception:
        import logging
        logging.getLogger("uvicorn.error").warning("Falha ao agregar pedidos laboratoriais no perfil do paciente", exc_info=True)

    # Ordena a demanda unificada por data do pedido decrescente
    demanda.sort(key=lambda d: d.data_pedido or date.min, reverse=True)
    hist_rows = list(
        db.exec(
            select(PacienteHistorico)
            .where(PacienteHistorico.paciente_id == pid)
            .order_by(PacienteHistorico.registrado_em.desc(), PacienteHistorico.id.desc())
        ).all()
    )
    historico = [
        PacienteHistoricoOut(
            id=h.id,
            tipo_evento=h.tipo_evento or "",
            motivo=h.motivo or "",
            descricao=h.descricao or "",
            origem=h.origem or "",
            exames_baixados_qtd=h.exames_baixados_qtd or 0,
            exames_baixados_ids=h.exames_baixados_ids or "",
            registrado_por=h.registrado_por or "",
            registrado_em=h.registrado_em,
        )
        for h in hist_rows
    ]
    # Inclui remoções/baixas registradas diretamente nos itens inativos caso não tenham entrada separada
    removidos = list(
        db.exec(
            select(ExameFila)
            .where(
                ExameFila.paciente_id == pid,
                ExameFila.ativo == False,  # noqa: E712
                ExameFila.motivo_remocao != "",
            )
            .order_by(ExameFila.removido_em.desc(), ExameFila.id.desc())
        ).all()
    )
    ids_ja_citados = {
        int(x.strip())
        for h in hist_rows
        for x in (h.exames_baixados_ids or "").split(",")
        if x.strip().isdigit()
    }
    for rem in removidos:
        if rem.id and rem.id not in ids_ja_citados:
            historico.append(
                PacienteHistoricoOut(
                    id=None,
                    tipo_evento="BAIXA_FILA",
                    motivo=f"Remoção de {rem.exame or 'solicitação'}",
                    descricao=rem.motivo_remocao or "",
                    origem="Fila TFD",
                    exames_baixados_qtd=1,
                    exames_baixados_ids=str(rem.id),
                    registrado_por=rem.removido_por or "",
                    registrado_em=rem.removido_em,
                )
            )
    historico.sort(key=lambda h: str(h.registrado_em or ""), reverse=True)

    return PacientePerfilOut(
        paciente=PacienteOut(**obj.model_dump()),
        unidade_saude_nome=unidade_nome,
        unidades_vinculadas=_unidades_vinculadas_paciente(db, obj),
        demanda=demanda,
        historico=historico,
    )


@router.get("/pacientes/{pid}/demanda/exportar")
def exportar_demanda(
    pid: int,
    request: Request = None,
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_pacientes")),
):
    """Demanda reprimida do paciente em XLSX (ordem cronológica + posição)."""
    from app.services.export_xlsx import resposta_xlsx

    perfil = perfil_paciente(pid, db, ator)
    demandas_ordenadas = sorted(
        perfil.demanda,
        key=lambda d: ((d.exame or "").strip().lower(), str(d.data_pedido or d.data_inclusao or ""))
    )
    linhas = [{
        "inclusao": d.data_inclusao,
        "especialidade": d.nome_especialidade or d.especialidade or d.tipo_fila,
        "procedimento": d.exame,
        "risco": d.classificacao_risco,
        "posicao_geral": f"{d.posicao_fila_geral}º de {d.total_fila_geral}" if d.posicao_fila_geral else "",
        "posicao_especialidade": f"{d.posicao_especialidade}º de {d.total_fila_especialidade}" if d.posicao_especialidade else "",
        "status": d.status_rotulo,
        "motivo_cancelamento": d.motivo_cancelamento if (d.status or "").lower() == "cancelado" else "",
    } for d in demandas_ordenadas]
    return resposta_xlsx(
        f"Demanda reprimida — {perfil.paciente.nome}",
        ator.nome or ator.username,
        [
            {"chave": "inclusao", "rotulo": "Data de inclusão", "largura": 18},
            {"chave": "especialidade", "rotulo": "Especialidade", "largura": 30},
            {"chave": "procedimento", "rotulo": "Procedimento", "largura": 40},
            {"chave": "risco", "rotulo": "Classificação de risco", "largura": 18},
            {"chave": "posicao_geral", "rotulo": "Posição na Fila (Tipo)", "largura": 22},
            {"chave": "posicao_especialidade", "rotulo": "Posição na Especialidade", "largura": 22},
            {"chave": "status", "rotulo": "Status", "largura": 24},
            {"chave": "motivo_cancelamento", "rotulo": "Motivo do cancelamento", "largura": 40},
        ],
        linhas,
        "demanda_reprimida",
        user_id=ator.id if ator else None,
        filtros={"paciente_id": pid},
        request=request,
    )


def _paciente_possui_vinculos(db: Session, pid: int) -> bool:
    """Verifica se há registros assistenciais/financeiros referenciando o paciente (exceto histórico cadastral)."""
    from sqlalchemy import inspect as sa_inspect, literal
    from sqlmodel import SQLModel

    try:
        conn = db.connection()
        existentes = set(sa_inspect(conn).get_table_names())
    except Exception:
        existentes = set()

    for table in SQLModel.metadata.tables.values():
        if table.name in ("tfd_pacientes", "tfd_pacientes_historico"):
            continue
        if existentes and table.name not in existentes:
            continue
        fk_cols = [
            fk.parent
            for fk in table.foreign_keys
            if fk.column.table.name == "tfd_pacientes" and fk.column.name == "id"
        ]
        if not fk_cols:
            continue
        cond = or_(*(col == pid for col in fk_cols))
        try:
            with db.begin_nested():
                hit = db.execute(select(literal(1)).select_from(table).where(cond).limit(1)).first()
                if hit is not None:
                    return True
        except Exception:
            continue
    return False


def _inativar_paciente_por_vinculos(db: Session, obj: Paciente, ator: User | None) -> None:
    obj.situacao_cadastral = "inativo"
    obj.situacao_atualizada_em = datetime.utcnow()
    if not (obj.motivo_situacao or "").strip():
        obj.motivo_situacao = "Cadastro excluído/inativado pelo operador (vínculos assistenciais preservados)"
    autor_nome = (
        (ator.nome or ator.username) if isinstance(ator, User) else "Operador"
    )
    db.add(obj)
    db.add(
        PacienteHistorico(
            paciente_id=obj.id or 0,
            tipo_evento="inativacao",
            motivo="Exclusão lógica com preservação de vínculos",
            descricao="Paciente inativado ao solicitar exclusão para preservar integridade dos atendimentos vinculados.",
            usuario_nome=autor_nome,
            origem="painel",
        )
    )
    db.commit()


@router.delete("/pacientes/{pid}", status_code=204)
def excluir_paciente(
    pid: int,
    db: Session = Depends(get_db),
    ator: User | None = Depends(need_perm("tfd_pacientes", "excluir")),
):
    obj = db.get(Paciente, pid)
    if not obj:
        raise HTTPException(404, "Paciente não encontrado")
    if obj.eh_teste or (obj.nome or "").strip().lower() == "testes":
        raise HTTPException(400, "O paciente padrão de testes do sistema não pode ser excluído.")

    if _paciente_possui_vinculos(db, pid):
        _inativar_paciente_por_vinculos(db, obj, ator)
        return None

    try:
        from sqlmodel import delete as sql_delete

        db.execute(sql_delete(PacienteHistorico).where(PacienteHistorico.paciente_id == pid))
        db.delete(obj)
        db.commit()
    except IntegrityError:
        db.rollback()
        obj_atual = db.get(Paciente, pid)
        if obj_atual:
            _inativar_paciente_por_vinculos(db, obj_atual, ator)


# ---------- Veículos (frota) ----------
@router.get("/veiculos", response_model=Pagina[VeiculoOut])
def listar_veiculos(
    q: str = "",
    ativo: bool | None = None,
    status: str | None = None,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=100000),
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("tfd_frota", "tfd_frota_gestao", "tfd_motoristas", "tfd", "tfd_viagens", "usuarios")),
):
    filtros = []
    if q.strip():
        filtros.append(
            (Veiculo.placa.ilike(f"%{q.strip()}%"))
            | (ilike_sem_acento(db, Veiculo.modelo, q.strip()))
        )
    if ativo is not None:
        filtros.append(Veiculo.ativo == ativo)
    if status:
        filtros.append(Veiculo.status == status)
    base = select(Veiculo)
    if filtros:
        base = base.where(*filtros)
    base = base.order_by(Veiculo.placa)
    total = db.exec(select(func.count()).select_from(base.subquery())).one() or 0
    meta = paginar(total, page, limit)
    rows = db.exec(base.offset(meta["offset"]).limit(limit)).all()
    return {"data": rows, "total": total, "page": meta["page"], "pages": meta["pages"]}


@router.post("/veiculos", response_model=VeiculoOut, status_code=201)
def criar_veiculo(
    data: VeiculoIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("tfd_frota", "tfd_frota_gestao", "tfd_motoristas", "tfd", "usuarios", acoes=("criar",))),
):
    placa = data.placa.strip().upper()
    if db.exec(select(Veiculo).where(Veiculo.placa == placa)).first():
        raise HTTPException(400, "Placa já cadastrada")
    obj = Veiculo(**{**data.model_dump(), "placa": placa})
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj



@router.put("/veiculos/{vid}", response_model=VeiculoOut)
def atualizar_veiculo(
    vid: int,
    data: VeiculoIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("tfd_frota", "tfd_frota_gestao", "tfd_motoristas", "tfd", "usuarios", acoes=("editar",))),
):
    obj = db.get(Veiculo, vid)
    if not obj:
        raise HTTPException(404, "Veículo não encontrado")
    placa = data.placa.strip().upper()
    existente = db.exec(select(Veiculo).where(Veiculo.placa == placa, Veiculo.id != vid)).first()
    if existente:
        raise HTTPException(400, "Placa já cadastrada em outro veículo")
    for k, v in data.model_dump().items():
        setattr(obj, k, v.strip().upper() if k == "placa" else v)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj


@router.post("/veiculos/{vid}/manutencao", response_model=VeiculoOut)
def gerenciar_manutencao_veiculo(
    vid: int,
    data: VeiculoManutencaoIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("tfd_frota", "tfd_frota_gestao", "tfd_motoristas", "tfd", "usuarios", acoes=("editar",))),
):
    obj = db.get(Veiculo, vid)
    if not obj:
        raise HTTPException(404, "Veículo não encontrado")
    if data.em_manutencao:
        obj.status = "manutencao"
        obj.manutencao_motivo = (data.motivo or "").strip()
        obj.manutencao_data_entrada = data.data_entrada
        obj.manutencao_indefinida = bool(data.indefinida)
        obj.manutencao_previsao_retorno = None if data.indefinida else data.previsao_retorno
    else:
        obj.status = "disponivel"
        obj.manutencao_motivo = ""
        obj.manutencao_data_entrada = None
        obj.manutencao_previsao_retorno = None
        obj.manutencao_indefinida = False
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj



@router.delete("/veiculos/{vid}", status_code=204)
def excluir_veiculo(
    vid: int,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("tfd_frota", "tfd_frota_gestao", "tfd_motoristas", "tfd", "usuarios", acoes=("excluir",))),
):
    obj = db.get(Veiculo, vid)
    if not obj:
        raise HTTPException(404, "Veículo não encontrado")
    vinculado = db.exec(select(Viagem).where(Viagem.veiculo_id == vid).limit(1)).first()
    if vinculado:
        # Preserva histórico das viagens vinculadas: inativa em vez de apagar do banco
        obj.ativo = False
        db.add(obj)
        db.commit()
        return
    try:
        db.delete(obj)
        db.commit()
    except Exception:
        db.rollback()
        obj.ativo = False
        db.add(obj)
        db.commit()


def _resolver_motorista(db: Session, motorista_id, motorista_txt: str) -> tuple:
    """Snapshot do motorista: ID vinculado (quando escolhido no cadastro) + nome exibido."""
    if motorista_id:
        mot = db.get(Motorista, int(motorista_id))
        if not mot:
            raise HTTPException(404, "Motorista não encontrado")
        nome = (motorista_txt or "").strip() or mot.nome
        return mot.id, nome[:120]
    return None, (motorista_txt or "")[:120]


# ---------- Motoristas ----------
@router.get("/motoristas", response_model=Pagina[MotoristaOut])
def listar_motoristas(
    q: str = "",
    ativos: bool | None = None,
    page: int = 1,
    limit: int = 100,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("tfd_frota", "tfd_frota_gestao", "tfd_motoristas", "tfd", "tfd_viagens", "usuarios")),
):
    base = select(Motorista).order_by(Motorista.nome)
    filtros = []
    if q.strip():
        like = f"%{q.strip()}%"
        filtros.append(
            (ilike_sem_acento(db, Motorista.nome, q.strip()))
            | (Motorista.cpf.ilike(like))
        )
    if ativos is not None:
        filtros.append(Motorista.ativo == ativos)
    if filtros:
        base = select(Motorista).where(*filtros).order_by(Motorista.nome)
    total = db.exec(select(func.count()).select_from(base.subquery())).one() or 0
    meta = paginar(total, page, limit)
    rows = db.exec(base.offset(meta["offset"]).limit(limit)).all()
    return {"data": rows, "total": total, "page": meta["page"], "pages": meta["pages"]}


@router.post("/motoristas", response_model=MotoristaOut, status_code=201)
def criar_motorista(
    data: MotoristaIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("tfd_frota", "tfd_frota_gestao", "tfd_motoristas", "tfd", "usuarios", acoes=("criar",))),
):
    nome = data.nome.strip()
    cpf = "".join(c for c in (data.cpf or "") if c.isdigit())[:11]
    if cpf and db.exec(select(Motorista).where(Motorista.cpf == cpf)).first():
        raise HTTPException(400, "CPF já cadastrado")
    obj = Motorista(**{**data.model_dump(), "nome": nome, "cpf": cpf})
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj



@router.put("/motoristas/{mid}", response_model=MotoristaOut)
def atualizar_motorista(
    mid: int,
    data: MotoristaIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("tfd_frota", "tfd_frota_gestao", "tfd_motoristas", "tfd", "usuarios", acoes=("editar",))),
):
    obj = db.get(Motorista, mid)
    if not obj:
        raise HTTPException(404, "Motorista não encontrado")
    cpf = "".join(c for c in (data.cpf or "") if c.isdigit())[:11]
    if cpf and db.exec(select(Motorista).where(Motorista.cpf == cpf, Motorista.id != mid)).first():
        raise HTTPException(400, "CPF já cadastrado")
    for k, v in data.model_dump().items():
        setattr(obj, k, v)
    obj.nome = data.nome.strip()
    obj.cpf = cpf
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj



@router.delete("/motoristas/{mid}", status_code=204)
def excluir_motorista(
    mid: int,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("tfd_frota", "tfd_frota_gestao", "tfd_motoristas", "tfd", "usuarios", acoes=("excluir",))),
):
    obj = db.get(Motorista, mid)
    if not obj:
        raise HTTPException(404, "Motorista não encontrado")
    vinculado = db.exec(select(Viagem).where(Viagem.motorista_id == mid).limit(1)).first()
    if vinculado:
        # Preserva histórico das viagens: inativa em vez de apagar.
        obj.ativo = False
        db.add(obj)
        db.commit()
        return
    db.delete(obj)
    db.commit()


# ---------- Viagens ----------
def _filtro_mes_ou_ano(col, mes: str | None, ano: int | None):
    """Retorna filtros sargáveis de intervalo de datas (sem func.to_char)."""
    if mes:
        try:
            y, m = (int(x) for x in mes.split("-"))
            ini = date(y, m, 1)
            fim = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
            return [col >= ini, col < fim]
        except ValueError:
            return []
    if ano:
        return [col >= date(ano, 1, 1), col < date(ano + 1, 1, 1)]
    return []


@router.get("/viagens", response_model=Pagina[ViagemOut])
def listar_viagens(
    status_: str | None = Query(default=None, alias="status"),
    mes: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    ano: int | None = Query(default=None, ge=2000, le=2100),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=100000),
    db: Session = Depends(get_db),
    _=Depends(need_perm("tfd_viagens")),
):
    base = select(Viagem).order_by(Viagem.data_viagem.desc())
    filtros = []
    if status_:
        filtros.append(Viagem.status == status_)
    filtros.extend(_filtro_mes_ou_ano(Viagem.data_viagem, mes, ano))
    if filtros:
        base = select(Viagem).where(*filtros).order_by(Viagem.data_viagem.desc())
    total = db.exec(select(func.count()).select_from(base.subquery())).one() or 0
    meta = paginar(total, page, limit)

    viagens = list(db.exec(base.offset(meta["offset"]).limit(limit)).all())
    v_ids = [v.id for v in viagens if v.id]

    contagens: dict[int, int] = {}
    if v_ids:
        contagens_rows = db.exec(
            select(ViagemPaciente.viagem_id, func.count(ViagemPaciente.id))
            .where(ViagemPaciente.viagem_id.in_(v_ids))
            .group_by(ViagemPaciente.viagem_id)
        ).all()
        contagens = dict(contagens_rows)

    veic_ids = {v.veiculo_id for v in viagens if v.veiculo_id}
    veics_map: dict[int, Veiculo] = {}
    if veic_ids:
        veics = db.exec(select(Veiculo).where(Veiculo.id.in_(veic_ids))).all()
        veics_map = {veh.id: veh for veh in veics}

    out: list[ViagemOut] = []
    for v in viagens:
        veh = veics_map.get(v.veiculo_id) if v.veiculo_id else None
        n = contagens.get(v.id, 0)
        out.append(
            ViagemOut(
                **v.model_dump(),
                passageiros=n,
                veiculo_placa=veh.placa if veh else "",
                veiculo_modelo=veh.modelo if veh else "",
            )
        )
    return {"data": out, "total": total, "page": meta["page"], "pages": meta["pages"]}


@router.get("/viagens/exportar")
def exportar_viagens(
    status_: str | None = Query(default=None, alias="status"),
    mes: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    ano: int | None = Query(default=None, ge=2000, le=2100),
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_viagens")),
):
    """Viagens do TFD em XLSX respeitando os filtros ativos."""
    from app.services.export_xlsx import resposta_xlsx

    contagem = (
        select(
            ViagemPaciente.viagem_id.label("viagem_id"),
            func.count(ViagemPaciente.id).label("total"),
        )
        .group_by(ViagemPaciente.viagem_id)
        .subquery()
    )
    base = (
        select(Viagem, Veiculo.placa, func.coalesce(contagem.c.total, 0))
        .outerjoin(Veiculo, Veiculo.id == Viagem.veiculo_id)
        .outerjoin(contagem, contagem.c.viagem_id == Viagem.id)
        .order_by(Viagem.data_viagem.desc())
    )
    filtros = []
    if status_:
        filtros.append(Viagem.status == status_)
    filtros.extend(_filtro_mes_ou_ano(Viagem.data_viagem, mes, ano))
    if filtros:
        base = base.where(*filtros)
    linhas = []
    for v, placa, n in db.exec(base.limit(20000)).all():
        linhas.append({
            "data": v.data_viagem, "hora": v.hora_saida or "", "destino": v.destino,
            "unidade": v.unidade or "", "motorista": v.motorista or "",
            "veiculo": placa or "", "passageiros": int(n or 0),
            "status": v.status, "finalidade": v.finalidade or "",
        })
    return resposta_xlsx(
        "Viagens do TFD", ator.nome or ator.username,
        [
            {"chave": "data", "rotulo": "Data", "largura": 14, "formato": "data"},
            {"chave": "hora", "rotulo": "Saída", "largura": 10},
            {"chave": "destino", "rotulo": "Destino", "largura": 30},
            {"chave": "unidade", "rotulo": "Unidade", "largura": 30},
            {"chave": "motorista", "rotulo": "Motorista", "largura": 24},
            {"chave": "veiculo", "rotulo": "Veículo", "largura": 12},
            {"chave": "passageiros", "rotulo": "Passageiros", "largura": 12},
            {"chave": "status", "rotulo": "Status", "largura": 14},
            {"chave": "finalidade", "rotulo": "Finalidade", "largura": 16},
        ],
        linhas, "viagens_tfd",
    )


@router.post("/viagens", response_model=ViagemOut, status_code=201)
def criar_viagem(
    data: ViagemIn, db: Session = Depends(get_db), ator: User = Depends(need_perm("tfd_viagens", "criar"))
):
    exige_permissao_viagem_passada(ator, data.data_viagem)
    exige_sem_retroativo(ator, data.data_viagem, True)
    mid, mnome = _resolver_motorista(db, data.motorista_id, data.motorista)
    dados = data.model_dump()
    if not (dados.get("hora_saida") or "").strip():
        hora_auto, ret_auto = _calcular_horario_automatico_viagem(db, data.destino, data.data_viagem)
        dados["hora_saida"] = hora_auto
        if not (dados.get("hora_retorno") or "").strip():
            dados["hora_retorno"] = ret_auto
    elif not (dados.get("hora_retorno") or "").strip():
        dados["hora_retorno"] = _somar_horas_hhmm(dados["hora_saida"], 9)
    confirmou = bool(getattr(data, "confirmar_sobreposicao", False))
    _exigir_sem_conflito(db, data.data_viagem, dados["hora_saida"], dados["hora_retorno"],
                         data.veiculo_id, mid, mnome, permitir_sobreposicao=confirmou)
    dados.pop("confirmar_sobreposicao", None)
    if confirmou:
        dados["viagem_dobrada"] = True
    obj = Viagem(**{**dados, "motorista_id": mid, "motorista": mnome})
    db.add(obj)
    db.commit()
    db.refresh(obj)
    placa = modelo = ""
    if obj.veiculo_id:
        veh = db.get(Veiculo, obj.veiculo_id)
        placa = veh.placa if veh else ""
        modelo = veh.modelo if veh else ""
    return ViagemOut(**obj.model_dump(), passageiros=0, veiculo_placa=placa, veiculo_modelo=modelo)


@router.post("/viagens/importar-word/preview", response_model=ImportarViagensWordPreviewOut)
async def preview_importar_word(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_viagens", "criar")),
):
    """Lê um arquivo do Word (.docx) contendo Ordens de Circulação de Veículos e retorna o preview das viagens e passageiros."""
    if not file.filename or not file.filename.lower().endswith(".docx"):
        raise HTTPException(
            status_code=400,
            detail="Por favor, envie um arquivo Word no formato .docx. Arquivos no formato antigo (.doc) devem ser salvos como .docx no Word antes de importar.",
        )

    content = await file.read(20 * 1024 * 1024 + 1)
    if len(content) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Arquivo Word acima do limite de 20 MB.")
    if not content:
        raise HTTPException(status_code=400, detail="Arquivo vazio enviado.")

    from app.services.importador_word_viagens import (
        parse_word_ordem_viagens,
        enriquecer_preview_com_banco,
    )

    try:
        viagens_parsed = parse_word_ordem_viagens(content, file.filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Erro ao processar o arquivo Word: {e}")

    viagens_enriquecidas = enriquecer_preview_com_banco(db, viagens_parsed)
    total_pax = sum(len(v.get("passageiros", [])) for v in viagens_enriquecidas)

    return ImportarViagensWordPreviewOut(
        nome_arquivo=file.filename,
        total_viagens=len(viagens_enriquecidas),
        total_passageiros=total_pax,
        viagens=viagens_enriquecidas,
    )


@router.post("/viagens/importar-word/confirmar", response_model=ImportarViagensWordConfirmOut)
def confirmar_importar_word(
    data: ImportarViagensWordConfirmIn,
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_viagens", "criar")),
):
    """Confirma a importação das viagens e passageiros do Word previamente validados."""
    if not data.viagens:
        raise HTTPException(status_code=400, detail="Nenhuma viagem informada para importação.")

    from app.services.importador_word_viagens import executar_importacao_viagens

    try:
        resultado = executar_importacao_viagens(
            db, [v.model_dump() for v in data.viagens], ator
        )
        return ImportarViagensWordConfirmOut(**resultado)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro ao salvar importação: {e}")



@router.put("/viagens/{vid}", response_model=ViagemOut)
def atualizar_viagem(
    vid: int, data: ViagemIn, db: Session = Depends(get_db), ator: User = Depends(need_perm("tfd_viagens", "editar"))
):
    obj = db.get(Viagem, vid)
    if not obj:
        raise HTTPException(404, "Viagem não encontrada")
    exige_permissao_viagem_passada(ator, obj.data_viagem)
    exige_permissao_viagem_passada(ator, data.data_viagem)
    exige_sem_retroativo(ator, data.data_viagem, data.data_viagem != obj.data_viagem)
    mid, mnome = _resolver_motorista(db, data.motorista_id, data.motorista)
    confirmou = bool(getattr(data, "confirmar_sobreposicao", False))
    _exigir_sem_conflito(db, data.data_viagem, data.hora_saida, data.hora_retorno,
                         data.veiculo_id, mid, mnome, ignorar_id=vid,
                         permitir_sobreposicao=confirmou)
    campos = data.model_dump()
    campos.pop("confirmar_sobreposicao", None)
    if confirmou:
        campos["viagem_dobrada"] = True
    elif "viagem_dobrada" not in data.model_fields_set:
        # Edição comum não desmarca uma viagem dobrada já confirmada.
        campos.pop("viagem_dobrada", None)
    for k, v in campos.items():
        setattr(obj, k, v)
    obj.motorista_id = mid
    obj.motorista = mnome
    db.add(obj)
    db.commit()
    db.refresh(obj)
    n = db.exec(
        select(func.count(ViagemPaciente.id)).where(ViagemPaciente.viagem_id == vid)
    ).one()
    placa = modelo = ""
    if obj.veiculo_id:
        veh = db.get(Veiculo, obj.veiculo_id)
        placa = veh.placa if veh else ""
        modelo = veh.modelo if veh else ""
    return ViagemOut(**obj.model_dump(), passageiros=n or 0, veiculo_placa=placa, veiculo_modelo=modelo)


@router.patch("/viagens/{vid}/veiculo", response_model=ViagemOut)
def trocar_veiculo_viagem(
    vid: int,
    data: dict,
    db: Session = Depends(get_db),
    ator: User = Depends(need_any_perm("tfd_viagens", "tfd_frota_gestao", acoes=("editar",))),
):
    """Troca rápida de veículo na visão semanal (seletor direto no card)."""

    obj = db.exec(select(Viagem).where(Viagem.id == vid).with_for_update()).first()
    if not obj:
        raise HTTPException(404, "Viagem não encontrada")
    exige_permissao_viagem_passada(ator, obj.data_viagem)
    veiculo_id = (data or {}).get("veiculo_id")
    if veiculo_id is not None and veiculo_id != "":
        try:
            veiculo_id = int(veiculo_id)
        except (TypeError, ValueError):
            raise HTTPException(400, "Veículo inválido")
        veh = db.get(Veiculo, veiculo_id)
        if not veh or not veh.ativo:
            raise HTTPException(404, "Veículo não encontrado")
        obj.veiculo_id = veiculo_id
    else:
        # "A definir": viagem salva sem veículo vinculado.
        obj.veiculo_id = None
    if (data or {}).get("motorista_id") is not None and (data or {}).get("motorista_id") != "":
        mid, mnome = _resolver_motorista(db, (data or {}).get("motorista_id"), str((data or {}).get("motorista") or ""))
        obj.motorista_id = mid
        obj.motorista = mnome
    elif (data or {}).get("motorista") is not None:
        obj.motorista = str((data or {}).get("motorista") or "")[:120]
        if not obj.motorista:
            obj.motorista_id = None
    confirmou = bool((data or {}).get("confirmar_sobreposicao"))
    _exigir_sem_conflito(db, obj.data_viagem, obj.hora_saida, obj.hora_retorno,
                         obj.veiculo_id, getattr(obj, "motorista_id", None),
                         obj.motorista, ignorar_id=vid,
                         permitir_sobreposicao=confirmou)
    if confirmou:
        obj.viagem_dobrada = True
    db.add(obj)
    db.flush()
    # Valida capacidade após a troca (assentos ocupados vs novo veículo).
    ocup, cap = _assentos(db, vid)
    if cap and ocup > cap:
        db.rollback()
        raise HTTPException(400, f"Veículo sem capacidade p/ esta viagem ({ocup}/{cap} assentos).")
    db.commit()
    db.refresh(obj)
    n = db.exec(
        select(func.count(ViagemPaciente.id)).where(ViagemPaciente.viagem_id == vid)
    ).one()
    placa = ""
    modelo = ""
    if obj.veiculo_id:
        veh = db.get(Veiculo, obj.veiculo_id)
        placa = veh.placa if veh else ""
        modelo = veh.modelo if veh else ""
    return ViagemOut(**obj.model_dump(), passageiros=n or 0, veiculo_placa=placa, veiculo_modelo=modelo)


@router.delete("/viagens/{vid}", status_code=204)
def excluir_viagem(vid: int, db: Session = Depends(get_db), ator: User = Depends(need_perm("tfd_viagens", "excluir"))):
    obj = db.get(Viagem, vid)
    if not obj:
        raise HTTPException(404, "Viagem não encontrada")
    exige_permissao_passageiros_viagem_passada(ator, obj.data_viagem)
    for vp in db.exec(select(ViagemPaciente).where(ViagemPaciente.viagem_id == vid)).all():
        if vp.viagem_fila_id:
            fila = db.get(ViagemFila, vp.viagem_fila_id)
            if fila and fila.status == "alocado":
                fila.status = "aguardando"
                db.add(fila)
        else:
            # Passageiro avulso (sem vínculo de fila): recria entrada na fila p/ não perder o agendamento.
            pac = db.get(Paciente, vp.paciente_id)
            if pac:
                db.add(ViagemFila(
                    paciente_id=vp.paciente_id,
                    destino=obj.destino or "A definir",
                    unidade=vp.unidade or obj.unidade or "",
                    tratamento=vp.tratamento or "",
                    data_consulta=obj.data_viagem,
                    hora_consulta=vp.hora_consulta or "",
                    acompanhante=bool((vp.acompanhante or "").strip() or vp.acompanhante_id),
                    acompanhante_id=getattr(vp, "acompanhante_id", None),
                    acompanhante_nome=(vp.acompanhante or "")[:150],
                    acompanhante_cpf=getattr(vp, "acompanhante_cpf", "") or "",
                    status="aguardando",
                ))
        db.delete(vp)
    db.flush()
    db.delete(obj)
    db.commit()


@router.get("/viagens/{vid}/passageiros", response_model=list[ViagemPacienteOut])
def listar_passageiros(vid: int, db: Session = Depends(get_db), _=Depends(need_perm("tfd_viagens"))):
    app_url = app_url_publica()
    out: list[ViagemPacienteOut] = []
    for vp in db.exec(select(ViagemPaciente).where(ViagemPaciente.viagem_id == vid)).all():
        pac = db.get(Paciente, vp.paciente_id)
        prio = getattr(vp, "prioridade", "") or ""
        if not prio and vp.viagem_fila_id:
            vf = db.get(ViagemFila, vp.viagem_fila_id)
            if vf and vf.prioridade:
                prio = vf.prioridade
        if not getattr(vp, "token_confirmacao", ""):
            import secrets
            vp.token_confirmacao = secrets.token_urlsafe(24)
            db.add(vp)
            db.commit()
            db.refresh(vp)
        link_conf = f"{app_url}/confirmar-presenca/{vp.token_confirmacao}" if getattr(vp, "token_confirmacao", "") else ""
        out.append(
            ViagemPacienteOut(
                **vp.model_dump(),
                paciente_nome=pac.nome if pac else "?",
                paciente_telefone=pac.telefone if pac else "",
                prioridade=prio,
                link_confirmacao=link_conf,
            )
        )
    return out


@router.post("/viagens/{vid}/passageiros", response_model=ViagemPacienteOut, status_code=201)
def add_passageiro(
    vid: int,
    data: ViagemPacienteIn,
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_viagens", "criar")),
):
    import secrets
    import os
    # Lock pessimista (SELECT ... FOR UPDATE) na linha da viagem para serializar alocações concorrentes e evitar race conditions / overbooking
    stmt_viagem = select(Viagem).where(Viagem.id == vid).with_for_update()
    viagem = db.exec(stmt_viagem).first()
    if not viagem:
        raise HTTPException(404, "Viagem não encontrada")
    if viagem.veiculo_id:
        db.exec(select(Veiculo).where(Veiculo.id == viagem.veiculo_id).with_for_update()).first()
    exige_permissao_passageiros_viagem_passada(ator, viagem.data_viagem)
    if not db.get(Paciente, data.paciente_id):
        raise HTTPException(404, "Paciente não encontrado")
    dup = db.exec(
        select(ViagemPaciente).where(
            ViagemPaciente.viagem_id == vid,
            ViagemPaciente.paciente_id == data.paciente_id,
        )
    ).first()
    if dup:
        raise HTTPException(400, "Paciente já está nesta viagem")
    fila = None
    if data.viagem_fila_id:
        fila = db.exec(
            select(ViagemFila).where(ViagemFila.id == data.viagem_fila_id).with_for_update()
        ).first()
        if not fila or fila.status != "aguardando":
            raise HTTPException(400, "Registro da fila indisponível")
        if fila.paciente_id != data.paciente_id:
            raise HTTPException(400, "Paciente divergente da fila")
        if viagem and (fila.destino or "").strip().upper() != (viagem.destino or "").strip().upper():
            raise HTTPException(
                400,
                f"O paciente só pode ser alocado em veículos cadastrados para o mesmo destino (ex: {fila.destino}).",
            )
    # Validação atômica prévia de assentos disponíveis antes da inserção
    ocup_antes, cap = _assentos(db, vid)
    assentos_novos = 2 if (data.acompanhante or data.acompanhante_id or (fila and fila.acompanhante)) else 1
    if cap and (ocup_antes + assentos_novos) > cap:
        raise HTTPException(400, f"Capacidade do veículo excedida ({ocup_antes + assentos_novos}/{cap} assentos).")

    obj = ViagemPaciente(viagem_id=vid, **data.model_dump())
    if not obj.token_confirmacao:
        obj.token_confirmacao = secrets.token_urlsafe(24)
    # Acompanhante via busca no sistema: resolve nome/CPF a partir do ID (manual continua válido).
    if data.acompanhante_id:
        acomp = db.get(Paciente, data.acompanhante_id)
        if not acomp:
            raise HTTPException(404, "Acompanhante não encontrado")
        if acomp.id == data.paciente_id:
            raise HTTPException(400, "Acompanhante não pode ser o próprio paciente")
        obj.acompanhante = data.acompanhante.strip() or acomp.nome
        obj.acompanhante_id = acomp.id
        obj.acompanhante_cpf = (data.acompanhante_cpf or acomp.cpf or "")[:14]
    if fila:
        obj.acompanhante = obj.acompanhante or (fila.acompanhante_nome or "") or ("Sim" if fila.acompanhante else "")
        if not obj.acompanhante_id and getattr(fila, "acompanhante_id", None):
            obj.acompanhante_id = fila.acompanhante_id
            obj.acompanhante_cpf = (fila.acompanhante_cpf or "")[:14]
            obj.acompanhante = obj.acompanhante or (fila.acompanhante_nome or "")
        obj.tratamento = obj.tratamento or fila.tratamento or ""
        obj.unidade = obj.unidade or fila.unidade or ""
        obj.hora_consulta = obj.hora_consulta or fila.hora_consulta or ""
        obj.observacoes = getattr(obj, "observacoes", "") or fila.observacoes or ""
    try:
        db.add(obj)
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(400, "Paciente já está nesta viagem")
    ocup, cap = _assentos(db, vid)
    if cap and ocup > cap:
        db.rollback()
        raise HTTPException(400, f"Capacidade do veículo excedida ({ocup}/{cap} assentos).")
    if fila:
        fila.status = "alocado"
        db.add(fila)
    db.commit()
    db.refresh(obj)
    pac = db.get(Paciente, obj.paciente_id)
    prio = (fila.prioridade if fila and fila.prioridade else "")
    app_url = app_url_publica()
    link_conf = f"{app_url}/confirmar-presenca/{obj.token_confirmacao}" if obj.token_confirmacao else ""
    return ViagemPacienteOut(
        **obj.model_dump(),
        paciente_nome=pac.nome if pac else "",
        paciente_telefone=pac.telefone if pac else "",
        prioridade=prio,
        link_confirmacao=link_conf,
    )


@router.delete("/viagens/{vid}/passageiros/{vpid}", status_code=204)
def remover_passageiro(
    vid: int,
    vpid: int,
    acao: str = Query(
        default="voltar_fila",
        pattern="^(voltar_fila|remover_fila)$",
        description="voltar_fila devolve o pedido à fila; remover_fila cancela o pedido.",
    ),
    motivo: str = "",
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_viagens", "excluir")),
):
    viagem = db.get(Viagem, vid)
    if not viagem:
        raise HTTPException(404, "Viagem não encontrada")
    exige_permissao_passageiros_viagem_passada(ator, viagem.data_viagem)
    obj = db.get(ViagemPaciente, vpid)
    if not obj or obj.viagem_id != vid:
        raise HTTPException(404, "Passageiro não encontrado")
    motivo_limpo = (motivo or "").strip()
    if acao == "remover_fila" and not motivo_limpo:
        raise HTTPException(400, "Informe a justificativa para remover o pedido da fila.")
    if obj.viagem_fila_id:
        fila = db.get(ViagemFila, obj.viagem_fila_id)
        if fila and fila.status == "alocado":
            if acao == "remover_fila":
                import json as _json
                from app.models.audit import AuditLog

                fila.status = "cancelado"
                fila.motivo_cancelamento = motivo_limpo[:500]
                obs_extra = (
                    f"[Removido da viagem #{vid} em {date.today().strftime('%d/%m/%Y')} "
                    f"por {(getattr(ator, 'nome', '') or getattr(ator, 'username', '') or 'operador')}: "
                    f"{motivo_limpo}]"
                )
                fila.observacoes = (
                    f"{fila.observacoes} {obs_extra}".strip()
                    if fila.observacoes
                    else obs_extra
                )[:500]
                db.add(AuditLog(
                    user_id=ator.id,
                    user_name=(getattr(ator, "nome", "") or getattr(ator, "username", "") or "Operador")[:120],
                    action="TFD_VIAGEM_FILA_CANCEL",
                    entity="TFD_VIAGEM_FILA",
                    entity_id=fila.id,
                    details=_json.dumps({
                        "evento": "remocao_fila_viagem_por_passageiro",
                        "motivo": motivo_limpo[:500],
                        "viagem_id": vid,
                        "viagem_paciente_id": vpid,
                        "paciente_id": obj.paciente_id,
                    }, ensure_ascii=False)[:2000],
                    timestamp=agora_local_naive(),
                ))
            else:
                fila.status = "aguardando"
            db.add(fila)
    elif acao == "remover_fila":
        import json as _json
        from app.models.audit import AuditLog

        db.add(AuditLog(
            user_id=ator.id,
            user_name=(getattr(ator, "nome", "") or getattr(ator, "username", "") or "Operador")[:120],
            action="TFD_VIAGEM_PASSAGEIRO_CANCEL",
            entity="TFD_VIAGEM_PACIENTE",
            entity_id=vpid,
            details=_json.dumps({
                "evento": "remocao_passageiro_sem_fila",
                "motivo": motivo_limpo[:500],
                "viagem_id": vid,
                "paciente_id": obj.paciente_id,
            }, ensure_ascii=False)[:2000],
            timestamp=agora_local_naive(),
        ))
    db.delete(obj)
    db.commit()


# ---------- Viagens recorrentes (modelos reutilizáveis) ----------
def _viagem_recorrente_out(
    db: Session, obj: ViagemRecorrente
) -> ViagemRecorrenteOut:
    pacientes = list(
        db.exec(
            select(ViagemRecorrentePaciente)
            .where(ViagemRecorrentePaciente.recorrente_id == obj.id)
            .order_by(ViagemRecorrentePaciente.id)
        ).all()
    )
    ids_pac = [p.paciente_id for p in pacientes]
    cadastros = (
        {p.id: p for p in db.exec(select(Paciente).where(Paciente.id.in_(ids_pac))).all()}
        if ids_pac
        else {}
    )
    veiculo = db.get(Veiculo, obj.veiculo_id) if obj.veiculo_id else None
    return ViagemRecorrenteOut(
        id=int(obj.id),
        nome=obj.nome,
        destino=obj.destino,
        unidade=obj.unidade or "",
        hora_saida=obj.hora_saida or "05:00",
        hora_retorno=obj.hora_retorno or "",
        veiculo_id=obj.veiculo_id,
        veiculo_placa=veiculo.placa if veiculo else "",
        veiculo_modelo=veiculo.modelo if veiculo else "",
        motorista=obj.motorista or "",
        motorista_id=obj.motorista_id,
        departamento=obj.departamento or "",
        finalidade=obj.finalidade or "consulta",
        ponto_saida=obj.ponto_saida or "",
        observacoes=obj.observacoes or "",
        ativo=bool(obj.ativo),
        created_at=obj.created_at,
        updated_at=obj.updated_at,
        pacientes=[
            ViagemRecorrentePacienteOut(
                id=int(p.id),
                paciente_id=int(p.paciente_id),
                paciente_nome=(cadastros.get(p.paciente_id).nome if cadastros.get(p.paciente_id) else ""),
                paciente_cpf=(cadastros.get(p.paciente_id).cpf if cadastros.get(p.paciente_id) else ""),
                paciente_cns=(cadastros.get(p.paciente_id).cns if cadastros.get(p.paciente_id) else ""),
                paciente_prontuario=(cadastros.get(p.paciente_id).codigo_prontuario if cadastros.get(p.paciente_id) else ""),
                tratamento=p.tratamento or "",
                unidade=p.unidade or "",
                hora_consulta=p.hora_consulta or "",
                observacoes=p.observacoes or "",
                acompanhante=bool(p.acompanhante),
                acompanhante_id=p.acompanhante_id,
                acompanhante_nome=p.acompanhante_nome or "",
                acompanhante_cpf=p.acompanhante_cpf or "",
            )
            for p in pacientes
        ],
    )


def _sincronizar_pacientes_recorrente(
    db: Session, recorrente_id: int, pacientes: list
) -> None:
    existentes = {
        int(p.paciente_id): p
        for p in db.exec(
            select(ViagemRecorrentePaciente).where(
                ViagemRecorrentePaciente.recorrente_id == recorrente_id
            )
        ).all()
    }
    vistos: set[int] = set()
    for item in pacientes:
        dados = item.model_dump() if hasattr(item, "model_dump") else dict(item)
        pid = int(dados["paciente_id"])
        if not db.get(Paciente, pid):
            raise HTTPException(404, f"Paciente #{pid} não encontrado.")
        vistos.add(pid)
        obj = existentes.get(pid)
        if obj is None:
            obj = ViagemRecorrentePaciente(recorrente_id=recorrente_id, paciente_id=pid)
        for campo in (
            "tratamento",
            "unidade",
            "hora_consulta",
            "observacoes",
            "acompanhante",
            "acompanhante_id",
            "acompanhante_nome",
            "acompanhante_cpf",
        ):
            setattr(obj, campo, dados.get(campo, getattr(obj, campo, None)))
        if obj.acompanhante_id:
            acomp = db.get(Paciente, int(obj.acompanhante_id))
            if acomp is not None:
                obj.acompanhante = True
                obj.acompanhante_nome = obj.acompanhante_nome or acomp.nome
                obj.acompanhante_cpf = obj.acompanhante_cpf or (acomp.cpf or "")
        db.add(obj)
    for pid, obj in existentes.items():
        if pid not in vistos:
            db.delete(obj)


@router.get("/viagens-recorrentes", response_model=list[ViagemRecorrenteOut])
def listar_viagens_recorrentes(
    somente_ativas: bool = True,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("tfd_viagens", "tfd", "tfd_frota_gestao")),
):
    stmt = select(ViagemRecorrente).order_by(ViagemRecorrente.nome)
    if somente_ativas:
        stmt = stmt.where(ViagemRecorrente.ativo == True)  # noqa: E712
    return [_viagem_recorrente_out(db, obj) for obj in db.exec(stmt).all()]


@router.post("/viagens-recorrentes", response_model=ViagemRecorrenteOut, status_code=201)
def criar_viagem_recorrente(
    data: ViagemRecorrenteIn,
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_viagens", "criar")),
):
    if data.veiculo_id and not db.get(Veiculo, data.veiculo_id):
        raise HTTPException(404, "Veículo não encontrado.")
    if data.motorista_id and not db.get(Motorista, data.motorista_id):
        raise HTTPException(404, "Motorista não encontrado.")
    obj = ViagemRecorrente(
        nome=data.nome.strip(),
        destino=data.destino.strip().upper(),
        unidade=data.unidade.strip(),
        hora_saida=data.hora_saida or "05:00",
        hora_retorno=data.hora_retorno or "",
        veiculo_id=data.veiculo_id,
        motorista=data.motorista.strip(),
        motorista_id=data.motorista_id,
        departamento=data.departamento.strip(),
        finalidade=data.finalidade,
        ponto_saida=data.ponto_saida.strip(),
        observacoes=data.observacoes.strip(),
        ativo=bool(data.ativo),
    )
    db.add(obj)
    db.flush()
    _sincronizar_pacientes_recorrente(db, int(obj.id), data.pacientes)
    db.commit()
    db.refresh(obj)
    return _viagem_recorrente_out(db, obj)


@router.put("/viagens-recorrentes/{rid}", response_model=ViagemRecorrenteOut)
def atualizar_viagem_recorrente(
    rid: int,
    data: ViagemRecorrenteIn,
    db: Session = Depends(get_db),
    _=Depends(need_perm("tfd_viagens", "editar")),
):
    obj = db.exec(
        select(ViagemRecorrente).where(ViagemRecorrente.id == rid).with_for_update()
    ).first()
    if not obj:
        raise HTTPException(404, "Viagem recorrente não encontrada.")
    if data.veiculo_id and not db.get(Veiculo, data.veiculo_id):
        raise HTTPException(404, "Veículo não encontrado.")
    if data.motorista_id and not db.get(Motorista, data.motorista_id):
        raise HTTPException(404, "Motorista não encontrado.")
    obj.nome = data.nome.strip()
    obj.destino = data.destino.strip().upper()
    obj.unidade = data.unidade.strip()
    obj.hora_saida = data.hora_saida or "05:00"
    obj.hora_retorno = data.hora_retorno or ""
    obj.veiculo_id = data.veiculo_id
    obj.motorista = data.motorista.strip()
    obj.motorista_id = data.motorista_id
    obj.departamento = data.departamento.strip()
    obj.finalidade = data.finalidade
    obj.ponto_saida = data.ponto_saida.strip()
    obj.observacoes = data.observacoes.strip()
    obj.ativo = bool(data.ativo)
    obj.updated_at = datetime.utcnow()
    db.add(obj)
    if "pacientes" in getattr(data, "model_fields_set", set()):
        _sincronizar_pacientes_recorrente(db, rid, data.pacientes)
    db.commit()
    db.refresh(obj)
    return _viagem_recorrente_out(db, obj)


@router.delete("/viagens-recorrentes/{rid}", status_code=204)
def excluir_viagem_recorrente(
    rid: int,
    db: Session = Depends(get_db),
    _=Depends(need_perm("tfd_viagens", "excluir")),
):
    obj = db.get(ViagemRecorrente, rid)
    if not obj:
        raise HTTPException(404, "Viagem recorrente não encontrada.")
    obj.ativo = False
    obj.updated_at = datetime.utcnow()
    db.add(obj)
    db.commit()


@router.post("/viagens-recorrentes/{rid}/gerar", response_model=dict, status_code=201)
def gerar_viagem_recorrente(
    rid: int,
    data: ViagemRecorrenteGerarIn,
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_viagens", "criar")),
):
    """Gera a viagem da semana a partir do modelo, com todos os pacientes."""
    import secrets

    rec = db.exec(
        select(ViagemRecorrente)
        .where(ViagemRecorrente.id == rid)
        .with_for_update()
    ).first()
    if not rec:
        raise HTTPException(404, "Viagem recorrente não encontrada.")
    if not rec.ativo:
        raise HTTPException(400, "Viagem recorrente inativa.")
    exige_sem_retroativo(ator, data.data_viagem, True)
    pacientes = list(
        db.exec(
            select(ViagemRecorrentePaciente).where(
                ViagemRecorrentePaciente.recorrente_id == rid
            )
        ).all()
    )
    if not pacientes:
        raise HTTPException(400, "O modelo não possui pacientes cadastrados.")

    veiculo = db.get(Veiculo, rec.veiculo_id) if rec.veiculo_id else None
    assentos = sum(2 if p.acompanhante else 1 for p in pacientes)
    if veiculo and veiculo.capacidade and assentos > veiculo.capacidade:
        raise HTTPException(
            400,
            f"Capacidade insuficiente: {assentos} assento(s) para {veiculo.capacidade} "
            f"no veículo {veiculo.placa}.",
        )

    marcador = f"[Recorrente #{rid}]"
    ja_existe = db.exec(
        select(Viagem).where(
            Viagem.data_viagem == data.data_viagem,
            Viagem.destino == rec.destino,
            Viagem.hora_saida == (data.hora_saida or rec.hora_saida or "05:00"),
            Viagem.observacoes.like(f"{marcador}%"),
        )
    ).first()
    if ja_existe:
        raise HTTPException(
            400,
            "Esta viagem recorrente já foi gerada para a data/horário informados.",
        )

    obs_base = (data.observacoes or "").strip()
    viagem = Viagem(
        destino=rec.destino,
        unidade=rec.unidade or "",
        data_viagem=data.data_viagem,
        hora_saida=data.hora_saida or rec.hora_saida or "05:00",
        hora_retorno=data.hora_retorno or rec.hora_retorno or "",
        veiculo_id=rec.veiculo_id,
        motorista=rec.motorista or "",
        motorista_id=rec.motorista_id,
        departamento=rec.departamento or "",
        data_retorno=data.data_viagem,
        status="agendada",
        finalidade=rec.finalidade or "consulta",
        ponto_saida=rec.ponto_saida or "Prefeitura Municipal de Guapé",
        observacoes=(
            f"{marcador} {rec.nome}" + (f" | {obs_base}" if obs_base else "")
        )[:500],
        criado_por=(getattr(ator, "nome", "") or getattr(ator, "username", "") or "")[:120],
    )
    db.add(viagem)
    db.flush()

    for p in pacientes:
        acomp_nome = p.acompanhante_nome or ""
        acomp_cpf = p.acompanhante_cpf or ""
        if p.acompanhante_id:
            acomp = db.get(Paciente, int(p.acompanhante_id))
            if acomp is not None:
                acomp_nome = acomp_nome or acomp.nome
                acomp_cpf = acomp_cpf or (acomp.cpf or "")
        db.add(
            ViagemPaciente(
                viagem_id=int(viagem.id),
                paciente_id=int(p.paciente_id),
                acompanhante=acomp_nome or ("Sim" if p.acompanhante else ""),
                acompanhante_id=p.acompanhante_id,
                acompanhante_cpf=acomp_cpf,
                tratamento=p.tratamento or "",
                unidade=p.unidade or rec.unidade or "",
                hora_consulta=p.hora_consulta or "",
                observacoes=p.observacoes or "",
                token_confirmacao=secrets.token_urlsafe(24),
            )
        )
    db.commit()
    db.refresh(viagem)
    return {
        "ok": True,
        "viagem_id": viagem.id,
        "passageiros": len(pacientes),
        "mensagem": f"Viagem '{rec.nome}' gerada com {len(pacientes)} paciente(s).",
    }


@router.patch("/viagens/{vid}/passageiros/{vpid}/confirmacao", response_model=ViagemPacienteOut)
def atualizar_confirmacao_passageiro(
    vid: int,
    vpid: int,
    data: ViagemStatusConfirmacaoIn,
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_viagens", "editar")),
):
    """Atualização manual do status de presença pelo operador de viagens/transporte."""
    import os
    viagem = db.get(Viagem, vid)
    if not viagem:
        raise HTTPException(404, "Viagem não encontrada")
    exige_permissao_viagem_passada(ator, viagem.data_viagem)
    exige_sem_retroativo(ator, viagem.data_viagem, True)
    obj = db.get(ViagemPaciente, vpid)
    if not obj or obj.viagem_id != vid:
        raise HTTPException(404, "Passageiro não encontrado nesta viagem")

    obj.status_confirmacao = data.status_confirmacao
    if data.status_confirmacao == "confirmado":
        obj.confirmado_em = datetime.utcnow()
        obj.presente = True
    elif data.status_confirmacao in ("desistiu", "nao_compareceu"):
        obj.presente = False
    elif data.status_confirmacao == "pendente":
        obj.confirmado_em = None

    if data.observacoes:
        obj.observacoes = data.observacoes

    db.add(obj)
    db.commit()
    db.refresh(obj)

    pac = db.get(Paciente, obj.paciente_id)
    app_url = app_url_publica()
    link_conf = f"{app_url}/confirmar-presenca/{obj.token_confirmacao}" if obj.token_confirmacao else ""
    return ViagemPacienteOut(
        **obj.model_dump(),
        paciente_nome=pac.nome if pac else "",
        paciente_telefone=pac.telefone if pac else "",
        prioridade="",
        link_confirmacao=link_conf,
    )


@router.post("/viagens/{vid}/passageiros/{vpid}/enviar-whatsapp", response_model=dict)
def enviar_whatsapp_confirmacao_passageiro(
    vid: int,
    vpid: int,
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_viagens")),
):
    """Dispara notificação de lembrete com link de confirmação para o paciente via WhatsApp."""
    import os
    import secrets
    from app.services.whatsapp import gerar_texto_lembrete_viagem, disparar_whatsapp_gateway, gerar_link_whatsapp

    viagem = db.get(Viagem, vid)
    if not viagem:
        raise HTTPException(404, "Viagem não encontrada")
    obj = db.get(ViagemPaciente, vpid)
    if not obj or obj.viagem_id != vid:
        raise HTTPException(404, "Passageiro não encontrado nesta viagem")

    if not obj.token_confirmacao:
        obj.token_confirmacao = secrets.token_urlsafe(24)
        db.add(obj)
        db.commit()
        db.refresh(obj)

    paciente = db.get(Paciente, obj.paciente_id)
    if not paciente:
        raise HTTPException(404, "Paciente não encontrado")

    veiculo = db.get(Veiculo, viagem.veiculo_id) if viagem.veiculo_id else None
    app_url = app_url_publica()
    link_conf = f"{app_url}/confirmar-presenca/{obj.token_confirmacao}"
    mensagem = gerar_texto_lembrete_viagem(
        paciente=paciente,
        viagem=viagem,
        vp=obj,
        veiculo=veiculo,
        link_confirmacao=link_conf,
    )

    wa_link = gerar_link_whatsapp(paciente.telefone, mensagem)
    res_gateway = disparar_whatsapp_gateway(
        db=db,
        telefone=paciente.telefone,
        mensagem=mensagem,
        paciente_id=paciente.id,
        exame_id=None,
        paciente_nome=paciente.nome or "",
        tipo_evento="lembrete_viagem",
    )

    if res_gateway.get("sucesso"):
        obj.lembrete_enviado = True
        obj.lembrete_enviado_em = datetime.utcnow()
        db.add(obj)
        db.commit()

    return {
        "sucesso": res_gateway.get("sucesso", False),
        "link_confirmacao": link_conf,
        "mensagem": mensagem,
        "whatsapp_link": wa_link,
        "telefone": paciente.telefone,
        "gateway_resultado": res_gateway,
    }


# ---------- Fila de exames ----------
PRIO_PESO = {"urgente": 0, "rotina": 1}


def _iniciais(nome: str) -> str:
    partes = [p for p in (nome or "").split() if p]
    if not partes:
        return "—"
    if len(partes) == 1:
        return partes[0][:2].upper()
    return (partes[0][0] + partes[-1][0]).upper()


def _num_origem(e: ExameFila) -> int:
    """Nº da solicitação de origem (Vivver) como inteiro p/ desempate; vazio = fim."""
    txt = "".join(c for c in (getattr(e, "codigo_solicitacao_origem", "") or "") if c.isdigit())
    try:
        return int(txt) if txt else 10**12
    except (TypeError, ValueError):
        return 10**12


def _ordenar_fila(itens: list[ExameFila], ordem: str = "prioridade") -> list[ExameFila]:
    if ordem == "cronologica":
        # Cronológica = data do pedido (não created_at: nos importados ele é a
        # data da importação em lote, ex.: 19/11/2026, e não a do pedido).
        return sorted(
            itens,
            key=lambda e: (str(e.data_pedido or ""), _num_origem(e), e.id or 0),
        )
    return sorted(
        itens,
        key=lambda e: (
            PRIO_PESO.get(e.prioridade, 9),
            str(e.data_pedido or ""),
            _num_origem(e),
            e.id or 0,
        ),
    )


def _resolver_fila_id(
    db: Session, fila_id: int | None, tipo_fila: str | None
) -> tuple[int | None, str]:
    """Resolve fila_id pelo catálogo quando ausente e canonicaliza tipo_fila.

    Casamento por nome normalizado (sem acento/caixa/espaços) em
    tfd_tipos_fila.nome — corrige grafias divergentes e o caminho de criação
    (lote) que gravava fila_id nulo, sumindo dos filtros por fila.
    Retorna (fila_id, nome_canônico_ou_original).
    """
    nome = (tipo_fila or "").strip()
    tf = db.get(TipoFila, fila_id) if fila_id else None
    if tf:
        return tf.id, tf.nome or nome
    if not nome:
        return fila_id, nome
    alvo = _remover_acentos(nome).upper()
    for tf_cand in db.exec(select(TipoFila)).all():
        if _remover_acentos(tf_cand.nome or "").strip().upper() == alvo:
            return tf_cand.id, tf_cand.nome or nome
    return None, nome


def _nome_limpo_exame(exame: str | None, codigo_procedimento: str | None = None) -> str:
    """Nome do exame sem nenhum prefixo de código no início.

    Remove repetidamente trechos "<código 4-10 dígitos><separador>" do início
    (ex.: "0209010029 · 0209010029 - 0209010029 - COLONOSCOPIA..." ->
    "COLONOSCOPIA..."). Quando ``codigo_procedimento`` é informado, só remove
    prefixos iguais a ele; sem código, remove qualquer código numérico.
    """
    txt = (exame or "").strip()
    cod = (codigo_procedimento or "").strip()
    while txt:
        m = _re.match(r"^(\d{4,10})(?:\s*[·.\-/])+\s*", txt)
        if not m:
            break
        if cod and m.group(1) != cod:
            break
        resto = txt[m.end():].strip()
        if not resto:
            break
        txt = resto
    return txt


def _exame_sem_prefixo_duplicado(exame: str | None, codigo_procedimento: str | None) -> str:
    """Colapsa prefixos repetidos do código no texto do exame.

    Ex.: "0205020046 · 0205020046 - ULTRASSONOGRAFIA..." ->
    "0205020046 - ULTRASSONOGRAFIA...". Vale também para prefixo único com
    separador "·" (forma gravada pelo lançamento em lote), canonicalizando
    para "{codigo} - {nome}" — a mesma forma da maioria das linhas, para o
    procedimento não aparecer duplicado nos filtros da fila.
    """
    txt = (exame or "").strip()
    cod = (codigo_procedimento or "").strip()
    limpo = _nome_limpo_exame(txt, cod)
    if cod and limpo != txt:
        return f"{cod} - {limpo}"
    return limpo if limpo != txt and not cod else txt


def _grupo_procedimento(e: ExameFila) -> str:
    """Chave legada: mesmo procedimento (exame+especialidade normalizados)."""
    return f"{(e.exame or '').strip().upper()}|{(e.especialidade or '').strip().upper()}"


# Tipos de atendimento que são consulta especializada (posição por especialidade).
TIPOS_CONSULTA_ESPECIALIZADA = frozenset({
    "CONSULTAS ESPECIALIZADAS",
    "CONSULTA ESPECIALIZADA",
    "RETORNO CONSULTA ESPECIALIZADA",
})

MAPA_ESPECIALIDADES_CANONICAS = [
    ("GASTROENTEROLOG", "225165", "Médico Gastroenterologista"),
    ("GASTROLOG", "225165", "Médico Gastroenterologista"),
    ("CARDIOLOG", "225120", "Médico Cardiologista"),
    ("DERMATOLOG", "225135", "Médico Dermatologista"),
    ("ORTOPED", "225270", "Médico Ortopedista e Traumatologista"),
    ("TRAUMATOLOG", "225270", "Médico Ortopedista e Traumatologista"),
    ("OFTALMOLOG", "225265", "Médico Oftalmologista"),
    ("NEUROLOG", "225112", "Médico Neurologista"),
    ("UROLOG", "225285", "Médico Urologista"),
    ("PEDIATR", "225124", "Médico Pediatra"),
    ("GINECOLOG", "225250", "Médico Ginecologista e Obstetra"),
    ("OBSTETR", "225250", "Médico Ginecologista e Obstetra"),
    ("ENDOCRINOLOG", "225155", "Médico Endocrinologista e Metabologista"),
    ("PSIQUIATR", "225133", "Médico Psiquiatra"),
    ("CIRURGIA GERAL", "225225", "Médico Cirurgião Geral"),
    ("CIRURGIAO GERAL", "225225", "Médico Cirurgião Geral"),
    ("OTORRINOLARINGOLOG", "225275", "Médico Otorrinolaringologista"),
    ("OTORRINO", "225275", "Médico Otorrinolaringologista"),
    ("REUMATOLOG", "225136", "Médico Reumatologista"),
    ("HOMEOPAT", "225195", "Médico Homeopata"),
    ("PNEUMOLOG", "225127", "Médico Pneumologista"),
    ("INFECTOLOG", "225103", "Médico Infectologista"),
    ("NEFROLOG", "225109", "Médico Nefrologista"),
    ("HEMATOLOG", "225185", "Médico Hematologista"),
    ("CIRURGIA VASCULAR", "225203", "Médico em Cirurgia Vascular"),
    ("CIRURGIAO VASCULAR", "225203", "Médico em Cirurgia Vascular"),
    ("VASCULAR", "225203", "Médico em Cirurgia Vascular"),
    ("ANGIOLOG", "225115", "Médico Angiologista"),
    ("MASTOLOG", "225255", "Médico Mastologista"),
    ("ONCOLOG", "225121", "Médico Oncologista Clínico"),
    ("CANCEROLOG", "225122", "Médico Cancerologista Pediátrico"),
    ("GERIATRA", "225180", "Médico Geriatra"),
    ("GERIATRI", "225180", "Médico Geriatra"),
    ("ALERG", "225110", "Médico Alergista e Imunologista"),
    ("CIRURGIA PEDIATRICA", "225230", "Médico Cirurgião Pediátrico"),
    ("CIRURGIAO PEDIATRICO", "225230", "Médico Cirurgião Pediátrico"),
    ("CIRURGIA PLASTICA", "225235", "Médico Cirurgião Plástico"),
    ("CIRURGIAO PLASTICO", "225235", "Médico Cirurgião Plástico"),
    ("CIRURGIA TORACICA", "225240", "Médico Cirurgião Torácico"),
    ("CIRURGIAO TORACICO", "225240", "Médico Cirurgião Torácico"),
    ("COLOPROCTOLOG", "225280", "Médico Coloproctologista"),
    ("PROCTOLOG", "225280", "Médico Coloproctologista"),
    ("NEUROCIRURG", "225260", "Médico Neurocirurgião"),
    ("ANATOMOPATOLOG", "225148", "Médico Anatomopatologista"),
    ("CITOPATOLOG", "225305", "Médico Citopatologista"),
    ("ENDOSCOPIA", "225310", "Médico em Endoscopia"),
    ("PATOLOGISTA CLINICO", "225335", "Médico Patologista Clínico / Medicina Laboratorial"),
    ("NUTROLOG", "225118", "Médico Nutrólogo"),
    ("DO TRABALHO", "225140", "Médico do Trabalho"),
]

CBO_PARA_NOME_CANONICO = {cbo: nome for _, cbo, nome in MAPA_ESPECIALIDADES_CANONICAS}


def _chave_nome_especialidade(nome: str | None) -> str:
    """Nome normalizado para comparar com os rótulos canônicos.

    Ignora acentos, caixa, espaços repetidos e o prefixo "Médico ", para que
    "Médico gastroenterologista", "Gastroenterologista" e o rótulo canônico
    "Médico Gastroenterologista" caiam na mesma chave.
    """
    import unicodedata

    nfkd = unicodedata.normalize("NFKD", (nome or "").strip())
    n = _re.sub(r"\s+", " ", "".join(c for c in nfkd if not unicodedata.combining(c)).upper()).strip()
    for prefixo in ("MEDICO ", "MEDICA "):
        if n.startswith(prefixo):
            n = n[len(prefixo):].strip()
    return n


# Rótulo canônico -> (CBO, rótulo), usado para agrupar pelo NOME do profissional
# quando o CBO gravado na fila está trocado (dados antigos/importados).
CANONICO_POR_NOME_ESP: dict[str, tuple[str, str]] = {}
for _padrao_c, _cbo_c, _rotulo_c in MAPA_ESPECIALIDADES_CANONICAS:
    CANONICO_POR_NOME_ESP.setdefault(
        _chave_nome_especialidade(_rotulo_c), (_cbo_c, _rotulo_c)
    )

def _resolver_especialidade_cadastrada(db, nome_filtro: str | None):
    """Resolve (nome, codigo_cbo) pela especialidade CADASTRADA, se houver.

    Tem prioridade sobre MAPA_ESPECIALIDADES_CANONICAS (heurística por
    substring): nomes distintos que apenas CONTÊM o padrão de outra
    especialidade (ex.: "Neuropediatra" contém "PEDIATR") seriam
    classificados como Médico Pediatra (225124) pelo mapa, mesmo quando o
    cadastro local usa outro CBO (ex.: Neuropediatra com o CBO 225112 do
    neurologista, tipo_profissional_distinto).
    """
    alvo = _remover_acentos((nome_filtro or "").strip()).upper()
    if not alvo:
        return None
    try:
        linhas = db.exec(
            select(Especialidade).where(Especialidade.ativo == True)  # noqa: E712
        ).all()
    except Exception:
        return None
    candidatos = []
    for e in linhas:
        nome_norm = _remover_acentos((e.nome or "").strip()).upper()
        if not nome_norm:
            continue
        exato = nome_norm == alvo
        contem = nome_norm in alvo or alvo in nome_norm
        if exato or contem:
            candidatos.append((e, exato, len(nome_norm)))
    if not candidatos:
        return None
    candidatos.sort(
        key=lambda t: (0 if t[1] else 1, -t[2], 0 if getattr(t[0], "tipo_profissional_distinto", False) else 1)
    )
    esc = candidatos[0][0]
    return (esc.nome or "").strip(), (esc.codigo_cbo or "").strip()


TERMOS_FILA_GENERICOS = {
    "CONSULTAS ESPECIALIZADAS",
    "CONSULTA ESPECIALIZADA",
    "RETORNO CONSULTA ESPECIALIZADA",
    "CONSULTAS",
    "CONSULTA",
    "EXAMES",
    "EXAME",
    "PROCEDIMENTOS",
    "PROCEDIMENTO",
    "GERAL",
    "",
}


def _remover_acentos(texto: str) -> str:
    if not texto:
        return ""
    import unicodedata

    nfkd = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def _identificar_grupo_procedimento(e: ExameFila) -> tuple[str, str]:
    """Extrai o nome canônico do exame/procedimento sem o prefixo numérico SIGTAP/local."""
    ex = (e.exame or "").strip()
    m = _re.match(r"^[0-9.\-]{4,}\s*[-·]\s*(.+)$", ex)
    nome_proc = (m.group(1) if m else ex).strip() or ex or (e.tipo_fila or "").strip() or "PROCEDIMENTO"
    return f"PROC:{_remover_acentos(nome_proc).upper()}", nome_proc


def _nome_esp_equivale_ao_canonico(nome: str | None, canonico: str | None) -> bool:
    """True quando o nome cadastrado no pedido é só variante do nome canônico
    do CBO (ex.: "Pediatra" x "Médico Pediatra"). Nomes claramente distintos
    (ex.: "Médico Neuropediatra" x "Médico Pediatra") NÃO equivalem — são tipos
    de profissional diferentes com fila própria, mesmo compartilhando o CBO."""
    n = (nome or "").strip()
    c = (canonico or "").strip()
    if not n or not c:
        return False
    try:
        from app.services.cbo_normalizacao import nomes_textualmente_equivalentes

        return nomes_textualmente_equivalentes(n, c)
    except Exception:
        return _remover_acentos(n).upper() == _remover_acentos(c).upper()


def _identificar_grupo_especialidade(e: ExameFila) -> tuple[str, str]:
    """Retorna (chave_unica, rotulo_amigavel) da especialidade/CBO do pedido.

    Respeita prioritariamente um `codigo_especialidade` (CBO) já preenchido no registro
    antes de recorrer a heurísticas textuais por palavra-chave no campo `especialidade`.

    Tipo de profissional DISTINTO com o mesmo CBO (ex.: Neuropediatra usando
    o CBO 225124 de Pediatra, nome_especialidade "Médico Neuropediatra") tem
    chave própria ``ESP:<nome>|CBO:<cbo>`` — fila separada da especialidade
    principal do CBO. O CBO continua o mesmo para conferência/faturamento.
    """
    cbo = (e.codigo_especialidade or "").strip()
    nome_esp_reg = (e.nome_especialidade or "").strip()
    # O NOME do profissional/especialidade manda quando ele é exatamente o de
    # uma especialidade canônica. Sem isso, linhas antigas com CBO trocado
    # (ex.: "Médico gastroenterologista" gravado com o CBO de endoscopia ou de
    # clínica médica) apareciam como especialidades duplicadas no filtro e na
    # fila, embora sejam o mesmo tipo de médico.
    canonico_por_nome = CANONICO_POR_NOME_ESP.get(
        _chave_nome_especialidade(nome_esp_reg or (e.especialidade or ""))
    )
    if canonico_por_nome:
        return f"CBO:{canonico_por_nome[0]}", canonico_por_nome[1]
    if cbo:
        canonico = CBO_PARA_NOME_CANONICO.get(cbo, "")
        if not canonico:
            from app.services.cbo_normalizacao import _CBO_DESC_CANONICA

            canonico = _CBO_DESC_CANONICA.get(cbo, "")
        if nome_esp_reg and canonico and not _nome_esp_equivale_ao_canonico(nome_esp_reg, canonico):
            return (
                f"ESP:{_remover_acentos(nome_esp_reg).upper()}|CBO:{cbo}",
                nome_esp_reg,
            )
        if cbo in CBO_PARA_NOME_CANONICO:
            return f"CBO:{cbo}", CBO_PARA_NOME_CANONICO[cbo]
        if nome_esp_reg:
            return f"CBO:{cbo}", nome_esp_reg
        return f"CBO:{cbo}", (canonico or f"Especialidade CBO {cbo}")

    haystack = _remover_acentos(
        f"{e.nome_especialidade or ''} {e.especialidade or ''} {e.exame or ''}"
    ).upper()

    nome_esp_reg = (e.nome_especialidade or "").strip()
    for padrao, cbo_padrao, rotulo_padrao in MAPA_ESPECIALIDADES_CANONICAS:
        if padrao in haystack:
            if nome_esp_reg and not _nome_esp_equivale_ao_canonico(nome_esp_reg, rotulo_padrao):
                return (
                    f"ESP:{_remover_acentos(nome_esp_reg).upper()}|CBO:{cbo_padrao}",
                    nome_esp_reg,
                )
            return f"CBO:{cbo_padrao}", rotulo_padrao

    nome_esp = (e.nome_especialidade or "").strip()
    esp = (e.especialidade or "").strip()

    if nome_esp and _remover_acentos(nome_esp).upper() not in TERMOS_FILA_GENERICOS:
        return f"ESP:{_remover_acentos(nome_esp).upper()}", nome_esp
    if esp and _remover_acentos(esp).upper() not in TERMOS_FILA_GENERICOS:
        return f"ESP:{_remover_acentos(esp).upper()}", esp

    return _identificar_grupo_procedimento(e)


def _eh_consulta_especializada(e: ExameFila) -> bool:
    """Identifica se o pedido é consulta/retorno/avaliação médica (e não exame/cirurgia).

    Ter `codigo_especialidade` (CBO) ou `nome_especialidade` preenchido NÃO torna
    exames diagnósticos (ultrassonografia, endoscopia, colonoscopia etc.) em consultas.
    """
    tf = _remover_acentos(e.tipo_fila or "").strip().upper()
    esp = _remover_acentos(e.especialidade or "").strip().upper()
    ex = _remover_acentos(e.exame or "").strip().upper()
    cod_proc = (e.codigo_procedimento or "").strip()

    if tf in TIPOS_CONSULTA_ESPECIALIZADA or "CONSULTA" in tf or "AVALIACAO CIRURGIA" in tf:
        return True
    if (
        cod_proc.startswith("030101")
        or ex.startswith("CONSULTA")
        or " - CONSULTA " in ex
        or " · CONSULTA " in ex
        or "RETORNO EM CONSULTA" in ex
    ):
        return True
    if "CONSULTA" in esp and not any(
        k in tf for k in ("EXAME", "CIRURGIA", "ULTRA", "TOMOG", "RESSON", "MAMO", "RAIO", "BIOPSIA", "ENDOSC", "COLON")
    ):
        return True
    return False


def _chave_procedimento_especifico(e: ExameFila) -> tuple[str, str]:
    """Chave do exame/procedimento efetivamente marcado (código SIGTAP/local +
    nome normalizado). O código é a chave primária: funde variantes de grafia
    do mesmo procedimento (ex.: "0301010072 - ..." × "0301010072 · ...")."""
    cod = (e.codigo_procedimento or "").strip()
    chave_proc, nome_proc = _identificar_grupo_procedimento(e)
    if cod:
        return f"PROC:{cod}", nome_proc
    return chave_proc, nome_proc


def _identificar_grupo_fila_especifica(e: ExameFila) -> tuple[str, str]:
    """Define a fila específica de atendimento do paciente:
    - Consultas/Retornos/Avaliações: agrupa por (Tipo de Fila de Consulta +
      Especialidade/CBO + procedimento marcado), nunca misturando com exames
      diagnósticos (ex.: Endoscopia/Colonoscopia). Como o procedimento de
      consulta especializada é único (0301010072), na prática a fila específica
      coincide com a fila por especialidade, salvo procedimentos locais
      distintos (ex.: retorno 9999990001).
    - Exames/Procedimentos/Cirurgias: agrupa por (Tipo de Fila + procedimento
      específico marcado), ex.: ENDOSCOPIA separada de COLONOSCOPIA e
      ultrassonografia transvaginal separada de abdome total.
    """
    if _eh_consulta_especializada(e):
        chave_tipo, rot_tipo = _identificar_grupo_tipo(e)
        chave_esp, rot_esp = _identificar_grupo_especialidade(e)
        chave_proc, nome_proc = _chave_procedimento_especifico(e)
        rotulo = rot_esp
        # Rótulo do procedimento só quando ele difere do genérico de consulta.
        if nome_proc and _remover_acentos(nome_proc).upper() not in (
            "CONSULTA MEDICA EM ATENCAO ESPECIALIZADA",
            "CONSULTA MEDICA EM ATENÇÃO ESPECIALIZADA",
        ):
            rotulo = f"{rot_esp} · {nome_proc}"
        return f"CONS|{chave_tipo}|{chave_esp}|{chave_proc}", rotulo
    chave_tipo, _rot_tipo = _identificar_grupo_tipo(e)
    chave_proc, nome_proc = _chave_procedimento_especifico(e)
    return f"EXAM|{chave_tipo}|{chave_proc}", nome_proc


def _grupo_fila(e: ExameFila) -> tuple[str, str]:
    """Fila específica do encaminhamento: (chave, rótulo)."""
    return _identificar_grupo_fila_especifica(e)


def _grupo_especialidade(e: ExameFila) -> str:
    chave, _ = _identificar_grupo_fila_especifica(e)
    return chave


def _ordenar_regulacao(itens: list[ExameFila]) -> list[ExameFila]:
    """Critério do Complexo Regulador: classificação de risco + antiguidade."""
    return _ordenar_fila(itens)


def _rank_por_especialidade(db: Session) -> dict[int, tuple[int, int]]:
    """Posição na fila global da especialidade (apenas pacientes aguardando regulação). Retorna {id: (posicao, total)}."""
    base = list(
        db.exec(
            select(ExameFila).where(ExameFila.ativo == True, ExameFila.status == "aguardando")  # noqa: E712
        ).all()
    )
    grupos: dict[str, list[ExameFila]] = {}
    for e in base:
        grupos.setdefault(_grupo_especialidade(e), []).append(e)
    rank: dict[int, tuple[int, int]] = {}
    for membros in grupos.values():
        total = len(membros)
        for i, m in enumerate(_ordenar_regulacao(membros)):
            rank[m.id] = (i + 1, total)
    return rank


def _rank_fila_geral(db: Session) -> dict[int, tuple[int, int]]:
    """Posição na fila geral de espera (apenas pacientes aguardando regulação). Retorna {id: (posicao, total)}."""
    base = list(
        db.exec(
            select(ExameFila).where(ExameFila.ativo == True, ExameFila.status == "aguardando")  # noqa: E712
        ).all()
    )
    ordenados = _ordenar_regulacao(base)
    total = len(ordenados)
    rank: dict[int, tuple[int, int]] = {}
    for i, m in enumerate(ordenados):
        rank[m.id] = (i + 1, total)
    return rank


RISCO_ROTULO = {"rotina": "Eletivo", "urgente": "Priorizado"}


def _risco_rotulo(prioridade: str | None) -> str:
    return RISCO_ROTULO.get((prioridade or "").strip().lower(), "Eletivo")


def _status_rotulo(e: ExameFila) -> str:
    status = (e.status or "").strip().lower()
    if status == "agendado":
        data = ""
        try:
            data = e.data_agendada.strftime("%d/%m/%Y") if e.data_agendada else ""
        except Exception:
            data = ""
        return f"Marcado ({data})" if data else "Marcado"
    if status == "aguardando":
        return "Em Regulação" if (e.prioridade or "") == "urgente" else "Aguardando Agendamento"
    if status == "recepcionado":
        return "Recepcionado"
    if status == "realizado":
        return "Realizado"
    if status == "faltou":
        return "Faltou"
    if status == "cancelado":
        return "Cancelado"
    return e.status or ""


def _data_inclusao_iso(e: ExameFila) -> str:
    """Data de inclusão exibida. Para registros importados (sem criado_por —
    lote Vivver, cujo created_at é a data da importação, ex.: 19/11/2026),
    vale a data do pedido original. Para lançamentos nativos, created_at."""
    importado = not (getattr(e, "criado_por", "") or "").strip() or bool(
        (getattr(e, "codigo_solicitacao_origem", "") or "").strip()
    )
    try:
        if importado and e.data_pedido:
            return e.data_pedido.strftime("%d/%m/%Y 00:00")
    except Exception:
        pass
    try:
        if getattr(e, "created_at", None):
            return e.created_at.strftime("%d/%m/%Y %H:%M")  # type: ignore[union-attr]
    except Exception:
        pass

    try:
        return e.data_pedido.strftime("%d/%m/%Y 00:00") if e.data_pedido else ""
    except Exception:
        return ""


def _identificar_grupo_tipo(e: ExameFila) -> tuple[str, str]:
    """Fila 'geral'/principal do serviço (posição geral exibida).

    - Consultas especializadas/retornos/avaliações: a fila geral é POR
      ESPECIALIDADE (CBO/nome), separando consulta × retorno × avaliação.
      Misturar todas as especialidades num único contador (2.5 mil) não
      representa a fila real de quem regula (ex.: cardiologia ≠ neurologia).
    - Demais serviços: fila geral = tipo de serviço do Vivver/servico_tipo
      (ULTRASSONOGRAFIA, MAMOGRAFIA, TOMOGRAFIA...), como no sistema anterior.
    """
    tf = (e.tipo_fila or "").strip()
    tf_norm = _remover_acentos(tf).upper()
    if _eh_consulta_especializada(e):
        chave_esp, rot_esp = _identificar_grupo_especialidade(e)
        ex_norm = _remover_acentos(e.exame or "").upper()
        if "RETORNO" in tf_norm or "RETORNO" in ex_norm:
            bucket, rot_bucket = "RETORNO", "Retorno"
        elif "AVALIACAO" in tf_norm:
            bucket, rot_bucket = "AVALIACAO", "Avaliação"
        else:
            bucket, rot_bucket = "CONSULTA", ""
        rotulo = f"{rot_esp} · {rot_bucket}" if rot_bucket else rot_esp
        return f"GERALCONS:{bucket}|{chave_esp}", rotulo
    if tf_norm not in {"", "ELETIVO", "URGENTE", "PRIORITARIO", "PRIORIDADE", "ROTINA", "GERAL"}:
        return tf_norm, tf
    return "PROCEDIMENTOS", "Procedimentos"


# Cache curto do ranking da fila. O cálculo carrega TODA a fila (milhares de
# pedidos) e ordena em Python; repeti-lo em cada requisição era o maior custo
# da tela de Fila de Espera. O ranking muda só quando um pedido é incluído,
# alterado ou removido — os eventos abaixo limpam o cache; o TTL cobre os
# outros workers (o cache é por processo) e operações em massa via UPDATE.
_RANK_CACHE: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()
_RANK_CACHE_LOCK = threading.Lock()
_RANK_CACHE_TTL = float(os.getenv("TFD_RANK_CACHE_TTL", "20"))
_OPCOES_CACHE: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()
_OPCOES_CACHE_TTL = float(os.getenv("TFD_OPCOES_CACHE_TTL", "30"))


def _cache_limpar() -> None:
    """Invalida ranking e opções de filtro (chamado em qualquer escrita de exame)."""
    with _RANK_CACHE_LOCK:
        _RANK_CACHE.clear()
        _OPCOES_CACHE.clear()


@sa_event.listens_for(ExameFila, "after_insert")
@sa_event.listens_for(ExameFila, "after_update")
@sa_event.listens_for(ExameFila, "after_delete")
def _exame_fila_escrito(*_args) -> None:  # pragma: no cover - evento do ORM
    _cache_limpar()


@sa_event.listens_for(TipoFila, "after_insert")
@sa_event.listens_for(TipoFila, "after_update")
@sa_event.listens_for(TipoFila, "after_delete")
def _tipo_fila_escrito(*_args) -> None:  # pragma: no cover - evento do ORM
    _cache_limpar()


def _rank_cache_obter(db: Session, status_filtro: str | None):
    try:
        bind = db.get_bind()
        with _RANK_CACHE_LOCK:
            item = _RANK_CACHE.get(bind, {}).get(status_filtro)
    except TypeError:
        return None
    if item and (time.monotonic() - item[0]) < _RANK_CACHE_TTL:
        return item[1], item[2]
    return None


def _rank_cache_guardar(db: Session, status_filtro: str | None, rank_tipo, rank_esp) -> None:
    try:
        bind = db.get_bind()
        with _RANK_CACHE_LOCK:
            por_status = _RANK_CACHE.setdefault(bind, {})
            por_status[status_filtro] = (time.monotonic(), rank_tipo, rank_esp)
    except TypeError:
        pass


def _opcoes_cache_obter(db: Session, chave: tuple):
    try:
        bind = db.get_bind()
        with _RANK_CACHE_LOCK:
            item = _OPCOES_CACHE.get(bind, {}).get(chave)
    except TypeError:
        return None
    if item and (time.monotonic() - item[0]) < _OPCOES_CACHE_TTL:
        return item[1]
    return None


def _opcoes_cache_guardar(db: Session, chave: tuple, opcoes) -> None:
    try:
        bind = db.get_bind()
        with _RANK_CACHE_LOCK:
            _OPCOES_CACHE.setdefault(bind, {})[chave] = (time.monotonic(), opcoes)
    except TypeError:
        pass


def _calcular_duplo_rank(
    db: Session,
    status_filtro: str | None = None,
) -> tuple[dict[int, tuple[int, int, str]], dict[int, tuple[int, int, str]]]:
    """Calcula ordenações sequenciais independentes e estritas sobre TODA a
    fila aguardando (nunca sobre a página/filtro exibido):
    1. rank_tipo (posição geral): dentro da fila principal do serviço —
       por especialidade p/ consultas especializadas/retornos/avaliações;
       por tipo de serviço (Vivver) p/ os demais (US, mamografia, tomografia...).
    2. rank_esp (posição específica): na fila do exame efetivamente marcado —
       consultas: especialidade + procedimento; exames: tipo + procedimento.
    Retorna (rank_tipo, rank_esp) como dicionários {id: (posicao, total, rotulo)}.
    """
    em_cache = _rank_cache_obter(db, status_filtro)
    if em_cache is not None:
        return em_cache
    filtro_st = [ExameFila.status == status_filtro] if status_filtro else [ExameFila.status == "aguardando"]
    base = list(
        db.exec(
            select(ExameFila).where(ExameFila.ativo == True, *filtro_st)
        ).all()
    )
    if not base:
        base = list(
            db.exec(
                select(ExameFila).where(ExameFila.ativo == True, ExameFila.status.in_(["aguardando", "agendado"]))
            ).all()
        )
    # 1. Posição Global por Tipo de Fila
    grupos_tipo: dict[str, list[ExameFila]] = {}
    rotulos_tipo: dict[str, str] = {}
    for e in base:
        chave, rot = _identificar_grupo_tipo(e)
        grupos_tipo.setdefault(chave, []).append(e)
        rotulos_tipo[chave] = rot

    rank_tipo: dict[int, tuple[int, int, str]] = {}
    for chave, membros in grupos_tipo.items():
        total = len(membros)
        for i, m in enumerate(_ordenar_fila(membros)):
            rank_tipo[m.id] = (i + 1, total, rotulos_tipo[chave])

    # 2. Posição Específica (Especialidade p/ consultas; Procedimento p/ exames/cirurgias)
    grupos_esp: dict[str, list[ExameFila]] = {}
    rotulos_esp: dict[str, str] = {}
    for e in base:
        chave, rot = _identificar_grupo_fila_especifica(e)
        grupos_esp.setdefault(chave, []).append(e)
        rotulos_esp[chave] = rot

    rank_esp: dict[int, tuple[int, int, str]] = {}
    for chave, membros in grupos_esp.items():
        total = len(membros)
        for i, m in enumerate(_ordenar_fila(membros)):
            rank_esp[m.id] = (i + 1, total, rotulos_esp[chave])

    _rank_cache_guardar(db, status_filtro, rank_tipo, rank_esp)
    return rank_tipo, rank_esp


def _rank_por_grupo(db: Session, status_filtro: str | None = None) -> dict[int, tuple[int, int, str]]:
    """Posição na fila específica do encaminhamento (consultas por especialidade; exames por procedimento)."""
    _, rank_esp = _calcular_duplo_rank(db, status_filtro)
    return rank_esp


def _com_posicao(
    db: Session,
    itens: list[ExameFila],
    status_filtro: str | None = None,
    filtro_tipo: str = "",
    filtro_esp: str = "",
    filtro_proc: str = "",
    filtro_q: str = "",
    offset_base: int = 0,
    total_filtrado: int | None = None,
) -> list[ExameOut]:
    """Posições segmentadas: geral (serviço/especialidade), específica
    (exame marcado) e legado (= específica).

    As posições são SEMPRE os ranks globais da fila inteira
    (_calcular_duplo_rank sobre todos os aguardando+ativos), independentemente
    de filtro, busca, ordenação escolhida ou página exibida. Nunca derivar
    posição do índice na página (`offset+idx`): isso fazia a "posição geral"
    mudar conforme o que estava sendo mostrado na tela do usuário.
    Os parâmetros filtro_*/offset_base/total_filtrado são mantidos por
    compatibilidade de assinatura e ignorados no cálculo.
    """
    rank_tipo, rank_esp = _calcular_duplo_rank(db, status_filtro)
    total_geral = len(rank_tipo) or (
        db.exec(
            select(func.count(ExameFila.id)).where(
                ExameFila.ativo == True,
                ExameFila.status == (status_filtro or "aguardando"),
            )
        ).one() or 1
    )

    # Exames obrigatórios (complementares) da página em lote único
    obrig_resumo = _ex_obrig.resumo_obrigatorios(db, [e.id for e in itens if e.id])

    # Otimização N+1: pré-carrega todos os pacientes da página em lote único
    pacs_map: dict[int, Paciente] = {}
    pac_ids = {e.paciente_id for e in itens if e.paciente_id}
    if pac_ids:
        pacs = db.exec(select(Paciente).where(Paciente.id.in_(pac_ids))).all()
        pacs_map = {p.id: p for p in pacs}

    out: list[ExameOut] = []
    for e in itens:
        pac = pacs_map.get(e.paciente_id)
        pos_t, tot_t, rot_t = rank_tipo.get(e.id, (None, None, ""))
        pos_esp, tot_esp, rot_esp = rank_esp.get(e.id, (None, None, ""))
        pos_leg, tot_leg, rot_leg = pos_esp, tot_esp, rot_esp

        dump = e.model_dump()
        if not dump.get("numero_pedido"):
            dump["numero_pedido"] = dump.get("codigo_curto") or (gerar_exame_curto_aleatorio(None, e.id) if e.id else "")
        if not dump.get("codigo_curto"):
            dump["codigo_curto"] = dump.get("numero_pedido") or ""

        sit_cad = (getattr(pac, "situacao_cadastral", None) or ("obito" if getattr(pac, "data_obito", None) else "ativo")).strip().lower()
        mot_cad = getattr(pac, "motivo_situacao", "") or ""
        eh_obito_ou_mudanca = bool(
            sit_cad in ("obito", "mudanca_municipio", "inativo")
            or getattr(pac, "data_obito", None)
            or ("obito" in mot_cad.lower() or "faleceu" in mot_cad.lower() or "mudan" in mot_cad.lower())
        )
        alerta_sit = ""
        if eh_obito_ou_mudanca:
            if sit_cad == "obito" or getattr(pac, "data_obito", None) or "obito" in mot_cad.lower() or "faleceu" in mot_cad.lower():
                alerta_sit = "Paciente em óbito"
            elif sit_cad == "mudanca_municipio" or "mudan" in mot_cad.lower():
                alerta_sit = "Mudança de município"
            elif sit_cad == "inativo":
                alerta_sit = "Cadastro inativo"
            else:
                alerta_sit = "Inelegível"

        out.append(
            ExameOut(
                **dump,
                criado_por_nome=e.criado_por or "Sistema",
                agendado_por_nome=e.criado_por or "Sistema",
                paciente_nome=pac.nome if pac else "?",
                paciente_cpf=pac.cpf if pac else "",
                paciente_endereco=pac.endereco if pac else "",
                paciente_numero=pac.endereco_numero if pac else "",
                paciente_complemento=pac.complemento if pac else "",
                paciente_bairro=pac.bairro if pac else "",
                paciente_municipio=pac.municipio if pac else "",
                paciente_telefone=pac.telefone if pac else "",
                paciente_cns=pac.cns if pac else "",
                paciente_acs=pac.acs_nome if pac else "",
                paciente_nascimento=pac.nascimento if pac else None,
                paciente_situacao_cadastral=sit_cad,
                paciente_motivo_situacao=mot_cad,
                paciente_obito_ou_mudanca=eh_obito_ou_mudanca,
                alerta_situacao=alerta_sit,
                obrigatorios_total=obrig_resumo.get(e.id, {}).get("obrigatorios_total", 0),
                obrigatorios_pendentes=obrig_resumo.get(e.id, {}).get("obrigatorios_pendentes", 0),
                obrigatorios_pendentes_nomes=obrig_resumo.get(e.id, {}).get("obrigatorios_pendentes_nomes", []),
                pode_agendar=obrig_resumo.get(e.id, {}).get("pode_agendar", True),
                motivo_cancelamento=e.motivo_remocao or "",
                cancelado_em=e.removido_em,
                cancelado_por=e.removido_por or "",
                posicao=pos_leg,
                total_fila=tot_leg if tot_leg is not None else total_geral,
                grupo_fila=rot_leg or "",
                posicao_tipo=pos_t,
                total_tipo=tot_t,
                grupo_tipo=rot_t or "",
                posicao_especialidade=pos_esp,
                total_especialidade=tot_esp,
                grupo_especialidade=rot_esp or "",
            )
        )
    return out


def _calcular_idade(nascimento: date | None, referencia: date | None = None) -> int | None:
    """Calcula a idade em anos completos a partir da data de nascimento."""
    if not nascimento:
        return None
    hoje = referencia or date.today()
    idade = hoje.year - nascimento.year - ((hoje.month, hoje.day) < (nascimento.month, nascimento.day))
    return idade if idade >= 0 else None


@router.get("/exames", response_model=Pagina[ExameOut])
@router.get("/fila", response_model=Pagina[ExameOut])
@router.get("/procedimentos/fila", response_model=Pagina[ExameOut])
def listar_exames(
    status_: str | None = Query(default=None, alias="status"),
    q: str = Query(default="", max_length=80),
    prioridade: str | None = None,
    especialidade: str = Query(default="", max_length=80),
    tipo_fila: str = Query(default="", max_length=80),
    tipo_servico: str = Query(default="", max_length=80),
    fila_id: int | None = Query(default=None),
    tipo_servico_id: int | None = Query(default=None),
    procedimento: str = Query(default="", max_length=150),
    codigo_especialidade: str = Query(default="", max_length=80),
    justificativa: str = Query(default="", max_length=150),
    destino: str = Query(default="", max_length=120),
    unidade_id: int | None = Query(default=None),
    unidade: str = Query(default="", max_length=150),
    data_de: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    data_ate: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    agendada_em: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    agendada_de: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    agendada_ate: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    apenas_agendados: bool = Query(default=False),
    idade_min: int | None = Query(default=None, ge=0, le=150),
    idade_max: int | None = Query(default=None, ge=0, le=150),
    excluir_laboratorio: bool = Query(default=False),
    apenas_laboratorio: bool = Query(default=False),
    meus: bool = Query(default=False),
    ordenacao: str = Query(default="prioridade", pattern="^(prioridade|cronologica)$"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=100000),
    db: Session = Depends(get_db),
    ator: User = Depends(need_any_perm("tfd_exames", "tfd_medico", "tfd_fila_lancamento", "tfd_agenda", "tfd")),
):
    p_meus = meus if isinstance(meus, bool) else False
    p_page = page if isinstance(page, int) and page > 0 else 1
    p_limit = limit if isinstance(limit, int) and limit > 0 else 100
    p_ordenacao = ordenacao if isinstance(ordenacao, str) and ordenacao in ("prioridade", "cronologica") else "prioridade"
    p_status = status_ if isinstance(status_, str) else None
    p_q = q if isinstance(q, str) else ""
    p_esp = especialidade if isinstance(especialidade, str) else ""
    p_tf = tipo_fila if isinstance(tipo_fila, str) and tipo_fila.strip() else (tipo_servico if isinstance(tipo_servico, str) else "")
    p_proc = procedimento if isinstance(procedimento, str) else ""
    p_cbo = codigo_especialidade if isinstance(codigo_especialidade, str) else ""
    p_just = justificativa if isinstance(justificativa, str) else ""
    p_dest = destino if isinstance(destino, str) else ""
    p_uid = unidade_id if isinstance(unidade_id, int) else None
    p_fid = fila_id if isinstance(fila_id, int) else (tipo_servico_id if isinstance(tipo_servico_id, int) else None)
    p_unome = unidade if isinstance(unidade, str) else ""
    p_de = data_de if isinstance(data_de, str) else None
    p_ate = data_ate if isinstance(data_ate, str) else None
    p_ag = agendada_em if isinstance(agendada_em, str) else None
    p_ag_de = agendada_de if isinstance(agendada_de, str) else None
    p_ag_ate = agendada_ate if isinstance(agendada_ate, str) else None
    p_apenas_ag = apenas_agendados if isinstance(apenas_agendados, bool) else False
    p_idade_min = idade_min if isinstance(idade_min, int) else None
    p_idade_max = idade_max if isinstance(idade_max, int) else None

    filtros, join_paciente = _condicoes_fila(
        db, ator, p_status, p_q, prioridade, p_esp, p_tf,
        p_proc, p_cbo, p_dest, p_de, p_ate,
        p_ag, p_meus, p_uid, p_unome,
        p_ag_de, p_ag_ate, p_apenas_ag,
        justificativa=p_just,
        idade_min=p_idade_min,
        idade_max=p_idade_max,
        excluir_laboratorio=excluir_laboratorio,
        apenas_laboratorio=apenas_laboratorio,
        fila_id=p_fid,
    )
    if filtros is None:
        return {"data": [], "total": 0, "page": 1, "pages": 1}
    base = _consulta_fila(db, filtros, join_paciente)
    # Contagem e página na mesma varredura: o count vai como window function,
    # evitando repetir a busca inteira só para saber o total. A contagem
    # separada só é usada quando a página pedida está fora do fim da lista.
    consulta = base.add_columns(func.count().over().label("total_filtrado"))
    offset = (p_page - 1) * p_limit

    def _buscar_pagina(pos: int):
        return db.execute(
            consulta.order_by(*_ordem_sql_fila(db, p_ordenacao))
            .offset(pos)
            .limit(p_limit)
        ).all()

    linhas = _buscar_pagina(offset)
    if linhas:
        total = linhas[0][1] or 0
        pagina = [linha[0] for linha in linhas]
    else:
        total = db.exec(select(func.count()).select_from(base.subquery())).one() or 0
        pagina = []
    meta = paginar(total, p_page, p_limit)
    offset = meta["offset"]
    if meta["page"] != p_page and total:
        # Página pedida passou do fim: devolve a última página, como antes.
        linhas = _buscar_pagina(offset)
        pagina = [linha[0] for linha in linhas]
    return {
        "data": _com_posicao(
            db,
            pagina,
            status_filtro=p_status,
            filtro_tipo=p_tf,
            filtro_esp=p_cbo or p_esp,
            filtro_proc=p_proc,
            filtro_q=p_q,
            offset_base=offset,
            total_filtrado=total,
        ),
        "total": total,
        "page": meta["page"],
        "pages": meta["pages"],
    }


def _limites_idade_fila(
    idade_min: int | None, idade_max: int | None
) -> tuple[date | None, date | None]:
    """Converte idade mínima/máxima em limites de data de nascimento.

    Mesma conta de ``_calcular_idade``: idade >= N equivale a ter nascido até
    a data de hoje menos N anos (29/02 ajustado para 28/02).
    """
    hoje = date.today()

    def _menos_anos(anos: int) -> date:
        ano = hoje.year - anos
        dia = min(hoje.day, monthrange(ano, hoje.month)[1])
        return date(ano, hoje.month, dia)

    limite_min = _menos_anos(idade_min) if isinstance(idade_min, int) else None
    limite_max = _menos_anos(idade_max + 1) if isinstance(idade_max, int) else None
    return limite_min, limite_max


def _condicoes_busca_fila(db: Session, termo: str) -> list:
    """Busca livre da fila resolvida no SQL, sem varrer a fila no Python.

    Cada palavra digitada precisa aparecer em algum campo do pedido ou do
    paciente (nome, CPF, CNS, prontuário, número do pedido, procedimento...).
    """
    palavras = [p for p in normalizar_busca(termo).split() if p]
    if not palavras:
        return []

    colunas_codigo = [
        ExameFila.codigo_curto,
        ExameFila.numero_pedido,
        ExameFila.codigo_legado,
        ExameFila.codigo_solicitacao_origem,
        ExameFila.codigo_procedimento,
        ExameFila.codigo_especialidade,
    ]
    colunas_texto = [
        ExameFila.exame,
        ExameFila.especialidade,
        ExameFila.tipo_fila,
        ExameFila.nome_especialidade,
        ExameFila.destino,
        ExameFila.justificativa,
        ExameFila.justificativa_prioridade,
        Paciente.nome,
        Paciente.cns,
        Paciente.cpf,
        Paciente.codigo_prontuario,
    ]
    id_texto = func.cast(ExameFila.id, String)
    paciente_texto = func.cast(ExameFila.paciente_id, String)
    # substr com início calculado funciona igual no PostgreSQL e no SQLite
    # (substr(texto, -6) não recorta do fim no PostgreSQL).
    id_com_zeros = literal("000000") + id_texto
    pr_com_zeros = literal("00000") + paciente_texto
    id_ex = func.lower(
        literal("EX-") + func.substr(id_com_zeros, func.length(id_com_zeros) - 5, 6)
    )
    id_pr = func.lower(
        literal("PR-") + func.substr(pr_com_zeros, func.length(pr_com_zeros) - 4, 5)
    )

    condicoes = []
    for palavra in palavras:
        data_w = _parse_data_nascimento_termo(palavra)
        if data_w is not None and "/" in palavra:
            condicoes.append(Paciente.nascimento == data_w)
            continue
        ors = [ilike_sem_acento(db, coluna, palavra) for coluna in colunas_texto]
        # Códigos são só dígitos/letras sem acento: ILIKE direto evita a
        # normalização (unaccent) em cada linha da fila.
        ors.extend(coluna.ilike(f"%{palavra}%") for coluna in colunas_codigo)
        ors.extend([
            id_texto.ilike(f"%{palavra}%"),
            paciente_texto.ilike(f"%{palavra}%"),
            id_ex.ilike(f"%{palavra}%"),
            id_pr.ilike(f"%{palavra}%"),
        ])
        if data_w is not None:
            ors.append(Paciente.nascimento == data_w)
        condicoes.append(or_(*ors))
    return condicoes


def _condicoes_fila(
    db: Session,
    ator: User,
    status_: str | None = None,
    q: str = "",
    prioridade: str | None = None,
    especialidade: str = "",
    tipo_fila: str = "",
    procedimento: str = "",
    codigo_especialidade: str = "",
    destino: str = "",
    data_de: str | None = None,
    data_ate: str | None = None,
    agendada_em: str | None = None,
    meus: bool = False,
    unidade_id: int | None = None,
    unidade: str = "",
    agendada_de: str | None = None,
    agendada_ate: str | None = None,
    apenas_agendados: bool = False,
    justificativa: str = "",
    idade_min: int | None = None,
    idade_max: int | None = None,
    excluir_laboratorio: bool = False,
    apenas_laboratorio: bool = False,
    fila_id: int | None = None,
) -> tuple[list | None, bool]:
    """Monta as condições SQL da fila (listagem e exportação).

    Retorna ``(None, False)`` quando o filtro "meus" não encontra médico
    vinculado (a lista é vazia). O segundo item indica se o paciente precisa
    entrar no JOIN (busca por nome/CPF/CNS e filtro de idade).
    """
    from app.services.users import (
        condicao_filtro_tipos_fila,
        tipos_fila_lab_autorizados_usuario,
    )

    # Cancelados usam soft delete (ativo=False). Para que continuem
    # consultáveis/auditáveis, a listagem inclui inativos quando o filtro é
    # explicitamente de cancelados ou "fora da fila".
    incluir_cancelados = (status_ or "").strip().lower() in ("cancelado", "fora_da_fila")
    if incluir_cancelados:
        filtros = [
            or_(
                ExameFila.ativo == True,  # noqa: E712
                ExameFila.status == "cancelado",
            )
        ]
    else:
        filtros = [ExameFila.ativo == True]  # noqa: E712

    # A fila TFD é de consulta livre: a allowlist de tipos vale apenas para
    # lançamento (validada em criar_exame/criar_exames_lote). A fila de
    # laboratório mantém a restrição própria de visualização.
    autorizados_fila = (
        tipos_fila_lab_autorizados_usuario(db, ator) if apenas_laboratorio else None
    )
    cond_rbac_fila = condicao_filtro_tipos_fila(
        db, autorizados_fila, ExameFila.fila_id, ExameFila.tipo_fila
    )
    if cond_rbac_fila is not None:
        filtros.append(cond_rbac_fila)

    if fila_id is not None:
        tf_match = db.get(TipoFila, fila_id)
        if tf_match:
            filtros.append(
                or_(
                    ExameFila.fila_id == fila_id,
                    ExameFila.tipo_fila == tf_match.nome,
                    ilike_sem_acento(db, ExameFila.especialidade, tf_match.nome),
                )
            )
        else:
            filtros.append(ExameFila.fila_id == fila_id)

    # Segregação estrutural de filas: laboratório vs regulação geral
    if excluir_laboratorio:
        filas_lab = {t.nome.strip().upper() for t in db.exec(select(TipoFila).where(TipoFila.tipo_fila == "EXAME_LABORATORIAL")).all()}
        conds_excluir = [
            ExameFila.tipo_fila.ilike("%SANGUE%"),
            ExameFila.tipo_fila.ilike("%LABORAT%"),
            ExameFila.tipo_fila.ilike("%BIOQUIM%"),
        ]
        for fn in filas_lab:
            if fn:
                conds_excluir.append(ExameFila.tipo_fila.ilike(f"%{fn}%"))
        filtros.append(not_(or_(*conds_excluir)))
    elif apenas_laboratorio:
        filas_lab = {t.nome.strip().upper() for t in db.exec(select(TipoFila).where(TipoFila.tipo_fila == "EXAME_LABORATORIAL")).all()}
        conds_incluir = [
            ExameFila.tipo_fila.ilike("%SANGUE%"),
            ExameFila.tipo_fila.ilike("%LABORAT%"),
            ExameFila.tipo_fila.ilike("%BIOQUIM%"),
        ]
        for fn in filas_lab:
            if fn:
                conds_incluir.append(ExameFila.tipo_fila.ilike(f"%{fn}%"))
        filtros.append(or_(*conds_incluir))
    if isinstance(agendada_em, str) and agendada_em:
        try:
            filtros.append(ExameFila.data_agendada == date.fromisoformat(agendada_em))
        except ValueError:
            pass
    if isinstance(agendada_de, str) and agendada_de:
        try:
            filtros.append(ExameFila.data_agendada >= date.fromisoformat(agendada_de))
        except Exception:
            pass
    if isinstance(agendada_ate, str) and agendada_ate:
        try:
            filtros.append(ExameFila.data_agendada <= date.fromisoformat(agendada_ate))
        except Exception:
            pass
    if apenas_agendados is True:
        filtros.append(ExameFila.data_agendada.isnot(None))
    if meus is True:
        # Painel Médico: só solicitações em que o médico está envolvido.
        med = medico_do_usuario(db, ator)
        if not med:
            return None, False
        filtros.append(ExameFila.medico_id == med.id)
    if isinstance(status_, str) and status_:
        st_clean = status_.strip()
        if st_clean == "fora_da_fila":
            filtros.append(ExameFila.status.in_(["agendado", "realizado", "cancelado", "recepcionado", "faltou", "desistiu"]))
        else:
            filtros.append(ExameFila.status == st_clean)
    if isinstance(prioridade, str) and prioridade:
        filtros.append(ExameFila.prioridade == prioridade)
    if isinstance(unidade_id, int):
        filtros.append(ExameFila.unidade_saude_id == unidade_id)
    elif isinstance(unidade, str) and unidade.strip():
        u_str = unidade.strip()
        filtros.append(
            (ilike_sem_acento(db, ExameFila.unidade_nome, u_str))
            | (ExameFila.unidade_cnes == u_str)
        )
    if isinstance(especialidade, str) and especialidade.strip():
        # Compat: busca em especialidade legada + CBO + nome especialidade novo modelo + exame
        esp_strip = especialidade.strip()
        filtros.append(
            (ilike_sem_acento(db, ExameFila.especialidade, esp_strip))
            | (ExameFila.codigo_especialidade.ilike(f"%{esp_strip}%"))
            | (ilike_sem_acento(db, ExameFila.nome_especialidade, esp_strip))
            | (ilike_sem_acento(db, ExameFila.exame, esp_strip))
        )
    if isinstance(tipo_fila, str) and tipo_fila.strip():
        tf_strip = tipo_fila.strip()
        if tf_strip.upper() in ("EXAME", "PROCEDIMENTO", "EXAMES", "PROCEDIMENTOS"):
            filtros.append(
                (ilike_sem_acento(db, ExameFila.tipo_fila, "EXAME"))
                | (ilike_sem_acento(db, ExameFila.tipo_fila, "PROCEDIMENTO"))
            )
        else:
            filtros.append(ilike_sem_acento(db, ExameFila.tipo_fila, tf_strip))
    if isinstance(procedimento, str) and procedimento.strip():
        # Busca por nome exato do procedimento OU código procedimento OU texto exame
        p_strip = procedimento.strip()
        if p_strip.upper() in ("EXAME", "PROCEDIMENTO", "EXAMES", "PROCEDIMENTOS"):
            filtros.append(
                (ilike_sem_acento(db, ExameFila.exame, "EXAME"))
                | (ilike_sem_acento(db, ExameFila.exame, "PROCEDIMENTO"))
                | (ExameFila.codigo_procedimento.ilike(f"%{p_strip}%"))
            )
        else:
            filtros.append(
                (ilike_sem_acento(db, ExameFila.exame, p_strip))
                | (ExameFila.codigo_procedimento.ilike(f"%{p_strip}%"))
            )
    if isinstance(justificativa, str) and justificativa.strip():
        filtros.append(
            ilike_sem_acento(db, ExameFila.justificativa, justificativa.strip())
        )
    if isinstance(codigo_especialidade, str) and codigo_especialidade.strip():
        esp_strip = codigo_especialidade.strip()
        # O filtro "Especialidade (do CBO)" chega como código CBO (ex.: 225265)
        # ou como rótulo textual quando o pedido não possui CBO preenchido.
        if _re.fullmatch(r"\d{4,6}", esp_strip):
            cbo_strip = esp_strip
            from app.models.lab_exames import SigtapCbo

            procs_compativeis = {
                c.procedimento_codigo
                for c in db.exec(select(SigtapCbo).where(SigtapCbo.cbo == cbo_strip)).all()
                if c.procedimento_codigo
            }
            nome_cbo = CBO_PARA_NOME_CANONICO.get(cbo_strip, "")
            condicoes_cbo = [ExameFila.codigo_especialidade == cbo_strip]
            if procs_compativeis:
                # Compatibilidade SIGTAP só vale como fallback para pedidos sem
                # CBO. Códigos compartilhados (ex.: 0301010072 - consulta
                # especializada) são compatíveis com TODOS os CBOs; usá-los sem
                # essa trava fazia o filtro devolver a fila inteira (2.523).
                condicoes_cbo.append(
                    and_(
                        or_(
                            ExameFila.codigo_especialidade == "",
                            ExameFila.codigo_especialidade.is_(None),
                        ),
                        ExameFila.codigo_procedimento.in_(procs_compativeis),
                    )
                )
            if nome_cbo:
                # Nomes comparados por igualdade (sem acento/caixa) para não
                # confundir especialidades que são substrings uma da outra,
                # como "Urologista" dentro de "Neurologista".
                alvos = {nome_cbo.strip().lower()}
                nome_simples = nome_cbo.replace("Médico ", "").replace("médico ", "").strip()
                if nome_simples:
                    alvos.add(nome_simples.lower())
                condicoes_cbo.append(
                    and_(
                        or_(
                            ExameFila.codigo_especialidade == "",
                            ExameFila.codigo_especialidade.is_(None),
                        ),
                        or_(
                            func.lower(func.trim(ExameFila.nome_especialidade)).in_(alvos),
                            func.lower(func.trim(ExameFila.especialidade)).in_(alvos),
                        ),
                    )
                )
                # Linhas antigas com o CBO trocado, mas com o NOME da
                # especialidade (ex.: gastroenterologista gravado com CBO de
                # endoscopia), pertencem à mesma especialidade no agrupamento.
                condicoes_cbo.append(
                    or_(
                        igual_sem_acento(db, ExameFila.nome_especialidade, nome_cbo),
                        igual_sem_acento(db, ExameFila.especialidade, nome_cbo),
                        igual_sem_acento(db, ExameFila.nome_especialidade, nome_simples),
                        igual_sem_acento(db, ExameFila.especialidade, nome_simples),
                    )
                )
            filtros.append(or_(*condicoes_cbo))
        else:
            # Rótulo textual vindo do grupo "ESP:" das opções de filtro.
            alvos = {esp_strip.lower()}
            if esp_strip.lower().startswith("médico "):
                alvos.add(esp_strip.lower()[len("médico "):].strip())
            else:
                alvos.add(f"médico {esp_strip.lower()}")
            filtros.append(
                or_(
                    func.lower(func.trim(ExameFila.nome_especialidade)).in_(alvos),
                    func.lower(func.trim(ExameFila.especialidade)).in_(alvos),
                )
            )
    if isinstance(destino, str) and destino.strip():
        filtros.append(ilike_sem_acento(db, ExameFila.destino, destino.strip()))
    if isinstance(data_de, str) and data_de:
        try:
            filtros.append(ExameFila.data_pedido >= date.fromisoformat(data_de))
        except ValueError:
            pass
    if isinstance(data_ate, str) and data_ate:
        try:
            filtros.append(ExameFila.data_pedido <= date.fromisoformat(data_ate))
        except ValueError:
            pass

    # Busca livre e idade são resolvidas no SQL: antes cada requisição
    # carregava a fila inteira e comparava campo a campo em Python.
    precisa_paciente = False
    if isinstance(q, str) and q.strip():
        filtros.extend(_condicoes_busca_fila(db, q))
        precisa_paciente = True
    limite_min, limite_max = _limites_idade_fila(idade_min, idade_max)
    if limite_min is not None or limite_max is not None:
        precisa_paciente = True
        filtros.append(Paciente.nascimento.isnot(None))
        if limite_min is not None:
            filtros.append(Paciente.nascimento <= limite_min)
        if limite_max is not None:
            filtros.append(Paciente.nascimento > limite_max)
    return filtros, precisa_paciente


def _consulta_fila(db: Session, filtros: list, join_paciente: bool):
    base = select(ExameFila).where(*filtros)
    if join_paciente:
        base = base.outerjoin(Paciente, Paciente.id == ExameFila.paciente_id)
    return base


def _expr_num_origem(db: Session):
    """Nº da solicitação de origem como inteiro para desempate no SQL."""
    coluna = ExameFila.codigo_solicitacao_origem
    dialeto = ""
    try:
        dialeto = db.get_bind().dialect.name
    except Exception:
        pass
    # Em produção (PostgreSQL) a coluna é numérica; o regexp protege contra
    # importações antigas com texto. No SQLite dos testes o CAST simples basta.
    digitos = (
        func.regexp_replace(coluna, r"\D", "", "g")
        if dialeto == "postgresql"
        else coluna
    )
    return func.coalesce(func.cast(func.nullif(digitos, ""), Integer), 10**12)


def _ordem_sql_fila(db: Session, ordenacao: str = "prioridade") -> list:
    """Mesma ordem de ``_ordenar_fila``, agora aplicável no banco."""
    data = ExameFila.data_pedido
    num = _expr_num_origem(db)
    if ordenacao == "cronologica":
        return [data.asc(), num, ExameFila.id]
    peso = case(
        (ExameFila.prioridade == "urgente", 0),
        (ExameFila.prioridade == "rotina", 1),
        else_=9,
    )
    return [peso, data.asc(), num, ExameFila.id]


def _filtrar_exames_lista(
    db: Session,
    ator: User,
    status_: str | None = None,
    q: str = "",
    prioridade: str | None = None,
    especialidade: str = "",
    tipo_fila: str = "",
    procedimento: str = "",
    codigo_especialidade: str = "",
    destino: str = "",
    data_de: str | None = None,
    data_ate: str | None = None,
    agendada_em: str | None = None,
    meus: bool = False,
    unidade_id: int | None = None,
    unidade: str = "",
    agendada_de: str | None = None,
    agendada_ate: str | None = None,
    apenas_agendados: bool = False,
    justificativa: str = "",
    idade_min: int | None = None,
    idade_max: int | None = None,
    excluir_laboratorio: bool = False,
    apenas_laboratorio: bool = False,
    fila_id: int | None = None,
) -> list:
    """Filtros da fila compartilhados entre listagem e exportação XLSX."""
    filtros, join_paciente = _condicoes_fila(
        db, ator, status_, q, prioridade, especialidade, tipo_fila,
        procedimento, codigo_especialidade, destino, data_de, data_ate,
        agendada_em, meus, unidade_id, unidade, agendada_de, agendada_ate,
        apenas_agendados, justificativa, idade_min, idade_max,
        excluir_laboratorio, apenas_laboratorio, fila_id,
    )
    if filtros is None:
        return []
    base = _consulta_fila(db, filtros, join_paciente)
    if apenas_agendados or agendada_de or agendada_ate or agendada_em:
        base = base.order_by(ExameFila.data_agendada.asc(), ExameFila.hora_agendada.asc())
    else:
        base = base.order_by(ExameFila.data_pedido.desc())
    return _ordenar_fila(list(db.exec(base).all()))

COLS_FILA = [
    {"chave": "codigo_curto", "rotulo": "Número do Pedido", "largura": 16},
    {"chave": "posicao", "rotulo": "Posição", "largura": 10},
    {"chave": "posicao_tipo", "rotulo": "Posição Geral (serviço/especialidade)", "largura": 24},
    {"chave": "posicao_especialidade", "rotulo": "Posição Especialidade", "largura": 22},
    {"chave": "risco", "rotulo": "Prioridade / Classificação de risco", "largura": 26},
    {"chave": "status", "rotulo": "Status", "largura": 20},
    {"chave": "data_pedido", "rotulo": "Data do Envio para Fila", "largura": 20, "formato": "data"},
    {"chave": "exame", "rotulo": "Procedimento", "largura": 48},
    {"chave": "especialidade", "rotulo": "Especialidade", "largura": 28},
    {"chave": "prontuario", "rotulo": "Prontuário", "largura": 16},
    {"chave": "paciente", "rotulo": "Paciente", "largura": 34},
    {"chave": "cpf", "rotulo": "CPF", "largura": 18, "formato": "texto"},
    {"chave": "cns", "rotulo": "Cartão SUS / CNS", "largura": 20, "formato": "texto"},
    {"chave": "logradouro", "rotulo": "Logradouro", "largura": 32},
    {"chave": "numero", "rotulo": "Número", "largura": 12, "formato": "texto"},
    {"chave": "bairro", "rotulo": "Bairro", "largura": 24},
    {"chave": "complemento", "rotulo": "Complemento", "largura": 18},
    {"chave": "municipio", "rotulo": "Município", "largura": 20},
    {"chave": "cep", "rotulo": "CEP", "largura": 14, "formato": "texto"},
    {"chave": "telefone", "rotulo": "Telefone", "largura": 18, "formato": "texto"},
    {"chave": "endereco_completo", "rotulo": "Endereço completo", "largura": 44},
    {"chave": "codigo_procedimento", "rotulo": "Código do Procedimento", "largura": 22},
    {"chave": "grupo_fila", "rotulo": "Fila específica", "largura": 28},
    {"chave": "data_agendada", "rotulo": "Data agendada", "largura": 14, "formato": "data"},
    {"chave": "hora", "rotulo": "Hora", "largura": 10},
    {"chave": "medico", "rotulo": "Médico", "largura": 28},
    {"chave": "unidade", "rotulo": "Unidade / destino", "largura": 28},
    {"chave": "justificativa", "rotulo": "Justificativa", "largura": 35},
    {"chave": "observacoes", "rotulo": "Observações", "largura": 35},
]


def _endereco_completo(pac) -> str:
    """Rua, número, bairro, complemento e CEP (cadastro local)."""
    if not pac:
        return ""
    partes = [
        (pac.endereco or "").strip(),
        f"Nº {(pac.endereco_numero or '').strip()}" if (pac.endereco_numero or "").strip() else "",
        (getattr(pac, "complemento", "") or "").strip(),
        (pac.bairro or "").strip(),
        f"CEP {(pac.cep or '').strip()}" if (pac.cep or "").strip() else "",
    ]
    return " · ".join([x for x in partes if x])


def _pec_documentos(cpfs: set, cnss: set) -> dict:
    """Backfill best-effort de CNS/CPF via DW PEC readonly (sem escrita).

    O DW expõe cadastro básico (cns, cpf, prontuário); endereço/telefone
    vêm do cadastro local. Falha silenciosa => só dados locais.
    """
    out: dict[str, dict] = {}
    if not cpfs and not cnss:
        return out
    try:
        from sqlalchemy import bindparam, text

        from app.services.pec import _pg

        conn, _ = _pg()
        if conn is None:
            return out
        try:
            for coluna, chaves in (("cpf", cpfs), ("cns", cnss)):
                lista = [c for c in chaves if c][:2000]
                if not lista:
                    continue
                stmt = text(
                    f"SELECT cns, cpf, prontuario FROM pec_pacientes WHERE {coluna} IN :chaves"  # noqa: S608
                ).bindparams(bindparam("chaves", expanding=True))
                for cns, cpf, _pront in conn.execute(stmt, {"chaves": lista}).all():
                    if cpf:
                        out.setdefault(f"cpf:{''.join(c for c in str(cpf) if c.isdigit())}",
                                       {"cns": cns or "", "cpf": cpf or ""})
                    if cns:
                        out.setdefault(f"cns:{''.join(c for c in str(cns) if c.isdigit())}",
                                       {"cns": cns or "", "cpf": cpf or ""})
        finally:
            try:
                conn.close()
            except Exception:
                pass
    except Exception:
        return {}
    return out


def _linha_fila(
    db: Session,
    cache: dict,
    e,
    pos: int | None = None,
    pos_tipo: int | None = None,
    pos_esp: int | None = None,
) -> dict:
    pac = cache.get(e.paciente_id)
    if pac is None:
        pac = db.get(Paciente, e.paciente_id)
        cache[e.paciente_id] = pac
    _, rotulo = _grupo_fila(e)
    cpf = "".join(c for c in (pac.cpf if pac else "") if c.isdigit())
    cns = "".join(c for c in (pac.cns if pac else "") if c.isdigit())
    pec = cache.get("pec") or {}
    comp = pec.get(f"cpf:{cpf}") or pec.get(f"cns:{cns}") or {}
    cod_curto = getattr(e, "numero_pedido", "") or getattr(e, "codigo_curto", "") or (gerar_exame_curto_aleatorio(None, getattr(e, "id", None)) if getattr(e, "id", None) else "")
    prontuario = getattr(pac, "codigo_prontuario", "") or (gerar_prontuario_aleatorio(None, getattr(pac, "id", None)) if pac and getattr(pac, "id", None) else "")

    nome_exame = (e.exame or "").strip()
    cod_proc = (e.codigo_procedimento or "").strip()
    if cod_proc and cod_proc not in nome_exame:
        procedimento_str = f"{cod_proc} - {nome_exame}"
    else:
        procedimento_str = nome_exame

    return {
        "codigo_curto": cod_curto,
        "posicao": pos or "",
        "posicao_tipo": pos_tipo or "",
        "posicao_especialidade": pos_esp or "",
        "risco": _risco_rotulo(e.prioridade),
        "status": _status_rotulo(e),
        "data_pedido": e.data_pedido,
        "exame": procedimento_str,
        "especialidade": e.nome_especialidade or e.especialidade or e.tipo_fila or "",
        "prontuario": prontuario,
        "paciente": pac.nome if pac else "?",
        "cpf": pac.cpf if pac else "",
        "cns": (pac.cns if pac and pac.cns else comp.get("cns", "")) or "",
        "logradouro": (pac.endereco or "") if pac else "",
        "numero": (pac.endereco_numero or "") if pac else "",
        "bairro": (pac.bairro or "") if pac else "",
        "complemento": getattr(pac, "complemento", "") or "" if pac else "",
        "municipio": (pac.municipio or "") if pac else "",
        "cep": (pac.cep or "") if pac else "",
        "telefone": pac.telefone if pac else "",
        "endereco_completo": _endereco_completo(pac),
        "codigo_procedimento": cod_proc,
        "grupo_fila": rotulo,
        "data_agendada": e.data_agendada,
        "hora": e.hora_agendada or "",
        "medico": e.medico_nome or "",
        "unidade": e.unidade_nome or e.destino or "",
        "numero_pedido": cod_curto,
        "justificativa": e.justificativa or (e.justificativa_prioridade if e.justificativa_prioridade != "P1 - Médico ESF" else "") or "",
        "observacoes": e.observacoes or "",
    }


@router.get("/exames/exportar")
def exportar_fila(
    status_: str | None = Query(default=None, alias="status"),
    q: str = Query(default="", max_length=80),
    prioridade: str | None = None,
    especialidade: str = Query(default="", max_length=80),
    tipo_fila: str = Query(default="", max_length=80),
    tipo_servico: str = Query(default="", max_length=80),
    fila_id: int | None = Query(default=None),
    tipo_servico_id: int | None = Query(default=None),
    procedimento: str = Query(default="", max_length=150),
    codigo_especialidade: str = Query(default="", max_length=80),
    justificativa: str = Query(default="", max_length=150),
    destino: str = Query(default="", max_length=120),
    unidade_id: int | None = Query(default=None),
    unidade: str = Query(default="", max_length=150),
    data_de: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    data_ate: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    agendada_em: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    idade_min: int | None = Query(default=None, ge=0, le=150),
    idade_max: int | None = Query(default=None, ge=0, le=150),
    excluir_laboratorio: bool = Query(default=False),
    apenas_laboratorio: bool = Query(default=False),
    meus: bool = Query(default=False),
    ordenacao: str = Query(default="prioridade", pattern="^(prioridade|cronologica)$"),
    colunas: str | None = Query(default=None),
    ids: str | None = Query(default=None),
    db: Session = Depends(get_db),
    ator: User = Depends(need_any_perm("tfd_exames", "tfd_medico", "tfd_fila_lancamento")),
):
    """Exporta a fila de espera em XLSX respeitando os filtros ativos e seleção de colunas."""
    from app.services.export_xlsx import resposta_xlsx
    from app.core.audit import registrar_log_exportacao

    ids_set: set[int] = set()
    ids_str = ids if isinstance(ids, str) else None
    if ids_str and ids_str.strip():
        ids_set = {int(x.strip()) for x in ids_str.split(",") if x.strip().isdigit()}

    st_val = status_ if isinstance(status_, str) else None
    q_val = q if isinstance(q, str) else ""
    prio_val = prioridade if isinstance(prioridade, str) else None
    esp_val = especialidade if isinstance(especialidade, str) else ""
    tipo_val = tipo_fila if isinstance(tipo_fila, str) and tipo_fila.strip() else (tipo_servico if isinstance(tipo_servico, str) else "")
    proc_val = procedimento if isinstance(procedimento, str) else ""
    cod_esp_val = codigo_especialidade if isinstance(codigo_especialidade, str) else ""
    just_val = justificativa if isinstance(justificativa, str) else ""
    dest_val = destino if isinstance(destino, str) else ""
    unid_id_val = unidade_id if isinstance(unidade_id, int) else None
    unid_val = unidade if isinstance(unidade, str) else ""
    de_val = data_de if isinstance(data_de, str) else None
    ate_val = data_ate if isinstance(data_ate, str) else None
    ag_val = agendada_em if isinstance(agendada_em, str) else None
    i_min_val = idade_min if isinstance(idade_min, int) else None
    i_max_val = idade_max if isinstance(idade_max, int) else None
    meus_val = meus if isinstance(meus, bool) else False
    ordem_val = ordenacao if isinstance(ordenacao, str) else "prioridade"
    cols_val = colunas if isinstance(colunas, str) else None
    fila_id_val = fila_id if isinstance(fila_id, int) else (tipo_servico_id if isinstance(tipo_servico_id, int) else None)
    excluir_lab_val = excluir_laboratorio if isinstance(excluir_laboratorio, bool) else False
    apenas_lab_val = apenas_laboratorio if isinstance(apenas_laboratorio, bool) else False

    itens = _filtrar_exames_lista(
        db, ator, st_val, q_val, prio_val, esp_val, tipo_val,
        proc_val, cod_esp_val, dest_val, de_val, ate_val,
        ag_val, meus_val, unid_id_val, unid_val,
        justificativa=just_val,
        idade_min=i_min_val,
        idade_max=i_max_val,
        excluir_laboratorio=excluir_lab_val,
        apenas_laboratorio=apenas_lab_val,
        fila_id=fila_id_val,
    )
    if ids_set:
        itens_filtrados = [it for it in itens if it.id in ids_set]
        itens_presentes = {it.id for it in itens_filtrados}
        faltantes = ids_set - itens_presentes
        if faltantes:
            extras = list(db.exec(select(ExameFila).where(ExameFila.id.in_(faltantes), ExameFila.ativo == True)).all())
            itens_filtrados.extend(extras)
        itens = itens_filtrados

    itens = _ordenar_fila(itens, ordem_val)
    filtrando_especialidade = bool(
        esp_val
        or cod_esp_val
        or proc_val
        or (q_val and any(p in q_val.upper() for p, _, _ in MAPA_ESPECIALIDADES_CANONICAS))
    )
    filtrando_tipo = bool(tipo_val)
    rank_tipo, rank_esp = _calcular_duplo_rank(db, status_filtro=st_val)
    cache: dict = {}
    for e in itens:
        if e.paciente_id not in cache:
            cache[e.paciente_id] = db.get(Paciente, e.paciente_id)
    cpfs = {"".join(c for c in (p.cpf or "") if c.isdigit()) for p in cache.values() if p}
    cnss = {"".join(c for c in (p.cns or "") if c.isdigit()) for p in cache.values() if p}
    cache["pec"] = _pec_documentos({c for c in cpfs if c}, {c for c in cnss if c})
    linhas = []
    for idx_item, e in enumerate(itens):
        pos_t_global, _, _ = rank_tipo.get(e.id, (None, None, ""))
        pos_esp_global, _, _ = rank_esp.get(e.id, (None, None, ""))
        pos_seq = idx_item + 1

        if filtrando_especialidade:
            pos_esp = pos_seq
            pos_tipo = pos_t_global
            pos_leg = pos_esp
        elif filtrando_tipo:
            pos_tipo = pos_seq
            pos_esp = pos_esp_global
            pos_leg = pos_tipo
        else:
            pos_tipo = pos_t_global
            pos_esp = pos_esp_global
            pos_leg = pos_esp
        linhas.append(
            _linha_fila(
                db,
                cache,
                e,
                pos=pos_leg,
                pos_tipo=pos_tipo,
                pos_esp=pos_esp,
            )
        )

    # Filtragem de colunas caso informadas pelo seletor de exportação
    cols = COLS_FILA
    if cols_val:
        mapa_colunas_frontend: dict[str, list[str]] = {
            "codigo_curto": ["codigo_curto"],
            "id_pedido": ["codigo_curto"],
            "posicao": ["posicao"],
            "posicao_tipo": ["posicao_tipo"],
            "posicao_geral": ["posicao_tipo"],
            "posicao_especialidade": ["posicao_especialidade"],
            "prioridade": ["risco"],
            "risco": ["risco"],
            "status": ["status"],
            "data_pedido": ["data_pedido"],
            "exame": ["exame"],
            "especialidade": ["especialidade"],
            "prontuario": ["prontuario"],
            "paciente": ["paciente"],
            "paciente_nome": ["paciente", "cpf", "cns"],
            "cpf": ["cpf"],
            "cns": ["cns"],
            "logradouro": ["logradouro"],
            "numero": ["numero"],
            "bairro": ["bairro"],
            "complemento": ["complemento"],
            "municipio": ["municipio"],
            "cep": ["cep"],
            "telefone": ["telefone"],
            "endereco": ["endereco_completo", "logradouro", "numero", "complemento", "bairro", "municipio", "cep"],
            "endereco_completo": ["endereco_completo"],
            "codigo_procedimento": ["codigo_procedimento"],
            "tipo_fila": ["grupo_fila"],
            "data_agendada": ["data_agendada", "hora"],
            "destino": ["unidade"],
            "observacoes": ["observacoes"],
            "numero_pedido": ["numero_pedido"],
            "justificativa": ["justificativa"],
        }
        chaves_selecionadas = set()
        for c in cols_val.split(","):
            c_trim = c.strip()
            if not c_trim:
                continue
            if c_trim in mapa_colunas_frontend:
                chaves_selecionadas.update(mapa_colunas_frontend[c_trim])
            else:
                chaves_selecionadas.add(c_trim)
        filtradas = [c for c in COLS_FILA if c["chave"] in chaves_selecionadas]
        if filtradas:
            cols = filtradas

    titulo_relatorio = "Fila de espera — procedimentos" if not ids_set else f"Fila de espera — {len(linhas)} paciente(s) selecionado(s)"

    registrar_log_exportacao(
        modulo="tfd_fila",
        titulo=titulo_relatorio,
        usuario_id=ator.id,
        usuario_nome=ator.nome or ator.username,
        total_linhas=len(linhas),
        filtros={
            "status": st_val,
            "q": q_val,
            "prioridade": prio_val,
            "tipo_fila": tipo_val,
            "procedimento": proc_val,
            "codigo_especialidade": cod_esp_val,
            "destino": dest_val,
            "idade_min": i_min_val,
            "idade_max": i_max_val,
            "ids_selecionados": list(ids_set) if ids_set else None,
            "colunas": cols_val,
        },
    )

    return resposta_xlsx(
        titulo_relatorio,
        ator.nome or ator.username,
        cols, linhas, "fila_procedimentos",
    )


@router.get("/agenda/exportar")
def exportar_agenda(
    dia: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$"),
    status_: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_agenda")),
):
    """Agenda do TFD em XLSX: marcados do dia (paciente/CPF, exame, local/hora, status)."""
    from app.services.export_xlsx import resposta_xlsx

    itens = _filtrar_exames_lista(db, ator, status_, "", None, "", "", "", "", "", None, None, dia, False)
    cache: dict = {}
    linhas = [_linha_fila(db, cache, e) for e in itens]
    return resposta_xlsx(
        f"Agenda do TFD — {dia[8:10]}/{dia[5:7]}/{dia[0:4]}",
        ator.nome or ator.username,
        COLS_FILA, linhas, "agenda_tfd",
    )


def _itens_procedimentos_realizados_dia(
    db: Session,
    ator: User,
    dia: str,
    incluir_recepcionados: bool,
) -> list[ExameFila]:
    """Atendimentos realizados (e opcionalmente recepcionados) no dia informado."""
    status_list = ("recepcionado", "realizado") if incluir_recepcionados else ("realizado",)
    vistos: set[int] = set()
    itens: list[ExameFila] = []
    for status_item in status_list:
        encontrados = _filtrar_exames_lista(
            db,
            ator,
            status_item,
            "",
            None,
            "",
            "",
            "",
            "",
            "",
            None,
            None,
            dia,
            False,
        )
        for item in encontrados:
            if item.id not in vistos:
                vistos.add(int(item.id))
                itens.append(item)
    return itens


@router.get("/agenda/procedimentos-realizados", response_model=ProcedimentosRealizadosDiaOut)
def procedimentos_realizados_dia(
    dia: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$"),
    incluir_recepcionados: bool = Query(default=True),
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_agenda")),
):
    """Resumo dos procedimentos realizados no dia, por procedimento.

    Informa pessoas atendidas e total de procedimentos. Procedimentos de ambos
    os lados (ex.: raio X de ambos os braços) contam como 2 procedimentos.
    """
    from app.services.relatorio_procedimentos_dia import agrupar_procedimentos_realizados

    itens = _itens_procedimentos_realizados_dia(db, ator, dia, incluir_recepcionados)
    resumo = agrupar_procedimentos_realizados(itens)
    return ProcedimentosRealizadosDiaOut(
        dia=dia,
        incluir_recepcionados=incluir_recepcionados,
        total_pessoas=resumo["total_pessoas"],
        total_procedimentos=resumo["total_procedimentos"],
        total_atendimentos=resumo["total_atendimentos"],
        procedimentos=[ProcedimentoRealizadoResumoOut(**p) for p in resumo["procedimentos"]],
    )


@router.get("/agenda/procedimentos-realizados/exportar")
def exportar_procedimentos_realizados_dia(
    dia: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$"),
    incluir_recepcionados: bool = Query(default=True),
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_agenda")),
):
    """Exporta em XLSX o resumo diário de procedimentos para envio ao prestador."""
    from app.services.export_xlsx import resposta_xlsx
    from app.services.relatorio_procedimentos_dia import agrupar_procedimentos_realizados

    itens = _itens_procedimentos_realizados_dia(db, ator, dia, incluir_recepcionados)
    resumo = agrupar_procedimentos_realizados(itens)
    linhas = [
        {
            "procedimento": p["procedimento"],
            "codigo": p["codigo"],
            "pessoas": p["pessoas"],
            "total_procedimentos": p["total_procedimentos"],
            "observacoes": p["observacoes"],
        }
        for p in resumo["procedimentos"]
    ]
    linhas.append(
        {
            "procedimento": "TOTAL GERAL",
            "codigo": "",
            "pessoas": resumo["total_pessoas"],
            "total_procedimentos": resumo["total_procedimentos"],
            "observacoes": f"{resumo['total_atendimentos']} atendimento(s) no dia",
        }
    )
    colunas = [
        {"chave": "procedimento", "rotulo": "Procedimento", "largura": 48},
        {"chave": "codigo", "rotulo": "Código", "largura": 18},
        {
            "chave": "pessoas",
            "rotulo": "Pessoas Atendidas",
            "largura": 18,
            "formato": "inteiro",
        },
        {
            "chave": "total_procedimentos",
            "rotulo": "Total de Procedimentos",
            "largura": 22,
            "formato": "inteiro",
        },
        {"chave": "observacoes", "rotulo": "Observações", "largura": 32},
    ]
    data_fmt = f"{dia[8:10]}/{dia[5:7]}/{dia[0:4]}"
    rotulo = "realizados e recepcionados" if incluir_recepcionados else "realizados"
    return resposta_xlsx(
        f"Procedimentos {rotulo} — {data_fmt}",
        ator.nome or ator.username,
        colunas,
        linhas,
        f"procedimentos_realizados_{dia}",
        user_id=ator.id,
        filtros={"dia": dia, "incluir_recepcionados": incluir_recepcionados},
    )


# ---------- Opções p/ filtros avançados (com contagem) ----------
@router.get("/exames/filtros-opcoes", response_model=FiltrosOpcoesOut)
@router.get("/procedimentos/filtros-opcoes", response_model=FiltrosOpcoesOut)
@router.get("/fila/filtros-opcoes", response_model=FiltrosOpcoesOut)
def filtros_opcoes(
    status_: str | None = Query(default="aguardando", alias="status"),
    tipo_fila: str | None = Query(default=None),
    cbo: str | None = Query(default=None),
    db: Session = Depends(get_db),
    ator: User = Depends(need_any_perm("tfd_exames", "tfd_fila_lancamento", "tfd_medico")),
):
    """Agrega Tipo de Fila / Procedimento / Especialidade-CBO com totais.

    Quando `cbo` é informado, restringe as especialidades e procedimentos às
    opções correspondentes e autorizadas para aquele CBO específico.
    """
    from sqlalchemy import func as sa_func
    from app.models.lab_exames import SigtapCbo
    from app.services.cbo_normalizacao import especialidade_pertence_ao_cbo, limpar_codigo_cbo

    p_status = status_ if (isinstance(status_, str) or status_ is None) else "aguardando"
    cbo_alvo = limpar_codigo_cbo(cbo) if isinstance(cbo, str) else ""
    tf_filtro = (tipo_fila or "").strip() if isinstance(tipo_fila, str) else ""
    chave_cache = (p_status, tf_filtro, cbo_alvo)
    em_cache = _opcoes_cache_obter(db, chave_cache)
    if em_cache is not None:
        return em_cache

    base_f = [ExameFila.ativo == True]  # noqa: E712
    if p_status:
        base_f.append(ExameFila.status == p_status)

    # Se tipo_fila for informado, especialidades e procedimentos são filtrados por ele
    base_procs_esps = list(base_f)
    if tf_filtro:
        base_procs_esps.append(ExameFila.tipo_fila == tf_filtro)

    procs_autorizados_cbo: set[str] = set()
    if cbo_alvo:
        procs_autorizados_cbo = {
            c.procedimento_codigo
            for c in db.exec(select(SigtapCbo).where(SigtapCbo.cbo == cbo_alvo)).all()
            if c.procedimento_codigo
        }

    # Tipos
    tipos: list[OpcaoFiltro] = []
    rows = db.exec(
        select(ExameFila.tipo_fila, sa_func.count(ExameFila.id))
        .where(*base_f, ExameFila.tipo_fila != "")
        .group_by(ExameFila.tipo_fila)
        .order_by(sa_func.count(ExameFila.id).desc())
        .limit(100)
    ).all()
    # Um tipo desativado no catálogo some das listas de seleção (fila, painel
    # médico, indicadores e dashboard). Pedidos antigos continuam na listagem e
    # no histórico; só a opção de escolher/filtrar deixa de aparecer. Nomes que
    # não existem no catálogo (filas legadas) continuam disponíveis.
    status_catalogo_tipos: dict[str, bool] = {}
    for nome_tf, ativo_tf in db.exec(select(TipoFila.nome, TipoFila.ativo)).all():
        status_catalogo_tipos[normalizar_busca(nome_tf)] = bool(ativo_tf)
    for nome, n in rows:
        if status_catalogo_tipos.get(normalizar_busca(nome)) is False:
            continue
        tipos.append(OpcaoFiltro(value=nome, label=f"{nome} ({n})", total=n or 0))

    # Especialidades CBO e lista distinta de CBOs (filtrados por tipo_fila e opcionalmente por cbo)
    esps_map: dict[str, dict] = {}
    cbos_map: dict[str, dict] = {}
    procs_counts: dict[tuple[str, str], list] = {}
    todos_itens = db.exec(select(ExameFila).where(*base_procs_esps)).all()
    for e in todos_itens:
        chave, rot = _identificar_grupo_especialidade(e)
        cbo_item = chave.split(":", 1)[1] if chave.startswith("CBO:") else limpar_codigo_cbo(e.codigo_especialidade)
        if cbo_item:
            if cbo_item not in cbos_map:
                cbos_map[cbo_item] = {"val": cbo_item, "rot": rot or CBO_PARA_NOME_CANONICO.get(cbo_item, f"CBO {cbo_item}"), "total": 0}
            cbos_map[cbo_item]["total"] += 1

        # Se filtro de CBO ativo, restringe especialidades e procedimentos ao CBO selecionado
        if cbo_alvo:
            bate_esp_cbo = (cbo_item == cbo_alvo) or especialidade_pertence_ao_cbo(rot, cbo_item, cbo_alvo)
            bate_proc_cbo = bool(e.codigo_procedimento and e.codigo_procedimento in procs_autorizados_cbo)
            if not (bate_esp_cbo or bate_proc_cbo):
                continue

        if chave.startswith("CBO:"):
            cbo_k = chave.split(":", 1)[1]
            if cbo_k not in esps_map:
                esps_map[cbo_k] = {"val": cbo_k, "rot": rot, "total": 0}
            esps_map[cbo_k]["total"] += 1
        elif chave.startswith("ESP:") and rot.strip().upper() not in TERMOS_FILA_GENERICOS:
            if rot not in esps_map:
                esps_map[rot] = {"val": rot, "rot": rot, "total": 0}
            esps_map[rot]["total"] += 1

        # Agrupa pelo nome limpo (sem prefixo(s) de código): linhas legadas
        # com o código repetido no texto ("0209010029 · 0209010029 - ...")
        # são o mesmo procedimento da forma canônica ("0209010029 - ...").
        nome_proc_limpo = _nome_limpo_exame(e.exame, e.codigo_procedimento) or (e.exame or "").strip()
        k_proc = (e.codigo_procedimento or "", _remover_acentos(nome_proc_limpo).upper())
        if k_proc not in procs_counts:
            procs_counts[k_proc] = [nome_proc_limpo, 0]
        procs_counts[k_proc][1] += 1

    # Procedimentos filtrados
    procs: list[OpcaoFiltro] = []
    for (cod, _chave_nome), (nome_curto, n) in sorted(
        procs_counts.items(), key=lambda x: x[1][1], reverse=True
    )[:500]:
        value = nome_curto or (cod or "")
        label = f"{nome_curto} ({n})" if nome_curto else f"{cod} ({n})"
        if value:
            procs.append(OpcaoFiltro(value=value, label=label, total=n or 0))

    esps: list[OpcaoFiltro] = [
        OpcaoFiltro(
            value=d["val"],
            label=f"{d['rot']} - CBO {d['val']} ({d['total']})" if d["val"].isdigit() else f"{d['rot']} ({d['total']})",
            total=d["total"],
        )
        for d in sorted(esps_map.values(), key=lambda x: x["total"], reverse=True)[:100]
    ]
    cbos_list: list[OpcaoFiltro] = [
        OpcaoFiltro(
            value=d["val"],
            label=f"{d['val']} · {d['rot']} ({d['total']})",
            total=d["total"],
        )
        for d in sorted(cbos_map.values(), key=lambda x: x["total"], reverse=True)[:100]
    ]
    opcoes = FiltrosOpcoesOut(tipos=tipos, procedimentos=procs, especialidades=esps, cbos=cbos_list)
    _opcoes_cache_guardar(db, chave_cache, opcoes)
    return opcoes


def _garantir_token(obj: ExameFila) -> str:
    import secrets

    if not obj.public_token:
        obj.public_token = secrets.token_urlsafe(24)
    return obj.public_token


def eh_tfd_central(ator: User) -> bool:
    """Verifica se o usuário possui perfil central/gestão de fila do TFD.

    Operadores centrais (ou superusuários) podem escolher qualquer unidade e usar datas
    livres (respeitando `permite_retroativo`). Ter `unidade_saude_id` preenchido no cadastro
    como unidade de lotação não bloqueia operadores que possuem acesso à Fila/TFD (`tfd`,
    `tfd_exames`, `tfd_resumo`, `tfd_agenda`); apenas perfis exclusivos de lançamento PSF
    (`tfd_fila_lancamento` sem `tfd_exames`/`tfd_medico`, ou sem telas de gestão TFD)
    ficam restritos à própria unidade e ao dia atual.
    """
    if ator.is_superuser:
        return True
    from app.services.permissoes import tem_tela
    if tem_tela(ator, "tfd_fila_lancamento") and not tem_tela(ator, "tfd_exames") and not tem_tela(ator, "tfd_medico"):
        return False
    if (
        tem_tela(ator, "tfd")
        or tem_tela(ator, "tfd_exames")
        or tem_tela(ator, "tfd_resumo")
        or tem_tela(ator, "tfd_agenda")
        or tem_tela(ator, "tfd_medico")
    ):
        return True
    return False


@router.get("/exames/verificar-duplicidade", response_model=VerificarDuplicidadeTfdOut)
def verificar_duplicidade_exame(
    paciente_id: int = Query(...),
    codigo_procedimento: str | None = Query(default=None),
    procedimento_nome: str | None = Query(default=None),
    codigo_especialidade: str | None = Query(default=None),
    especialidade_nome: str | None = Query(default=None),
    tipo_fila: str | None = Query(default=None),
    db: Session = Depends(get_db),
    ator: User = Depends(need_any_perm("tfd_exames", "tfd_fila_lancamento", "tfd_medico", "tfd_agenda", "tfd", "usuarios")),
):
    """Verifica em tempo real se já existe um pedido ativo/pendente para o mesmo paciente com o mesmo procedimento ou especialidade."""
    _ = ator
    cod_proc = (codigo_procedimento or "").strip()
    proc_nome = (procedimento_nome or "").strip()
    cbo = (codigo_especialidade or "").strip()
    esp_nome = (especialidade_nome or "").strip()
    tf = (tipo_fila or "").strip().upper()

    if not cod_proc and not proc_nome and not cbo and not esp_nome:
        return {"duplicado": False, "pedido": None}

    stmt = (
        select(ExameFila)
        .where(
            ExameFila.paciente_id == paciente_id,
            ExameFila.ativo == True,
            ExameFila.status.in_(["aguardando", "agendado", "recepcionado"])
        )
        .order_by(desc(ExameFila.data_pedido), desc(ExameFila.id))
    )
    pedidos_ativos = list(db.exec(stmt).all())
    if not pedidos_ativos:
        return {"duplicado": False, "pedido": None}

    def _norm(s: str) -> str:
        import unicodedata
        s = unicodedata.normalize("NFKD", s or "").encode("ASCII", "ignore").decode("utf-8")
        return s.strip().lower()

    norm_proc = _norm(proc_nome)
    norm_esp = _norm(esp_nome)

    is_consulta = "CONSULTA" in tf or "CONSULTA" in norm_proc or cod_proc == "0301010072"

    pedido_duplicado = None
    for p in pedidos_ativos:
        p_cod_proc = (p.codigo_procedimento or "").strip()
        p_cbo = (p.codigo_especialidade or "").strip()
        p_exame = _norm(p.exame)
        p_esp = _norm(p.especialidade)
        p_nome_esp = _norm(p.nome_especialidade)
        p_is_consulta = "CONSULTA" in (p.tipo_fila or "").upper() or "CONSULTA" in p_exame or p_cod_proc == "0301010072"

        match = False
        # Caso 1: Ambos são consultas especializadas (ou mesmo CBO / especialidade)
        if is_consulta and p_is_consulta:
            if cbo and p_cbo and cbo == p_cbo:
                match = True
            elif norm_esp and (norm_esp == p_esp or norm_esp == p_nome_esp or (norm_esp in p_esp and len(norm_esp) > 4)):
                match = True
            elif cbo and not p_cbo and norm_esp and (norm_esp == p_esp or norm_esp == p_nome_esp):
                match = True
        # Caso 2: Procedimento específico (exames, cirurgias, etc.)
        else:
            if cod_proc and p_cod_proc and cod_proc == p_cod_proc:
                match = True
            elif norm_proc and (norm_proc == p_exame or (norm_proc in p_exame and len(norm_proc) > 5) or (p_exame in norm_proc and len(p_exame) > 5)):
                if cod_proc and p_cod_proc and cod_proc != p_cod_proc:
                    pass
                else:
                    match = True
            elif not cod_proc and not norm_proc and cbo and p_cbo and cbo == p_cbo:
                match = True

        if match:
            pedido_duplicado = p
            break

    if not pedido_duplicado:
        return {"duplicado": False, "pedido": None}

    p = pedido_duplicado
    codigo_curto_final = p.numero_pedido or p.codigo_curto or f"EX-{str(p.id).zfill(6)}"

    rotulo_status = "Aguardando na Fila"
    if p.status == "agendado":
        dt_str = p.data_agendada.strftime("%d/%m/%Y") if p.data_agendada else ""
        hr_str = f" às {p.hora_agendada}" if p.hora_agendada else ""
        rotulo_status = f"Agendado p/ {dt_str}{hr_str}".strip()
    elif p.status == "recepcionado":
        rotulo_status = "Recepcionado na Unidade"

    return {
        "duplicado": True,
        "pedido": {
            "id": p.id,
            "codigo_curto": codigo_curto_final,
            "numero_pedido": codigo_curto_final,
            "data_pedido": p.data_pedido.strftime("%d/%m/%Y") if p.data_pedido else "",
            "exame": p.exame or "",
            "codigo_procedimento": p.codigo_procedimento or "",
            "especialidade": p.especialidade or "",
            "codigo_especialidade": p.codigo_especialidade or "",
            "nome_especialidade": p.nome_especialidade or "",
            "tipo_fila": p.tipo_fila or "",
            "status": p.status,
            "status_rotulo": rotulo_status,
            "prioridade": p.prioridade or "rotina",
            "profissional": p.medico_nome or "Não especificado",
            "unidade": p.unidade_nome or "Não especificada",
            "data_agendada": p.data_agendada.strftime("%d/%m/%Y") if p.data_agendada else None,
            "hora_agendada": p.hora_agendada or None,
            "destino": p.destino or None,
            "link_visualizacao": f"/fila-exames?status=todos&id={p.id}&q={codigo_curto_final}",
        }
    }


@router.post("/exames", response_model=ExameOut, status_code=201)
def criar_exame(data: ExameIn, db: Session = Depends(get_db), ator: User = Depends(need_any_perm("tfd_exames", "tfd_fila_lancamento", acoes=("criar",)))):
    pac_exame = db.get(Paciente, data.paciente_id)
    if not pac_exame:
        raise HTTPException(404, "Paciente não encontrado")
    from app.services.permissoes import validar_paciente_para_lancamento

    validar_paciente_para_lancamento(pac_exame)
    exige_sem_retroativo(ator, data.data_pedido, True)
    exige_sem_retroativo(ator, data.data_agendada, data.data_agendada is not None)
    from app.services.users import validar_acesso_tipo_fila_tfd

    validar_acesso_tipo_fila_tfd(
        db,
        ator,
        fila_id=getattr(data, "fila_id", None),
        tipo_fila_nome=getattr(data, "tipo_fila", None),
    )
    payload = data.model_dump()
    if not str(payload.get("nome_especialidade") or "").strip():
        payload["nome_especialidade"] = str(payload.get("especialidade") or "")[:120]

    # Regra 2: Restrições de Lançamento por Perfil (PSF vs. TFD)
    from app.services.users import validar_trava_psf_usuario
    uid_travado, mid_travado, mnome_travado = validar_trava_psf_usuario(
        db,
        ator,
        payload.get("unidade_saude_id"),
        payload.get("medico_id"),
        payload.get("medico_nome"),
    )
    if uid_travado is not None:
        payload["unidade_saude_id"] = uid_travado
    if mid_travado is not None:
        payload["medico_id"] = mid_travado
    if mnome_travado:
        payload["medico_nome"] = mnome_travado

    is_central = eh_tfd_central(ator)
    hoje = date.today()

    if not is_central:
        # Usuário PSF: data de pedido deve ser estritamente o dia atual
        if data.data_pedido != hoje:
            raise HTTPException(403, "Usuários do PSF só podem lançar solicitações para o dia atual.")

        # Usuário PSF: unidade solicitante deve ser estritamente a sua própria unidade
        if ator.unidade_saude_id:
            if payload.get("unidade_saude_id") and payload.get("unidade_saude_id") != ator.unidade_saude_id:
                raise HTTPException(403, "Usuários do PSF só podem lançar pedidos vinculados à sua própria unidade.")
            payload["unidade_saude_id"] = ator.unidade_saude_id

        # Usuário PSF: não pode agendar diretamente (furar a fila)
        if payload.get("data_agendada") or (payload.get("status") or "").lower() == "agendado":
            raise HTTPException(403, "Apenas a Central de Regulação/TFD pode realizar agendamento direto. Usuários do PSF lançam pedidos para a fila de espera.")

    # Perfil de Lançamento Restrito: apenas adiciona à fila, sem marcar urgente e sem agendar direto
    from app.services.permissoes import tem_acao, tem_tela
    if not ator.is_superuser and tem_tela(ator, "tfd_fila_lancamento") and not tem_tela(ator, "tfd_exames") and not tem_tela(ator, "tfd_medico"):
        if (payload.get("prioridade") or "").lower() == "urgente":
            raise HTTPException(403, "Perfil de lançamento restrito não pode definir prioridade urgente.")
        if payload.get("data_agendada"):
            raise HTTPException(403, "Perfil de lançamento restrito não pode realizar agendamento direto.")

    # Agendamento direto exige permissão RBAC de agenda TFD
    if payload.get("data_agendada") or (payload.get("status") or "").lower() == "agendado":
        if not ator.is_superuser and not (tem_tela(ator, "tfd_agenda") and tem_acao(ator, "tfd_agenda", "criar")):
            raise HTTPException(403, "Sem permissão de Agenda TFD (tfd_agenda:criar) para realizar agendamento direto.")

    # Snapshot de unidade de saúde de origem (se informada ou vinculada)
    if payload.get("unidade_saude_id") and not payload.get("data_agendada"):
        uni_origem = db.get(UnidadeSaude, payload["unidade_saude_id"])
        if uni_origem:
            payload["unidade_nome"] = uni_origem.nome or ""
            payload["unidade_cnes"] = uni_origem.cnes or ""
            payload["unidade_endereco"] = uni_origem.endereco or ""
            payload["unidade_numero"] = getattr(uni_origem, "numero", "") or ""
            payload["unidade_bairro"] = uni_origem.bairro or ""
            payload["unidade_municipio"] = getattr(uni_origem, "municipio", "") or ""
            payload["unidade_cep"] = getattr(uni_origem, "cep", "") or ""

    # Snapshot de médico requisitante (se informado)
    if payload.get("medico_id") and not payload.get("data_agendada"):
        med_origem = db.get(Medico, payload["medico_id"])
        if med_origem:
            payload["medico_nome"] = med_origem.nome or ""
            payload["medico_cpf"] = med_origem.cpf or ""
            payload["medico_cbo_codigo"] = getattr(med_origem, "cbo_codigo", "") or ""
            payload["medico_cbo_descricao"] = getattr(med_origem, "cbo_descricao", "") or ""
    elif (payload.get("medico_nome") or "").strip() and not payload.get("data_agendada"):
        payload["medico_nome"] = str(payload["medico_nome"]).strip()[:150]

    # Identificador único do pedido: gera UMA vez e replica em numero_pedido
    # (canônico) e codigo_curto (legado). Payloads antigos com apenas um dos
    # campos são reaproveitados, sem criar um segundo número.
    numero_pedido_unico = garantir_numero_pedido(
        payload.get("numero_pedido"),
        payload.get("codigo_curto"),
        db=db,
        gerar=True,
    )
    payload["numero_pedido"] = numero_pedido_unico
    payload["codigo_curto"] = numero_pedido_unico

    if not str(payload.get("tipo_fila") or "").strip():
        payload["tipo_fila"] = "ELETIVO"
    if payload.get("data_agendada"):
        # Marcação já na criação: médico executante (ID ou nome livre) + unidade obrigatórios.
        nome_med_livre = str(payload.get("medico_nome") or "").strip()
        if (not payload.get("medico_id") and not nome_med_livre) or not payload.get("unidade_saude_id"):
            raise HTTPException(400, "Agendamento exige médico e unidade de atendimento.")
        if payload.get("medico_id"):
            med, uni = resolver_medico_unidade(db, payload.get("medico_id"), payload.get("unidade_saude_id"))
            payload["medico_nome"] = med.nome or ""
            payload["medico_cpf"] = med.cpf or ""
            payload["medico_cbo_codigo"] = getattr(med, "cbo_codigo", "") or ""
            payload["medico_cbo_descricao"] = getattr(med, "cbo_descricao", "") or ""
        else:
            uni = db.get(UnidadeSaude, payload.get("unidade_saude_id"))
            if not uni:
                raise HTTPException(404, "Unidade de atendimento não encontrada")
            payload["medico_id"] = None
            payload["medico_nome"] = nome_med_livre[:150]
            payload["medico_cpf"] = ""
            payload["medico_cbo_codigo"] = ""
            payload["medico_cbo_descricao"] = ""
        payload["unidade_nome"] = uni.nome or ""
        payload["unidade_cnes"] = uni.cnes or ""
        payload["unidade_endereco"] = uni.endereco or ""
        payload["unidade_numero"] = getattr(uni, "numero", "") or ""
        payload["unidade_bairro"] = uni.bairro or ""
        payload["unidade_municipio"] = getattr(uni, "municipio", "") or ""
        payload["unidade_cep"] = getattr(uni, "cep", "") or ""
    if not payload.get("criado_por"):
        payload["criado_por"] = (ator.nome or ator.username or "")[:120]

    # Trava por categoria profissional: enfermagem não lança ultrassom obstétrico/morfológico.
    from app.services.restricoes_profissionais import validar_lancamento_tfd_por_cbo

    validar_lancamento_tfd_por_cbo(
        db,
        ator,
        exame=payload.get("exame"),
        codigo_procedimento=payload.get("codigo_procedimento"),
        tipo_fila=payload.get("tipo_fila"),
        fila_id=payload.get("fila_id"),
        medico_id=payload.get("medico_id"),
    )
    from app.services.marcacao_direta_service import validar_codigo_exame_autorizado_fila_tfd

    validar_codigo_exame_autorizado_fila_tfd(
        db,
        codigo_procedimento=payload.get("codigo_procedimento"),
        tipo_fila_nome=payload.get("tipo_fila"),
        fila_id=payload.get("fila_id"),
    )

    _fid_res, _tf_canon = _resolver_fila_id(db, payload.get("fila_id"), payload.get("tipo_fila"))
    payload["fila_id"] = _fid_res
    if _tf_canon:
        payload["tipo_fila"] = _tf_canon[:80]
    payload["exame"] = _exame_sem_prefixo_duplicado(payload.get("exame"), payload.get("codigo_procedimento"))

    obj = ExameFila(**payload)
    if obj.data_agendada and obj.status in ("aguardando",):
        obj.status = "agendado"
    _garantir_token(obj)
    aplicar_numero_pedido(obj, db=db, gerar=True)
    db.add(obj)
    db.commit()
    db.refresh(obj)

    # Disparo automático via WhatsApp (Entrada na Fila / Agendamento)
    try:
        from app.services.whatsapp import notificar_paciente_evento
        evento_whats = "agendamento" if obj.data_agendada else "entrada_fila"
        notificar_paciente_evento(db, evento_whats, obj)
    except Exception:
        pass

    return _com_posicao(db, [obj])[0]


@router.post("/exames/lote", response_model=ExameLoteCriarOut, status_code=201)
def criar_exames_lote(
    data: ExameLoteCriarIn,
    db: Session = Depends(get_db),
    ator: User = Depends(need_any_perm("tfd_exames", "tfd_fila_lancamento", acoes=("criar",))),
):
    """Cria múltiplas solicitações/exames na fila de espera em uma única operação atômica,

    com suporte a agendamento automático em lote, snapshots clínicos e notificações.
    """
    if not data.itens:
        raise HTTPException(400, "Nenhum paciente informado no lote.")

    from app.services.permissoes import validar_paciente_para_lancamento

    for _item in data.itens:
        _pac_lote = db.get(Paciente, _item.paciente_id)
        if not _pac_lote:
            raise HTTPException(404, "Paciente não encontrado")
        validar_paciente_para_lancamento(_pac_lote)

    from app.services.users import validar_acesso_tipo_fila_tfd

    for item in data.itens:
        validar_acesso_tipo_fila_tfd(
            db,
            ator,
            fila_id=getattr(item, "fila_id", None) or getattr(data, "fila_id", None),
            tipo_fila_nome=getattr(item, "tipo_fila", None) or getattr(data, "tipo_fila", None),
        )
    exige_sem_retroativo(ator, data.data_pedido, data.data_pedido is not None)
    for item in data.itens:
        if getattr(item, "data_pedido", None) is not None:
            exige_sem_retroativo(ator, item.data_pedido, True)
        if getattr(item, "data_agendada", None) is not None:
            exige_sem_retroativo(ator, item.data_agendada, True)
    is_central = eh_tfd_central(ator)
    hoje = date.today()

    # Validações de perfil para o lote
    if not is_central:
        if data.agendamento_direto:
            raise HTTPException(403, "Apenas a Central de Regulação/TFD pode realizar agendamento direto em lote.")
        if data.data_pedido and data.data_pedido != hoje:
            raise HTTPException(403, "Usuários do PSF só podem lançar solicitações para o dia atual.")
        if ator.unidade_saude_id and data.unidade_saude_id and data.unidade_saude_id != ator.unidade_saude_id:
            raise HTTPException(403, "Usuários do PSF só podem lançar pedidos vinculados à sua própria unidade.")

    from app.services.permissoes import tem_acao, tem_tela
    if not ator.is_superuser and tem_tela(ator, "tfd_fila_lancamento") and not tem_tela(ator, "tfd_exames") and not tem_tela(ator, "tfd_medico"):
        if (data.prioridade or "").lower() == "urgente":
            raise HTTPException(403, "Perfil de lançamento restrito não pode definir prioridade urgente.")
        if data.agendamento_direto:
            raise HTTPException(403, "Perfil de lançamento restrito não pode realizar agendamento direto.")

    if data.agendamento_direto or any(i.data_agendada for i in data.itens):
        if not ator.is_superuser and not (tem_tela(ator, "tfd_agenda") and tem_acao(ator, "tfd_agenda", "criar")):
            raise HTTPException(403, "Sem permissão de Agenda TFD (tfd_agenda:criar) para realizar agendamento direto em lote.")

    if data.agendamento_direto:
        if not data.data_agendada:
            raise HTTPException(400, "Data agendada é obrigatória para agendamento direto em lote.")
        exige_sem_retroativo(ator, data.data_agendada, True)
        if not data.medico_id or not data.unidade_saude_id:
            raise HTTPException(400, "Agendamento direto exige médico e unidade de atendimento.")

    from app.services.users import validar_trava_psf_usuario
    uid_padrao_travado, mid_padrao_travado, _ = validar_trava_psf_usuario(
        db,
        ator,
        data.unidade_saude_id,
        data.medico_id,
    )

    # Resolver médico e unidade padrão do lote
    med_padrao = db.get(Medico, mid_padrao_travado) if mid_padrao_travado else None
    uni_padrao = db.get(UnidadeSaude, uid_padrao_travado) if uid_padrao_travado else None

    if not is_central and ator.unidade_saude_id and not uni_padrao:
        uni_padrao = db.get(UnidadeSaude, ator.unidade_saude_id)

    criados: list[ExameFila] = []
    total_agendados = 0
    total_na_fila = 0

    from app.services.whatsapp import notificar_paciente_evento

    for idx, item in enumerate(data.itens):
        pac = db.get(Paciente, item.paciente_id)
        if not pac:
            raise HTTPException(404, f"Paciente #{item.paciente_id} não encontrado.")

        # Justificativa: item específico ou padrão do lote
        just = (item.justificativa or "").strip() or (data.justificativa_padrao or "").strip()
        if len(just) < 12:
            raise HTTPException(
                400,
                f"Justificativa clínica obrigatória (mínimo 12 caracteres) para o paciente {pac.nome} (item {idx + 1}).",
            )

        tipo_fila_item = item.tipo_fila or data.tipo_fila or "ELETIVO"
        exame_nome = item.exame or data.exame
        cod_proc = item.codigo_procedimento if item.codigo_procedimento is not None else data.codigo_procedimento
        esp_nome = item.especialidade if item.especialidade is not None else data.especialidade
        esp_cod = item.codigo_especialidade if item.codigo_especialidade is not None else data.codigo_especialidade
        prio_item = item.prioridade or data.prioridade or "rotina"
        cid_cod = item.cid_codigo if item.cid_codigo is not None else data.cid_codigo_padrao
        cid_desc = item.cid_descricao if item.cid_descricao is not None else data.cid_descricao_padrao
        obs_item = item.observacoes if item.observacoes is not None else data.observacoes_padrao

        uid_item_travado, mid_item_travado, _ = validar_trava_psf_usuario(
            db,
            ator,
            item.unidade_saude_id or (uni_padrao.id if uni_padrao else None),
            item.medico_id or (med_padrao.id if med_padrao else None),
        )
        uni_item = db.get(UnidadeSaude, uid_item_travado) if uid_item_travado else uni_padrao
        med_item = db.get(Medico, mid_item_travado) if mid_item_travado else med_padrao

        data_ped = item.data_pedido or data.data_pedido or hoje
        if not is_central:
            data_ped = hoje

        # Identificador único do pedido no lote: reaproveita número informado
        # (inclusive payloads antigos) ou gera UMA vez, replicando nos dois campos.
        num_pedido = garantir_numero_pedido(item.numero_pedido, None, db=db, gerar=True)

        _fid_item_raw = getattr(item, "fila_id", None) or getattr(data, "fila_id", None)
        _fid_item, _tf_item_canon = _resolver_fila_id(db, _fid_item_raw, tipo_fila_item)
        payload_obj = {
            "paciente_id": pac.id,
            "paciente_nome": pac.nome,
            "tipo_fila": (_tf_item_canon or tipo_fila_item)[:80],
            "fila_id": _fid_item,
            "exame": _exame_sem_prefixo_duplicado(exame_nome, cod_proc),
            "codigo_procedimento": cod_proc or "",
            "especialidade": esp_nome or "",
            "nome_especialidade": esp_nome or "",
            "codigo_especialidade": esp_cod or "",
            "prioridade": prio_item,
            "justificativa": just,
            "cid_codigo": cid_cod or "",
            "cid_descricao": cid_desc or "",
            "observacoes": obs_item or "",
            "data_pedido": data_ped,
            "numero_pedido": num_pedido,
            "codigo_curto": num_pedido,
            "criado_por": (ator.nome or ator.username or "")[:120],
        }

        if uni_item:
            payload_obj["unidade_saude_id"] = uni_item.id
            payload_obj["unidade_nome"] = uni_item.nome or ""
            payload_obj["unidade_cnes"] = uni_item.cnes or ""
            payload_obj["unidade_endereco"] = uni_item.endereco or ""
            payload_obj["unidade_numero"] = getattr(uni_item, "numero", "") or ""
            payload_obj["unidade_bairro"] = uni_item.bairro or ""
            payload_obj["unidade_municipio"] = getattr(uni_item, "municipio", "") or ""
            payload_obj["unidade_cep"] = getattr(uni_item, "cep", "") or ""

        if med_item:
            payload_obj["medico_id"] = med_item.id
            payload_obj["medico_nome"] = med_item.nome or ""
            payload_obj["medico_cpf"] = med_item.cpf or ""
            payload_obj["medico_cbo_codigo"] = getattr(med_item, "cbo_codigo", "") or ""
            payload_obj["medico_cbo_descricao"] = getattr(med_item, "cbo_descricao", "") or ""

        agendar_este = data.agendamento_direto or bool(item.data_agendada)
        if agendar_este and is_central:
            d_agendada = item.data_agendada or data.data_agendada
            h_agendada = item.hora_agendada or data.hora_agendada or "08:00"
            payload_obj["data_agendada"] = d_agendada
            payload_obj["hora_agendada"] = h_agendada
            payload_obj["status"] = "agendado"
            total_agendados += 1
        else:
            payload_obj["status"] = "aguardando"
            total_na_fila += 1

        if not payload_obj.get("criado_por"):
            payload_obj["criado_por"] = (ator.nome or ator.username or "")[:120]

        # Trava por categoria profissional no lançamento em lote.
        from app.services.restricoes_profissionais import validar_lancamento_tfd_por_cbo

        validar_lancamento_tfd_por_cbo(
            db,
            ator,
            exame=exame_nome,
            codigo_procedimento=cod_proc,
            tipo_fila=payload_obj.get("tipo_fila") or tipo_fila_item,
            fila_id=payload_obj.get("fila_id"),
            medico_id=payload_obj.get("medico_id"),
        )
        from app.services.marcacao_direta_service import validar_codigo_exame_autorizado_fila_tfd

        validar_codigo_exame_autorizado_fila_tfd(
            db,
            codigo_procedimento=cod_proc,
            tipo_fila_nome=tipo_fila_item,
            fila_id=payload_obj.get("fila_id"),
        )

        obj = ExameFila(**payload_obj)
        _garantir_token(obj)
        aplicar_numero_pedido(obj, db=db, gerar=True)

        db.add(obj)
        criados.append(obj)

    db.commit()

    # Disparo de notificações WhatsApp em background seguro
    for obj in criados:
        db.refresh(obj)
        try:
            evento_whats = "agendamento" if obj.data_agendada else "entrada_fila"
            notificar_paciente_evento(db, evento_whats, obj)
        except Exception:
            pass

    itens_out = _com_posicao(db, criados)
    return ExameLoteCriarOut(
        total_criados=len(criados),
        agendados=total_agendados,
        na_fila=total_na_fila,
        itens=itens_out,
    )


def _exigir_perm_editar_exame_tfd(ator: User) -> None:
    if bool(getattr(ator, "is_superuser", False)):
        return
    if tem_tela(ator, "tfd_exames") and tem_acao(ator, "tfd_exames", "editar"):
        return
    if bool(getattr(ator, "gerenciar_lancamentos_terceiros", False)) and (
        tem_tela(ator, "tfd_exames") or tem_tela(ator, "tfd_fila_lancamento")
    ):
        return
    raise HTTPException(403, "Sem permissão para editar exames na fila.")


@router.put("/exames/lote", response_model=ExameLoteOut)
def atualizar_exames_lote(
    data: ExameLoteIn, db: Session = Depends(get_db), ator: User = Depends(get_current_user)
):
    """Atualiza vários pedidos de uma vez — só campos enviados são aplicados."""
    _exigir_perm_editar_exame_tfd(ator)
    motivo_cancel = (data.motivo_cancelamento or "").strip()
    if data.status == "cancelado" and not motivo_cancel:
        raise HTTPException(400, "Informe a justificativa do cancelamento.")
    ids = sorted(set(data.ids))
    objs = {o.id: o for o in db.exec(select(ExameFila).where(ExameFila.id.in_(ids), ExameFila.ativo == True)).all()}  # noqa: E712
    from app.services.users import validar_acesso_tipo_fila_tfd

    novo_tipo = (getattr(data, "tipo_fila", "") or "").strip()
    novo_fila_id = getattr(data, "fila_id", None)
    novo_exame = (getattr(data, "exame", "") or "").strip()
    novo_proc = (getattr(data, "codigo_procedimento", "") or "").strip()
    novo_cod_esp = _re.sub(r"\D", "", getattr(data, "codigo_especialidade", "") or "")[:10]
    novo_nome_esp = (getattr(data, "nome_especialidade", "") or "").strip()
    novo_esp = (getattr(data, "especialidade", "") or "").strip()
    mudando_procedimento = bool(novo_exame or novo_proc)
    trocando_fila = bool(novo_tipo) or novo_fila_id is not None
    # Corrigir fila errada exige acesso à fila de DESTINO (não à de origem):
    # o operador pode tirar o pedido de uma fila que não gerencia.
    # Pedidos sem permissão na origem são PULADOS (não abortam o lote inteiro):
    # selecionar 37 pedidos de filas mistas cancelava 0 com um único 403,
    # embora a maioria pudesse ser processada. Se NENHUM for autorizado,
    # mantém o 403 total como antes.
    autorizados_ids: set[int] = set()
    nao_autorizados: list[int] = []
    for obj_chk in objs.values():
        try:
            validar_acesso_tipo_fila_tfd(
                db,
                ator,
                fila_id=novo_fila_id if trocando_fila else obj_chk.fila_id,
                tipo_fila_nome=novo_tipo or obj_chk.tipo_fila,
            )
        except HTTPException:
            nao_autorizados.append(int(obj_chk.id))
        else:
            autorizados_ids.add(int(obj_chk.id))
    if objs and not autorizados_ids:
        raise HTTPException(
            403,
            "Usuário sem permissão para lançar ou liberar este tipo de fila de procedimentos.",
        )
    if novo_tipo:
        validar_acesso_tipo_fila_tfd(
            db, ator, fila_id=novo_fila_id, tipo_fila_nome=novo_tipo
        )
    faltando = [i for i in ids if i not in objs]
    objs = {i: o for i, o in objs.items() if i in autorizados_ids}
    if mudando_procedimento:
        # O procedimento novo precisa ser autorizado na fila de destino
        # (mesma regra do lançamento individual).
        from app.services.marcacao_direta_service import (
            validar_codigo_exame_autorizado_fila_tfd,
        )

        for _oid in ids:
            _obj_alvo = objs.get(_oid)
            if not _obj_alvo:
                continue
            validar_codigo_exame_autorizado_fila_tfd(
                db,
                codigo_procedimento=novo_proc or _obj_alvo.codigo_procedimento,
                tipo_fila_nome=novo_tipo or _obj_alvo.tipo_fila,
                fila_id=(
                    novo_fila_id
                    if novo_fila_id is not None
                    else _obj_alvo.fila_id
                ),
            )
    agendando = data.data_agendada is not None
    # Trava de complementares obrigatórios também no agendamento em lote
    # (tudo-ou-nada: nenhum pedido com pendência é agendado).
    if agendando or data.status == "agendado":
        for _oid in ids:
            _obj_bloq = objs.get(_oid)
            if not _obj_bloq:
                continue
            _bloqueio = _ex_obrig.mensagem_bloqueio(db, _obj_bloq.id)
            if _bloqueio:
                _rotulo = _obj_bloq.numero_pedido or _obj_bloq.codigo_curto or f"#{_obj_bloq.id}"
                raise HTTPException(400, f"Pedido {_rotulo}: {_bloqueio}")
    if agendando:
        exige_sem_retroativo(ator, data.data_agendada, True)
    mudando_prio = bool(data.prioridade)
    med_lote = uni_lote = None
    nome_med_lote = (getattr(data, "medico_nome", "") or "").strip()
    if agendando:
        # Agendamento em lote: médico executante (cadastrado ou nome livre) + unidade obrigatórios.
        if (not data.medico_id and not nome_med_lote) or not data.unidade_saude_id:
            raise HTTPException(400, "Agendamento exige médico executante e unidade de atendimento.")
        if data.medico_id:
            med_lote, uni_lote = resolver_medico_unidade(db, data.medico_id, data.unidade_saude_id)
        else:
            uni_lote = db.get(UnidadeSaude, data.unidade_saude_id)
            if not uni_lote:
                uni_lote = db.exec(select(UnidadeSaude).where(UnidadeSaude.ativo != False)).first()  # noqa: E712
                if not uni_lote:
                    raise HTTPException(404, "Unidade de atendimento não encontrada")
    justificativa = ""
    if mudando_prio:
        justificativa = valida_justificativa(data.justificativa_prioridade)
        for i in ids:
            obj_prio = objs.get(i)
            if obj_prio:
                exige_ator_prioridade(db, ator, obj_prio)
    n = 0
    from app.services.restricoes_profissionais import validar_lancamento_tfd_por_cbo

    for i in ids:
        obj = objs.get(i)
        if not obj:
            continue
        # Valores efetivos depois da modificação em conjunto (procedimento/fila).
        tipo_efetivo = novo_tipo or obj.tipo_fila
        proc_efetivo = novo_proc or obj.codigo_procedimento
        exame_efetivo = novo_exame or obj.exame
        # Trava por categoria profissional: ao agendar/trocar médico no lote,
        # enfermagem não pode conduzir ultrassom obstétrico/morfológico.
        if (
            agendando
            or data.medico_id is not None
            or mudando_procedimento
            or bool(novo_tipo)
        ):
            validar_lancamento_tfd_por_cbo(
                db,
                ator,
                exame=exame_efetivo,
                codigo_procedimento=proc_efetivo,
                tipo_fila=tipo_efetivo,
                fila_id=novo_fila_id if novo_fila_id is not None else obj.fila_id,
                medico_id=data.medico_id if data.medico_id is not None else obj.medico_id,
            )
        if data.status:
            status_anterior = obj.status or ""
            obj.status = data.status
            if data.status == "cancelado":
                import json as _json
                from app.models.audit import AuditLog

                agora = agora_local_naive()
                usuario_nome = (ator.nome or ator.username or "Operador")[:120]
                obj.status_anterior = status_anterior
                obj.motivo_remocao = motivo_cancel[:500]
                obj.removido_em = agora
                obj.removido_por = usuario_nome
                db.add(AuditLog(
                    user_id=ator.id,
                    user_name=usuario_nome,
                    action="EXAM_CANCEL",
                    entity="EXAM",
                    entity_id=obj.id,
                    details=_json.dumps({
                        "evento": "cancelamento_agendamento_lote",
                        "motivo": motivo_cancel[:500],
                        "exame": (obj.exame or "")[:80],
                    }, ensure_ascii=False)[:2000],
                    timestamp=agora,
                ))
        if data.limpar_data_agendada:
            obj.data_agendada = None
        elif data.data_agendada is not None:
            obj.data_agendada = data.data_agendada
        if data.hora_agendada != "":
            obj.hora_agendada = data.hora_agendada
        if agendando and uni_lote:
            if med_lote:
                preencher_snapshot(obj, med_lote, uni_lote)
            else:
                preencher_unidade_snapshot(obj, uni_lote)
                obj.medico_id = None
                obj.medico_nome = nome_med_lote[:150]
                obj.medico_cpf = ""
                obj.medico_cbo_codigo = ""
                obj.medico_cbo_descricao = ""
        else:
            if data.medico_id is not None or nome_med_lote or data.unidade_saude_id is not None:
                mid = data.medico_id if data.medico_id is not None else obj.medico_id
                uid = data.unidade_saude_id if data.unidade_saude_id is not None else obj.unidade_saude_id
                if nome_med_lote and not data.medico_id:
                    aplicar_medico_unidade_agendamento(db, obj, None, nome_med_lote, uid)
                elif mid and uid:
                    preencher_snapshot(obj, *resolver_medico_unidade(db, mid, uid))
                else:
                    if data.medico_id is not None:
                        # Solicitante escolhido no cadastro: mantém nome/CPF/CBO
                        # coerentes mesmo sem unidade informada no lote.
                        med_solic = db.get(Medico, data.medico_id)
                        obj.medico_id = data.medico_id
                        if med_solic is not None:
                            obj.medico_nome = (med_solic.nome or "")[:150]
                            obj.medico_cpf = getattr(med_solic, "cpf", "") or ""
                            obj.medico_cbo_codigo = getattr(med_solic, "cbo_codigo", "") or ""
                            obj.medico_cbo_descricao = getattr(med_solic, "cbo_descricao", "") or ""
                    if nome_med_lote:
                        obj.medico_nome = nome_med_lote[:150]
                    if data.unidade_saude_id is not None:
                        uni_solic = db.get(UnidadeSaude, data.unidade_saude_id)
                        if uni_solic is not None:
                            preencher_unidade_snapshot(obj, uni_solic)
                        else:
                            obj.unidade_saude_id = data.unidade_saude_id
        # Modificação em conjunto: tipo de fila, procedimento e especialidade.
        if novo_tipo or novo_fila_id is not None:
            fid_res, tipo_res = _resolver_fila_id(
                db, novo_fila_id, novo_tipo or obj.tipo_fila
            )
            if tipo_res:
                obj.tipo_fila = tipo_res
            obj.fila_id = fid_res
        if novo_exame:
            obj.exame = _exame_sem_prefixo_duplicado(novo_exame, proc_efetivo)
        if novo_proc:
            obj.codigo_procedimento = novo_proc
        if novo_cod_esp:
            obj.codigo_especialidade = novo_cod_esp
        if novo_nome_esp:
            obj.nome_especialidade = novo_nome_esp
            obj.especialidade = novo_esp or novo_nome_esp
        elif novo_esp:
            obj.especialidade = novo_esp
        if data.destino != "":
            obj.destino = data.destino
        if data.data_agendada is not None and data.status == "" and obj.status in ("aguardando",):
            obj.status = "agendado"
        elif (obj.status or "").strip().lower() in ("aguardando", "na_fila", "pendente") and obj.data_agendada:
            # Pedido devolvido à fila (status de espera) não mantém data/hora
            # de agendamento: seria um agendamento fantasma — o pedido
            # apareceria na fila e na agenda ao mesmo tempo.
            obj.data_agendada = None
            obj.hora_agendada = ""
            obj.recepcionado_em = None
            obj.recepcionado_por = ""
            obj.status_anterior = ""
        if data.prioridade:
            obj.prioridade = data.prioridade
            obj.justificativa_prioridade = justificativa
        if data.observacoes != "":
            obj.observacoes = data.observacoes
        if data.instrucoes_transporte != "":
            obj.instrucoes_transporte = data.instrucoes_transporte
        db.add(obj)
        n += 1
    db.commit()
    if agendando and data.enviar_whatsapp:
        try:
            from app.services.whatsapp import notificar_paciente_evento
            por_pac: dict[int, list[ExameFila]] = {}
            for i in ids:
                ob = objs.get(i)
                if ob and ob.data_agendada and ob.paciente_id:
                    por_pac.setdefault(ob.paciente_id, []).append(ob)
            for pid, lista_pac in por_pac.items():
                principal = lista_pac[0]
                notificar_paciente_evento(
                    db,
                    "agendamento",
                    principal,
                    instrucoes_adicionais=data.instrucoes_transporte,
                    lista_exames=lista_pac,
                )
        except Exception:
            pass
    return ExameLoteOut(
        atualizados=n,
        nao_encontrados=faltando,
        nao_autorizados=sorted(nao_autorizados),
    )


# ---------- Pedidos Inelegíveis da Fila (Óbito / Mudança de Município / Inativo) ----------
@router.get("/exames/pedidos-inelegiveis/analise", response_model=AnalisePedidosInelegiveisOut)
def analisar_pedidos_inelegiveis_tfd(
    db: Session = Depends(get_db),
    ator: User = Depends(need_any_perm("tfd_exames", "tfd", "tfd_medico")),
):
    """Analisa pedidos ativos na fila de regulação (TFD) vinculados a pacientes com óbito, mudança ou inativos."""
    query = (
        select(ExameFila, Paciente)
        .join(Paciente, ExameFila.paciente_id == Paciente.id)
        .where(
            ExameFila.ativo == True,  # noqa: E712
            ExameFila.status.in_(["aguardando", "agendado", "pendente"]),
            or_(
                Paciente.situacao_cadastral.in_(["obito", "mudanca_municipio", "inativo"]),
                Paciente.data_obito.isnot(None),
                Paciente.motivo_situacao.ilike("%obito%"),
                Paciente.motivo_situacao.ilike("%faleceu%"),
                Paciente.motivo_situacao.ilike("%mudan%"),
            ),
        )
        .order_by(ExameFila.data_pedido.desc(), ExameFila.id.desc())
    )
    rows = db.exec(query).all()
    itens_out: list[PedidoInelegivelItem] = []
    tot_obito = tot_mudanca = tot_inativo = 0

    for exame_fila, pac in rows:
        sit = (pac.situacao_cadastral or ("obito" if pac.data_obito else "ativo")).strip().lower()
        mot = pac.motivo_situacao or ""
        if sit == "obito" or pac.data_obito or "obito" in mot.lower() or "faleceu" in mot.lower():
            tot_obito += 1
            sit_label = "obito"
        elif sit == "mudanca_municipio" or "mudan" in mot.lower():
            tot_mudanca += 1
            sit_label = "mudanca_municipio"
        elif sit == "inativo":
            tot_inativo += 1
            sit_label = "inativo"
        else:
            sit_label = sit

        codigo_c = exame_fila.codigo_curto or f"EX-{exame_fila.id:06d}"
        itens_out.append(
            PedidoInelegivelItem(
                id=exame_fila.id,
                codigo_curto=codigo_c,
                exame=exame_fila.exame or "",
                tipo_fila=exame_fila.tipo_fila or "",
                especialidade=exame_fila.especialidade or exame_fila.nome_especialidade or "",
                paciente_id=pac.id,
                paciente_nome=pac.nome,
                paciente_cpf=pac.cpf or "",
                data_pedido=exame_fila.data_pedido,
                situacao_cadastral=sit_label,
                motivo_situacao=mot,
                status=exame_fila.status,
            )
        )

    return AnalisePedidosInelegiveisOut(
        total_pedidos=len(itens_out),
        pedidos_obito=tot_obito,
        pedidos_mudanca=tot_mudanca,
        pedidos_inativo=tot_inativo,
        pedidos=itens_out,
    )


@router.post("/exames/pedidos-inelegiveis/dar-baixa", response_model=dict)
def dar_baixa_pedidos_inelegiveis_tfd(
    payload: BaixaPedidosInelegiveisIn,
    db: Session = Depends(get_db),
    ator: User = Depends(need_any_perm("tfd_exames", "tfd")),
):
    """Executa a baixa (cancelamento com histórico) de pedidos de pacientes inelegíveis (óbito/mudança)."""
    conds = [
        ExameFila.ativo == True,  # noqa: E712
        ExameFila.status.in_(["aguardando", "agendado", "pendente"]),
        or_(
            Paciente.situacao_cadastral.in_(["obito", "mudanca_municipio", "inativo"]),
            Paciente.data_obito.isnot(None),
            Paciente.motivo_situacao.ilike("%obito%"),
            Paciente.motivo_situacao.ilike("%faleceu%"),
            Paciente.motivo_situacao.ilike("%mudan%"),
        ),
    ]
    if payload.ids:
        conds.append(ExameFila.id.in_(payload.ids))

    query = select(ExameFila, Paciente).join(Paciente, ExameFila.paciente_id == Paciente.id).where(*conds)
    rows = db.exec(query).all()

    if not rows:
        return {"baixados": 0, "mensagem": "Nenhum pedido inelegível encontrado para baixa."}

    baixados = 0
    pacs_afetados: dict[int, list[ExameFila]] = {}

    for exame_fila, pac in rows:
        sit = (pac.situacao_cadastral or ("obito" if pac.data_obito else "inativo")).strip().lower()
        exame_fila.status = "cancelado"
        motivo_txt = payload.motivo or f"Baixa cadastral: paciente em {sit.upper()} no cadastro/PEC"
        obs_atual = exame_fila.observacoes or ""
        exame_fila.observacoes = (f"{obs_atual} | {motivo_txt}").strip(" | ")[:500]
        exame_fila.justificativa = motivo_txt[:500]
        db.add(exame_fila)
        pacs_afetados.setdefault(pac.id, []).append(exame_fila)
        baixados += 1

    # Registra histórico formal
    for pac_id, lista_ex in pacs_afetados.items():
        pac_obj = db.get(Paciente, pac_id)
        sit_p = (pac_obj.situacao_cadastral if pac_obj else "INELEGIVEL") or "INELEGIVEL"
        db.add(
            PacienteHistorico(
                paciente_id=pac_id,
                tipo_evento=f"BAIXA_{sit_p.upper()}",
                motivo=f"Baixa em lote na fila TFD: paciente em {sit_p}",
                descricao=f"{len(lista_ex)} pedido(s) cancelado(s) na fila por inelegibilidade cadastral.",
                origem="fila_tfd",
                exames_baixados_qtd=len(lista_ex),
                exames_baixados_ids=",".join(str(e.id) for e in lista_ex)[:500],
                registrado_por=getattr(ator, "nome", "") or getattr(ator, "username", "Sistema"),
            )
        )

    db.commit()

    # Consolida duplicados conforme a diretriz: "lembrando que o paciente ser unificado não é um problema"
    try:
        from app.services.pec_sync import consolidar_pacientes_duplicados
        consolidar_pacientes_duplicados(db, remover_inelegiveis_sem_vinculo=False)
        db.commit()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass

    return {
        "baixados": baixados,
        "mensagem": f"Baixa realizada com sucesso em {baixados} pedido(s) com pendência cadastral.",
    }


# ---------- Catálogo de procedimentos (códigos curtos + dinâmico + SIGTAP estruturado) ----------
# Deve ser registrado antes de GET /exames/{eid} para que "catalogo" não seja capturado como eid: int (HTTP 422).
@router.get("/exames/catalogo", response_model=list[dict])
def catalogo_procedimentos(
    q: str = Query(default="", max_length=80),
    tipo_fila: str = Query(default="", max_length=80),
    apenas_laboratoriais: bool | None = Query(default=None),
    especialidade: str = Query(default="", max_length=120),
    grupo_codigo: str = Query(default="", max_length=2),
    subgrupo_codigo: str = Query(default="", max_length=4),
    cbo: str = Query(default="", max_length=10),
    db: Session = Depends(get_db),
    _=Depends(need_any_perm(*_PERMS_PACIENTES_LEITURA)),
):
    """Catálogo dinâmico + oficial SIGTAP com filtragem contextual por Grupo/Subgrupo, CBO e Especialidade."""
    from app.models.settings import SystemSettings
    from app.models.lab_exames import SigtapProcedimento, SigtapCbo
    from app.services.cbo_normalizacao import limpar_codigo_cbo
    from app.services.sigtap_hierarquia import (
        obter_filtro_sigtap_por_tipo,
        decompor_codigo_sigtap,
        MAPA_TIPO_ESPECIALIDADE,
        MAPA_TIPO_SIGLA,
        normalizar_tipo_fila,
        expandir_aliases_busca,
        corresponde_especialidade_sigtap,
        carregar_vivver_catalogo_csv,
    )

    if not isinstance(q, str):
        q = getattr(q, "default", "") or ""
    if not isinstance(tipo_fila, str):
        tipo_fila = getattr(tipo_fila, "default", "") or ""
    if not isinstance(especialidade, str):
        especialidade = getattr(especialidade, "default", "") or ""
    if not isinstance(grupo_codigo, str):
        grupo_codigo = getattr(grupo_codigo, "default", "") or ""
    if not isinstance(subgrupo_codigo, str):
        subgrupo_codigo = getattr(subgrupo_codigo, "default", "") or ""
    if not isinstance(cbo, str):
        cbo = getattr(cbo, "default", "") or ""
    if not isinstance(apenas_laboratoriais, (bool, type(None))):
        apenas_laboratoriais = getattr(apenas_laboratoriais, "default", None)

    ql = remover_acentos((q or "").strip()).lower()
    esp_filtro = remover_acentos((especialidade or "").strip()).lower()
    g_filtro = (grupo_codigo or "").strip()[:2]
    sg_filtro = (subgrupo_codigo or "").strip()[:4]
    pref_hier = sg_filtro or g_filtro
    cbo_filtro = limpar_codigo_cbo(cbo)
    cods_autorizados_cbo: set[str] = set()
    if cbo_filtro:
        cods_autorizados_cbo = {
            sc.procedimento_codigo.strip()
            for sc in db.exec(select(SigtapCbo).where(SigtapCbo.cbo == cbo_filtro)).all()
            if sc.procedimento_codigo
        }

    # Normaliza o tipo de fila para o padrão canônico e obtém a sigla oficial (ex: USG, TOMO, CARD, CIR)
    tipo_canonico, sigla_canonico = normalizar_tipo_fila(tipo_fila)
    tipo_busca = tipo_canonico or tipo_fila
    tipo_busca_norm = remover_acentos(tipo_busca).strip()
    regras = obter_filtro_sigtap_por_tipo(tipo_busca)

    # Regras dinâmicas salvas nas configurações do sistema (tfd_tipos_fila)
    from app.services.sigtap_hierarquia import obter_regras_tipo_fila
    regras_banco = obter_regras_tipo_fila(db, tipo_busca)
    if regras_banco.get("encontrado"):
        if regras_banco.get("prefixos"):
            regras["prefixos"] = regras_banco["prefixos"]
        if regras_banco.get("excluir_prefixos"):
            regras["excluir_prefixos"] = regras_banco["excluir_prefixos"]

    # Exames liberados explicitamente no serviço (inclui códigos locais 99...,
    # que não têm correspondência no SIGTAP). Eles entram no catálogo mesmo
    # quando o tipo de fila/prefixo não os traria sozinho.
    procs_vinculados = {
        str(c).strip()
        for c in (regras_banco.get("procedimentos_vinculados") or [])
        if str(c).strip()
    }

    # Determina se a busca é estritamente laboratorial
    eh_laboratorial = (
        apenas_laboratoriais is True
        or (apenas_laboratoriais is None and regras.get("apenas_laboratoriais", False))
    )

    out: list[dict] = []
    codigos_tfd = set()

    # 1) Catálogo dinâmico do TFD / procedimentos importados (Vivver e locais)
    tf_up = tipo_busca_norm.upper() if tipo_busca_norm else ""
    tipo_fila_col = coluna_sem_acento(db, ProcedimentoCatalogo.tipo_fila)
    nome_esp_col = coluna_sem_acento(db, ProcedimentoCatalogo.nome_especialidade)

    def _condicao_tipo_catalogo(ativo_apenas: bool = True):
        filtros_cat = [ProcedimentoCatalogo.ativo == True] if ativo_apenas else []  # noqa: E712
        if not tf_up:
            return filtros_cat
        if eh_laboratorial:
            # Filtro genérico de laboratório: aceita as filas "EX. LAB. ..."
            # (nomes oficiais do Vivver) e códigos de exames de sangue 0202...
            return filtros_cat + [
                or_(
                    tipo_fila_col.ilike("%LAB%"),
                    ProcedimentoCatalogo.codigo.like("0202%"),
                )
            ]
        if "EXAMES ESPECIALIZADOS" in tf_up or tf_up == "EXAMES":
            return filtros_cat + [
                ~tipo_fila_col.ilike("%LAB%"),
                ~tipo_fila_col.ilike("%SANGUE%"),
                ~tipo_fila_col.ilike("%CIRURG%"),
                ~tipo_fila_col.ilike("%CONSULTA%"),
            ]
        if "CIRURG" in tf_up or sigla_canonico in ("CIR", "PCIR", "AVPC"):
            return filtros_cat + [
                or_(
                    ProcedimentoCatalogo.tipo_fila.in_(["CIRURGIAS", "PEQUENA CIRURGIA", "AVALIAÇÃO CIRURGIA", "AVALIACAO CIRURGIA"]),
                    ProcedimentoCatalogo.codigo_curto.in_(["CIR", "PCIR", "AVPC"]),
                    tipo_fila_col.ilike("%CIRURG%"),
                )
            ]
        if "CARDIO" in tf_up or "ECG" in tf_up or sigla_canonico == "CARD":
            return filtros_cat + [
                or_(
                    ProcedimentoCatalogo.tipo_fila == "EXAMES CARDIOLOGICOS",
                    ProcedimentoCatalogo.codigo_curto == "CARD",
                    tipo_fila_col.ilike("%CARDIO%"),
                    nome_esp_col.ilike("%CARDIO%"),
                )
            ]
        conds_tipo = [
            tipo_fila_col.ilike(f"%{tipo_busca_norm}%"),
            ProcedimentoCatalogo.tipo_fila.ilike(f"%{tipo_busca}%"),
        ]
        if tipo_canonico:
            conds_tipo.append(ProcedimentoCatalogo.tipo_fila == tipo_canonico)
            conds_tipo.append(tipo_fila_col.ilike(f"%{remover_acentos(tipo_canonico)}%"))
        if sigla_canonico:
            conds_tipo.append(ProcedimentoCatalogo.codigo_curto == sigla_canonico)
        return filtros_cat + [or_(*conds_tipo)]

    conds_tipo_cat = _condicao_tipo_catalogo(ativo_apenas=False)
    filtros_cat = [ProcedimentoCatalogo.ativo == True]  # noqa: E712
    if conds_tipo_cat:
        if procs_vinculados:
            # Mantém os itens do tipo de fila e acrescenta os exames liberados
            # explicitamente (mesmo que tenham outro tipo_fila ou código local).
            filtros_cat.append(
                or_(
                    and_(*conds_tipo_cat),
                    ProcedimentoCatalogo.codigo.in_(sorted(procs_vinculados)),
                )
            )
        else:
            filtros_cat.extend(conds_tipo_cat)
    base = select(ProcedimentoCatalogo).where(*filtros_cat).order_by(ProcedimentoCatalogo.nome)

    palavras_q = [w for w in ql.split() if w]
    aliases_q = [remover_acentos(a).lower() for a in expandir_aliases_busca(ql)] if ql else []

    candidatos_procs = db.exec(base.limit(2000)).all()

    # Fallback não-destrutivo com CSV Vivver embutido caso a tabela local ainda não possua essa fila cadastrada
    if not candidatos_procs:
        conds_qualquer_cat = _condicao_tipo_catalogo(ativo_apenas=False)
        existe_na_fila = db.exec(select(ProcedimentoCatalogo.id).where(*conds_qualquer_cat).limit(1)).first()
        if not existe_na_fila:
            from types import SimpleNamespace
            for item in carregar_vivver_catalogo_csv():
                t_item = remover_acentos(item["tipo_fila"]).upper()
                if not tf_up:
                    bate = True
                elif eh_laboratorial:
                    # Filas de laboratório do Vivver usam nomes como
                    # "EX. LAB. GINECOLOGIA" / "EX. LAB. SECRETARIA".
                    bate = "LAB" in t_item or item["codigo"].startswith("0202")
                elif "EXAMES ESPECIALIZADOS" in tf_up or tf_up == "EXAMES":
                    bate = all(k not in t_item for k in ("LAB", "SANGUE", "CIRURG", "CONSULTA"))
                elif "CIRURG" in tf_up or sigla_canonico in ("CIR", "PCIR", "AVPC"):
                    bate = "CIRURG" in t_item or item["codigo_curto"] in ("CIR", "PCIR", "AVPC")
                elif "CARDIO" in tf_up or "ECG" in tf_up or sigla_canonico == "CARD":
                    bate = "CARDIO" in t_item or item["codigo_curto"] == "CARD"
                else:
                    bate = (
                        tipo_busca_norm.upper() in t_item
                        or (bool(tipo_canonico) and remover_acentos(tipo_canonico).upper() == t_item)
                        or (bool(sigla_canonico) and item["codigo_curto"] == sigla_canonico)
                    )
                if bate:
                    candidatos_procs.append(SimpleNamespace(**item))

    # Busca em lote na tabela oficial SIGTAP para cruzar dados clínicos e financeiros (em blocos de 400 p/ compatibilidade SQLite/Postgres)
    cods_candidatos = list({p.codigo.strip() for p in candidatos_procs if p.codigo})
    sig_map: dict[str, SigtapProcedimento] = {}
    cbos_map: dict[str, list[dict]] = {}
    for ini in range(0, len(cods_candidatos), 400):
        bloco = cods_candidatos[ini : ini + 400]
        for s in db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo.in_(bloco))).all():
            sig_map[s.codigo.strip()] = s
        for c in db.exec(select(SigtapCbo).where(SigtapCbo.procedimento_codigo.in_(bloco))).all():
            cod_k = c.procedimento_codigo.strip()
            cbos_map.setdefault(cod_k, []).append({"cbo": c.cbo.strip(), "descricao": c.descricao.strip()})

    for p in candidatos_procs:
        p_tf_up = (p.tipo_fila or "").strip().upper()
        sigla_p = p.codigo_curto or MAPA_TIPO_SIGLA.get(p_tf_up, sigla_canonico)
        rotulo = f"{sigla_p} · {p.nome}" if sigla_p else p.nome
        esp_nome = p.nome_especialidade or ""
        esp_cod = p.codigo_especialidade or ""
        if not esp_nome:
            if p_tf_up in MAPA_TIPO_ESPECIALIDADE:
                esp_nome, esp_cod = MAPA_TIPO_ESPECIALIDADE[p_tf_up]

        # Quando o tipo de serviço já está selecionado, não incluímos tipo_fila nem sigla_p
        # no texto buscável para evitar que digitar letras do próprio tipo (ex: "ci", "ra", "ex")
        # impeça o filtro de restringir pelos nomes dos procedimentos.
        hay = remover_acentos(
            f"{p.codigo} {p.nome} {esp_nome} {esp_cod}"
            if tf_up
            else f"{p.codigo} {p.nome} {sigla_p} {p.tipo_fila} {esp_nome} {esp_cod}"
        ).lower()
        cod = (p.codigo or "").strip()
        vinculado = cod in procs_vinculados
        if ql:
            bate_direto = (
                all(w in hay for w in palavras_q)
                or (bool(sigla_p) and ql == sigla_p.lower())
            )
            bate_alias = any(a in hay for a in aliases_q)
            if not bate_direto and not bate_alias:
                continue
        if esp_filtro and not vinculado and not corresponde_especialidade_sigtap(p.codigo or "", p.nome or "", esp_filtro, esp_nome):
            continue

        if pref_hier and not cod.startswith(pref_hier):
            continue
        if cbo_filtro and not vinculado:
            cbo_ok = (
                (cod in cods_autorizados_cbo)
                or (limpar_codigo_cbo(esp_cod) == cbo_filtro)
            )
            if not cbo_ok:
                continue
        # Se filtrando fila especializada/cirúrgica, desconsidera exames de sangue (0202).
        # Exames liberados explicitamente no serviço nunca são descartados por prefixo.
        if (
            not vinculado
            and regras.get("excluir_prefixos")
            and any(cod.startswith(pref) for pref in regras["excluir_prefixos"])
        ):
            continue

        especialidade_saida = esp_nome
        cbo_saida = esp_cod
        if esp_filtro:
            if "CONSULTA" in tf_up:
                especialidade_saida = especialidade.strip()
                cadastrada = _resolver_especialidade_cadastrada(db, especialidade)
                if cadastrada:
                    especialidade_saida, cbo_saida = cadastrada
                else:
                    for padrao, cbo_padrao, rotulo_padrao in MAPA_ESPECIALIDADES_CANONICAS:
                        if padrao in esp_filtro.upper():
                            cbo_saida = cbo_padrao
                            especialidade_saida = rotulo_padrao
                            break
            elif not esp_nome or esp_nome == "Cirurgia Geral":
                hier = decompor_codigo_sigtap(p.codigo or "")
                if hier.get("subgrupo_nome") and hier.get("subgrupo_nome") != "Outros subgrupos":
                    especialidade_saida = hier.get("subgrupo_nome")
                else:
                    especialidade_saida = especialidade.strip()

        # Cruzamento direto com dados oficiais da tabela SIGTAP
        sig_obj = sig_map.get(cod)
        tem_sigtap = sig_obj is not None or (len(cod) == 10 and not cod.startswith("99"))

        complexidade = "Média Complexidade"
        instrumento = "BPA-C"
        valor_sa = 0.0
        sexo = ""
        cbos_autorizados: list[str] = []
        if sig_obj:
            complexidade = sig_obj.complexidade or ("Alta Complexidade" if cod.startswith(("0206", "0207", "04")) else "Média Complexidade")
            instrumento = sig_obj.instrumento or "BPA-C"
            valor_sa = float(sig_obj.valor_sa or 0.0)
            sexo = sig_obj.sexo or ""
        elif cod.startswith(("0206", "0207", "04")):
            complexidade = "Alta Complexidade"

        if cod in cbos_map:
            cbos_autorizados = [f"{item['cbo']} - {item['descricao']}" for item in cbos_map[cod]]

        out.append({
            "exame": f"{p.codigo} - {p.nome}" if p.codigo else p.nome,
            "nome_procedimento": p.nome,
            "codigo_procedimento": p.codigo,
            "descricao_sigtap": sig_obj.descricao if sig_obj else p.nome,
            "especialidade": especialidade_saida,
            "codigo_especialidade": cbo_saida,
            "nome_especialidade": especialidade_saida,
            "tipo_fila": p.tipo_fila or tipo_canonico,
            "codigo_curto": sigla_p,
            "rotulo": rotulo,
            "usos": 0,
            "origem": "VIVVER + SIGTAP" if tem_sigtap else "VIVVER",
            "sigtap_cruzado": tem_sigtap,
            "complexidade": complexidade,
            "instrumento": instrumento,
            "valor_sa": valor_sa,
            "sexo": sexo,
            "cbos_autorizados": cbos_autorizados,
        })
        codigos_tfd.add(cod)

    # 2) Tabela Oficial SIGTAP (5.103 procedimentos) com categorização e cruzamento inverso
    try:
        filtros_sig = []
        filtros_tipo_sig = []
        if eh_laboratorial:
            habs = []
            try:
                cfg = db.get(SystemSettings, 1)
                raw_hab = getattr(cfg, "exames_habilitados_sigtap", "") or ""
                habs = [c.strip() for c in raw_hab.split(",") if c.strip()]
            except Exception:
                habs = []
            if habs:
                filtros_tipo_sig.append(SigtapProcedimento.codigo.in_(habs))
            else:
                filtros_tipo_sig.append(SigtapProcedimento.codigo.like("0202%"))
        elif regras.get("prefixos"):
            conds = [SigtapProcedimento.codigo.like(f"{pref}%") for pref in regras["prefixos"]]
            filtros_tipo_sig.append(or_(*conds))

        if regras.get("excluir_prefixos"):
            for exc in regras["excluir_prefixos"]:
                filtros_tipo_sig.append(~SigtapProcedimento.codigo.like(f"{exc}%"))

        if sg_filtro:
            filtros_tipo_sig.append(SigtapProcedimento.codigo.like(f"{sg_filtro}%"))
        elif g_filtro:
            filtros_tipo_sig.append(SigtapProcedimento.codigo.like(f"{g_filtro}%"))

        if procs_vinculados and filtros_tipo_sig:
            # Exames liberados no serviço passam mesmo fora dos prefixos/grupos.
            filtros_sig.append(
                or_(
                    *filtros_tipo_sig,
                    SigtapProcedimento.codigo.in_(sorted(procs_vinculados)),
                )
            )
        else:
            filtros_sig.extend(filtros_tipo_sig)

        if cbo_filtro:
            if cods_autorizados_cbo:
                cond_cbo = SigtapProcedimento.codigo.in_(list(cods_autorizados_cbo)[:2000])
            else:
                cond_cbo = SigtapProcedimento.id == -1
            if procs_vinculados:
                filtros_sig.append(
                    or_(cond_cbo, SigtapProcedimento.codigo.in_(sorted(procs_vinculados)))
                )
            else:
                filtros_sig.append(cond_cbo)

        if ql:
            desc_sig_col = coluna_sem_acento(db, SigtapProcedimento.descricao)
            conds_palavras_sig = [
                or_(
                    SigtapProcedimento.codigo.ilike(f"%{w}%"),
                    desc_sig_col.ilike(f"%{w}%"),
                )
                for w in palavras_q
            ]
            conds_busca_sig = [and_(*conds_palavras_sig)] if conds_palavras_sig else []
            for t_al in aliases_q:
                like = f"%{t_al}%"
                conds_busca_sig.append(SigtapProcedimento.codigo.ilike(like))
                conds_busca_sig.append(desc_sig_col.ilike(like))
            if conds_busca_sig:
                filtros_sig.append(or_(*conds_busca_sig))

        base_sig = select(SigtapProcedimento).where(*filtros_sig).order_by(SigtapProcedimento.descricao)
        limite_sig = 250 if ql else 100
        for s in db.exec(base_sig.limit(limite_sig)).all():
            cod = (s.codigo or "").strip()
            if not cod or cod in codigos_tfd:
                continue
            hier = decompor_codigo_sigtap(cod)
            esp_nome = hier.get("subgrupo_nome", "")
            if esp_filtro and cod not in procs_vinculados and not corresponde_especialidade_sigtap(cod, s.descricao, esp_filtro, esp_nome):
                continue

            tipo_derivado, sigla_derivada = "", ""
            if cod.startswith("0205"):
                tipo_derivado, sigla_derivada = "ULTRASSONOGRAFIA", "USG"
            elif cod.startswith("0206"):
                tipo_derivado, sigla_derivada = "TOMOGRAFIA", "TOMO"
            elif cod.startswith("0207"):
                tipo_derivado, sigla_derivada = "RESSONÂNCIA MAGNÉTICA", "RNM"
            elif cod.startswith("021102") or cod.startswith("020501"):
                tipo_derivado, sigla_derivada = "EXAMES CARDIOLOGICOS", "CARD"
            elif cod.startswith("020403") or cod.startswith("0201010585"):
                tipo_derivado, sigla_derivada = "MAMOGRAFIA E MASTOLOGIA", "MAMO"
            elif cod.startswith("0201"):
                tipo_derivado, sigla_derivada = "BIOPSIA", "BIO"
            elif cod.startswith("020405"):
                tipo_derivado, sigla_derivada = "DENSITOMETRIA OSSEA", "DEOS"
            elif cod.startswith("021108"):
                tipo_derivado, sigla_derivada = "ESPIROMETRIA", "ESPM"
            elif cod.startswith("0208"):
                tipo_derivado, sigla_derivada = "CINTILOGRAFIA", "CINT"
            elif cod.startswith("0209"):
                tipo_derivado, sigla_derivada = "EXAMES GASTROENTEROLOGIA", "EXGAS"
            elif cod.startswith("021105"):
                tipo_derivado, sigla_derivada = "EXAMES NEUROLOGICOS", "NEU"
            elif cod.startswith("021107"):
                tipo_derivado, sigla_derivada = "EXAMES OTORRINOLARINGOLOGIA", "ORL"
            elif cod.startswith("021109") or cod.startswith("020902"):
                tipo_derivado, sigla_derivada = "EXAMES UROLOGICOS", "EXURO"
            elif cod.startswith("021106") or cod.startswith("0405"):
                tipo_derivado, sigla_derivada = "PROCEDIMENTOS OFTALMOLOGICOS", "POF"
            elif cod.startswith("04"):
                tipo_derivado, sigla_derivada = "CIRURGIAS", "CIR"
            elif cod.startswith("0204"):
                tipo_derivado, sigla_derivada = "EXAME RADIOLOGICO CONTRASTADO E TFD", "RXCTS"

            out.append({
                "exame": f"{cod} - {s.descricao}",
                "nome_procedimento": s.descricao,
                "codigo_procedimento": cod,
                "descricao_sigtap": s.descricao,
                "especialidade": esp_nome,
                "codigo_especialidade": "",
                "nome_especialidade": esp_nome,
                "tipo_fila": tipo_derivado or tipo_fila or hier.get("grupo_nome", ""),
                "codigo_curto": sigla_derivada,
                "rotulo": f"{sigla_derivada} · {cod} · {s.descricao}" if sigla_derivada else f"{cod} · {s.descricao}",
                "usos": 0,
                "origem": "SIGTAP DATASUS",
                "sigtap_cruzado": True,
                "complexidade": s.complexidade or ("Alta Complexidade" if cod.startswith(("0206", "0207", "04")) else "Média Complexidade"),
                "instrumento": s.instrumento or "BPA-C",
                "valor_sa": float(s.valor_sa or 0.0),
                "sexo": s.sexo or "",
                "cbos_autorizados": [],
            })
            codigos_tfd.add(cod)
    except Exception:
        pass

    if "CONSULTA" in tf_up and not any(p.get("codigo_procedimento") == "0301010072" for p in out):
        esp_final = especialidade.strip() if especialidade else "CONSULTAS ESPECIALIZADAS"
        cbo_final = ""
        cadastrada = _resolver_especialidade_cadastrada(db, especialidade)
        if cadastrada:
            esp_final, cbo_final = cadastrada
        else:
            for padrao, cbo_padrao, rotulo_padrao in MAPA_ESPECIALIDADES_CANONICAS:
                if padrao in esp_final.upper():
                    cbo_final = cbo_padrao
                    esp_final = rotulo_padrao
                    break
        out.insert(0, {
            "exame": "0301010072 - CONSULTA MEDICA EM ATENCAO ESPECIALIZADA",
            "nome_procedimento": "CONSULTA MEDICA EM ATENCAO ESPECIALIZADA",
            "codigo_procedimento": "0301010072",
            "especialidade": esp_final,
            "codigo_especialidade": cbo_final,
            "nome_especialidade": esp_final,
            "tipo_fila": tipo_fila or "CONSULTAS ESPECIALIZADAS",
            "codigo_curto": "0301010072",
            "rotulo": "0301010072 · CONSULTA MEDICA EM ATENCAO ESPECIALIZADA",
            "usos": 0,
            "origem": "sigtap",
        })
        codigos_tfd.add("0301010072")

    if ql:
        def _chave_proc(item):
            nome_l = remover_acentos(item.get("nome_procedimento") or "").lower()
            cod_l = (item.get("codigo_procedimento") or "").lower()
            curto_l = (item.get("codigo_curto") or "").lower()
            comeca_direto = (nome_l.startswith(ql) or cod_l.startswith(ql) or (bool(curto_l) and curto_l == ql))
            comeca_alias = any(nome_l.startswith(a) for a in aliases_q)
            if comeca_direto:
                prioridade = 0
            elif comeca_alias:
                prioridade = 1
            elif ql in nome_l:
                prioridade = 2
            else:
                prioridade = 3
            return (prioridade, nome_l)
        out.sort(key=_chave_proc)
        return out[:200]

    if tipo_fila or esp_filtro:
        return out[:500]
    return out[:1500]


@router.get("/exames/{eid}", response_model=ExameOut)
def obter_exame(
    eid: int,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Consulta detalhada de uma solicitação/exame específico por ID."""
    if not (bool(getattr(ator, "is_superuser", False)) or tem_tela(ator, "tfd_exames") or tem_tela(ator, "tfd") or tem_tela(ator, "tfd_medico") or tem_tela(ator, "lab_recepcao")):
        raise HTTPException(403, "Sem acesso à fila de solicitações")
    obj = db.get(ExameFila, eid)
    if not obj:
        raise HTTPException(404, "Exame não encontrado")
    # Cancelados são soft delete (ativo=False), mas precisam continuar
    # consultáveis para auditoria e reativação.
    if not obj.ativo and (obj.status or "").strip().lower() != "cancelado":
        raise HTTPException(404, "Exame não encontrado")
    return _com_posicao(db, [obj])[0]


# ---------- Exames complementares obrigatórios (antes do agendamento) ----------
def _principal_obrigatorio(db: Session, eid: int) -> ExameFila:
    obj = db.get(ExameFila, eid)
    if not obj or not obj.ativo:
        raise HTTPException(404, "Exame não encontrado")
    return obj


def _montar_obrigatorios_out(db: Session, principal: ExameFila) -> ExamesObrigatoriosOut:
    itens_db = db.exec(
        select(ExameObrigatorio)
        .where(ExameObrigatorio.exame_principal_id == principal.id)
        .order_by(ExameObrigatorio.id)
    ).all()
    pedidos = {}
    if itens_db:
        pedidos = {
            p.id: p
            for p in db.exec(
                select(ExameFila).where(
                    ExameFila.id.in_({i.exame_obrigatorio_id for i in itens_db})
                )
            ).all()
        }
    itens_out: list[ExameObrigatorioItemOut] = []
    n_pend = n_real = n_ign = 0
    for it in itens_db:
        ped = pedidos.get(it.exame_obrigatorio_id)
        ef = _ex_obrig.status_efetivo(it.status_item, ped.status if ped else None)
        if ef == "pendente":
            n_pend += 1
        elif ef == "realizado":
            n_real += 1
        else:
            n_ign += 1
        itens_out.append(
            ExameObrigatorioItemOut(
                id=it.id,
                exame_principal_id=it.exame_principal_id,
                exame_obrigatorio_id=it.exame_obrigatorio_id,
                paciente_id=it.paciente_id,
                status_item=it.status_item,
                status_efetivo=ef,
                observacao=it.observacao or "",
                criado_por=it.criado_por or "",
                atualizado_por=it.atualizado_por or "",
                atualizado_em=it.atualizado_em,
                exame=(ped.exame or "") if ped else "",
                numero_pedido=((ped.numero_pedido or ped.codigo_curto or "") if ped else ""),
                tipo_fila=(ped.tipo_fila or "") if ped else "",
                especialidade=((ped.nome_especialidade or ped.especialidade or "") if ped else ""),
                codigo_procedimento=(ped.codigo_procedimento or "") if ped else "",
                status_pedido=(ped.status or "") if ped else "",
                data_pedido=ped.data_pedido if ped else None,
                data_agendada=ped.data_agendada if ped else None,
                resultado=(ped.resultado or "") if ped else "",
            )
        )
    item_por_obrig = {i.exame_obrigatorio_id: i.id for i in itens_db}
    candidatos = [
        CandidatoObrigatorioOut(
            id=c.id,
            exame=c.exame or "",
            numero_pedido=c.numero_pedido or c.codigo_curto or "",
            tipo_fila=c.tipo_fila or "",
            especialidade=c.nome_especialidade or c.especialidade or "",
            codigo_procedimento=c.codigo_procedimento or "",
            status=c.status or "",
            data_pedido=c.data_pedido,
            data_agendada=c.data_agendada,
            ja_adicionado=c.id in item_por_obrig,
            obrigatorio_item_id=item_por_obrig.get(c.id),
        )
        for c in _ex_obrig.candidatos_do_paciente(db, principal)
    ]
    return ExamesObrigatoriosOut(
        exame_principal_id=principal.id,
        paciente_id=principal.paciente_id,
        obrigatorios_total=len(itens_out),
        obrigatorios_pendentes=n_pend,
        obrigatorios_realizados=n_real,
        obrigatorios_ignorados=n_ign,
        pode_agendar=n_pend == 0,
        itens=itens_out,
        candidatos=candidatos,
    )


@router.get("/exames/{eid}/obrigatorios", response_model=ExamesObrigatoriosOut)
def listar_exames_obrigatorios(
    eid: int,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Complementares obrigatórios do pedido + outros pedidos do paciente
    (na fila ou aguardando resultado) que podem ser vinculados."""
    if not (bool(getattr(ator, "is_superuser", False)) or tem_tela(ator, "tfd_exames") or tem_tela(ator, "tfd") or tem_tela(ator, "tfd_medico") or tem_tela(ator, "tfd_fila_lancamento") or tem_tela(ator, "tfd_agenda") or tem_tela(ator, "lab_recepcao")):
        raise HTTPException(403, "Sem acesso à fila de solicitações")
    principal = _principal_obrigatorio(db, eid)
    return _montar_obrigatorios_out(db, principal)


@router.post("/exames/{eid}/obrigatorios", response_model=ExamesObrigatoriosOut, status_code=201)
def vincular_exame_obrigatorio(
    eid: int,
    data: ExameObrigatorioVincularIn,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Vincula outro pedido do mesmo paciente como complementar obrigatório."""
    _exigir_perm_editar_exame_tfd(ator)
    principal = _principal_obrigatorio(db, eid)
    from app.services.users import validar_acesso_tipo_fila_tfd

    validar_acesso_tipo_fila_tfd(db, ator, fila_id=principal.fila_id, tipo_fila_nome=principal.tipo_fila)
    if data.exame_obrigatorio_id == eid:
        raise HTTPException(400, "O pedido não pode ser obrigatório dele mesmo.")
    obrig = db.get(ExameFila, data.exame_obrigatorio_id)
    if not obrig or not obrig.ativo:
        raise HTTPException(404, "Pedido complementar não encontrado")
    if obrig.paciente_id != principal.paciente_id:
        raise HTTPException(400, "O exame complementar precisa ser de outro pedido do mesmo paciente.")
    if (obrig.status or "").strip().lower() not in _ex_obrig.STATUS_CANDIDATOS:
        raise HTTPException(
            400,
            f"Pedido complementar com status '{obrig.status}' não pode ser vinculado (use um pedido na fila, agendado, recepcionado ou realizado).",
        )
    _ex_obrig.vincular(
        db,
        principal=principal,
        obrigatorio=obrig,
        ator_nome=(ator.nome or ator.username or "Operador")[:120],
        observacao=data.observacao or "",
    )
    db.refresh(principal)
    return _montar_obrigatorios_out(db, principal)


@router.patch("/exames/{eid}/obrigatorios/{oid}/status", response_model=ExamesObrigatoriosOut)
def marcar_status_exame_obrigatorio(
    eid: int,
    oid: int,
    data: ExameObrigatorioStatusIn,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Marca um complementar como realizado, ignorado ou volta a pendente."""
    _exigir_perm_editar_exame_tfd(ator)
    principal = _principal_obrigatorio(db, eid)
    from app.services.users import validar_acesso_tipo_fila_tfd

    validar_acesso_tipo_fila_tfd(db, ator, fila_id=principal.fila_id, tipo_fila_nome=principal.tipo_fila)
    item = db.get(ExameObrigatorio, oid)
    if not item or item.exame_principal_id != eid:
        raise HTTPException(404, "Exame complementar não encontrado neste pedido")
    _ex_obrig.marcar_status(
        db,
        item,
        data.status,
        (ator.nome or ator.username or "Operador")[:120],
        data.observacao,
    )
    db.refresh(principal)
    return _montar_obrigatorios_out(db, principal)


@router.delete("/exames/{eid}/obrigatorios/{oid}", response_model=ExamesObrigatoriosOut)
def remover_exame_obrigatorio(
    eid: int,
    oid: int,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Desvincula o complementar (não exclui o pedido complementar)."""
    _exigir_perm_editar_exame_tfd(ator)
    principal = _principal_obrigatorio(db, eid)
    from app.services.users import validar_acesso_tipo_fila_tfd

    validar_acesso_tipo_fila_tfd(db, ator, fila_id=principal.fila_id, tipo_fila_nome=principal.tipo_fila)
    item = db.get(ExameObrigatorio, oid)
    if not item or item.exame_principal_id != eid:
        raise HTTPException(404, "Exame complementar não encontrado neste pedido")
    db.delete(item)
    db.commit()
    db.refresh(principal)
    return _montar_obrigatorios_out(db, principal)


@router.put("/exames/{eid}/prioridade", response_model=ExameOut)
def alterar_prioridade(
    eid: int, data: PrioridadeIn, db: Session = Depends(get_db), ator: User = Depends(get_current_user)
):
    """Alteração de prioridade pelo médico regulador ou médico envolvido (Painel Médico / Fila)."""
    if not (
        bool(getattr(ator, "is_superuser", False))
        or tem_tela(ator, "tfd_exames")
        or tem_tela(ator, "tfd_medico")
        or (tem_tela(ator, "tfd_fila_lancamento") and bool(getattr(ator, "medico_id", None)))
    ):
        raise HTTPException(403, "Sem acesso à fila de exames")
    obj = db.get(ExameFila, eid)
    if not obj or not obj.ativo:
        raise HTTPException(404, "Exame não encontrado")
    from app.services.users import validar_acesso_tipo_fila_tfd

    validar_acesso_tipo_fila_tfd(db, ator, fila_id=obj.fila_id, tipo_fila_nome=obj.tipo_fila)
    exige_ator_prioridade(db, ator, obj)
    obj.prioridade = data.prioridade
    obj.justificativa_prioridade = valida_justificativa(data.justificativa)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _com_posicao(db, [obj])[0]


@router.put("/exames/{eid}", response_model=ExameOut)
def atualizar_exame(
    eid: int, data: ExameUpdateIn, db: Session = Depends(get_db), ator: User = Depends(get_current_user)
):
    _exigir_perm_editar_exame_tfd(ator)
    motivo_cancel = (getattr(data, "motivo_cancelamento", "") or "").strip()
    if data.status == "cancelado" and not motivo_cancel:
        raise HTTPException(400, "Informe a justificativa do cancelamento.")
    obj = db.get(ExameFila, eid)
    if not obj or not obj.ativo:
        raise HTTPException(404, "Exame não encontrado")
    from app.services.users import validar_acesso_tipo_fila_tfd

    validar_acesso_tipo_fila_tfd(db, ator, fila_id=obj.fila_id, tipo_fila_nome=obj.tipo_fila)
    if getattr(data, "fila_id", None) is not None or (getattr(data, "tipo_fila", None) or "").strip():
        validar_acesso_tipo_fila_tfd(
            db,
            ator,
            fila_id=getattr(data, "fila_id", None),
            tipo_fila_nome=getattr(data, "tipo_fila", None),
        )
    token_atual = obj.public_token
    paciente_antigo = obj.paciente_id
    status_antigo_exame = (obj.status or "").strip().lower()
    data_antiga = obj.data_agendada
    exige_sem_retroativo(ator, data.data_pedido, data.data_pedido != obj.data_pedido)
    # Troca de prioridade: só o médico envolvido, com justificativa >= 12.
    if data.prioridade != (obj.prioridade or ""):
        exige_ator_prioridade(db, ator, obj)
        obj.justificativa_prioridade = valida_justificativa(data.justificativa_prioridade)
        obj.prioridade = data.prioridade
    elif (data.justificativa_prioridade or "").strip() and data.justificativa_prioridade.strip() != (obj.justificativa_prioridade or ""):
        exige_ator_prioridade(db, ator, obj)
        obj.justificativa_prioridade = valida_justificativa(data.justificativa_prioridade)
    for k, v in data.model_dump().items():
        if k in (
            "prioridade",
            "justificativa_prioridade",
            "medico_id",
            "unidade_saude_id",
            "motivo_cancelamento",
            "codigo_curto",
            "numero_pedido",
        ):
            continue
        setattr(obj, k, v)
    if not str(obj.tipo_fila or "").strip():
        obj.tipo_fila = "ELETIVO"
    obj.exame = _exame_sem_prefixo_duplicado(obj.exame, obj.codigo_procedimento)

    # Trava por categoria profissional: enfermagem não edita/agenda ultrassom obstétrico/morfológico.
    from app.services.restricoes_profissionais import validar_lancamento_tfd_por_cbo

    validar_lancamento_tfd_por_cbo(
        db,
        ator,
        exame=obj.exame,
        codigo_procedimento=obj.codigo_procedimento,
        tipo_fila=obj.tipo_fila,
        fila_id=obj.fila_id,
        medico_id=data.medico_id if data.medico_id is not None else obj.medico_id,
    )

    # Travas de unidade/médico do usuário também valem na edição (evita burlar o lançamento),
    # exceto quando o usuário possui permissão explícita para gerenciar lançamentos de terceiros.
    if not bool(getattr(ator, "gerenciar_lancamentos_terceiros", False)) and (
        data.medico_id is not None or (getattr(data, "medico_nome", "") or "").strip() or data.unidade_saude_id is not None
    ):
        from app.services.users import validar_trava_psf_usuario

        validar_trava_psf_usuario(
            db,
            ator,
            data.unidade_saude_id if data.unidade_saude_id is not None else obj.unidade_saude_id,
            data.medico_id if data.medico_id is not None else obj.medico_id,
            getattr(data, "medico_nome", "") or None,
        )

    novo_agendamento = data.data_agendada is not None and (
        data_antiga is None or data.data_agendada != data_antiga
    )
    if novo_agendamento:
        exige_sem_retroativo(ator, data.data_agendada, True)
    # Trava de exames complementares obrigatórios: com pendência, não agenda.
    agendando_agora = novo_agendamento or (
        data.status == "agendado"
        and status_antigo_exame not in ("agendado", "recepcionado", "realizado")
    )
    if agendando_agora:
        bloqueio = _ex_obrig.mensagem_bloqueio(db, obj.id)
        if bloqueio:
            raise HTTPException(400, bloqueio)
    if obj.data_agendada and obj.status in ("aguardando",):
        obj.status = "agendado"
    if novo_agendamento:
        mid = data.medico_id if data.medico_id is not None else obj.medico_id
        nome_livre = (getattr(data, "medico_nome", "") or "").strip()
        uid = data.unidade_saude_id if data.unidade_saude_id is not None else obj.unidade_saude_id
        if (not mid and not nome_livre) or not uid:
            raise HTTPException(400, "Agendamento exige médico e unidade de atendimento.")
        aplicar_medico_unidade_agendamento(db, obj, mid if not nome_livre else data.medico_id, nome_livre, uid)
    elif data.medico_id is not None or (getattr(data, "medico_nome", "") or "").strip() or data.unidade_saude_id is not None:
        mid = data.medico_id if data.medico_id is not None else obj.medico_id
        nome_livre = (getattr(data, "medico_nome", "") or "").strip()
        uid = data.unidade_saude_id if data.unidade_saude_id is not None else obj.unidade_saude_id
        if (mid or nome_livre) and uid:
            aplicar_medico_unidade_agendamento(db, obj, data.medico_id if nome_livre else mid, nome_livre, uid)
    obj.public_token = token_atual
    _garantir_token(obj)
    # Edição nunca cria um segundo número: se qualquer um dos campos vier no
    # payload (inclusive apenas codigo_curto, em clientes antigos), o mesmo
    # valor é replicado; sem payload, preserva o identificador já existente.
    codigo_payload = escolher_numero_pedido(
        getattr(data, "numero_pedido", ""),
        getattr(data, "codigo_curto", ""),
    )
    aplicar_numero_pedido(
        obj,
        numero_pedido=codigo_payload or None,
        db=db,
        gerar=True,
    )
    if data.status == "cancelado":
        import json as _json
        from app.models.audit import AuditLog

        agora = agora_local_naive()
        usuario_nome = (ator.nome or ator.username or "Operador")[:120]
        obj.motivo_remocao = motivo_cancel[:500]
        obj.removido_em = agora
        obj.removido_por = usuario_nome
        db.add(AuditLog(
            user_id=ator.id,
            user_name=usuario_nome,
            action="EXAM_CANCEL",
            entity="EXAM",
            entity_id=obj.id,
            details=_json.dumps({
                "evento": "cancelamento_agendamento",
                "motivo": motivo_cancel[:500],
                "exame": (obj.exame or "")[:80],
            }, ensure_ascii=False)[:2000],
            timestamp=agora,
        ))
    # Troca de paciente invalida os complementares (eram do paciente anterior).
    if paciente_antigo != obj.paciente_id:
        for vinculo in db.exec(
            select(ExameObrigatorio).where(ExameObrigatorio.exame_principal_id == obj.id)
        ).all():
            db.delete(vinculo)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    pac = db.get(Paciente, obj.paciente_id)

    if novo_agendamento and obj.data_agendada:
        try:
            from app.services.whatsapp import notificar_paciente_evento
            notificar_paciente_evento(db, "agendamento", obj, pac)
        except Exception:
            pass

    rank = _rank_por_grupo(db)
    pos, _, rotulo = rank.get(obj.id, (None, None, ""))
    _res_obrig = _ex_obrig.resumo_obrigatorios(db, [obj.id]).get(obj.id, {})
    return ExameOut(
        **obj.model_dump(),
        paciente_nome=pac.nome if pac else "",
        paciente_cpf=pac.cpf if pac else "",
        paciente_endereco=pac.endereco if pac else "",
        paciente_numero=pac.endereco_numero if pac else "",
        paciente_complemento=pac.complemento if pac else "",
        paciente_bairro=pac.bairro if pac else "",
        paciente_municipio=pac.municipio if pac else "",
        paciente_telefone=pac.telefone if pac else "",
        paciente_cns=pac.cns if pac else "",
        paciente_acs=pac.acs_nome if pac else "",
        paciente_nascimento=pac.nascimento if pac else None,
        motivo_cancelamento=obj.motivo_remocao or "",
        cancelado_em=obj.removido_em,
        cancelado_por=obj.removido_por or "",
        obrigatorios_total=_res_obrig.get("obrigatorios_total", 0),
        obrigatorios_pendentes=_res_obrig.get("obrigatorios_pendentes", 0),
        obrigatorios_pendentes_nomes=_res_obrig.get("obrigatorios_pendentes_nomes", []),
        pode_agendar=_res_obrig.get("pode_agendar", True),
        posicao=pos,
        grupo_fila=rotulo or "",
    )


class RecepcionarExameIn(BaseModel):
    cid_codigo: str | None = None
    cid_descricao: str | None = None


@router.post("/exames/{eid}/recepcionar", response_model=ExameOut)
def recepcionar_exame(
    eid: int,
    data: RecepcionarExameIn | None = None,
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_agenda", "editar")),
):
    """Check-in na recepção: agendado -> recepcionado (guarda status anterior).

    O CID é opcional: quando informado, fica registrado no atendimento.
    """
    from datetime import datetime

    obj = db.exec(select(ExameFila).where(ExameFila.id == eid).with_for_update()).first()
    if not obj or not obj.ativo:
        raise HTTPException(404, "Agendamento não encontrado")
    from app.services.users import validar_acesso_tipo_fila_tfd

    validar_acesso_tipo_fila_tfd(db, ator, fila_id=obj.fila_id, tipo_fila_nome=obj.tipo_fila)
    if (obj.status or "") != "agendado":
        raise HTTPException(400, f"Só agendados podem ser recepcionados (atual: {obj.status or '—'}).")

    cid_cod = (data.cid_codigo if data else None) or (obj.cid_codigo or "").strip()
    cid_desc = (data.cid_descricao if data else None) or (obj.cid_descricao or "").strip()
    if cid_cod:
        obj.cid_codigo = cid_cod[:10]
    if cid_desc:
        obj.cid_descricao = cid_desc[:255]

    obj.status_anterior = obj.status or ""
    obj.status = "recepcionado"
    obj.recepcionado_em = agora_local_naive()
    obj.recepcionado_por = (ator.nome or ator.username or "")[:120]
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _com_posicao(db, [obj])[0]


@router.post("/exames/{eid}/estornar-recepcao", response_model=ExameOut)
def estornar_recepcao_exame(
    eid: int, db: Session = Depends(get_db), ator: User = Depends(need_perm("tfd_agenda", "editar"))
):
    """Reverte a recepção lançada por engano, voltando ao status pré-recepção.

    Vale para quem ainda está "recepcionado" e para quem já teve desfecho
    (faltou/realizado/desistiu) com recepção registrada.
    """
    obj = db.exec(select(ExameFila).where(ExameFila.id == eid).with_for_update()).first()
    if not obj or not obj.ativo:
        raise HTTPException(404, "Agendamento não encontrado")
    from app.services.users import validar_acesso_tipo_fila_tfd

    validar_acesso_tipo_fila_tfd(db, ator, fila_id=obj.fila_id, tipo_fila_nome=obj.tipo_fila)
    status_atual = (obj.status or "").strip()
    # Estornável enquanto a recepção estiver registrada — inclusive após o
    # desfecho (faltou/realizado/desistiu), quando o status já não é mais
    # "recepcionado" (era isso que deixava o botão sempre desativado).
    # Cancelado fica de fora: cancelamento tem fluxo próprio de desfazer.
    if status_atual == "cancelado" or (
        status_atual != "recepcionado" and obj.recepcionado_em is None
    ):
        raise HTTPException(
            400,
            f"Só atendimentos recepcionados podem ter a recepção estornada (atual: {status_atual or '—'}).",
        )
    anterior = (obj.status_anterior or "").strip()
    obj.status = anterior if anterior in ("agendado", "aguardando") else "agendado"
    obj.status_anterior = ""
    obj.recepcionado_em = None
    obj.recepcionado_por = ""
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _com_posicao(db, [obj])[0]


def _eh_usuario_tfd(ator: User) -> bool:
    """Usuário do TFD: superuser ou qualquer tela ``tfd``/``tfd_*`` concedida."""
    if bool(getattr(ator, "is_superuser", False)):
        return True
    from app.services.permissoes import telas_list

    return any(t == "tfd" or t.startswith("tfd_") for t in telas_list(ator))


class PedidoFisicoRecebidoIn(BaseModel):
    recebido: bool


@router.post("/exames/{eid}/pedido-fisico-recebido", response_model=ExameOut)
def marcar_pedido_fisico_recebido(
    eid: int,
    data: PedidoFisicoRecebidoIn,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Marca/desmarca que o pedido em papel já chegou à sala do TFD.

    Controle local (PSF x TFD) dos físicos: não muda o status na fila.
    Restrito a usuário TFD — quem só consulta o relatório não marca.
    """
    if not _eh_usuario_tfd(ator):
        raise HTTPException(403, "Apenas usuários do TFD podem marcar o recebimento do pedido físico.")
    from datetime import datetime

    obj = db.exec(select(ExameFila).where(ExameFila.id == eid).with_for_update()).first()
    if not obj or not obj.ativo:
        raise HTTPException(404, "Lançamento não encontrado")
    from app.services.users import validar_acesso_tipo_fila_tfd

    validar_acesso_tipo_fila_tfd(db, ator, fila_id=obj.fila_id, tipo_fila_nome=obj.tipo_fila)
    if data.recebido:
        obj.pedido_fisico_recebido_em = agora_local_naive()
        obj.pedido_fisico_recebido_por = (ator.nome or ator.username or "")[:120]
    else:
        obj.pedido_fisico_recebido_em = None
        obj.pedido_fisico_recebido_por = ""
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _com_posicao(db, [obj])[0]


class AtendimentoStatusIn(BaseModel):
    status: str
    resultado: str = ""
    motivo_cancelamento: str = Field(default="", max_length=500)
    # Só com status="cancelado": cancela o agendamento mas devolve o pedido
    # à fila de espera (aguardando, sem data/hora) em vez de cancelar o pedido.
    devolver_para_fila: bool = False


@router.post("/exames/{eid}/atendimento-status", response_model=ExameOut)
def definir_status_atendimento(
    eid: int, data: AtendimentoStatusIn, db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_agenda", "editar")),
):
    """Gestão do atendimento: faltou | realizado (+resultado) | cancelado | desistiu.

    Aceita a partir de agendado/recepcionado. O texto de ``resultado`` guarda
    o laudo (realizado) e a justificativa da falta (faltou). Motivo obrigatório
    ao cancelar. Com ``devolver_para_fila``, o cancelamento do agendamento
    devolve o pedido à fila (aguardando, sem data) em vez de cancelá-lo.
    ``status="agendado"`` desfaz uma falta lançada por engano (faltou -> agendado,
    limpando justificativa e registro de recepção).
    """
    alvo = (data.status or "").strip().lower()
    if alvo in ("desistencia", "desistir"):
        alvo = "desistiu"
    if alvo not in ("faltou", "realizado", "cancelado", "desistiu", "agendado"):
        raise HTTPException(400, "Status inválido (use faltou, realizado, cancelado, desistiu ou agendado).")
    if data.devolver_para_fila and alvo != "cancelado":
        raise HTTPException(400, "Devolver para a fila só vale ao cancelar o agendamento.")
    motivo_cancel = (data.motivo_cancelamento or "").strip()
    if alvo == "cancelado" and not motivo_cancel:
        raise HTTPException(400, "Informe a justificativa do cancelamento.")
    obj = db.exec(select(ExameFila).where(ExameFila.id == eid).with_for_update()).first()
    if not obj or not obj.ativo:
        raise HTTPException(404, "Agendamento não encontrado")
    from app.services.users import validar_acesso_tipo_fila_tfd

    validar_acesso_tipo_fila_tfd(db, ator, fila_id=obj.fila_id, tipo_fila_nome=obj.tipo_fila)
    if alvo == "agendado":
        # Desfazer falta: só quem está "faltou" volta para agendado.
        if (obj.status or "") != "faltou":
            raise HTTPException(400, f"Só uma falta lançada pode ser desfeita (atual: {obj.status or '—'}).")
        _bloqueio = _ex_obrig.mensagem_bloqueio(db, obj.id)
        if _bloqueio:
            raise HTTPException(400, _bloqueio)
    elif (obj.status or "") not in ("agendado", "recepcionado"):
        raise HTTPException(400, f"Só agendados/recepcionados mudam de status (atual: {obj.status or '—'}).")
    if alvo in ("realizado", "faltou"):
        # realizado: laudo/resultado; faltou: justificativa da ausência.
        texto = (data.resultado or "").strip()
        obj.resultado = texto[:2000] if texto else ""
    obj.status_anterior = obj.status or ""
    status_antes = obj.status_anterior
    obj.status = alvo
    if alvo == "agendado":
        # Falta desfeita: limpa justificativa e recepção, volta a aguardar atendimento.
        obj.resultado = ""
        obj.recepcionado_em = None
        obj.recepcionado_por = ""
        obj.status_anterior = ""
    if alvo == "cancelado":
        import json as _json
        from app.models.audit import AuditLog

        agora = agora_local_naive()
        usuario_nome = (ator.nome or ator.username or "Operador")[:120]
        if data.devolver_para_fila:
            # Cancela o agendamento, mas o pedido volta à fila de espera:
            # sem data/hora e sem recepção registrada (não é remoção).
            obj.status = "aguardando"
            obj.data_agendada = None
            obj.hora_agendada = ""
            obj.recepcionado_em = None
            obj.recepcionado_por = ""
            obj.status_anterior = ""
            evento = "cancelamento_devolvido_fila"
        else:
            evento = "cancelamento_agendamento"
            obj.motivo_remocao = motivo_cancel[:500]
            obj.removido_em = agora
            obj.removido_por = usuario_nome
        db.add(AuditLog(
            user_id=ator.id,
            user_name=usuario_nome,
            action="EXAM_CANCEL",
            entity="EXAM",
            entity_id=obj.id,
            details=_json.dumps({
                "evento": evento,
                "motivo": motivo_cancel[:500],
                "status_anterior": status_antes,
                "exame": (obj.exame or "")[:80],
            }, ensure_ascii=False)[:2000],
            timestamp=agora,
        ))
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _com_posicao(db, [obj])[0]


class RecepcionarLoteItem(BaseModel):
    id: int
    cid_codigo: str | None = None
    cid_descricao: str | None = None


class ExameIdsIn(BaseModel):
    ids: list[int] = Field(default_factory=list)
    itens: list[RecepcionarLoteItem] = Field(default_factory=list)
    cids: dict[str, str] = Field(default_factory=dict)


class AtendimentoStatusLoteIn(BaseModel):
    # 500 era baixo: selecionar mais que isso (ex.: dia inteiro) retornava 422.
    # A tela agora fraciona em lotes de 200, mas a API aceita até 2000.
    ids: list[int] = Field(min_length=1, max_length=2000)
    status: str
    resultado: str = ""
    motivo_cancelamento: str = Field(default="", max_length=500)
    # Só com status="cancelado": devolve todos à fila de espera (aguardando).
    devolver_para_fila: bool = False


@router.post("/exames/recepcionar-lote")
def recepcionar_exames_lote(
    data: ExameIdsIn,
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_agenda", "editar")),
):
    """Recepção em lote: marca múltiplos exames/consultas agendados como recepcionados.

    O CID é opcional; quando enviado por item, fica registrado no atendimento.
    """
    from datetime import datetime

    ids_set = set(data.ids)
    itens_map = {item.id: item for item in data.itens}
    ids_set.update(itens_map.keys())
    ids = sorted(ids_set)
    if not ids:
        raise HTTPException(400, "Nenhum atendimento informado para recepção.")

    objs = list(db.exec(select(ExameFila).where(ExameFila.id.in_(ids), ExameFila.ativo == True)).all())

    atualizados = 0
    agora = agora_local_naive()
    nome_ator = (ator.nome or ator.username or "")[:120]
    for obj in objs:
        if (obj.status or "") in ("agendado", "aguardando"):
            item_info = itens_map.get(obj.id)
            cid_env = (item_info.cid_codigo if item_info else None) or data.cids.get(str(obj.id)) or data.cids.get(obj.id)
            cid_desc = (item_info.cid_descricao if item_info else None)
            if cid_env:
                obj.cid_codigo = str(cid_env).strip()[:10]
            if cid_desc:
                obj.cid_descricao = str(cid_desc).strip()[:255]

            obj.status_anterior = obj.status or ""
            obj.status = "recepcionado"
            obj.recepcionado_em = agora
            obj.recepcionado_por = nome_ator
            db.add(obj)
            atualizados += 1
    db.commit()
    return {"ok": True, "atualizados": atualizados, "total": len(ids)}


@router.post("/exames/atendimento-status-lote")
def definir_status_atendimento_lote(
    data: AtendimentoStatusLoteIn,
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_agenda", "editar")),
):
    """Define desfecho do atendimento em lote (realizado, faltou, cancelado, desistiu).

    Com ``devolver_para_fila`` (só no cancelamento), todos voltam à fila de
    espera (aguardando, sem data) em vez de ficarem cancelados.
    """
    alvo = (data.status or "").strip().lower()
    if alvo in ("desistencia", "desistir"):
        alvo = "desistiu"
    if alvo not in ("realizado", "faltou", "cancelado", "desistiu"):
        raise HTTPException(400, "Status inválido (use realizado, faltou, cancelado ou desistiu).")
    if data.devolver_para_fila and alvo != "cancelado":
        raise HTTPException(400, "Devolver para a fila só vale ao cancelar o agendamento.")
    motivo_cancel = (data.motivo_cancelamento or "").strip()
    if alvo == "cancelado" and not motivo_cancel:
        raise HTTPException(400, "Informe a justificativa do cancelamento.")
    ids = sorted(set(data.ids))
    objs = list(db.exec(select(ExameFila).where(ExameFila.id.in_(ids), ExameFila.ativo == True)).all())
    atualizados = 0
    agora = agora_local_naive() if alvo == "cancelado" else None
    usuario_nome = (ator.nome or ator.username or "Operador")[:120]
    for obj in objs:
        if (obj.status or "") in ("agendado", "recepcionado"):
            obj.status_anterior = obj.status or ""
            obj.status = alvo
            if alvo in ("realizado", "faltou") and data.resultado:
                # realizado: laudo; faltou: justificativa da ausência aplicada a todos.
                obj.resultado = data.resultado[:2000]
            if alvo == "cancelado":
                import json as _json
                from app.models.audit import AuditLog

                status_antes = obj.status_anterior
                if data.devolver_para_fila:
                    # Volta à fila de espera: sem data/hora e sem recepção.
                    obj.status = "aguardando"
                    obj.data_agendada = None
                    obj.hora_agendada = ""
                    obj.recepcionado_em = None
                    obj.recepcionado_por = ""
                    obj.status_anterior = ""
                    evento = "cancelamento_devolvido_fila_lote"
                else:
                    evento = "cancelamento_agendamento_lote"
                    obj.motivo_remocao = motivo_cancel[:500]
                    obj.removido_em = agora
                    obj.removido_por = usuario_nome
                db.add(AuditLog(
                    user_id=ator.id,
                    user_name=usuario_nome,
                    action="EXAM_CANCEL",
                    entity="EXAM",
                    entity_id=obj.id,
                    details=_json.dumps({
                        "evento": evento,
                        "motivo": motivo_cancel[:500],
                        "status_anterior": status_antes,
                        "exame": (obj.exame or "")[:80],
                    }, ensure_ascii=False)[:2000],
                    timestamp=agora,
                ))
            db.add(obj)
            atualizados += 1
    db.commit()
    return {"ok": True, "atualizados": atualizados, "total": len(ids)}


@router.get("/relatorios/agendados")
def obter_relatorio_agendados(
    data_de: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    data_ate: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    unidade_id: int | None = Query(default=None),
    medico_id: int | None = Query(default=None),
    status_: str | None = Query(default=None, alias="status"),
    tipo_fila: str = Query(default="", max_length=80),
    procedimento: str = Query(default="", max_length=150),
    segmentacao: str = Query(default="", max_length=50),
    escopo: str = Query(default="agendados", max_length=50),
    pedido_fisico: str = Query(default="", max_length=20),
    q: str = Query(default="", max_length=80),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=100000),
    db: Session = Depends(get_db),
    ator: User = Depends(need_any_perm("tfd_agenda", "tfd_relatorio_agendados", "tfd_exames", "tfd")),
):
    """Relatório detalhado de agendamentos e solicitações com métricas de resultados, absenteísmo e segmentação.

    ``pedido_fisico``: "recebido" (papel já no TFD), "pendente" (ainda no PSF) ou "" (todos).
    """
    esc = (escopo or "").lower() if isinstance(escopo, str) else "agendados"
    if esc == "fila":
        # Apenas solicitações em espera na fila
        filtros = [ExameFila.ativo == True, ExameFila.status.in_(["aguardando", "pendente_conferencia", "regulado"])]
        if isinstance(data_de, str) and data_de:
            try:
                filtros.append(ExameFila.data_pedido >= date.fromisoformat(data_de))
            except Exception:
                pass
        if isinstance(data_ate, str) and data_ate:
            try:
                filtros.append(ExameFila.data_pedido <= date.fromisoformat(data_ate))
            except Exception:
                pass
    elif esc == "todos":
        # Todos: Fila e Agendamentos no período
        filtros = [ExameFila.ativo == True]
        if isinstance(data_de, str) and data_de:
            try:
                d_obj = date.fromisoformat(data_de)
                filtros.append(or_(ExameFila.data_agendada >= d_obj, ExameFila.data_pedido >= d_obj))
            except Exception:
                pass
        if isinstance(data_ate, str) and data_ate:
            try:
                d_obj = date.fromisoformat(data_ate)
                filtros.append(or_(ExameFila.data_agendada <= d_obj, ExameFila.data_pedido <= d_obj))
            except Exception:
                pass
    else:
        # Padrão: Agendados
        filtros = [ExameFila.ativo == True, ExameFila.data_agendada.isnot(None)]
        if isinstance(data_de, str) and data_de:
            try:
                filtros.append(ExameFila.data_agendada >= date.fromisoformat(data_de))
            except Exception:
                pass
        if isinstance(data_ate, str) and data_ate:
            try:
                filtros.append(ExameFila.data_agendada <= date.fromisoformat(data_ate))
            except Exception:
                pass

    if isinstance(unidade_id, int):
        filtros.append(ExameFila.unidade_saude_id == unidade_id)
    if isinstance(medico_id, int):
        filtros.append(ExameFila.medico_id == medico_id)
    if isinstance(status_, str) and status_:
        st_clean = status_.strip()
        if st_clean == "fora_da_fila":
            filtros.append(ExameFila.status.in_(["agendado", "realizado", "cancelado", "recepcionado", "faltou", "desistiu"]))
        else:
            filtros.append(ExameFila.status == st_clean)
    if isinstance(tipo_fila, str) and tipo_fila.strip():
        filtros.append(ilike_sem_acento(db, ExameFila.tipo_fila, tipo_fila.strip()))
    if isinstance(procedimento, str) and procedimento.strip():
        filtros.append(ilike_sem_acento(db, ExameFila.exame, procedimento.strip()))

    # Pedido físico (papel): já recebido na sala do TFD x ainda no PSF.
    if isinstance(pedido_fisico, str) and pedido_fisico.strip().lower() == "recebido":
        filtros.append(ExameFila.pedido_fisico_recebido_em.isnot(None))
    elif isinstance(pedido_fisico, str) and pedido_fisico.strip().lower() == "pendente":
        filtros.append(ExameFila.pedido_fisico_recebido_em.is_(None))  # noqa: E711

    # Segmentação: Consultas Especializadas vs. Exames Especializados (Item 6)
    seg = (segmentacao or "").lower() if isinstance(segmentacao, str) else ""
    if seg in ("consultas", "consulta"):
        # Consulta especializada/retorno/avaliação: tipo, procedimento genérico
        # de consulta (030101%) ou texto do exame. NÃO usar especialidade
        # preenchida — exames também a têm e entravam como consulta.
        filtros.append(
            or_(
                ExameFila.tipo_fila.ilike("%CONSULTA%"),
                ExameFila.tipo_fila.ilike("%AVALIACAO%"),
                ExameFila.codigo_procedimento.like("030101%"),
                ExameFila.exame.ilike("%CONSULTA%"),
            )
        )
    elif seg in ("exames", "exame"):
        filtros.append(
            and_(
                ~ExameFila.tipo_fila.ilike("%CONSULTA%"),
                ~ExameFila.exame.ilike("%CONSULTA%"),
            )
        )

    stmt = select(ExameFila).where(*filtros).order_by(
        case((ExameFila.data_agendada != None, ExameFila.data_agendada), else_=ExameFila.data_pedido).desc(),
        ExameFila.hora_agendada.asc(),
    )
    todos = list(db.exec(stmt).all())

    if isinstance(q, str) and q.strip():
        termo = normalizar_busca(q)
        filtrados = []
        for e in todos:
            pac = db.get(Paciente, e.paciente_id)
            if pac and (
                termo in normalizar_busca(pac.nome)
                or termo in normalizar_busca(pac.cpf)
                or termo in normalizar_busca(pac.cns)
            ):
                filtrados.append(e)
            elif (
                termo in normalizar_busca(e.paciente_nome)
                or termo in normalizar_busca(e.exame)
            ):
                filtrados.append(e)
        todos = filtrados

    total = len(todos)
    agendados = sum(1 for e in todos if e.status == "agendado")
    recepcionados = sum(1 for e in todos if e.status == "recepcionado")
    realizados = sum(1 for e in todos if e.status == "realizado")
    faltaram = sum(1 for e in todos if e.status == "faltou")
    cancelados = sum(1 for e in todos if e.status == "cancelado")
    pedido_fisico_recebidos = sum(1 for e in todos if e.pedido_fisico_recebido_em is not None)

    taxa_comparecimento = round(((recepcionados + realizados) / total) * 100, 1) if total > 0 else 0.0
    taxa_absenteismo = round((faltaram / total) * 100, 1) if total > 0 else 0.0

    limite = limit if isinstance(limit, int) and limit > 0 else 100
    pagina = page if isinstance(page, int) and page > 0 else 1

    offset = (pagina - 1) * limite
    itens_pagina = todos[offset:offset + limite]

    pac_cache: dict[int, Paciente | None] = {}
    itens_out = []
    for e in itens_pagina:
        if e.paciente_id not in pac_cache:
            pac_cache[e.paciente_id] = db.get(Paciente, e.paciente_id)
        pac = pac_cache[e.paciente_id]
        itens_out.append({
            "id": e.id,
            "codigo_curto": e.codigo_curto or gerar_exame_curto_aleatorio(None, e.id),
            "paciente_id": e.paciente_id,
            "paciente_nome": pac.nome if pac else e.paciente_nome,
            "paciente_cpf": pac.cpf if pac else "",
            "paciente_cns": pac.cns if pac else "",
            "paciente_telefone": pac.telefone if pac else "",
            "data_pedido": str(e.data_pedido or ""),
            "data_agendada": str(e.data_agendada or ""),
            "hora_agendada": e.hora_agendada or "",
            "exame": e.exame or "",
            "tipo_fila": e.tipo_fila or "",
            "fila_id": e.fila_id,
            "codigo_procedimento": e.codigo_procedimento or "",
            "codigo_especialidade": e.codigo_especialidade or "",
            "nome_especialidade": e.nome_especialidade or "",
            "especialidade": e.especialidade or e.nome_especialidade or "",
            "justificativa": e.justificativa or "",
            "destino": e.destino or "",
            "observacoes": e.observacoes or "",
            "cid_codigo": e.cid_codigo or "",
            "cid_descricao": e.cid_descricao or "",
            "unidade_saude_id": e.unidade_saude_id,
            "unidade_nome": e.unidade_nome or "",
            "medico_id": e.medico_id,
            "medico_nome": e.medico_nome or "",
            "criado_por": e.criado_por or "",
            "status": e.status or "agendado",
            "prioridade": e.prioridade or "rotina",
            "resultado": e.resultado or "",
            "recepcionado_em": e.recepcionado_em.strftime("%d/%m/%Y %H:%M") if e.recepcionado_em else None,
            "recepcionado_por": e.recepcionado_por or "",
            "pedido_fisico_recebido_em": (
                e.pedido_fisico_recebido_em.strftime("%d/%m/%Y %H:%M") if e.pedido_fisico_recebido_em else None
            ),
            "pedido_fisico_recebido_por": e.pedido_fisico_recebido_por or "",
        })

    pages = max(1, (total + limite - 1) // limite)
    return {
        "metricas": {
            "total": total,
            "agendados": agendados,
            "recepcionados": recepcionados,
            "realizados": realizados,
            "faltaram": faltaram,
            "faltas": faltaram,
            "cancelados": cancelados,
            "pedido_fisico_recebidos": pedido_fisico_recebidos,
            "pedido_fisico_pendentes": total - pedido_fisico_recebidos,
            "taxa_comparecimento": taxa_comparecimento,
            "comparecimento_pct": taxa_comparecimento,
            "taxa_absenteismo": taxa_absenteismo,
            "absenteismo_pct": taxa_absenteismo,
        },
        "itens": itens_out,
        "total": total,
        "page": page,
        "pages": pages,
    }


@router.get("/relatorios/agendados/exportar")
def exportar_relatorio_agendados(
    data_de: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    data_ate: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    unidade_id: int | None = Query(default=None),
    medico_id: int | None = Query(default=None),
    status_: str | None = Query(default=None, alias="status"),
    tipo_fila: str = Query(default="", max_length=80),
    procedimento: str = Query(default="", max_length=150),
    segmentacao: str = Query(default="", max_length=50),
    escopo: str = Query(default="agendados", max_length=50),
    pedido_fisico: str = Query(default="", max_length=20),
    q: str = Query(default="", max_length=80),
    db: Session = Depends(get_db),
    ator: User = Depends(need_any_perm("tfd_agenda", "tfd_relatorio_agendados", "tfd_exames", "tfd")),
):
    """Exporta o relatório gerencial de agendados para planilha Excel (.xlsx)."""
    from app.services.export_xlsx import resposta_xlsx
    from app.core.audit import registrar_log_exportacao

    dados = obter_relatorio_agendados(
        data_de=data_de, data_ate=data_ate, unidade_id=unidade_id,
        medico_id=medico_id, status_=status_, tipo_fila=tipo_fila,
        procedimento=procedimento,
        segmentacao=segmentacao, escopo=escopo,
        pedido_fisico=pedido_fisico,
        q=q, page=1, limit=100000, db=db, ator=ator
    )
    itens = dados["itens"]
    for item in itens:
        if not item.get("criado_por"):
            item["criado_por"] = "Importação / Sistema"

    cols = [
        {"chave": "codigo_curto", "rotulo": "ID Pedido", "largura": 12},
        {"chave": "data_agendada", "rotulo": "Data Agendada", "largura": 14},
        {"chave": "hora_agendada", "rotulo": "Horário", "largura": 10},
        {"chave": "paciente_nome", "rotulo": "Paciente", "largura": 32},
        {"chave": "paciente_cpf", "rotulo": "CPF", "largura": 15},
        {"chave": "paciente_cns", "rotulo": "Cartão SUS", "largura": 18},
        {"chave": "paciente_telefone", "rotulo": "Telefone", "largura": 16},
        {"chave": "exame", "rotulo": "Procedimento / Exame", "largura": 30},
        {"chave": "tipo_fila", "rotulo": "Tipo de Serviço", "largura": 22},
        {"chave": "especialidade", "rotulo": "Especialidade", "largura": 22},
        {"chave": "nome_especialidade", "rotulo": "Nome da Especialidade", "largura": 30},
        {"chave": "codigo_especialidade", "rotulo": "CBO", "largura": 12},
        {"chave": "codigo_procedimento", "rotulo": "Código do Procedimento", "largura": 18},
        {"chave": "unidade_nome", "rotulo": "Unidade / PSF", "largura": 24},
        {"chave": "medico_nome", "rotulo": "Médico(a)", "largura": 24},
        {"chave": "criado_por", "rotulo": "Usuário que Marcou", "largura": 26},
        {"chave": "status", "rotulo": "Status", "largura": 14},
        {"chave": "prioridade", "rotulo": "Prioridade", "largura": 12},
        {"chave": "resultado", "rotulo": "Resultado / Desfecho", "largura": 35},
        {"chave": "recepcionado_em", "rotulo": "Recepcionado Em", "largura": 18},
        {"chave": "recepcionado_por", "rotulo": "Recepcionado Por", "largura": 20},
    ]

    titulo = f"Relatório de Solicitações ({data_de or 'Geral'} a {data_ate or 'Geral'})"
    registrar_log_exportacao(
        modulo="tfd_relatorio_agendados",
        titulo=titulo,
        usuario_id=ator.id,
        usuario_nome=ator.nome or ator.username,
        total_linhas=len(itens),
        filtros={"data_de": data_de, "data_ate": data_ate, "status": status_, "unidade_id": unidade_id},
    )

    return resposta_xlsx(
        titulo,
        ator.nome or ator.username,
        cols,
        itens,
        "relatorio_agendados",
    )


@router.delete("/exames/{eid}", status_code=status.HTTP_204_NO_CONTENT)
def excluir_exame(
    eid: int,
    motivo: str = Query(default="", max_length=500),
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Remoção/cancelamento da fila com soft delete: preserva o registro + timeline do paciente.

    Permite cancelamento pelo próprio criador (enquanto pendente na fila) ou por
    usuário com permissão `editar`/`excluir` em `tfd_exames`/`tfd_agenda`, bloqueando
    pedidos já realizados/faturados e exigindo motivo.
    """
    from datetime import datetime

    import json as _json

    from app.models.audit import AuditLog

    obj = db.get(ExameFila, eid)
    if not obj or not obj.ativo:
        raise HTTPException(404, "Exame não encontrado")
    from app.services.users import validar_acesso_tipo_fila_tfd

    validar_acesso_tipo_fila_tfd(db, ator, fila_id=obj.fila_id, tipo_fila_nome=obj.tipo_fila)
    pode_cancelar_pedido(
        ator,
        obj,
        telas_gestao=("tfd_exames", "tfd_agenda"),
        telas_criador=("tfd_fila_lancamento",),
        status_pendentes_criador=frozenset({"aguardando", "pendente", "na_fila", ""}),
    )
    motivo_limpo = (motivo or "").strip()
    if not motivo_limpo:
        raise HTTPException(400, "Informe o motivo da remoção da fila.")
    agora = agora_local_naive()
    perfil = (
        "Superuser" if bool(getattr(ator, "is_superuser", False))
        else ("Médico" if tem_tela(ator, "tfd_medico") else "Operador")
    )
    obj.status_anterior = obj.status or ""
    obj.status = "cancelado"
    obj.ativo = False
    obj.motivo_remocao = motivo_limpo[:500]
    obj.removido_em = agora
    obj.removido_por = f"{ator.nome or ator.username} ({perfil})"[:120]
    db.add(obj)
    db.add(AuditLog(
        user_id=ator.id,
        user_name=(ator.nome or ator.username or "")[:120],
        action="EXAM_REMOVE",
        entity="EXAM",
        entity_id=obj.id,
        details=_json.dumps({
            "evento": "remocao_fila",
            "exame": (obj.exame or "")[:80],
            "status_anterior": obj.status or "",
            "motivo": motivo_limpo[:500],
            "perfil": perfil,
            "removido_em": agora.strftime("%d/%m/%Y %H:%M:%S"),
        }, ensure_ascii=False)[:2000],
        timestamp=agora,
    ))
    db.commit()


@router.post("/exames/{eid}/reativar", response_model=ExameOut)
def reativar_exame(
    eid: int,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Devolve à fila um pedido cancelado (soft delete), preservando a auditoria.

    O cancelamento mantém o registro com ``ativo=False`` para histórico. Este
    endpoint desfaz o soft delete e recoloca o pedido como ``aguardando``,
    sem apagar o motivo anterior do AuditLog.
    """
    _exigir_perm_editar_exame_tfd(ator)
    obj = db.get(ExameFila, eid)
    if not obj:
        raise HTTPException(404, "Exame não encontrado")
    if obj.ativo and (obj.status or "").strip().lower() != "cancelado":
        raise HTTPException(400, "Este pedido não está cancelado.")
    from app.services.users import validar_acesso_tipo_fila_tfd

    validar_acesso_tipo_fila_tfd(
        db, ator, fila_id=obj.fila_id, tipo_fila_nome=obj.tipo_fila
    )

    import json as _json
    from app.models.audit import AuditLog

    agora = agora_local_naive()
    usuario_nome = (ator.nome or ator.username or "Operador")[:120]
    motivo_anterior = (obj.motivo_remocao or "").strip()
    status_anterior = obj.status or ""
    obj.ativo = True
    obj.status = "aguardando"
    obj.status_anterior = ""
    obj.motivo_remocao = ""
    obj.removido_em = None
    obj.removido_por = ""
    db.add(obj)
    db.add(AuditLog(
        user_id=ator.id,
        user_name=usuario_nome,
        action="EXAM_REACTIVATE",
        entity="EXAM",
        entity_id=obj.id,
        details=_json.dumps({
            "evento": "reativacao_fila",
            "exame": (obj.exame or "")[:80],
            "status_anterior": status_anterior,
            "motivo_cancelamento_anterior": motivo_anterior[:500],
            "reativado_em": agora.strftime("%d/%m/%Y %H:%M:%S"),
        }, ensure_ascii=False)[:2000],
        timestamp=agora,
    ))
    db.commit()
    db.refresh(obj)
    return _com_posicao(db, [obj])[0]


@router.post("/exames/{eid}/regenerar-token", response_model=ExameOut)
def regenerar_token(eid: int, db: Session = Depends(get_db), _=Depends(need_perm("tfd_exames", "criar"))):
    import secrets

    obj = db.get(ExameFila, eid)
    if not obj or not obj.ativo:
        raise HTTPException(404, "Exame não encontrado")
    obj.public_token = secrets.token_urlsafe(24)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _com_posicao(db, [obj])[0]


def _responsavel_exame_tfd(db: Session, exame: ExameFila) -> str:
    """Quem incluiu/agendou o pedido, com resgate pelo log em registros legados.

    Muitos pedidos importados ficaram com ``criado_por`` vazio; o nome do
    operador existe no audit log da inclusão/agendamento. Sem isso o comprovante
    mostrava apenas "Regulação Municipal".
    """
    nome = (getattr(exame, "criado_por", "") or "").strip()
    if nome:
        return nome
    if not getattr(exame, "id", None):
        return ""
    try:
        from app.models.audit import AuditLog

        log = db.exec(
            select(AuditLog)
            .where(
                AuditLog.entity == "EXAM",
                AuditLog.entity_id == exame.id,
                AuditLog.action.in_(["EXAM_CREATE", "EXAM_UPDATE"]),
            )
            .order_by(AuditLog.timestamp.asc(), AuditLog.id.asc())
        ).first()
        if log and (log.user_name or "").strip():
            return log.user_name.strip()
    except Exception:
        pass
    return ""


def gerar_dados_comprovante_tfd(db: Session, exame: ExameFila) -> dict:
    from app.services.lab_fase6 import determinar_preparo
    from app.services.lab_preparo import obter_preparo_exame

    # Busca exames irmãos do mesmo pedido (solicitação) para unificar
    irmaos: list[ExameFila] = []
    if exame.numero_pedido:
        irmaos = db.exec(
            select(ExameFila).where(
                ExameFila.numero_pedido == exame.numero_pedido,
                ExameFila.ativo == True,
            )
        ).all()
    elif exame.paciente_id and exame.data_pedido:
        query = select(ExameFila).where(
            ExameFila.paciente_id == exame.paciente_id,
            ExameFila.data_pedido == exame.data_pedido,
            ExameFila.ativo == True,
        )
        if exame.unidade_saude_id:
            query = query.where(ExameFila.unidade_saude_id == exame.unidade_saude_id)
        irmaos = db.exec(query).all()

    exames_pedido = irmaos if irmaos else [exame]
    if not any(e.id == exame.id for e in exames_pedido):
        exames_pedido.insert(0, exame)

    pac = db.get(Paciente, exame.paciente_id)

    def _eh_lab_item(e: ExameFila) -> bool:
        tf = (getattr(e, "tipo_fila", "") or "").upper()
        if tf in ("LAB", "LABORATORIO", "EXAMES LABORATORIAIS", "SANGUE", "EXAMES DE SANGUE"):
            return True
        c = (getattr(e, "codigo_procedimento", "") or "").strip()
        if c.startswith("0202"):
            return True
        n = (getattr(e, "exame", "") or "").upper()
        palavras = (
            "HEMOGRAMA", "GLICOSE", "COLESTEROL", "TRIGLICER", "UREIA", "CREATININA",
            "COAGULOGRAMA", "TSH", "PSA", "TGO", "TGP", "LIPIDOGRAMA", "ACIDO URICO",
            "EAS", "URINA", "FEZES", "PARASITOLOGICO", "BILIRRUBINA", "INSULINA",
            "PROLACTINA", "FERRITINA", "SOROLOGIA", "SANGUE"
        )
        return any(p in n for p in palavras)

    eh_laboratorial = any(_eh_lab_item(e) for e in exames_pedido)

    itens = []
    nomes_procs = []
    for idx, e in enumerate(exames_pedido, 1):
        codigo = e.codigo_procedimento or ""
        nome = e.exame or ""
        if " · " in nome:
            parts = nome.split(" · ", 1)
            if not codigo:
                codigo = parts[0]
            nome = parts[1]
        nomes_procs.append(nome)
        p_info = obter_preparo_exame(nome) if _eh_lab_item(e) else {}
        itens.append({
            "id": e.id,
            "solicitacao_id": exame.id,
            "sigtap_id": e.id,
            "quantidade": 1,
            "status_auditoria": e.status,
            "observacao": e.observacoes or "",
            "procedimento_codigo": codigo,
            "procedimento_descricao": nome,
            "preparo_especifico": p_info.get("badge", "") if _eh_lab_item(e) else "",
        })

    status_norm = (getattr(exame, "status", "") or "aguardando").strip().lower()
    eh_cancelado = status_norm in {"cancelado", "cancelada", "desistiu", "recusado"}
    eh_na_fila = status_norm in {"aguardando", "na_fila", "pendente", "fila"}
    eh_realizado = status_norm in {"realizado", "realizada", "coletado", "concluido", "concluida", "compareceu"}
    eh_agendado = bool(exame.data_agendada) and not eh_cancelado and not eh_na_fila

    # Exames de sangue agendados podem exibir preparo apenas quando efetivamente agendados e ainda não realizados/cancelados
    exige_preparo_out = bool(eh_laboratorial and eh_agendado and not eh_realizado and status_norm != "faltou")

    if exige_preparo_out:
        jejum_h, prep_itens, orient_gerais = determinar_preparo(nomes_procs)
    elif eh_na_fila or (not eh_agendado and not eh_cancelado and not eh_realizado):
        jejum_h, prep_itens = "", []
        orient_gerais = [
            "Este comprovante confirma o registro da solicitação na Fila Municipal de Espera.",
            "A solicitação encontra-se aguardando agendamento conforme disponibilidade de vagas e classificação clínica.",
            "Quando o atendimento for agendado, a equipe da unidade ou Secretaria de Saúde informará data, horário e local.",
        ]
    else:
        jejum_h, prep_itens, orient_gerais = "", [], []

    if not exige_preparo_out:
        for it in itens:
            it["preparo_especifico"] = ""

    prontuario = getattr(pac, "codigo_prontuario", "") or (gerar_prontuario_aleatorio(None, pac.id) if pac and pac.id else "—")
    num_pedido = exame.numero_pedido or exame.codigo_curto or gerar_exame_curto_aleatorio(None, exame.id)
    cod_curto = num_pedido

    if not (exame.public_token or "").strip():
        exame.public_token = secrets.token_urlsafe(24)
        db.add(exame)
        db.commit()
        db.refresh(exame)

    # QR Code aponta para o portal público de acompanhamento em tempo real (sem acesso ao sistema)
    acompanhar_path = f"/acompanhar/{urllib.parse.quote(exame.public_token)}"
    qr_url = acompanhar_path

    data_ag_str = exame.data_agendada.isoformat() if eh_agendado and exame.data_agendada else ""
    hora_ag_str = (exame.hora_agendada or "").strip() if eh_agendado else ""
    data_ped_str = exame.data_pedido.isoformat() if exame.data_pedido else ""

    from app.services.whatsapp import buscar_transporte_vinculado
    transporte_info = None
    if eh_agendado and not eh_cancelado and exame.data_agendada:
        transporte_info = buscar_transporte_vinculado(db, exame.paciente_id, exame.data_agendada)

    tipo_comp = (
        "cancelado"
        if eh_cancelado
        else ("realizado" if eh_realizado else ("agendamento" if eh_agendado else "inclusao_fila"))
    )
    especialidade_out = (getattr(exame, "nome_especialidade", "") or getattr(exame, "especialidade", "") or "").strip()
    tipo_fila_out = (getattr(exame, "tipo_fila", "") or "").strip()
    destino_out = (getattr(exame, "destino", "") or "").strip()
    justificativa_out = (
        getattr(exame, "justificativa", "")
        or getattr(exame, "justificativa_prioridade", "")
        or ""
    ).strip()

    return {
        "id": exame.id,
        "tipo_comprovante": tipo_comp,
        "origem_modulo": "solicitacao",
        "protocolo": num_pedido,
        "codigo_curto": cod_curto,
        "numero_pedido": num_pedido,
        "codigo_solicitacao": num_pedido,
        "public_token": exame.public_token or "",
        "acompanhar_path": acompanhar_path,
        "paciente_id": exame.paciente_id,
        "paciente_nome": pac.nome if pac else "?",
        "paciente_cpf": getattr(pac, "cpf", "") or "",
        "paciente_cns": getattr(pac, "cns", "") or "",
        "paciente_prontuario": prontuario,
        "paciente_nascimento": (pac.nascimento.isoformat() if getattr(pac, "nascimento", None) else "") if pac else "",
        "data_pedido": data_ped_str,
        "data_solicitacao": data_ped_str,
        "data_agendada": data_ag_str,
        "hora_agendada": hora_ag_str,
        "laboratorio_id": exame.unidade_saude_id or 0,
        "laboratorio_nome": "" if eh_cancelado else (destino_out or ("A definir na regulação" if not eh_agendado else "")),
        "destino": "" if eh_cancelado else destino_out,
        "unidade_psf": exame.unidade_nome or "Secretaria Municipal de Saúde",
        "medico_solicitante": exame.medico_nome or "Médico da Unidade",
        "fila_nome": tipo_fila_out or especialidade_out or "Solicitações / Regulação",
        "tipo_fila": tipo_fila_out,
        "especialidade": especialidade_out,
        "prioridade": getattr(exame, "prioridade", "rotina") or "rotina",
        "justificativa": justificativa_out,
        "motivo_cancelamento": (getattr(exame, "motivo_remocao", "") or getattr(exame, "observacoes", "") or "") if eh_cancelado else "",
        "instrucoes_transporte": "" if eh_cancelado else (getattr(exame, "instrucoes_transporte", "") or ""),
        "transporte": transporte_info,
        "status": exame.status,
        "status_auditoria": exame.status,
        "itens": itens,
        "exige_preparo": exige_preparo_out,
        "jejum_horas": jejum_h,
        "preparo_instrucoes": prep_itens,
        "orientacoes_gerais": orient_gerais,
        "emitido_em": datetime.utcnow().strftime("%d/%m/%Y %H:%M"),
        "agendado_por": _responsavel_exame_tfd(db, exame) or getattr(exame, "recepcionado_por", "") or "Regulação Municipal",
        "qr_code_url": qr_url,
    }


@router.get("/exames/{eid}/comprovante")
def emitir_comprovante_unificado_tfd(
    eid: int,
    db: Session = Depends(get_db),
    ator: User = Depends(need_any_perm("tfd_exames", "tfd_fila_leitura", "tfd_fila_lancamento", "tfd_pacientes", "lab_recepcao", "lab_marcacao", "usuarios")),
):
    """Emite o comprovante unificado de agendamento/solicitação agrupando todos os exames do mesmo pedido."""
    exame = db.get(ExameFila, eid)
    if not exame or not exame.ativo:
        raise HTTPException(404, "Exame ou solicitação não encontrada")
    return gerar_dados_comprovante_tfd(db, exame)


@router.get("/exames/pedido/{numero_pedido}/comprovante")
def emitir_comprovante_por_pedido(
    numero_pedido: str,
    db: Session = Depends(get_db),
    ator: User = Depends(need_any_perm("tfd_exames", "tfd_fila_leitura", "tfd_fila_lancamento", "tfd_pacientes", "lab_recepcao", "lab_marcacao", "usuarios")),
):
    """Emite o comprovante unificado a partir do número do pedido."""
    exame = db.exec(
        select(ExameFila).where(
            or_(
                ExameFila.numero_pedido == numero_pedido,
                ExameFila.codigo_curto == numero_pedido,
                ExameFila.codigo_legado == numero_pedido,
            ),
            ExameFila.ativo == True,
        ).order_by(desc(ExameFila.id))
    ).first()
    if not exame:
        raise HTTPException(404, f"Nenhuma solicitação encontrada para o pedido '{numero_pedido}'")
    return gerar_dados_comprovante_tfd(db, exame)


class RecepcionarRapidoIn(BaseModel):
    codigo: str
    resultado: str | None = None


@router.get("/leitura-rapida")
def leitura_rapida_qr(
    codigo: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
    ator: User = Depends(need_any_perm("tfd_exames", "tfd_fila_leitura", "lab_recepcao", "lab_vagas", "usuarios")),
):
    """Consulta rápida para leitores de QR Code e código de barras no balcão e laboratório."""
    from app.services.lab_fase6 import determinar_preparo

    termo = codigo.strip()
    if termo.startswith("http://") or termo.startswith("https://"):
        try:
            parsed = urllib.parse.urlparse(termo)
            params = urllib.parse.parse_qs(parsed.query)
            if "data" in params:
                termo = params["data"][0]
            elif "token" in params:
                termo = params["token"][0]
            elif "/public/exames/" in parsed.path:
                termo = parsed.path.split("/public/exames/")[-1].strip("/")
            elif "/acompanhar/" in parsed.path:
                termo = parsed.path.split("/acompanhar/")[-1].strip("/")
        except Exception:
            pass

    if "|" in termo:
        partes = termo.split("|")
        for p in partes:
            if p.startswith("PEDIDO:"):
                termo = p.replace("PEDIDO:", "").strip()
                break
            elif p.startswith("PED:"):
                termo = p.replace("PED:", "").strip()
                break

    exame = db.exec(
        select(ExameFila).where(
            or_(
                ExameFila.codigo_curto == termo,
                ExameFila.numero_pedido == termo,
                ExameFila.codigo_legado == termo,
                ExameFila.public_token == termo,
            ),
            ExameFila.ativo == True,
        ).order_by(desc(ExameFila.id))
    ).first()

    if not exame and termo.isdigit():
        exame = db.get(ExameFila, int(termo))
        if exame and not exame.ativo:
            exame = None

    if not exame and termo.upper().startswith("EX-"):
        num_str = termo.upper().replace("EX-", "").strip()
        if num_str.isdigit():
            exame = db.get(ExameFila, int(num_str))

    if exame:
        pac = db.get(Paciente, exame.paciente_id)
        irmaos = []
        if exame.numero_pedido:
            irmaos = db.exec(
                select(ExameFila).where(
                    ExameFila.numero_pedido == exame.numero_pedido,
                    ExameFila.ativo == True
                )
            ).all()
        else:
            irmaos = [exame]

        nomes_procs = []
        itens_resumo = []
        for e in irmaos:
            c = e.codigo_procedimento or ""
            n = e.exame or ""
            if " · " in n:
                parts = n.split(" · ", 1)
                if not c:
                    c = parts[0]
                n = parts[1]
            nomes_procs.append(n)
            itens_resumo.append({
                "id": e.id,
                "codigo": c,
                "nome": n,
                "status": e.status,
                "resultado": e.resultado or "",
                "observacoes": e.observacoes or "",
            })

        jejum_h, prep_itens, orient_gerais = determinar_preparo(nomes_procs)
        prontuario = getattr(pac, "codigo_prontuario", "") or (gerar_prontuario_aleatorio(None, pac.id) if pac and pac.id else "—")
        cod_curto = exame.numero_pedido or exame.codigo_curto or gerar_exame_curto_aleatorio(None, exame.id)
        num_pedido = cod_curto

        from app.services.whatsapp import buscar_transporte_vinculado
        data_busca = exame.data_agendada or exame.data_pedido
        transporte_info = buscar_transporte_vinculado(db, exame.paciente_id, data_busca)

        return {
            "encontrado": True,
            "tipo": "tfd",
            "pedido_id": exame.id,
            "codigo_curto": cod_curto,
            "numero_pedido": num_pedido,
            "status": exame.status,
            "data_pedido": exame.data_pedido.isoformat() if exame.data_pedido else "",
            "data_agendada": exame.data_agendada.isoformat() if exame.data_agendada else "",
            "hora_agendada": exame.hora_agendada or "07:30",
            "unidade_nome": exame.unidade_nome or "Secretaria de Saúde",
            "medico_nome": exame.medico_nome or "Médico da Unidade",
            "destino": exame.destino or "Laboratório / Unidade Conveniada",
            "instrucoes_transporte": getattr(exame, "instrucoes_transporte", "") or "",
            "transporte": transporte_info,
            "paciente": {
                "id": pac.id if pac else None,
                "nome": pac.nome if pac else "Paciente",
                "prontuario": prontuario,
                "cpf": getattr(pac, "cpf", "") or "",
                "cns": getattr(pac, "cns", "") or "",
                "telefone": getattr(pac, "telefone", "") or "",
                "data_nascimento": pac.nascimento.isoformat() if pac and getattr(pac, "nascimento", None) else "",
            },
            "exames": itens_resumo,
            "preparo": {
                "jejum": jejum_h,
                "instrucoes": prep_itens,
            },
            "pode_recepcionar": any(e.status in ("agendado", "aguardando") for e in irmaos),
            "todos_coletados": all(e.status in ("recepcionado", "concluido", "realizado") for e in irmaos),
        }

    try:
        from app.models.lab_exames import SigtapProcedimento
        from app.models.lab_fase6 import FilaPsf, ItemSolic, Laboratorio, SolicitacaoMestre
    except ImportError:
        SolicitacaoMestre = None
        FilaPsf = None

    if SolicitacaoMestre:
        mestre = db.exec(
            select(SolicitacaoMestre).where(
                or_(
                    SolicitacaoMestre.codigo_solicitacao == termo,
                    SolicitacaoMestre.public_token == termo,
                )
            ).order_by(desc(SolicitacaoMestre.id))
        ).first()

        if not mestre and termo.isdigit():
            mestre = db.get(SolicitacaoMestre, int(termo))

        if mestre:
            pac = db.get(Paciente, mestre.paciente_id)
            lab = db.get(Laboratorio, mestre.laboratorio_id) if mestre.laboratorio_id else None
            itens = list(db.exec(
                select(ItemSolic).where(ItemSolic.solicitacao_id == mestre.id)
            ).all())
            sids = {it.sigtap_id for it in itens if it.sigtap_id}
            procs_map = {}
            if sids:
                for sp in db.exec(select(SigtapProcedimento).where(SigtapProcedimento.id.in_(sids))).all():
                    if sp.id is not None:
                        procs_map[sp.id] = sp

            nomes_procs = [
                (procs_map[it.sigtap_id].descricao or procs_map[it.sigtap_id].codigo)
                for it in itens
                if it.sigtap_id in procs_map
            ]
            procs = [
                {
                    "id": it.id,
                    "codigo": procs_map[it.sigtap_id].codigo if it.sigtap_id in procs_map else "",
                    "nome": procs_map[it.sigtap_id].descricao if it.sigtap_id in procs_map else "Exame",
                    "status": it.status_auditoria,
                    "observacoes": it.observacao or "",
                }
                for it in itens
            ]

            jejum_h, prep_itens, _ = determinar_preparo(nomes_procs)
            prontuario = getattr(pac, "codigo_prontuario", "") or (gerar_prontuario_aleatorio(None, pac.id) if pac and pac.id else "—")
            protocolo = getattr(mestre, "codigo_solicitacao", "") or gerar_protocolo_lab_aleatorio(mestre.data_agendada, mestre.id)

            from app.services.whatsapp import buscar_transporte_vinculado
            transporte_info = buscar_transporte_vinculado(db, mestre.paciente_id, mestre.data_agendada)

            return {
                "encontrado": True,
                "tipo": "lab",
                "pedido_id": mestre.id,
                "codigo_curto": protocolo,
                "numero_pedido": protocolo,
                "status": mestre.status,
                "data_pedido": mestre.data_agendada.isoformat(),
                "data_agendada": mestre.data_agendada.isoformat(),
                "hora_agendada": getattr(mestre, "hora_agendada", "07:00") or "07:00",
                "unidade_nome": getattr(mestre, "unidade_psf", "") or "Secretaria de Saúde",
                "medico_nome": getattr(mestre, "medico_solicitante", "") or "Médico da Unidade",
                "destino": getattr(mestre, "laboratorio_nome_snapshot", "") or (lab.nome if lab else "Laboratório Conveniado"),
                "instrucoes_transporte": getattr(mestre, "instrucoes_transporte", "") or "",
                "transporte": transporte_info,
                "paciente": {
                    "id": pac.id if pac else None,
                    "nome": pac.nome if pac else "Paciente",
                    "prontuario": prontuario,
                    "cpf": getattr(pac, "cpf", "") or "",
                    "cns": getattr(pac, "cns", "") or "",
                    "telefone": getattr(pac, "telefone", "") or "",
                    "data_nascimento": pac.nascimento.isoformat() if pac and getattr(pac, "nascimento", None) else "",
                },
                "exames": procs,
                "preparo": {
                    "jejum": jejum_h,
                    "instrucoes": prep_itens,
                },
                "pode_recepcionar": mestre.status != "coletado",
                "todos_coletados": mestre.status == "coletado",
            }

    if FilaPsf:
        fila_psf = db.exec(
            select(FilaPsf).where(
                or_(
                    FilaPsf.codigo_solicitacao == termo,
                    FilaPsf.public_token == termo,
                )
            ).order_by(desc(FilaPsf.id))
        ).first()
        if fila_psf:
            if SolicitacaoMestre:
                mestre_vinc = db.exec(
                    select(SolicitacaoMestre).where(
                        SolicitacaoMestre.origem_fila_id == fila_psf.id,
                        SolicitacaoMestre.status != "cancelado",
                    )
                ).first()
                if mestre_vinc:
                    return leitura_rapida_qr(codigo=mestre_vinc.codigo_solicitacao, db=db, ator=ator)
            pac = db.get(Paciente, fila_psf.paciente_id)
            prontuario = getattr(pac, "codigo_prontuario", "") or (gerar_prontuario_aleatorio(None, pac.id) if pac and pac.id else "—")
            return {
                "encontrado": True,
                "tipo": "lab_fila",
                "pedido_id": fila_psf.id,
                "codigo_curto": fila_psf.codigo_solicitacao or "",
                "numero_pedido": fila_psf.codigo_solicitacao or "",
                "status": fila_psf.status or "na_fila",
                "data_pedido": (fila_psf.data_pedido or fila_psf.data_solicitacao).isoformat(),
                "data_agendada": "",
                "hora_agendada": "",
                "unidade_nome": getattr(fila_psf, "unidade_psf", "") or "Secretaria de Saúde",
                "medico_nome": getattr(fila_psf, "medico_solicitante", "") or "Médico da Unidade",
                "destino": "A definir no agendamento",
                "instrucoes_transporte": "",
                "transporte": None,
                "paciente": {
                    "id": pac.id if pac else None,
                    "nome": pac.nome if pac else "Paciente",
                    "prontuario": prontuario,
                    "cpf": getattr(pac, "cpf", "") or "",
                    "cns": getattr(pac, "cns", "") or "",
                    "telefone": getattr(pac, "telefone", "") or "",
                    "data_nascimento": pac.nascimento.isoformat() if pac and getattr(pac, "nascimento", None) else "",
                },
                "exames": [],
                "preparo": {"jejum": "", "instrucoes": []},
                "pode_recepcionar": False,
                "todos_coletados": False,
            }

    raise HTTPException(404, f"Nenhuma solicitação encontrada para o código: '{termo}'")


@router.post("/recepcao-rapida")
def recepcao_rapida(
    payload: RecepcionarRapidoIn,
    db: Session = Depends(get_db),
    ator: User = Depends(need_any_perm("tfd_exames", "tfd_fila_lancamento", "lab_recepcao", "lab_vagas", "usuarios")),
):
    """Executa o check-in / conferência imediata de todos os exames vinculados à solicitação lida via QR Code."""
    consulta = leitura_rapida_qr(codigo=payload.codigo, db=db, ator=ator)
    if not consulta or not consulta.get("encontrado"):
        raise HTTPException(404, "Solicitação não encontrada para recepção")

    tipo = consulta["tipo"]
    pedido_id = consulta["pedido_id"]
    agora = datetime.utcnow()
    nome_ator = ator.nome or ator.username

    if tipo == "tfd":
        exame = db.get(ExameFila, pedido_id)
        if not exame:
            raise HTTPException(404, "Exame não encontrado")

        irmaos = []
        if exame.numero_pedido:
            irmaos = db.exec(
                select(ExameFila).where(
                    ExameFila.numero_pedido == exame.numero_pedido,
                    ExameFila.ativo == True
                )
            ).all()
        else:
            irmaos = [exame]

        atualizados = 0
        for e in irmaos:
            if e.status in ("agendado", "aguardando"):
                e.status = "recepcionado"
                e.recepcionado_em = agora
                e.recepcionado_por = nome_ator
                if payload.resultado:
                    e.resultado = payload.resultado.strip()
                db.add(e)
                atualizados += 1

        db.commit()
        return {
            "sucesso": True,
            "tipo": "tfd",
            "pedido_id": pedido_id,
            "total_recepcionados": atualizados,
            "status": "recepcionado",
            "mensagem": f"{atualizados} exame(s) recepcionado(s) com sucesso para o paciente {consulta['paciente']['nome']}!",
        }
    else:
        from app.models.lab_fase6 import SolicitacaoMestre
        m = db.get(SolicitacaoMestre, pedido_id)
        if not m:
            raise HTTPException(404, "Solicitação mestre não encontrada")
        m.status = "coletado"
        m.coletado_em = agora
        m.coletado_por = nome_ator
        db.add(m)
        db.commit()
        return {
            "sucesso": True,
            "tipo": "lab",
            "pedido_id": pedido_id,
            "total_recepcionados": len(consulta.get("exames", [])),
            "status": "coletado",
            "mensagem": f"Coleta confirmada com sucesso para o paciente {consulta['paciente']['nome']}!",
        }


@router.get("/public/exames/{token}", response_model=ExamePublicoOut)
def consultar_exame_publico(token: str, db: Session = Depends(get_db)):
    """Consulta pública sem login — status em tempo real de solicitações e exames, sem PII (LGPD)."""
    import json as _json
    from fastapi import Response

    tok = (token or "").strip()
    if not tok or len(tok) > 128:
        raise HTTPException(404, "Pedido não encontrado")

    def _resp_json(out_obj: ExamePublicoOut) -> Response:
        return Response(
            content=out_obj.model_dump_json(),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    # 1) Solicitações / Regulação (tfd_exames_fila)
    obj = db.exec(select(ExameFila).where(ExameFila.public_token == tok)).first()
    if obj and obj.ativo:
        irmaos: list[ExameFila] = [obj]
        if obj.numero_pedido:
            irmaos = list(
                db.exec(
                    select(ExameFila).where(
                        ExameFila.numero_pedido == obj.numero_pedido,
                        ExameFila.ativo == True,  # noqa: E712
                    )
                ).all()
            ) or [obj]
        itens_nomes: list[str] = []
        for it in irmaos:
            n = (it.exame or "").strip()
            if " · " in n:
                n = n.split(" · ", 1)[1]
            if n:
                itens_nomes.append(n)
        rank = _rank_por_grupo(db)
        pos, _total_grupo, rotulo = rank.get(obj.id, (None, None, ""))
        pac = db.get(Paciente, obj.paciente_id)
        st_norm = (obj.status or "").strip().lower()
        eh_cancelado = st_norm in {"cancelado", "cancelada", "desistiu", "recusado"}
        eh_agendado = bool(obj.data_agendada) and st_norm not in {"aguardando", "na_fila", "pendente", "fila"} and not eh_cancelado
        return _resp_json(
            ExamePublicoOut(
                origem_modulo="solicitacao",
                protocolo=obj.numero_pedido or obj.codigo_curto or "",
                exame=itens_nomes[0] if itens_nomes else obj.exame,
                itens=itens_nomes,
                especialidade=obj.nome_especialidade or obj.especialidade or obj.tipo_fila or "",
                status=obj.status,
                prioridade=obj.prioridade or "rotina",
                data_pedido=obj.data_pedido,
                data_agendada=obj.data_agendada if eh_agendado else None,
                hora_agendada=(obj.hora_agendada or "") if eh_agendado else "",
                destino=(obj.destino or "") if not eh_cancelado else "",
                unidade_solicitante=obj.unidade_nome or "",
                posicao=pos if st_norm in {"aguardando", "na_fila"} else None,
                total_fila=None,
                grupo_fila=rotulo or obj.tipo_fila or "",
                paciente_iniciais=_iniciais(pac.nome if pac else ""),
            )
        )

    # 2) Exames de Sangue Agendados / Coletados (lab_solic_mestre) e Fila PSF (lab_fila_psf)
    try:
        from app.models.lab_exames import SigtapProcedimento
        from app.models.lab_fase6 import FilaPsf, ItemSolic, Laboratorio, SolicitacaoMestre
    except ImportError:
        raise HTTPException(404, "Pedido não encontrado")

    mestre = db.exec(select(SolicitacaoMestre).where(SolicitacaoMestre.public_token == tok)).first()
    if mestre:
        pac = db.get(Paciente, mestre.paciente_id)
        lab = db.get(Laboratorio, mestre.laboratorio_id) if mestre.laboratorio_id else None
        itens_m = list(db.exec(select(ItemSolic).where(ItemSolic.solicitacao_id == mestre.id)).all())
        sids = {it.sigtap_id for it in itens_m if it.sigtap_id}
        procs_map = {}
        if sids:
            for sp in db.exec(select(SigtapProcedimento).where(SigtapProcedimento.id.in_(sids))).all():
                if sp.id is not None:
                    procs_map[sp.id] = sp.descricao or sp.codigo
        itens_nomes = [procs_map.get(it.sigtap_id, "Exame Laboratorial") for it in itens_m]
        st_norm = (mestre.status or "").strip().lower()
        eh_cancelado = st_norm in {"cancelado", "cancelada", "desistiu", "recusado"}
        lab_nome = "" if eh_cancelado else (getattr(mestre, "laboratorio_nome_snapshot", "") or (lab.nome if lab else ""))
        d_ped = getattr(mestre, "created_at", None).date() if getattr(mestre, "created_at", None) else mestre.data_agendada
        return _resp_json(
            ExamePublicoOut(
                origem_modulo="laboratorio",
                protocolo=mestre.codigo_solicitacao or "",
                exame=", ".join(itens_nomes[:3]) if itens_nomes else "Exames de Sangue",
                itens=itens_nomes,
                especialidade="Laboratório Clínico / Exames de Sangue",
                status=mestre.status,
                prioridade="rotina",
                data_pedido=d_ped,
                data_agendada=None if eh_cancelado else mestre.data_agendada,
                hora_agendada="" if eh_cancelado else (getattr(mestre, "hora_agendada", "") or ""),
                destino=lab_nome,
                laboratorio_nome=lab_nome,
                unidade_solicitante=getattr(mestre, "unidade_psf", "") or "",
                posicao=None,
                total_fila=None,
                grupo_fila="Exames de Sangue",
                paciente_iniciais=_iniciais(pac.nome if pac else ""),
                resultado_disponivel=(
                    st_norm == "realizado"
                    and bool(getattr(mestre, "laudo_arquivo_id", None))
                ),
            )
        )

    fila = db.exec(select(FilaPsf).where(FilaPsf.public_token == tok)).first()
    if fila:
        from app.api.v1.lab_fase6 import _rank_fila_psf_por_grupo

        pac = db.get(Paciente, fila.paciente_id)
        raw_ids: list[int] = []
        try:
            parsed = _json.loads(fila.sigtap_ids_json or "[]")
            if isinstance(parsed, list):
                raw_ids = [int(x) for x in parsed if str(x).isdigit()]
        except Exception:
            raw_ids = []
        itens_nomes: list[str] = []
        if raw_ids:
            p_map = {
                sp.id: (sp.descricao or sp.codigo)
                for sp in db.exec(select(SigtapProcedimento).where(SigtapProcedimento.id.in_(set(raw_ids)))).all()
                if sp.id is not None
            }
            for sid in raw_ids:
                if sid in p_map and p_map[sid] not in itens_nomes:
                    itens_nomes.append(p_map[sid])
        if not itens_nomes and fila.observacoes and "Exames:" in fila.observacoes:
            trecho = fila.observacoes.split("Exames:")[1].split("|")[0].strip()
            itens_nomes = [x.strip() for x in trecho.split(",") if x.strip()]
        st_fila_norm = (fila.status or "na_fila").strip().lower()
        rank_lab = _rank_fila_psf_por_grupo(db)
        pos_lab, _total_lab, rotulo_lab = rank_lab.get(fila.id, (None, None, ""))
        return _resp_json(
            ExamePublicoOut(
                origem_modulo="laboratorio",
                protocolo=fila.codigo_solicitacao or "",
                exame=", ".join(itens_nomes[:3]) if itens_nomes else "Exames de Sangue",
                itens=itens_nomes,
                especialidade=fila.especialidade or "Exames de Sangue",
                status=fila.status or "na_fila",
                prioridade=fila.prioridade or "rotina",
                data_pedido=fila.data_pedido or fila.data_solicitacao,
                data_agendada=None,
                hora_agendada="",
                destino="",
                unidade_solicitante=fila.unidade_psf or "",
                posicao=pos_lab if st_fila_norm in {"na_fila", "aguardando"} else None,
                total_fila=None,
                grupo_fila=rotulo_lab or fila.tipo_fila or "Fila de Exames de Sangue",
                paciente_iniciais=_iniciais(pac.nome if pac else ""),
            )
        )

    raise HTTPException(404, "Pedido não encontrado")


@router.get("/public/viagens/confirmar/{token}", response_model=ViagemConfirmacaoPublicaOut)
def obter_confirmacao_viagem_publica(token: str, db: Session = Depends(get_db)):
    """Acesso público seguro com token p/ paciente visualizar dados da viagem e confirmar presença."""
    if not token or len(token) > 64:
        raise HTTPException(404, "Link de confirmação inválido ou expirado")

    vp = db.exec(select(ViagemPaciente).where(ViagemPaciente.token_confirmacao == token)).first()
    if not vp:
        raise HTTPException(404, "Agendamento de viagem não encontrado. Verifique o link enviado pelo WhatsApp.")

    viagem = db.get(Viagem, vp.viagem_id)
    if not viagem:
        raise HTTPException(404, "Viagem não encontrada.")

    pac = db.get(Paciente, vp.paciente_id)
    veiculo = db.get(Veiculo, viagem.veiculo_id) if viagem.veiculo_id else None

    modelo = getattr(veiculo, "modelo", "") or ""
    placa = getattr(veiculo, "placa", "") or ""
    if modelo and placa:
        desc_v = f"{modelo} (Placa: {placa})"
    elif modelo or placa:
        desc_v = modelo or f"Placa {placa}"
    else:
        desc_v = viagem.departamento or "Veículo Municipal da Saúde"

    ponto = getattr(viagem, "ponto_saida", "") or "Prefeitura Municipal de Guapé"
    obs = viagem.observacoes or ""
    if obs and any(k in obs.lower() for k in ["ponto", "embarque", "saida", "saída", "local"]):
        ponto = obs

    return ViagemConfirmacaoPublicaOut(
        token=token,
        paciente_nome=pac.nome if pac else "Paciente",
        paciente_iniciais=_iniciais(pac.nome if pac else ""),
        data_viagem=viagem.data_viagem.isoformat() if viagem.data_viagem else "",
        hora_saida=viagem.hora_saida or "06:00",
        ponto_saida=ponto,
        destino=viagem.destino or "Atendimento Especializado",
        unidade=vp.unidade or viagem.unidade or "",
        veiculo=desc_v,
        modelo_veiculo=modelo,
        placa_veiculo=placa,
        motorista=viagem.motorista or "",
        tratamento=vp.tratamento or "",
        acompanhante=(vp.acompanhante or "").strip(),
        status_confirmacao=vp.status_confirmacao or "pendente",
        confirmado_em=vp.confirmado_em,
        observacoes=obs,
    )


@router.post("/public/viagens/confirmar/{token}", response_model=ViagemConfirmacaoPublicaOut)
def confirmar_presenca_viagem_publica(
    token: str,
    data: ViagemConfirmarIn,
    db: Session = Depends(get_db),
):
    """Ação do paciente confirmando presença ou informando desistência no transporte."""
    if not token or len(token) > 64:
        raise HTTPException(404, "Link de confirmação inválido ou expirado")

    vp = db.exec(select(ViagemPaciente).where(ViagemPaciente.token_confirmacao == token).with_for_update()).first()
    if not vp:
        raise HTTPException(404, "Agendamento de viagem não encontrado.")

    viagem = db.get(Viagem, vp.viagem_id)
    if not viagem:
        raise HTTPException(404, "Viagem não encontrada.")

    if data.acao == "confirmar":
        if vp.status_confirmacao != "confirmado":
            vp.status_confirmacao = "confirmado"
            vp.confirmado_em = datetime.utcnow()
            vp.presente = True
            db.add(vp)
            db.commit()
            db.refresh(vp)
    elif data.acao in ("desistir", "cancelar"):
        if vp.status_confirmacao != "desistiu":
            vp.status_confirmacao = "desistiu"
            vp.presente = False
            if data.motivo:
                nota = f"[Desistência informada pelo paciente: {data.motivo.strip()}]"
                if nota not in (vp.observacoes or ""):
                    vp.observacoes = f"{vp.observacoes or ''} {nota}".strip()
            db.add(vp)
            db.commit()
            db.refresh(vp)

    pac = db.get(Paciente, vp.paciente_id)
    veiculo = db.get(Veiculo, viagem.veiculo_id) if viagem.veiculo_id else None
    modelo = getattr(veiculo, "modelo", "") or ""
    placa = getattr(veiculo, "placa", "") or ""
    desc_v = f"{modelo} (Placa: {placa})" if modelo and placa else (modelo or placa or viagem.departamento or "Veículo Municipal")
    ponto = getattr(viagem, "ponto_saida", "") or "Prefeitura Municipal de Guapé"

    return ViagemConfirmacaoPublicaOut(
        token=token,
        paciente_nome=pac.nome if pac else "Paciente",
        paciente_iniciais=_iniciais(pac.nome if pac else ""),
        data_viagem=viagem.data_viagem.isoformat() if viagem.data_viagem else "",
        hora_saida=viagem.hora_saida or "06:00",
        ponto_saida=ponto,
        destino=viagem.destino or "Atendimento Especializado",
        unidade=vp.unidade or viagem.unidade or "",
        veiculo=desc_v,
        modelo_veiculo=modelo,
        placa_veiculo=placa,
        motorista=viagem.motorista or "",
        tratamento=vp.tratamento or "",
        acompanhante=(vp.acompanhante or "").strip(),
        status_confirmacao=vp.status_confirmacao or "pendente",
        confirmado_em=vp.confirmado_em,
        observacoes=viagem.observacoes or "",
    )


@router.post("/procedimentos/validar-cbo", response_model=ValidarCboOut)
def validar_cbo_endpoint(
    payload: ValidarCboIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm(*_PERMS_PACIENTES_LEITURA)),
):
    """Valida se o CBO do profissional é compatível com o procedimento conforme a tabela SIGTAP."""
    from app.services.sigtap_hierarquia import validar_cbo_procedimento

    cbo = payload.cbo
    med_nome = (payload.medico_nome or "").strip()
    if payload.medico_id:
        med = db.get(Medico, payload.medico_id)
        if med:
            cbo = cbo or getattr(med, "cbo_codigo", "") or ""
            med_nome = med.nome or med_nome
    return validar_cbo_procedimento(
        db,
        payload.codigo_procedimento,
        cbo_profissional=cbo,
        medico_nome=med_nome,
        tipo_fila=payload.tipo_fila,
    )


@router.get("/sigtap/hierarquia/{codigo}")
def obter_hierarquia_sigtap_endpoint(
    codigo: str,
    _=Depends(need_any_perm(*_PERMS_PACIENTES_LEITURA)),
):
    """Retorna grupo, subgrupo e metadados estruturais do procedimento SIGTAP."""
    from app.services.sigtap_hierarquia import decompor_codigo_sigtap

    return decompor_codigo_sigtap(codigo)


# ---------- CRUD Tipos de Fila e Organização de Serviços ----------
def _detalhes_exames_vinculados(db: Session, codigos: list[str]) -> list[dict]:
    """Descreve os exames liberados explicitamente para um tipo de serviço.

    Busca tanto no catálogo SIGTAP quanto no catálogo dinâmico do TFD para que
    códigos locais (99...) — exames sem código SIGTAP — também sejam exibidos
    na tela de organização das filas.
    """
    if not codigos:
        return []
    from app.models.lab_exames import SigtapProcedimento
    from app.models.tfd import ProcedimentoCatalogo

    descricoes: dict[str, dict] = {}
    for p in db.exec(
        select(SigtapProcedimento).where(SigtapProcedimento.codigo.in_(codigos))
    ).all():
        cod = (p.codigo or "").strip()
        if cod and cod not in descricoes:
            descricoes[cod] = {
                "codigo": cod,
                "nome": p.descricao or "",
                "sem_codigo_especifico": bool(getattr(p, "sem_codigo_especifico", False)),
                "codigo_faturamento_sigtap": getattr(p, "codigo_faturamento_sigtap", "") or "",
            }
    for p in db.exec(
        select(ProcedimentoCatalogo).where(ProcedimentoCatalogo.codigo.in_(codigos))
    ).all():
        cod = (p.codigo or "").strip()
        if cod and cod not in descricoes:
            descricoes[cod] = {
                "codigo": cod,
                "nome": p.nome or "",
                "sem_codigo_especifico": bool(getattr(p, "sem_codigo_especifico", False)),
                "codigo_faturamento_sigtap": getattr(p, "codigo_faturamento_sigtap", "") or "",
            }

    out: list[dict] = []
    for cod in codigos:
        out.append(
            descricoes.get(
                cod,
                {
                    "codigo": cod,
                    "nome": "",
                    "sem_codigo_especifico": cod.startswith("99"),
                    "codigo_faturamento_sigtap": "",
                },
            )
        )
    return out


def _formatar_tipo_out(db: Session, obj: TipoFila) -> TipoFilaOut:
    from app.services.sigtap_hierarquia import parse_cbos_lista, obter_detalhes_cbos
    cbos = parse_cbos_lista(getattr(obj, "cbos_permitidos", "") or "")
    detalhes = obter_detalhes_cbos(db, cbos)
    proc_codigos = parse_cbos_lista(getattr(obj, "procedimentos_vinculados", "") or "")
    return TipoFilaOut(
        id=obj.id,
        codigo=obj.codigo or "",
        nome=obj.nome or "",
        tipo_fila=obj.tipo_fila or "REGULACAO_GERAL",
        ativo=bool(obj.ativo),
        cbos_permitidos=getattr(obj, "cbos_permitidos", "") or "",
        exigir_cbo_estrito=bool(getattr(obj, "exigir_cbo_estrito", False)),
        prefixos_sigtap=getattr(obj, "prefixos_sigtap", "") or "",
        excluir_prefixos_sigtap=getattr(obj, "excluir_prefixos_sigtap", "") or "",
        especialidade_padrao=getattr(obj, "especialidade_padrao", "") or "",
        cbo_padrao=getattr(obj, "cbo_padrao", "") or "",
        sinonimos=getattr(obj, "sinonimos", "") or "",
        descricao_regras=getattr(obj, "descricao_regras", "") or "",
        procedimentos_vinculados=getattr(obj, "procedimentos_vinculados", "") or "",
        medicos_permitidos=getattr(obj, "medicos_permitidos", "") or "",
        unidades_permitidas=getattr(obj, "unidades_permitidas", "") or "",
        vagas_padrao_dia=getattr(obj, "vagas_padrao_dia", None),
        cbos_detalhes=detalhes,
        procedimentos_detalhes=_detalhes_exames_vinculados(db, proc_codigos),
    )


@router.get("/tipos", response_model=Pagina[TipoFilaOut])
def listar_tipos(
    q: str = Query(default="", max_length=80),
    tipo_fila: str | None = None,
    ativos: bool | None = None,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=100000),
    db: Session = Depends(get_db),
    ator: User = Depends(need_any_perm(*_PERMS_PACIENTES_LEITURA)),
):
    from app.services.users import (
        tipos_fila_lab_autorizados_usuario,
        tipos_fila_tfd_autorizados_usuario,
    )

    p_page = page if isinstance(page, int) and page > 0 else 1
    p_limit = limit if isinstance(limit, int) and limit > 0 else 100
    q_str = (q if isinstance(q, str) else "").strip()
    tf_str = (tipo_fila if isinstance(tipo_fila, str) else "").strip()

    base = select(TipoFila).order_by(TipoFila.nome)
    filtros = []
    if q_str:
        filtros.append(ilike_sem_acento(db, TipoFila.nome, q_str))
    if tf_str and tf_str.upper() != "TODOS":
        filtros.append(TipoFila.tipo_fila == tf_str.upper())
    if isinstance(ativos, bool):
        filtros.append(TipoFila.ativo == ativos)
    if not getattr(ator, "is_superuser", False) and not tem_tela(ator, "usuarios") and not tem_tela(ator, "cfg_filas"):
        # A allowlist de filas vale também para a listagem de tipos: um tipo
        # não liberado não deve aparecer na busca/lançamento do usuário.
        aut_tfd = tipos_fila_tfd_autorizados_usuario(db, ator)
        aut_lab = tipos_fila_lab_autorizados_usuario(db, ator)
        conds_allow = []
        if aut_tfd is not None:
            conds_allow.append(
                or_(
                    TipoFila.tipo_fila == "EXAME_LABORATORIAL",
                    TipoFila.id.in_(aut_tfd) if aut_tfd else False,
                )
            )
        if aut_lab is not None:
            conds_allow.append(
                or_(
                    TipoFila.tipo_fila != "EXAME_LABORATORIAL",
                    TipoFila.id.in_(aut_lab) if aut_lab else False,
                )
            )
        if conds_allow:
            filtros.append(and_(*conds_allow))
    if filtros:
        base = select(TipoFila).where(*filtros).order_by(TipoFila.nome)
    total = db.exec(select(func.count()).select_from(base.subquery())).one() or 0
    meta = paginar(total, p_page, p_limit)
    rows = db.exec(base.offset(meta["offset"]).limit(p_limit)).all()
    data_out = [_formatar_tipo_out(db, r) for r in rows]
    return {"data": data_out, "total": total, "page": meta["page"], "pages": meta["pages"]}


class RedefinirRegrasPadraoIn(BaseModel):
    sobrescrever: bool = False


@router.post("/tipos/redefinir-padroes")
def redefinir_regras_padrao_endpoint(
    payload: RedefinirRegrasPadraoIn | None = None,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("tfd_catalogo", "usuarios", "cfg_filas", "integracoes", acoes=("criar", "editar"))),
):
    """Restaura as regras padrão do SUS/Vivver para os Tipos de Serviço."""
    from app.services.sigtap_hierarquia import seed_regras_padrao_tipos_servico

    sobr = payload.sobrescrever if payload else False
    res = seed_regras_padrao_tipos_servico(db, sobrescrever=sobr)
    return {
        "ok": True,
        "inseridos": res.get("inseridos", 0),
        "atualizados": res.get("atualizados", 0),
        "mensagem": f"Regras padrão inicializadas com sucesso ({res.get('inseridos', 0)} novos, {res.get('atualizados', 0)} atualizados).",
    }


@router.post("/tipos", response_model=TipoFilaOut, status_code=201)
def criar_tipo(data: TipoFilaIn, db: Session = Depends(get_db), _=Depends(need_any_perm("tfd_catalogo", "usuarios", "cfg_filas", "integracoes", acoes=("criar",)))):
    nome = data.nome.strip().upper()
    if db.exec(select(TipoFila).where(TipoFila.nome == nome)).first():
        raise HTTPException(400, "Tipo já cadastrado")
    tf_cat = (data.tipo_fila or "REGULACAO_GERAL").strip().upper()
    obj = TipoFila(
        codigo=data.codigo.strip(),
        nome=nome,
        tipo_fila=tf_cat,
        ativo=data.ativo,
        cbos_permitidos=data.cbos_permitidos or "",
        exigir_cbo_estrito=bool(data.exigir_cbo_estrito),
        prefixos_sigtap=data.prefixos_sigtap or "",
        excluir_prefixos_sigtap=data.excluir_prefixos_sigtap or "",
        especialidade_padrao=data.especialidade_padrao or "",
        cbo_padrao=data.cbo_padrao or "",
        sinonimos=data.sinonimos or "",
        descricao_regras=data.descricao_regras or "",
        procedimentos_vinculados=data.procedimentos_vinculados or "",
        medicos_permitidos=getattr(data, "medicos_permitidos", "") or "",
        unidades_permitidas=getattr(data, "unidades_permitidas", "") or "",
        vagas_padrao_dia=getattr(data, "vagas_padrao_dia", None),
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _formatar_tipo_out(db, obj)


@router.put("/tipos/{tid}", response_model=TipoFilaOut)
def atualizar_tipo(tid: int, data: TipoFilaIn, db: Session = Depends(get_db), _=Depends(need_any_perm("tfd_catalogo", "usuarios", "cfg_filas", "integracoes", acoes=("editar",)))):
    obj = db.get(TipoFila, tid)
    if not obj:
        raise HTTPException(404, "Tipo não encontrado")
    nome = data.nome.strip().upper()
    dup = db.exec(select(TipoFila).where(TipoFila.nome == nome, TipoFila.id != tid)).first()
    if dup:
        raise HTTPException(400, "Tipo já cadastrado")
    # Atualização parcial: campos omitidos preservam o valor atual. Evita que
    # telas que só editam nome/código apaguem regras de CBO, prefixos ou exames
    # liberados configurados na Organização de Tipos de Serviço.
    enviados = set(getattr(data, "model_fields_set", set()) or set())
    if "codigo" in enviados:
        obj.codigo = data.codigo.strip()
    obj.nome = nome
    if "tipo_fila" in enviados:
        obj.tipo_fila = (data.tipo_fila or obj.tipo_fila or "REGULACAO_GERAL").strip().upper()
    if "ativo" in enviados:
        obj.ativo = data.ativo
    if "cbos_permitidos" in enviados:
        obj.cbos_permitidos = data.cbos_permitidos or ""
    if "exigir_cbo_estrito" in enviados:
        obj.exigir_cbo_estrito = bool(data.exigir_cbo_estrito)
    if "prefixos_sigtap" in enviados:
        obj.prefixos_sigtap = data.prefixos_sigtap or ""
    if "excluir_prefixos_sigtap" in enviados:
        obj.excluir_prefixos_sigtap = data.excluir_prefixos_sigtap or ""
    if "especialidade_padrao" in enviados:
        obj.especialidade_padrao = data.especialidade_padrao or ""
    if "cbo_padrao" in enviados:
        obj.cbo_padrao = data.cbo_padrao or ""
    if "sinonimos" in enviados:
        obj.sinonimos = data.sinonimos or ""
    if "descricao_regras" in enviados:
        obj.descricao_regras = data.descricao_regras or ""
    if "procedimentos_vinculados" in enviados:
        obj.procedimentos_vinculados = data.procedimentos_vinculados or ""
    if "medicos_permitidos" in enviados:
        obj.medicos_permitidos = getattr(data, "medicos_permitidos", "") or ""
    if "unidades_permitidas" in enviados:
        obj.unidades_permitidas = getattr(data, "unidades_permitidas", "") or ""
    if "vagas_padrao_dia" in enviados:
        obj.vagas_padrao_dia = data.vagas_padrao_dia
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _formatar_tipo_out(db, obj)



@router.delete("/tipos/{tid}", status_code=204)
def excluir_tipo(tid: int, db: Session = Depends(get_db), _=Depends(need_perm("tfd_catalogo", "excluir"))):
    obj = db.get(TipoFila, tid)
    if not obj:
        raise HTTPException(404, "Tipo não encontrado")
    from sqlalchemy import delete as sa_delete
    from sqlalchemy import update as sa_update

    from app.models.lab_fase6 import FilaPsf, LabLoteLiberacao, LabOrcamentoFila, LabVagaFila
    from app.models.user import UsuarioTipoFila

    # Pedidos ainda em andamento impedem a exclusão: o tipo precisa continuar
    # existindo para a fila funcionar. Pedidos já concluídos/cancelados não
    # impedem: o vínculo (fila_id) é desfeito e o texto do tipo permanece no
    # registro como histórico.
    pendentes_tfd = db.exec(
        select(func.count(ExameFila.id)).where(
            ExameFila.fila_id == tid,
            ExameFila.ativo == True,  # noqa: E712
            ExameFila.status.in_(("aguardando", "agendado", "recepcionado")),
        )
    ).one() or 0
    pendentes_lab = db.exec(
        select(func.count(FilaPsf.id)).where(
            FilaPsf.fila_id == tid,
            FilaPsf.status.in_(("na_fila", "aguardando", "agendado", "pendente")),
        )
    ).one() or 0
    if pendentes_tfd or pendentes_lab:
        raise HTTPException(
            409,
            "Este tipo de fila ainda tem pedidos em andamento. "
            "Use 'Unificar' para movê-los para outro tipo ou Desative-o: ele sai das listas "
            "de seleção e continua atendendo os pedidos já lançados.",
        )
    # Configurações e permissões que só existem por causa deste tipo (allowlist de
    # usuários, vagas diárias e teto por competência) são removidas junto. Antes
    # essas referências estouravam erro 500 de chave estrangeira e a exclusão de
    # tipos incorretos/não usados ficava impossível.
    try:
        db.exec(sa_update(ExameFila).where(ExameFila.fila_id == tid).values(fila_id=None))
        db.exec(sa_update(FilaPsf).where(FilaPsf.fila_id == tid).values(fila_id=None))
        db.exec(
            sa_update(ProcedimentoCatalogo)
            .where(ProcedimentoCatalogo.fila_id == tid)
            .values(fila_id=None)
        )
        db.exec(
            sa_update(LabLoteLiberacao)
            .where(LabLoteLiberacao.fila_id == tid)
            .values(fila_id=None)
        )
        db.exec(sa_delete(UsuarioTipoFila).where(UsuarioTipoFila.tipo_fila_id == tid))
        db.exec(sa_delete(LabVagaFila).where(LabVagaFila.tipo_fila_id == tid))
        db.exec(sa_delete(LabOrcamentoFila).where(LabOrcamentoFila.tipo_fila_id == tid))
        db.delete(obj)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409,
            "Não é possível excluir este tipo de fila porque há registros vinculados a ele. "
            "Desative-o: ele sai das listas de seleção e continua no histórico.",
        ) from None


@router.post("/tipos/unificar", response_model=UnificarTiposFilaOut)
def unificar_tipos_fila(
    data: UnificarTiposFilaIn,
    db: Session = Depends(get_db),
    _=Depends(
        need_any_perm(
            "tfd_catalogo",
            "usuarios",
            "cfg_filas",
            "integracoes",
            acoes=("editar",),
        )
    ),
):
    """Unifica um ou mais tipos de fila no tipo de destino e exclui as origens.

    Pedidos em andamento e histórico, procedimentos do catálogo, permissões,
    cotas e orçamentos das origens são movidos para o destino antes da exclusão.
    """
    from app.services.tipo_fila_unificacao import unificar_tipos_fila as _unificar

    return UnificarTiposFilaOut(**_unificar(db, data.destino_id, data.origem_ids))


# ---------- CRUD Procedimentos (catálogo dinâmico) ----------
@router.get("/procedimentos", response_model=Pagina[ProcedimentoOut])
def listar_procedimentos(
    q: str = Query(default="", max_length=80),
    tipo_fila: str = Query(default="", max_length=80),
    ativos: bool | None = None,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=100000),
    request: Request = None,
    db: Session = Depends(get_db),
    ator: User = Depends(need_any_perm(*_PERMS_PACIENTES_LEITURA)),
):
    base = select(ProcedimentoCatalogo).order_by(ProcedimentoCatalogo.nome)
    filtros = []
    ordem_extra = None
    if q:
        q_limpo = q.strip()
        filtros.append(
            (ilike_sem_acento(db, ProcedimentoCatalogo.nome, q_limpo))
            | (ProcedimentoCatalogo.codigo.ilike(f"%{q_limpo}%"))
            | (ProcedimentoCatalogo.codigo_curto.ilike(f"%{q_limpo}%"))
        )
        ordem_extra = case(
            (prefixo_sem_acento(db, ProcedimentoCatalogo.nome, q_limpo), 0),
            (ProcedimentoCatalogo.codigo.ilike(f"{q_limpo}%"), 0),
            (ProcedimentoCatalogo.codigo_curto.ilike(f"{q_limpo}%"), 0),
            else_=1,
        )
    if tipo_fila:
        filtros.append(ilike_sem_acento(db, ProcedimentoCatalogo.tipo_fila, tipo_fila))
    if ativos is not None:
        filtros.append(ProcedimentoCatalogo.ativo == ativos)
    if filtros:
        if ordem_extra is not None:
            base = select(ProcedimentoCatalogo).where(*filtros).order_by(ordem_extra, ProcedimentoCatalogo.nome)
        else:
            base = select(ProcedimentoCatalogo).where(*filtros).order_by(ProcedimentoCatalogo.nome)
    total = db.exec(select(func.count()).select_from(base.subquery())).one() or 0
    meta = paginar(total, page, limit)
    rows = db.exec(base.offset(meta["offset"]).limit(limit)).all()

    if q and q.strip():
        try:
            from app.core.audit import registrar_log_pesquisa
            u_id = ator.id if ator else None
            u_nome = (ator.nome or ator.username) if ator else ""
            ua = request.headers.get("user-agent", "") if request else ""
            registrar_log_pesquisa("procedimentos", q.strip(), u_id, u_nome, ua, total)
        except Exception:
            pass

    return {"data": rows, "total": total, "page": meta["page"], "pages": meta["pages"]}


@router.post("/procedimentos", response_model=ProcedimentoOut, status_code=201)
def criar_procedimento(data: ProcedimentoIn, db: Session = Depends(get_db), _=Depends(need_perm("tfd_catalogo", "criar"))):
    codigo = data.codigo.strip()
    nome = data.nome.strip().upper()
    sem_cod = bool(data.sem_codigo_especifico)
    cod_fat = (data.codigo_faturamento_sigtap or "").strip()

    if sem_cod and not codigo:
        ultimo = db.exec(
            select(ProcedimentoCatalogo.codigo)
            .where(ProcedimentoCatalogo.codigo.like("99%"))
            .order_by(ProcedimentoCatalogo.codigo.desc())
        ).first()
        seq = 1
        if ultimo and len(ultimo) == 10 and ultimo.isdigit():
            try:
                seq = int(ultimo[2:]) + 1
            except Exception:
                seq = 1
        codigo = f"99{seq:08d}"

    dup = db.exec(
        select(ProcedimentoCatalogo).where(
            ProcedimentoCatalogo.codigo == codigo, ProcedimentoCatalogo.nome == nome
        )
    ).first()
    if dup:
        raise HTTPException(400, "Procedimento já cadastrado")
    obj = ProcedimentoCatalogo(
        codigo=codigo, nome=nome,
        tipo_fila=data.tipo_fila.strip().upper(),
        codigo_especialidade=data.codigo_especialidade.strip(),
        nome_especialidade=data.nome_especialidade.strip(),
        codigo_curto=data.codigo_curto.strip().upper(),
        sem_codigo_especifico=sem_cod,
        codigo_faturamento_sigtap=cod_fat,
        ativo=data.ativo,
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj



@router.put("/procedimentos/{pid}", response_model=ProcedimentoOut)
def atualizar_procedimento(pid: int, data: ProcedimentoIn, db: Session = Depends(get_db), _=Depends(need_perm("tfd_catalogo", "editar"))):
    obj = db.get(ProcedimentoCatalogo, pid)
    if not obj:
        raise HTTPException(404, "Procedimento não encontrado")
    codigo_antigo = (obj.codigo or "").strip()
    obj.codigo = data.codigo.strip()
    obj.nome = data.nome.strip().upper()
    obj.tipo_fila = data.tipo_fila.strip().upper()
    obj.codigo_especialidade = data.codigo_especialidade.strip()
    obj.nome_especialidade = data.nome_especialidade.strip()
    obj.codigo_curto = data.codigo_curto.strip().upper()
    obj.sem_codigo_especifico = bool(data.sem_codigo_especifico)
    obj.codigo_faturamento_sigtap = (data.codigo_faturamento_sigtap or "").strip()
    obj.ativo = data.ativo
    db.add(obj)

    # Se o procedimento possui código SIGTAP oficial, sincroniza eventuais itens de solicitação
    # que ainda apontam para o SIGTAP legado (99999...) pelo código antigo ou pelo mesmo nome.
    codigo_efetivo = obj.codigo_faturamento_sigtap or obj.codigo
    if (
        len(codigo_efetivo) == 10
        and codigo_efetivo.isdigit()
        and not codigo_efetivo.startswith("99999")
    ):
        from app.models.lab import ItemSolic, SigtapProcedimento

        sigtap_oficial = db.exec(
            select(SigtapProcedimento).where(SigtapProcedimento.codigo == codigo_efetivo)
        ).first()
        if sigtap_oficial:
            legados: list[SigtapProcedimento] = []
            if codigo_antigo.startswith("99999"):
                sp_cod = db.exec(
                    select(SigtapProcedimento).where(SigtapProcedimento.codigo == codigo_antigo)
                ).first()
                if sp_cod:
                    legados.append(sp_cod)
            if obj.nome:
                sps_nome = db.exec(
                    select(SigtapProcedimento).where(
                        SigtapProcedimento.codigo.like("99999%"),
                        func.upper(SigtapProcedimento.descricao) == obj.nome.upper(),
                    )
                ).all()
                for sp_n in sps_nome:
                    if sp_n.id not in {x.id for x in legados}:
                        legados.append(sp_n)

            for sigtap_legado in legados:
                if sigtap_legado.id != sigtap_oficial.id:
                    sigtap_legado.codigo_faturamento_sigtap = codigo_efetivo
                    db.add(sigtap_legado)
                    itens_legados = db.exec(
                        select(ItemSolic).where(ItemSolic.sigtap_id == sigtap_legado.id)
                    ).all()
                    for it in itens_legados:
                        it.sigtap_id = sigtap_oficial.id
                        db.add(it)

    db.commit()
    db.refresh(obj)
    return obj



@router.delete("/procedimentos/{pid}", status_code=204)
def excluir_procedimento(pid: int, db: Session = Depends(get_db), _=Depends(need_perm("tfd_catalogo", "excluir"))):
    obj = db.get(ProcedimentoCatalogo, pid)
    if not obj:
        raise HTTPException(404, "Procedimento não encontrado")
    db.delete(obj)
    db.commit()


@router.post("/procedimentos/unificar", response_model=UnificarProcedimentosOut)
def unificar_procedimentos(
    data: UnificarProcedimentosIn,
    db: Session = Depends(get_db),
    _=Depends(
        need_any_perm(
            "tfd_catalogo",
            "usuarios",
            "cfg_filas",
            "integracoes",
            acoes=("editar",),
        )
    ),
):
    """Unifica procedimentos do catálogo e reúne os pedidos na fila do destino."""
    from app.services.procedimento_unificacao import unificar_procedimentos as _unificar

    return UnificarProcedimentosOut(**_unificar(db, data.destino_id, data.origem_ids))


@router.post("/procedimentos/importar-vivver")
async def importar_procedimentos_vivver_csv(
    file: UploadFile = File(...),
    simular: bool = Query(default=True),
    substituir_existentes: bool = Query(default=False),
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_catalogo", "criar")),
):
    """Importa procedimentos do Vivver a partir de arquivo CSV.

    Regras aplicadas:
    - Mantém a tabela SIGTAP oficial como prioridade máxima: códigos presentes em
      ``sigtap_procedimentos`` nunca são sobrescritos por dados legados do Vivver.
    - Ignora procedimentos com status inativo. Se o CSV não tiver coluna de status
      (caso das exportações oficiais do Vivver), todos os registros são tratados
      como ativos.
    - Ignora procedimentos que já existem por padrão, com opção de
      substituir_existentes=True (exceto os protegidos pelo SIGTAP).
    - Cadastra os procedimentos com codigo_faturamento_sigtap='' (não liga ao BPA
      por padrão; o vínculo é uma decisão posterior do operador).
    - Suporta simulação prévia (simular=True), sem gravar nada.
    """
    _ = ator
    import csv
    import io

    conteudo_bytes = await file.read(50 * 1024 * 1024 + 1)
    if len(conteudo_bytes) > 50 * 1024 * 1024:
        raise HTTPException(400, "Arquivo CSV acima de 50MB.")
    if not conteudo_bytes:
        raise HTTPException(400, "Arquivo CSV vazio.")

    # Detecção de codificação (UTF-8 com ou sem BOM, ou Latin-1)
    texto = None
    for enc in ("utf-8-sig", "utf-8", "latin-1", "cp1252"):
        try:
            texto = conteudo_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if texto is None:
        raise HTTPException(400, "Não foi possível decodificar o arquivo CSV. Utilize UTF-8.")

    # Detecção de delimitador (, ou ;)
    primeira_linha = texto.splitlines()[0] if texto.splitlines() else ""
    delim = ";" if primeira_linha.count(";") > primeira_linha.count(",") else ","

    f_io = io.StringIO(texto)
    reader = csv.DictReader(f_io, delimiter=delim)
    if not reader.fieldnames:
        raise HTTPException(400, "Cabeçalho do CSV inválido ou não encontrado.")

    # Carrega procedimentos existentes no catálogo para busca rápida.
    # A identidade do procedimento é o código (nunca o nome: dois códigos
    # distintos podem compartilhar o mesmo nome).
    procs_existentes = db.exec(select(ProcedimentoCatalogo)).all()
    mapa_codigo = {
        p.codigo.strip(): p for p in procs_existentes if p.codigo and p.codigo.strip()
    }

    # Códigos oficiais já presentes na Tabela Unificada SIGTAP. Eles são a
    # prioridade absoluta e não podem ser sobrescritos por códigos legados.
    # Guardamos também a descrição oficial para batizar eventuais novos
    # registros do catálogo com o texto do SUS, nunca com o texto legado.
    from app.models.lab_exames import SigtapProcedimento

    sigtap_oficial: dict[str, str] = {}
    for cod_oficial, desc_oficial in db.exec(
        select(SigtapProcedimento.codigo, SigtapProcedimento.descricao)
    ).all():
        chave = (cod_oficial or "").strip()
        if chave:
            sigtap_oficial[chave] = (desc_oficial or "").strip()
    codigos_sigtap_oficiais = set(sigtap_oficial)

    total_linhas = 0
    ativos = 0
    inativos_ignorados = 0
    novos = 0
    existentes = 0
    protegidos_sigtap = 0
    inseridos = 0
    atualizados = 0

    amostra_novos = []
    amostra_existentes = []

    for row in reader:
        total_linhas += 1
        cod = (
            row.get("codigo_procedimento")
            or row.get("codprocedimento")
            or row.get("codigo")
            or ""
        ).strip()
        nome = (
            row.get("nome_procedimento")
            or row.get("nomprocedimento")
            or row.get("nome")
            or row.get("descricao")
            or ""
        ).strip().upper()

        if not cod or not nome:
            continue

        # Exportações oficiais do Vivver não trazem coluna de status. Nesse caso
        # o registro é ativo por definição; só ignoramos quando o arquivo diz
        # explicitamente que o procedimento está inativo.
        st_ativo_raw = None
        for campo_status in ("status_ativo", "ativo", "status", "situacao"):
            if row.get(campo_status) is not None:
                st_ativo_raw = row.get(campo_status)
                break
        st_ativo = (st_ativo_raw or "").strip().lower()
        if st_ativo and st_ativo not in (
            "sim", "s", "a", "1", "true", "ativo", "active", "habilitado"
        ):
            inativos_ignorados += 1
            continue
        ativos += 1

        tipo_fila = (
            row.get("forma_organizacao_descricao")
            or row.get("subgrupo_descricao")
            or row.get("categoria")
            or row.get("servico_tipo_nome")
            or "GERAL"
        ).strip().upper()[:80]

        # Extrai CBO sugerido se houver lista de CBOs autorizados
        cbos_str = row.get("cbos_codigos") or row.get("cbo") or ""
        cbo_sug = ""
        if cbos_str:
            tokens = [
                _re.sub(r"\D", "", t)
                for t in _re.split(r"[|,;/ ]+", str(cbos_str))
                if t.strip()
            ]
            med_cbo = next((c for c in tokens if c.startswith("225")), None)
            cbo_sug = (med_cbo or (tokens[0] if tokens else ""))[:10]

        sem_cod = cod.startswith("99") or not (len(cod) == 10 and cod.isdigit())
        eh_sigtap_oficial = cod in codigos_sigtap_oficiais
        # Em código oficial, o nome do catálogo segue a Tabela Unificada.
        nome_catalogo = (
            sigtap_oficial[cod].upper()
            if eh_sigtap_oficial and sigtap_oficial.get(cod)
            else nome
        )

        # Verifica se já existe por código (identidade estável do procedimento).
        obj_existente = mapa_codigo.get(cod)

        if obj_existente:
            existentes += 1
            # Prioridade SIGTAP: código oficial nunca é sobrescrito por legado,
            # mesmo com substituir_existentes=True.
            if eh_sigtap_oficial:
                protegidos_sigtap += 1
                acao = "Protegido (SIGTAP oficial)"
            else:
                acao = "Atualizar" if substituir_existentes else "Ignorar (já existe)"
            if len(amostra_existentes) < 15:
                amostra_existentes.append({
                    "codigo": cod,
                    "nome": nome,
                    "acao": acao,
                })
            if not simular and substituir_existentes and not eh_sigtap_oficial:
                obj_existente.nome = nome
                obj_existente.tipo_fila = tipo_fila
                if cbo_sug and not obj_existente.codigo_especialidade:
                    obj_existente.codigo_especialidade = cbo_sug
                obj_existente.sem_codigo_especifico = sem_cod
                # Nunca vincula automaticamente ao BPA: preserva eventual
                # de-para já configurado e mantém vazio quando ainda não há.
                obj_existente.ativo = True
                db.add(obj_existente)
                atualizados += 1
        else:
            novos += 1
            if len(amostra_novos) < 15:
                amostra_novos.append({
                    "codigo": cod,
                    "nome": nome_catalogo,
                    "tipo_fila": tipo_fila,
                    "cbo": cbo_sug,
                    "acao": "Cadastrar novo" if not eh_sigtap_oficial else "Cadastrar (SIGTAP oficial)",
                })
            if not simular:
                novo_proc = ProcedimentoCatalogo(
                    codigo=cod,
                    nome=nome_catalogo,
                    tipo_fila=tipo_fila,
                    codigo_especialidade=cbo_sug,
                    nome_especialidade="",
                    codigo_curto=tipo_fila[:10],
                    sem_codigo_especifico=sem_cod,
                    codigo_faturamento_sigtap="",  # Não liga ao BPA automaticamente
                    ativo=True,
                )
                db.add(novo_proc)
                mapa_codigo[cod] = novo_proc
                inseridos += 1

    if not simular:
        db.commit()

    return {
        "sucesso": True,
        "simulacao": simular,
        "substituir_existentes": substituir_existentes,
        "total_linhas": total_linhas,
        "ativos": ativos,
        "inativos_ignorados": inativos_ignorados,
        "novos": novos,
        "existentes": existentes,
        "protegidos_sigtap": protegidos_sigtap,
        "inseridos": inseridos,
        "atualizados": atualizados,
        "amostra_novos": amostra_novos,
        "amostra_existentes": amostra_existentes,
        "mensagem": (
            f"Simulação concluída: {novos} novos procedimentos para importar, "
            f"{existentes} já existentes ({protegidos_sigtap} protegidos pelo SIGTAP) "
            f"e {inativos_ignorados} inativos ignorados."
            if simular
            else f"Importação concluída com sucesso: {inseridos} novos inseridos, "
            f"{atualizados} atualizados, {protegidos_sigtap} protegidos pelo SIGTAP "
            f"e {inativos_ignorados} inativos ignorados."
        ),
    }


# ---------- CRUD Especialidades (CBO) ----------
@router.get("/cids")
def buscar_cids_tfd(
    q: str = Query(default="", min_length=1, max_length=80),
    db: Session = Depends(get_db),
    ator: User = Depends(need_any_perm("tfd_exames", "tfd_fila_lancamento", "tfd_medico", "tfd", "tfd_agenda", "tfd_catalogo")),
):
    """Busca rápida de CID-10 por código ou descrição para a regulação do TFD."""
    termo = f"%{q.strip()}%"
    cids = db.exec(
        select(SigtapCid)
        .where(
            or_(
                SigtapCid.cid.ilike(termo),
                ilike_sem_acento(db, SigtapCid.descricao, q.strip()),
            )
        )
        .order_by(SigtapCid.cid.asc())
        .limit(50)
    ).all()

    vistos = set()
    resultado = []
    for c in cids:
        if c.cid not in vistos:
            vistos.add(c.cid)
            resultado.append({"codigo": c.cid, "descricao": c.descricao})
    return resultado


@router.get("/especialidades", response_model=Pagina[EspecialidadeOut])
def listar_especialidades(
    q: str = Query(default="", max_length=80),
    cbo: str = Query(default="", max_length=20),
    ativos: bool | None = None,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=100000),
    db: Session = Depends(get_db),
    _=Depends(need_any_perm(*_PERMS_PACIENTES_LEITURA)),
):
    from app.services.cbo_normalizacao import (
        especialidade_pertence_ao_cbo,
        limpar_codigo_cbo,
        sanitizar_texto_cbo,
    )

    p_q = q if isinstance(q, str) else ""
    p_cbo = limpar_codigo_cbo(cbo) if isinstance(cbo, str) else ""
    p_ativos = ativos if (isinstance(ativos, bool) or ativos is None) else None
    p_page = page if isinstance(page, int) and page > 0 else 1
    p_limit = limit if isinstance(limit, int) and limit > 0 else 100

    base = select(Especialidade).order_by(Especialidade.nome)
    if p_ativos is not None:
        base = base.where(Especialidade.ativo == p_ativos)
    rows = list(db.exec(base).all())

    if p_cbo:
        from app.models.lab_exames import SigtapOcupacao
        oc = db.exec(select(SigtapOcupacao).where(SigtapOcupacao.cbo == p_cbo)).first()
        oc_desc = oc.descricao if oc else ""
        rows = [
            r for r in rows
            if especialidade_pertence_ao_cbo(r.nome, r.codigo_cbo, p_cbo, oc_desc)
        ]

    if p_q.strip():
        termo = sanitizar_texto_cbo(p_q)
        rows = [
            r for r in rows
            if termo in sanitizar_texto_cbo(r.nome)
            or termo in sanitizar_texto_cbo(r.codigo_cbo)
        ]

    total = len(rows)
    meta = paginar(total, p_page, p_limit)
    return {"data": rows[meta["offset"]:meta["offset"] + p_limit], "total": total, "page": meta["page"], "pages": meta["pages"]}


@router.get("/cbo-especialidades")
def especialidades_por_cbo(
    cbo: str = Query(..., max_length=20),
    db: Session = Depends(get_db),
    _=Depends(need_any_perm(*_PERMS_PACIENTES_LEITURA)),
):
    """Retorna especialidades, áreas/subgrupos SIGTAP e profissionais ativos compatíveis com o CBO."""
    from app.models.lab_exames import SigtapCbo, SigtapOcupacao, SigtapProcedimento
    from app.services.cbo_normalizacao import (
        CBO_ESPECIALIDADES_CANONICAS,
        especialidade_pertence_ao_cbo,
        limpar_codigo_cbo,
        profissional_atende_cbo,
    )
    from app.services.sigtap_hierarquia import decompor_codigo_sigtap

    cbo_norm = limpar_codigo_cbo(cbo)
    if not cbo_norm:
        return {"cbo": "", "descricao": "", "especialidades": [], "areas": [], "subgrupos": [], "profissionais": []}

    sc_ref = db.exec(select(SigtapCbo).where(SigtapCbo.cbo == cbo_norm)).first()
    oc = db.exec(select(SigtapOcupacao).where(SigtapOcupacao.cbo == cbo_norm)).first()
    desc_cbo = (
        (sc_ref.descricao if sc_ref and sc_ref.descricao else "")
        or (oc.descricao if oc and oc.descricao else "")
        or CBO_PARA_NOME_CANONICO.get(cbo_norm, "")
    )

    esps_ativas = list(db.exec(select(Especialidade).where(Especialidade.ativo == True).order_by(Especialidade.nome)).all())  # noqa: E712
    filtradas = [
        {"id": e.id, "codigo_cbo": e.codigo_cbo, "nome": e.nome, "ativo": e.ativo}
        for e in esps_ativas
        if especialidade_pertence_ao_cbo(e.nome, e.codigo_cbo, cbo_norm, desc_cbo)
    ]

    if not filtradas:
        for cbo_c, nome_c, _r, _t in CBO_ESPECIALIDADES_CANONICAS:
            if cbo_c == cbo_norm:
                filtradas.append({"id": None, "codigo_cbo": cbo_c, "nome": nome_c, "ativo": True})
                break
        if not filtradas and desc_cbo:
            filtradas.append({"id": None, "codigo_cbo": cbo_norm, "nome": desc_cbo, "ativo": True})

    profissionais_out: list[dict] = []
    medicos_ativos = list(
        db.exec(
            select(Medico)
            .where(Medico.ativo != False)  # noqa: E712
            .where(~Medico.cbo_codigo.like("7823%"))
            .order_by(Medico.nome)
        ).all()
    )
    for m in medicos_ativos:
        if "motorista" in (m.nome or "").lower():
            continue
        if profissional_atende_cbo(m, cbo_norm, desc_cbo):
            conselho = f"{m.conselho_tipo or 'CRM'}/{m.conselho_uf or 'MG'} {m.crm}".strip() if m.crm else ""
            profissionais_out.append({
                "id": m.id,
                "nome": m.nome,
                "cbo_codigo": m.cbo_codigo or "",
                "cbo_descricao": m.cbo_descricao or "",
                "conselho": conselho,
                "especialidade": m.especialidade or "",
                "especialidades": m.especialidades or "",
            })

    cods_procs = {
        sc.procedimento_codigo
        for sc in db.exec(select(SigtapCbo).where(SigtapCbo.cbo == cbo_norm)).all()
        if sc.procedimento_codigo
    }
    areas_map: dict[str, str] = {}
    subgrupos_map: dict[str, str] = {}
    if cods_procs:
        procs = db.exec(
            select(SigtapProcedimento).where(SigtapProcedimento.codigo.in_(list(cods_procs)[:1500]))
        ).all()
        for p in procs:
            info = decompor_codigo_sigtap(p.codigo)
            gc = p.grupo_codigo or info["grupo_codigo"]
            gn = p.grupo_nome or info["grupo_nome"]
            sc_cod = p.subgrupo_codigo or info["subgrupo_codigo"]
            sn = p.subgrupo_nome or info["subgrupo_nome"]
            if gc:
                areas_map[gc] = gn
            if sc_cod:
                subgrupos_map[sc_cod] = sn

    return {
        "cbo": cbo_norm,
        "descricao": desc_cbo,
        "especialidades": filtradas,
        "areas": [{"codigo": k, "nome": v} for k, v in sorted(areas_map.items())],
        "subgrupos": [{"codigo": k, "nome": v} for k, v in sorted(subgrupos_map.items())],
        "profissionais": profissionais_out,
    }


@router.post("/especialidades/unificar-duplicados")
def unificar_especialidades_duplicadas(
    db: Session = Depends(get_db),
    _=Depends(need_perm("tfd_catalogo", "editar")),
):
    """Normaliza e unifica cadastros duplicados de CBOs/especialidades no banco de dados."""
    from app.services.cbo_normalizacao import unificar_cbos_duplicados

    return unificar_cbos_duplicados(db)


@router.post("/especialidades", response_model=EspecialidadeOut, status_code=201)
def criar_especialidade(data: EspecialidadeIn, db: Session = Depends(get_db), _=Depends(need_perm("tfd_catalogo", "criar"))):
    from app.services.cbo_normalizacao import encontrar_especialidade_equivalente, limpar_codigo_cbo

    cbo = limpar_codigo_cbo(data.codigo_cbo)
    nome = " ".join((data.nome or "").strip().split())
    distinto = bool(getattr(data, "tipo_profissional_distinto", False))
    dup, motivo = encontrar_especialidade_equivalente(
        db, nome, cbo, tipo_profissional_distinto=distinto
    )
    if dup:
        raise HTTPException(400, motivo or "CBO já cadastrado")
    obj = Especialidade(
        codigo_cbo=cbo, nome=nome, ativo=data.ativo,
        tipo_profissional_distinto=distinto,
    )
    db.add(obj)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            400,
            f"CBO {cbo or '(vazio)'} já cadastrado. Marque 'tipo de profissional distinto' "
            "para permitir outro profissional com o mesmo CBO.",
        )
    db.refresh(obj)
    return obj


@router.put("/especialidades/{eid}", response_model=EspecialidadeOut)
def atualizar_especialidade(eid: int, data: EspecialidadeIn, db: Session = Depends(get_db), _=Depends(need_perm("tfd_catalogo", "editar"))):
    from app.services.cbo_normalizacao import encontrar_especialidade_equivalente, limpar_codigo_cbo

    obj = db.get(Especialidade, eid)
    if not obj:
        raise HTTPException(404, "Especialidade não encontrada")
    cbo = limpar_codigo_cbo(data.codigo_cbo)
    nome = " ".join((data.nome or "").strip().split())
    distinto = bool(getattr(data, "tipo_profissional_distinto", False))
    dup, motivo = encontrar_especialidade_equivalente(
        db, nome, cbo, exclude_id=eid, tipo_profissional_distinto=distinto
    )
    if dup:
        raise HTTPException(400, motivo or "CBO já cadastrado")
    obj.codigo_cbo = cbo
    obj.nome = nome
    obj.ativo = data.ativo
    obj.tipo_profissional_distinto = distinto
    db.add(obj)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            400,
            f"CBO {cbo or '(vazio)'} já cadastrado. Marque 'tipo de profissional distinto' "
            "para permitir outro profissional com o mesmo CBO.",
        )
    db.refresh(obj)
    return obj



@router.delete("/especialidades/{eid}", status_code=204)
def excluir_especialidade(eid: int, db: Session = Depends(get_db), _=Depends(need_perm("tfd_catalogo", "excluir"))):
    obj = db.get(Especialidade, eid)
    if not obj:
        raise HTTPException(404, "Especialidade não encontrada")
    db.delete(obj)
    db.commit()


# ---------- Faturamento ----------
@router.get("/faturamento", response_model=Pagina[FaturaOut])
def listar_faturas(
    competencia: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=100000),
    db: Session = Depends(get_db),
    _=Depends(need_perm("tfd_faturamento")),
):
    base = (
        select(Faturamento, Paciente.nome)
        .join(Paciente, Faturamento.paciente_id == Paciente.id)
        .where((Paciente.eh_teste == False) | (Paciente.eh_teste.is_(None)))
        .order_by(Faturamento.id.desc())
    )
    if competencia:
        base = base.where(Faturamento.competencia == competencia)
    total = db.exec(select(func.count()).select_from(base.subquery())).one() or 0
    meta = paginar(total, page, limit)
    out: list[FaturaOut] = []
    for f, nome_pac in db.exec(base.offset(meta["offset"]).limit(limit)).all():
        out.append(
            FaturaOut(
                **f.model_dump(),
                paciente_nome=nome_pac or "?",
                total=round(float(f.valor) * f.quantidade, 2),
            )
        )
    return {"data": out, "total": total, "page": meta["page"], "pages": meta["pages"]}


@router.get("/faturamento/exportar")
def exportar_faturamento(
    competencia: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_faturamento")),
):
    """Faturamento TFD em XLSX respeitando a competência ativa."""
    from app.services.export_xlsx import resposta_xlsx

    base = (
        select(Faturamento, Paciente.nome)
        .join(Paciente, Faturamento.paciente_id == Paciente.id)
        .where((Paciente.eh_teste == False) | (Paciente.eh_teste.is_(None)))
        .order_by(Faturamento.id.desc())
    )
    if competencia:
        base = base.where(Faturamento.competencia == competencia)
    linhas = []
    for f, nome_pac in db.exec(base.limit(20000)).all():
        linhas.append({
            "paciente": nome_pac or "?", "procedimento": f.procedimento,
            "sigtap": f.codigo_sigtap or "", "competencia": f.competencia,
            "qtd": f.quantidade, "valor": float(f.valor or 0),
            "total": round(float(f.valor or 0) * f.quantidade, 2),
            "tipo": f.tipo, "status": f.status,
        })
    return resposta_xlsx(
        f"Faturamento TFD{f' — {competencia}' if competencia else ''}",
        ator.nome or ator.username,
        [
            {"chave": "paciente", "rotulo": "Paciente", "largura": 32},
            {"chave": "procedimento", "rotulo": "Procedimento", "largura": 40},
            {"chave": "sigtap", "rotulo": "Código SIGTAP", "largura": 16},
            {"chave": "competencia", "rotulo": "Competência", "largura": 12},
            {"chave": "qtd", "rotulo": "Qtd", "largura": 8},
            {"chave": "valor", "rotulo": "Valor unit.", "largura": 14, "formato": "moeda"},
            {"chave": "total", "rotulo": "Total", "largura": 14, "formato": "moeda"},
            {"chave": "tipo", "rotulo": "Tipo", "largura": 10},
            {"chave": "status", "rotulo": "Status", "largura": 12},
        ],
        linhas, "faturamento_tfd",
    )


@router.post("/faturamento", response_model=FaturaOut, status_code=201)
def criar_fatura(data: FaturaIn, db: Session = Depends(get_db), _=Depends(need_perm("tfd_faturamento", "criar"))):
    if not db.get(Paciente, data.paciente_id):
        raise HTTPException(404, "Paciente não encontrado")
    payload = data.model_dump()
    cod_sigtap = (data.codigo_sigtap or "").strip()
    if cod_sigtap:
        from app.models.lab_exames import SigtapProcedimento
        proc = db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == cod_sigtap)).first()
        if proc:
            val_sigtap = float(round(float(proc.valor_sa + proc.valor_sp + proc.valor_sh), 2))
            payload["valor"] = val_sigtap
    payload["status"] = "pendente"
    obj = Faturamento(**payload)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return FaturaOut(
        **obj.model_dump(), total=float(round(float(obj.valor) * obj.quantidade, 2))
    )


@router.put("/faturamento/{fid}", response_model=FaturaOut)
def atualizar_fatura(
    fid: int, data: FaturaIn, db: Session = Depends(get_db), _=Depends(need_perm("tfd_faturamento", "editar"))
):
    obj = db.get(Faturamento, fid)
    if not obj:
        raise HTTPException(404, "Fatura não encontrada")
    payload = data.model_dump()
    cod_sigtap = (data.codigo_sigtap or "").strip()
    if cod_sigtap:
        from app.models.lab_exames import SigtapProcedimento
        proc = db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == cod_sigtap)).first()
        if proc:
            val_sigtap = float(round(float(proc.valor_sa + proc.valor_sp + proc.valor_sh), 2))
            payload["valor"] = val_sigtap
    for k, v in payload.items():
        setattr(obj, k, v)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    pac = db.get(Paciente, obj.paciente_id)
    return FaturaOut(
        **obj.model_dump(),
        paciente_nome=pac.nome if pac else "",
        total=float(round(float(obj.valor) * obj.quantidade, 2)),
    )


@router.delete("/faturamento/{fid}", status_code=204)
def excluir_fatura(fid: int, db: Session = Depends(get_db), _=Depends(need_perm("tfd_faturamento", "excluir"))):
    obj = db.get(Faturamento, fid)
    if not obj:
        raise HTTPException(404, "Fatura não encontrada")
    db.delete(obj)
    db.commit()


# ---------- Quadro de viagens: fila de espera p/ transporte ----------
def _eh_psf(destino: str) -> bool:
    """Destino é PSF de origem (padrão e-SUS "N - ESF ..."), não cidade."""
    s = (destino or "").strip()
    return bool(
        _re.match(r"^\d+\s*-\s*(ESF|PSF|UBS)\b", s, _re.IGNORECASE)
        or _re.match(r"^(ESF|PSF|UBS)\b", s, _re.IGNORECASE)
    )


def _fila_out(db: Session, o) -> ViagemFilaOut:
    pac = db.get(Paciente, o.paciente_id)
    return ViagemFilaOut(
        **o.model_dump(),
        paciente_nome=pac.nome if pac else "?",
        paciente_cpf=pac.cpf if pac else "",
        paciente_nascimento=pac.nascimento if pac else None,
    )


@router.get("/viagens-fila", response_model=list[ViagemFilaOut])
def listar_fila_viagem(
    destino: str = Query(default="", max_length=120),
    psf: str = Query(default="", max_length=150),
    status_: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    _=Depends(need_perm("tfd_viagens")),
):
    base = select(ViagemFila).order_by(ViagemFila.created_at)
    filtros = []
    if destino or psf:
        # PSF e cidade convivem em ViagemFila.destino (legado puxar); como o
        # volume da fila é pequeno, aplica-se o recorte em Python p/ precisão.
        todos = list(db.exec(select(ViagemFila)).all())
        if destino:
            termo = normalizar_busca(destino)
            todos = [o for o in todos
                     if termo in normalizar_busca(o.destino) and not _eh_psf(o.destino)]
        if psf:
            termo = normalizar_busca(psf)
            todos = [o for o in todos
                     if _eh_psf(o.destino) and (
                         termo in normalizar_busca(o.destino)
                         or termo in normalizar_busca(o.unidade)
                     )]
        ids = {o.id for o in todos}
        filtros.append(ViagemFila.id.in_(ids) if ids else ViagemFila.id == -1)
    if status_:
        filtros.append(ViagemFila.status == status_)
    else:
        filtros.append(ViagemFila.status.in_(["aguardando", "alocado"]))
    if filtros:
        base = select(ViagemFila).where(*filtros).order_by(ViagemFila.created_at)
    return [_fila_out(db, o) for o in db.exec(base).all()]


@router.post("/viagens-fila", response_model=ViagemFilaOut, status_code=201)
def criar_fila_viagem(
    data: ViagemFilaIn, db: Session = Depends(get_db), _=Depends(need_perm("tfd_viagens", "criar"))
):
    if not db.get(Paciente, data.paciente_id):
        raise HTTPException(404, "Paciente não encontrado")
    dados = data.model_dump()
    if data.acompanhante_id:
        acomp = db.get(Paciente, data.acompanhante_id)
        if not acomp:
            raise HTTPException(404, "Acompanhante não encontrado")
        if acomp.id == data.paciente_id:
            raise HTTPException(400, "Acompanhante não pode ser o próprio paciente")
        dados["acompanhante"] = True
        dados["acompanhante_nome"] = (data.acompanhante_nome or acomp.nome)[:150]
        dados["acompanhante_cpf"] = (data.acompanhante_cpf or acomp.cpf or "")[:14]
    elif data.acompanhante and not (data.acompanhante_nome or "").strip():
        dados["acompanhante_nome"] = ""
    obj = ViagemFila(**dados)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _fila_out(db, obj)


@router.post("/viagens-fila/lote")
def atualizar_fila_viagem_lote(
    data: ViagemFilaLoteIn,
    db: Session = Depends(get_db),
    _=Depends(need_perm("tfd_viagens", "editar")),
):
    """Edita vários registros da fila de viagens em uma única transação.

    Só os campos enviados são alterados (campos ausentes/nulos são ignorados).
    """
    ids = sorted(set(data.ids))
    campos = data.model_dump(exclude_unset=True, exclude={"ids"})
    campos = {k: v for k, v in campos.items() if v is not None}
    if not campos:
        raise HTTPException(400, "Informe ao menos um campo para atualizar em lote.")
    if campos.get("status") == "alocado":
        raise HTTPException(
            400,
            "Alocar em lote não é permitido por aqui: use o quadro de viagens para "
            "vincular os pacientes a uma viagem.",
        )
    if "destino" in campos:
        campos["destino"] = (campos["destino"] or "").strip().upper()
        if len(campos["destino"]) < 2:
            raise HTTPException(400, "Informe um destino válido.")

    objs = list(
        db.exec(select(ViagemFila).where(ViagemFila.id.in_(ids)).with_for_update()).all()
    )
    encontrados = {o.id for o in objs}
    for obj in objs:
        for campo, valor in campos.items():
            setattr(obj, campo, valor)
        db.add(obj)
    db.commit()
    return {
        "atualizados": len(objs),
        "nao_encontrados": [i for i in ids if i not in encontrados],
    }


@router.put("/viagens-fila/{fid}", response_model=ViagemFilaOut)
def atualizar_fila_viagem(
    fid: int, data: ViagemFilaIn, db: Session = Depends(get_db), _=Depends(need_perm("tfd_viagens", "editar"))
):
    obj = db.get(ViagemFila, fid)
    if not obj:
        raise HTTPException(404, "Registro não encontrado")
    if not db.get(Paciente, data.paciente_id):
        raise HTTPException(404, "Paciente não encontrado")
    dados = data.model_dump()
    if data.acompanhante_id:
        acomp = db.get(Paciente, data.acompanhante_id)
        if not acomp:
            raise HTTPException(404, "Acompanhante não encontrado")
        if acomp.id == data.paciente_id:
            raise HTTPException(400, "Acompanhante não pode ser o próprio paciente")
        dados["acompanhante"] = True
        dados["acompanhante_nome"] = (data.acompanhante_nome or acomp.nome)[:150]
        dados["acompanhante_cpf"] = (data.acompanhante_cpf or acomp.cpf or "")[:14]
    elif not data.acompanhante:
        dados["acompanhante_id"] = None
        dados["acompanhante_nome"] = ""
        dados["acompanhante_cpf"] = ""
    for k, v in dados.items():
        setattr(obj, k, v)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _fila_out(db, obj)


@router.delete("/viagens-fila/{fid}", status_code=204)
def excluir_fila_viagem(
    fid: int,
    motivo: str = "",
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_viagens", "excluir")),
):
    obj = db.get(ViagemFila, fid)
    if not obj:
        raise HTTPException(404, "Registro não encontrado")
    if obj.status == "alocado":
        raise HTTPException(400, "Devolva o paciente à fila antes de excluir")
    motivo_limpo = (motivo or "").strip()
    if not motivo_limpo:
        raise HTTPException(400, "Informe a justificativa para remover o pedido da fila de viagens.")
    import json as _json
    from app.models.audit import AuditLog

    usuario_nome = (getattr(ator, "nome", "") or getattr(ator, "username", "") or "Operador")[:120]
    obs_extra = f"[Cancelado por {usuario_nome}: {motivo_limpo}]"
    obj.status = "cancelado"
    obj.motivo_cancelamento = motivo_limpo[:500]
    obj.observacoes = (f"{obj.observacoes} | {obs_extra}" if obj.observacoes else obs_extra)[:500]
    db.add(obj)
    db.add(AuditLog(
        user_id=ator.id,
        user_name=usuario_nome,
        action="TFD_VIAGEM_FILA_CANCEL",
        entity="TFD_VIAGEM_FILA",
        entity_id=obj.id,
        details=_json.dumps({
            "evento": "cancelamento_fila_viagem",
            "motivo": motivo_limpo[:500],
            "paciente_id": obj.paciente_id,
            "destino": obj.destino,
        }, ensure_ascii=False)[:2000],
        timestamp=agora_local_naive(),
    ))
    db.commit()


def _chave_agrupamento_agendado(e) -> tuple:
    """Uma pessoa por dia/destino: vários procedimentos geram um só transporte.

    O mesmo paciente pode ter consulta e vários exames marcados para o mesmo
    dia e local; todos são atendidos na mesma viagem e não podem duplicar a
    pessoa na fila nem no quadro.
    """
    return (
        int(e.paciente_id),
        e.data_agendada.isoformat() if e.data_agendada else "",
        (e.unidade_nome or e.destino or "").strip().upper(),
    )


def _chave_viagem_fila(f) -> tuple:
    return (
        int(f.paciente_id),
        f.data_consulta.isoformat() if f.data_consulta else "",
        (f.unidade or f.destino or "").strip().upper(),
    )


def _agrupar_agendados(exames: list) -> list[dict]:
    """Agrupa pedidos agendados do mesmo paciente/dia/destino em um candidato."""
    grupos: dict[tuple, dict] = {}
    for e in exames:
        chave = _chave_agrupamento_agendado(e)
        grupo = grupos.get(chave)
        if not grupo:
            grupo = {
                "paciente_id": int(e.paciente_id),
                "exame_fila_id": int(e.id),
                "exame_fila_ids": [],
                "exames": [],
                "destino": (e.unidade_nome or e.destino or "").strip() or "A definir",
                "unidade": e.unidade_nome or "",
                "data_agendada": e.data_agendada,
                "hora_agendada": "",
                "prioridade": e.prioridade or "rotina",
            }
            grupos[chave] = grupo
        grupo["exame_fila_ids"].append(int(e.id))
        texto = (e.exame or "").strip()
        if texto and texto not in grupo["exames"]:
            grupo["exames"].append(texto)
        if not grupo["hora_agendada"] and e.hora_agendada:
            grupo["hora_agendada"] = e.hora_agendada
        if (e.prioridade or "") == "urgente":
            grupo["prioridade"] = "urgente"
    return list(grupos.values())


def _candidatos_puxar(db: Session, data: str | None) -> list[dict]:
    """Agendados ainda fora da fila de transporte (uma pessoa por dia/destino)."""
    base = select(ExameFila).where(
        ExameFila.ativo == True,  # noqa: E712
        ExameFila.status == "agendado",
        ExameFila.ignorar_fila_viagem == False,  # noqa: E712
    )
    if data:
        try:
            dt_cand = date.fromisoformat(data)
            base = select(ExameFila).where(
                ExameFila.ativo == True,  # noqa: E712
                ExameFila.status == "agendado",
                ExameFila.ignorar_fila_viagem == False,  # noqa: E712
                ExameFila.data_agendada == dt_cand,
            )
        except ValueError:
            return []
    existentes = list(
        db.exec(
            select(ViagemFila).where(ViagemFila.status.in_(["aguardando", "alocado"]))
        ).all()
    )
    existentes_ids = {o.exame_fila_id for o in existentes if o.exame_fila_id}
    existentes_chaves = {_chave_viagem_fila(o) for o in existentes}

    exames = [
        e
        for e in db.exec(base.order_by(ExameFila.data_agendada, ExameFila.id)).all()
        if e.id not in existentes_ids and _chave_agrupamento_agendado(e) not in existentes_chaves
    ]
    return _agrupar_agendados(exames)


def _candidato_out(db: Session, grupo: dict) -> dict:
    pac = db.get(Paciente, grupo["paciente_id"])
    return {
        "exame_fila_id": grupo["exame_fila_id"],
        "exame_fila_ids": grupo["exame_fila_ids"],
        "paciente_id": grupo["paciente_id"],
        "paciente_nome": pac.nome if pac else "?",
        "exame": " · ".join(grupo["exames"])[:300],
        "destino": grupo["destino"],
        "unidade": grupo["unidade"],
        "data_agendada": grupo["data_agendada"].isoformat() if grupo["data_agendada"] else "",
        "hora_agendada": grupo["hora_agendada"] or "",
        "prioridade": grupo["prioridade"] or "rotina",
    }


@router.get("/viagens-fila/candidatos-agendados")
def candidatos_puxar(
    data: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    db: Session = Depends(get_db),
    _=Depends(need_perm("tfd_viagens")),
):
    """Prévia do puxar-agendados: uma pessoa por dia/destino (procedimentos somados)."""
    return [_candidato_out(db, g) for g in _candidatos_puxar(db, data)]


@router.post("/viagens-fila/puxar-agendados", response_model=dict)
def puxar_agendados(
    data: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    corpo: dict | None = Body(default=None),
    db: Session = Depends(get_db),
    _=Depends(need_perm("tfd_viagens", "criar")),
):
    """Traz exames/consultas com data marcada para a fila de transporte.

    Vários procedimentos do mesmo paciente no mesmo dia/destino geram uma
    única entrada na fila (a pessoa viaja uma vez). Os procedimentos são
    somados no campo de tratamento.

    body {"ids": [...]} limita aos selecionados no dialog; sem "ids",
    mantém o comportamento legado (todos os candidatos).
    """
    ids = None
    if isinstance(corpo, dict) and "ids" in corpo:
        ids = corpo.get("ids") or []
        try:
            ids = {int(i) for i in ids}
        except (TypeError, ValueError):
            raise HTTPException(400, "IDs inválidos")
    criados = 0
    ignorados = 0
    for grupo in _candidatos_puxar(db, data):
        ids_grupo = set(grupo["exame_fila_ids"])
        if ids is not None and not (ids_grupo & ids):
            ignorados += 1
            continue
        try:
            with db.begin_nested():
                db.add(ViagemFila(
                    paciente_id=grupo["paciente_id"],
                    destino=grupo["destino"],
                    unidade=grupo["unidade"],
                    tratamento=(" · ".join(grupo["exames"]))[:150],
                    data_consulta=grupo["data_agendada"],
                    hora_consulta=grupo["hora_agendada"] or "",
                    acompanhante=False,
                    prioridade=grupo["prioridade"] or "rotina",
                    status="aguardando",
                    exame_fila_id=grupo["exame_fila_id"],
                ))
                db.flush()
            criados += 1
        except IntegrityError:
            ignorados += 1
    db.commit()
    return {"criados": criados, "ignorados": ignorados}


@router.post("/viagens-fila/ignorar-agendados", response_model=dict)
def ignorar_agendados_fila(
    corpo: dict = Body(...),
    db: Session = Depends(get_db),
    _=Depends(need_perm("tfd_viagens", "editar")),
):
    """Marca exames agendados para que não apareçam mais na lista de puxar para a fila de viagens.

    Como a prévia agrupa vários procedimentos do mesmo paciente/dia/destino em
    uma pessoa, ignorar uma pessoa ignora também todos os procedimentos que
    formam aquele grupo.
    """
    raw_ids = corpo.get("ids") if isinstance(corpo, dict) else None
    if not isinstance(raw_ids, list) or not raw_ids:
        raise HTTPException(400, "Informe ao menos um pedido para ignorar.")
    try:
        ids = [int(i) for i in raw_ids]
    except (TypeError, ValueError):
        raise HTTPException(400, "IDs inválidos.")
    selecionados = set(ids)
    ids_expandidos: set[int] = set(ids)
    try:
        for grupo in _candidatos_puxar(db, None):
            if selecionados & set(grupo["exame_fila_ids"]):
                ids_expandidos.update(grupo["exame_fila_ids"])
    except Exception:
        pass
    itens = list(db.exec(select(ExameFila).where(ExameFila.id.in_(ids_expandidos))).all())
    atualizados = 0
    for ex in itens:
        if not ex.ignorar_fila_viagem:
            ex.ignorar_fila_viagem = True
            db.add(ex)
            atualizados += 1
    db.commit()
    return {"ignorados": atualizados}


# ---------- Quadro semanal: dia por destino + frota ----------
def _assentos(db: Session, viagem_id: int) -> tuple[int, int]:
    """(ocupados, capacidade): cada presente conta 1 assento +1 p/ acompanhante."""
    viagem = db.get(Viagem, viagem_id)
    cap = 0
    if viagem and viagem.veiculo_id:
        veh = db.get(Veiculo, viagem.veiculo_id)
        cap = veh.capacidade if veh else 0
    ocup = 0
    for p in db.exec(select(ViagemPaciente).where(ViagemPaciente.viagem_id == viagem_id)).all():
        if not p.presente:
            continue
        tem_acomp = bool((p.acompanhante or "").strip() or getattr(p, "acompanhante_id", None))
        ocup += 2 if tem_acomp else 1
    return ocup, cap


def _passageiro_out(db: Session, p) -> dict:
    pac = db.get(Paciente, p.paciente_id)
    acomp_id = getattr(p, "acompanhante_id", None)
    acomp = db.get(Paciente, acomp_id) if acomp_id else None
    acomp_nome = (p.acompanhante or "").strip() or (acomp.nome if acomp else "")
    prio = getattr(p, "prioridade", "") or ""
    if not prio and p.viagem_fila_id:
        vf = db.get(ViagemFila, p.viagem_fila_id)
        if vf and vf.prioridade:
            prio = vf.prioridade
    return {
        "id": p.id, "viagem_id": p.viagem_id, "paciente_id": p.paciente_id,
        "paciente_nome": pac.nome if pac else "?",
        "paciente_cpf": pac.cpf if pac else "",
        "paciente_nascimento": pac.nascimento.isoformat() if pac and pac.nascimento else None,
        "acompanhante": acomp_nome, "presente": p.presente,
        "acompanhante_id": acomp_id,
        "acompanhante_nome": acomp.nome if acomp else acomp_nome,
        "acompanhante_cpf": getattr(p, "acompanhante_cpf", "") or (acomp.cpf if acomp else ""),
        "acompanhante_nascimento": acomp.nascimento.isoformat() if acomp and acomp.nascimento else None,
        "viagem_fila_id": p.viagem_fila_id,
        "prioridade": prio,
        "tratamento": p.tratamento or "", "unidade": p.unidade or "",
        "hora_consulta": p.hora_consulta or "",
        "observacoes": getattr(p, "observacoes", "") or "",
    }


DURACAO_PADRAO_MIN = 9 * 60


def _somar_horas_hhmm(hhmm: str, horas: int = 9) -> str:
    m_min = _minutos(hhmm)
    if m_min is None:
        return ""
    total = (m_min + horas * 60) % (24 * 60)
    return f"{total // 60:02d}:{total % 60:02d}"


def _calcular_horario_automatico_viagem(
    db: Session,
    destino: str,
    data_viagem: date,
    fila_itens: list[ViagemFila] | None = None,
    viagem_id: int | None = None,
) -> tuple[str, str]:
    """Calcula automaticamente hora_saida e hora_retorno para a viagem.

    Prioridade:
    1) Menor horário de consulta dos pacientes aguardando na fila / embarcados no dia (-2h, piso 05:00 se >=07:00);
    2) Último horário padrão usado em viagens anteriores para o mesmo destino;
    3) Padrão operacional TFD ("05:00").
    """
    dest_norm = (destino or "").strip().upper()
    horas_consulta: list[int] = []

    itens = fila_itens
    if itens is None and dest_norm:
        itens = [
            f
            for f in db.exec(
                select(ViagemFila).where(
                    ViagemFila.status == "aguardando",
                    ViagemFila.data_consulta == data_viagem,
                )
            ).all()
            if (f.destino or "").strip().upper() == dest_norm
        ]
    for f in (itens or []):
        mn = _minutos(getattr(f, "hora_consulta", None))
        if mn is not None:
            horas_consulta.append(mn)

    if viagem_id:
        for vp in db.exec(select(ViagemPaciente).where(ViagemPaciente.viagem_id == viagem_id)).all():
            mn = _minutos(getattr(vp, "hora_consulta", None))
            if mn is not None:
                horas_consulta.append(mn)

    if horas_consulta:
        min_consulta = min(horas_consulta)
        if min_consulta <= 7 * 60:
            saida_min = max(0, min_consulta - 120)
        else:
            saida_min = max(5 * 60, min_consulta - 120)
        hora_saida = f"{saida_min // 60:02d}:{saida_min % 60:02d}"
        return hora_saida, _somar_horas_hhmm(hora_saida, 9)

    if dest_norm:
        ult = db.exec(
            select(Viagem)
            .where(func.upper(Viagem.destino) == dest_norm, Viagem.hora_saida != "")
            .order_by(Viagem.data_viagem.desc(), Viagem.id.desc())
        ).first()
        if ult and _minutos(ult.hora_saida) is not None:
            hora_saida = ult.hora_saida.strip()
            return hora_saida, _somar_horas_hhmm(hora_saida, 9)

    return "05:00", _somar_horas_hhmm("05:00", 9)


def _minutos(hhmm: str | None) -> int | None:
    """'HH:MM' -> minutos desde 00h. None se inválido/vazio."""
    import re as _re

    if not hhmm or not _re.fullmatch(r"\d{1,2}:\d{2}", (hhmm or "").strip()):
        return None
    h, m = (hhmm or "").strip().split(":")
    h, m = int(h), int(m)
    if h > 23 or m > 59:
        return None
    return h * 60 + m


def _janela(saida: str | None, retorno: str | None) -> tuple[int, int]:
    """Intervalo efetivo da viagem em minutos (retorno vazio/curto => +9h)."""
    ini = _minutos(saida)
    if ini is None:
        ini = 5 * 60
    fim = _minutos(retorno)
    if fim is None or fim <= ini:
        fim = ini + DURACAO_PADRAO_MIN
    return ini, fim


def _sobrepoe(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return max(a[0], b[0]) < min(a[1], b[1])


def _norm_nome(s: str | None) -> str:
    return " ".join((s or "").strip().upper().split())


def _conflitos_viagem(db, data_viagem, saida: str, retorno: str,
                      veiculo_id, motorista_id, motorista_nome: str,
                      ignorar_id: int | None = None) -> tuple:
    """Viagens na mesma data com sobreposição p/ o mesmo veículo/motorista."""
    from datetime import date as _date

    iso = data_viagem.isoformat() if isinstance(data_viagem, _date) else str(data_viagem or "")
    if not iso:
        return None, None
    try:
        dt_alvo = data_viagem if isinstance(data_viagem, _date) else _date.fromisoformat(iso[:10])
    except ValueError:
        return None, None
    janela = _janela(saida, retorno)
    nome = _norm_nome(motorista_nome)
    conflito_veiculo = None
    conflito_motorista = None
    for v in db.exec(select(Viagem).where(Viagem.data_viagem == dt_alvo)).all():
        if ignorar_id and v.id == ignorar_id:
            continue
        outra = _janela(v.hora_saida, v.hora_retorno)
        if not _sobrepoe(janela, outra):
            continue
        if veiculo_id and v.veiculo_id and int(v.veiculo_id) == int(veiculo_id):
            conflito_veiculo = v
        mid = getattr(v, "motorista_id", None)
        mesmo_id = bool(motorista_id and mid and int(mid) == int(motorista_id))
        mesmo_nome = bool(nome and _norm_nome(v.motorista) == nome)
        if mesmo_id or mesmo_nome:
            conflito_motorista = v
        if conflito_veiculo and conflito_motorista:
            break
    return conflito_veiculo, conflito_motorista


def _detalhe_conflito(v: Viagem, tipo: str) -> dict:
    return {
        "tipo": tipo,
        "id": v.id,
        "destino": v.destino or "",
        "hora_saida": v.hora_saida or "",
        "hora_retorno": v.hora_retorno or "",
        "motorista": v.motorista or "",
    }


def _exigir_sem_conflito(db, data_viagem, saida: str, retorno: str,
                         veiculo_id, motorista_id, motorista_nome: str,
                         ignorar_id: int | None = None,
                         permitir_sobreposicao: bool = False) -> None:
    """Valida a agenda do veículo/motorista.

    Conflito de agenda vira HTTP 409 com ``codigo="conflito_agenda"``: o
    operador confirma se foi engano (cancela) ou viagem dobrada (o motorista
    volta e sai de novo). Com ``permitir_sobreposicao`` a sobreposição é
    aceita e a viagem é gravada como dobrada.
    """
    if veiculo_id:
        veh = db.get(Veiculo, int(veiculo_id))
        if veh and ((veh.status or "") == "manutencao" or not veh.ativo):
            viagem_atual = db.get(Viagem, ignorar_id) if ignorar_id else None
            if not viagem_atual or viagem_atual.veiculo_id != int(veiculo_id):
                motivo_extra = f" (Motivo: {veh.manutencao_motivo})" if getattr(veh, "manutencao_motivo", None) else ""
                raise HTTPException(
                    400,
                    f"Veículo indisponível: o veículo {veh.placa} encontra-se em manutenção e não pode ser alocado para viagens{motivo_extra}.",
                )
    cv, cm = _conflitos_viagem(db, data_viagem, saida, retorno, veiculo_id,
                               motorista_id, motorista_nome, ignorar_id)
    if cv is None and cm is None:
        return
    if permitir_sobreposicao:
        return

    quem = (motorista_nome or "").strip() or (cm.motorista if cm else "") or "motorista"
    partes: list[str] = []
    if cv is not None:
        partes.append(
            f"o veículo já está na {_nome_viagem(cv.destino, cv.hora_saida, cv.id)} "
            f"({(cv.hora_saida or '').strip() or 's/ horário'}"
            f"→{(cv.hora_retorno or '').strip() or 's/ retorno'})"
        )
    if cm is not None:
        partes.append(
            f"{quem} já está na {_nome_viagem(cm.destino, cm.hora_saida, cm.id)} "
            f"({(cm.hora_saida or '').strip() or 's/ horário'}"
            f"→{(cm.hora_retorno or '').strip() or 's/ retorno'})"
        )
    mensagem = (
        "Já existe viagem neste dia/horário com o mesmo "
        + ("veículo e motorista" if cv is not None and cm is not None else ("veículo" if cv is not None else "motorista"))
        + ": "
        + "; ".join(partes)
        + ". Foi engano ou é uma viagem dobrada?"
    )
    raise HTTPException(
        409,
        detail={
            "codigo": "conflito_agenda",
            "mensagem": mensagem,
            "veiculo": _detalhe_conflito(cv, "veiculo") if cv is not None else None,
            "motorista": _detalhe_conflito(cm, "motorista") if cm is not None else None,
            "pode_confirmar_dobrada": True,
        },
    )


def _nome_viagem(destino: str, hora_saida: str, vid: int | None = None) -> str:
    """Nome dinâmico da viagem (nunca exibe placa/código solto como título)."""
    base = f"Viagem - {(destino or 'A definir').strip() or 'A definir'} - {(hora_saida or '').strip() or 's/ horário'}"
    return f"{base} #{vid}" if vid else base


def _dia_payload(
    db: Session,
    data: str,
    redigir_pacientes: bool = False,
    frota_cache: list[dict] | None = None,
) -> dict:
    """Quadro de um dia: destinos com viagens, veículos, vagas e passageiros.
    Totalmente otimizado em lote para alta concorrência sem queries N+1.
    """
    from datetime import date as _date
    dt_obj = _date.fromisoformat(data) if isinstance(data, str) else data
    viagens = list(db.exec(
        select(Viagem).where(Viagem.data_viagem == dt_obj)
        .order_by(Viagem.destino, Viagem.hora_saida)
    ).all())
    v_ids = [v.id for v in viagens if v.id]
    alocados = {v.veiculo_id for v in viagens if v.veiculo_id}

    # Pré-carrega veículos vinculados às viagens
    veic_ids = {v.veiculo_id for v in viagens if v.veiculo_id}
    veics_map = {veh.id: veh for veh in db.exec(select(Veiculo).where(Veiculo.id.in_(veic_ids))).all()} if veic_ids else {}

    # Pré-carrega passageiros, pacientes e prioridades de todas as viagens do dia em lote
    vps_by_viagem: dict[int, list[ViagemPaciente]] = {}
    pacs_map: dict[int, Paciente] = {}
    vfs_map: dict[int, ViagemFila] = {}

    if v_ids:
        vps = list(
            db.exec(
                select(ViagemPaciente)
                .where(ViagemPaciente.viagem_id.in_(v_ids))
                .order_by(ViagemPaciente.id)
            ).all()
        )
        for p in vps:
            vps_by_viagem.setdefault(p.viagem_id, []).append(p)

        if not redigir_pacientes:
            all_pac_ids = {p.paciente_id for p in vps if p.paciente_id} | {getattr(p, "acompanhante_id", None) for p in vps if getattr(p, "acompanhante_id", None)}
            if all_pac_ids:
                pacs = db.exec(select(Paciente).where(Paciente.id.in_(all_pac_ids))).all()
                pacs_map = {pac.id: pac for pac in pacs}

            vf_ids = {p.viagem_fila_id for p in vps if p.viagem_fila_id}
            if vf_ids:
                vfs = db.exec(select(ViagemFila).where(ViagemFila.id.in_(vf_ids))).all()
                vfs_map = {vf.id: vf for vf in vfs}

    por_destino: dict[str, list] = {}
    for v in viagens:
        veh = veics_map.get(v.veiculo_id) if v.veiculo_id else None
        cap = veh.capacidade if veh else 0
        v_pass = vps_by_viagem.get(v.id, [])

        # Cálculo de ocupação em memória
        ocup = 0
        for p in v_pass:
            if not p.presente:
                continue
            tem_acomp = bool((p.acompanhante or "").strip() or getattr(p, "acompanhante_id", None))
            ocup += 2 if tem_acomp else 1

        if redigir_pacientes:
            passageiros = []
        else:
            passageiros = []
            for p in v_pass:
                pac = pacs_map.get(p.paciente_id)
                acomp_id = getattr(p, "acompanhante_id", None)
                acomp = pacs_map.get(acomp_id) if acomp_id else None
                acomp_nome = (p.acompanhante or "").strip() or (acomp.nome if acomp else "")
                prio = getattr(p, "prioridade", "") or ""
                if not prio and p.viagem_fila_id:
                    vf = vfs_map.get(p.viagem_fila_id)
                    if vf and vf.prioridade:
                        prio = vf.prioridade
                import os
                import secrets
                if not getattr(p, "token_confirmacao", ""):
                    p.token_confirmacao = secrets.token_urlsafe(24)
                    db.add(p)
                app_url = app_url_publica()
                link_conf = f"{app_url}/confirmar-presenca/{p.token_confirmacao}" if getattr(p, "token_confirmacao", "") else ""
                passageiros.append({
                    "id": p.id, "viagem_id": p.viagem_id, "paciente_id": p.paciente_id,
                    "paciente_nome": pac.nome if pac else "?",
                    "paciente_telefone": pac.telefone if pac else "",
                    "paciente_cpf": pac.cpf if pac else "",
                    "paciente_nascimento": pac.nascimento.isoformat() if pac and pac.nascimento else None,
                    "acompanhante": acomp_nome, "presente": p.presente,
                    "acompanhante_id": acomp_id,
                    "acompanhante_nome": acomp.nome if acomp else acomp_nome,
                    "acompanhante_cpf": getattr(p, "acompanhante_cpf", "") or (acomp.cpf if acomp else ""),
                    "acompanhante_nascimento": acomp.nascimento.isoformat() if acomp and acomp.nascimento else None,
                    "viagem_fila_id": p.viagem_fila_id,
                    "prioridade": prio,
                    "tratamento": p.tratamento or "", "unidade": p.unidade or "",
                    "hora_consulta": p.hora_consulta or "",
                    "observacoes": getattr(p, "observacoes", "") or "",
                    "status_confirmacao": getattr(p, "status_confirmacao", "pendente") or "pendente",
                    "confirmado_em": p.confirmado_em.isoformat() if getattr(p, "confirmado_em", None) else None,
                    "token_confirmacao": getattr(p, "token_confirmacao", "") or "",
                    "lembrete_enviado": getattr(p, "lembrete_enviado", False) or False,
                    "lembrete_enviado_em": p.lembrete_enviado_em.isoformat() if getattr(p, "lembrete_enviado_em", None) else None,
                    "link_confirmacao": link_conf,
                })

        n_conf = sum(1 for p in v_pass if getattr(p, "status_confirmacao", "") == "confirmado")
        n_pend = sum(1 for p in v_pass if getattr(p, "status_confirmacao", "pendente") in ("pendente", ""))
        n_desist = sum(1 for p in v_pass if getattr(p, "status_confirmacao", "") in ("desistiu", "nao_compareceu"))

        por_destino.setdefault(v.destino or "A definir", []).append({
            "id": v.id, "nome": _nome_viagem(v.destino, v.hora_saida, v.id),
            "destino": v.destino, "unidade": v.unidade or "",
            "data_viagem": v.data_viagem.isoformat() if v.data_viagem else "",
            "hora_saida": v.hora_saida or "",
            "hora_retorno": v.hora_retorno or "",
            "ponto_saida": getattr(v, "ponto_saida", "") or "Prefeitura Municipal de Guapé",
            "motorista": v.motorista or "",
            "motorista_id": getattr(v, "motorista_id", None),
            "status": v.status, "finalidade": v.finalidade or "",
            "veiculo_id": v.veiculo_id,
            "veiculo_placa": veh.placa if veh else "",
            "veiculo_modelo": veh.modelo if veh else "",
            "capacidade": cap, "ocupados": ocup, "vagas": max(cap - ocup, 0),
            "confirmados": n_conf,
            "pendentes": n_pend,
            "desistencias": n_desist,
            "passageiros": passageiros,
            "passageiros_restritos": redigir_pacientes,
        })

    # Frota
    if frota_cache is not None:
        frota = [dict(veh, em_outra_viagem=veh["id"] in alocados) for veh in frota_cache]
    else:
        frota = []
        for veh in db.exec(select(Veiculo).where(Veiculo.ativo == True).order_by(Veiculo.placa)).all():
            frota.append({
                "id": veh.id, "placa": veh.placa, "modelo": veh.modelo or "",
                "tipo": veh.tipo, "capacidade": veh.capacidade,
                "status": veh.status or "disponivel",
                "em_outra_viagem": veh.id in alocados,
            })

    # Demanda aguardando calculada em lote (GROUP BY)
    demanda_rows = db.exec(
        select(ViagemFila.destino, func.count(ViagemFila.id))
        .where(ViagemFila.status == "aguardando")
        .group_by(ViagemFila.destino)
    ).all()
    demanda_map = {row[0]: row[1] for row in demanda_rows}

    return {
        "data": data,
        "destinos": [
            {"destino": d, "viagens": vs,
             "demanda_aguardando": demanda_map.get(d, 0)}
            for d, vs in sorted(por_destino.items())
        ],
        "frota": frota,
    }


@router.get("/viagens/unidades-historico", response_model=list[str])
def listar_historico_unidades(
    destino: str | None = Query(default=None, max_length=120),
    db: Session = Depends(get_db),
    user: User = Depends(need_any_perm("tfd_viagens", "tfd_fila_lancamento", "tfd_frota_gestao", "tfd", "tfd_agenda", "tfd_exames")),
):
    """Retorna histórico ordenado de unidades/hospitais digitados na fila, viagens e destinos.

    A agregação é normalizada por caixa e espaços para não devolver a mesma
    unidade em duplicidade ("Hospital X", "hospital x ", " HOSPITAL  X").
    """
    termo_dest = " ".join((destino or "").strip().upper().split())

    # chave normalizada -> {contagem, formas de escrita, combina com o destino?}
    registros: dict[str, dict] = {}

    def registrar(valor: str | None, peso: int, combina_destino: bool = False) -> None:
        limpo = " ".join((valor or "").strip().split())
        if not limpo:
            return
        chave = limpo.upper()
        item = registros.setdefault(
            chave, {"contagem": 0, "formas": {}, "match": False}
        )
        item["contagem"] += peso
        item["formas"][limpo] = item["formas"].get(limpo, 0) + 1
        if combina_destino:
            item["match"] = True

    # 1. Unidades cadastradas na fila de viagens
    for u, d in db.exec(
        select(ViagemFila.unidade, ViagemFila.destino).where(ViagemFila.unidade != "")
    ).all():
        combina = bool(termo_dest) and " ".join((d or "").strip().upper().split()) == termo_dest
        registrar(u, 1, combina)

    # 2. Unidades dos passageiros vinculados
    for u in db.exec(
        select(ViagemPaciente.unidade).where(ViagemPaciente.unidade != "")
    ).all():
        registrar(u, 1)

    # 3. Unidades das viagens
    for u, d in db.exec(
        select(Viagem.unidade, Viagem.destino).where(Viagem.unidade != "")
    ).all():
        combina = bool(termo_dest) and " ".join((d or "").strip().upper().split()) == termo_dest
        registrar(u, 1, combina)

    # 4. Hospitais de referência nos Destinos (maior relevância)
    for h, d in db.exec(
        select(Destino.hospital_referencia, Destino.nome_destino).where(
            Destino.hospital_referencia != ""
        )
    ).all():
        combina = bool(termo_dest) and " ".join((d or "").strip().upper().split()) == termo_dest
        registrar(h, 5, combina)

    # Ordenação: destino selecionado primeiro, depois frequência e alfabeto.
    # A forma exibida é a grafia mais usada para aquela chave normalizada.
    def _forma_exibicao(item: dict) -> str:
        def _score(kv: tuple[str, int]) -> tuple:
            forma, quantidade = kv
            letras = [c for c in forma if c.isalpha()]
            proporcao_maiusculas = (
                sum(1 for c in letras if c.isupper()) / len(letras) if letras else 0.0
            )
            return (quantidade, proporcao_maiusculas, forma)

        return max(item["formas"].items(), key=_score)[0]

    ordenados = sorted(
        registros.items(),
        key=lambda kv: (
            0 if kv[1]["match"] else 1,
            -kv[1]["contagem"],
            kv[0],
        ),
    )
    return [_forma_exibicao(item) for _, item in ordenados[:100]]


@router.get("/viagens/dia")
def dia_viagens(
    data: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$"),
    db: Session = Depends(get_db),
    user: User = Depends(need_any_perm("tfd_viagens", "tfd_frota_gestao")),
):
    """Quadro do dia: destinos com viagens, veículos, vagas e passageiros."""
    return _dia_payload(db, data, redigir_pacientes=not tem_tela(user, "tfd_viagens"))


@router.get("/viagens/semana")
def semana_viagens(
    inicio: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$"),
    db: Session = Depends(get_db),
    user: User = Depends(need_any_perm("tfd_viagens", "tfd_frota_gestao")),
):
    """Grade semanal (7 dias a partir de `inicio`): viagens + frota."""
    from datetime import date as _date

    redigir = not tem_tela(user, "tfd_viagens")
    ano, mes, dia = int(inicio[0:4]), int(inicio[5:7]), int(inicio[8:10])
    base = _date(ano, mes, dia)

    frota_base = [
        {
            "id": veh.id, "placa": veh.placa, "modelo": veh.modelo or "",
            "tipo": veh.tipo, "capacidade": veh.capacidade,
            "status": veh.status or "disponivel",
        }
        for veh in db.exec(select(Veiculo).where(Veiculo.ativo == True).order_by(Veiculo.placa)).all()
    ]

    dias = []
    for i in range(7):
        d = base.fromordinal(base.toordinal() + i).isoformat()
        dias.append(_dia_payload(db, d, redigir_pacientes=redigir, frota_cache=frota_base))
    frota = dias[0].get("frota", []) if dias else []
    for d in dias:
        d.pop("frota", None)
    return {"inicio": inicio, "dias": dias, "frota": frota}
    frota = dias[0].get("frota", []) if dias else []
    for d in dias:
        d.pop("frota", None)
    return {"inicio": inicio, "dias": dias, "frota": frota}


@router.get("/viagens/sugestao")
def sugestao_frota(
    data: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$"),
    destino: str = Query(min_length=2, max_length=120),
    viagem_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("tfd_viagens", "tfd_frota_gestao")),
):
    """Sugere o veículo ideal p/ a demanda do destino no dia.

    Só conta a fila com data marcada para o dia (fila contínua sem data
    fixa não força sugestão automática). Com `viagem_id`, soma os assentos
    já embarcados na viagem (passageiros + acompanhantes) — cobre o caso
    "A definir carro" com passageiros sem veículo.
    """
    try:
        dt_sug = date.fromisoformat(data)
    except ValueError:
        raise HTTPException(400, "Data inválida")
    fila = [
        f
        for f in db.exec(
            select(ViagemFila).where(
                ViagemFila.status == "aguardando",
                ViagemFila.data_consulta == dt_sug,
            )
        ).all()
        if (f.destino or "").strip().upper() == destino.strip().upper()
    ]
    hora_saida_auto, hora_retorno_auto = _calcular_horario_automatico_viagem(
        db, destino, dt_sug, fila_itens=fila, viagem_id=viagem_id
    )
    assentos = sum(2 if f.acompanhante else 1 for f in fila)
    if viagem_id:
        ocup, _cap = _assentos(db, viagem_id)
        assentos = max(assentos, ocup)
    viagens_dia = list(db.exec(select(Viagem).where(Viagem.data_viagem == dt_sug)).all())
    alocados = {v.veiculo_id for v in viagens_dia if v.veiculo_id}
    livres = [v for v in db.exec(select(Veiculo).where(
        Veiculo.ativo == True, Veiculo.status == "disponivel"  # noqa: E712
    ).order_by(Veiculo.capacidade)).all() if v.id not in alocados]
    if not livres:
        livres = [v for v in db.exec(select(Veiculo).where(
            Veiculo.ativo == True, Veiculo.status == "disponivel"  # noqa: E712
        ).order_by(Veiculo.capacidade)).all()]
    cabe = [v for v in livres if (v.capacidade or 0) >= assentos]
    if cabe:
        esc = cabe[0]
        motivo = f"Menor veículo com {esc.capacidade} vagas p/ {assentos} assento(s) demandados"
    elif livres:
        esc = livres[-1]
        motivo = f"Maior disponível ({esc.capacidade} vagas) — demanda de {assentos} assento(s) excede a frota livre"
    else:
        return {
            "veiculo": None,
            "demanda": len(fila),
            "assentos": assentos,
            "hora_saida": hora_saida_auto,
            "hora_retorno": hora_retorno_auto,
            "motivo": "Sem veículo disponível na frota",
        }
    return {
        "veiculo": {"id": esc.id, "placa": esc.placa, "modelo": esc.modelo or "",
                    "tipo": esc.tipo, "capacidade": esc.capacidade},
        "demanda": len(fila), "assentos": assentos,
        "hora_saida": hora_saida_auto, "hora_retorno": hora_retorno_auto,
        "motivo": motivo,
    }


@router.post("/viagens/gerar-automatica", response_model=dict, status_code=201)
def gerar_viagem_automatica(
    corpo: dict = Body(...),
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_viagens", "criar")),
):
    """Gera uma viagem automaticamente para o destino/data com horário e veículo sugeridos."""
    import secrets

    dest_raw = str(corpo.get("destino") or "").strip().upper()
    data_str = str(corpo.get("data_viagem") or "").strip()
    alocar_fila = bool(corpo.get("alocar_fila", True))
    if not dest_raw or len(dest_raw) < 2:
        raise HTTPException(400, "Destino inválido")
    try:
        dt_viag = date.fromisoformat(data_str)
    except ValueError:
        raise HTTPException(400, "Data da viagem inválida")

    exige_permissao_passageiros_viagem_passada(ator, dt_viag)
    exige_sem_retroativo(ator, dt_viag, True)

    fila = [
        f
        for f in db.exec(
            select(ViagemFila)
            .where(ViagemFila.status == "aguardando", ViagemFila.data_consulta == dt_viag)
            .order_by(ViagemFila.created_at)
        ).all()
        if (f.destino or "").strip().upper() == dest_raw
    ]
    hora_saida, hora_retorno = _calcular_horario_automatico_viagem(
        db, dest_raw, dt_viag, fila_itens=fila
    )
    janela_alvo = _janela(hora_saida, hora_retorno)
    assentos_nec = max(1, sum(2 if f.acompanhante else 1 for f in fila))
    viagens_dia = list(db.exec(select(Viagem).where(Viagem.data_viagem == dt_viag)).all())
    livres = [
        veh
        for veh in db.exec(
            select(Veiculo)
            .where(Veiculo.ativo == True, Veiculo.status == "disponivel")  # noqa: E712
            .order_by(Veiculo.capacidade)
        ).all()
        if not any(
            v.veiculo_id and int(v.veiculo_id) == int(veh.id or 0)
            and _sobrepoe(janela_alvo, _janela(v.hora_saida, v.hora_retorno))
            for v in viagens_dia
        )
    ]
    veic_esc = next((v for v in livres if (v.capacidade or 0) >= assentos_nec), None) or (livres[-1] if livres else None)

    viagem = Viagem(
        destino=dest_raw,
        unidade="",
        data_viagem=dt_viag,
        hora_saida=hora_saida,
        hora_retorno=hora_retorno,
        veiculo_id=veic_esc.id if veic_esc else None,
        departamento="Saúde",
        status="agendada",
        finalidade="consulta",
        observacoes="Gerada automaticamente com horário calculado",
        criado_por=(ator.nome or ator.username or "")[:120],
    )
    db.add(viagem)
    db.flush()

    alocados = 0
    if alocar_fila and fila:
        cap = (veic_esc.capacidade or 0) if veic_esc else 0
        ocup_atual = 0
        vistos_pac: set[int] = set()
        for f in fila:
            if f.paciente_id in vistos_pac:
                continue
            peso = 2 if (f.acompanhante or f.acompanhante_id or (f.acompanhante_nome or "").strip()) else 1
            if cap and (ocup_atual + peso) > cap:
                continue
            vp = ViagemPaciente(
                viagem_id=viagem.id,
                paciente_id=f.paciente_id,
                acompanhante=(f.acompanhante_nome or ("Sim" if f.acompanhante else ""))[:150],
                acompanhante_id=f.acompanhante_id,
                acompanhante_cpf=(f.acompanhante_cpf or "")[:14],
                presente=True,
                viagem_fila_id=f.id,
                tratamento=f.tratamento or "",
                unidade=f.unidade or "",
                hora_consulta=f.hora_consulta or "",
                observacoes=f.observacoes or "",
                status_confirmacao="pendente",
                token_confirmacao=secrets.token_urlsafe(24),
            )
            db.add(vp)
            f.status = "alocado"
            db.add(f)
            vistos_pac.add(f.paciente_id)
            ocup_atual += peso
            alocados += 1

    db.commit()
    db.refresh(viagem)
    return {
        "viagem_id": viagem.id,
        "destino": viagem.destino,
        "data_viagem": viagem.data_viagem.isoformat(),
        "hora_saida": viagem.hora_saida,
        "hora_retorno": viagem.hora_retorno,
        "veiculo_id": viagem.veiculo_id,
        "alocados": alocados,
    }


def _relatorio_frota(db: Session, de: str | None, ate: str | None) -> dict:
    """Métricas da frota no período (sem PII: só agregados por veículo/motorista)."""
    base = select(Viagem)
    filtros = []
    if de:
        try:
            filtros.append(Viagem.data_viagem >= date.fromisoformat(de))
        except ValueError:
            pass
    if ate:
        try:
            filtros.append(Viagem.data_viagem <= date.fromisoformat(ate))
        except ValueError:
            pass
    if filtros:
        base = select(Viagem).where(*filtros)
    viagens = list(db.exec(base.order_by(Viagem.data_viagem)).all())
    veiculos = {v.id: v for v in db.exec(select(Veiculo)).all()}
    # Estimativa de km pelo destino cadastrado: cada fração de deslocamento
    # corresponde a 50 km do trajeto (qtd_desloc_pac do cadastro de destinos;
    # quando o destino da viagem não está cadastrado, usa a tabela padrão).
    from app.services.busca import normalizar_busca
    from app.services.seed_deslocamento import DESLOCAMENTOS

    fracoes_seed = {
        normalizar_busca(nome): qtd_pac for nome, _c1, qtd_pac, _c2, _q2 in DESLOCAMENTOS
    }
    fracoes_cadastro: dict[str, int] = {}
    for d in db.exec(select(Destino)).all():
        if d.qtd_desloc_pac and d.qtd_desloc_pac > 0:
            fracoes_cadastro[normalizar_busca(d.nome_destino)] = int(d.qtd_desloc_pac)

    def _km_estimado(destino: str) -> int:
        chave = normalizar_busca(destino or "")
        qtd = fracoes_cadastro.get(chave) or fracoes_seed.get(chave) or 0
        return int(qtd) * 50

    por_veiculo: dict[int, dict] = {}
    por_motorista: dict[str, dict] = {}
    por_destino: dict[str, dict] = {}
    totais = {"agendada": 0, "andamento": 0, "concluida": 0, "cancelada": 0}
    km_total = 0
    km_real_total = 0
    km_estimado_total = 0
    viagens_sem_km = 0
    soma_ocup = 0.0
    n_ocup = 0
    for v in viagens:
        st = (v.status or "agendada")
        totais[st] = totais.get(st, 0) + 1
        km_real = (
            (v.km_final - v.km_inicial)
            if (v.km_final and v.km_inicial and v.km_final >= v.km_inicial)
            else 0
        )
        km_est = 0
        if km_real:
            km = km_real
            km_real_total += km_real
        elif st == "concluida":
            km_est = _km_estimado(v.destino or "")
            km = km_est
            if km_est:
                km_estimado_total += km_est
            else:
                viagens_sem_km += 1
        else:
            km = 0
        km_total += km
        agg_d = por_destino.setdefault(
            (v.destino or "—").strip() or "—",
            {"destino": (v.destino or "—").strip() or "—", "viagens": 0, "km": 0, "km_estimado": 0},
        )
        agg_d["viagens"] += 1
        agg_d["km"] += km
        agg_d["km_estimado"] += km_est
        ocup, cap = _assentos(db, v.id)
        taxa = (ocup / cap) if cap else 0
        if cap:
            soma_ocup += taxa
            n_ocup += 1
        veh = veiculos.get(v.veiculo_id) if v.veiculo_id else None
        chave_v = v.veiculo_id or 0
        agg_v = por_veiculo.setdefault(chave_v, {
            "veiculo_id": v.veiculo_id, "placa": veh.placa if veh else "A definir",
            "modelo": veh.modelo if veh else "", "viagens": 0, "km": 0,
            "soma_ocup": 0.0, "n_ocup": 0,
        })
        agg_v["viagens"] += 1
        agg_v["km"] += km
        if cap:
            agg_v["soma_ocup"] += taxa
            agg_v["n_ocup"] += 1
        mot = (v.motorista or "").strip() or "A definir"
        agg_m = por_motorista.setdefault(mot, {"motorista": mot, "viagens": 0, "km": 0})
        agg_m["viagens"] += 1
        agg_m["km"] += km
    lista_v = sorted(
        ({"veiculo_id": a["veiculo_id"], "placa": a["placa"], "modelo": a["modelo"],
          "viagens": a["viagens"], "km": a["km"],
          "ocupacao_media": round(a["soma_ocup"] / a["n_ocup"], 3) if a["n_ocup"] else 0}
         for a in por_veiculo.values()),
        key=lambda x: x["viagens"], reverse=True,
    )
    lista_m = sorted(por_motorista.values(), key=lambda x: x["viagens"], reverse=True)
    lista_d = sorted(por_destino.values(), key=lambda x: x["km"], reverse=True)
    return {
        "periodo": {"de": de or "", "ate": ate or ""},
        "total_viagens": len(viagens),
        "por_status": totais,
        "km_total": km_total,
        "km_real": km_real_total,
        "km_estimado": km_estimado_total,
        "viagens_sem_km": viagens_sem_km,
        "ocupacao_media": round(soma_ocup / n_ocup, 3) if n_ocup else 0,
        "por_veiculo": lista_v,
        "por_motorista": lista_m,
        "por_destino": lista_d,
        "mais_usado_veiculo": lista_v[0] if lista_v else None,
        "mais_usado_motorista": lista_m[0] if lista_m else None,
    }


@router.get("/frota/relatorio")
def relatorio_frota(
    de: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ate: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("tfd_frota", "tfd_viagens", "tfd_frota_gestao")),
):
    """Painel da frota: viagens por período, km, uso por veículo/motorista e ocupação."""
    if de and ate and de > ate:
        raise HTTPException(400, "Período inválido")
    return _relatorio_frota(db, de, ate)


@router.get("/frota/relatorio/exportar")
def exportar_relatorio_frota(
    de: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ate: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    db: Session = Depends(get_db),
    ator: User = Depends(need_any_perm("tfd_frota", "tfd_viagens", "tfd_frota_gestao")),
):
    """Relatório da frota em XLSX respeitando o período filtrado."""
    from app.services.export_xlsx import resposta_xlsx

    if de and ate and de > ate:
        raise HTTPException(400, "Período inválido")
    rel = _relatorio_frota(db, de, ate)
    linhas = [
        {"grupo": "Por veículo", "item": v["placa"], "detalhe": v["modelo"],
         "viagens": v["viagens"], "km": v["km"], "ocupacao": v["ocupacao_media"]}
        for v in rel["por_veiculo"]
    ] + [
        {"grupo": "Por motorista", "item": m["motorista"], "detalhe": "",
         "viagens": m["viagens"], "km": m["km"], "ocupacao": ""}
        for m in rel["por_motorista"]
    ]
    return resposta_xlsx(
        f"Relatório da frota ({rel['periodo']['de'] or '…'} a {rel['periodo']['ate'] or '…'})",
        ator.nome or ator.username,
        [
            {"chave": "grupo", "rotulo": "Grupo", "largura": 16},
            {"chave": "item", "rotulo": "Veículo/Motorista", "largura": 28},
            {"chave": "detalhe", "rotulo": "Modelo", "largura": 24},
            {"chave": "viagens", "rotulo": "Viagens", "largura": 12},
            {"chave": "km", "rotulo": "Km rodados", "largura": 14},
            {"chave": "ocupacao", "rotulo": "Ocupação média", "largura": 16},
        ],
        linhas, "relatorio_frota",
    )


@router.get("/viagens/disponibilidade")
def disponibilidade_frota(
    data: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$"),
    saida: str = Query(default="", max_length=5),
    retorno: str = Query(default="", max_length=5),
    ignorar_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("tfd_viagens", "tfd_frota_gestao")),
):
    """Veículos e motoristas livres no dia/intervalo (sem sobreposição).

    Intervalo efetivo: saída → retorno; retorno vazio/anterior => +9h.
    `ignorar_id` exclui a própria viagem na edição/troca.
    """
    janela = _janela(saida, retorno)
    try:
        dt_disp = date.fromisoformat(data)
    except ValueError:
        raise HTTPException(400, "Data inválida")
    viagens = list(db.exec(select(Viagem).where(Viagem.data_viagem == dt_disp)).all())
    if ignorar_id:
        viagens = [v for v in viagens if v.id != ignorar_id]
    veiculos_out = []
    for veh in db.exec(select(Veiculo).where(
            Veiculo.ativo == True).order_by(Veiculo.placa)).all():  # noqa: E712
        ocupado_por = None
        for v in viagens:
            if v.veiculo_id and int(v.veiculo_id) == int(veh.id or 0):
                if _sobrepoe(janela, _janela(v.hora_saida, v.hora_retorno)):
                    ocupado_por = _nome_viagem(v.destino, v.hora_saida, v.id)
                    break
        em_manutencao = (veh.status or "") == "manutencao"
        if not em_manutencao and getattr(veh, "manutencao_data_entrada", None):
            d_ent = str(veh.manutencao_data_entrada)
            d_ret = str(veh.manutencao_previsao_retorno) if veh.manutencao_previsao_retorno else None
            indef = getattr(veh, "manutencao_indefinida", False)
            if d_ent <= data and (indef or not d_ret or d_ret >= data):
                em_manutencao = True
        veiculos_out.append({
            "id": veh.id, "placa": veh.placa, "modelo": veh.modelo or "",
            "tipo": veh.tipo, "capacidade": veh.capacidade,
            "status": "manutencao" if em_manutencao else (veh.status or "disponivel"),
            "disponivel": ocupado_por is None and not em_manutencao,
            "ocupado_por": ocupado_por,
        })
    mots = list(db.exec(select(Motorista).where(
        Motorista.ativo == True).order_by(Motorista.nome)).all())  # noqa: E712
    motoristas_out = []
    for m in mots:
        ocupado_por = None
        for v in viagens:
            mid = getattr(v, "motorista_id", None)
            if (mid and m.id and int(mid) == int(m.id)) or                (_norm_nome(v.motorista) == _norm_nome(m.nome) and _norm_nome(m.nome)):
                if _sobrepoe(janela, _janela(v.hora_saida, v.hora_retorno)):
                    ocupado_por = _nome_viagem(v.destino, v.hora_saida, v.id)
                    break
        motoristas_out.append({
            "id": m.id, "nome": m.nome,
            "disponivel": ocupado_por is None, "ocupado_por": ocupado_por,
        })
    return {
        "data": data,
        "janela": {"saida": saida, "retorno": retorno},
        "veiculos": veiculos_out,
        "motoristas": motoristas_out,
    }


@router.get("/viagens/{vid}", response_model=ViagemOut)
def obter_viagem(
    vid: int, db: Session = Depends(get_db),
    _=Depends(need_any_perm("tfd_viagens", "tfd_frota_gestao")),
):
    """Detalhe da viagem p/ edição direta na visão semanal."""
    obj = db.get(Viagem, vid)
    if not obj:
        raise HTTPException(404, "Viagem não encontrada")
    n = db.exec(
        select(func.count(ViagemPaciente.id)).where(ViagemPaciente.viagem_id == vid)
    ).one()
    placa = ""
    modelo = ""
    if obj.veiculo_id:
        veh = db.get(Veiculo, obj.veiculo_id)
        placa = veh.placa if veh else ""
        modelo = veh.modelo if veh else ""
    return ViagemOut(**obj.model_dump(), passageiros=n or 0, veiculo_placa=placa, veiculo_modelo=modelo)


def _horas_entre(saida: str, retorno: str) -> str:
    """Diferença HH:MM -> 'Xh YYmin' (vazio quando não dá para calcular)."""
    m1, m2 = _minutos(saida), _minutos(retorno)
    if m1 is None or m2 is None:
        return ""
    dif = m2 - m1
    if dif <= 0:
        dif += 24 * 60
    h, m = divmod(dif, 60)
    return f"{h}h{m:02d}min"


def _viagens_da_ordem(db: Session, alvo: Viagem) -> list[Viagem]:
    """Viagens que dividem a mesma ordem: mesmo motorista e/ou veículo no dia.

    É o caso da viagem dobrada (o motorista volta e sai de novo). A própria
    viagem sempre entra; o limite de 3 blocos é do modelo oficial.
    """
    if not alvo.data_viagem:
        return [alvo]
    nome_alvo = _norm_nome(alvo.motorista)
    grupo: list[Viagem] = []
    for v in db.exec(
        select(Viagem)
        .where(Viagem.data_viagem == alvo.data_viagem)
        .order_by(Viagem.hora_saida, Viagem.id)
    ).all():
        if v.id == alvo.id:
            grupo.append(v)
            continue
        if (v.status or "") == "cancelada":
            continue
        mesmo_veiculo = bool(
            alvo.veiculo_id and v.veiculo_id and int(v.veiculo_id) == int(alvo.veiculo_id)
        )
        mesmo_motorista = bool(
            alvo.motorista_id
            and getattr(v, "motorista_id", None)
            and int(v.motorista_id) == int(alvo.motorista_id)
        ) or bool(nome_alvo and _norm_nome(v.motorista) == nome_alvo)
        if mesmo_veiculo or mesmo_motorista:
            grupo.append(v)
    grupo.sort(key=lambda x: ((x.hora_saida or "99:99"), x.id or 0))
    if alvo not in grupo:
        grupo.insert(0, alvo)
    if len(grupo) > 3:
        # Garante a viagem pedida dentro dos 3 blocos do modelo.
        if alvo in grupo[:3]:
            grupo = grupo[:3]
        else:
            grupo = grupo[:2] + [alvo]
            grupo.sort(key=lambda x: ((x.hora_saida or "99:99"), x.id or 0))
    return grupo


def _brasao_para_docx(url: str) -> bytes | None:
    """Bytes do brasão configurado (data: URL, arquivo local ou https)."""
    from app.services.ordem_circulacao import _decodificar_imagem

    bruto = (url or "").strip()
    if not bruto:
        return None
    if bruto == "/api/settings/brasao":
        from app.api.v1.settings import _brasa_arquivo

        arq = _brasa_arquivo()
        if arq is None:
            return None
        try:
            return arq.read_bytes()
        except OSError:
            return None
    if not bruto.startswith(("http://", "https://")):
        return _decodificar_imagem(bruto)
    try:
        import urllib.request

        with urllib.request.urlopen(bruto, timeout=5) as resp:  # noqa: S310
            dados = resp.read(3 * 1024 * 1024)
        return dados or None
    except Exception:
        return None


def _dados_ordem_circulacao(db: Session, v: Viagem) -> dict:
    """Monta cabeçalho, blocos de viagem e passageiros da Ordem de Circulação.

    Reaproveitado pelo .docx e pela pré-visualização/impressão na tela.
    """
    from app.models.settings import SystemSettings

    cfg = db.exec(select(SystemSettings).order_by(SystemSettings.id)).first()
    cidade = (getattr(cfg, "cidade", "") or "").strip()
    uf = (getattr(cfg, "uf", "") or "").strip().upper()
    prefeitura = (getattr(cfg, "ordem_prefeitura", "") or "").strip()
    if not prefeitura and cidade:
        prefeitura = f"Prefeitura Municipal de {cidade}"
    mostrar_cabecalho = bool(getattr(cfg, "ordem_cabecalho_ativo", True))
    mostrar_brasao = bool(getattr(cfg, "ordem_brasao_ativo", True))

    grupo = _viagens_da_ordem(db, v)
    veiculos = {
        veh.id: veh
        for veh in (db.get(Veiculo, x.veiculo_id) for x in grupo if x.veiculo_id)
        if veh is not None
    }
    blocos: list[dict] = []
    passageiros: list[dict] = []
    for indice, viagem in enumerate(grupo, start=1):
        veh = veiculos.get(viagem.veiculo_id) if viagem.veiculo_id else None
        km_rodado = (
            str(viagem.km_final - viagem.km_inicial)
            if viagem.km_final and viagem.km_inicial and viagem.km_final >= viagem.km_inicial
            else ""
        )
        blocos.append({
            "viagem_id": viagem.id,
            "indice": indice,
            "veiculo": veh.modelo if veh else "",
            "placa": veh.placa if veh else "",
            "destino": viagem.destino or "",
            "data_saida": viagem.data_viagem.isoformat() if viagem.data_viagem else "",
            "hora_saida": viagem.hora_saida or "",
            "km_inicial": str(viagem.km_inicial or ""),
            "data_retorno": viagem.data_retorno.isoformat() if viagem.data_retorno else "",
            "hora_retorno": viagem.hora_retorno or "",
            "km_final": str(viagem.km_final or ""),
            "km_rodado": km_rodado,
            "horas_viagem": _horas_entre(viagem.hora_saida or "", viagem.hora_retorno or ""),
            "dobrada": bool(getattr(viagem, "viagem_dobrada", False)),
        })
        itens = [_passageiro_out(db, p) for p in db.exec(
            select(ViagemPaciente)
            .where(ViagemPaciente.viagem_id == viagem.id)
            .order_by(ViagemPaciente.id)
        ).all()]
        for p in itens:
            base = {
                "viagem_indice": indice,
                "paciente_nome": p.get("paciente_nome", ""),
                "paciente_nascimento": (p.get("paciente_nascimento") or "")[:10],
                "tratamento": p.get("tratamento", ""),
                "unidade": p.get("unidade", ""),
                "hora_consulta": p.get("hora_consulta", ""),
                "observacoes": (p.get("observacoes") or "").strip(),
                "cidade": viagem.destino or "",
            }
            passageiros.append(base)
            acomp = (p.get("acompanhante_nome") or p.get("acompanhante") or "").strip()
            if acomp:
                # 1 pessoa por linha: acompanhante na linha logo abaixo.
                passageiros.append({
                    **base,
                    "paciente_nome": acomp,
                    "paciente_nascimento": (p.get("acompanhante_nascimento") or "")[:10],
                    "tratamento": "Acompanhante",
                    "observacoes": f"Acompanhante de {base['paciente_nome'].strip() or 'Paciente'}",
                })

    departamento = (v.departamento or "").strip() or (getattr(cfg, "ordem_departamento", "") or "")
    return {
        "cabecalho": {
            "prefeitura": prefeitura,
            "uf": uf,
            "brasao_url": (getattr(cfg, "brasao_url", "") or "") if mostrar_brasao else "",
            "mostrar_cabecalho": mostrar_cabecalho,
            "mostrar_brasao": mostrar_brasao,
        },
        "motorista": v.motorista or "",
        "departamento": departamento,
        "viagens": blocos,
        "passageiros": passageiros,
        "linhas_por_viagem": 5,
    }


@router.get("/viagens/{vid}/ordem-circulacao/dados", response_model=dict)
def ordem_circulacao_dados(
    vid: int,
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_viagens")),
):
    """Dados da Ordem de Circulação (pré-visualização e impressão na tela)."""
    _ = ator
    v = db.get(Viagem, vid)
    if not v:
        raise HTTPException(404, "Viagem não encontrada")
    return _dados_ordem_circulacao(db, v)


@router.get("/viagens/{vid}/ordem-circulacao")
def ordem_circulacao(
    vid: int,
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_viagens")),
):
    """Ordem de Circulação de Veículos no modelo oficial da Secretaria (.docx).

    Cabeçalho de identificação definido nas configurações da instalação,
    até 3 blocos de viagem (viagem dobrada) e relação de passageiros
    agrupada por viagem.
    """
    from fastapi import Response

    from app.services.ordem_circulacao import gerar_ordem

    _ = ator
    v = db.get(Viagem, vid)
    if not v:
        raise HTTPException(404, "Viagem não encontrada")

    dados = _dados_ordem_circulacao(db, v)
    cabecalho = dict(dados["cabecalho"])
    if cabecalho.get("mostrar_brasao"):
        cabecalho["brasao_bytes"] = _brasao_para_docx(cabecalho.get("brasao_url", ""))

    blob = gerar_ordem(
        cabecalho=cabecalho,
        motorista=dados["motorista"],
        departamento=dados["departamento"],
        viagens=dados["viagens"],
        passageiros=dados["passageiros"],
    )
    placa = (dados["viagens"][0].get("placa") or "veiculo") if dados["viagens"] else "veiculo"
    placa = placa.replace("/", "-")
    return Response(
        content=blob,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": f'attachment; filename="ordem_circulacao_{placa}_{v.data_viagem}.docx"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/viagens/{vid}/faturar-deslocamento", response_model=dict)
def faturar_deslocamento(
    vid: int,
    db: Session = Depends(get_db),
    ator: User = Depends(need_perm("tfd_faturamento", "criar")),
):
    """Lança faturamento SIGTAP de deslocamento (50 km x quantidade do destino).

    Cada passageiro gera 0803010125; cada acompanhante gera 0803010109.
    A importação antiga criou acompanhantes como linhas separadas com
    tratamento "Acompanhante"; essas linhas são reconhecidas e não podem ser
    faturadas como paciente. Idempotente por (viagem, paciente, código).
    """
    _ = ator
    from app.services.tfd_deslocamento import (
        COD_DESLOC_ACOMPANHANTE,
        COD_DESLOC_PACIENTE,
        VALOR_UNITARIO_DESLOCAMENTO,
        viagem_paciente_eh_acompanhante,
    )

    v = db.get(Viagem, vid)
    if not v:
        raise HTTPException(404, "Viagem não encontrada")
    dest_nome = (v.destino or "").strip()
    dest = db.exec(select(Destino).where(Destino.nome_destino == dest_nome)).first()
    if not dest:
        dest = db.exec(select(Destino).where(func.upper(Destino.nome_destino) == dest_nome.upper())).first()
    if not dest:
        raise HTTPException(400, f"Destino sem deslocamento SIGTAP cadastrado ({v.destino or '—'})")

    # Resolução robusta dos códigos oficiais SIGTAP (0803010125 / 0803010109)
    cod_pac = dest.codigo_desloc_pac or dest.procedimento_sigtap or COD_DESLOC_PACIENTE
    if (cod_pac or "").startswith("99999") or not (len(cod_pac) == 10 and cod_pac.isdigit()):
        cod_pac = COD_DESLOC_PACIENTE
    qtd_pac = dest.qtd_desloc_pac if (dest.qtd_desloc_pac and dest.qtd_desloc_pac > 0) else 1

    cod_acomp = dest.codigo_desloc_acomp or COD_DESLOC_ACOMPANHANTE
    if (cod_acomp or "").startswith("99999") or not (len(cod_acomp) == 10 and cod_acomp.isdigit()):
        cod_acomp = COD_DESLOC_ACOMPANHANTE
    qtd_acomp = dest.qtd_desloc_acomp if (dest.qtd_desloc_acomp and dest.qtd_desloc_acomp > 0) else qtd_pac

    try:
        comp = v.data_viagem.strftime("%Y-%m") if v.data_viagem else ""
    except Exception:
        comp = ""
    criados = pula = 0
    passageiros = list(db.exec(select(ViagemPaciente).where(ViagemPaciente.viagem_id == vid)).all())
    from app.models.lab_exames import SigtapProcedimento

    for p in passageiros:
        if not getattr(p, "presente", True):
            pula += 1
            continue

        pac = db.get(Paciente, p.paciente_id)
        if pac and pac.eh_teste:
            pula += 1
            continue

        if viagem_paciente_eh_acompanhante(p):
            itens = [(cod_acomp, qtd_acomp, "ACOMPANHANTE", p.paciente_id)]
        else:
            itens = [(cod_pac, qtd_pac, "USUÁRIO", p.paciente_id)]
            if (p.acompanhante or "").strip() or p.acompanhante_id:
                itens.append((
                    cod_acomp,
                    qtd_acomp,
                    "ACOMPANHANTE",
                    p.acompanhante_id or p.paciente_id,
                ))

        for cod, qtd, papel, paciente_id in itens:
            if not cod or not qtd:
                pula += 1
                continue
            ja = db.exec(select(Faturamento).where(
                Faturamento.viagem_id == vid,
                Faturamento.paciente_id == paciente_id,
                Faturamento.codigo_sigtap == cod,
            )).first()
            if ja:
                pula += 1
                continue
            proc = db.exec(select(ProcedimentoCatalogo).where(
                ProcedimentoCatalogo.codigo == cod)).first()
            sig_p = db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == cod)).first()
            val_desloc = 0.0
            if sig_p:
                val_desloc = round(float((sig_p.valor_sa or 0.0) + (sig_p.valor_sp or 0.0) + (sig_p.valor_sh or 0.0)), 2)
            if val_desloc <= 0.0:
                val_desloc = VALOR_UNITARIO_DESLOCAMENTO

            desc_proc = (
                proc.nome if proc else (
                    sig_p.descricao if sig_p else f"DESLOCAMENTO {papel} - {v.destino}"
                )
            )[:150]

            try:
                with db.begin_nested():
                    db.add(Faturamento(
                        viagem_id=vid, paciente_id=paciente_id,
                        procedimento=desc_proc,
                        codigo_sigtap=cod, competencia=comp, quantidade=qtd,
                        valor=val_desloc, tipo="BPA", status="pendente",
                        observacoes=f"Deslocamento {papel} {v.destino} ({qtd}x50km)",
                    ))
                    db.flush()
                criados += 1
            except IntegrityError:
                pula += 1
    db.commit()
    return {"criados": criados, "ignorados": pula}
