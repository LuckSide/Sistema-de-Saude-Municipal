from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session, col, func, or_, select

from app.core.deps import get_current_user_senha_ok as get_current_user, get_db
from app.models.cadastros_saude import EquipeSaude, Medico, UnidadeSaude
from app.models.lab_exames import SigtapCbo, SigtapCid, SigtapProcedimento
from app.models.producao_ambulatorial import ProducaoAmbulatorial
from app.models.tfd import Paciente
from app.models.user import User
from app.services.busca import ilike_sem_acento
from app.services.permissoes import telas_list
from app.schemas.producao_ambulatorial import (
    ProcedimentoSigtapItem,
    ProducaoAmbulatorialCreate,
    ProducaoAmbulatorialLoteCreate,
    ProducaoAmbulatorialOut,
    ProducaoAmbulatorialUpdate,
    ProducaoComprovanteProfissional,
    ProducaoGrupoCreate,
    ProducaoGrupoLancamentoIn,
    ProducaoGrupoOut,
    ProducaoGrupoUpdate,
    ResumoCompetenciaOut,
)
from app.services.producao_comprovante_service import montar_comprovante_profissional
from app.services.producao_grupo_service import (
    atualizar_grupo,
    criar_grupo,
    criar_producao_grupo,
    excluir_grupo,
    listar_grupos,
)
from app.services.producao_service import (
    atualizar_producao,
    calcular_idade_em_anos,
    criar_producao,
    criar_producao_lote,
    excluir_producao,
    extrair_competencia,
    normalizar_cbo,
    variantes_codigo_sigtap,
    obter_resumo_competencia,
    resolver_unidade_padrao_medico,
    validar_compatibilidade_cbo_procedimento,
)

router = APIRouter()


def _eh_admin_producao(user: User) -> bool:
    """Admins enxergam todo o histórico da produção; demais usuários apenas seus lançamentos."""
    if getattr(user, "is_superuser", False):
        return True
    telas = set(telas_list(user))
    return "usuarios" in telas or "cfg_geral" in telas


def _mascarar_valores_producao(out: ProducaoAmbulatorialOut) -> ProducaoAmbulatorialOut:
    """Zera os valores financeiros para quem não é administrador da produção.

    A tela já oculta os valores, mas o mascaramento no payload evita que eles
    sejam lidos diretamente na resposta da API por um usuário não-admin.
    """
    out.valor_unitario = 0.0
    out.valor_total = 0.0
    return out


def _mascarar_valores_resumo(resumo: ResumoCompetenciaOut) -> ResumoCompetenciaOut:
    """Zera os valores financeiros do resumo para usuários não-administradores."""
    resumo.valor_total = 0.0
    resumo.valor_bpac = 0.0
    resumo.valor_bpai = 0.0
    for top in resumo.top_procedimentos:
        top.valor_total = 0.0
    return resumo


def _medico_id_vinculado(user: User) -> int | None:
    """Retorna o medico_id do profissional autenticado quando não for administrador."""
    if _eh_admin_producao(user):
        return None
    mid = getattr(user, "medico_id", None)
    return int(mid) if mid else None


def _resolver_medico_id_escopo(
    ator: User,
    medico_id_informado: int | None,
    *,
    exigir: bool = True,
) -> int | None:
    """Garante isolamento estrito do profissional autenticado e auto-preenche medico_id."""
    mid_vinc = _medico_id_vinculado(ator)
    if mid_vinc is not None:
        if medico_id_informado is not None and int(medico_id_informado) != mid_vinc:
            raise HTTPException(
                status_code=403,
                detail="Acesso negado: o profissional autenticado só pode visualizar e gerenciar sua própria agenda, agendamentos e produção.",
            )
        return mid_vinc
    if exigir and not medico_id_informado:
        raise HTTPException(status_code=422, detail="Informe o profissional executante.")
    return int(medico_id_informado) if medico_id_informado else None


# Telas de gestão autorizadas a emitir comprovante de outro profissional.
_TELAS_GESTAO_COMPROVANTE = frozenset(
    {
        "usuarios",
        "cfg_geral",
        "faturamento_bpa",
        "tfd_faturamento",
        "lab_faturamento",
    }
)


def _eh_gestor_comprovante(user: User) -> bool:
    """Gestores do faturamento/administração podem emitir para qualquer profissional."""
    if getattr(user, "is_superuser", False):
        return True
    return bool(set(telas_list(user)) & _TELAS_GESTAO_COMPROVANTE)


def _resolver_medico_id_comprovante(ator: User, medico_id_informado: int | None) -> int:
    """Escopo estrito do comprovante: profissional só emite o próprio relatório.

    Gestores (superuser ou telas de faturamento/administração) precisam informar
    explicitamente o profissional. Não reaproveita ``_eh_admin_producao`` para
    não alterar o comportamento dos demais endpoints.
    """
    if _eh_gestor_comprovante(ator):
        if medico_id_informado:
            return int(medico_id_informado)
        # Gestor que também é profissional vinculado pode emitir o próprio
        # relatório sem repetir o medico_id; para terceiros, é obrigatório.
        mid_gestor = getattr(ator, "medico_id", None)
        if mid_gestor:
            return int(mid_gestor)
        raise HTTPException(
            status_code=422,
            detail="Informe o profissional (medico_id) para emitir o comprovante.",
        )

    mid = getattr(ator, "medico_id", None)
    if not mid:
        raise HTTPException(
            status_code=403,
            detail="Acesso negado: o usuário não está vinculado a um profissional de saúde.",
        )
    if medico_id_informado is not None and int(medico_id_informado) != int(mid):
        raise HTTPException(
            status_code=403,
            detail="Acesso negado: o profissional autenticado só pode emitir o próprio comprovante.",
        )
    return int(mid)


@router.get(
    "/comprovante-profissional",
    response_model=ProducaoComprovanteProfissional,
)
def obter_comprovante_producao_profissional(
    competencia: str | None = Query(
        default=None, description="Competência no formato AAAAMM"
    ),
    data: date | None = Query(default=None, description="Dia específico do atendimento"),
    data_inicio: date | None = Query(default=None, description="Data inicial do período"),
    data_fim: date | None = Query(default=None, description="Data final do período"),
    ids: list[int] | None = Query(
        default=None,
        description="IDs de lançamentos recém-criados (impressão imediata)",
    ),
    medico_id: int | None = Query(
        default=None,
        description="Profissional executante (obrigatório para gestores)",
    ),
    unidade_saude_id: int | None = Query(
        default=None, description="Filtro opcional por unidade de saúde"
    ),
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Emite o comprovante formal de produção de um profissional.

    O profissional autenticado só acessa a própria produção; gestores de
    faturamento/administração precisam informar ``medico_id`` explicitamente.
    """
    medico_id_eff = _resolver_medico_id_comprovante(ator, medico_id)
    return montar_comprovante_profissional(
        db,
        ator,
        medico_id=medico_id_eff,
        competencia=competencia,
        data=data,
        data_inicio=data_inicio,
        data_fim=data_fim,
        ids=ids,
        unidade_saude_id=unidade_saude_id,
    )


@router.get("/meu-perfil-profissional", response_model=dict[str, Any])
def obter_meu_perfil_profissional(
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Retorna os dados do profissional vinculado ao usuário autenticado (CBO, CNS, unidade padrão)."""
    eh_admin = _eh_admin_producao(ator)
    mid = getattr(ator, "medico_id", None)
    med = db.get(Medico, mid) if mid else None
    unidade_id = resolver_unidade_padrao_medico(db, ator, med)
    unidade = db.get(UnidadeSaude, unidade_id) if unidade_id else None
    unidades_ids = [
        int(x.strip())
        for x in (getattr(med, "unidades_ids", "") or "").split(",")
        if x.strip().isdigit()
    ]
    if unidade_id and unidade_id not in unidades_ids:
        unidades_ids.insert(0, unidade_id)
    return {
        "usuario_id": ator.id,
        "eh_admin": eh_admin,
        "vinculado": med is not None,
        "medico_id": med.id if med else None,
        "nome": med.nome if med else (ator.nome or ator.username),
        "cbo_codigo": normalizar_cbo(med.cbo_codigo) if med else "",
        "cbo_descricao": getattr(med, "cbo_descricao", "") if med else "",
        "cns": getattr(med, "cns", "") if med else "",
        "conselho_tipo": getattr(med, "conselho_tipo", "") if med else "",
        "crm": getattr(med, "crm", "") if med else "",
        "unidade_saude_id": unidade_id,
        "unidade_saude_nome": unidade.nome if unidade else "",
        "unidades_ids": unidades_ids,
    }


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
    mid_vinc = _medico_id_vinculado(ator)
    stmt = select(ProducaoAmbulatorial)
    if mid_vinc is not None:
        if medico_id is not None and int(medico_id) != mid_vinc:
            raise HTTPException(
                status_code=403,
                detail="Acesso negado: o profissional autenticado só pode visualizar sua própria produção.",
            )
        stmt = stmt.where(ProducaoAmbulatorial.medico_id == mid_vinc)
    elif not eh_admin:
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
                ilike_sem_acento(db, ProducaoAmbulatorial.procedimento_nome, termo.strip()),
                ilike_sem_acento(db, ProducaoAmbulatorial.paciente_nome, termo.strip()),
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
    if not eh_admin:
        # Profissional/digitador não-admin não recebe valores financeiros.
        for item in itens_out:
            _mascarar_valores_producao(item)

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
    mid_vinc = _medico_id_vinculado(ator)
    if mid_vinc is not None:
        if medico_id is not None and int(medico_id) != mid_vinc:
            raise HTTPException(
                status_code=403,
                detail="Acesso negado: o profissional autenticado só pode visualizar o próprio resumo de produção.",
            )
        resumo = obter_resumo_competencia(
            db=db,
            competencia=competencia,
            medico_id=mid_vinc,
            unidade_saude_id=unidade_saude_id,
            usuario_id=None,
        )
    else:
        resumo = obter_resumo_competencia(
            db=db,
            competencia=competencia,
            medico_id=medico_id,
            unidade_saude_id=unidade_saude_id,
            usuario_id=None if eh_admin else ator.id,
        )
    if not eh_admin:
        _mascarar_valores_resumo(resumo)
    return resumo


# ==============================================================================
# GRUPOS DE PACIENTES PARA LANÇAMENTO COLETIVO (BPA-C)
# ==============================================================================


@router.get("/grupos", response_model=list[ProducaoGrupoOut])
def listar_grupos_producao(
    incluir_inativos: bool = Query(default=False),
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Lista os grupos de pacientes reutilizáveis nos lançamentos coletivos."""
    return listar_grupos(db, incluir_inativos=incluir_inativos)


@router.post("/grupos", response_model=ProducaoGrupoOut, status_code=201)
def cadastrar_grupo_producao(
    dados: ProducaoGrupoCreate,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Cria um grupo de pacientes (nome + participantes)."""
    return criar_grupo(db, dados, usuario=ator)


@router.put("/grupos/{grupo_id}", response_model=ProducaoGrupoOut)
def editar_grupo_producao(
    grupo_id: int,
    dados: ProducaoGrupoUpdate,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Edita o nome, a descrição e/ou os participantes de um grupo."""
    return atualizar_grupo(db, grupo_id, dados, usuario=ator)


@router.delete("/grupos/{grupo_id}", status_code=204)
def remover_grupo_producao(
    grupo_id: int,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Remove um grupo de pacientes (a produção já lançada é preservada)."""
    excluir_grupo(db, grupo_id)
    return None


@router.post("/grupos/lancar", response_model=dict[str, Any], status_code=201)
def lancar_producao_em_grupo(
    dados: ProducaoGrupoLancamentoIn,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Lança o mesmo procedimento BPA-C para todos os participantes do grupo.

    A operação é atômica: se um participante falhar na validação do
    SIGTAP/SIA, nenhum registro do grupo é gravado.
    """
    registros = criar_producao_grupo(db, dados, usuario=ator)
    return {
        "ok": True,
        "total": len(registros),
        "ids": [r.id for r in registros],
    }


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

    out = _enriquecer_producao_out(registro, map_medicos, map_unidades, map_equipes, map_usuarios)
    if not _eh_admin_producao(ator):
        _mascarar_valores_producao(out)
    return out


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
    mid_vinc = _medico_id_vinculado(ator)
    if mid_vinc is not None:
        if atual.medico_id != mid_vinc:
            raise HTTPException(
                status_code=403,
                detail="Acesso negado: o profissional autenticado só pode editar a própria produção.",
            )
    elif not _eh_admin_producao(ator) and atual.usuario_id != ator.id:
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

    out = _enriquecer_producao_out(registro, map_medicos, map_unidades, map_equipes, map_usuarios)
    if not _eh_admin_producao(ator):
        _mascarar_valores_producao(out)
    return out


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
    mid_vinc = _medico_id_vinculado(ator)
    if mid_vinc is not None:
        if atual.medico_id != mid_vinc:
            raise HTTPException(
                status_code=403,
                detail="Acesso negado: o profissional autenticado só pode excluir a própria produção.",
            )
    elif not _eh_admin_producao(ator) and atual.usuario_id != ator.id:
        raise HTTPException(status_code=403, detail="Você só pode excluir lançamentos digitados por você.")
    excluir_producao(db, producao_id)


@router.get("/procedimentos-sigtap", response_model=list[ProcedimentoSigtapItem])
def buscar_procedimentos_sigtap(
    termo: str = Query(..., min_length=1, description="Código (10 dígitos) ou nome do procedimento"),
    cbo: str | None = Query(default=None, description="Filtrar por CBO do profissional"),
    medico_id: int | None = Query(default=None, description="Filtrar pelo CBO do profissional executante"),
    apenas_cbo_profissional: bool = Query(
        default=False,
        description="Quando true, exige filtro estrito pelo CBO do profissional",
    ),
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Busca rápida de procedimentos do SIGTAP com filtro estrito por CBO do profissional."""
    termo_limpo = termo.strip()
    prefixos_codigo = variantes_codigo_sigtap(termo_limpo)
    pode_ver_valores = _eh_admin_producao(ator)

    mid_vinc = _medico_id_vinculado(ator)
    cbo_efetivo = ""
    aplicar_filtro_cbo = False

    if mid_vinc is not None:
        if medico_id is not None and int(medico_id) != mid_vinc:
            raise HTTPException(
                status_code=403,
                detail="Acesso negado: o profissional autenticado só pode consultar procedimentos para o próprio CBO.",
            )
        med_vinc = db.get(Medico, mid_vinc)
        cbo_efetivo = normalizar_cbo(med_vinc.cbo_codigo) if med_vinc else ""
        aplicar_filtro_cbo = True
    elif medico_id is not None:
        med_sel = db.get(Medico, medico_id)
        if not med_sel:
            raise HTTPException(status_code=404, detail="Profissional não encontrado.")
        cbo_efetivo = normalizar_cbo(med_sel.cbo_codigo) or (normalizar_cbo(cbo) if cbo else "")
        aplicar_filtro_cbo = True
    elif cbo and cbo.strip():
        cbo_efetivo = normalizar_cbo(cbo)
        aplicar_filtro_cbo = bool(cbo_efetivo)
    elif apenas_cbo_profissional:
        return []

    stmt = select(SigtapProcedimento)
    if prefixos_codigo and max(len(p) for p in prefixos_codigo) >= 2:
        condicoes_codigo = [
            SigtapProcedimento.codigo.like(f"{p}%") for p in prefixos_codigo
        ]
        stmt = stmt.where(
            or_(
                *condicoes_codigo,
                ilike_sem_acento(db, SigtapProcedimento.descricao, termo_limpo),
            )
        )
    else:
        stmt = stmt.where(
            ilike_sem_acento(db, SigtapProcedimento.descricao, termo_limpo)
        )

    # Filtro estrito por CBO na tabela de compatibilidade SIGTAP
    if aplicar_filtro_cbo:
        if not cbo_efetivo:
            return []
        tem_tabela_cbo = db.exec(select(SigtapCbo.id).limit(1)).first() is not None
        if tem_tabela_cbo:
            todas_relacoes = list(db.exec(select(SigtapCbo.procedimento_codigo, SigtapCbo.cbo)).all())
            codigos_permitidos = sorted(
                {
                    str(proc_cod)[:10]
                    for proc_cod, cbo_rel in todas_relacoes
                    if proc_cod and normalizar_cbo(cbo_rel) == cbo_efetivo
                }
            )
            # Procedimentos que NÃO exigem CBO (ex.: toda a forma de
            # organização 01.02.01 - Vigilância Sanitária) não possuem
            # vínculo em sigtap_cbos. Eles podem ser executados por
            # qualquer profissional e não podem ser excluídos pela trava;
            # esta é a mesma regra usada em
            # validar_compatibilidade_cbo_procedimento.
            sem_restricao_cbo = ~SigtapProcedimento.codigo.in_(
                select(SigtapCbo.procedimento_codigo)
                .where(SigtapCbo.procedimento_codigo.is_not(None))
                .distinct()
            )
            stmt = stmt.where(
                or_(
                    SigtapProcedimento.codigo.in_(codigos_permitidos),
                    sem_restricao_cbo,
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
        if not pode_ver_valores:
            # Usuário não-admin não recebe valores financeiros no catálogo.
            vl_sa = 0.0
            vl_sp = 0.0
            vl_tot = 0.0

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
    stmt = select(SigtapCid).where(
        or_(
            SigtapCid.cid.ilike(t),
            ilike_sem_acento(db, SigtapCid.descricao, termo.strip()),
        )
    )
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
from pydantic import BaseModel, Field, field_validator  # noqa: E402
from app.models.agenda_profissional import (  # noqa: E402
    AgendaProfissional,
    AgendamentoProfissional,
)
from app.services.producao_service import validar_e_preparar_dados_producao  # noqa: E402
from app.services.agenda_profissional_service import (  # noqa: E402
    datas_feriado,
    gerar_grade_semanal,
    slots_na_faixa,
)


class ProducaoLoteIn(BaseModel):
    itens: list[ProducaoAmbulatorialCreate] = Field(min_length=1)
    modo: str = Field(default="grupo", max_length=20)


class AgendaProfissionalIn(BaseModel):
    medico_id: int | None = None
    unidade_saude_id: int | None = None
    dia_semana: int = Field(ge=0, le=6)
    hora_inicio: str = Field(pattern=r"^\d{2}:\d{2}$")
    hora_fim: str = Field(pattern=r"^\d{2}:\d{2}$")
    duracao_minutos: int = Field(default=30, ge=5, le=480)
    vagas_por_dia: int | None = Field(default=None, ge=1, le=200)
    procedimento_id: int | None = None
    cbo_codigo: str = Field(default="", max_length=10)
    ativo: bool = True
    observacoes: str = Field(default="", max_length=500)


class AgendaProfissionalOut(AgendaProfissionalIn):
    id: int
    medico_id: int
    unidade_saude_id: int
    medico_nome: str = ""
    unidade_nome: str = ""
    procedimento_codigo: str = ""
    procedimento_nome: str = ""


class AgendamentoProfissionalIn(BaseModel):
    agenda_id: int | None = None
    medico_id: int | None = None
    unidade_saude_id: int | None = None
    paciente_id: int
    data: date
    hora: str = Field(pattern=r"^\d{2}:\d{2}$")
    procedimento_id: int | None = None
    procedimento_codigo: str | None = None
    cbo_codigo: str = Field(default="", max_length=10)
    cid10: str = Field(default="", max_length=10)
    servico_codigo: str = Field(default="", max_length=10)
    classificacao_codigo: str = Field(default="", max_length=10)
    observacoes: str = Field(default="", max_length=500)


class AgendamentoProfissionalOut(AgendamentoProfissionalIn):
    id: int
    medico_id: int
    unidade_saude_id: int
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
    faturado_bpa: bool = False
    pronto_para_bpa: bool = False
    instrumento_registro: str = ""
    valor_total_bpa: float = 0.0
    recepcionado_em: datetime | None = None
    recepcionado_por: str = ""


class AgendamentoStatusIn(BaseModel):
    status: str = Field(pattern=r"^(agendado|recepcionado|atendido|faltou|cancelado)$")
    motivo: str = Field(default="", max_length=500)


class RecepcionarAgendamentoIn(BaseModel):
    procedimento_id: int | None = None
    procedimento_codigo: str | None = None
    cid10: str | None = None
    cid_codigo: str | None = None
    quantidade: int = Field(default=1, ge=1)
    servico_codigo: str | None = None
    classificacao_codigo: str | None = None
    cbo_codigo: str | None = None
    status_final: str = Field(default="recepcionado", pattern=r"^(recepcionado|atendido)$")


class RecepcionarLoteIn(BaseModel):
    agendamento_ids: list[int] = Field(min_length=1)
    procedimento_id: int | None = None
    procedimento_codigo: str | None = None
    cid10: str | None = None
    cid_codigo: str | None = None
    quantidade: int = Field(default=1, ge=1)
    servico_codigo: str | None = None
    classificacao_codigo: str | None = None
    cbo_codigo: str | None = None
    status_final: str = Field(default="recepcionado", pattern=r"^(recepcionado|atendido)$")


class AgendaGradeSemanalIn(BaseModel):
    medico_id: int | None = None
    unidade_saude_id: int | None = None
    dias_semana: list[int] = Field(min_length=1)
    hora_inicio: str = Field(pattern=r"^\d{2}:\d{2}$")
    hora_fim: str = Field(pattern=r"^\d{2}:\d{2}$")
    duracao_minutos: int = Field(default=30, ge=5, le=480)
    vagas_por_dia: int | None = Field(default=None, ge=1, le=200)
    procedimento_id: int | None = None
    cbo_codigo: str = Field(default="", max_length=10)
    observacoes: str = Field(default="", max_length=500)
    data_inicio: date
    data_fim: date

    @field_validator("dias_semana")
    @classmethod
    def _validar_dias_semana(cls, dias: list[int]) -> list[int]:
        if any(int(d) < 0 or int(d) > 6 for d in dias):
            raise ValueError("Os dias da semana devem estar entre 0 (segunda) e 6 (domingo).")
        return dias


class AgendaGradeSemanalOut(BaseModel):
    ok: bool = True
    criados: int = 0
    atualizados: int = 0
    dias_configurados: int = 0
    vagas_por_semana: int = 0
    vagas_no_periodo: int = 0
    datas_ignoradas_feriado: list[str] = Field(default_factory=list)
    agendas: list[AgendaProfissionalOut] = Field(default_factory=list)


class DisponibilidadeDiaOut(BaseModel):
    data: str
    dia_semana: int
    vagas_totais: int = 0
    vagas_ocupadas: int = 0
    feriado: bool = False
    bloqueado: bool = False


class AgendamentoCancelarIn(BaseModel):
    motivo: str = Field(min_length=3, max_length=500)


class CancelamentoAgendamentoOut(BaseModel):
    ok: bool = True
    agendamento: AgendamentoProfissionalOut
    producao_estornada: bool = False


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
        vagas_por_dia=a.vagas_por_dia,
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
    prod = db.get(ProducaoAmbulatorial, a.producao_id) if a.producao_id else None
    instrumento = (
        prod.instrumento_registro
        if prod
        else ((getattr(proc, "instrumento", "") or "BPA-C").upper() if proc else "")
    )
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
        faturado_bpa=bool(a.producao_id),
        pronto_para_bpa=bool(a.producao_id),
        instrumento_registro=instrumento,
        valor_total_bpa=float(prod.valor_total) if prod else 0.0,
        recepcionado_em=a.recepcionado_em,
        recepcionado_por=a.recepcionado_por,
    )


@router.post("/lote-pacientes", response_model=dict[str, Any], status_code=201)
def cadastrar_producao_lote_pacientes(
    dados: ProducaoAmbulatorialLoteCreate,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Lança o mesmo procedimento BPA-I para vários pacientes de uma só vez.

    A operação é atômica: se qualquer paciente falhar na validação do
    SIGTAP/SIA, nenhum registro do lote é gravado.
    """
    registros = criar_producao_lote(db, dados, usuario_atual=ator)
    return {
        "ok": True,
        "total": len(registros),
        "ids": [r.id for r in registros],
    }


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
    ator: User = Depends(get_current_user),
):
    medico_id_eff = _resolver_medico_id_escopo(ator, medico_id, exigir=False)
    stmt = select(AgendaProfissional).order_by(
        AgendaProfissional.dia_semana, AgendaProfissional.hora_inicio
    )
    if medico_id_eff:
        stmt = stmt.where(AgendaProfissional.medico_id == medico_id_eff)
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
    medico_id_eff = _resolver_medico_id_escopo(ator, dados.medico_id, exigir=True)
    med = db.get(Medico, medico_id_eff)
    if not med:
        raise HTTPException(404, "Profissional não encontrado.")
    unidade_id_eff = dados.unidade_saude_id or resolver_unidade_padrao_medico(db, ator, med)
    if not unidade_id_eff:
        raise HTTPException(422, "Unidade de saúde é obrigatória.")
    if not db.get(UnidadeSaude, unidade_id_eff):
        raise HTTPException(404, "Unidade de saúde não encontrada.")
    cbo_eff = normalizar_cbo(dados.cbo_codigo) or normalizar_cbo(getattr(med, "cbo_codigo", ""))
    if dados.procedimento_id:
        proc = db.get(SigtapProcedimento, dados.procedimento_id)
        if not proc:
            raise HTTPException(404, "Procedimento SIGTAP não encontrado.")
        if cbo_eff:
            validar_compatibilidade_cbo_procedimento(db, proc, cbo_eff)
    if _hhmm_min(dados.hora_fim) <= _hhmm_min(dados.hora_inicio):
        raise HTTPException(400, "Horário final deve ser maior que o horário inicial.")
    payload = dados.model_dump(exclude={"medico_id", "unidade_saude_id", "cbo_codigo"})
    obj = AgendaProfissional(
        **payload,
        medico_id=medico_id_eff,
        unidade_saude_id=unidade_id_eff,
        cbo_codigo=cbo_eff,
        criado_por=getattr(ator, "nome", "") or ator.username,
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _agenda_out(obj, db)


@router.post("/agendas/grade-semanal", response_model=AgendaGradeSemanalOut)
def criar_grade_semanal_profissional(
    dados: AgendaGradeSemanalIn,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Gera/atualiza a grade semanal em lote sem duplicar linhas existentes.

    O período informado serve para calcular as vagas e ignorar feriados
    nacionais; as linhas de molde semanal são únicas por dia/horário.
    """
    medico_id_eff = _resolver_medico_id_escopo(ator, dados.medico_id, exigir=True)
    med = db.get(Medico, medico_id_eff)
    if not med:
        raise HTTPException(404, "Profissional não encontrado.")
    unidade_id_eff = dados.unidade_saude_id or resolver_unidade_padrao_medico(db, ator, med)
    if not unidade_id_eff:
        raise HTTPException(422, "Unidade de saúde é obrigatória.")
    if not db.get(UnidadeSaude, unidade_id_eff):
        raise HTTPException(404, "Unidade de saúde não encontrada.")

    cbo_eff = normalizar_cbo(dados.cbo_codigo) or normalizar_cbo(getattr(med, "cbo_codigo", ""))
    if dados.procedimento_id:
        proc = db.get(SigtapProcedimento, dados.procedimento_id)
        if not proc:
            raise HTTPException(404, "Procedimento SIGTAP não encontrado.")
        if cbo_eff:
            validar_compatibilidade_cbo_procedimento(db, proc, cbo_eff)

    try:
        resumo = gerar_grade_semanal(
            db,
            medico_id=medico_id_eff,
            unidade_saude_id=unidade_id_eff,
            dias_semana=dados.dias_semana,
            hora_inicio=dados.hora_inicio,
            hora_fim=dados.hora_fim,
            duracao_minutos=dados.duracao_minutos,
            vagas_por_dia=dados.vagas_por_dia,
            procedimento_id=dados.procedimento_id,
            cbo_codigo=cbo_eff,
            observacoes=dados.observacoes,
            data_inicio=dados.data_inicio,
            data_fim=dados.data_fim,
            criado_por=getattr(ator, "nome", "") or ator.username,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    db.commit()
    for agenda in resumo["agendas"]:
        db.refresh(agenda)

    return AgendaGradeSemanalOut(
        ok=True,
        criados=resumo["criados"],
        atualizados=resumo["atualizados"],
        dias_configurados=resumo["dias_configurados"],
        vagas_por_semana=resumo["vagas_por_semana"],
        vagas_no_periodo=resumo["vagas_no_periodo"],
        datas_ignoradas_feriado=resumo["datas_ignoradas_feriado"],
        agendas=[_agenda_out(a, db) for a in resumo["agendas"]],
    )


@router.put("/agendas/{aid}", response_model=AgendaProfissionalOut)
def atualizar_agenda_profissional(
    aid: int,
    dados: AgendaProfissionalIn,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    obj = db.get(AgendaProfissional, aid)
    if not obj:
        raise HTTPException(404, "Agenda não encontrada.")
    _resolver_medico_id_escopo(ator, obj.medico_id, exigir=True)
    medico_id_eff = _resolver_medico_id_escopo(ator, dados.medico_id or obj.medico_id, exigir=True)
    med = db.get(Medico, medico_id_eff)
    if not med:
        raise HTTPException(404, "Profissional não encontrado.")
    unidade_id_eff = dados.unidade_saude_id or obj.unidade_saude_id
    if not db.get(UnidadeSaude, unidade_id_eff):
        raise HTTPException(404, "Unidade de saúde não encontrada.")
    cbo_eff = normalizar_cbo(dados.cbo_codigo) or normalizar_cbo(getattr(med, "cbo_codigo", ""))
    if dados.procedimento_id:
        proc = db.get(SigtapProcedimento, dados.procedimento_id)
        if not proc:
            raise HTTPException(404, "Procedimento SIGTAP não encontrado.")
        if cbo_eff:
            validar_compatibilidade_cbo_procedimento(db, proc, cbo_eff)
    if _hhmm_min(dados.hora_fim) <= _hhmm_min(dados.hora_inicio):
        raise HTTPException(400, "Horário final deve ser maior que o horário inicial.")
    for k, v in dados.model_dump(exclude={"medico_id", "unidade_saude_id", "cbo_codigo"}).items():
        setattr(obj, k, v)
    obj.medico_id = medico_id_eff
    obj.unidade_saude_id = unidade_id_eff
    obj.cbo_codigo = cbo_eff
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _agenda_out(obj, db)


@router.delete("/agendas/{aid}", status_code=204)
def excluir_agenda_profissional(
    aid: int,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    obj = db.get(AgendaProfissional, aid)
    if not obj:
        raise HTTPException(404, "Agenda não encontrada.")
    _resolver_medico_id_escopo(ator, obj.medico_id, exigir=True)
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
    medico_id: int | None = None,
    data_ref: date = Query(alias="data"),
    unidade_saude_id: int | None = None,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    medico_id_eff = _resolver_medico_id_escopo(ator, medico_id, exigir=True)
    if datas_feriado(db, data_ref, data_ref):
        return []
    filtros = [
        AgendaProfissional.medico_id == medico_id_eff,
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
                AgendamentoProfissional.medico_id == medico_id_eff,
                AgendamentoProfissional.data == data_ref,
                AgendamentoProfissional.status != "cancelado",
            )
        ).all()
    }
    out: list[dict] = []
    vistos: set[str] = set()
    for ag in agendas:
        for hora in slots_na_faixa(
            ag.hora_inicio, ag.hora_fim, ag.duracao_minutos, ag.vagas_por_dia
        ):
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
    out.sort(key=lambda x: x["hora"])
    return out


@router.get("/agendas/disponibilidade", response_model=list[DisponibilidadeDiaOut])
def disponibilidade_agenda_profissional(
    data_de: date = Query(..., description="Data inicial do intervalo"),
    data_ate: date = Query(..., description="Data final do intervalo"),
    medico_id: int | None = None,
    unidade_saude_id: int | None = None,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Retorna vagas totais/ocupadas por dia, sinalizando feriados bloqueados."""
    medico_id_eff = _resolver_medico_id_escopo(ator, medico_id, exigir=True)
    if data_ate < data_de:
        raise HTTPException(400, "A data final deve ser maior ou igual à data inicial.")
    if (data_ate - data_de).days + 1 > 62:
        raise HTTPException(
            400, "O período de consulta de disponibilidade não pode exceder 62 dias."
        )

    feriados = datas_feriado(db, data_de, data_ate)

    filtros = [
        AgendaProfissional.medico_id == medico_id_eff,
        AgendaProfissional.ativo == True,  # noqa: E712
    ]
    if unidade_saude_id:
        filtros.append(AgendaProfissional.unidade_saude_id == unidade_saude_id)
    agendas = list(db.exec(select(AgendaProfissional).where(*filtros)).all())
    agendas_por_dia: dict[int, list[AgendaProfissional]] = {}
    for ag in agendas:
        agendas_por_dia.setdefault(ag.dia_semana, []).append(ag)

    ocup_stmt = (
        select(AgendamentoProfissional.data, func.count(AgendamentoProfissional.id))
        .where(
            AgendamentoProfissional.medico_id == medico_id_eff,
            AgendamentoProfissional.data >= data_de,
            AgendamentoProfissional.data <= data_ate,
            AgendamentoProfissional.status != "cancelado",
        )
        .group_by(AgendamentoProfissional.data)
    )
    if unidade_saude_id:
        ocup_stmt = ocup_stmt.where(
            AgendamentoProfissional.unidade_saude_id == unidade_saude_id
        )
    ocupadas_por_dia = {
        linha[0]: int(linha[1] or 0) for linha in db.exec(ocup_stmt).all()
    }

    out: list[DisponibilidadeDiaOut] = []
    dia = data_de
    while dia <= data_ate:
        feriado = dia in feriados
        vagas_totais = 0
        if not feriado:
            for ag in agendas_por_dia.get(dia.weekday(), []):
                vagas_totais += len(
                    slots_na_faixa(
                        ag.hora_inicio, ag.hora_fim, ag.duracao_minutos, ag.vagas_por_dia
                    )
                )
        out.append(
            DisponibilidadeDiaOut(
                data=dia.isoformat(),
                dia_semana=dia.weekday(),
                vagas_totais=vagas_totais,
                vagas_ocupadas=ocupadas_por_dia.get(dia, 0),
                feriado=feriado,
                bloqueado=feriado,
            )
        )
        dia += timedelta(days=1)
    return out


@router.get("/agendamentos-profissionais", response_model=list[AgendamentoProfissionalOut])
def listar_agendamentos_profissionais(
    data_de: date | None = None,
    data_ate: date | None = None,
    medico_id: int | None = None,
    unidade_saude_id: int | None = None,
    status: str | None = None,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    medico_id_eff = _resolver_medico_id_escopo(ator, medico_id, exigir=False)
    stmt = select(AgendamentoProfissional).order_by(
        AgendamentoProfissional.data, AgendamentoProfissional.hora
    )
    if data_de:
        stmt = stmt.where(AgendamentoProfissional.data >= data_de)
    if data_ate:
        stmt = stmt.where(AgendamentoProfissional.data <= data_ate)
    if medico_id_eff:
        stmt = stmt.where(AgendamentoProfissional.medico_id == medico_id_eff)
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
    medico_id_eff = _resolver_medico_id_escopo(ator, dados.medico_id, exigir=True)
    med = db.get(Medico, medico_id_eff)
    if not med:
        raise HTTPException(404, "Profissional não encontrado.")
    # Serializa marcações concorrentes do mesmo profissional quando não há
    # agenda explícita para servir de lock.
    if not dados.agenda_id:
        db.exec(
            select(Medico).where(Medico.id == medico_id_eff).with_for_update()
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
    if dados.agenda_id and not agenda:
        raise HTTPException(404, "Agenda não encontrada.")
    if agenda and agenda.medico_id != medico_id_eff:
        raise HTTPException(403, "Acesso negado: a agenda selecionada pertence a outro profissional.")

    unidade_id_eff = (
        dados.unidade_saude_id
        or (agenda.unidade_saude_id if agenda else None)
        or resolver_unidade_padrao_medico(db, ator, med)
    )
    if not unidade_id_eff:
        raise HTTPException(422, "Unidade de saúde é obrigatória.")
    if not db.get(UnidadeSaude, unidade_id_eff):
        raise HTTPException(404, "Unidade de saúde não encontrada.")

    proc: SigtapProcedimento | None = None
    proc_id = dados.procedimento_id or (agenda.procedimento_id if agenda else None)
    if proc_id:
        proc = db.get(SigtapProcedimento, proc_id)
    elif dados.procedimento_codigo:
        prefixos = variantes_codigo_sigtap(dados.procedimento_codigo)
        if prefixos:
            proc = db.exec(
                select(SigtapProcedimento).where(
                    or_(*(SigtapProcedimento.codigo.like(f"{p}%") for p in prefixos))
                )
            ).first()
    if not proc and not proc_id and not dados.procedimento_codigo:
        raise HTTPException(400, "Selecione o procedimento SIGTAP da consulta.")
    if not proc:
        raise HTTPException(404, "Procedimento SIGTAP não encontrado.")

    cbo_cadastro = normalizar_cbo(getattr(med, "cbo_codigo", ""))
    cbo_informado = normalizar_cbo(dados.cbo_codigo)
    if _medico_id_vinculado(ator) is not None and cbo_cadastro and cbo_informado and cbo_informado != cbo_cadastro:
        raise HTTPException(
            422,
            f"O CBO informado ({cbo_informado}) diverge do CBO cadastrado ({cbo_cadastro}) para o profissional autenticado.",
        )
    cbo_eff = cbo_informado or cbo_cadastro
    validar_compatibilidade_cbo_procedimento(db, proc, cbo_eff)

    if dados.data < date.today():
        raise HTTPException(400, "Não é permitido agendar em data passada.")
    if datas_feriado(db, dados.data, dados.data):
        raise HTTPException(
            400, "Data bloqueada por feriado global. Escolha outra data para o agendamento."
        )
    if agenda and agenda.dia_semana != dados.data.weekday():
        raise HTTPException(400, "A data não corresponde ao dia da agenda selecionada.")
    if agenda and not (agenda.hora_inicio <= dados.hora < agenda.hora_fim):
        raise HTTPException(400, "Horário fora da faixa configurada na agenda.")
    dup = db.exec(
        select(AgendamentoProfissional).where(
            AgendamentoProfissional.medico_id == medico_id_eff,
            AgendamentoProfissional.data == dados.data,
            AgendamentoProfissional.hora == dados.hora,
            AgendamentoProfissional.status != "cancelado",
        )
    ).first()
    if dup:
        raise HTTPException(400, "Horário já ocupado na agenda deste profissional.")
    obj = AgendamentoProfissional(
        **dados.model_dump(
            exclude={"medico_id", "unidade_saude_id", "procedimento_id", "procedimento_codigo", "cbo_codigo"}
        ),
        medico_id=medico_id_eff,
        unidade_saude_id=unidade_id_eff,
        procedimento_id=proc.id,
        procedimento_codigo=proc.codigo,
        cbo_codigo=cbo_eff,
        criado_por=getattr(ator, "nome", "") or ator.username,
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _agendamento_out(obj, db)


def _recepcionar_agendamento_atomico(
    db: Session,
    obj: AgendamentoProfissional,
    ator: User,
    *,
    procedimento_id: int | None = None,
    procedimento_codigo: str | None = None,
    cid10: str | None = None,
    quantidade: int = 1,
    servico_codigo: str | None = None,
    classificacao_codigo: str | None = None,
    cbo_codigo: str | None = None,
    status_final: str = "recepcionado",
) -> tuple[AgendamentoProfissional, bool]:
    """Processa recepção/atendimento e gera o registro BPA sem commitar a transação."""
    if obj.producao_id:
        return obj, True
    if obj.status != "agendado":
        raise HTTPException(
            400,
            f"Agendamento #{obj.id} com status '{obj.status}' não pode ser recepcionado.",
        )

    pac = db.get(Paciente, obj.paciente_id)
    med = db.get(Medico, obj.medico_id)
    if not pac or not med:
        raise HTTPException(404, "Paciente ou profissional não encontrado.")

    proc: SigtapProcedimento | None = None
    if procedimento_id:
        proc = db.get(SigtapProcedimento, procedimento_id)
    elif procedimento_codigo:
        prefixos = variantes_codigo_sigtap(procedimento_codigo)
        if prefixos:
            proc = db.exec(
                select(SigtapProcedimento).where(
                    or_(*(SigtapProcedimento.codigo.like(f"{p}%") for p in prefixos))
                )
            ).first()
    else:
        proc = db.get(SigtapProcedimento, obj.procedimento_id)

    if not proc:
        raise HTTPException(404, "Procedimento SIGTAP não encontrado.")

    cbo_eff = normalizar_cbo(cbo_codigo) or normalizar_cbo(obj.cbo_codigo) or normalizar_cbo(getattr(med, "cbo_codigo", ""))
    validar_compatibilidade_cbo_procedimento(db, proc, cbo_eff)

    # CPF/CNS: usa o cadastro unificado (PEC/TFD); respeita exigências do SIGTAP.
    cpf_d = "".join(ch for ch in (pac.cpf or "") if ch.isdigit())
    cns_d = "".join(ch for ch in (pac.cns or "") if ch.isdigit())
    sem_cpf = "N"
    if not cpf_d and (getattr(proc, "exige_cpf", False) or getattr(proc, "exige_cns", False)):
        sem_cpf = "S" if cns_d else "N"

    cid_eff = (cid10 if cid10 is not None else obj.cid10) or ""
    srv_eff = (servico_codigo if servico_codigo is not None else obj.servico_codigo) or ""
    cls_eff = (classificacao_codigo if classificacao_codigo is not None else obj.classificacao_codigo) or ""

    payload = ProducaoAmbulatorialCreate(
        unidade_saude_id=obj.unidade_saude_id,
        medico_id=obj.medico_id,
        procedimento_id=proc.id,
        procedimento_codigo=proc.codigo,
        procedimento_nome=proc.descricao,
        cbo_codigo=cbo_eff,
        competencia=obj.data.strftime("%Y%m"),
        data_atendimento=obj.data,
        instrumento_registro=(getattr(proc, "instrumento", "") or "BPA-C").upper(),
        quantidade=quantidade,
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
        cid10=cid_eff,
        servico_codigo=srv_eff,
        classificacao_codigo=cls_eff,
        origem="AGENDA_PROFISSIONAL",
        status="VALIDADO",
    )
    valores = validar_e_preparar_dados_producao(db, payload, usuario_atual=ator)
    producao = ProducaoAmbulatorial(**valores)
    producao.criado_em = datetime.utcnow()
    db.add(producao)
    db.flush()

    obj.procedimento_id = proc.id
    obj.procedimento_codigo = proc.codigo
    obj.cbo_codigo = cbo_eff
    if cid_eff:
        obj.cid10 = cid_eff
    obj.status = status_final
    obj.recepcionado_em = datetime.utcnow()
    obj.recepcionado_por = getattr(ator, "nome", "") or ator.username
    obj.producao_id = producao.id
    db.add(obj)
    return obj, False


@router.patch("/agendamentos-profissionais/{aid}/status", response_model=AgendamentoProfissionalOut)
def alterar_status_agendamento_profissional(
    aid: int,
    dados: AgendamentoStatusIn,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    obj = db.exec(
        select(AgendamentoProfissional)
        .where(AgendamentoProfissional.id == aid)
        .with_for_update()
    ).first()
    if not obj:
        raise HTTPException(404, "Agendamento não encontrado.")
    _resolver_medico_id_escopo(ator, obj.medico_id, exigir=True)

    if dados.status in ("recepcionado", "atendido"):
        if obj.producao_id:
            if obj.status != dados.status:
                obj.status = dados.status
                db.add(obj)
                db.commit()
                db.refresh(obj)
            return _agendamento_out(obj, db)
        obj, _ = _recepcionar_agendamento_atomico(
            db, obj, ator, status_final=dados.status
        )
        if dados.motivo:
            obj.observacoes = (obj.observacoes + " | " + dados.motivo.strip()).strip(" |")
            db.add(obj)
        db.commit()
        db.refresh(obj)
        return _agendamento_out(obj, db)

    if obj.producao_id and dados.status != "agendado":
        raise HTTPException(
            400,
            "Atendimento já faturado; estorne o lançamento na produção antes de alterar o status.",
        )
    obj.status = dados.status
    if dados.motivo:
        obj.observacoes = (obj.observacoes + " | " + dados.motivo.strip()).strip(" |")
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _agendamento_out(obj, db)


@router.post(
    "/agendamentos-profissionais/{aid}/cancelar",
    response_model=CancelamentoAgendamentoOut,
)
def cancelar_agendamento_profissional(
    aid: int,
    dados: AgendamentoCancelarIn,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Cancela o agendamento com justificativa e estorna a produção pendente.

    A produção só é removida quando ainda está ``VALIDADO`` (não exportada).
    Registros já exportados/fechados exigem estorno manual no faturamento.
    """
    obj = db.exec(
        select(AgendamentoProfissional)
        .where(AgendamentoProfissional.id == aid)
        .with_for_update()
    ).first()
    if not obj:
        raise HTTPException(404, "Agendamento não encontrado.")
    _resolver_medico_id_escopo(ator, obj.medico_id, exigir=True)

    if obj.status == "cancelado":
        return CancelamentoAgendamentoOut(
            ok=True,
            agendamento=_agendamento_out(obj, db),
            producao_estornada=False,
        )

    producao_estornada = False
    if obj.producao_id:
        producao = db.get(ProducaoAmbulatorial, obj.producao_id)
        if producao is not None:
            if producao.status != "VALIDADO":
                raise HTTPException(
                    400,
                    (
                        "A produção vinculada já foi exportada/fechada "
                        f"(status '{producao.status}') e deve ser estornada manualmente "
                        "no faturamento antes de cancelar o agendamento."
                    ),
                )
            db.delete(producao)
            producao_estornada = True
        obj.producao_id = None

    motivo = (dados.motivo or "").strip()
    observacoes = (obj.observacoes or "").strip()
    novo = f"{observacoes} | Cancelamento: {motivo}" if observacoes else f"Cancelamento: {motivo}"
    obj.observacoes = novo[:500]
    obj.status = "cancelado"
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return CancelamentoAgendamentoOut(
        ok=True,
        agendamento=_agendamento_out(obj, db),
        producao_estornada=producao_estornada,
    )


@router.post("/agendamentos-profissionais/recepcionar-lote", response_model=dict[str, Any])
def recepcionar_agendamentos_em_lote(
    dados: RecepcionarLoteIn,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Recepciona múltiplos agendamentos em transação atômica com lock e gera produção BPA sem duplicidade."""
    ids_unicos = list(dict.fromkeys(dados.agendamento_ids))
    agendamentos = list(
        db.exec(
            select(AgendamentoProfissional)
            .where(AgendamentoProfissional.id.in_(ids_unicos))
            .with_for_update()
        ).all()
    )
    por_id = {a.id: a for a in agendamentos}
    faltantes = [aid for aid in ids_unicos if aid not in por_id]
    if faltantes:
        raise HTTPException(404, f"Agendamento(s) não encontrado(s): {faltantes}.")

    for aid in ids_unicos:
        _resolver_medico_id_escopo(ator, por_id[aid].medico_id, exigir=True)

    cid_lote = dados.cid10 if dados.cid10 is not None else dados.cid_codigo
    recepcionados = 0
    ja_faturados = 0
    producao_ids: list[int] = []

    for aid in ids_unicos:
        obj, ja_fat = _recepcionar_agendamento_atomico(
            db,
            por_id[aid],
            ator,
            procedimento_id=dados.procedimento_id,
            procedimento_codigo=dados.procedimento_codigo,
            cid10=cid_lote,
            quantidade=dados.quantidade,
            servico_codigo=dados.servico_codigo,
            classificacao_codigo=dados.classificacao_codigo,
            cbo_codigo=dados.cbo_codigo,
            status_final=dados.status_final,
        )
        if ja_fat:
            ja_faturados += 1
        else:
            recepcionados += 1
        if obj.producao_id:
            producao_ids.append(obj.producao_id)

    db.commit()
    out_agendamentos = []
    for aid in ids_unicos:
        db.refresh(por_id[aid])
        out_agendamentos.append(_agendamento_out(por_id[aid], db).model_dump())

    return {
        "ok": True,
        "total_processados": len(ids_unicos),
        "total_recepcionados": recepcionados,
        "ja_faturados": ja_faturados,
        "producao_ids": producao_ids,
        "agendamentos": out_agendamentos,
    }


@router.post("/agendamentos-profissionais/{aid}/recepcionar", response_model=dict[str, Any])
def recepcionar_agendamento_profissional(
    aid: int,
    dados: RecepcionarAgendamentoIn | None = None,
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
    _resolver_medico_id_escopo(ator, obj.medico_id, exigir=True)

    cid_inf = (dados.cid10 if dados.cid10 is not None else dados.cid_codigo) if dados else None
    obj, ja_fat = _recepcionar_agendamento_atomico(
        db,
        obj,
        ator,
        procedimento_id=dados.procedimento_id if dados else None,
        procedimento_codigo=dados.procedimento_codigo if dados else None,
        cid10=cid_inf,
        quantidade=dados.quantidade if dados else 1,
        servico_codigo=dados.servico_codigo if dados else None,
        classificacao_codigo=dados.classificacao_codigo if dados else None,
        cbo_codigo=dados.cbo_codigo if dados else None,
        status_final=dados.status_final if dados else "recepcionado",
    )
    if not ja_fat:
        db.commit()
        db.refresh(obj)

    return {
        "ok": True,
        "ja_faturado": ja_fat,
        "agendamento": _agendamento_out(obj, db).model_dump(),
        "producao_id": obj.producao_id,
    }
