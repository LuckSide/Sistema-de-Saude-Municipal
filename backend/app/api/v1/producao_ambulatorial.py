from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session, col, func, or_, select

from app.core.deps import get_current_user, get_db
from app.models.cadastros_saude import EquipeSaude, Medico, UnidadeSaude
from app.models.lab_exames import SigtapCbo, SigtapCid, SigtapProcedimento
from app.models.producao_ambulatorial import ProducaoAmbulatorial
from app.models.tfd import Paciente
from app.models.user import User
from app.services.permissoes import telas_list
from app.schemas.producao_ambulatorial import (
    ProcedimentoSigtapItem,
    ProducaoAmbulatorialCreate,
    ProducaoAmbulatorialOut,
    ProducaoAmbulatorialUpdate,
    ResumoCompetenciaOut,
)
from app.services.producao_service import (
    atualizar_producao,
    calcular_idade_em_anos,
    criar_producao,
    excluir_producao,
    extrair_competencia,
    normalizar_cbo,
    obter_resumo_competencia,
)

router = APIRouter()


def _eh_admin_producao(user: User) -> bool:
    """Admins enxergam todo o histórico da produção; demais usuários apenas seus lançamentos."""
    if getattr(user, "is_superuser", False):
        return True
    telas = set(telas_list(user))
    return "usuarios" in telas or "cfg_geral" in telas


def _enriquecer_producao_out(
    p: ProducaoAmbulatorial,
    map_medicos: dict[int, str],
    map_unidades: dict[int, str],
    map_equipes: dict[int, tuple[str, str]],
    map_usuarios: dict[int, str] | None = None,
) -> ProducaoAmbulatorialOut:
    """Preenche metadados humanos para exibição amigável no frontend."""
    eq_info = map_equipes.get(p.equipe_id) if p.equipe_id else None
    idade = calcular_idade_em_anos(p.paciente_data_nascimento, p.data_atendimento) if p.paciente_data_nascimento else None
    usuario_nome = map_usuarios.get(p.usuario_id) if (map_usuarios and p.usuario_id) else None

    return ProducaoAmbulatorialOut(
        id=p.id,
        unidade_saude_id=p.unidade_saude_id,
        unidade_saude_nome=map_unidades.get(p.unidade_saude_id, f"Unidade #{p.unidade_saude_id}"),
        medico_id=p.medico_id,
        medico_nome=map_medicos.get(p.medico_id, f"Profissional #{p.medico_id}"),
        equipe_id=p.equipe_id,
        equipe_nome=eq_info[0] if eq_info else None,
        equipe_ine=eq_info[1] if eq_info else None,
        procedimento_id=p.procedimento_id,
        procedimento_codigo=p.procedimento_codigo,
        procedimento_nome=p.procedimento_nome,
        cbo_codigo=p.cbo_codigo,
        competencia=p.competencia,
        data_atendimento=p.data_atendimento,
        instrumento_registro=p.instrumento_registro,
        quantidade=p.quantidade,
        valor_unitario=p.valor_unitario,
        valor_total=p.valor_total,
        paciente_id=p.paciente_id,
        paciente_nome=p.paciente_nome,
        paciente_cpf=getattr(p, "paciente_cpf", "") or "",
        paciente_cns=p.paciente_cns,
        paciente_sexo=p.paciente_sexo,
        paciente_data_nascimento=p.paciente_data_nascimento,
        paciente_idade=idade,
        paciente_municipio_ibge=p.paciente_municipio_ibge,
        paciente_raca_cor=getattr(p, "paciente_raca_cor", "01") or "01",
        paciente_etnia=getattr(p, "paciente_etnia", "") or "",
        paciente_nacionalidade=getattr(p, "paciente_nacionalidade", "010") or "010",
        carater_atendimento=getattr(p, "carater_atendimento", "01") or "01",
        paciente_cep=getattr(p, "paciente_cep", "") or "",
        paciente_logradouro=getattr(p, "paciente_logradouro", "") or "",
        paciente_numero=getattr(p, "paciente_numero", "") or "",
        paciente_complemento=getattr(p, "paciente_complemento", "") or "",
        paciente_bairro=getattr(p, "paciente_bairro", "") or "",
        paciente_telefone=getattr(p, "paciente_telefone", "") or "",
        paciente_situacao_rua=getattr(p, "paciente_situacao_rua", "N") or "N",
        paciente_sem_cpf=getattr(p, "paciente_sem_cpf", "N") or "N",
        idade_paciente_informada=getattr(p, "idade_paciente_informada", None),
        cid10=p.cid10,
        numero_autorizacao=p.numero_autorizacao,
        servico_codigo=p.servico_codigo,
        classificacao_codigo=p.classificacao_codigo,
        origem=p.origem,
        status=p.status,
        usuario_id=p.usuario_id,
        usuario_nome=usuario_nome,
        criado_em=p.criado_em,
        atualizado_em=p.atualizado_em,
    )


@router.get("", response_model=dict[str, Any])
@router.get("/", response_model=dict[str, Any], include_in_schema=False)
def listar_producoes(
    competencia: str | None = Query(default=None, description="Competência AAAAMM"),
    medico_id: int | None = Query(default=None, description="ID do profissional executante"),
    unidade_saude_id: int | None = Query(default=None, description="ID da Unidade"),
    data_inicio: date | None = Query(default=None, description="Data início do atendimento"),
    data_fim: date | None = Query(default=None, description="Data fim do atendimento"),
    instrumento: str | None = Query(default=None, description="BPA-C ou BPA-I"),
    termo: str | None = Query(default=None, description="Busca textual por código/nome de procedimento ou paciente"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Lista os registros de produção ambulatorial com filtros e paginação.

    Usuários não-administradores visualizam apenas os próprios lançamentos.
    """
    eh_admin = _eh_admin_producao(ator)
    stmt = select(ProducaoAmbulatorial)
    if not eh_admin:
        stmt = stmt.where(ProducaoAmbulatorial.usuario_id == ator.id)

    if competencia:
        comp_limpa = extrair_competencia(None, competencia)
        stmt = stmt.where(ProducaoAmbulatorial.competencia == comp_limpa)

    if medico_id:
        stmt = stmt.where(ProducaoAmbulatorial.medico_id == medico_id)

    if unidade_saude_id:
        stmt = stmt.where(ProducaoAmbulatorial.unidade_saude_id == unidade_saude_id)

    if data_inicio:
        stmt = stmt.where(ProducaoAmbulatorial.data_atendimento >= data_inicio)

    if data_fim:
        stmt = stmt.where(ProducaoAmbulatorial.data_atendimento <= data_fim)

    if instrumento:
        stmt = stmt.where(ProducaoAmbulatorial.instrumento_registro == instrumento.upper().strip())

    if termo and termo.strip():
        t = f"%{termo.strip()}%"
        stmt = stmt.where(
            or_(
                ProducaoAmbulatorial.procedimento_codigo.ilike(t),
                ProducaoAmbulatorial.procedimento_nome.ilike(t),
                ProducaoAmbulatorial.paciente_nome.ilike(t),
                ProducaoAmbulatorial.paciente_cns.ilike(t),
                ProducaoAmbulatorial.cid10.ilike(t),
            )
        )

    # Conta total
    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = db.exec(count_stmt).one() or 0

    # Ordenação e paginação
    stmt = stmt.order_by(ProducaoAmbulatorial.data_atendimento.desc(), ProducaoAmbulatorial.id.desc())
    stmt = stmt.offset(offset).limit(limit)
    itens = list(db.exec(stmt).all())

    # Mapas de metadados
    medicos_ids = {p.medico_id for p in itens if p.medico_id}
    unidades_ids = {p.unidade_saude_id for p in itens if p.unidade_saude_id}
    equipes_ids = {p.equipe_id for p in itens if p.equipe_id}
    usuarios_ids = {p.usuario_id for p in itens if p.usuario_id}

    map_medicos = {}
    if medicos_ids:
        for m in db.exec(select(Medico).where(Medico.id.in_(medicos_ids))).all():
            map_medicos[m.id] = m.nome

    map_unidades = {}
    if unidades_ids:
        for u in db.exec(select(UnidadeSaude).where(UnidadeSaude.id.in_(unidades_ids))).all():
            map_unidades[u.id] = u.nome

    map_equipes = {}
    if equipes_ids:
        for eq in db.exec(select(EquipeSaude).where(EquipeSaude.id.in_(equipes_ids))).all():
            map_equipes[eq.id] = (eq.nome_equipe, eq.ine)

    map_usuarios = {}
    if usuarios_ids:
        for usr in db.exec(select(User).where(User.id.in_(usuarios_ids))).all():
            map_usuarios[usr.id] = usr.nome or usr.username

    itens_out = [
        _enriquecer_producao_out(p, map_medicos, map_unidades, map_equipes, map_usuarios)
        for p in itens
    ]

    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "somente_proprios": not eh_admin,
        "itens": itens_out,
    }


@router.get("/resumo-competencia", response_model=ResumoCompetenciaOut)
def resumo_competencia(
    competencia: str = Query(..., description="Competência no formato AAAAMM"),
    medico_id: int | None = Query(default=None, description="Filtrar por médico"),
    unidade_saude_id: int | None = Query(default=None, description="Filtrar por unidade de saúde"),
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Retorna indicadores agregados da produção ambulatorial na competência."""
    eh_admin = _eh_admin_producao(ator)
    return obter_resumo_competencia(
        db=db,
        competencia=competencia,
        medico_id=medico_id,
        unidade_saude_id=unidade_saude_id,
        usuario_id=None if eh_admin else ator.id,
    )


@router.post("", response_model=ProducaoAmbulatorialOut, status_code=201)
@router.post("/", response_model=ProducaoAmbulatorialOut, status_code=201, include_in_schema=False)
def cadastrar_producao(
    dados: ProducaoAmbulatorialCreate,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Lança nova produção ambulatorial com validação rigorosa de regras SIA/SUS e SIGTAP."""
    registro = criar_producao(db, dados, usuario_atual=ator)

    # Enriquecimento
    medico = db.get(Medico, registro.medico_id)
    unidade = db.get(UnidadeSaude, registro.unidade_saude_id)
    equipe = db.get(EquipeSaude, registro.equipe_id) if registro.equipe_id else None

    map_medicos = {medico.id: medico.nome} if medico else {}
    map_unidades = {unidade.id: unidade.nome} if unidade else {}
    map_equipes = {equipe.id: (equipe.nome_equipe, equipe.ine)} if equipe else {}
    map_usuarios = {ator.id: ator.nome or ator.username} if ator else {}

    return _enriquecer_producao_out(registro, map_medicos, map_unidades, map_equipes, map_usuarios)


@router.put("/{producao_id}", response_model=ProducaoAmbulatorialOut)
def alterar_producao(
    producao_id: int,
    dados: ProducaoAmbulatorialUpdate,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Atualiza registro de produção ambulatorial existente."""
    atual = db.get(ProducaoAmbulatorial, producao_id)
    if not atual:
        raise HTTPException(status_code=404, detail="Registro de produção ambulatorial não encontrado.")
    if not _eh_admin_producao(ator) and atual.usuario_id != ator.id:
        raise HTTPException(status_code=403, detail="Você só pode editar lançamentos digitados por você.")

    registro = atualizar_producao(db, producao_id, dados, usuario_atual=ator)

    medico = db.get(Medico, registro.medico_id)
    unidade = db.get(UnidadeSaude, registro.unidade_saude_id)
    equipe = db.get(EquipeSaude, registro.equipe_id) if registro.equipe_id else None
    autor = db.get(User, registro.usuario_id) if registro.usuario_id else None

    map_medicos = {medico.id: medico.nome} if medico else {}
    map_unidades = {unidade.id: unidade.nome} if unidade else {}
    map_equipes = {equipe.id: (equipe.nome_equipe, equipe.ine)} if equipe else {}
    map_usuarios = {autor.id: autor.nome or autor.username} if autor else {}

    return _enriquecer_producao_out(registro, map_medicos, map_unidades, map_equipes, map_usuarios)


@router.delete("/{producao_id}", status_code=204)
def remover_producao(
    producao_id: int,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Exclui um registro de produção ambulatorial."""
    atual = db.get(ProducaoAmbulatorial, producao_id)
    if not atual:
        raise HTTPException(status_code=404, detail="Registro de produção ambulatorial não encontrado.")
    if not _eh_admin_producao(ator) and atual.usuario_id != ator.id:
        raise HTTPException(status_code=403, detail="Você só pode excluir lançamentos digitados por você.")
    excluir_producao(db, producao_id)


@router.get("/procedimentos-sigtap", response_model=list[ProcedimentoSigtapItem])
def buscar_procedimentos_sigtap(
    termo: str = Query(..., min_length=1, description="Código (10 dígitos) ou nome do procedimento"),
    cbo: str | None = Query(default=None, description="Filtrar por CBO do profissional"),
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
    _ator: User = Depends(get_current_user),
):
    """Busca rápida de procedimentos do SIGTAP com valores e regras de validação para autocomplete."""
    termo_limpo = termo.strip()
    termo_num = normalizar_cbo(termo_limpo)

    stmt = select(SigtapProcedimento)
    if termo_num and len(termo_num) >= 2:
        stmt = stmt.where(
            or_(
                SigtapProcedimento.codigo.like(f"{termo_limpo}%"),
                SigtapProcedimento.descricao.ilike(f"%{termo_limpo}%"),
            )
        )
    else:
        stmt = stmt.where(SigtapProcedimento.descricao.ilike(f"%{termo_limpo}%"))

    # Filtro opcional por CBO
    if cbo and cbo.strip():
        cbo_limpo = normalizar_cbo(cbo)
        if cbo_limpo:
            procs_cbo = list(
                db.exec(
                    select(SigtapCbo.procedimento_codigo).where(SigtapCbo.cbo == cbo_limpo)
                ).all()
            )
            if procs_cbo:
                stmt = stmt.where(
                    or_(
                        SigtapProcedimento.codigo.in_(procs_cbo),
                        SigtapProcedimento.codigo.in_([c[:10] for c in procs_cbo]),
                    )
                )

    stmt = stmt.order_by(SigtapProcedimento.codigo).limit(limit)
    procs = list(db.exec(stmt).all())

    itens: list[ProcedimentoSigtapItem] = []
    import json

    for p in procs:
        vl_sa = float(p.valor_sa or 0.0)
        vl_sp = float(p.valor_sp or 0.0)
        vl_comb = float(p.valor_combinado or 0.0)
        vl_tot = round(vl_sa + vl_sp, 2)
        if vl_tot <= 0.0 and vl_comb > 0.0:
            vl_tot = round(vl_comb, 2)

        instr_raw = (getattr(p, "instrumentos_permitidos", "") or p.instrumento or "BPA-C").upper()
        instr_list = [x.strip() for x in instr_raw.split(",") if x.strip() in ("BPA-C", "BPA-I")]
        if not instr_list:
            instr_list = [(p.instrumento or "BPA-C").upper()]

        servs_raw: list[dict[str, str]] = []
        try:
            raw_json = getattr(p, "servicos_permitidos_json", "[]") or "[]"
            parsed = json.loads(raw_json)
            if isinstance(parsed, list):
                for item in parsed:
                    if not isinstance(item, dict):
                        continue
                    srv_cod = str(item.get("servico_codigo") or item.get("servico") or "").strip()
                    cls_cod = str(item.get("classificacao_codigo") or item.get("classificacao") or "").strip()
                    srv_nome = str(item.get("servico_nome") or item.get("descricao") or "").strip()
                    cls_nome = str(item.get("classificacao_nome") or "").strip()
                    if srv_cod:
                        servs_raw.append({
                            "servico_codigo": srv_cod,
                            "classificacao_codigo": cls_cod,
                            "servico_nome": srv_nome,
                            "classificacao_nome": cls_nome,
                        })
        except Exception:
            servs_raw = []

        itens.append(
            ProcedimentoSigtapItem(
                id=p.id,
                codigo=p.codigo[:10],
                descricao=p.descricao,
                complexidade=p.complexidade or "AB",
                instrumento=(p.instrumento or "BPA-C").upper(),
                instrumentos_permitidos=",".join(instr_list),
                sexo=(p.sexo or "I").upper(),
                idade_min=p.idade_min or 0,
                idade_max=p.idade_max or 0,
                qtd_maxima=p.qtd_maxima or 0,
                pontos=p.pontos or 0,
                valor_sa=vl_sa,
                valor_sp=vl_sp,
                valor_total=vl_tot,
                exige_cpf=bool(getattr(p, "exige_cpf", False)),
                exige_cns=bool(getattr(p, "exige_cns", False)),
                exige_cid=bool(getattr(p, "exige_cid", False)),
                exige_idade_bpa=bool(getattr(p, "exige_idade_bpa", False)),
                exige_cbo=bool(getattr(p, "exige_cbo", False)),
                exige_servico=bool(getattr(p, "exige_servico", False)),
                servicos_permitidos=servs_raw,
            )
        )
    return itens


@router.get("/cids", response_model=list[dict[str, str]])
def buscar_cids(
    termo: str = Query(..., min_length=1, description="Código CID ou descrição"),
    procedimento_codigo: str | None = Query(default=None, description="Filtrar CIDs compatíveis com este procedimento SIGTAP"),
    limit: int = Query(default=20, ge=1, le=50),
    db: Session = Depends(get_db),
    _ator: User = Depends(get_current_user),
):
    """Busca rápida de diagnósticos CID-10 para preenchimento de BPA-I."""
    t = f"%{termo.strip()}%"
    stmt = select(SigtapCid).where(or_(SigtapCid.cid.ilike(t), SigtapCid.descricao.ilike(t)))
    if procedimento_codigo and procedimento_codigo.strip():
        proc_dig = "".join(ch for ch in procedimento_codigo if ch.isdigit())
        if proc_dig:
            proc_num = proc_dig.rjust(10, "0")[:10]
            # Só aplica filtro restritivo se o procedimento possuir CIDs vinculados no catálogo SIGTAP
            tem_cids = db.exec(
                select(SigtapCid.id).where(SigtapCid.procedimento_codigo == proc_num).limit(1)
            ).first()
            if tem_cids:
                stmt = stmt.where(SigtapCid.procedimento_codigo == proc_num)
    stmt = stmt.order_by(SigtapCid.cid).limit(limit)
    resultados = list(db.exec(stmt).all())
    vistos = set()
    out = []
    for c in resultados:
        if c.cid not in vistos:
            vistos.add(c.cid)
            out.append({"codigo": c.cid, "descricao": c.descricao})
    return out


@router.get("/equipes-saude", response_model=list[dict[str, Any]])
def listar_equipes_saude(
    unidade_saude_id: int | None = Query(default=None, description="Filtrar por unidade"),
    somente_ativas: bool = Query(default=True),
    db: Session = Depends(get_db),
    _ator: User = Depends(get_current_user),
):
    """Lista as equipes de saúde com código INE para vinculação de atendimento."""
    stmt = select(EquipeSaude)
    if unidade_saude_id:
        stmt = stmt.where(EquipeSaude.unidade_saude_id == unidade_saude_id)
    if somente_ativas:
        stmt = stmt.where(EquipeSaude.ativo != False)  # noqa: E712
    stmt = stmt.order_by(EquipeSaude.nome_equipe)

    equipes = list(db.exec(stmt).all())
    return [
        {
            "id": eq.id,
            "unidade_saude_id": eq.unidade_saude_id,
            "ine": eq.ine,
            "nome_equipe": eq.nome_equipe,
            "tipo_equipe": eq.tipo_equipe,
            "ativo": eq.ativo,
        }
        for eq in equipes
    ]


# ==============================================================================
# AGENDA DE PROFISSIONAIS + RECEPÇÃO COM FATURAMENTO BPA AUTOMÁTICO
# ==============================================================================

from datetime import datetime as _dt  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402
from app.models.agenda_profissional import (  # noqa: E402
    AgendaProfissional,
    AgendamentoProfissional,
)
from app.services.producao_service import validar_e_preparar_dados_producao  # noqa: E402


class ProducaoLoteIn(BaseModel):
    itens: list[ProducaoAmbulatorialCreate] = Field(min_length=1)
    modo: str = Field(default="grupo", max_length=20)


class AgendaProfissionalIn(BaseModel):
    medico_id: int
    unidade_saude_id: int
    dia_semana: int = Field(ge=0, le=6)
    hora_inicio: str = Field(pattern=r"^\d{2}:\d{2}$")
    hora_fim: str = Field(pattern=r"^\d{2}:\d{2}$")
    duracao_minutos: int = Field(default=30, ge=5, le=480)
    procedimento_id: int | None = None
    cbo_codigo: str = Field(default="", max_length=10)
    ativo: bool = True
    observacoes: str = Field(default="", max_length=500)


class AgendaProfissionalOut(AgendaProfissionalIn):
    id: int
    medico_nome: str = ""
    unidade_nome: str = ""
    procedimento_codigo: str = ""
    procedimento_nome: str = ""


class AgendamentoProfissionalIn(BaseModel):
    agenda_id: int | None = None
    medico_id: int
    unidade_saude_id: int
    paciente_id: int
    data: date
    hora: str = Field(pattern=r"^\d{2}:\d{2}$")
    procedimento_id: int | None = None
    cbo_codigo: str = Field(default="", max_length=10)
    cid10: str = Field(default="", max_length=10)
    servico_codigo: str = Field(default="", max_length=10)
    classificacao_codigo: str = Field(default="", max_length=10)
    observacoes: str = Field(default="", max_length=500)


class AgendamentoProfissionalOut(AgendamentoProfissionalIn):
    id: int
    procedimento_id: int
    procedimento_codigo: str = ""
    procedimento_nome: str = ""
    paciente_nome: str = ""
    paciente_cpf: str = ""
    paciente_cns: str = ""
    paciente_telefone: str = ""
    medico_nome: str = ""
    unidade_nome: str = ""
    status: str = "agendado"
    producao_id: int | None = None
    recepcionado_em: datetime | None = None
    recepcionado_por: str = ""


class AgendamentoStatusIn(BaseModel):
    status: str = Field(pattern=r"^(agendado|faltou|cancelado)$")
    motivo: str = Field(default="", max_length=500)


def _hhmm_min(valor: str) -> int:
    h, m = (valor or "00:00").split(":")
    return int(h) * 60 + int(m)


def _min_to_hhmm(total: int) -> str:
    return f"{total // 60:02d}:{total % 60:02d}"


def _agenda_out(a: AgendaProfissional, db: Session) -> AgendaProfissionalOut:
    med = db.get(Medico, a.medico_id)
    uni = db.get(UnidadeSaude, a.unidade_saude_id)
    proc = db.get(SigtapProcedimento, a.procedimento_id) if a.procedimento_id else None
    return AgendaProfissionalOut(
        id=a.id,
        medico_id=a.medico_id,
        unidade_saude_id=a.unidade_saude_id,
        dia_semana=a.dia_semana,
        hora_inicio=a.hora_inicio,
        hora_fim=a.hora_fim,
        duracao_minutos=a.duracao_minutos,
        procedimento_id=a.procedimento_id,
        cbo_codigo=a.cbo_codigo,
        ativo=a.ativo,
        observacoes=a.observacoes,
        medico_nome=med.nome if med else "",
        unidade_nome=uni.nome if uni else "",
        procedimento_codigo=proc.codigo if proc else "",
        procedimento_nome=proc.descricao if proc else "",
    )


def _agendamento_out(a: AgendamentoProfissional, db: Session) -> AgendamentoProfissionalOut:
    pac = db.get(Paciente, a.paciente_id)
    med = db.get(Medico, a.medico_id)
    uni = db.get(UnidadeSaude, a.unidade_saude_id)
    proc = db.get(SigtapProcedimento, a.procedimento_id)
    return AgendamentoProfissionalOut(
        id=a.id,
        agenda_id=a.agenda_id,
        medico_id=a.medico_id,
        unidade_saude_id=a.unidade_saude_id,
        paciente_id=a.paciente_id,
        data=a.data,
        hora=a.hora,
        procedimento_id=a.procedimento_id,
        cbo_codigo=a.cbo_codigo,
        cid10=a.cid10,
        servico_codigo=a.servico_codigo,
        classificacao_codigo=a.classificacao_codigo,
        observacoes=a.observacoes,
        procedimento_codigo=a.procedimento_codigo or (proc.codigo if proc else ""),
        procedimento_nome=proc.descricao if proc else "",
        paciente_nome=pac.nome if pac else "",
        paciente_cpf=pac.cpf if pac else "",
        paciente_cns=pac.cns if pac else "",
        paciente_telefone=pac.telefone if pac else "",
        medico_nome=med.nome if med else "",
        unidade_nome=uni.nome if uni else "",
        status=a.status,
        producao_id=a.producao_id,
        recepcionado_em=a.recepcionado_em,
        recepcionado_por=a.recepcionado_por,
    )


@router.post("/lote", response_model=dict[str, Any], status_code=201)
def cadastrar_producao_em_lote(
    dados: ProducaoLoteIn,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Lançamento em grupo/coletivo: valida e grava todos os registros em uma única transação."""
    preparados: list[dict] = []
    for item in dados.itens:
        if dados.modo == "grupo" and item.origem == "DIGITACAO_PROFISSIONAL":
            item = item.model_copy(update={"origem": "LANCAMENTO_GRUPO"})
        preparados.append(validar_e_preparar_dados_producao(db, item, usuario_atual=ator))
    registros = [ProducaoAmbulatorial(**valores) for valores in preparados]
    for r in registros:
        r.criado_em = datetime.utcnow()
        db.add(r)
    db.commit()
    for r in registros:
        db.refresh(r)
    return {"ok": True, "total": len(registros), "ids": [r.id for r in registros]}


@router.get("/agendas", response_model=list[AgendaProfissionalOut])
def listar_agendas_profissionais(
    medico_id: int | None = None,
    unidade_saude_id: int | None = None,
    somente_ativas: bool = True,
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    stmt = select(AgendaProfissional).order_by(
        AgendaProfissional.dia_semana, AgendaProfissional.hora_inicio
    )
    if medico_id:
        stmt = stmt.where(AgendaProfissional.medico_id == medico_id)
    if unidade_saude_id:
        stmt = stmt.where(AgendaProfissional.unidade_saude_id == unidade_saude_id)
    if somente_ativas:
        stmt = stmt.where(AgendaProfissional.ativo == True)  # noqa: E712
    return [_agenda_out(a, db) for a in db.exec(stmt).all()]


@router.post("/agendas", response_model=AgendaProfissionalOut, status_code=201)
def criar_agenda_profissional(
    dados: AgendaProfissionalIn,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    if not db.get(Medico, dados.medico_id):
        raise HTTPException(404, "Profissional não encontrado.")
    if not db.get(UnidadeSaude, dados.unidade_saude_id):
        raise HTTPException(404, "Unidade de saúde não encontrada.")
    if dados.procedimento_id and not db.get(SigtapProcedimento, dados.procedimento_id):
        raise HTTPException(404, "Procedimento SIGTAP não encontrado.")
    if _hhmm_min(dados.hora_fim) <= _hhmm_min(dados.hora_inicio):
        raise HTTPException(400, "Horário final deve ser maior que o horário inicial.")
    obj = AgendaProfissional(
        **dados.model_dump(),
        criado_por=getattr(ator, "nome", "") or ator.username,
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _agenda_out(obj, db)


@router.put("/agendas/{aid}", response_model=AgendaProfissionalOut)
def atualizar_agenda_profissional(
    aid: int,
    dados: AgendaProfissionalIn,
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    obj = db.get(AgendaProfissional, aid)
    if not obj:
        raise HTTPException(404, "Agenda não encontrada.")
    if _hhmm_min(dados.hora_fim) <= _hhmm_min(dados.hora_inicio):
        raise HTTPException(400, "Horário final deve ser maior que o horário inicial.")
    for k, v in dados.model_dump().items():
        setattr(obj, k, v)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _agenda_out(obj, db)


@router.delete("/agendas/{aid}", status_code=204)
def excluir_agenda_profissional(
    aid: int,
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    obj = db.get(AgendaProfissional, aid)
    if not obj:
        raise HTTPException(404, "Agenda não encontrada.")
    futuros = db.exec(
        select(func.count(AgendamentoProfissional.id)).where(
            AgendamentoProfissional.agenda_id == aid,
            AgendamentoProfissional.data >= date.today(),
            AgendamentoProfissional.status == "agendado",
        )
    ).one() or 0
    if futuros:
        raise HTTPException(
            400,
            "Agenda possui consultas futuras marcadas. Cancele/transfira os agendamentos antes de excluí-la.",
        )
    obj.ativo = False
    db.add(obj)
    db.commit()
    return None


@router.get("/agendas/horarios")
def horarios_disponiveis_agenda(
    medico_id: int,
    data_ref: date = Query(alias="data"),
    unidade_saude_id: int | None = None,
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    filtros = [
        AgendaProfissional.medico_id == medico_id,
        AgendaProfissional.ativo == True,  # noqa: E712
        AgendaProfissional.dia_semana == data_ref.weekday(),
    ]
    if unidade_saude_id:
        filtros.append(AgendaProfissional.unidade_saude_id == unidade_saude_id)
    agendas = list(db.exec(select(AgendaProfissional).where(*filtros)).all())
    ocupados = {
        a.hora
        for a in db.exec(
            select(AgendamentoProfissional).where(
                AgendamentoProfissional.medico_id == medico_id,
                AgendamentoProfissional.data == data_ref,
                AgendamentoProfissional.status != "cancelado",
            )
        ).all()
    }
    out: list[dict] = []
    vistos: set[str] = set()
    for ag in agendas:
        slot = _hhmm_min(ag.hora_inicio)
        fim = _hhmm_min(ag.hora_fim)
        while slot < fim:
            hora = _min_to_hhmm(slot)
            if hora not in ocupados and hora not in vistos:
                vistos.add(hora)
                proc = db.get(SigtapProcedimento, ag.procedimento_id) if ag.procedimento_id else None
                out.append(
                    {
                        "hora": hora,
                        "agenda_id": ag.id,
                        "unidade_saude_id": ag.unidade_saude_id,
                        "procedimento_id": ag.procedimento_id,
                        "procedimento_codigo": proc.codigo if proc else "",
                        "procedimento_nome": proc.descricao if proc else "",
                        "cbo_codigo": ag.cbo_codigo,
                    }
                )
            slot += max(5, int(ag.duracao_minutos or 30))
    out.sort(key=lambda x: x["hora"])
    return out


@router.get("/agendamentos-profissionais", response_model=list[AgendamentoProfissionalOut])
def listar_agendamentos_profissionais(
    data_de: date | None = None,
    data_ate: date | None = None,
    medico_id: int | None = None,
    unidade_saude_id: int | None = None,
    status: str | None = None,
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    stmt = select(AgendamentoProfissional).order_by(
        AgendamentoProfissional.data, AgendamentoProfissional.hora
    )
    if data_de:
        stmt = stmt.where(AgendamentoProfissional.data >= data_de)
    if data_ate:
        stmt = stmt.where(AgendamentoProfissional.data <= data_ate)
    if medico_id:
        stmt = stmt.where(AgendamentoProfissional.medico_id == medico_id)
    if unidade_saude_id:
        stmt = stmt.where(AgendamentoProfissional.unidade_saude_id == unidade_saude_id)
    if status:
        stmt = stmt.where(AgendamentoProfissional.status == status)
    return [_agendamento_out(a, db) for a in db.exec(stmt).all()]


@router.post("/agendamentos-profissionais", response_model=AgendamentoProfissionalOut, status_code=201)
def marcar_agendamento_profissional(
    dados: AgendamentoProfissionalIn,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    pac = db.get(Paciente, dados.paciente_id)
    if not pac:
        raise HTTPException(404, "Paciente não encontrado.")
    med = db.get(Medico, dados.medico_id)
    if not med:
        raise HTTPException(404, "Profissional não encontrado.")
    if not db.get(UnidadeSaude, dados.unidade_saude_id):
        raise HTTPException(404, "Unidade de saúde não encontrada.")
    # Serializa marcações concorrentes do mesmo profissional quando não há
    # agenda explícita para servir de lock.
    if not dados.agenda_id:
        db.exec(
            select(Medico).where(Medico.id == dados.medico_id).with_for_update()
        ).first()
    agenda = (
        db.exec(
            select(AgendaProfissional)
            .where(AgendaProfissional.id == dados.agenda_id)
            .with_for_update()
        ).first()
        if dados.agenda_id
        else None
    )
    proc_id = dados.procedimento_id or (agenda.procedimento_id if agenda else None)
    if not proc_id:
        raise HTTPException(400, "Selecione o procedimento SIGTAP da consulta.")
    proc = db.get(SigtapProcedimento, proc_id)
    if not proc:
        raise HTTPException(404, "Procedimento SIGTAP não encontrado.")
    if dados.data < date.today():
        raise HTTPException(400, "Não é permitido agendar em data passada.")
    if agenda and agenda.dia_semana != dados.data.weekday():
        raise HTTPException(400, "A data não corresponde ao dia da agenda selecionada.")
    if agenda and not (agenda.hora_inicio <= dados.hora < agenda.hora_fim):
        raise HTTPException(400, "Horário fora da faixa configurada na agenda.")
    dup = db.exec(
        select(AgendamentoProfissional).where(
            AgendamentoProfissional.medico_id == dados.medico_id,
            AgendamentoProfissional.data == dados.data,
            AgendamentoProfissional.hora == dados.hora,
            AgendamentoProfissional.status != "cancelado",
        )
    ).first()
    if dup:
        raise HTTPException(400, "Horário já ocupado na agenda deste profissional.")
    obj = AgendamentoProfissional(
        **dados.model_dump(exclude={"procedimento_id", "cbo_codigo"}),
        procedimento_id=proc_id,
        procedimento_codigo=proc.codigo,
        cbo_codigo=dados.cbo_codigo or getattr(med, "cbo_codigo", "") or "",
        criado_por=getattr(ator, "nome", "") or ator.username,
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _agendamento_out(obj, db)


@router.patch("/agendamentos-profissionais/{aid}/status", response_model=AgendamentoProfissionalOut)
def alterar_status_agendamento_profissional(
    aid: int,
    dados: AgendamentoStatusIn,
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    obj = db.get(AgendamentoProfissional, aid)
    if not obj:
        raise HTTPException(404, "Agendamento não encontrado.")
    if obj.producao_id and dados.status != "agendado":
        raise HTTPException(400, "Atendimento já faturado; estorne o lançamento na produção antes de alterar o status.")
    obj.status = dados.status
    if dados.motivo:
        obj.observacoes = (obj.observacoes + " | " + dados.motivo.strip()).strip(" |")
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _agendamento_out(obj, db)


@router.post("/agendamentos-profissionais/{aid}/recepcionar", response_model=dict[str, Any])
def recepcionar_agendamento_profissional(
    aid: int,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Recepciona o paciente e lança automaticamente a produção BPA uma única vez."""
    obj = db.exec(
        select(AgendamentoProfissional)
        .where(AgendamentoProfissional.id == aid)
        .with_for_update()
    ).first()
    if not obj:
        raise HTTPException(404, "Agendamento não encontrado.")
    if obj.producao_id:
        return {
            "ok": True,
            "ja_faturado": True,
            "agendamento": _agendamento_out(obj, db).model_dump(),
            "producao_id": obj.producao_id,
        }
    if obj.status != "agendado":
        raise HTTPException(400, f"Agendamento com status '{obj.status}' não pode ser recepcionado.")

    pac = db.get(Paciente, obj.paciente_id)
    med = db.get(Medico, obj.medico_id)
    proc = db.get(SigtapProcedimento, obj.procedimento_id)
    if not pac or not med or not proc:
        raise HTTPException(404, "Paciente, profissional ou procedimento não encontrado.")

    # CPF/CNS: usa o cadastro; se vazio, respeita as exigências do SIGTAP.
    cpf_d = "".join(ch for ch in (pac.cpf or "") if ch.isdigit())
    cns_d = "".join(ch for ch in (pac.cns or "") if ch.isdigit())
    sem_cpf = "N"
    if not cpf_d and (getattr(proc, "exige_cpf", False) or getattr(proc, "exige_cns", False)):
        sem_cpf = "S" if cns_d else "N"
    payload = ProducaoAmbulatorialCreate(
        unidade_saude_id=obj.unidade_saude_id,
        medico_id=obj.medico_id,
        procedimento_id=proc.id,
        procedimento_codigo=proc.codigo,
        procedimento_nome=proc.descricao,
        cbo_codigo=obj.cbo_codigo or getattr(med, "cbo_codigo", "") or "",
        competencia=obj.data.strftime("%Y%m"),
        data_atendimento=obj.data,
        instrumento_registro=(getattr(proc, "instrumento", "") or "BPA-C").upper(),
        quantidade=1,
        paciente_id=pac.id,
        paciente_nome=pac.nome or "",
        paciente_cpf=cpf_d,
        paciente_cns=cns_d,
        paciente_sexo=(pac.sexo or "").upper()[:1],
        paciente_data_nascimento=pac.nascimento,
        paciente_cep=(pac.cep or "").replace("-", "")[:8],
        paciente_logradouro=pac.endereco or "",
        paciente_numero=pac.endereco_numero or "",
        paciente_complemento=pac.complemento or "",
        paciente_bairro=pac.bairro or "",
        paciente_telefone=pac.telefone or "",
        paciente_sem_cpf=sem_cpf,
        cid10=obj.cid10,
        servico_codigo=obj.servico_codigo,
        classificacao_codigo=obj.classificacao_codigo,
        origem="AGENDA_PROFISSIONAL",
        status="VALIDADO",
    )
    producao = criar_producao(db, payload, usuario_atual=ator)
    obj.status = "recepcionado"
    obj.recepcionado_em = datetime.utcnow()
    obj.recepcionado_por = getattr(ator, "nome", "") or ator.username
    obj.producao_id = producao.id
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return {
        "ok": True,
        "ja_faturado": False,
        "agendamento": _agendamento_out(obj, db).model_dump(),
        "producao_id": producao.id,
    }
