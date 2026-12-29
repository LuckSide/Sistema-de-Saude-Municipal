import hashlib
import json
import logging
import threading
import time
import weakref
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import event as sa_event
from sqlmodel import Session, and_, col, func, select, or_

from app.core.datas import agora_local_naive, hoje_local
from app.core.deps import get_current_user_senha_ok as get_current_user, get_db, get_user_from_header_or_query
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    FilaPsf,
    ItemSolic,
    LabAlertaLimite,
    LabConferenciaAutomatica,
    LabFeriadoBloqueio,
    LabInconsistenciaJustificativa,
    Laboratorio,
    LabPedidoAjuste,
    LabResultadoArquivo,
    LabTipoMarcacaoDireta,
    LabTipoMarcacaoLaboratorio,
    LabTipoMarcacaoLimite,
    SolicitacaoMestre,
    VagaLab,
)
from app.models.cadastros_saude import Medico
from app.models.integracoes import IntegrationSettings
from app.models.tfd import Paciente, PacienteHistorico
from app.models.user import User
from app.services.busca import ilike_sem_acento, normalizar_busca
from app.services.geradores import gerar_prontuario_aleatorio
from app.services.tfd import coluna_sem_acento, remover_acentos
from app.core.pagination import Pagina, paginar
from app.schemas.lab_fase6 import (
    AnaliseFilaPsfInelegiveisOut,
    AuditoriaIn,
    BaixaFilaPsfInelegiveisIn,
    BpaResumoOut,
    ComprovanteExameOut,
    FilaPsfAgendarLoteIn,
    FilaPsfIn,
    FilaPsfInelegivelItem,
    FilaPsfOut,
    FilaPsfStatusIn,
    FilaPsfUpdateIn,
    FeriadosNacionaisIn,
    FeriadosNacionaisOut,
    LabAuditoriaAlterarExamesIn,
    LabAuditoriaAlterarPacienteIn,
    LabAuditoriaExameOut,
    LabAuditoriaItemOut,
    LabCalendarioFilaOut,
    LabConferenciaResultadoOut,
    LabDecisaoSecretariaIn,
    LabExameItemMatch,
    LabFeriadoBloqueioIn,
    LabFeriadoBloqueioOut,
    LabJustificativaIn,
    LabRelIn,
    LabRelItemOut,
    LabRelOut,
    LaboratorioIn,
    LaboratorioOut,
    LabOrcamentoFilaIn,
    LabOrcamentoFilaOut,
    LabTipoMarcacaoContextoOut,
    LabTipoMarcacaoDiretaIn,
    LabTipoMarcacaoDiretaOut,
    LabTipoMarcacaoLaboratorioIn,
    LabTipoMarcacaoLaboratorioOut,
    LabTipoMarcacaoLimiteIn,
    LabTipoMarcacaoLimiteOut,
    LabTipoMarcacaoPainelOut,
    PedidoAjusteIn,
    PedidoAjusteOut,
    PedidoDuplicadoLabOut,
    RespostaAjusteIn,
    SolicMestreIn,
    SolicMestreOut,
    SolicMestreStatusIn,
    SolicMestreEditarIn,
    SolicItemRemoverIn,
    SolicMestreTransferirIn,
    VagaIn,
    VagaLoteMesIn,
    VagaLoteMesMultiIn,
    VagaLoteMesMultiOut,
    VagaLoteMesOut,
    VagaOut,
    LabVagaFilaLiberarIn,
    LabVagaFilaLiberarOut,
    VerificarDuplicidadeLabOut,
)
from app.services.pdf_laudo_matcher import (
    PdfUniaoError,
    contar_paginas_pdf,
    executar_conferencia_completa,
    unificar_pdfs_laudo,
)
from app.services.laudo_storage import (
    buscar_laudo_duplicado,
    salvar_arquivo_laudo,
    obter_caminho_arquivo_laudo,
    obter_arquivo_laudo_disponivel,
    vincular_laudo_prontuario,
)
from app.services.lab_fase6 import (
    agendar_lote_fila,
    alterar_exames_auditoria_laudo,
    alterar_paciente_auditoria_laudo,
    anexar_observacao_laboratorio,
    analisar_pedido_ajuste,
    auditar_mestre,
    consolidar_bpa_laboratorial,
    criar_solicitacao_mestre,
    editar_pedido_exames,
    enriquecer_mestre,
    enriquecer_mestre_lote,
    extrair_motivo_cancelamento,
    limpar_observacoes_fila,
    gerar_codigo_fila_psf_unico,
    gerar_comprovante_agendamento,
    gerar_comprovante_fila_psf,
    parse_payload_ajuste,
    pedir_ajuste_laboratorio,
    recepcionar_coleta,
    remover_item_solicitacao,
    snapshot_itens_pedido,
    vaga_encerrada,
    aplicar_cotas_diretas,
    cotas_diretas_por_tipo,
    liberar_vaga,
    ocupar_vaga,
)
from app.services.lab_vagas_fila_service import (
    calendario_fila,
    liberar_vagas_fila,
    normalizar_dias_funcionamento as _normalizar_dias_funcionamento,
    remover_vagas_fila,
)
from app.services import rel_catalogo
from app.services.validacoes import so_digitos, valida_cnes, valida_cns

router = APIRouter()

_log = logging.getLogger(__name__)

from app.services.permissoes import (
    STATUS_NAO_CANCELAVEIS,
    need_any_perm,
    need_perm,
    pode_cancelar_pedido,
    tem_acao,
    tem_tela,
)


# ---------- Laboratórios (leitura p/ agenda) ----------
def _enriquecer_labs_out(db: Session, labs: list[Laboratorio]) -> list[LaboratorioOut]:
    from app.models.user import User

    ids = [l.id for l in labs if l.id is not None]
    users_por_lab: dict[int, User] = {}
    if ids:
        usuarios = db.exec(
            select(User).where(col(User.laboratorio_id).in_(ids)).order_by(User.id)
        ).all()
        for u in usuarios:
            if u.laboratorio_id and u.laboratorio_id not in users_por_lab:
                users_por_lab[u.laboratorio_id] = u

    out: list[LaboratorioOut] = []
    for l in labs:
        item = LaboratorioOut.model_validate(l, from_attributes=True)
        u = users_por_lab.get(l.id) if l.id is not None else None
        if u:
            item.usuario_acesso = u.username
            item.usuario_ativo = bool(u.is_active)
        out.append(item)
    return out


@router.get("/exames/laboratorios", response_model=list[LaboratorioOut])
def listar_labs(
    somente_ativos: bool = True,
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """Seletores de agendamento: por padrão só laboratórios ativos.

    Desativados (soft delete) somem dos dropdowns mas preservam o
    histórico de exames/vagas já marcados. Passe somente_ativos=false
    na tela de Configurações para gerenciar todos.
    """
    base = select(Laboratorio).order_by(Laboratorio.nome)
    if somente_ativos:
        base = select(Laboratorio).where(Laboratorio.ativo == True).order_by(Laboratorio.nome)  # noqa: E712
    return _enriquecer_labs_out(db, list(db.exec(base).all()))

@router.post("/exames/laboratorios", response_model=LaboratorioOut, status_code=201)
def criar_lab(
    data: LaboratorioIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_vagas", "cfg_laboratorios", acoes=("criar",))),
):
    from app.core.security import hash_password
    from app.models.user import User
    from app.services.users import gerar_temporaria

    nome = data.nome.strip()
    if db.exec(select(Laboratorio).where(Laboratorio.nome == nome)).first():
        raise HTTPException(400, "Laboratório já existe")
    obj = Laboratorio(
        nome=nome,
        ativo=data.ativo,
        responsavel_tecnico=(data.responsavel_tecnico or "").strip(),
        horario_funcionamento=(data.horario_funcionamento or "").strip(),
        dias_funcionamento_semana=_normalizar_dias_funcionamento(data.dias_funcionamento_semana),
        cnpj=(data.cnpj or "").strip(),
        cnes=(data.cnes or "").strip(),
        telefone=(data.telefone or "").strip(),
        endereco=(data.endereco or "").strip(),
        responsavel_tecnico_cns="".join(filter(str.isdigit, data.responsavel_tecnico_cns or ""))[:15],
        responsavel_tecnico_conselho_tipo=(data.responsavel_tecnico_conselho_tipo or "").strip().upper()[:10],
        responsavel_tecnico_conselho_uf=(data.responsavel_tecnico_conselho_uf or "").strip().upper()[:2],
        responsavel_tecnico_conselho_numero=(data.responsavel_tecnico_conselho_numero or "").strip()[:30],
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)

    usuario_criado = None
    senha_temp = None

    if data.criar_usuario_acesso:
        import re
        import unicodedata
        base_login = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode("ascii").lower()
        base_login = re.sub(r"[^a-z0-9]", "", base_login)[:15] or "lab"
        login_usuario = f"lab_{base_login}"
        sufixo = 1
        while db.exec(select(User).where(User.username == login_usuario)).first():
            login_usuario = f"lab_{base_login}{sufixo}"
            sufixo += 1
        senha_temp = gerar_temporaria()
        novo_user = User(
            username=login_usuario,
            password_hash=hash_password(senha_temp),
            nome=f"Recepção - {nome}",
            area="painel",
            telas="lab_recepcao",
            acoes="{}",
            laboratorio_id=obj.id,
            permite_retroativo=False,
            is_superuser=False,
            is_active=True,
            must_change_password=True,
        )
        db.add(novo_user)
        db.commit()
        usuario_criado = login_usuario

    out = _enriquecer_labs_out(db, [obj])[0]
    out.usuario_criado = usuario_criado
    out.senha_temporaria = senha_temp
    return out


@router.put("/exames/laboratorios/{lid}", response_model=LaboratorioOut)
def atualizar_lab(
    lid: int,
    data: LaboratorioIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_vagas", "cfg_laboratorios", acoes=("editar",))),
):
    lab = db.get(Laboratorio, lid)
    if not lab:
        raise HTTPException(404, "Laboratório não encontrado")
    nome = data.nome.strip()
    dup = db.exec(select(Laboratorio).where(Laboratorio.nome == nome, Laboratorio.id != lid)).first()
    if dup:
        raise HTTPException(400, "Laboratório já existe")

    # Congela snapshot dos pedidos anteriores que ainda não possuíam registro histórico
    pedidos_sem_snap = db.exec(
        select(SolicitacaoMestre).where(
            SolicitacaoMestre.laboratorio_id == lid,
            or_(
                SolicitacaoMestre.laboratorio_nome_snapshot == "",
                SolicitacaoMestre.laboratorio_nome_snapshot == None,  # noqa: E711
            ),
        )
    ).all()
    for m in pedidos_sem_snap:
        m.laboratorio_nome_snapshot = lab.nome
        m.laboratorio_responsavel_snapshot = getattr(lab, "responsavel_tecnico", "") or ""
        m.laboratorio_horario_snapshot = getattr(lab, "horario_funcionamento", "") or ""
        m.laboratorio_cnpj_snapshot = getattr(lab, "cnpj", "") or ""
        m.laboratorio_cnes_snapshot = getattr(lab, "cnes", "") or ""
        m.laboratorio_telefone_snapshot = getattr(lab, "telefone", "") or ""
        m.laboratorio_endereco_snapshot = getattr(lab, "endereco", "") or ""
        db.add(m)

    lab.nome = nome
    lab.ativo = data.ativo
    lab.responsavel_tecnico = (data.responsavel_tecnico or "").strip()
    lab.horario_funcionamento = (data.horario_funcionamento or "").strip()
    if "dias_funcionamento_semana" in getattr(data, "model_fields_set", set()):
        lab.dias_funcionamento_semana = _normalizar_dias_funcionamento(
            data.dias_funcionamento_semana
        )
    lab.cnpj = (data.cnpj or "").strip()
    lab.cnes = (data.cnes or "").strip()
    lab.telefone = (data.telefone or "").strip()
    lab.endereco = (data.endereco or "").strip()
    campos_lab = getattr(data, "model_fields_set", set())
    if "responsavel_tecnico_cns" in campos_lab:
        lab.responsavel_tecnico_cns = "".join(
            filter(str.isdigit, data.responsavel_tecnico_cns or "")
        )[:15]
    if "responsavel_tecnico_conselho_tipo" in campos_lab:
        lab.responsavel_tecnico_conselho_tipo = (
            data.responsavel_tecnico_conselho_tipo or ""
        ).strip().upper()[:10]
    if "responsavel_tecnico_conselho_uf" in campos_lab:
        lab.responsavel_tecnico_conselho_uf = (
            data.responsavel_tecnico_conselho_uf or ""
        ).strip().upper()[:2]
    if "responsavel_tecnico_conselho_numero" in campos_lab:
        lab.responsavel_tecnico_conselho_numero = (
            data.responsavel_tecnico_conselho_numero or ""
        ).strip()[:30]
    db.add(lab)
    db.commit()
    db.refresh(lab)
    return _enriquecer_labs_out(db, [lab])[0]


@router.post("/exames/laboratorios/{lid}/gerar-acesso", response_model=LaboratorioOut)
def gerar_ou_regerar_acesso_lab(
    lid: int,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_vagas", "cfg_laboratorios", acoes=("editar",))),
):
    """Cria usuário de acesso para o laboratório caso não exista, ou gera nova senha provisória."""
    import re
    import unicodedata
    from app.core.security import hash_password
    from app.models.user import User
    from app.services.users import gerar_temporaria

    lab = db.get(Laboratorio, lid)
    if not lab:
        raise HTTPException(404, "Laboratório não encontrado")

    senha_temp = gerar_temporaria()
    usuario_existente = db.exec(
        select(User).where(User.laboratorio_id == lid).order_by(User.id)
    ).first()

    if usuario_existente:
        usuario_existente.password_hash = hash_password(senha_temp)
        usuario_existente.is_active = True
        usuario_existente.must_change_password = True
        if not usuario_existente.telas:
            usuario_existente.telas = "lab_recepcao"
        db.add(usuario_existente)
        db.commit()
        login_usuario = usuario_existente.username
    else:
        base_login = unicodedata.normalize("NFKD", lab.nome).encode("ascii", "ignore").decode("ascii").lower()
        base_login = re.sub(r"[^a-z0-9]", "", base_login)[:15] or "lab"
        login_usuario = f"lab_{base_login}"
        sufixo = 1
        while db.exec(select(User).where(User.username == login_usuario)).first():
            login_usuario = f"lab_{base_login}{sufixo}"
            sufixo += 1
        novo_user = User(
            username=login_usuario,
            password_hash=hash_password(senha_temp),
            nome=f"Recepção - {lab.nome}",
            area="painel",
            telas="lab_recepcao",
            acoes="{}",
            laboratorio_id=lab.id,
            permite_retroativo=False,
            is_superuser=False,
            is_active=True,
            must_change_password=True,
        )
        db.add(novo_user)
        db.commit()

    out = _enriquecer_labs_out(db, [lab])[0]
    out.usuario_criado = login_usuario
    out.senha_temporaria = senha_temp
    return out


@router.delete("/exames/laboratorios/{lid}", status_code=204)
def remover_lab(
    lid: int,
    permanente: bool = False,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_vagas", "cfg_laboratorios", acoes=("excluir",))),
):
    lab = db.get(Laboratorio, lid)
    if not lab:
        raise HTTPException(404, "Laboratório não encontrado")
    
    if not permanente:
        # Remoção lógica para preservar histórico/vagas; não apaga FKs.
        lab.ativo = False
        db.add(lab)
        db.commit()
        return None

    # Exclusão permanente: verifica vínculos clínicos e financeiros impeditivos
    from app.models.lab_fase6 import (
        FilaPsf,
        LabContrato,
        LabContratoPrecoCustomizado,
        LabFechamentoFaturamento,
        LabFeriadoBloqueio,
        LabFPOCompetencia,
        LabFPOItem,
        LabLoteArtefato,
        LabLoteItem,
        LabLoteLiberacao,
        LabPedidoAjuste,
        LabResultadoArquivo,
        SolicitacaoMestre,
        VagaLab,
    )
    from app.models.user import User
    from sqlalchemy import delete, update

    # Verifica se existem exames atrelados
    solics_count = db.exec(select(func.count(SolicitacaoMestre.id)).where(SolicitacaoMestre.laboratorio_id == lid)).one()
    if solics_count > 0:
        raise HTTPException(
            400,
            f"Não é possível excluir permanentemente o laboratório '{lab.nome}' pois existem {solics_count} solicitação(ões) de exame vinculadas a ele. Utilize a opção 'Desativar' para preservar o histórico médico.",
        )

    # Fechamentos financeiros: bloqueia apenas se houver produção/valores.
    # Fechamentos vazios (criados automaticamente ou por tentativa de apuração)
    # não devem impedir a limpeza de um laboratório sem lançamentos.
    fechamentos = list(
        db.exec(
            select(LabFechamentoFaturamento).where(
                LabFechamentoFaturamento.laboratorio_id == lid
            )
        ).all()
    )
    fechamentos_com_producao = [
        f
        for f in fechamentos
        if int(f.qtd_solicitacoes or 0) > 0
        or int(f.qtd_exames or 0) > 0
        or float(f.valor_total_apurado or 0) > 0
        or float(f.valor_total_glosado or 0) > 0
        or float(f.valor_total_aprovado or 0) > 0
    ]
    if fechamentos_com_producao:
        raise HTTPException(
            400,
            f"Não é possível excluir permanentemente o laboratório '{lab.nome}' pois existem "
            f"{len(fechamentos_com_producao)} fechamento(s) de faturamento com produção/valores "
            "vinculados a ele. Utilize a opção 'Desativar' para preservar o histórico financeiro.",
        )

    # Remove vínculos em ordem topológica segura
    db.exec(delete(LabResultadoArquivo).where(LabResultadoArquivo.laboratorio_id == lid))
    db.exec(delete(LabPedidoAjuste).where(LabPedidoAjuste.laboratorio_id == lid))

    lote_ids = [r for r in db.exec(select(LabLoteLiberacao.id).where(LabLoteLiberacao.laboratorio_id == lid)).all() if r is not None]
    if lote_ids:
        db.exec(update(FilaPsf).where(col(FilaPsf.lote_id).in_(lote_ids)).values(lote_id=None))
        db.exec(delete(LabLoteItem).where(col(LabLoteItem.lote_id).in_(lote_ids)))
        db.exec(delete(LabLoteArtefato).where(col(LabLoteArtefato.lote_id).in_(lote_ids)))
    db.exec(delete(LabLoteLiberacao).where(LabLoteLiberacao.laboratorio_id == lid))

    fpo_ids = [r for r in db.exec(select(LabFPOCompetencia.id).where(LabFPOCompetencia.laboratorio_id == lid)).all() if r is not None]
    if fpo_ids:
        db.exec(delete(LabFPOItem).where(col(LabFPOItem.fpo_id).in_(fpo_ids)))
    db.exec(delete(LabFPOCompetencia).where(LabFPOCompetencia.laboratorio_id == lid))

    # Fechamentos vazios podem ser removidos; os com produção já bloquearam acima.
    db.exec(
        delete(LabFechamentoFaturamento).where(
            LabFechamentoFaturamento.laboratorio_id == lid
        )
    )

    contrato_ids = [r for r in db.exec(select(LabContrato.id).where(LabContrato.laboratorio_id == lid)).all() if r is not None]
    if contrato_ids:
        db.exec(delete(LabContratoPrecoCustomizado).where(col(LabContratoPrecoCustomizado.contrato_id).in_(contrato_ids)))
    db.exec(delete(LabContrato).where(LabContrato.laboratorio_id == lid))

    db.exec(delete(LabFeriadoBloqueio).where(LabFeriadoBloqueio.laboratorio_id == lid))
    db.exec(delete(VagaLab).where(VagaLab.laboratorio_id == lid))
    # Configurações de marcação direta vinculadas ao prestador.
    db.exec(delete(LabAlertaLimite).where(LabAlertaLimite.laboratorio_id == lid))
    db.exec(delete(LabTipoMarcacaoLimite).where(LabTipoMarcacaoLimite.laboratorio_id == lid))
    db.exec(delete(LabTipoMarcacaoLaboratorio).where(LabTipoMarcacaoLaboratorio.laboratorio_id == lid))

    # Desvincula usuários associados
    users = db.exec(select(User).where(User.laboratorio_id == lid)).all()
    for u in users:
        u.laboratorio_id = None
        db.add(u)

    # Remove o laboratório fisicamente
    db.delete(lab)
    db.commit()
    return None


# ---------- Tipos de marcação direta / verbas mensais ----------
def _competencia_padrao(competencia: str | None) -> str:
    if competencia:
        return competencia
    return hoje_local().strftime("%Y-%m")


def _tipo_out(db: Session, tipo: LabTipoMarcacaoDireta, competencia: str) -> LabTipoMarcacaoDiretaOut:
    from app.services.marcacao_direta_service import _serializar_tipo

    return LabTipoMarcacaoDiretaOut(**_serializar_tipo(db, tipo, competencia))


@router.get(
    "/exames/tipos-marcacao-direta/contexto",
    response_model=LabTipoMarcacaoContextoOut,
)
def contexto_tipos_marcacao_direta(
    competencia: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    db: Session = Depends(get_db),
    user=Depends(
        need_any_perm("lab_marcacao", "lab_agenda", "lab_fila", "lab_vagas", "lab_orcamento")
    ),
):
    """Tipos permitidos para o usuário, com teto/consumo da competência."""
    from app.services.marcacao_direta_service import contexto_usuario

    comp = _competencia_padrao(competencia)
    return LabTipoMarcacaoContextoOut(**contexto_usuario(db, user, comp))


@router.get(
    "/exames/tipos-marcacao-direta/painel",
    response_model=LabTipoMarcacaoPainelOut,
)
def painel_tipos_marcacao_direta(
    competencia: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios")),
):
    from app.services.marcacao_direta_service import listar_tipos_painel

    return LabTipoMarcacaoPainelOut(
        **listar_tipos_painel(db, _competencia_padrao(competencia))
    )


@router.get("/exames/tipos-marcacao-direta/competencias")
def competencias_tipos_marcacao_direta(
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios")),
):
    """Competências disponíveis para o seletor (com movimento ou configuração)."""
    from app.services.marcacao_direta_service import competencias_disponiveis

    return {
        "competencia_atual": hoje_local().strftime("%Y-%m"),
        "competencias": competencias_disponiveis(db),
    }


@router.post("/exames/tipos-marcacao-direta/reprocessar")
def reprocessar_tipos_marcacao_direta(
    competencia: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    tipo_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    user=Depends(
        need_any_perm("lab_orcamento", "cfg_laboratorios", acoes=("editar",))
    ),
):
    """Reprecifica pedidos importados e atribui o tipo pela unidade (retroativo).

    Idempotente: só altera pedidos sem tipo e itens com valor zerado.
    """
    from app.services.marcacao_direta_service import reprocessar_pedidos_importados

    return reprocessar_pedidos_importados(
        db,
        competencia=competencia,
        tipo_id=tipo_id,
        usuario_nome=getattr(user, "nome", "") or getattr(user, "username", "") or "",
    )


@router.post(
    "/exames/tipos-marcacao-direta",
    response_model=LabTipoMarcacaoDiretaOut,
    status_code=201,
)
def criar_tipo_marcacao_direta(
    data: LabTipoMarcacaoDiretaIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "cfg_laboratorios", acoes=("criar",))),
):
    from app.services.marcacao_direta_service import criar_tipo

    tipo = criar_tipo(db, data)
    return _tipo_out(db, tipo, hoje_local().strftime("%Y-%m"))


@router.put(
    "/exames/tipos-marcacao-direta/{tipo_id}",
    response_model=LabTipoMarcacaoDiretaOut,
)
def atualizar_tipo_marcacao_direta(
    tipo_id: int,
    data: LabTipoMarcacaoDiretaIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "cfg_laboratorios", acoes=("editar",))),
):
    from app.services.marcacao_direta_service import atualizar_tipo

    tipo = atualizar_tipo(db, tipo_id, data)
    return _tipo_out(db, tipo, hoje_local().strftime("%Y-%m"))


@router.delete("/exames/tipos-marcacao-direta/{tipo_id}", status_code=204)
def desativar_tipo_marcacao_direta(
    tipo_id: int,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "cfg_laboratorios", acoes=("excluir",))),
):
    """Desativação lógica: preserva histórico e desativa o TipoFila espelho."""
    from app.services.marcacao_direta_service import excluir_tipo

    excluir_tipo(db, tipo_id)
    return None


@router.put(
    "/exames/tipos-marcacao-direta/{tipo_id}/laboratorios",
    response_model=list[LabTipoMarcacaoLaboratorioOut],
)
def definir_laboratorios_tipo_marcacao(
    tipo_id: int,
    itens: list[LabTipoMarcacaoLaboratorioIn],
    db: Session = Depends(get_db),
    user=Depends(
        need_any_perm("lab_orcamento", "cfg_laboratorios", acoes=("editar",))
    ),
):
    """Substitui a matriz de laboratórios permitidos e tetos padrão por prestador."""
    from app.services.marcacao_direta_service import atualizar_matriz_laboratorios

    usuario_nome = getattr(user, "nome", "") or getattr(user, "username", "") or ""
    configs = atualizar_matriz_laboratorios(
        db,
        tipo_id,
        [item.model_dump() for item in itens],
        usuario_nome=usuario_nome,
    )
    nomes = {
        int(l.id): l.nome
        for l in db.exec(select(Laboratorio)).all()
    }
    return [
        LabTipoMarcacaoLaboratorioOut(
            id=int(c.id),
            laboratorio_id=int(c.laboratorio_id),
            laboratorio_nome=nomes.get(int(c.laboratorio_id), ""),
            permitido=bool(c.permitido),
            limite_mensal_padrao=c.limite_mensal_padrao,
        )
        for c in configs
    ]


@router.put(
    "/exames/tipos-marcacao-direta/{tipo_id}/limites",
    response_model=LabTipoMarcacaoLimiteOut,
)
def definir_limite_tipo_marcacao(
    tipo_id: int,
    data: LabTipoMarcacaoLimiteIn,
    db: Session = Depends(get_db),
    user=Depends(
        need_any_perm("lab_orcamento", "cfg_laboratorios", acoes=("editar",))
    ),
):
    """Define o teto específico da competência (tipo ou tipo+prestador)."""
    from app.services.marcacao_direta_service import definir_limite_competencia

    ajuste = definir_limite_competencia(
        db,
        tipo_id,
        data.competencia,
        data.limite_mensal,
        laboratorio_id=data.laboratorio_id,
        usuario_nome=getattr(user, "nome", "") or getattr(user, "username", "") or "",
    )
    if ajuste is None:
        raise HTTPException(400, "Não foi possível gravar o ajuste de limite.")
    return LabTipoMarcacaoLimiteOut(
        id=int(ajuste.id),
        competencia=ajuste.competencia,
        laboratorio_id=ajuste.laboratorio_id,
        limite_mensal=ajuste.limite_mensal,
        atualizado_por=ajuste.atualizado_por,
        updated_at=ajuste.updated_at,
    )


@router.delete(
    "/exames/tipos-marcacao-direta/{tipo_id}/limites",
    status_code=204,
)
def remover_limite_tipo_marcacao(
    tipo_id: int,
    competencia: str = Query(pattern=r"^\d{4}-\d{2}$"),
    laboratorio_id: int | None = None,
    db: Session = Depends(get_db),
    user=Depends(
        need_any_perm("lab_orcamento", "cfg_laboratorios", acoes=("editar",))
    ),
):
    """Remove o ajuste do mês e volta a aplicar o limite padrão recorrente."""
    from app.services.marcacao_direta_service import definir_limite_competencia

    definir_limite_competencia(
        db,
        tipo_id,
        competencia,
        None,
        laboratorio_id=laboratorio_id,
        usuario_nome=getattr(user, "nome", "") or getattr(user, "username", "") or "",
    )
    return None


# ---------- Vagas grade mensal p/ agenda ----------
def _info_feriado_dia(lista_f: list[LabFeriadoBloqueio]) -> dict:
    """Metadados de feriado/bloqueio devolvidos em cada dia da grade."""
    if not lista_f:
        return {
            "feriado": False,
            "feriado_bloqueante": False,
            "feriado_descricao": "",
            "motivo_bloqueio": "",
            "feriado_id": None,
        }
    bloqueantes = [f for f in lista_f if f.bloquear_agendamento]
    descricoes = [(f.descricao or "Feriado/Bloqueio") for f in lista_f]
    ref = (bloqueantes or lista_f)[0]
    return {
        "feriado": True,
        "feriado_bloqueante": bool(bloqueantes),
        "feriado_descricao": "; ".join(descricoes),
        "motivo_bloqueio": (
            "; ".join(f.descricao or "Feriado/Bloqueio" for f in bloqueantes)
            if bloqueantes
            else ""
        ),
        "feriado_id": ref.id,
    }


@router.get("/vagas/grade")
def grade_vagas(
    month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    laboratorio_id: int | None = None,
    laboratorio: str | None = None,
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    from calendar import monthrange

    if laboratorio and not laboratorio_id:
        lab_obj = db.exec(select(Laboratorio).where(Laboratorio.nome == laboratorio)).first()
        if lab_obj:
            laboratorio_id = lab_obj.id
    y, m = map(int, month.split("-"))
    _, ndays = monthrange(y, m)
    de = date(y, m, 1)
    ate = date(y, m, ndays)
    hoje = hoje_local()
    filtros = [VagaLab.data >= de, VagaLab.data <= ate]
    if laboratorio_id:
        filtros.append(VagaLab.laboratorio_id == laboratorio_id)
    vagas = db.exec(select(VagaLab).where(*filtros)).all()
    labs = {l.id: l.nome for l in db.exec(select(Laboratorio)).all()}

    # Agrupamento de solicitações agendadas reais no mês (SolicitacaoMestre)
    solic_filtros = [
        SolicitacaoMestre.data_agendada >= de,
        SolicitacaoMestre.data_agendada <= ate,
        SolicitacaoMestre.status.in_(["agendado", "coletado", "realizado", "recepcionado"]),
    ]
    if laboratorio_id:
        solic_filtros.append(SolicitacaoMestre.laboratorio_id == laboratorio_id)

    from sqlmodel import func as sm_func
    solic_reais = db.exec(
        select(
            SolicitacaoMestre.data_agendada,
            SolicitacaoMestre.laboratorio_id,
            sm_func.count(SolicitacaoMestre.id),
        )
        .where(*solic_filtros)
        .group_by(SolicitacaoMestre.data_agendada, SolicitacaoMestre.laboratorio_id)
    ).all()

    agend_map: dict[tuple[str, int], int] = {}
    for dt_ag, lid, cnt in solic_reais:
        if dt_ag:
            agend_map[(dt_ag.isoformat(), lid or 0)] = cnt

    # Feriados/bloqueios do mês: aparecem no calendário mesmo sem VagaLab.
    feriados = list(
        db.exec(
            select(LabFeriadoBloqueio).where(
                LabFeriadoBloqueio.data >= de,
                LabFeriadoBloqueio.data <= ate,
            )
        ).all()
    )
    feriados_por_dia: dict[str, list[LabFeriadoBloqueio]] = {}
    for f in feriados:
        if laboratorio_id and f.laboratorio_id not in (None, laboratorio_id):
            continue
        feriados_por_dia.setdefault(f.data.isoformat(), []).append(f)

    dias_processados = set()
    out = []
    for v in vagas:
        d_str = v.data.isoformat()
        lid = v.laboratorio_id or 0
        chave = (d_str, lid)
        dias_processados.add(chave)
        reais = agend_map.get(chave, 0)
        if not reais and (d_str, 0) in agend_map:
            reais = agend_map.get((d_str, 0), 0)
            dias_processados.add((d_str, 0))
        ocup = max(v.vagas_ocupadas or 0, reais)
        tot = max(v.vagas_totais or 0, ocup)
        encerrada = vaga_encerrada(v, hoje)
        feriado_dia = feriados_por_dia.get(d_str) or []
        out.append({
            "data": d_str,
            "laboratorio_id": v.laboratorio_id,
            "laboratorio_nome": labs.get(v.laboratorio_id, "Laboratório Municipal"),
            "laboratorio": labs.get(v.laboratorio_id, "Laboratório Municipal"),
            "total": tot,
            "ocupadas": ocup,
            "livres": 0 if encerrada else max(0, tot - ocup),
            "vagas_diretas_totais": v.vagas_diretas_totais or 0,
            "vagas_diretas_ocupadas": v.vagas_diretas_ocupadas or 0,
            "vagas_diretas_livres": 0 if encerrada else max(
                0, (v.vagas_diretas_totais or 0) - (v.vagas_diretas_ocupadas or 0)
            ),
            "vagas_fila_totais": v.vagas_fila_totais or 0,
            "vagas_fila_ocupadas": v.vagas_fila_ocupadas or 0,
            "vagas_fila_livres": 0 if encerrada else max(
                0, (v.vagas_fila_totais or 0) - (v.vagas_fila_ocupadas or 0)
            ),
            "tipo_servico": v.tipo_servico or "",
            "tipo_marcacao_direta_id": v.tipo_marcacao_direta_id,
            "tipo_marcacao_nome": _nome_tipo_marcacao(db, v.tipo_marcacao_direta_id),
            "vagas_diretas_por_tipo": _detalhe_cotas_diretas(db, v, encerrada),
            "encerrada": encerrada,
            "passado": encerrada,
            **_info_feriado_dia(feriado_dia),
        })

    # Dias com agendamentos reais em SolicitacaoMestre que não tinham VagaLab prévia aberta
    for (d_str, lid), cnt in agend_map.items():
        if (d_str, lid) not in dias_processados and (d_str, 0) not in dias_processados:
            efetivo_lid = lid if lid in labs else (next(iter(labs.keys())) if labs else 1)
            encerrada = date.fromisoformat(d_str) < hoje
            out.append({
                "data": d_str,
                "laboratorio_id": efetivo_lid,
                "laboratorio_nome": labs.get(efetivo_lid, "Laboratório Municipal"),
                "laboratorio": labs.get(efetivo_lid, "Laboratório Municipal"),
                "total": cnt,
                "ocupadas": cnt,
                "livres": 0,
                "vagas_diretas_totais": 0,
                "vagas_diretas_ocupadas": 0,
                "vagas_diretas_livres": 0,
                "vagas_fila_totais": 0,
                "vagas_fila_ocupadas": 0,
                "vagas_fila_livres": 0,
                "tipo_servico": "",
                "tipo_marcacao_direta_id": None,
                "tipo_marcacao_nome": "",
                "vagas_diretas_por_tipo": [],
                "encerrada": encerrada,
                "passado": encerrada,
                **_info_feriado_dia(feriados_por_dia.get(d_str) or []),
            })
            dias_processados.add((d_str, lid))

    # Garante que feriados sem cota apareçam no calendário com o motivo.
    for d_str, lista_f in feriados_por_dia.items():
        labs_com_saida = {
            row["laboratorio_id"] for row in out if row["data"] == d_str
        }
        precisa_linha = not labs_com_saida
        for f in lista_f:
            if f.laboratorio_id and f.laboratorio_id not in labs_com_saida:
                precisa_linha = True
        if not precisa_linha:
            continue
        lid = laboratorio_id or next(
            (f.laboratorio_id for f in lista_f if f.laboratorio_id),
            (next(iter(labs.keys())) if labs else 1),
        )
        encerrada = date.fromisoformat(d_str) < hoje
        out.append({
            "data": d_str,
            "laboratorio_id": lid,
            "laboratorio_nome": labs.get(lid, "Laboratório Municipal"),
            "laboratorio": labs.get(lid, "Laboratório Municipal"),
            "total": 0,
            "ocupadas": 0,
            "livres": 0,
            "vagas_diretas_totais": 0,
            "vagas_diretas_ocupadas": 0,
            "vagas_diretas_livres": 0,
            "vagas_fila_totais": 0,
            "vagas_fila_ocupadas": 0,
            "vagas_fila_livres": 0,
            "tipo_servico": "",
            "tipo_marcacao_direta_id": None,
            "tipo_marcacao_nome": "",
            "vagas_diretas_por_tipo": [],
            "encerrada": encerrada,
            "passado": encerrada,
            **_info_feriado_dia(lista_f),
        })
        dias_processados.add((d_str, lid))

    out.sort(key=lambda x: x["data"])
    return out


# ---------- Vagas por data, por tipo de fila de exame de sangue ----------
class LabVagaFilaRemoverIn(BaseModel):
    laboratorio_id: int
    tipo_fila_id: int
    datas: list[date] = Field(min_length=1, max_length=62)


@router.get("/vagas/calendario", response_model=LabCalendarioFilaOut)
def calendario_vagas_fila(
    month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    laboratorio_id: int | None = None,
    tipo_fila_id: int | None = None,
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """Calendário diário de vagas da fila de exames por laboratório.

    Reporta todos os dias do mês: fim de semana, feriado/bloqueio (global ou
    do laboratório), funcionamento do laboratório, dia passado, validade e a
    capacidade da fila (cota própria em ``LabVagaFila`` ou fallback legado).
    """
    return LabCalendarioFilaOut(
        **calendario_fila(db, month, laboratorio_id, tipo_fila_id)
    )


@router.post("/vagas/fila/liberar", response_model=LabVagaFilaLiberarOut)
def liberar_vagas_fila_por_data(
    data: LabVagaFilaLiberarIn,
    db: Session = Depends(get_db),
    user=Depends(need_any_perm("lab_agenda", "lab_vagas", acoes=("criar",))),
):
    """Libera/redefine cotas diárias da fila em uma única transação atômica.

    Dias inválidos (fim de semana, feriado/bloqueio, laboratório fechado no dia
    da semana ou data passada) são devolvidos como ``ignorado`` com o motivo,
    sem impedir a gravação dos demais dias válidos do mesmo lote.
    """
    usuario = getattr(user, "nome", "") or getattr(user, "username", "") or ""
    try:
        resultado = liberar_vagas_fila(
            db,
            laboratorio_id=data.laboratorio_id,
            tipo_fila_id=data.tipo_fila_id,
            dias=[item.model_dump() for item in data.dias],
            complementar=data.complementar,
            usuario=usuario,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return LabVagaFilaLiberarOut(**resultado)


@router.post("/vagas/fila/remover")
def remover_vagas_fila_por_data(
    data: LabVagaFilaRemoverIn,
    db: Session = Depends(get_db),
    _=Depends(
        need_any_perm("lab_agenda", "lab_vagas", acoes=("excluir", "editar"))
    ),
):
    """Remove cotas diárias da fila ainda sem ocupação, preservando as ocupadas."""
    try:
        resultado = remover_vagas_fila(
            db, data.laboratorio_id, data.tipo_fila_id, data.datas
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return resultado


def _detalhe_cotas_diretas(
    db: Session,
    obj: VagaLab,
    encerrada: bool = False,
    tipos_cache: dict[int, str] | None = None,
) -> list[dict]:
    """Totais/ocupadas/livres de cada tipo de marcação direta aberto no dia."""
    cotas = cotas_diretas_por_tipo(obj)
    detalhe: list[dict] = []
    for chave in sorted(cotas, key=lambda c: (c == "", int(c) if c else 0)):
        cota = cotas[chave]
        tipo_id = int(chave) if chave else None
        if tipos_cache is not None and tipo_id is not None:
            if tipo_id not in tipos_cache:
                tipos_cache[tipo_id] = _nome_tipo_marcacao(db, tipo_id)
            nome_tipo = tipos_cache[tipo_id]
        else:
            nome_tipo = _nome_tipo_marcacao(db, tipo_id)
        detalhe.append(
            {
                "tipo_marcacao_direta_id": tipo_id,
                "tipo_marcacao_nome": nome_tipo
                or ("Sem tipo específico" if tipo_id is None else f"#{tipo_id}"),
                "vagas_totais": cota["totais"],
                "vagas_ocupadas": cota["ocupadas"],
                "vagas_livres": 0
                if encerrada
                else max(0, cota["totais"] - cota["ocupadas"]),
            }
        )
    return detalhe


def _definir_cota_direta_tipo(
    obj: VagaLab, tipo_marcacao_id: int | None, totais: int
) -> None:
    """Define (sem apagar as demais) a cota direta do tipo no dia.

    Os totais dos outros tipos e a cota de fila já aberta são preservados;
    os campos agregados passam a ser a soma de todas as cotas.
    """
    cotas = cotas_diretas_por_tipo(obj)
    chave = str(int(tipo_marcacao_id)) if tipo_marcacao_id else ""
    ocupadas = cotas.get(chave, {}).get("ocupadas", 0)
    cotas[chave] = {"totais": max(0, int(totais or 0)), "ocupadas": ocupadas}
    aplicar_cotas_diretas(obj, cotas)
    # Mantém o tipo único legado apenas quando há um só tipo com cota aberta.
    tipados = [c for c in cotas if c]
    obj.tipo_marcacao_direta_id = int(tipados[0]) if len(tipados) == 1 else (
        obj.tipo_marcacao_direta_id if not tipados and chave == "" else None
    )


def _aplicar_totais_vaga(obj: VagaLab, data: VagaIn) -> None:
    """Aplica a abertura manual de vagas, exclusiva para agendamento direto.

    A fila de espera não possui cota manual: quando o pedido da fila é
    marcado, o backend cria/abre automaticamente a vaga na mesma transação.
    O quantitativo informado vale somente para o tipo de marcação direta
    escolhido — abrir vagas para um tipo não apaga as cotas dos demais tipos
    já abertas no mesmo dia/laboratório.
    """
    if data.vagas_diretas_totais is not None or data.vagas_fila_totais is not None:
        dr = data.vagas_diretas_totais or 0
    else:
        # Compatibilidade com chamadas antigas: todo o total vira cota direta.
        dr = max(0, int(data.vagas_totais or 0))
    _definir_cota_direta_tipo(obj, data.tipo_marcacao_direta_id, dr)


def _vaga_out_api(
    obj: VagaLab,
    db: Session | None = None,
    tipos_cache: dict[int, str] | None = None,
) -> VagaOut:
    encerrada = vaga_encerrada(obj)
    detalhe = (
        _detalhe_cotas_diretas(db, obj, encerrada, tipos_cache=tipos_cache)
        if db is not None
        else []
    )
    if detalhe:
        diretas_livres = sum(d["vagas_livres"] for d in detalhe)
    else:
        diretas_livres = (
            max(
                0,
                (obj.vagas_diretas_totais or 0) - (obj.vagas_diretas_ocupadas or 0),
            )
            if (obj.vagas_diretas_totais or 0) + (obj.vagas_fila_totais or 0) > 0
            else max(0, (obj.vagas_totais or 0) - (obj.vagas_ocupadas or 0))
        )
    livres = 0 if encerrada else diretas_livres + max(
        0,
        (obj.vagas_fila_totais or 0) - (obj.vagas_fila_ocupadas or 0),
    )
    tipo_nome = ""
    if detalhe:
        nomes = [
            d["tipo_marcacao_nome"]
            for d in detalhe
            if d["tipo_marcacao_direta_id"] is not None and d["tipo_marcacao_nome"]
        ]
        tipo_nome = nomes[0] if len(nomes) == 1 else ", ".join(nomes)
    return VagaOut(
        id=obj.id,
        laboratorio_id=obj.laboratorio_id,
        data=obj.data,
        vagas_totais=obj.vagas_totais,
        tipo_servico=obj.tipo_servico,
        tipo_marcacao_direta_id=obj.tipo_marcacao_direta_id,
        vagas_diretas_totais=obj.vagas_diretas_totais,
        vagas_fila_totais=obj.vagas_fila_totais,
        vagas_ocupadas=obj.vagas_ocupadas,
        vagas_diretas_ocupadas=obj.vagas_diretas_ocupadas,
        vagas_fila_ocupadas=obj.vagas_fila_ocupadas,
        vagas_livres=livres,
        encerrada=encerrada,
        laboratorio_nome="",
        tipo_marcacao_nome=tipo_nome,
        vagas_diretas_por_tipo=[
            {
                "tipo_marcacao_direta_id": d["tipo_marcacao_direta_id"],
                "tipo_marcacao_nome": d["tipo_marcacao_nome"],
                "vagas_totais": d["vagas_totais"],
                "vagas_ocupadas": d["vagas_ocupadas"],
                "vagas_livres": d["vagas_livres"],
            }
            for d in detalhe
        ],
    )


def _nome_tipo_marcacao(db: Session, tipo_id: int | None) -> str:
    if not tipo_id:
        return ""
    tipo = db.get(LabTipoMarcacaoDireta, tipo_id)
    return getattr(tipo, "nome", "") or "" if tipo else ""


def _resolver_tipo_marcacao_vaga(
    db: Session, tipo_id: int | None, laboratorio_ids: list[int] | None = None
) -> LabTipoMarcacaoDireta | None:
    """Valida o tipo de marcação direta escolhido para a abertura de vagas."""
    if not tipo_id:
        return None
    from app.services.marcacao_direta_service import (
        obter_tipo,
        validar_laboratorio_permitido,
    )

    tipo = obter_tipo(db, tipo_id)
    if not tipo.ativo:
        raise HTTPException(400, "Tipo de marcação direta inativo.")
    for lid in laboratorio_ids or []:
        validar_laboratorio_permitido(db, tipo_id, int(lid))
    return tipo


def _garantir_feriados_do_ano_seguro(db: Session, ano: int) -> None:
    """Semeia os feriados nacionais do ano da liberação sem derrubar a operação.

    Anos já semeados (ou com feriados excluídos pelo usuário) são preservados.
    """
    try:
        from app.services.feriados_nacionais import garantir_feriados_nacionais

        garantir_feriados_nacionais(db, [ano])
    except Exception as exc_feriados:
        try:
            db.rollback()
        except Exception:
            pass
        _log.warning("Falha ao semear feriados nacionais de %s: %s", ano, exc_feriados)


def _reduzir_vagas_livres_por_bloqueio(
    db: Session, data_bloqueio: date, laboratorio_id: int | None
) -> tuple[int, int]:
    """Remove vagas livres de um dia, preservando integralmente as ocupadas.

    Retorna (vagas_livres_removidas, vagas_com_agendamentos_preservadas).
    """
    filtros = [VagaLab.data == data_bloqueio]
    if laboratorio_id is not None:
        filtros.append(VagaLab.laboratorio_id == laboratorio_id)
    vagas = list(db.exec(select(VagaLab).where(*filtros)).all())
    removidas = 0
    preservadas = 0
    for v in vagas:
        reais = db.exec(
            select(func.count(SolicitacaoMestre.id)).where(
                SolicitacaoMestre.laboratorio_id == v.laboratorio_id,
                SolicitacaoMestre.data_agendada == data_bloqueio,
                SolicitacaoMestre.status.in_(
                    ["agendado", "coletado", "realizado", "recepcionado"]
                ),
            )
        ).one() or 0
        ocup_agg = max(int(v.vagas_ocupadas or 0), int(reais))
        if ocup_agg > int(v.vagas_ocupadas or 0):
            # Corrige contador defasado antes de remover o excedente livre.
            v.vagas_ocupadas = ocup_agg
        dr_ocup = int(v.vagas_diretas_ocupadas or 0)
        fl_ocup = int(v.vagas_fila_ocupadas or 0)
        if dr_ocup + fl_ocup < ocup_agg:
            fl_ocup = max(0, ocup_agg - dr_ocup)
            v.vagas_fila_ocupadas = fl_ocup

        tem_separacao = (v.vagas_diretas_totais or 0) + (v.vagas_fila_totais or 0) > 0
        if not tem_separacao:
            livre_legado = max(0, int(v.vagas_totais or 0) - ocup_agg)
            if livre_legado <= 0:
                continue
            removidas += livre_legado
            if ocup_agg <= 0:
                db.delete(v)
                continue
            preservadas += 1
            v.vagas_totais = ocup_agg
            v.vagas_ocupadas = ocup_agg
            db.add(v)
            continue

        dr_total = int(v.vagas_diretas_totais or 0)
        fl_total = int(v.vagas_fila_totais or 0)
        livres_antes = max(0, dr_total - dr_ocup) + max(0, fl_total - fl_ocup)
        if livres_antes <= 0:
            continue
        removidas += livres_antes
        if ocup_agg <= 0:
            db.delete(v)
            continue
        preservadas += 1
        cotas = cotas_diretas_por_tipo(v)
        if cotas:
            # Remove as vagas livres de cada tipo, mantendo as ocupadas e
            # recalculando os agregados a partir das cotas por tipo.
            cotas_i = {
                chave: {"totais": cota["ocupadas"], "ocupadas": cota["ocupadas"]}
                for chave, cota in cotas.items()
                if cota["ocupadas"] > 0
            }
            v.vagas_fila_totais = fl_ocup
            aplicar_cotas_diretas(v, cotas_i)
        else:
            v.vagas_diretas_totais = dr_ocup
            v.vagas_fila_totais = fl_ocup
            v.vagas_totais = dr_ocup + fl_ocup
            v.vagas_ocupadas = dr_ocup + fl_ocup
        db.add(v)
    return removidas, preservadas


def _parse_data_segura(val: str | date | None) -> date | None:
    if not val:
        return None
    if isinstance(val, date):
        return val
    s = str(val).strip()[:10]
    try:
        return date.fromisoformat(s)
    except Exception:
        import re
        from calendar import monthrange
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", s)
        if m:
            ano, mes, dia = map(int, m.groups())
            if 1 <= mes <= 12:
                _, max_dia = monthrange(ano, mes)
                return date(ano, mes, min(dia, max_dia))
    return None


# ---------- Vagas CRUD admin ----------
@router.get("/vagas", response_model=Pagina[VagaOut])
def listar_vagas(
    de: str | None = None,
    ate: str | None = None,
    laboratorio_id: int | None = None,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=100000),
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_agenda", "lab_vagas")),
):
    dt_de = _parse_data_segura(de)
    dt_ate = _parse_data_segura(ate)
    filtros = []
    if dt_de:
        filtros.append(VagaLab.data >= dt_de)
    if dt_ate:
        filtros.append(VagaLab.data <= dt_ate)
    if laboratorio_id:
        filtros.append(VagaLab.laboratorio_id == laboratorio_id)
    base = select(VagaLab).order_by(VagaLab.data)
    if filtros:
        base = select(VagaLab).where(*filtros).order_by(VagaLab.data)
    total = db.exec(select(func.count()).select_from(base.subquery())).one() or 0
    meta = paginar(total, page, limit)
    vagas = list(db.exec(base.offset(meta["offset"]).limit(limit)).all())
    lab_ids = {v.laboratorio_id for v in vagas if v.laboratorio_id}
    labs = (
        {l.id: l.nome for l in db.exec(select(Laboratorio).where(Laboratorio.id.in_(lab_ids))).all()}
        if lab_ids
        else {}
    )
    tipos_cache: dict[int, str] = {}
    out = []
    for v in vagas:
        item = _vaga_out_api(v, db, tipos_cache=tipos_cache)
        item.laboratorio_nome = labs.get(v.laboratorio_id, "?")
        if not item.tipo_marcacao_nome and v.tipo_marcacao_direta_id:
            if v.tipo_marcacao_direta_id not in tipos_cache:
                tipos_cache[v.tipo_marcacao_direta_id] = _nome_tipo_marcacao(db, v.tipo_marcacao_direta_id)
            item.tipo_marcacao_nome = tipos_cache[v.tipo_marcacao_direta_id]
        out.append(item)
    return {"data": out, "total": total, "page": meta["page"], "pages": meta["pages"]}


@router.post("/vagas", response_model=VagaOut, status_code=201)
def criar_vaga(
    data: VagaIn, db: Session = Depends(get_db), _=Depends(need_any_perm("lab_agenda", "lab_vagas", acoes=("criar",)))
):
    if data.data < hoje_local():
        raise HTTPException(
            400,
            "Dia passado: as vagas de laboratório foram encerradas. "
            "Escolha hoje ou uma data futura.",
        )
    if (data.vagas_fila_totais or 0) > 0:
        raise HTTPException(
            400,
            "A abertura manual é exclusiva para agendamento direto. As vagas da fila "
            "de espera são criadas automaticamente quando o pedido é marcado.",
        )
    lab = db.get(Laboratorio, data.laboratorio_id)
    if not lab:
        raise HTTPException(404, "Laboratório não encontrado")
    if not lab.ativo:
        raise HTTPException(400, "Laboratório inativo — reative em Configurações para abrir vagas")

    tipo_marcacao = _resolver_tipo_marcacao_vaga(
        db, data.tipo_marcacao_direta_id, [data.laboratorio_id]
    )

    feriado = db.exec(
        select(LabFeriadoBloqueio).where(
            LabFeriadoBloqueio.data == data.data,
            LabFeriadoBloqueio.bloquear_agendamento == True,  # noqa: E712
            or_(
                LabFeriadoBloqueio.laboratorio_id == None,  # noqa: E711
                LabFeriadoBloqueio.laboratorio_id == data.laboratorio_id,
            ),
        )
    ).first()
    if feriado:
        raise HTTPException(400, f"A data {data.data.strftime('%d/%m/%Y')} está bloqueada na agenda: {feriado.descricao}")

    dup = db.exec(
        select(VagaLab).where(
            VagaLab.laboratorio_id == data.laboratorio_id, VagaLab.data == data.data
        )
    ).first()
    if dup:
        # O dia já tem vagas: um tipo ainda sem cota pode abrir a sua própria
        # cota no mesmo dia, sem apagar as cotas dos demais tipos nem a fila.
        chave = str(int(data.tipo_marcacao_direta_id)) if data.tipo_marcacao_direta_id else ""
        cotas = cotas_diretas_por_tipo(dup)
        if chave in cotas:
            raise HTTPException(
                400,
                "Vaga já existe p/ laboratório+data para este tipo de marcação. "
                "Edite a cota do tipo no dia para alterar o quantitativo.",
            )
        dr = (
            data.vagas_diretas_totais
            if data.vagas_diretas_totais is not None
            else data.vagas_totais
        ) or 0
        if tipo_marcacao is not None:
            dup.tipo_servico = (tipo_marcacao.codigo or dup.tipo_servico or "rotina")[:50]
        _definir_cota_direta_tipo(dup, data.tipo_marcacao_direta_id, dr)
        db.add(dup)
        db.commit()
        db.refresh(dup)
        out = _vaga_out_api(dup, db)
        out.laboratorio_nome = lab.nome
        return out
    dados_vaga = data.model_dump(exclude={"vagas_diretas_totais", "vagas_fila_totais"})
    obj = VagaLab(**dados_vaga, vagas_ocupadas=0)
    if tipo_marcacao is not None:
        obj.tipo_marcacao_direta_id = tipo_marcacao.id
        obj.tipo_servico = (tipo_marcacao.codigo or "rotina")[:50]
    _aplicar_totais_vaga(obj, data)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    out = _vaga_out_api(obj, db)
    out.laboratorio_nome = lab.nome
    out.tipo_marcacao_nome = out.tipo_marcacao_nome or _nome_tipo_marcacao(db, obj.tipo_marcacao_direta_id)
    return out


@router.post("/vagas/lote-mes", response_model=VagaLoteMesOut, status_code=201)
def liberar_mes(
    data: VagaLoteMesIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_agenda", "lab_vagas", acoes=("criar",))),
):
    if (data.vagas_fila_diarias or 0) > 0:
        raise HTTPException(
            400,
            "A liberação mensal manual é exclusiva para agendamento direto. As vagas "
            "da fila de espera são criadas automaticamente na marcação dos pedidos.",
        )
    tipo_marcacao = _resolver_tipo_marcacao_vaga(
        db, data.tipo_marcacao_direta_id, [data.laboratorio_id]
    )
    _garantir_feriados_do_ano_seguro(db, data.ano)
    out = _liberar_mes_laboratorio(
        db,
        laboratorio_id=data.laboratorio_id,
        ano=data.ano,
        mes=data.mes,
        vagas_diretas_diarias=(
            data.vagas_diretas_diarias
            if data.vagas_diretas_diarias is not None
            else data.vagas_diarias
        )
        or 0,
        ignorar_fins_semana=data.ignorar_fins_semana,
        bloquear_feriados=data.bloquear_feriados,
        tipo_servico=data.tipo_servico,
        tipo_marcacao=tipo_marcacao,
    )
    db.commit()
    return out


@router.post("/vagas/lote-mes/multi", response_model=VagaLoteMesMultiOut, status_code=201)
def liberar_mes_multi(
    data: VagaLoteMesMultiIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_agenda", "lab_vagas", acoes=("criar",))),
):
    """Libera o mês para vários laboratórios em uma única transação atômica."""
    ids = [int(item.laboratorio_id) for item in data.laboratorios]
    if len(set(ids)) != len(ids):
        raise HTTPException(400, "Cada laboratório deve aparecer apenas uma vez.")
    tipo_marcacao = _resolver_tipo_marcacao_vaga(
        db, data.tipo_marcacao_direta_id, ids
    )
    _garantir_feriados_do_ano_seguro(db, data.ano)
    resultados: list[VagaLoteMesOut] = []
    try:
        for item in data.laboratorios:
            resultados.append(
                _liberar_mes_laboratorio(
                    db,
                    laboratorio_id=int(item.laboratorio_id),
                    ano=data.ano,
                    mes=data.mes,
                    vagas_diretas_diarias=(
                        item.vagas_diretas_diarias
                        if item.vagas_diretas_diarias is not None
                        else item.vagas_diarias
                    )
                    or 0,
                    ignorar_fins_semana=data.ignorar_fins_semana,
                    bloquear_feriados=data.bloquear_feriados,
                    tipo_servico=data.tipo_servico,
                    tipo_marcacao=tipo_marcacao,
                )
            )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return VagaLoteMesMultiOut(
        mes_ref=f"{data.ano}-{data.mes:02d}",
        laboratorios=resultados,
        total_criadas=sum(r.criadas for r in resultados),
        total_atualizadas=sum(r.atualizadas for r in resultados),
        total_ignoradas_fim_semana=sum(r.ignoradas_fim_semana for r in resultados),
        total_ignoradas_feriados=sum(r.ignoradas_feriados for r in resultados),
        total_mantidas_conflito=sum(r.mantidas_conflito for r in resultados),
        total_ignoradas_passado=sum(r.ignoradas_passado for r in resultados),
        total_mantidas_tipo=sum(r.mantidas_tipo for r in resultados),
    )


def _liberar_mes_laboratorio(
    db: Session,
    *,
    laboratorio_id: int,
    ano: int,
    mes: int,
    vagas_diretas_diarias: int,
    ignorar_fins_semana: bool,
    bloquear_feriados: bool,
    tipo_servico: str,
    tipo_marcacao: LabTipoMarcacaoDireta | None,
) -> VagaLoteMesOut:
    """Núcleo da liberação mensal; não faz commit (permite lote atômico)."""
    from calendar import monthrange

    lab = db.get(Laboratorio, laboratorio_id)
    if not lab:
        raise HTTPException(404, "Laboratório não encontrado")
    if not lab.ativo:
        raise HTTPException(400, "Laboratório inativo — reative em Configurações para abrir vagas")

    _, ndays = monthrange(ano, mes)
    hoje = hoje_local()
    criadas = atualizadas = ignoradas = mantidas = ignoradas_passado = 0
    ignoradas_feriados = mantidas_tipo = 0
    dias_alvo = 0
    tipo_servico_efetivo = (
        (tipo_marcacao.codigo if tipo_marcacao else tipo_servico) or "rotina"
    )[:50]
    tipo_id_efetivo = int(tipo_marcacao.id) if tipo_marcacao and tipo_marcacao.id else None

    for dia in range(1, ndays + 1):
        d = date(ano, mes, dia)
        if d < hoje:
            ignoradas_passado += 1
            continue
        if ignorar_fins_semana and d.weekday() >= 5:
            ignoradas += 1
            continue
        if bloquear_feriados:
            feriado = db.exec(
                select(LabFeriadoBloqueio).where(
                    LabFeriadoBloqueio.data == d,
                    LabFeriadoBloqueio.bloquear_agendamento == True,  # noqa: E712
                    or_(
                        LabFeriadoBloqueio.laboratorio_id == None,  # noqa: E711
                        LabFeriadoBloqueio.laboratorio_id == laboratorio_id,
                    ),
                )
            ).first()
            if feriado:
                ignoradas_feriados += 1
                continue
        dias_alvo += 1
        dr_novo = max(0, int(vagas_diretas_diarias or 0))
        ex = db.exec(
            select(VagaLab).where(
                VagaLab.laboratorio_id == laboratorio_id, VagaLab.data == d
            )
        ).first()
        # A cota de fila é automática e é preservada; a liberação manual só
        # altera a cota direta DO TIPO escolhido — as cotas dos demais tipos
        # abertos no mesmo dia/laboratório permanecem intactas.
        if ex:
            chave = str(tipo_id_efetivo) if tipo_id_efetivo else ""
            cotas = cotas_diretas_por_tipo(ex)
            ocupadas_tipo = cotas.get(chave, {}).get("ocupadas", 0)
            if dr_novo < ocupadas_tipo:
                mantidas += 1
                continue
            antes = (ex.vagas_diretas_totais, ex.vagas_totais)
            _definir_cota_direta_tipo(ex, tipo_id_efetivo, dr_novo)
            if tipo_id_efetivo is not None:
                ex.tipo_servico = tipo_servico_efetivo
            db.add(ex)
            if antes != (ex.vagas_diretas_totais, ex.vagas_totais):
                atualizadas += 1
            continue
        nova = VagaLab(
            laboratorio_id=laboratorio_id,
            data=d,
            vagas_totais=dr_novo,
            vagas_ocupadas=0,
            vagas_diretas_totais=dr_novo,
            vagas_fila_totais=0,
            tipo_servico=tipo_servico_efetivo,
            tipo_marcacao_direta_id=tipo_id_efetivo,
        )
        _definir_cota_direta_tipo(nova, tipo_id_efetivo, dr_novo)
        db.add(nova)
        criadas += 1

    return VagaLoteMesOut(
        laboratorio_id=laboratorio_id,
        laboratorio_nome=lab.nome,
        mes_ref=f"{ano}-{mes:02d}",
        dias_alvo=dias_alvo,
        criadas=criadas,
        atualizadas=atualizadas,
        ignoradas_fim_semana=ignoradas,
        ignoradas_feriados=ignoradas_feriados,
        mantidas_conflito=mantidas,
        ignoradas_passado=ignoradas_passado,
        mantidas_tipo=mantidas_tipo,
    )


@router.put("/vagas/{vid}", response_model=VagaOut)
def atualizar_vaga(
    vid: int, data: VagaIn, db: Session = Depends(get_db), _=Depends(need_any_perm("lab_agenda", "lab_vagas", acoes=("editar",)))
):
    obj = db.get(VagaLab, vid)
    if not obj:
        raise HTTPException(404, "Vaga não encontrada")
    if data.data < hoje_local() or obj.data < hoje_local():
        raise HTTPException(
            400,
            "Dia passado: as vagas de laboratório foram encerradas. "
            "Escolha hoje ou uma data futura.",
        )
    if (data.vagas_fila_totais or 0) > 0:
        raise HTTPException(
            400,
            "A edição manual é exclusiva para agendamento direto. As vagas da fila "
            "de espera são automáticas.",
        )
    _lab = db.get(Laboratorio, data.laboratorio_id)
    if not _lab:
        raise HTTPException(404, "Laboratório não encontrado")
    if not _lab.ativo:
        raise HTTPException(400, "Laboratório inativo — reative em Configurações para abrir vagas")
    veio_tipo = "tipo_marcacao_direta_id" in data.model_fields_set
    tipo_marcacao = None
    if veio_tipo:
        tipo_marcacao = _resolver_tipo_marcacao_vaga(
            db, data.tipo_marcacao_direta_id, [data.laboratorio_id]
        )
    elif obj.tipo_marcacao_direta_id:
        # Laboratório pode ter mudado; revalida a matriz do tipo já vinculado.
        tipo_marcacao = _resolver_tipo_marcacao_vaga(
            db, obj.tipo_marcacao_direta_id, [data.laboratorio_id]
        )

    # A edição vale somente para a cota do tipo informado; as cotas dos
    # demais tipos e a cota de fila do dia são preservadas.
    cotas = cotas_diretas_por_tipo(obj)
    tipados = [c for c in cotas if c]
    if veio_tipo:
        tipo_alvo = data.tipo_marcacao_direta_id
    elif len(tipados) == 1:
        tipo_alvo = int(tipados[0])
    elif tipados:
        raise HTTPException(
            400,
            "Este dia tem vagas diretas para mais de um tipo de marcação. "
            "Informe tipo_marcacao_direta_id para editar a cota de um tipo específico.",
        )
    elif obj.tipo_marcacao_direta_id:
        tipo_alvo = obj.tipo_marcacao_direta_id
    else:
        tipo_alvo = None
    chave_alvo = str(int(tipo_alvo)) if tipo_alvo else ""
    ocupadas_alvo = cotas.get(chave_alvo, {}).get("ocupadas", 0)

    if data.vagas_diretas_totais is not None:
        dr_novo = data.vagas_diretas_totais or 0
    elif (obj.vagas_diretas_totais or 0) + (obj.vagas_fila_totais or 0) == 0 and not cotas:
        dr_novo = data.vagas_totais or 0
    else:
        dr_novo = max(
            cotas.get(chave_alvo, {}).get("totais", 0), data.vagas_totais or 0
        )
    if dr_novo < ocupadas_alvo:
        raise HTTPException(
            400,
            "A cota deste tipo de marcação não pode ser menor que as vagas "
            "já ocupadas por ele.",
        )
    dup = db.exec(
        select(VagaLab).where(
            VagaLab.laboratorio_id == data.laboratorio_id,
            VagaLab.data == data.data,
            VagaLab.id != vid,
        )
    ).first()
    if dup:
        raise HTTPException(400, "Vaga já existe p/ laboratório+data")
    obj.laboratorio_id = data.laboratorio_id
    obj.data = data.data
    _definir_cota_direta_tipo(obj, tipo_alvo, dr_novo)
    if veio_tipo and tipo_marcacao is not None:
        obj.tipo_servico = (tipo_marcacao.codigo or data.tipo_servico)[:50]
    elif not veio_tipo and tipo_marcacao is not None:
        obj.tipo_servico = (tipo_marcacao.codigo or data.tipo_servico)[:50]
    elif veio_tipo:
        obj.tipo_servico = data.tipo_servico
    db.add(obj)
    db.commit()
    db.refresh(obj)
    lab = db.get(Laboratorio, obj.laboratorio_id)
    out = _vaga_out_api(obj, db)
    out.laboratorio_nome = lab.nome if lab else "?"
    out.tipo_marcacao_nome = out.tipo_marcacao_nome or _nome_tipo_marcacao(db, obj.tipo_marcacao_direta_id)
    return out


@router.delete("/vagas/{vid}", status_code=204)
def excluir_vaga(vid: int, db: Session = Depends(get_db), _=Depends(need_any_perm("lab_agenda", "lab_vagas", acoes=("excluir",)))):
    obj = db.get(VagaLab, vid)
    if not obj:
        raise HTTPException(404, "Vaga não encontrada")
    if obj.vagas_ocupadas > 0:
        raise HTTPException(400, "Vaga com agendamentos não pode ser excluída")
    db.delete(obj)
    db.commit()


# ---------- Feriados e Bloqueios de Agenda ----------
@router.post(
    "/exames/feriados/nacionais",
    response_model=FeriadosNacionaisOut,
    status_code=201,
)
def importar_feriados_nacionais(
    data: FeriadosNacionaisIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_vagas", "cfg_laboratorios", acoes=("criar",))),
):
    """Importa os feriados nacionais oficiais de um ano (idempotente)."""
    from app.services.feriados_nacionais import garantir_feriados_nacionais

    resultado = garantir_feriados_nacionais(db, [data.ano], forcar=True)
    info = resultado.get(data.ano, {"criados": 0, "existentes": 0, "total": 0})
    return FeriadosNacionaisOut(ano=data.ano, **info)


@router.get("/exames/feriados", response_model=list[LabFeriadoBloqueioOut])
def listar_feriados(
    laboratorio_id: int | None = None,
    db: Session = Depends(get_db),
    # Leitura liberada para qualquer tela operacional do laboratório: a lista
    # de feriados é usada para exibir/bloquear dias no calendário de marcação.
    _=Depends(
        need_any_perm(
            "lab_vagas", "lab_agenda", "lab_marcacao", "lab_fila", "lab_recepcao", "lab"
        )
    ),
):
    stmt = select(LabFeriadoBloqueio).order_by(LabFeriadoBloqueio.data.asc())
    if laboratorio_id:
        stmt = stmt.where(or_(LabFeriadoBloqueio.laboratorio_id == None, LabFeriadoBloqueio.laboratorio_id == laboratorio_id))  # noqa: E711
    linhas = db.exec(stmt).all()
    out = []
    for f in linhas:
        lab_nome = ""
        if f.laboratorio_id:
            lab = db.get(Laboratorio, f.laboratorio_id)
            if lab:
                lab_nome = lab.nome
        item = LabFeriadoBloqueioOut.model_validate(f)
        item.laboratorio_nome = lab_nome
        out.append(item)
    return out


@router.post("/exames/feriados", response_model=LabFeriadoBloqueioOut, status_code=201)
def cadastrar_feriado(
    data: LabFeriadoBloqueioIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_vagas", "cfg_laboratorios", acoes=("criar",))),
):
    dup = db.exec(
        select(LabFeriadoBloqueio).where(
            LabFeriadoBloqueio.data == data.data,
            LabFeriadoBloqueio.laboratorio_id == data.laboratorio_id,
        )
    ).first()
    if dup:
        raise HTTPException(400, "Já existe um bloqueio cadastrado para esta data.")
    obj = LabFeriadoBloqueio(**data.model_dump())
    db.add(obj)
    db.flush()
    removidas = preservadas = 0
    if obj.bloquear_agendamento:
        removidas, preservadas = _reduzir_vagas_livres_por_bloqueio(
            db, obj.data, obj.laboratorio_id
        )
    db.commit()
    db.refresh(obj)
    lab_nome = ""
    if obj.laboratorio_id:
        lab = db.get(Laboratorio, obj.laboratorio_id)
        if lab:
            lab_nome = lab.nome
    item = LabFeriadoBloqueioOut.model_validate(obj)
    item.laboratorio_nome = lab_nome
    item.vagas_livres_removidas = removidas
    item.vagas_preservadas_com_agendamento = preservadas
    return item


@router.put("/exames/feriados/{fid}", response_model=LabFeriadoBloqueioOut)
def atualizar_feriado(
    fid: int,
    data: LabFeriadoBloqueioIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_vagas", "cfg_laboratorios", acoes=("editar",))),
):
    obj = db.get(LabFeriadoBloqueio, fid)
    if not obj:
        raise HTTPException(404, "Bloqueio/feriado não encontrado.")
    dup = db.exec(
        select(LabFeriadoBloqueio).where(
            LabFeriadoBloqueio.data == data.data,
            LabFeriadoBloqueio.laboratorio_id == data.laboratorio_id,
            LabFeriadoBloqueio.id != fid,
        )
    ).first()
    if dup:
        raise HTTPException(400, "Já existe um bloqueio cadastrado para esta data.")
    for k, v in data.model_dump().items():
        setattr(obj, k, v)
    db.add(obj)
    db.flush()
    removidas = preservadas = 0
    if obj.bloquear_agendamento:
        removidas, preservadas = _reduzir_vagas_livres_por_bloqueio(
            db, obj.data, obj.laboratorio_id
        )
    db.commit()
    db.refresh(obj)
    item = LabFeriadoBloqueioOut.model_validate(obj)
    if obj.laboratorio_id:
        lab = db.get(Laboratorio, obj.laboratorio_id)
        item.laboratorio_nome = lab.nome if lab else ""
    item.vagas_livres_removidas = removidas
    item.vagas_preservadas_com_agendamento = preservadas
    return item


@router.delete("/exames/feriados/{fid}", status_code=204)
def remover_feriado(
    fid: int,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_vagas", "cfg_laboratorios", acoes=("excluir",))),
):
    obj = db.get(LabFeriadoBloqueio, fid)
    if not obj:
        raise HTTPException(404, "Bloqueio/feriado não encontrado.")
    db.delete(obj)
    db.commit()
    return None


def _extrair_sigtap_ids_fila(o: FilaPsf) -> list[int]:
    """Lê IDs SIGTAP de sigtap_ids_json (primário) com fallback para observacoes."""
    import json
    raw_json = getattr(o, "sigtap_ids_json", None) or ""
    if raw_json and raw_json.strip() not in ("", "[]"):
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, list):
                ids = [int(x) for x in parsed if str(x).isdigit()]
                if ids:
                    return ids
        except Exception:
            pass
    obs = o.observacoes or ""
    if "SIGTAP_IDS:" in obs:
        try:
            parte = obs.split("SIGTAP_IDS:")[1].split("|")[0].strip()
            parsed = json.loads(parte)
            if isinstance(parsed, list):
                return [int(x) for x in parsed if str(x).isdigit()]
        except Exception:
            pass
    return []


def _agregar_sigtap_fila(sids: list[int]) -> tuple[list[int], list[int]]:
    """Une IDs repetidos preservando a ordem e devolve as quantidades.

    A fila PSF codifica quantidade repetindo o mesmo sigtap_id na lista. Para
    exibição e cobrança, cada exame deve aparecer uma única vez com a
    quantidade correspondente (senão o mesmo exame vira duas linhas).
    """
    quantidades: dict[int, int] = {}
    ordem: list[int] = []
    for sid in sids:
        if sid not in quantidades:
            quantidades[sid] = 0
            ordem.append(sid)
        quantidades[sid] += 1
    return ordem, [quantidades[sid] for sid in ordem]


def _resolver_cbo_medico_fila(
    db: Session,
    medico_id: int | None,
    codigo_informado: str | None = None,
    descricao_informada: str | None = None,
) -> tuple[str, str]:
    """Snapshot do CBO do médico requisitante.

    Se o payload trouxer o CBO, ele prevalece. Caso contrário, resolve pelo
    cadastro do médico informado. Nunca falha por CBO ausente.
    """
    codigo = (codigo_informado or "").strip()
    descricao = (descricao_informada or "").strip()
    if (not codigo or not descricao) and medico_id:
        from app.models.cadastros_saude import Medico

        med = db.get(Medico, medico_id)
        if med is not None:
            codigo = codigo or (getattr(med, "cbo_codigo", "") or "").strip()
            descricao = descricao or (getattr(med, "cbo_descricao", "") or "").strip()
    return codigo[:10], descricao[:120]


def _peso_prioridade_fila_psf(prioridade: str | None) -> int:
    p = (prioridade or "rotina").strip().lower()
    if p in ("urgente", "oncologico", "oncológico"):
        return 0
    if p in ("prioritario", "prioritário", "gestante", "idoso"):
        return 1
    return 2


_RANK_FILA_PSF_CACHE: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()
_RANK_FILA_PSF_LOCK = threading.Lock()
_RANK_FILA_PSF_TTL = 20.0


def _limpar_cache_rank_fila_psf(*_args) -> None:
    try:
        with _RANK_FILA_PSF_LOCK:
            _RANK_FILA_PSF_CACHE.clear()
    except Exception:
        pass


@sa_event.listens_for(FilaPsf, "after_insert")
@sa_event.listens_for(FilaPsf, "after_update")
@sa_event.listens_for(FilaPsf, "after_delete")
def _fila_psf_escrita(*_args) -> None:
    _limpar_cache_rank_fila_psf()


def _rank_fila_psf_por_grupo(db: Session) -> dict[int, tuple[int, int, str]]:
    """Calcula posição (1-based), total no grupo e rótulo da fila para cada pedido aguardando na FilaPsf."""
    from datetime import datetime

    bind = None
    try:
        bind = db.get_bind()
        with _RANK_FILA_PSF_LOCK:
            item = _RANK_FILA_PSF_CACHE.get(bind)
        if item and (time.monotonic() - item[0]) < _RANK_FILA_PSF_TTL:
            return item[1]
    except TypeError:
        bind = None

    itens = list(
        db.exec(
            select(FilaPsf).where(FilaPsf.status.in_(["na_fila", "aguardando"]))
        ).all()
    )
    grupos: dict[str, list[FilaPsf]] = {}
    rotulos: dict[str, str] = {}
    for o in itens:
        rotulo = (getattr(o, "tipo_fila", None) or getattr(o, "especialidade", None) or "Exames de Sangue").strip()
        if getattr(o, "fila_id", None):
            chave = f"id:{o.fila_id}"
        else:
            chave = f"nome:{rotulo.lower()}"
        grupos.setdefault(chave, []).append(o)
        if chave not in rotulos:
            rotulos[chave] = rotulo

    rank: dict[int, tuple[int, int, str]] = {}
    for chave, grupo_itens in grupos.items():
        grupo_itens.sort(
            key=lambda x: (
                _peso_prioridade_fila_psf(getattr(x, "prioridade", None)),
                getattr(x, "data_pedido", None) or getattr(x, "data_solicitacao", None) or date.max,
                getattr(x, "created_at", None) or datetime.max,
                x.id or 0,
            )
        )
        total_g = len(grupo_itens)
        rot = rotulos[chave]
        for idx, x in enumerate(grupo_itens, 1):
            if x.id is not None:
                rank[int(x.id)] = (idx, total_g, rot)
    if bind is not None:
        try:
            with _RANK_FILA_PSF_LOCK:
                _RANK_FILA_PSF_CACHE[bind] = (time.monotonic(), rank)
        except TypeError:
            pass
    return rank


def _formatar_fila_out(
    o: FilaPsf,
    pac: Paciente | None,
    sigtap_dados_map: dict[int, tuple[str, str]] | None = None,
    pos_info: tuple[int, int, str] | None = None,
) -> FilaPsfOut:
    # IDs repetidos representam quantidade; une para não duplicar o exame.
    sids, quantidades = _agregar_sigtap_fila(_extrair_sigtap_ids_fila(o))
    # Compatibilidade: aceita {id: descricao} (legado/tests) ou
    # {id: (codigo, descricao)}.
    nomes_map: dict[int, str] = {}
    codigos_map: dict[int, str] = {}
    for chave, valor in (sigtap_dados_map or {}).items():
        if isinstance(valor, (tuple, list)):
            codigos_map[chave] = (valor[0] if len(valor) > 0 else "") or ""
            nomes_map[chave] = (valor[1] if len(valor) > 1 else "") or ""
        else:
            nomes_map[chave] = valor or ""
    nomes: list[str] = []
    codigos: list[str] = []
    if sids and (nomes_map or codigos_map):
        for sid in sids:
            cod = codigos_map.get(sid, "")
            desc = nomes_map.get(sid, "")
            codigos.append(cod)
            nomes.append(desc or (f"Exame SIGTAP {cod}" if cod else ""))
    # Fallback legado: registros antigos sem sigtap_ids_json usam o texto de
    # observações. Só é usado quando não há IDs, pois nomes podem conter vírgula.
    if not sids and not nomes:
        obs = o.observacoes or ""
        if "Exames:" in obs:
            try:
                nomes_str = obs.split("Exames:")[1].split("|")[0].strip()
                nomes = [n.strip() for n in nomes_str.split(",") if n.strip()]
                codigos = [""] * len(nomes)
                quantidades = [1] * len(nomes)
            except Exception:
                nomes = []
    if sids and len(codigos) < len(sids):
        codigos = [""] * len(sids)
    if sids and not any(nomes):
        obs = o.observacoes or ""
        if "Exames:" in obs:
            try:
                nomes_str = obs.split("Exames:")[1].split("|")[0].strip()
                parsed = [n.strip() for n in nomes_str.split(",") if n.strip()]
                if len(parsed) == len(sids):
                    nomes = parsed
            except Exception:
                pass
    if sids:
        nomes = [
            nomes[idx] if idx < len(nomes) and nomes[idx]
            else (f"Exame SIGTAP {codigos[idx]}" if codigos[idx] else "Exame SIGTAP sem cadastro")
            for idx in range(len(sids))
        ]

    prontuario = getattr(pac, "codigo_prontuario", "") or (gerar_prontuario_aleatorio(pac_id=pac.id) if pac and pac.id else "")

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

    cod_solic = (getattr(o, "codigo_solicitacao", "") or "").strip()

    return FilaPsfOut(
        id=o.id,
        codigo_solicitacao=cod_solic,
        numero_pedido=cod_solic,
        paciente_id=o.paciente_id,
        especialidade=getattr(o, "especialidade", "") or "",
        unidade_psf=o.unidade_psf or "PSF",
        medico_solicitante=o.medico_solicitante or "",
        medico_cbo_codigo=getattr(o, "medico_cbo_codigo", "") or "",
        medico_cbo_descricao=getattr(o, "medico_cbo_descricao", "") or "",
        data_solicitacao=o.data_solicitacao,
        data_pedido=o.data_pedido or o.data_solicitacao,
        justificativa=o.justificativa,
        # Exibição sem o bloco técnico "Exames: ... | SIGTAP_IDS:[...]" que é
        # gravado nas observações (os exames já vão em exames_nomes) e sem o
        # segmento "[Cancelado por ...]" (vai no motivo, abaixo).
        observacoes=limpar_observacoes_fila(o.observacoes),
        motivo_cancelamento=getattr(o, "motivo_cancelamento", "") or (
            extrair_motivo_cancelamento(o.observacoes)
            if (o.status or "").strip().lower() == "cancelado"
            else ""
        ),
        status=o.status,
        prioridade=o.prioridade,
        sigtap_ids=sids,
        exames_nomes=nomes,
        exames_codigos=codigos,
        exames_quantidades=quantidades,
        paciente_nome=pac.nome if pac else "?",
        paciente_cpf=getattr(pac, "cpf", "") or "",
        paciente_cns=getattr(pac, "cns", "") or "",
        paciente_prontuario=prontuario,
        paciente_telefone=getattr(pac, "telefone", "") or "",
        paciente_endereco=getattr(pac, "endereco", "") or "",
        paciente_numero=getattr(pac, "endereco_numero", "") or "",
        paciente_bairro=getattr(pac, "bairro", "") or "",
        paciente_municipio=getattr(pac, "municipio", "") or "",
        paciente_situacao_cadastral=sit_cad,
        paciente_motivo_situacao=mot_cad,
        paciente_obito_ou_mudanca=eh_obito_ou_mudanca,
        alerta_situacao=alerta_sit,
        fila_id=getattr(o, "fila_id", None),
        tipo_fila=getattr(o, "tipo_fila", "") or getattr(o, "especialidade", ""),
        unidade_saude_id=getattr(o, "unidade_saude_id", None),
        data_agendada=getattr(o, "data_agendada", None),
        hora_agendada=getattr(o, "hora_agendada", "") or "",
        criado_por=getattr(o, "criado_por", "") or "",
        criado_por_nome=getattr(o, "criado_por", "") or "Sistema",
        posicao_fila=pos_info[0] if pos_info else None,
        total_fila=pos_info[1] if pos_info else None,
        grupo_fila=pos_info[2] if pos_info else (getattr(o, "tipo_fila", "") or getattr(o, "especialidade", "") or ""),
    )


def _filtro_busca_fila_psf(db: Session, q_raw: str):
    """Monta condição OR de busca para fila PSF sem depender da extensão unaccent no PostgreSQL."""
    q_clean = str(q_raw).strip()
    q_norm = remover_acentos(q_clean)
    so_num = "".join(c for c in q_clean if c.isdigit())
    conds = [
        Paciente.nome.ilike(f"%{q_clean}%"),
        coluna_sem_acento(db, Paciente.nome).ilike(f"%{q_norm}%"),
        FilaPsf.codigo_solicitacao.ilike(f"%{q_clean}%"),
        ilike_sem_acento(db, FilaPsf.unidade_psf, q_clean),
        ilike_sem_acento(db, FilaPsf.medico_solicitante, q_clean),
        ilike_sem_acento(db, FilaPsf.observacoes, q_clean),
        ilike_sem_acento(db, FilaPsf.justificativa, q_clean),
        ilike_sem_acento(db, FilaPsf.especialidade, q_clean),
        ilike_sem_acento(db, FilaPsf.tipo_fila, q_clean),
    ]
    if so_num:
        conds.append(Paciente.cpf.ilike(f"%{so_num}%"))
        conds.append(Paciente.cns.ilike(f"%{so_num}%"))
        conds.append(Paciente.codigo_prontuario.ilike(f"%{so_num}%"))
        if len(so_num) <= 9 and int(so_num) <= 2147483647:
            conds.append(Paciente.id == int(so_num))
            conds.append(FilaPsf.id == int(so_num))
    return or_(*conds)


# ---------- Fila PSF ----------
@router.get("/exames/fila-psf", response_model=Pagina[FilaPsfOut])
def listar_fila(
    status_: str | None = Query(default=None, alias="status"),
    especialidade: str = "",
    unidade: str = "",
    prioridade: str = Query(default=""),
    data_de: str | None = None,
    data_ate: str | None = None,
    q: str = "",
    fila_id: int | None = Query(default=None),
    tipo_fila: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=100000),
    db: Session = Depends(get_db),
    ator=Depends(need_any_perm("lab_fila", "lab_agenda")),
):
    from app.services.users import (
        condicao_filtro_tipos_fila,
        tipos_fila_lab_autorizados_usuario,
    )
    if not isinstance(status_, str):
        status_ = getattr(status_, "default", None)
    if not isinstance(especialidade, str):
        especialidade = getattr(especialidade, "default", "") or ""
    if not isinstance(prioridade, str):
        prioridade = getattr(prioridade, "default", "") or ""
    if not isinstance(page, int):
        page = getattr(page, "default", 1)
    if not isinstance(limit, int):
        limit = getattr(limit, "default", 100)
    if not isinstance(unidade, str):
        unidade = getattr(unidade, "default", "") or ""
    if not isinstance(data_de, str):
        data_de = getattr(data_de, "default", None)
    if not isinstance(data_ate, str):
        data_ate = getattr(data_ate, "default", None)
    if not isinstance(q, str):
        q = getattr(q, "default", "") or ""
    if not isinstance(fila_id, int):
        raw_fid = getattr(fila_id, "default", None)
        fila_id = raw_fid if isinstance(raw_fid, int) else None
    if not isinstance(tipo_fila, str):
        tipo_fila = getattr(tipo_fila, "default", "") or ""

    filtros = []
    cond_rbac_lab = condicao_filtro_tipos_fila(
        db,
        tipos_fila_lab_autorizados_usuario(db, ator),
        FilaPsf.fila_id,
        FilaPsf.tipo_fila,
    )
    if cond_rbac_lab is not None:
        filtros.append(cond_rbac_lab)
    if fila_id is not None:
        from app.models.tfd import TipoFila
        tf = db.get(TipoFila, fila_id)
        if tf:
            filtros.append(
                or_(
                    FilaPsf.fila_id == fila_id,
                    and_(
                        FilaPsf.fila_id.is_(None),
                        or_(
                            func.upper(func.trim(FilaPsf.tipo_fila))
                            == (tf.nome or "").strip().upper(),
                            and_(
                                func.trim(FilaPsf.tipo_fila) == "",
                                ilike_sem_acento(db, FilaPsf.especialidade, tf.nome),
                            ),
                        ),
                    ),
                )
            )
        else:
            filtros.append(FilaPsf.fila_id == fila_id)
    elif tipo_fila and str(tipo_fila).strip() and str(tipo_fila).strip().upper() != "TODOS":
        tf_clean = str(tipo_fila).strip()
        filtros.append(
            or_(
                ilike_sem_acento(db, FilaPsf.tipo_fila, tf_clean),
                and_(
                    func.trim(FilaPsf.tipo_fila) == "",
                    ilike_sem_acento(db, FilaPsf.especialidade, tf_clean),
                ),
            )
        )

    if status_ and status_.strip() and status_ != "todos":
        st_clean = status_.strip()
        if st_clean == "fora_da_fila":
            filtros.append(FilaPsf.status.in_(["agendado", "cancelado", "realizado"]))
        elif st_clean == "na_fila":
            filtros.append(FilaPsf.status.in_(["na_fila", "aguardando"]))
        else:
            filtros.append(FilaPsf.status == st_clean)
    if especialidade and especialidade.strip():
        filtros.append(ilike_sem_acento(db, FilaPsf.especialidade, especialidade.strip()))
    if unidade and unidade.strip() and unidade != "todas":
        filtros.append(ilike_sem_acento(db, FilaPsf.unidade_psf, unidade.strip()))
    if prioridade and prioridade.strip() and prioridade.strip().lower() != "todos":
        filtros.append(FilaPsf.prioridade == prioridade.strip().lower())
    if data_de and str(data_de).strip():
        try:
            d_de = date.fromisoformat(str(data_de).strip())
            filtros.append(FilaPsf.data_solicitacao >= d_de)
        except ValueError:
            pass
    if data_ate and str(data_ate).strip():
        try:
            d_ate = date.fromisoformat(str(data_ate).strip())
            filtros.append(FilaPsf.data_solicitacao <= d_ate)
        except ValueError:
            pass

    base = select(FilaPsf).join(Paciente, FilaPsf.paciente_id == Paciente.id, isouter=True)

    if q and str(q).strip():
        filtros.append(_filtro_busca_fila_psf(db, q))

    if filtros:
        base = base.where(*filtros)

    rank_map = _rank_fila_psf_por_grupo(db)
    eh_espera = bool(status_ and status_.strip() == "na_fila")
    if eh_espera:
        from datetime import datetime

        all_rows = list(db.exec(base).all())
        all_rows.sort(
            key=lambda x: (
                _peso_prioridade_fila_psf(getattr(x, "prioridade", None)),
                getattr(x, "data_pedido", None) or getattr(x, "data_solicitacao", None) or date.max,
                getattr(x, "created_at", None) or datetime.max,
                x.id or 0,
            )
        )
        total = len(all_rows)
        meta = paginar(total, page, limit)
        rows_page = all_rows[meta["offset"] : meta["offset"] + limit]
    else:
        base = base.order_by(func.coalesce(FilaPsf.data_pedido, FilaPsf.data_solicitacao).desc(), FilaPsf.id.desc())
        total = db.exec(select(func.count()).select_from(base.subquery())).one() or 0
        meta = paginar(total, page, limit)
        rows_page = list(db.exec(base.offset(meta["offset"]).limit(limit)).all())
    all_sids: set[int] = set()
    for o in rows_page:
        all_sids.update(_extrair_sigtap_ids_fila(o))
    sigtap_dados_map: dict[int, tuple[str, str]] = {}
    if all_sids:
        for sp_id, sp_cod, sp_desc in db.exec(
            select(
                SigtapProcedimento.id,
                SigtapProcedimento.codigo,
                SigtapProcedimento.descricao,
            ).where(SigtapProcedimento.id.in_(all_sids))
        ).all():
            if sp_id is not None:
                sigtap_dados_map[int(sp_id)] = (sp_cod or "", sp_desc or "")
    out = []
    for o in rows_page:
        pac = db.get(Paciente, o.paciente_id)
        out.append(_formatar_fila_out(o, pac, sigtap_dados_map, pos_info=rank_map.get(o.id) if o.id else None))
    return {"data": out, "total": total, "page": meta["page"], "pages": meta["pages"]}


@router.post("/exames/fila-psf", response_model=FilaPsfOut, status_code=201)
def criar_fila(
    data: FilaPsfIn, db: Session = Depends(get_db), user=Depends(need_perm("lab_fila", "criar"))
):
    import json as _json
    import secrets as _secrets
    from app.models.tfd import TipoFila

    pac = db.get(Paciente, data.paciente_id)
    if not pac:
        raise HTTPException(404, "Paciente não encontrado")

    from app.services.permissoes import validar_paciente_para_lancamento

    validar_paciente_para_lancamento(pac)

    from app.services.permissoes import exige_sem_retroativo

    exige_sem_retroativo(user, getattr(data, "data_pedido", None), getattr(data, "data_pedido", None) is not None)
    exige_sem_retroativo(user, getattr(data, "data_solicitacao", None), getattr(data, "data_solicitacao", None) is not None)

    from app.services.users import validar_acesso_tipo_fila_lab, validar_trava_psf_usuario

    validar_acesso_tipo_fila_lab(
        db,
        user,
        fila_id=getattr(data, "fila_id", None),
        tipo_fila_nome=getattr(data, "tipo_fila", None),
    )
    medico_informado = bool(
        data.medico_id or (data.medico_solicitante or "").strip()
    )
    uid_psf_eff, _mid_psf_eff, mnome_psf_eff = validar_trava_psf_usuario(
        db,
        user,
        data.unidade_saude_id,
        data.medico_id,
        data.medico_solicitante,
        # A tela de lançamento da fila não exige médico; a trava de unidade
        # continua valendo, mas sem atribuir um profissional automaticamente.
        permitir_sem_medico=not medico_informado,
    )
    unidade_psf_eff = data.unidade_psf
    if uid_psf_eff and getattr(user, "restringir_psf_unidade_medico", False):
        from app.models.cadastros_saude import UnidadeSaude
        u_obj_psf = db.get(UnidadeSaude, uid_psf_eff)
        if u_obj_psf:
            unidade_psf_eff = u_obj_psf.nome
    if medico_informado:
        medico_sol_eff = mnome_psf_eff or data.medico_solicitante
        medico_id_eff = data.medico_id or _mid_psf_eff
    else:
        medico_sol_eff = ""
        medico_id_eff = None
    cbo_codigo_eff, cbo_descricao_eff = _resolver_cbo_medico_fila(
        db,
        medico_id_eff,
        getattr(data, "medico_cbo_codigo", ""),
        getattr(data, "medico_cbo_descricao", ""),
    )

    # Validação de unidades e médicos liberados por tipo de fila de exame de sangue
    fila_cfg = None
    if data.fila_id:
        fila_cfg = db.get(TipoFila, data.fila_id)
    elif (data.tipo_fila or "").strip():
        fila_cfg = db.exec(
            select(TipoFila).where(TipoFila.nome == data.tipo_fila.strip().upper())
        ).first()

    def _parse_ids_cfg(raw: str) -> list[int]:
        s = (raw or "").strip()
        if not s:
            return []
        try:
            parsed = _json.loads(s)
            if isinstance(parsed, list):
                return [int(x) for x in parsed if str(x).strip().isdigit()]
        except Exception:
            pass
        return [int(x.strip()) for x in s.split(",") if x.strip().isdigit()]

    if fila_cfg:
        u_perm = _parse_ids_cfg(getattr(fila_cfg, "unidades_permitidas", ""))
        if u_perm and data.unidade_saude_id and int(data.unidade_saude_id) not in u_perm:
            raise HTTPException(
                400,
                f"A unidade selecionada não está liberada para a fila '{fila_cfg.nome}'.",
            )
        m_perm = _parse_ids_cfg(getattr(fila_cfg, "medicos_permitidos", ""))
        if m_perm and data.medico_id and int(data.medico_id) not in m_perm:
            raise HTTPException(
                400,
                f"O médico selecionado não está liberado para a fila '{fila_cfg.nome}'.",
            )

    # Categorização oficial: quando há TipoFila vinculado, o nome canônico dele
    # manda em todos os campos (inclusive especialidade legada). Isso impede que
    # um valor antigo de especialidade faça o pedido ser contado em outra fila.
    if fila_cfg:
        nome_fila_eff = (fila_cfg.nome or "").strip()
        tipo_fila_eff = nome_fila_eff
        especialidade_eff = nome_fila_eff
    else:
        nome_fila_eff = (
            (data.tipo_fila or "").strip()
            or (data.especialidade or "").strip()
        ).strip()
        tipo_fila_eff = (data.tipo_fila or "").strip() or nome_fila_eff
        especialidade_eff = (data.especialidade or "").strip() or nome_fila_eff

    obs_final = (data.observacoes or "").strip()
    sigtap_dados_map: dict[int, tuple[str, str]] = {}
    if data.sigtap_ids:
        from app.services.marcacao_direta_service import (
            validar_exames_autorizados_tipo_lancamento,
        )

        if nome_fila_eff:
            validar_exames_autorizados_tipo_lancamento(
                db,
                data.sigtap_ids,
                tipo_fila_nome=nome_fila_eff,
                tipo_fila_id=getattr(fila_cfg, "id", None),
            )
        procs = db.exec(select(SigtapProcedimento).where(SigtapProcedimento.id.in_(data.sigtap_ids))).all()
        sigtap_dados_map = {
            p.id: (p.codigo or "", p.descricao or "") for p in procs if p.id is not None
        }
        sids_unicos, _ = _agregar_sigtap_fila(data.sigtap_ids)
        nomes_exames = [
            sigtap_dados_map[sid][1] for sid in sids_unicos if sid in sigtap_dados_map
        ] or [p.descricao for p in procs]
        import json
        trecho_ids = json.dumps(data.sigtap_ids)
        sufixo = f" | SIGTAP_IDS:{trecho_ids}"
        espaco_nomes = max(0, 500 - len("Exames: ") - len(sufixo) - 3)
        trecho_nomes = ", ".join(nomes_exames)[:espaco_nomes]
        obs_extra = f"Exames: {trecho_nomes}{sufixo}"
        if obs_final:
            espaco_livre = max(0, 500 - len(obs_extra) - 3)
            obs_final = f"{obs_extra} | {obs_final[:espaco_livre]}"
        else:
            obs_final = obs_extra
        obs_final = obs_final[:500]

    d_solic = data.data_solicitacao or hoje_local()
    d_ped = data.data_pedido or d_solic
    cod_solic = gerar_codigo_fila_psf_unico(db, d_ped)
    obj = FilaPsf(
        codigo_solicitacao=cod_solic,
        public_token=_secrets.token_urlsafe(24),
        paciente_id=data.paciente_id,
        especialidade=especialidade_eff,
        unidade_psf=unidade_psf_eff,
        medico_solicitante=medico_sol_eff,
        medico_cbo_codigo=cbo_codigo_eff,
        medico_cbo_descricao=cbo_descricao_eff,
        data_solicitacao=d_solic,
        data_pedido=d_ped,
        prioridade=data.prioridade,
        justificativa=data.justificativa,
        observacoes=obs_final,
        sigtap_ids_json=__import__("json").dumps(data.sigtap_ids or []),
        status="na_fila",
        fila_id=data.fila_id,
        tipo_fila=tipo_fila_eff,
        unidade_saude_id=uid_psf_eff,
        criado_por=(user.nome or user.username or "")[:120],
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)
    try:
        from app.services.whatsapp import notificar_paciente_evento
        notificar_paciente_evento(db, "entrada_fila", obj, pac)
    except Exception:
        pass
    return _formatar_fila_out(obj, pac, sigtap_dados_map)


@router.get("/exames/fila-psf/{fid}/comprovante", response_model=ComprovanteExameOut)
def emitir_comprovante_fila_psf(
    fid: int,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_fila", "lab_agenda", "lab_marcacao", "lab_recepcao")),
):
    """Emite o comprovante de inclusão na fila de espera de exames de sangue."""
    return gerar_comprovante_fila_psf(db, fid)


def _finalizar_retorno_fila_psf(db: Session, obj: FilaPsf) -> FilaPsfOut:
    """Persiste alterações em FilaPsf garantindo código de solicitação, notificação e mapa SIGTAP."""
    if not (obj.codigo_solicitacao or "").strip():
        # Reaproveita o código já oficial da solicitação mestre vinculada antes
        # de gerar um novo (nunca cria um segundo número para o mesmo pedido).
        mestre_vinculado = db.exec(
            select(SolicitacaoMestre)
            .where(
                SolicitacaoMestre.origem_fila_id == obj.id,
                SolicitacaoMestre.codigo_solicitacao != "",
            )
            .order_by(SolicitacaoMestre.id)
        ).first()
        if mestre_vinculado and (mestre_vinculado.codigo_solicitacao or "").strip():
            obj.codigo_solicitacao = mestre_vinculado.codigo_solicitacao
        else:
            obj.codigo_solicitacao = gerar_codigo_fila_psf_unico(db, obj.data_pedido or obj.data_solicitacao)

    sigtap_dados_map: dict[int, tuple[str, str]] = {}
    sids_atuais = _extrair_sigtap_ids_fila(obj)
    if sids_atuais:
        for sp_id, sp_cod, sp_desc in db.exec(
            select(
                SigtapProcedimento.id,
                SigtapProcedimento.codigo,
                SigtapProcedimento.descricao,
            ).where(SigtapProcedimento.id.in_(sids_atuais))
        ).all():
            if sp_id is not None:
                sigtap_dados_map[int(sp_id)] = (sp_cod or "", sp_desc or "")

    db.add(obj)
    db.commit()
    db.refresh(obj)
    pac = db.get(Paciente, obj.paciente_id)
    try:
        from app.services.whatsapp import notificar_paciente_evento
        notificar_paciente_evento(db, "entrada_fila", obj, pac)
    except Exception:
        pass
    return _formatar_fila_out(obj, pac, sigtap_dados_map)


@router.patch("/exames/fila-psf/{fid}", response_model=FilaPsfOut)
def atualizar_status_fila(
    fid: int,
    data: FilaPsfStatusIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    obj = db.get(FilaPsf, fid)
    if not obj:
        raise HTTPException(404, "Fila não encontrada")
    from app.services.users import validar_acesso_tipo_fila_lab

    validar_acesso_tipo_fila_lab(db, user, fila_id=obj.fila_id, tipo_fila_nome=obj.tipo_fila)
    if data.status == "cancelado":
        pode_cancelar_pedido(
            user,
            obj,
            telas_gestao=("lab_fila", "lab_agenda"),
            telas_criador=("lab_marcacao",),
            status_pendentes_criador=frozenset({"na_fila", "aguardando", "pendente", "", "agendado"}),
        )
    else:
        from app.services.permissoes import tem_acao, tem_tela

        if not bool(getattr(user, "is_superuser", False)) and not any(
            tem_tela(user, t) and tem_acao(user, t, "editar")
            for t in ("lab_fila", "lab_agenda")
        ):
            raise HTTPException(403, "Sem acesso")
    if obj.status != "na_fila" and data.status == "na_fila":
        raise HTTPException(400, "Fila já processada não volta p/ espera")
    if data.status == "agendado":
        raise HTTPException(400, "Use a agenda p/ agendar a fila")
    motivo_limpo = (getattr(data, "motivo", "") or "").strip()
    if data.status == "cancelado" and not motivo_limpo:
        raise HTTPException(400, "Informe a justificativa do cancelamento.")
    if data.status == "cancelado":
        _cancelar_solicitacoes_vinculadas_fila(
            db,
            obj.id,
            motivo_limpo,
            (getattr(user, "nome", "") or getattr(user, "username", "") or "Operador")[:120],
        )
        db.refresh(obj)
    obj.status = data.status
    if data.status == "cancelado" and motivo_limpo:
        obj.motivo_cancelamento = motivo_limpo[:500]
    return _finalizar_retorno_fila_psf(db, obj)


@router.put("/exames/fila-psf/{fid}", response_model=FilaPsfOut)
def atualizar_fila(
    fid: int,
    data: FilaPsfUpdateIn,
    db: Session = Depends(get_db),
    ator=Depends(need_perm("lab_fila", "editar")),
):
    obj = db.get(FilaPsf, fid)
    if not obj:
        raise HTTPException(404, "Fila não encontrada")
    from app.services.permissoes import exige_sem_retroativo
    from app.services.users import validar_acesso_tipo_fila_lab

    exige_sem_retroativo(
        ator,
        data.data_solicitacao,
        data.data_solicitacao is not None and data.data_solicitacao != obj.data_solicitacao,
    )
    exige_sem_retroativo(
        ator,
        data.data_pedido,
        data.data_pedido is not None and data.data_pedido != obj.data_pedido,
    )

    validar_acesso_tipo_fila_lab(db, ator, fila_id=obj.fila_id, tipo_fila_nome=obj.tipo_fila)
    if getattr(data, "fila_id", None) is not None or (getattr(data, "tipo_fila", None) or "").strip():
        validar_acesso_tipo_fila_lab(
            db,
            ator,
            fila_id=getattr(data, "fila_id", None),
            tipo_fila_nome=getattr(data, "tipo_fila", None),
        )
    from app.models.tfd import TipoFila

    fila_id_eff = data.fila_id if data.fila_id is not None else obj.fila_id
    fila_cfg_upd = db.get(TipoFila, fila_id_eff) if fila_id_eff else None
    nome_fila_upd = (
        (fila_cfg_upd.nome if fila_cfg_upd else None)
        or (getattr(data, "tipo_fila", None) or "").strip()
        or obj.tipo_fila
        or obj.especialidade
        or ""
    ).strip()
    if (
        getattr(data, "especialidade", None) is not None
        and data.fila_id is None
        and not (data.tipo_fila or "").strip()
    ):
        obj.especialidade = (data.especialidade or "").strip()
    if data.unidade_psf is not None:
        obj.unidade_psf = data.unidade_psf.strip()
    if data.medico_solicitante is not None:
        obj.medico_solicitante = data.medico_solicitante.strip()
    if (
        data.medico_id is not None
        or data.medico_cbo_codigo is not None
        or data.medico_cbo_descricao is not None
    ):
        cbo_cod, cbo_desc = _resolver_cbo_medico_fila(
            db,
            data.medico_id,
            data.medico_cbo_codigo,
            data.medico_cbo_descricao,
        )
        obj.medico_cbo_codigo = cbo_cod
        obj.medico_cbo_descricao = cbo_desc
    if data.data_solicitacao is not None:
        obj.data_solicitacao = data.data_solicitacao
    if data.data_pedido is not None:
        obj.data_pedido = data.data_pedido
    if data.prioridade is not None:
        obj.prioridade = data.prioridade
    if data.justificativa is not None:
        obj.justificativa = data.justificativa.strip()
    if data.sigtap_ids is not None:
        from app.services.marcacao_direta_service import (
            validar_exames_autorizados_tipo_lancamento,
        )

        if nome_fila_upd and data.sigtap_ids:
            validar_exames_autorizados_tipo_lancamento(
                db,
                data.sigtap_ids,
                tipo_fila_nome=nome_fila_upd,
                tipo_fila_id=getattr(fila_cfg_upd, "id", None),
            )
    obs_extra = ""
    if data.sigtap_ids is not None:
        import json

        procs = db.exec(
            select(SigtapProcedimento).where(SigtapProcedimento.id.in_(data.sigtap_ids))
        ).all()
        mapa_procs = {p.id: (p.descricao or "") for p in procs if p.id is not None}
        sids_unicos, _ = _agregar_sigtap_fila(data.sigtap_ids)
        nomes_exames = [mapa_procs[sid] for sid in sids_unicos if mapa_procs.get(sid)]
        trecho_ids = json.dumps(data.sigtap_ids)
        # Reserva espaço para o bloco estruturado: se muitos nomes, corta só os
        # nomes, nunca o SIGTAP_IDS (que é a fonte de verdade dos exames).
        sufixo = f" | SIGTAP_IDS:{trecho_ids}"
        espaco_nomes = max(0, 500 - len("Exames: ") - len(sufixo) - 3)
        nomes_txt = ", ".join(nomes_exames)[:espaco_nomes]
        obs_extra = f"Exames: {nomes_txt}{sufixo}"
        obj.sigtap_ids_json = trecho_ids
    if data.observacoes is not None:
        obs_limpa = data.observacoes.strip()
        if obs_extra:
            espaco_livre = max(0, 500 - len(obs_extra) - 3)
            obs_limpa = (
                f"{obs_extra} | {obs_limpa[:espaco_livre]}" if obs_limpa else obs_extra
            )
        obj.observacoes = obs_limpa[:500]
    elif obs_extra:
        obj.observacoes = obs_extra[:500]
    if data.fila_id is not None:
        obj.fila_id = data.fila_id
    tipo_informado_upd = (data.tipo_fila or "").strip()
    nome_cfg_fila = (fila_cfg_upd.nome if fila_cfg_upd else "").strip()
    if data.fila_id is not None or data.tipo_fila is not None:
        # A fila/categoria selecionada é a fonte de verdade. A especialidade
        # legada acompanha o nome canônico para não contaminar a contagem,
        # a prévia ou o teto de outro tipo de fila.
        obj.tipo_fila = nome_cfg_fila or tipo_informado_upd or obj.tipo_fila
        if nome_cfg_fila or tipo_informado_upd:
            obj.especialidade = obj.tipo_fila
    if data.unidade_saude_id is not None:
        obj.unidade_saude_id = data.unidade_saude_id

    return _finalizar_retorno_fila_psf(db, obj)


@router.post("/exames/fila-psf/agendar-lote", response_model=dict)
def agendar_fila_lote(
    data: FilaPsfAgendarLoteIn,
    db: Session = Depends(get_db),
    user=Depends(need_any_perm("lab_marcacao", "lab_agenda", acoes=("criar",))),
):
    """Marcação mensal em lote dos exames da fila para as vagas dos laboratórios conveniados."""
    from app.services.permissoes import exige_sem_retroativo
    from app.services.users import validar_acesso_tipo_fila_lab

    exige_sem_retroativo(user, getattr(data, "data_agendada", None), True)

    if data.fila_ids:
        for f_obj in db.exec(select(FilaPsf).where(FilaPsf.id.in_(data.fila_ids))).all():
            validar_acesso_tipo_fila_lab(
                db, user, fila_id=f_obj.fila_id, tipo_fila_nome=f_obj.tipo_fila
            )
    solicitacoes = agendar_lote_fila(
        db,
        fila_ids=data.fila_ids,
        laboratorio_id=data.laboratorio_id,
        data_agendada=data.data_agendada,
        hora_agendada=data.hora_agendada,
        sigtap_ids=data.sigtap_ids,
        agendado_por=(user.nome or user.username or "")[:120],
        instrucoes_transporte=data.instrucoes_transporte,
    )
    if data.enviar_whatsapp:
        try:
            from app.services.whatsapp import notificar_paciente_evento
            for s in solicitacoes:
                notificar_paciente_evento(
                    db,
                    "agendamento",
                    s,
                    instrucoes_adicionais=data.instrucoes_transporte,
                )
        except Exception:
            pass
    return {
        "ok": True,
        "total_agendados": len(solicitacoes),
        "solicitacoes_ids": [s.id for s in solicitacoes],
    }


# ---------- Pedidos Inelegíveis da Fila PSF (Óbito / Mudança de Município / Inativo) ----------
@router.get("/exames/fila-psf/pedidos-inelegiveis/analise", response_model=AnaliseFilaPsfInelegiveisOut)
def analisar_pedidos_inelegiveis_psf(
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_fila", "lab_agenda", "lab_marcacao")),
):
    """Analisa pedidos ativos na fila PSF (Laboratório) vinculados a pacientes com óbito, mudança ou inativos."""
    query = (
        select(FilaPsf, Paciente)
        .join(Paciente, FilaPsf.paciente_id == Paciente.id)
        .where(
            FilaPsf.status.in_(["na_fila", "aguardando", "agendado"]),
            or_(
                Paciente.situacao_cadastral.in_(["obito", "mudanca_municipio", "inativo"]),
                Paciente.data_obito.isnot(None),
                Paciente.motivo_situacao.ilike("%obito%"),
                Paciente.motivo_situacao.ilike("%faleceu%"),
                Paciente.motivo_situacao.ilike("%mudan%"),
            ),
        )
        .order_by(FilaPsf.data_solicitacao.desc(), FilaPsf.id.desc())
    )
    rows = db.exec(query).all()
    itens_out: list[FilaPsfInelegivelItem] = []
    tot_obito = tot_mudanca = tot_inativo = 0

    all_sids: set[int] = set()
    for f_obj, _ in rows:
        all_sids.update(_extrair_sigtap_ids_fila(f_obj))
    sigtap_nomes_map: dict[int, str] = {}
    if all_sids:
        for sp_id, sp_desc in db.exec(
            select(SigtapProcedimento.id, SigtapProcedimento.descricao).where(
                SigtapProcedimento.id.in_(all_sids)
            )
        ).all():
            if sp_id is not None:
                sigtap_nomes_map[int(sp_id)] = sp_desc or ""

    for f_obj, pac in rows:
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

        sids = _extrair_sigtap_ids_fila(f_obj)
        nomes = [sigtap_nomes_map[sid] for sid in sids if sid in sigtap_nomes_map]

        itens_out.append(
            FilaPsfInelegivelItem(
                id=f_obj.id,
                codigo_solicitacao=getattr(f_obj, "codigo_solicitacao", "") or "",
                especialidade=f_obj.especialidade or "",
                tipo_fila=getattr(f_obj, "tipo_fila", "") or "",
                unidade_psf=f_obj.unidade_psf or "",
                paciente_id=pac.id,
                paciente_nome=pac.nome,
                paciente_cpf=pac.cpf or "",
                data_solicitacao=f_obj.data_solicitacao,
                data_pedido=f_obj.data_pedido,
                situacao_cadastral=sit_label,
                motivo_situacao=mot,
                status=f_obj.status,
                exames_nomes=nomes,
            )
        )

    return AnaliseFilaPsfInelegiveisOut(
        total_pedidos=len(itens_out),
        pedidos_obito=tot_obito,
        pedidos_mudanca=tot_mudanca,
        pedidos_inativo=tot_inativo,
        pedidos=itens_out,
    )


@router.post("/exames/fila-psf/pedidos-inelegiveis/dar-baixa", response_model=dict)
def dar_baixa_pedidos_inelegiveis_psf(
    payload: BaixaFilaPsfInelegiveisIn,
    db: Session = Depends(get_db),
    ator: User = Depends(need_any_perm("lab_fila", "lab_agenda")),
):
    """Executa a baixa (cancelamento com histórico) de pedidos de pacientes inelegíveis da fila PSF."""
    conds = [
        FilaPsf.status.in_(["na_fila", "aguardando", "agendado"]),
        or_(
            Paciente.situacao_cadastral.in_(["obito", "mudanca_municipio", "inativo"]),
            Paciente.data_obito.isnot(None),
            Paciente.motivo_situacao.ilike("%obito%"),
            Paciente.motivo_situacao.ilike("%faleceu%"),
            Paciente.motivo_situacao.ilike("%mudan%"),
        ),
    ]
    if payload.ids:
        conds.append(FilaPsf.id.in_(payload.ids))

    query = select(FilaPsf, Paciente).join(Paciente, FilaPsf.paciente_id == Paciente.id).where(*conds)
    rows = db.exec(query).all()

    if not rows:
        return {"baixados": 0, "mensagem": "Nenhum pedido inelegível encontrado na Fila PSF."}

    baixados = 0
    pacs_afetados: dict[int, list[FilaPsf]] = {}

    for f_obj, pac in rows:
        sit = (pac.situacao_cadastral or ("obito" if pac.data_obito else "inativo")).strip().lower()
        f_obj.status = "cancelado"
        motivo_txt = payload.motivo or f"Baixa cadastral PSF: paciente em {sit.upper()} no cadastro/PEC"
        f_obj.justificativa = motivo_txt[:500]
        obs_atual = f_obj.observacoes or ""
        f_obj.observacoes = (f"{obs_atual} | {motivo_txt}").strip(" | ")[:500]
        db.add(f_obj)

        # Se houver solicitação mestre vinculada ainda pendente/agendada, cancela também
        solics = db.exec(
            select(SolicitacaoMestre).where(
                SolicitacaoMestre.origem_fila_id == f_obj.id,
                SolicitacaoMestre.status != "realizado",
            )
        ).all()
        for sm in solics:
            sm.status = "cancelado"
            anexar_observacao_laboratorio(sm, motivo_txt)
            db.add(sm)

        pacs_afetados.setdefault(pac.id, []).append(f_obj)
        baixados += 1

    for pac_id, lista_psf in pacs_afetados.items():
        pac_obj = db.get(Paciente, pac_id)
        sit_p = (pac_obj.situacao_cadastral if pac_obj else "INELEGIVEL") or "INELEGIVEL"
        db.add(
            PacienteHistorico(
                paciente_id=pac_id,
                tipo_evento=f"BAIXA_{sit_p.upper()}",
                motivo=f"Baixa em lote na fila PSF: paciente em {sit_p}",
                descricao=f"{len(lista_psf)} solicitação(ões) de exame PSF cancelada(s) por inelegibilidade cadastral.",
                origem="fila_psf",
                exames_baixados_qtd=len(lista_psf),
                exames_baixados_ids=",".join(str(f.id) for f in lista_psf)[:500],
                registrado_por=getattr(ator, "nome", "") or getattr(ator, "username", "Sistema"),
            )
        )

    db.commit()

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
        "mensagem": f"Baixa realizada com sucesso em {baixados} solicitação(ões) PSF com pendência cadastral.",
    }


def _cancelar_solicitacoes_vinculadas_fila(
    db: Session, fila_id: int, motivo_limpo: str, usuario_nome: str
) -> list[int]:
    """Cancela as solicitações mestre vinculadas à fila PSF, com estorno de vaga.

    Usada ao cancelar um pedido da fila já AGENDADO (ex.: paciente desistiu):
    cancela a mestre vinculada para a vaga ser liberada e o valor deixar de
    compor o consumo da verba/orçamento da competência (o consumo exclui
    mestres com status "cancelado"). Retorna os IDs efetivamente cancelados.
    Levanta 400 se alguma vinculada já foi coletada/realizada/faturada.
    """
    from sqlalchemy import text

    mestres = db.exec(
        select(SolicitacaoMestre).where(SolicitacaoMestre.origem_fila_id == fila_id)
    ).all()
    nao_cancelaveis = {"coletado", "realizado", "faturado", "concluido", "concluído"}
    for m in mestres:
        st = (getattr(m, "status", "") or "").strip().lower()
        if st in nao_cancelaveis:
            raise HTTPException(
                400,
                "Pedido já agendado não pode ser cancelado: a solicitação vinculada "
                f"está com status '{m.status}' (coletado/realizado/faturado).",
            )
    cancelados: list[int] = []
    for m in mestres:
        if (getattr(m, "status", "") or "").strip().lower() == "cancelado":
            continue
        res = db.exec(
            text(
                "UPDATE lab_solic_mestre "
                "SET status = 'cancelado' "
                "WHERE id = :mid AND status NOT IN ('cancelado', 'coletado', 'realizado', 'faturado')"
            ).bindparams(mid=m.id)
        )
        if not getattr(res, "rowcount", 0):
            continue
        liberar_vaga(
            db,
            m.laboratorio_id,
            m.data_agendada,
            origem="fila" if getattr(m, "origem_fila_id", None) else "direta",
            tipo_marcacao_id=getattr(m, "tipo_marcacao_direta_id", None),
        )
        db.expire(m)
        m_ref = db.get(SolicitacaoMestre, m.id)
        if m_ref:
            obs_extra = f"[Cancelado por {usuario_nome}: {motivo_limpo}]"
            anexar_observacao_laboratorio(m_ref, obs_extra)
            db.add(m_ref)
        cancelados.append(int(m.id))
    return cancelados


@router.delete("/exames/fila-psf/{fid}", status_code=204)
def excluir_fila(
    fid: int,
    motivo: str = Query(default="", max_length=500),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    from datetime import datetime
    from app.models.audit import AuditLog
    from app.services.users import validar_acesso_tipo_fila_lab

    obj = db.get(FilaPsf, fid)
    if not obj:
        raise HTTPException(404, "Fila não encontrada")
    validar_acesso_tipo_fila_lab(db, user, fila_id=obj.fila_id, tipo_fila_nome=obj.tipo_fila)
    # "agendado" entra nos pendentes do criador: quem lançou na fila (ou quem
    # tem gerenciar_lancamentos_terceiros, via pode_cancelar_pedido) pode
    # cancelar depois do agendamento — ex.: paciente desistiu do exame.
    pode_cancelar_pedido(
        user,
        obj,
        telas_gestao=("lab_fila", "lab_agenda"),
        telas_criador=("lab_marcacao",),
        status_pendentes_criador=frozenset({"na_fila", "aguardando", "pendente", "", "agendado"}),
    )
    if (obj.status or "").strip().lower() not in ("na_fila", "aguardando", "pendente", "", "agendado"):
        raise HTTPException(400, "Só pedidos na fila ou agendados podem ser cancelados")
    motivo_limpo = (motivo or "").strip()
    if not motivo_limpo:
        raise HTTPException(400, "Informe a justificativa do cancelamento.")
    usuario_nome = (getattr(user, "nome", "") or getattr(user, "username", "") or "Operador")[:120]
    # Pedido já agendado: cancela também a solicitação mestre vinculada
    # (estorna a vaga e retira o valor do consumo da verba da competência).
    canceladas_vinculadas = _cancelar_solicitacoes_vinculadas_fila(
        db, obj.id, motivo_limpo, usuario_nome
    )
    obs_extra = f"[Cancelado por {usuario_nome}: {motivo_limpo}]"
    obj.observacoes = (f"{obj.observacoes} | {obs_extra}" if obj.observacoes else obs_extra)[:500]
    obj.motivo_cancelamento = motivo_limpo[:500]
    obj.status = "cancelado"
    db.add(obj)
    db.add(AuditLog(
        user_id=user.id,
        user_name=usuario_nome,
        action="LAB_FILA_CANCEL",
        entity="LAB_FILA_PSF",
        entity_id=obj.id,
        details=json.dumps({
            "evento": "cancelamento_fila_psf",
            "motivo": motivo_limpo,
            "codigo_solicitacao": obj.codigo_solicitacao or "",
            "solicitacoes_canceladas": canceladas_vinculadas,
        }, ensure_ascii=False)[:2000],
        timestamp=agora_local_naive(),
    ))
    db.commit()


# ---------- Solicitações mestre + detalhe ----------
@router.get("/exames/solicitacoes", response_model=Pagina[SolicMestreOut])
def listar_mestre(
    status_auditoria: str | None = None,
    laboratorio_id: int | None = None,
    q: str | None = None,
    status: str | None = None,
    data_de: date | None = None,
    data_ate: date | None = None,
    pendencia: str | None = Query(
        default=None,
        pattern=r"^(vencidos|sem_laudo_7d|coletado_sem_laudo_7d)$",
    ),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=100000),
    db: Session = Depends(get_db),
    user=Depends(need_any_perm("lab_marcacao", "lab_agenda", "lab_recepcao")),
):
    filtros = []
    # Perfil Laboratório: restringe aos exames do seu próprio laboratório
    lab_id_efetivo = laboratorio_id
    if getattr(user, "laboratorio_id", None) and not user.is_superuser:
        lab_id_efetivo = user.laboratorio_id

    if status_auditoria:
        filtros.append(SolicitacaoMestre.status_auditoria == status_auditoria)
    if lab_id_efetivo:
        filtros.append(SolicitacaoMestre.laboratorio_id == lab_id_efetivo)
    if status:
        filtros.append(SolicitacaoMestre.status == status)
    if data_de:
        filtros.append(SolicitacaoMestre.data_agendada >= data_de)
    if data_ate:
        filtros.append(SolicitacaoMestre.data_agendada <= data_ate)
    if pendencia:
        hoje = hoje_local()
        corte_semana = hoje - timedelta(days=7)
        if pendencia == "vencidos":
            # Passou do dia agendado sem recepção e sem cancelamento.
            filtros.append(SolicitacaoMestre.data_agendada < hoje)
            filtros.append(SolicitacaoMestre.status.in_(["agendado", "solicitado"]))
        elif pendencia == "sem_laudo_7d":
            # Mais de uma semana do agendamento sem recepção e sem laudo.
            filtros.append(SolicitacaoMestre.data_agendada < corte_semana)
            filtros.append(SolicitacaoMestre.status.in_(["agendado", "solicitado"]))
            filtros.append(SolicitacaoMestre.laudo_arquivo_id.is_(None))
        elif pendencia == "coletado_sem_laudo_7d":
            # Já recepcionado/coletado, mas o laudo ainda não chegou após 7 dias.
            filtros.append(SolicitacaoMestre.data_agendada < corte_semana)
            filtros.append(SolicitacaoMestre.status.in_(["coletado", "recepcionado"]))
            filtros.append(SolicitacaoMestre.laudo_arquivo_id.is_(None))
    if q and q.strip():
        import re
        from sqlalchemy import or_
        q_clean = q.strip()
        so_num = re.sub(r"\D", "", q_clean)
        condicoes_pac = [
            ilike_sem_acento(db, Paciente.nome, q_clean),
            Paciente.cpf.ilike(f"%{q_clean}%"),
            Paciente.codigo_prontuario.ilike(f"%{q_clean}%"),
            Paciente.cns.ilike(f"%{q_clean}%"),
        ]
        if so_num and len(so_num) <= 8 and so_num.isdigit():
            val_id = int(so_num)
            condicoes_pac.append(Paciente.id == val_id)
            condicoes_pac.append(Paciente.codigo_prontuario == f"PR-{val_id:05d}")

        pacs_matching = list(
            db.exec(
                select(Paciente.id).where(or_(*condicoes_pac))
            ).all()
        )
        condicoes = [
            SolicitacaoMestre.codigo_solicitacao.ilike(f"%{q_clean}%"),
        ]
        if pacs_matching:
            condicoes.append(SolicitacaoMestre.paciente_id.in_(pacs_matching))
        if q_clean.isdigit():
            condicoes.append(SolicitacaoMestre.id == int(q_clean))
            condicoes.append(SolicitacaoMestre.paciente_id == int(q_clean))
        filtros.append(or_(*condicoes))

    base = select(SolicitacaoMestre).order_by(SolicitacaoMestre.data_agendada.desc())
    if filtros:
        base = select(SolicitacaoMestre).where(*filtros).order_by(SolicitacaoMestre.data_agendada.desc())
    total = db.exec(select(func.count()).select_from(base.subquery())).one() or 0
    meta = paginar(total, page, limit)
    rows = list(db.exec(base.offset(meta["offset"]).limit(limit)).all())
    return {
        "data": enriquecer_mestre_lote(db, rows),
        "total": total,
        "page": meta["page"],
        "pages": meta["pages"],
    }


@router.get("/exames/verificar-duplicidade", response_model=VerificarDuplicidadeLabOut)
def verificar_duplicidade_lab(
    paciente_id: int = Query(...),
    sigtap_id: int | None = Query(default=None),
    codigo_procedimento: str | None = Query(default=None),
    procedimento_nome: str | None = Query(default=None),
    sigtap_ids: str | None = Query(default=None),
    db: Session = Depends(get_db),
    user=Depends(need_any_perm("lab_marcacao", "lab_agenda", "lab_fila", "lab", "usuarios")),
):
    """Verifica em tempo real se já existe um pedido de exame de sangue ativo/pendente para o paciente com o mesmo procedimento SIGTAP."""
    _ = user
    ids_busca: set[int] = set()
    if sigtap_id:
        ids_busca.add(sigtap_id)
    if sigtap_ids:
        for sid in sigtap_ids.split(","):
            s_clean = sid.strip()
            if s_clean.isdigit():
                ids_busca.add(int(s_clean))

    cod_proc = (codigo_procedimento or "").strip()
    proc_nome = (procedimento_nome or "").strip()

    if not ids_busca and (cod_proc or proc_nome):
        sig_stmt = select(SigtapProcedimento)
        if cod_proc:
            sig_stmt = sig_stmt.where(SigtapProcedimento.codigo == cod_proc)
        elif proc_nome:
            sig_stmt = sig_stmt.where(ilike_sem_acento(db, SigtapProcedimento.descricao, proc_nome))
        sig_procs = db.exec(sig_stmt).all()
        for sp in sig_procs:
            if sp.id:
                ids_busca.add(sp.id)

    if not ids_busca and not cod_proc and not proc_nome:
        return {"duplicado": False, "pedido": None}

    # 1. Verificar em SolicitacaoMestre (agendado / coletado)
    stmt_mestre = (
        select(SolicitacaoMestre, ItemSolic, SigtapProcedimento)
        .join(ItemSolic, ItemSolic.solicitacao_id == SolicitacaoMestre.id)
        .join(SigtapProcedimento, SigtapProcedimento.id == ItemSolic.sigtap_id)
        .where(
            SolicitacaoMestre.paciente_id == paciente_id,
            SolicitacaoMestre.status.in_(["agendado", "coletado"])
        )
    )
    if ids_busca:
        stmt_mestre = stmt_mestre.where(ItemSolic.sigtap_id.in_(list(ids_busca)))
    elif cod_proc:
        stmt_mestre = stmt_mestre.where(SigtapProcedimento.codigo == cod_proc)

    mestre_match = db.exec(stmt_mestre).first()
    if mestre_match:
        m, item, sig = mestre_match
        lab = db.get(Laboratorio, m.laboratorio_id) if m.laboratorio_id else None
        dt_str = m.data_agendada.strftime("%d/%m/%Y") if m.data_agendada else ""
        hr_str = f" às {m.hora_agendada}" if m.hora_agendada else ""
        rotulo = f"Agendado p/ {dt_str}{hr_str}".strip() if m.status == "agendado" else f"Coletado em {dt_str} (Em análise)"

        return {
            "duplicado": True,
            "pedido": {
                "id": m.id,
                "tipo": "agendamento",
                "data": dt_str,
                "hora": m.hora_agendada or "07:00",
                "status": m.status,
                "status_rotulo": rotulo,
                "procedimento": f"{sig.codigo} - {sig.descricao}" if sig else "Exame Laboratorial",
                "codigo_procedimento": sig.codigo if sig else "",
                "sigtap_id": sig.id if sig else None,
                "profissional": m.medico_solicitante or "Médico da Unidade",
                "unidade": m.unidade_psf or "Unidade de Saúde",
                "laboratorio": lab.nome if lab else "Laboratório Municipal",
                # A Recepção lista as solicitações mestras (agendadas/coletadas) e
                # lê ?q=; /lab resolve para a recepção para perfis lab_fila também.
                "link_visualizacao": f"/lab?q={m.id}",
            }
        }

    # 2. Verificar em FilaPsf (status == 'na_fila')
    stmt_fila = (
        select(FilaPsf)
        .where(
            FilaPsf.paciente_id == paciente_id,
            FilaPsf.status == "na_fila"
        )
    )
    filas = list(db.exec(stmt_fila).all())
    for f in filas:
        match_fila = False
        obs = f.observacoes or ""
        # Verifica se o ID do SIGTAP consta em sigtap_ids_json ou em observacoes
        p_ids = _extrair_sigtap_ids_fila(f)
        if p_ids:
            for bid in ids_busca:
                if bid in p_ids:
                    match_fila = True
                    break

        if not match_fila:
            for bid in ids_busca:
                if f"[{bid}]" in obs or f"[{bid}," in obs or f", {bid}]" in obs or f",{bid}," in obs or f":{bid}" in obs or f'"{bid}"' in obs or f":[{bid}]" in obs or str(bid) in obs:
                    match_fila = True
                    break
        if not match_fila and cod_proc and cod_proc in obs:
            match_fila = True
        if not match_fila and proc_nome and normalizar_busca(proc_nome) in normalizar_busca(obs):
            match_fila = True

        if match_fila:
            sig_info = None
            if ids_busca:
                sig_info = db.get(SigtapProcedimento, list(ids_busca)[0])
            elif cod_proc:
                sig_info = db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == cod_proc)).first()

            dt_fila = f.data_solicitacao.strftime("%d/%m/%Y") if f.data_solicitacao else ""
            return {
                "duplicado": True,
                "pedido": {
                    "id": f.id,
                    "tipo": "fila_psf",
                    "data": dt_fila,
                    "hora": "",
                    "status": f.status,
                    "status_rotulo": f"Na Fila de Espera PSF (Solicitado em {dt_fila})",
                    "procedimento": f"{sig_info.codigo} - {sig_info.descricao}" if sig_info else (f.observacoes or "Exames de Sangue (Fila PSF)"),
                    "codigo_procedimento": sig_info.codigo if sig_info else "",
                    "sigtap_id": sig_info.id if sig_info else None,
                    "profissional": f.medico_solicitante or "Médico da Unidade",
                    "unidade": f.unidade_psf or "Unidade PSF",
                    "laboratorio": "Laboratório Municipal",
                    "link_visualizacao": f"/lab/fila?status=todos&q={f.id}",
                }
            }

    return {"duplicado": False, "pedido": None}


@router.post("/exames/solicitacoes", response_model=SolicMestreOut, status_code=201)
def criar_mestre(
    data: SolicMestreIn,
    db: Session = Depends(get_db),
    user=Depends(need_any_perm("lab_marcacao", "lab_agenda", acoes=("criar",))),
):
    from app.services.permissoes import exige_sem_retroativo

    exige_sem_retroativo(user, getattr(data, "data_agendada", None), getattr(data, "data_agendada", None) is not None)
    try:
        totais = data.itens_normalizados()
    except ValueError as e:
        raise HTTPException(400, "Erro na formatação ou validação dos dados dos itens da solicitação.")
    from app.services.users import validar_trava_psf_usuario
    uid_mestre_eff, mid_mestre_eff, mnome_mestre_eff = validar_trava_psf_usuario(
        db,
        user,
        data.unidade_saude_id,
        data.medico_id,
        data.medico_solicitante,
    )
    if not data.origem_fila_id:
        from app.services.marcacao_direta_service import validar_acesso_tipo_usuario

        if data.tipo_marcacao_direta_id:
            validar_acesso_tipo_usuario(db, user, data.tipo_marcacao_direta_id)
        else:
            # Se a Secretaria já configurou verbas, todo lançamento direto precisa
            # estar vinculado a um tipo para que o teto seja controlado.
            tem_tipos_ativos = db.exec(
                select(LabTipoMarcacaoDireta.id).where(
                    LabTipoMarcacaoDireta.ativo == True  # noqa: E712
                )
            ).first()
            if tem_tipos_ativos and not getattr(user, "is_superuser", False):
                raise HTTPException(
                    400,
                    "Selecione o tipo de marcação direta/verba mensal para concluir o lançamento. "
                    "A Secretaria de Saúde configurou verbas por tipo.",
                )
    unidade_psf_mestre = data.unidade_psf
    if uid_mestre_eff and getattr(user, "restringir_psf_unidade_medico", False):
        from app.models.cadastros_saude import UnidadeSaude
        u_obj_m = db.get(UnidadeSaude, uid_mestre_eff)
        if u_obj_m:
            unidade_psf_mestre = u_obj_m.nome
    m = criar_solicitacao_mestre(
        db,
        paciente_id=data.paciente_id,
        data_agendada=data.data_agendada,
        hora_agendada=data.hora_agendada,
        laboratorio_id=data.laboratorio_id,
        sigtap_ids=None,
        origem_fila_id=data.origem_fila_id,
        agendado_por=(user.nome or user.username or "")[:120],
        itens=totais,
        medico_id=mid_mestre_eff,
        medico_solicitante=mnome_mestre_eff or data.medico_solicitante,
        medico_cbo_codigo=getattr(data, "medico_cbo_codigo", "") or "",
        medico_cbo_descricao=getattr(data, "medico_cbo_descricao", "") or "",
        unidade_saude_id=uid_mestre_eff,
        unidade_psf=unidade_psf_mestre,
        justificativa=data.justificativa,
        tipo_marcacao_direta_id=(
            data.tipo_marcacao_direta_id if not data.origem_fila_id else None
        ),
        usuario_admin=bool(getattr(user, "is_superuser", False)),
    )
    return enriquecer_mestre(db, m)


class MedicoSolicitanteIn(BaseModel):
    nome: str = Field(min_length=2, max_length=150)
    crm: str = Field(default="", max_length=40)
    cbo_codigo: str = Field(default="", max_length=10)
    especialidade: str = Field(default="", max_length=120)
    conselho_tipo: str = Field(default="CRM", max_length=20)


@router.post("/exames/medicos-solicitantes", response_model=dict, status_code=201)
def criar_medico_solicitante_lab(
    data: MedicoSolicitanteIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "lab_agenda", "lab_marcacao", "lab_vagas", "lab_fila", "lab")),
):
    """Cadastro rápido de médico solicitante para o fluxo de lote laboratorial."""
    nome = data.nome.strip()
    existente = db.exec(
        select(Medico).where(func.lower(Medico.nome) == nome.lower())
    ).first()
    if existente:
        return {"id": existente.id, "nome": existente.nome, "existente": True}
    obj = Medico(
        nome=nome,
        crm=data.crm.strip(),
        cbo_codigo=data.cbo_codigo.strip(),
        especialidade=data.especialidade.strip(),
        conselho_tipo=(data.conselho_tipo or "CRM").strip().upper(),
        ativo=True,
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return {"id": obj.id, "nome": obj.nome, "existente": False}


@router.get("/exames/solicitacoes/{mid}", response_model=SolicMestreOut)
def obter_mestre(
    mid: int,
    db: Session = Depends(get_db),
    user=Depends(need_any_perm("lab_marcacao", "lab_agenda", "lab_recepcao")),
):
    m = db.get(SolicitacaoMestre, mid)
    if not m:
        raise HTTPException(404, "Solicitação não encontrada")
    if getattr(user, "laboratorio_id", None) and not user.is_superuser:
        if m.laboratorio_id != user.laboratorio_id:
            raise HTTPException(403, "Acesso não autorizado para exames de outro laboratório")
    return enriquecer_mestre(db, m)


@router.delete("/exames/solicitacoes/{mid}", status_code=204)
def cancelar_solicitacao(
    mid: int,
    motivo: str = Query(default="", max_length=500),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    from datetime import datetime
    from sqlalchemy import text
    from app.models.audit import AuditLog

    m = db.get(SolicitacaoMestre, mid)
    if not m:
        raise HTTPException(404, "Solicitação não encontrada")
    pode_cancelar_pedido(
        user,
        m,
        telas_gestao=("lab_marcacao", "lab_agenda", "lab_recepcao", "usuarios"),
        telas_criador=("lab_fila",),
        status_pendentes_criador=frozenset({"agendado", "aguardando", "pendente", ""}),
    )

    motivo_limpo = (motivo or "").strip()
    if not motivo_limpo:
        raise HTTPException(400, "Informe a justificativa do cancelamento.")
    usuario_nome = (getattr(user, "nome", "") or getattr(user, "username", "") or "Operador")[:120]

    # Transição atômica de status no banco para evitar race condition / decremento duplo
    res = db.exec(
        text(
            "UPDATE lab_solic_mestre "
            "SET status = 'cancelado' "
            "WHERE id = :mid AND status NOT IN ('cancelado', 'coletado', 'realizado', 'faturado')"
        ).bindparams(mid=mid)
    )
    rowcount = getattr(res, "rowcount", 0)
    if rowcount > 0:
        # Se cancelou nesta chamada, abate atômica e seguramente a vaga ocupada
        liberar_vaga(
            db,
            m.laboratorio_id,
            m.data_agendada,
            origem="fila" if m.origem_fila_id else "direta",
            tipo_marcacao_id=m.tipo_marcacao_direta_id,
        )
        if m.origem_fila_id:
            fila = db.get(FilaPsf, m.origem_fila_id)
            if fila:
                fila.status = "cancelado"
                if motivo_limpo:
                    fila.motivo_cancelamento = motivo_limpo[:500]
                db.add(fila)
        db.expire(m)
        m_ref = db.get(SolicitacaoMestre, mid)
        if m_ref:
            obs_extra = f"[Cancelado por {usuario_nome}: {motivo_limpo}]"
            anexar_observacao_laboratorio(m_ref, obs_extra)
            db.add(m_ref)
        db.add(AuditLog(
            user_id=user.id,
            user_name=usuario_nome,
            action="LAB_SOLIC_CANCEL",
            entity="LAB_SOLIC_MESTRE",
            entity_id=mid,
            details=json.dumps({
                "evento": "cancelamento_solicitacao_lab",
                "motivo": motivo_limpo,
                "codigo_solicitacao": m.codigo_solicitacao or "",
            }, ensure_ascii=False)[:2000],
            timestamp=agora_local_naive(),
        ))
        db.commit()
    return None


@router.patch("/exames/solicitacoes/{mid}/transferir", response_model=SolicMestreOut)
def transferir_agendamento(
    mid: int,
    data: SolicMestreTransferirIn,
    db: Session = Depends(get_db),
    ator=Depends(need_any_perm("lab_agenda", "lab_fila", "lab_orcamento", acoes=("editar",))),
):
    """Transfere uma solicitação já agendada para outra data e/ou laboratório com remanejamento de vaga."""
    mestre = db.get(SolicitacaoMestre, mid)
    if not mestre:
        raise HTTPException(404, "Agendamento não encontrado.")
    if mestre.status in ("cancelado", "coletado", "realizado"):
        raise HTTPException(400, f"Não é possível transferir um agendamento com status '{mestre.status}'.")

    hoje = hoje_local()
    if data.nova_data < hoje:
        raise HTTPException(400, "A nova data de agendamento não pode ser retroativa.")

    novo_lab_id = data.novo_laboratorio_id or mestre.laboratorio_id
    lab = db.get(Laboratorio, novo_lab_id)
    if not lab or not lab.ativo:
        raise HTTPException(400, "Laboratório inválido ou inativo.")

    # Verifica feriado na nova data
    feriado = db.exec(
        select(LabFeriadoBloqueio).where(
            LabFeriadoBloqueio.data == data.nova_data,
            LabFeriadoBloqueio.bloquear_agendamento == True,  # noqa: E712
            or_(
                LabFeriadoBloqueio.laboratorio_id == None,  # noqa: E711
                LabFeriadoBloqueio.laboratorio_id == novo_lab_id,
            ),
        )
    ).first()
    if feriado:
        raise HTTPException(400, f"A data {data.nova_data.strftime('%d/%m/%Y')} está bloqueada na agenda: {feriado.descricao}")

    competencia_transferencia = ""
    if mestre.tipo_marcacao_direta_id and not mestre.origem_fila_id:
        from app.services.marcacao_direta_service import (
            alertar_se_limite_atingido,
            competencia_de,
            validar_lancamento_direto,
            valor_total_solicitacao,
        )

        validar_lancamento_direto(
            db,
            tipo_marcacao_id=mestre.tipo_marcacao_direta_id,
            laboratorio_id=novo_lab_id,
            data_agendada=data.nova_data,
            valor_novo=valor_total_solicitacao(db, mid),
            usuario_nome=getattr(ator, "nome", "") or getattr(ator, "username", "") or "",
            excluir_solicitacao_id=mid,
            usuario_admin=bool(getattr(ator, "is_superuser", False)),
        )
        competencia_transferencia = competencia_de(data.nova_data)

    # Libera vaga antiga (na cota do tipo, quando direta) e ocupa a nova
    # respeitando a mesma origem e a cota do tipo; sem vaga livre no destino
    # a transferência é recusada e a liberação é desfeita.
    origem_transferencia = "fila" if mestre.origem_fila_id else "direta"
    vaga_nova = db.exec(
        select(VagaLab).where(VagaLab.laboratorio_id == novo_lab_id, VagaLab.data == data.nova_data)
    ).first()
    liberar_vaga(
        db,
        mestre.laboratorio_id,
        mestre.data_agendada,
        origem=origem_transferencia,
        tipo_marcacao_id=mestre.tipo_marcacao_direta_id,
    )
    ocupar_destino = bool(vaga_nova) and (
        origem_transferencia == "direta" or (vaga_nova.vagas_fila_totais or 0) > 0
    )
    if ocupar_destino:
        try:
            ocupar_vaga(
                db,
                vaga_nova.id,
                origem=origem_transferencia,
                tipo_marcacao_id=mestre.tipo_marcacao_direta_id,
            )
        except HTTPException:
            db.rollback()
            raise

    # Atualiza dados do mestre
    mestre.data_agendada = data.nova_data
    mestre.laboratorio_id = novo_lab_id
    mestre.status = "agendado"
    if data.motivo:
        usuario_nome = getattr(ator, "nome", "") or getattr(ator, "username", "") or "Operador"
        obs_extra = f"[Transferido para {data.nova_data.strftime('%d/%m/%Y')} por {usuario_nome}: {data.motivo.strip()}]"
        anexar_observacao_laboratorio(mestre, obs_extra)

    db.add(mestre)
    db.commit()
    db.refresh(mestre)
    if mestre.tipo_marcacao_direta_id and competencia_transferencia:
        try:
            alertar_se_limite_atingido(
                db,
                tipo_marcacao_id=mestre.tipo_marcacao_direta_id,
                laboratorio_id=mestre.laboratorio_id,
                competencia=competencia_transferencia,
            )
        except Exception:
            db.rollback()
    return enriquecer_mestre(db, mestre)


@router.patch("/exames/solicitacoes/{mid}/status", response_model=SolicMestreOut)
def alterar_status_agendamento(
    mid: int,
    data: SolicMestreStatusIn,
    db: Session = Depends(get_db),
    ator: User = Depends(get_current_user),
):
    """Permite desativar, reativar ou cancelar agendamento (ex: falta do paciente, erro de digitação) com estorno seguro de vagas."""
    mestre = db.get(SolicitacaoMestre, mid)
    if not mestre:
        raise HTTPException(404, "Agendamento não encontrado.")

    status_antigo = (mestre.status or "").strip().lower()
    eh_admin = bool(getattr(ator, "is_superuser", False))
    cancelamento_admin_realizado = False
    if data.status in ("cancelado", "desativado"):
        if status_antigo == "realizado":
            # Cancelamento de pedido já REALIZADO (com laudo emitido) é ação
            # sensível e exclusiva de administrador. Exige justificativa
            # detalhada e fica registrada na auditoria/prontuário.
            if not eh_admin:
                raise HTTPException(
                    403,
                    "Somente administradores podem cancelar um pedido já realizado.",
                )
            if data.status != "cancelado":
                raise HTTPException(
                    400,
                    "Pedido já realizado só pode ser cancelado (status 'cancelado').",
                )
            if len((data.observacao or "").strip()) < 10:
                raise HTTPException(
                    400,
                    "Informe uma justificativa detalhada (mínimo 10 caracteres) "
                    "para cancelar um pedido já realizado.",
                )
            cancelamento_admin_realizado = True
        else:
            # A recepção do laboratório pode cancelar um pedido "coletado" por
            # engano/desistência ANTES de existir laudo ou resultado. Depois de
            # emitido o laudo/resultado, o cancelamento continua bloqueado.
            status_nao_cancelaveis = STATUS_NAO_CANCELAVEIS
            if status_antigo in ("coletado", "recepcionado"):
                if getattr(mestre, "laudo_arquivo_id", None) or getattr(mestre, "resultado_em", None):
                    raise HTTPException(
                        400,
                        "Não é permitido cancelar pedido que já possui laudo ou resultado registrado.",
                    )
                status_nao_cancelaveis = STATUS_NAO_CANCELAVEIS - {"coletado"}
            pode_cancelar_pedido(
                ator,
                mestre,
                telas_gestao=("lab_agenda", "lab_fila", "lab_orcamento", "lab_recepcao", "lab_marcacao"),
                status_pendentes_criador=frozenset({"agendado", "aguardando", "pendente", ""}),
                status_nao_cancelaveis=status_nao_cancelaveis,
            )
    else:
        if not bool(getattr(ator, "is_superuser", False)) and not any(
            tem_tela(ator, t) and tem_acao(ator, t, "editar")
            for t in ("lab_agenda", "lab_fila", "lab_orcamento", "lab_recepcao", "lab_marcacao")
        ):
            raise HTTPException(403, "Sem acesso")
        if getattr(ator, "laboratorio_id", None) and not ator.is_superuser:
            if mestre.laboratorio_id != ator.laboratorio_id:
                raise HTTPException(403, "Acesso não autorizado para solicitações de outro laboratório.")

    if status_antigo == data.status:
        return enriquecer_mestre(db, mestre)

    # Reativação também consome verba direta: confere o teto da competência.
    if (
        data.status == "agendado"
        and status_antigo in ("cancelado", "desativado")
        and mestre.tipo_marcacao_direta_id
        and not mestre.origem_fila_id
    ):
        from app.services.marcacao_direta_service import (
            validar_lancamento_direto,
            valor_total_solicitacao,
        )

        validar_lancamento_direto(
            db,
            tipo_marcacao_id=mestre.tipo_marcacao_direta_id,
            laboratorio_id=mestre.laboratorio_id,
            data_agendada=mestre.data_agendada,
            valor_novo=valor_total_solicitacao(db, mestre.id),
            usuario_nome=getattr(ator, "nome", "") or getattr(ator, "username", "") or "",
            excluir_solicitacao_id=mestre.id,
            usuario_admin=bool(getattr(ator, "is_superuser", False)),
        )

    origem_status = "fila" if mestre.origem_fila_id else "direta"
    laudo_anterior_id = getattr(mestre, "laudo_arquivo_id", None) if cancelamento_admin_realizado else None
    if data.status in ("cancelado", "desativado") and status_antigo in (
        "agendado",
        "coletado",
        "recepcionado",
        "realizado",
    ):
        liberar_vaga(
            db,
            mestre.laboratorio_id,
            mestre.data_agendada,
            origem=origem_status,
            tipo_marcacao_id=mestre.tipo_marcacao_direta_id,
        )
        if status_antigo in ("coletado", "recepcionado", "realizado"):
            mestre.coletado_em = None
            mestre.coletado_por = ""
    if cancelamento_admin_realizado:
        # Desvincula o laudo do prontuário/faturamento e mantém o arquivo em
        # histórico para auditoria. O pedido cancelado deixa de contar como
        # realizado e não pode mais ser baixado pelo link público.
        mestre.laudo_arquivo_id = None
        mestre.resultado_em = None
        mestre.status_auditoria = "cancelado_administrativo"
    if mestre.origem_fila_id and data.status == "cancelado":
        fila = db.get(FilaPsf, mestre.origem_fila_id)
        if fila:
            fila.status = "cancelado"
            db.add(fila)
    elif data.status == "agendado" and status_antigo in ("cancelado", "desativado"):
        vaga_reativacao = db.exec(
            select(VagaLab).where(
                VagaLab.laboratorio_id == mestre.laboratorio_id,
                VagaLab.data == mestre.data_agendada,
            )
        ).first()
        if vaga_reativacao and (
            origem_status == "direta" or (vaga_reativacao.vagas_fila_totais or 0) > 0
        ):
            try:
                ocupar_vaga(
                    db,
                    vaga_reativacao.id,
                    origem=origem_status,
                    tipo_marcacao_id=mestre.tipo_marcacao_direta_id,
                )
            except HTTPException:
                db.rollback()
                raise

    mestre.status = data.status
    motivo_txt = (data.motivo or "").strip()
    observacao_txt = (getattr(data, "observacao", "") or "").strip()
    usuario_nome = getattr(ator, "nome", "") or getattr(ator, "username", "") or "Operador"
    detalhe_cancelamento = ""
    if motivo_txt or observacao_txt:
        if data.status == "cancelado":
            rotulo_motivo = {
                "paciente_faltou": "Paciente faltou (não compareceu para a coleta)",
                "erro_digitacao": "Erro de digitação / agendamento incorreto",
                "desistencia": "Desistência do paciente",
                "cancelamento_administrativo": "Cancelamento administrativo (pedido realizado por engano)",
                "outro": "Outro motivo administrativo ou clínico",
            }.get(motivo_txt, motivo_txt)
        else:
            rotulo_motivo = motivo_txt
        detalhe = rotulo_motivo
        if observacao_txt:
            detalhe = f"{detalhe} — {observacao_txt}" if detalhe else observacao_txt
        detalhe_cancelamento = detalhe
        obs_extra = f"[Status alterado para {data.status} por {usuario_nome}: {detalhe}]"
        anexar_observacao_laboratorio(mestre, obs_extra)

    if cancelamento_admin_realizado:
        from app.models.audit import AuditLog

        codigo_solic = (mestre.codigo_solicitacao or "").strip() or f"#{mestre.id}"
        agora = agora_local_naive()
        db.add(
            AuditLog(
                user_id=getattr(ator, "id", None),
                user_name=usuario_nome[:120],
                action="LAB_SOLIC_CANCEL_ADMIN",
                entity="LAB_SOLIC_MESTRE",
                entity_id=mestre.id,
                details=json.dumps(
                    {
                        "evento": "cancelamento_admin_pedido_realizado",
                        "codigo_solicitacao": codigo_solic,
                        "status_anterior": status_antigo,
                        "laudo_arquivo_id": laudo_anterior_id,
                        "motivo": motivo_txt,
                        "observacao": observacao_txt,
                        "paciente_id": mestre.paciente_id,
                    },
                    ensure_ascii=False,
                )[:2000],
                timestamp=agora,
            )
        )
        db.add(
            PacienteHistorico(
                paciente_id=mestre.paciente_id,
                tipo_evento="LAUDO_EXAME_CANCELADO_ADMIN",
                motivo="Cancelamento administrativo de pedido realizado",
                descricao=(
                    f"Pedido {codigo_solic} cancelado administrativamente por {usuario_nome}. "
                    f"Justificativa: {detalhe_cancelamento}. O laudo foi desvinculado do "
                    "prontuário/faturamento por ter sido anexado indevidamente."
                )[:1000],
                origem="laboratorio_laudo",
                exames_baixados_qtd=0,
                exames_baixados_ids=codigo_solic[:500],
                registrado_por=usuario_nome[:120],
                registrado_em=agora,
            )
        )

    db.add(mestre)
    db.commit()
    db.refresh(mestre)
    if (
        data.status == "agendado"
        and mestre.tipo_marcacao_direta_id
        and not mestre.origem_fila_id
    ):
        try:
            from app.services.marcacao_direta_service import (
                alertar_se_limite_atingido,
                competencia_de,
            )

            alertar_se_limite_atingido(
                db,
                tipo_marcacao_id=mestre.tipo_marcacao_direta_id,
                laboratorio_id=mestre.laboratorio_id,
                competencia=competencia_de(mestre.data_agendada),
            )
        except Exception:
            db.rollback()
    return enriquecer_mestre(db, mestre)


@router.put("/exames/solicitacoes/{mid}/editar", response_model=SolicMestreOut)
def api_editar_pedido_exames(
    mid: int,
    data: SolicMestreEditarIn,
    db: Session = Depends(get_db),
    ator=Depends(need_any_perm("lab_marcacao", "lab_agenda", "lab_fila", acoes=("editar", "criar"))),
):
    """Permite editar os procedimentos, exames e dados de um pedido já marcado."""
    usuario_nome = getattr(ator, "nome", "") or getattr(ator, "username", "") or "Operador"
    try:
        novos_totais = data.itens_normalizados()
    except ValueError as e:
        raise HTTPException(400, str(e))

    return editar_pedido_exames(
        db,
        solicitacao_id=mid,
        itens_novos=novos_totais,
        medico_id=data.medico_id,
        medico_nome=data.medico_solicitante,
        unidade_id=data.unidade_saude_id,
        unidade_nome=data.unidade_psf,
        justificativa=data.justificativa,
        hora_agendada=data.hora_agendada,
        usuario_nome=usuario_nome,
        usuario_admin=bool(getattr(ator, "is_superuser", False)),
    )


@router.post("/exames/solicitacoes/{mid}/itens/{item_id}/remover", response_model=SolicMestreOut)
def api_remover_item_solicitacao(
    mid: int,
    item_id: int,
    data: SolicItemRemoverIn,
    db: Session = Depends(get_db),
    # Sem exigir a ação "editar": o usuário do laboratório com acesso à tela
    # já podia pedir ajuste; exigir "editar" retornava 403 só nesta remoção.
    ator=Depends(need_any_perm("lab_recepcao", "lab_agenda", "lab_marcacao")),
):
    """Laboratório remove o exame na hora, com justificativa técnica (ex: amostra não trazida/colhida), sem aguardar a Secretaria."""
    mestre = db.get(SolicitacaoMestre, mid)
    if not mestre:
        raise HTTPException(404, "Solicitação não encontrada.")

    if getattr(ator, "laboratorio_id", None) and not ator.is_superuser:
        if mestre.laboratorio_id != ator.laboratorio_id:
            raise HTTPException(403, "Acesso não autorizado para solicitações de outro laboratório.")

    usuario_nome = getattr(ator, "nome", "") or getattr(ator, "username", "") or "Laboratório"
    return remover_item_solicitacao(
        db,
        solicitacao_id=mid,
        item_id=item_id,
        justificativa=data.justificativa,
        usuario_nome=usuario_nome,
    )


@router.get("/exames/solicitacoes/{mid}/comprovante", response_model=ComprovanteExameOut)
def emitir_comprovante(
    mid: int,
    db: Session = Depends(get_db),
    user=Depends(need_any_perm("lab_marcacao", "lab_agenda", "lab_recepcao", "lab_fila")),
):
    """Emite o comprovante oficial de agendamento com horários e orientações de preparo."""
    m = db.get(SolicitacaoMestre, mid)
    if not m:
        raise HTTPException(404, "Solicitação não encontrada")
    if getattr(user, "laboratorio_id", None) and not user.is_superuser:
        if m.laboratorio_id != user.laboratorio_id:
            raise HTTPException(403, "Acesso não autorizado para exames de outro laboratório")
    return gerar_comprovante_agendamento(db, mid)


@router.post("/exames/solicitacoes/{mid}/recepcionar", response_model=SolicMestreOut)
def marcar_recepcao(
    mid: int,
    db: Session = Depends(get_db),
    user=Depends(need_any_perm("lab_recepcao", "lab_audit", "lab_marcacao")),
):
    """Laboratório valida a chegada do paciente e marca como Recepcionado / Coletado."""
    m = db.get(SolicitacaoMestre, mid)
    if not m:
        raise HTTPException(404, "Solicitação não encontrada")
    if getattr(user, "laboratorio_id", None) and not user.is_superuser:
        if m.laboratorio_id != user.laboratorio_id:
            raise HTTPException(403, "Acesso não autorizado para exames de outro laboratório")
    m = recepcionar_coleta(db, mid, user.nome or user.username)
    return enriquecer_mestre(db, m)


def _pedido_ajuste_out(db: Session, a: LabPedidoAjuste) -> PedidoAjusteOut:
    """Serializa o pedido de ajuste já com o antes/depois dos exames."""
    payload = parse_payload_ajuste(a.itens_propostos)
    m = db.get(SolicitacaoMestre, a.solicitacao_id)
    pac = db.get(Paciente, m.paciente_id) if m else None
    lab = db.get(Laboratorio, a.laboratorio_id)
    antes = payload["antes"] or snapshot_itens_pedido(db, a.solicitacao_id)
    depois = payload["depois"] or antes
    return PedidoAjusteOut(
        id=a.id,
        solicitacao_id=a.solicitacao_id,
        laboratorio_id=a.laboratorio_id,
        laboratorio_nome=lab.nome if lab else "?",
        paciente_nome=pac.nome if pac else "?",
        tipo_ajuste=a.tipo_ajuste,
        justificativa=a.justificativa,
        itens_propostos=payload["alteracoes"] + payload["informativos"],
        itens_atuais=antes,
        itens_finais=depois,
        status=a.status,
        solicitado_por=a.solicitado_por,
        resposta_secretaria=a.resposta_secretaria,
        analisado_por=a.analisado_por,
        created_at=a.created_at,
        analisado_em=a.analisado_em,
    )


@router.post("/exames/solicitacoes/{mid}/pedir-ajuste", response_model=PedidoAjusteOut)
def solicitar_ajuste(
    mid: int,
    data: PedidoAjusteIn,
    db: Session = Depends(get_db),
    user=Depends(need_any_perm("lab_recepcao", "lab_audit", "lab_marcacao")),
):
    """Laboratório altera os exames do pedido (aplicação imediata registrada no pedido).

    Sem alteração concreta de exames (apenas informativo), segue para análise
    da Secretaria como antes.
    """
    m = db.get(SolicitacaoMestre, mid)
    if not m:
        raise HTTPException(404, "Solicitação não encontrada")
    lab_id = m.laboratorio_id
    if getattr(user, "laboratorio_id", None) and not user.is_superuser:
        if m.laboratorio_id != user.laboratorio_id:
            raise HTTPException(403, "Acesso não autorizado para exames de outro laboratório")
        lab_id = user.laboratorio_id
    ajuste = pedir_ajuste_laboratorio(
        db,
        mestre_id=mid,
        laboratorio_id=lab_id,
        tipo_ajuste=data.tipo_ajuste,
        justificativa=data.justificativa,
        itens_propostos=data.itens_propostos,
        solicitado_por=user.nome or user.username,
    )
    return _pedido_ajuste_out(db, ajuste)


@router.get("/exames/pedidos-ajuste", response_model=list[PedidoAjusteOut])
def listar_pedidos_ajuste(
    status: str | None = None,
    laboratorio_id: int | None = None,
    db: Session = Depends(get_db),
    user=Depends(need_any_perm("lab_audit", "lab_marcacao", "lab_recepcao")),
):
    """Lista pedidos de ajuste submetidos por laboratórios conveniados."""
    filtros = []
    if getattr(user, "laboratorio_id", None) and not user.is_superuser:
        filtros.append(LabPedidoAjuste.laboratorio_id == user.laboratorio_id)
    elif laboratorio_id:
        filtros.append(LabPedidoAjuste.laboratorio_id == laboratorio_id)

    if status:
        filtros.append(LabPedidoAjuste.status == status)

    query = select(LabPedidoAjuste).order_by(LabPedidoAjuste.created_at.desc())
    if filtros:
        query = query.where(*filtros)

    rows = list(db.exec(query).all())
    return [_pedido_ajuste_out(db, a) for a in rows]


@router.post("/exames/pedidos-ajuste/{aid}/analisar", response_model=PedidoAjusteOut)
def responder_ajuste(
    aid: int,
    data: RespostaAjusteIn,
    db: Session = Depends(get_db),
    user=Depends(need_perm("lab_audit", "editar")),
):
    """Secretaria analisa, autoriza ou rejeita o pedido de ajuste do laboratório."""
    ajuste = analisar_pedido_ajuste(
        db,
        ajuste_id=aid,
        aprovado=data.aprovado,
        resposta=data.resposta,
        user_nome=user.nome or user.username,
        itens_finais=data.itens_finais,
    )

    # Avisa o laboratório no sino do sistema (não bloqueia a análise).
    try:
        from app.services.notificacoes_service import notificar_ajuste_pedido

        mestre = db.get(SolicitacaoMestre, ajuste.solicitacao_id)
        paciente = db.get(Paciente, mestre.paciente_id) if mestre else None
        lab = db.get(Laboratorio, ajuste.laboratorio_id) if ajuste.laboratorio_id else None
        notificar_ajuste_pedido(
            db,
            solicitacao_id=ajuste.solicitacao_id,
            laboratorio_id=ajuste.laboratorio_id,
            paciente_nome=paciente.nome if paciente else "",
            laboratorio_nome=lab.nome if lab else "",
            aprovado=data.aprovado,
            resposta=data.resposta or "",
            analista=user.nome or user.username,
        )
        db.commit()
    except Exception:
        db.rollback()
        _log.warning("Falha ao notificar o laboratório sobre o ajuste %s", aid, exc_info=True)

    return _pedido_ajuste_out(db, ajuste)


@router.get("/exames/bpa/consolidado", response_model=BpaResumoOut)
def obter_bpa_consolidado(
    competencia: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    db: Session = Depends(get_db),
    _=Depends(need_perm("lab_faturamento")),
):
    """Consolida produção de exames coletados/realizados para o faturamento BPA."""
    return consolidar_bpa_laboratorial(db, competencia)


@router.get("/exames/bpa/exportar-csv")
def exportar_bpa_csv(
    competencia: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    db: Session = Depends(get_db),
    _=Depends(need_perm("lab_faturamento")),
):
    from fastapi.responses import Response

    resumo = consolidar_bpa_laboratorial(db, competencia)
    linhas = ["codigo,procedimento,quantidade,valor_unitario,valor_total,instrumento"]
    for it in resumo["itens"]:
        linhas.append(f"{it['codigo']},\"{it['descricao']}\",{it['quantidade']},{it['valor_unitario']:.2f},{it['valor_total']:.2f},{it['instrumento']}")
    csv_str = "\n".join(linhas) + "\n"
    return Response(
        content=csv_str,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=bpa_consolidado_{competencia}.csv"},
    )


# ---------- Auditoria ----------
@router.get("/exames/auditoria", response_model=Pagina[SolicMestreOut])
def listar_auditoria(
    status_auditoria: str | None = None,
    laboratorio_id: int | None = None,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=100000),
    db: Session = Depends(get_db),
    user=Depends(need_any_perm("lab_audit", "lab_recepcao")),
):
    filtros = []
    lab_id_efetivo = laboratorio_id
    if getattr(user, "laboratorio_id", None) and not user.is_superuser:
        lab_id_efetivo = user.laboratorio_id

    if status_auditoria:
        filtros.append(SolicitacaoMestre.status_auditoria == status_auditoria)
    if lab_id_efetivo:
        filtros.append(SolicitacaoMestre.laboratorio_id == lab_id_efetivo)
    # Pedido cancelado não tem mais o que conferir: sai da fila de conferência.
    filtros.append(SolicitacaoMestre.status != "cancelado")

    base = select(SolicitacaoMestre).order_by(SolicitacaoMestre.data_agendada.desc())
    if filtros:
        base = select(SolicitacaoMestre).where(*filtros).order_by(SolicitacaoMestre.data_agendada.desc())
    total = db.exec(select(func.count()).select_from(base.subquery())).one() or 0
    meta = paginar(total, page, limit)
    rows = list(db.exec(base.offset(meta["offset"]).limit(limit)).all())
    return {
        "data": enriquecer_mestre_lote(db, rows),
        "total": total,
        "page": meta["page"],
        "pages": meta["pages"],
    }


@router.put("/exames/auditoria/{mid}", response_model=SolicMestreOut)
def auditar(
    mid: int,
    data: AuditoriaIn,
    db: Session = Depends(get_db),
    _=Depends(need_perm("lab_audit", "editar")),
):
    m = auditar_mestre(
        db,
        mestre_id=mid,
        status_auditoria=data.status_auditoria,
        observacao=data.observacao,
        itens=[{"item_id": i.item_id, "status": i.status, "obs": i.obs} for i in data.itens],
    )
    return enriquecer_mestre(db, m)


@router.post("/exames/auditoria/{mid}/solicitar-autorizacao", response_model=SolicMestreOut)
def solicitar_autorizacao(
    mid: int, db: Session = Depends(get_db), _=Depends(need_perm("lab_audit", "criar"))
):
    m = db.get(SolicitacaoMestre, mid)
    if not m:
        raise HTTPException(404, "Solicitação não encontrada")
    m.status_auditoria = "aguardando_autorizacao_sec"
    db.add(m)
    db.commit()
    db.refresh(m)
    return enriquecer_mestre(db, m)


# ---------- Exportação XLSX ----------
@router.get("/exames/fila-psf/exportar")
def exportar_fila_psf(
    status_: str | None = Query(default=None, alias="status"),
    unidade: str = "",
    prioridade: str = Query(default=""),
    data_de: str | None = None,
    data_ate: str | None = None,
    q: str = "",
    ids: str | None = Query(default=None),
    db: Session = Depends(get_db),
    ator=Depends(need_any_perm("lab_fila", "lab_agenda")),
):
    """Fila do PSF em XLSX respeitando os filtros ativos e seleção de registros."""
    from app.services.export_xlsx import resposta_xlsx
    from app.core.audit import registrar_log_exportacao

    ids_set: set[int] = set()
    filtros = []
    from app.services.users import (
        condicao_filtro_tipos_fila,
        tipos_fila_lab_autorizados_usuario,
    )

    cond_rbac_lab = condicao_filtro_tipos_fila(
        db,
        tipos_fila_lab_autorizados_usuario(db, ator),
        FilaPsf.fila_id,
        FilaPsf.tipo_fila,
    )
    if cond_rbac_lab is not None:
        filtros.append(cond_rbac_lab)
    st_val = status_ if isinstance(status_, str) else None
    unid_val = unidade.strip() if isinstance(unidade, str) else ""
    prio_val = prioridade.strip().lower() if isinstance(prioridade, str) else ""
    ids_str = ids if isinstance(ids, str) else None

    if st_val and st_val.strip() and st_val != "todos":
        filtros.append(FilaPsf.status == st_val.strip())
    if unid_val and unid_val != "todas":
        filtros.append(ilike_sem_acento(db, FilaPsf.unidade_psf, unid_val))
    if prio_val and prio_val != "todos":
        filtros.append(FilaPsf.prioridade == prio_val)
    if data_de and str(data_de).strip():
        try:
            d_de = date.fromisoformat(str(data_de).strip())
            filtros.append(FilaPsf.data_solicitacao >= d_de)
        except ValueError:
            pass
    if data_ate and str(data_ate).strip():
        try:
            d_ate = date.fromisoformat(str(data_ate).strip())
            filtros.append(FilaPsf.data_solicitacao <= d_ate)
        except ValueError:
            pass
    if ids_str and ids_str.strip():
        ids_set = {int(x.strip()) for x in ids_str.split(",") if x.strip().isdigit()}
        if ids_set:
            filtros.append(FilaPsf.id.in_(ids_set))

    base = select(FilaPsf, Paciente).join(Paciente, FilaPsf.paciente_id == Paciente.id, isouter=True)

    if q and str(q).strip():
        filtros.append(_filtro_busca_fila_psf(db, q))

    if filtros:
        base = base.where(*filtros)

    base = base.order_by(FilaPsf.data_solicitacao.desc(), FilaPsf.id.desc())

    linhas = []
    for o, pac in db.exec(base.limit(20000)).all():
        obs = o.observacoes or ""
        exames_str = "—"
        if "Exames:" in obs:
            try:
                exames_str = obs.split("Exames:")[1].split("|")[0].strip() or "—"
            except Exception:
                pass
        prontuario = getattr(pac, "codigo_prontuario", "") or (gerar_prontuario_aleatorio(pac_id=pac.id) if pac and pac.id else "")
        linhas.append({
            "paciente": pac.nome if pac else "?",
            "cpf": getattr(pac, "cpf", "") or "",
            "prontuario": prontuario,
            "data": o.data_solicitacao,
            "unidade": o.unidade_psf or "",
            "medico": o.medico_solicitante or "",
            "exames": exames_str,
            "status": o.status,
            "justificativa": o.justificativa or "",
            "obs": limpar_observacoes_fila(obs),
        })

    titulo_relatorio = "Fila de Exames de Sangue (PSF)" if not ids_set else f"Fila de Exames — {len(linhas)} selecionado(s)"

    registrar_log_exportacao(
        modulo="lab_fila",
        titulo=titulo_relatorio,
        usuario_id=ator.id,
        usuario_nome=getattr(ator, "nome", "") or getattr(ator, "username", ""),
        total_linhas=len(linhas),
        filtros={
            "status": status_,
            "unidade": unidade,
            "data_de": data_de,
            "data_ate": data_ate,
            "q": q,
            "ids_selecionados": list(ids_set) if ids_set else None,
        },
    )

    return resposta_xlsx(
        titulo_relatorio, getattr(ator, "nome", "") or getattr(ator, "username", ""),
        [
            {"chave": "data", "rotulo": "Data Pedido", "largura": 14, "formato": "data"},
            {"chave": "paciente", "rotulo": "Nome do Paciente", "largura": 32},
            {"chave": "cpf", "rotulo": "CPF", "largura": 16},
            {"chave": "prontuario", "rotulo": "Prontuário", "largura": 14},
            {"chave": "unidade", "rotulo": "PSF / Origem", "largura": 24},
            {"chave": "medico", "rotulo": "Médico Requisitante", "largura": 28},
            {"chave": "exames", "rotulo": "Exames Solicitados", "largura": 35},
            {"chave": "justificativa", "rotulo": "Justificativa Clínica", "largura": 35},
            {"chave": "status", "rotulo": "Status", "largura": 14},
            {"chave": "obs", "rotulo": "Observações", "largura": 30},
        ],
        linhas, "fila_exames_sangue",
    )


# ==============================================================================
# REL / RNDS — dados estruturados (IG REL v1.0.0)
# ==============================================================================


def _rel_item_out(it: ItemSolic, proc: SigtapProcedimento | None) -> LabRelItemOut:
    return LabRelItemOut(
        item_id=it.id or 0,
        procedimento_codigo=(proc.codigo if proc else "") or "",
        procedimento_descricao=(proc.descricao if proc else "") or "",
        loinc_codigo=(getattr(proc, "loinc_codigo", "") or "") if proc else "",
        gal_codigo=(getattr(proc, "gal_codigo", "") or "") if proc else "",
        resultado_tipo=it.resultado_tipo or "",
        resultado_quantidade=it.resultado_quantidade,
        resultado_unidade=it.resultado_unidade or "",
        resultado_qualitativo_sistema=it.resultado_qualitativo_sistema
        or rel_catalogo.SISTEMA_RESULTADO_QUALITATIVO,
        resultado_qualitativo_codigo=it.resultado_qualitativo_codigo or "",
        interpretacao_sistema=it.interpretacao_sistema
        or rel_catalogo.SISTEMA_RESULTADO_QUALITATIVO,
        interpretacao_codigo=it.interpretacao_codigo or "",
        metodo_analise=it.metodo_analise or "",
        faixa_referencia=it.faixa_referencia or "",
        tipo_amostra_sistema=it.tipo_amostra_sistema
        or rel_catalogo.SISTEMA_AMOSTRA_GAL,
        tipo_amostra_codigo=it.tipo_amostra_codigo or "",
        patogeno_codigo=it.patogeno_codigo or "",
        observacao=it.observacao or "",
    )


def _pendencias_rel(
    db: Session,
    m: SolicitacaoMestre,
    itens: list[ItemSolic],
    procs: dict[int, SigtapProcedimento],
) -> list[str]:
    pendencias: list[str] = []
    paciente = db.get(Paciente, m.paciente_id)
    if not paciente:
        pendencias.append("Paciente da solicitação não encontrado.")
    else:
        ok_cns, msg_cns = valida_cns(so_digitos(paciente.cns or ""))
        if not ok_cns:
            pendencias.append(f"CNS do paciente inválido: {msg_cns}")

    cid = rel_catalogo.normalizar_cid(m.cid_suspeita_codigo or "")
    if not cid:
        pendencias.append(
            "Suspeita diagnóstica (CID-10 elegível na VS BRTerminologiaSuspeitaDiagnostica) não informada."
        )
    elif not rel_catalogo.cid_valido(cid):
        pendencias.append(f"CID {cid} fora da VS BRTerminologiaSuspeitaDiagnostica do REL.")

    lab = db.get(Laboratorio, m.laboratorio_id)
    cnes_exec = so_digitos(
        (getattr(lab, "cnes", "") if lab else "")
        or getattr(m, "laboratorio_cnes_snapshot", "")
        or ""
    )
    ok_cnes, msg_cnes = valida_cnes(cnes_exec)
    if not ok_cnes:
        pendencias.append(f"CNES do laboratório executante inválido: {msg_cnes}")
    cnpj_exec = so_digitos(
        (getattr(lab, "cnpj", "") if lab else "")
        or getattr(m, "laboratorio_cnpj_snapshot", "")
        or ""
    )
    if cnpj_exec and len(cnpj_exec) != 14:
        pendencias.append("CNPJ do laboratório executante inválido.")
    rt_cns = so_digitos((getattr(lab, "responsavel_tecnico_cns", "") if lab else "") or "")
    if rt_cns:
        ok_rt, msg_rt = valida_cns(rt_cns)
        if not ok_rt:
            pendencias.append(f"CNS do responsável técnico inválido: {msg_rt}")

    medico = db.get(Medico, m.medico_id) if m.medico_id else None
    if not medico:
        pendencias.append("Solicitação sem profissional solicitante vinculado (medico_id).")
    elif not so_digitos(medico.cbo_codigo or ""):
        pendencias.append("Profissional solicitante sem CBO cadastrado.")

    from app.models.cadastros_saude import UnidadeSaude

    unidade = (
        db.get(UnidadeSaude, m.unidade_saude_id) if m.unidade_saude_id else None
    ) or lab
    if unidade is None:
        pendencias.append("Estabelecimento solicitante/executante não encontrado.")
    else:
        ok_u, msg_u = valida_cnes(so_digitos(getattr(unidade, "cnes", "") or ""))
        if not ok_u:
            pendencias.append(f"CNES da unidade solicitante inválido: {msg_u}")

    if not (m.coletado_em or m.data_agendada):
        pendencias.append("Data/hora da coleta ausente.")

    for it in itens:
        proc = procs.get(it.sigtap_id)
        rotulo = ((proc.descricao if proc else "") or "exame")[:60]
        loinc = rel_catalogo.normalizar_codigo_exame(
            getattr(proc, "loinc_codigo", "") if proc else ""
        )
        gal = rel_catalogo.normalizar_codigo_exame(
            getattr(proc, "gal_codigo", "") if proc else ""
        )
        if not loinc and not gal:
            pendencias.append(
                f"{rotulo}: sem mapeamento LOINC/GAL no procedimento SIGTAP."
            )
        elif loinc and not rel_catalogo.loinc_valido(loinc):
            pendencias.append(f"{rotulo}: LOINC {loinc} fora do ValueSet oficial.")
        elif gal and not loinc and not rel_catalogo.gal_valido(gal):
            pendencias.append(f"{rotulo}: GAL {gal} fora do ValueSet oficial.")
        subgrupo = so_digitos(
            (getattr(proc, "subgrupo_codigo", "") if proc else "")
            or (getattr(proc, "codigo", "") if proc else "")[:4]
        )
        if len(subgrupo) != 4 or not rel_catalogo.subgrupo_valido(subgrupo):
            pendencias.append(
                f"{rotulo}: subgrupo SIGTAP {subgrupo or '—'} fora do ValueSet BRCategoriaExame."
            )

        tipo = (it.resultado_tipo or "").strip().lower()
        if tipo not in ("quantitativo", "qualitativo"):
            pendencias.append(
                f"{rotulo}: resultado estruturado ausente (quantitativo ou qualitativo)."
            )
            continue
        if tipo == "quantitativo":
            if it.resultado_quantidade is None:
                pendencias.append(f"{rotulo}: resultado quantitativo sem valor.")
            if not (it.resultado_unidade or "").strip():
                pendencias.append(f"{rotulo}: resultado quantitativo sem unidade.")
            int_cod = (it.interpretacao_codigo or "").strip()
            if not int_cod:
                pendencias.append(
                    f"{rotulo}: resultado quantitativo sem interpretação (RN2 do IG)."
                )
            elif not rel_catalogo.interpretacao_valida(
                it.interpretacao_sistema or "", int_cod
            ):
                pendencias.append(
                    f"{rotulo}: interpretação {int_cod} fora do ValueSet BRResultadoQualitativoExame-1.0."
                )
        else:
            qual_cod = (it.resultado_qualitativo_codigo or "").strip()
            if not qual_cod:
                pendencias.append(f"{rotulo}: resultado qualitativo sem código.")
            elif not rel_catalogo.resultado_qualitativo_valido(
                it.resultado_qualitativo_sistema or "", qual_cod
            ):
                pendencias.append(
                    f"{rotulo}: resultado qualitativo fora do ValueSet BRResultadoQualitativoExame-2.0."
                )
            if (it.interpretacao_codigo or "").strip() and not rel_catalogo.interpretacao_valida(
                it.interpretacao_sistema or "", it.interpretacao_codigo or ""
            ):
                pendencias.append(
                    f"{rotulo}: interpretação fora do ValueSet BRResultadoQualitativoExame-1.0."
                )
        if not (it.metodo_analise or "").strip():
            pendencias.append(f"{rotulo}: método de análise ausente.")
        if not (it.faixa_referencia or "").strip():
            pendencias.append(f"{rotulo}: faixa de referência ausente.")
        amostra = (it.tipo_amostra_codigo or "").strip()
        if not amostra:
            pendencias.append(f"{rotulo}: tipo de amostra ausente.")
        elif not rel_catalogo.amostra_valida(it.tipo_amostra_sistema or "", amostra):
            pendencias.append(f"{rotulo}: tipo de amostra fora do ValueSet BRTipoAmostra.")
        pat = (it.patogeno_codigo or "").strip()
        if pat and not rel_catalogo.patogeno_valido(pat):
            pendencias.append(f"{rotulo}: patógeno {pat} fora do ValueSet oficial.")

    cfg = db.exec(select(IntegrationSettings).where(IntegrationSettings.id == 1)).first()
    if cfg is not None and not (getattr(cfg, "rnds_identificador_solicitante", "") or "").strip():
        pendencias.append("Identificador do solicitante (DATASUS) não configurado.")
    return pendencias


def _montar_rel_out(db: Session, m: SolicitacaoMestre) -> LabRelOut:
    itens = list(
        db.exec(
            select(ItemSolic)
            .where(ItemSolic.solicitacao_id == m.id)
            .order_by(ItemSolic.id)
        ).all()
    )
    proc_ids = {it.sigtap_id for it in itens}
    procs = (
        {
            p.id: p
            for p in db.exec(
                select(SigtapProcedimento).where(SigtapProcedimento.id.in_(proc_ids))
            ).all()
        }
        if proc_ids
        else {}
    )
    paciente = db.get(Paciente, m.paciente_id)
    lab = db.get(Laboratorio, m.laboratorio_id)
    return LabRelOut(
        solicitacao_id=m.id or 0,
        codigo_solicitacao=(m.codigo_solicitacao or "").strip(),
        paciente_nome=paciente.nome if paciente else "",
        laboratorio_nome=(lab.nome if lab else "") or getattr(m, "laboratorio_nome_snapshot", "") or "",
        status=m.status or "",
        cid_suspeita_codigo=m.cid_suspeita_codigo or "",
        cid_suspeita_descricao=m.cid_suspeita_descricao or "",
        resultado_em=m.resultado_em,
        itens=[_rel_item_out(it, procs.get(it.sigtap_id)) for it in itens],
        pendencias=_pendencias_rel(db, m, itens, procs),
    )


def _checa_acesso_lab_solicitacao(user: User, m: SolicitacaoMestre) -> None:
    if bool(getattr(user, "is_superuser", False)):
        return
    lab_id = getattr(user, "laboratorio_id", None)
    if lab_id and m.laboratorio_id != lab_id:
        raise HTTPException(403, "Acesso não autorizado para dados REL de outro laboratório.")


@router.get("/exames/rel/catalogo")
def catalogo_rel(
    _=Depends(get_current_user),
):
    """Termos oficiais do IG REL v1.0.0 para os seletores das telas."""
    return rel_catalogo.catalogo_publico()


@router.get("/exames/solicitacoes/{mid}/rel", response_model=LabRelOut)
def obter_rel_solicitacao(
    mid: int,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    m = db.get(SolicitacaoMestre, mid)
    if not m:
        raise HTTPException(404, "Solicitação de exame não encontrada.")
    _checa_acesso_lab_solicitacao(user, m)
    return _montar_rel_out(db, m)


@router.put("/exames/solicitacoes/{mid}/rel", response_model=LabRelOut)
def salvar_rel_solicitacao(
    mid: int,
    data: LabRelIn,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    """Salva os dados estruturados do REL/RNDS (não transmite nada ao RNDS)."""
    m = db.get(SolicitacaoMestre, mid)
    if not m:
        raise HTTPException(404, "Solicitação de exame não encontrada.")
    _checa_acesso_lab_solicitacao(user, m)
    if (m.status or "").strip().lower() == "cancelado":
        raise HTTPException(400, "Solicitação cancelada não aceita dados REL.")

    cid = rel_catalogo.normalizar_cid(data.cid_suspeita_codigo)
    if cid and not rel_catalogo.cid_valido(cid):
        raise HTTPException(
            400,
            f"CID {cid} não pertence à VS BRTerminologiaSuspeitaDiagnostica do IG REL. "
            "Exames de rotina sem suspeita elegível não se enquadram no REL.",
        )
    m.cid_suspeita_codigo = cid
    m.cid_suspeita_descricao = rel_catalogo.descricao_cid(cid) if cid else ""
    if "resultado_em" in data.model_fields_set:
        m.resultado_em = data.resultado_em

    itens_db = {
        it.id: it
        for it in db.exec(
            select(ItemSolic).where(ItemSolic.solicitacao_id == mid)
        ).all()
    }
    for entrada in data.itens:
        it = itens_db.get(entrada.item_id)
        if it is None:
            raise HTTPException(
                400, f"Item {entrada.item_id} não pertence à solicitação {mid}."
            )
        tipo = (entrada.resultado_tipo or "").strip().lower()
        if tipo not in ("", "quantitativo", "qualitativo"):
            raise HTTPException(
                400, "resultado_tipo deve ser 'quantitativo', 'qualitativo' ou vazio."
            )
        qual_sis = (entrada.resultado_qualitativo_sistema or "").strip() or (
            rel_catalogo.SISTEMA_RESULTADO_QUALITATIVO
        )
        qual_cod = (entrada.resultado_qualitativo_codigo or "").strip().upper()
        if qual_cod and not rel_catalogo.resultado_qualitativo_valido(qual_sis, qual_cod):
            raise HTTPException(
                400,
                f"Resultado qualitativo ({qual_sis} / {qual_cod}) não pertence ao "
                "ValueSet BRResultadoQualitativoExame-2.0 do IG REL.",
            )
        int_sis = (entrada.interpretacao_sistema or "").strip() or (
            rel_catalogo.SISTEMA_RESULTADO_QUALITATIVO
        )
        int_cod = (entrada.interpretacao_codigo or "").strip().upper()
        if int_cod and not rel_catalogo.interpretacao_valida(int_sis, int_cod):
            raise HTTPException(
                400,
                f"Interpretação ({int_sis} / {int_cod}) não pertence ao ValueSet "
                "BRResultadoQualitativoExame-1.0 do IG REL.",
            )
        am_sis = (entrada.tipo_amostra_sistema or "").strip() or (
            rel_catalogo.SISTEMA_AMOSTRA_GAL
        )
        am_cod = (entrada.tipo_amostra_codigo or "").strip().upper()
        if am_cod and not rel_catalogo.amostra_valida(am_sis, am_cod):
            raise HTTPException(
                400,
                f"Tipo de amostra ({am_sis} / {am_cod}) não pertence ao ValueSet "
                "BRTipoAmostra-1.0 do IG REL.",
            )
        pat = (entrada.patogeno_codigo or "").strip()
        if pat and not rel_catalogo.patogeno_valido(pat):
            raise HTTPException(
                400, f"Patógeno {pat} não pertence ao ValueSet BRTerminologiaPatogeno."
            )
        if entrada.resultado_quantidade is not None and entrada.resultado_quantidade < 0:
            raise HTTPException(400, "Resultado quantitativo não pode ser negativo.")

        it.resultado_tipo = tipo
        it.resultado_quantidade = entrada.resultado_quantidade
        it.resultado_unidade = (entrada.resultado_unidade or "").strip()[:50]
        it.resultado_qualitativo_sistema = qual_sis[:200]
        it.resultado_qualitativo_codigo = qual_cod[:20]
        it.interpretacao_sistema = int_sis[:200]
        it.interpretacao_codigo = int_cod[:20]
        it.metodo_analise = (entrada.metodo_analise or "").strip()[:500]
        it.faixa_referencia = (entrada.faixa_referencia or "").strip()[:500]
        it.tipo_amostra_sistema = am_sis[:200]
        it.tipo_amostra_codigo = am_cod[:40]
        it.patogeno_codigo = pat[:20]
        it.observacao = (entrada.observacao or "").strip()[:500]
        db.add(it)

    db.add(m)
    db.commit()
    db.refresh(m)
    return _montar_rel_out(db, m)


# ==============================================================================
# CONFERÊNCIA AUTOMATIZADA DE EXAMES VIA PDF E AUDITORIA (SUBAGENTE 2)
# ==============================================================================

@router.post("/exames/solicitacoes/{mid}/upload-laudo", response_model=LabConferenciaResultadoOut)
async def upload_e_conferir_laudo(
    mid: int,
    arquivo: UploadFile | None = File(default=None),
    arquivos: list[UploadFile] | None = File(default=None),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    """Recebe o(s) PDF(s) de resultado do laboratório, extrai o texto,
    realiza o match do paciente e cruza os procedimentos solicitados com os encontrados.

    O laboratório pode enviar mais de um PDF (um por exame, turno ou página
    digitalizada). Os arquivos são unificados em um único documento, que é
    armazenado e analisado como laudo oficial do pedido.
    """
    m = db.get(SolicitacaoMestre, mid)
    if not m:
        raise HTTPException(404, "Solicitação de exame não encontrada.")

    # Restrição de perfil: laboratório credenciado só pode manipular suas próprias coletas
    if not bool(getattr(user, "is_superuser", False)):
        lab_id = getattr(user, "laboratorio_id", None)
        if lab_id and m.laboratorio_id != lab_id:
            raise HTTPException(403, "Acesso não autorizado para laudos de outro laboratório.")

    enviados = [up for up in [arquivo, *(arquivos or [])] if up is not None]
    if len(enviados) > 15:
        raise HTTPException(
            400,
            "Limite de 15 arquivos PDF por laudo excedido. Una os documentos e envie novamente.",
        )
    recebidos: list[tuple[str, bytes]] = []
    for up in enviados:
        nome = (up.filename or "").strip() or f"laudo_{len(recebidos) + 1}.pdf"
        if not nome.lower().endswith(".pdf"):
            raise HTTPException(
                400,
                f"Formato inválido ({nome}). Todos os arquivos do laudo devem ser documentos PDF.",
            )
        conteudo_up = await up.read(25 * 1024 * 1024 + 1)
        if len(conteudo_up) > 25 * 1024 * 1024:
            raise HTTPException(
                400,
                "Arquivo muito grande. A soma dos PDFs do laudo não pode passar de 25MB.",
            )
        recebidos.append((nome, conteudo_up))

    if not recebidos:
        raise HTTPException(400, "Nenhum arquivo PDF de laudo foi enviado.")

    total_bytes = sum(len(conteudo) for _, conteudo in recebidos)
    if total_bytes > 25 * 1024 * 1024:
        raise HTTPException(
            400,
            "Arquivo muito grande. A soma dos PDFs do laudo não pode passar de 25MB.",
        )

    originais_meta = [
        {
            "nome": nome,
            "tamanho_bytes": len(conteudo),
            "sha256": hashlib.sha256(conteudo).hexdigest(),
        }
        for nome, conteudo in recebidos
    ]

    try:
        conteudo, total_paginas = unificar_pdfs_laudo(recebidos)
    except PdfUniaoError as exc:
        raise HTTPException(400, str(exc))

    paciente = db.get(Paciente, m.paciente_id)
    if not paciente:
        raise HTTPException(404, "Paciente vinculado à solicitação não encontrado.")

    itens = db.exec(select(ItemSolic).where(ItemSolic.solicitacao_id == mid)).all()
    sigtap_ids = [it.sigtap_id for it in itens]
    procs = (
        db.exec(select(SigtapProcedimento).where(SigtapProcedimento.id.in_(sigtap_ids))).all()
        if sigtap_ids
        else []
    )
    procs_map = {p.id: p for p in procs}

    # 1. Executa Motor de Processamento de PDF e Match
    res_conf = executar_conferencia_completa(conteudo, paciente, itens, procs_map)

    # 1.1. Bloqueia reenvio do mesmo resultado para outra solicitação do paciente.
    # Compara o hash do arquivo (unificado e originais) e o conteúdo clínico do
    # texto extraído, ignorando apenas a data de emissão/impressão do laudo.
    hashes_novos = {hashlib.sha256(conteudo).hexdigest()}
    hashes_novos.update(
        str(meta.get("sha256") or "").strip().lower()
        for meta in originais_meta
        if meta.get("sha256")
    )
    duplicado = buscar_laudo_duplicado(
        db,
        paciente_id=m.paciente_id,
        solicitacao_id=mid,
        hashes_novos=hashes_novos,
        texto_extraido=res_conf.get("texto_extraido"),
    )
    if duplicado:
        arquivo_dup, mestre_dup, criterio_dup = duplicado
        pedido_ref = (
            (getattr(mestre_dup, "codigo_solicitacao", "") or "").strip()
            or f"#{mestre_dup.id}"
        )
        try:
            from app.models.audit import AuditLog

            db.add(
                AuditLog(
                    user_id=getattr(user, "id", None),
                    user_name=(getattr(user, "nome", "") or getattr(user, "username", "") or "Laboratório")[:120],
                    action="LAB_LAUDO_DUPLICADO",
                    entity="LAB_SOLIC_MESTRE",
                    entity_id=mid,
                    details=json.dumps(
                        {
                            "evento": "tentativa_anexar_resultado_duplicado",
                            "solicitacao_origem_id": mestre_dup.id,
                            "codigo_solicitacao_origem": pedido_ref,
                            "arquivo_origem_id": arquivo_dup.id,
                            "criterio": criterio_dup,
                            "paciente_id": m.paciente_id,
                            "arquivos": [nome for nome, _ in recebidos],
                        },
                        ensure_ascii=False,
                    )[:2000],
                    timestamp=agora_local_naive(),
                )
            )
            db.commit()
        except Exception:
            db.rollback()
        raise HTTPException(
            409,
            (
                f"Este mesmo resultado de exame já foi anexado ao pedido {pedido_ref} "
                "deste paciente. Não é permitido anexar o mesmo PDF/resultado a duas "
                "solicitações. Se o pedido atual é o correto, solicite à Secretaria o "
                "cancelamento do pedido duplicado."
            ),
        )

    # 2. Armazena no Storage Seguro o documento único (original ou unificado)
    if len(recebidos) == 1:
        nome_orig = recebidos[0][0]
    else:
        nomes = " + ".join(nome for nome, _ in recebidos)
        nome_orig = f"{len(recebidos)} laudos unificados: {nomes}"
    nome_orig = nome_orig[:250]
    usuario_nome = getattr(user, "nome", "") or getattr(user, "username", "") or "Laboratório"
    arquivo_db = salvar_arquivo_laudo(
        db=db,
        solicitacao_id=mid,
        paciente_id=paciente.id or 0,
        laboratorio_id=m.laboratorio_id,
        nome_original=nome_orig,
        conteudo_bytes=conteudo,
        usuario_nome=usuario_nome,
        arquivos_originais=originais_meta,
    )
    arquivo_db.texto_extraido = res_conf["texto_extraido"][:50000]
    db.add(arquivo_db)
    db.commit()
    db.refresh(arquivo_db)

    # 3. Registra Auditoria da Conferência
    conf_db = LabConferenciaAutomatica(
        solicitacao_id=mid,
        arquivo_id=arquivo_db.id or 0,
        match_paciente_ok=res_conf["match_paciente_ok"],
        paciente_criterio_match=(res_conf["paciente_criterio_match"] or "")[:200],
        dados_paciente_encontrados_json=json.dumps(res_conf["dados_paciente_encontrados"], ensure_ascii=False),
        status_conferencia=res_conf["status_conferencia"],
        exames_solicitados_json=json.dumps(res_conf["exames_solicitados_match"], ensure_ascii=False),
        exames_encontrados_json=json.dumps(res_conf["exames_encontrados"], ensure_ascii=False),
        exames_faltantes_json=json.dumps(res_conf["exames_faltantes"], ensure_ascii=False),
        exames_adicionais_json=json.dumps(res_conf["exames_adicionais"], ensure_ascii=False),
        total_solicitados=res_conf["total_solicitados"],
        total_encontrados=res_conf["total_encontrados"],
        total_faltantes=res_conf["total_faltantes"],
        total_adicionais=res_conf["total_adicionais"],
        score_confianca=res_conf["score_confianca"],
    )
    db.add(conf_db)
    db.commit()
    db.refresh(conf_db)

    # 4. Transição de Status da Máquina de Estados
    if res_conf["conferencia_limpa"]:
        # Match 100% limpo: Avança diretamente para REALIZADO e vincula ao Prontuário PEC
        vincular_laudo_prontuario(db, m, paciente, arquivo_db, usuario_nome)
        novo_status = "realizado"
    else:
        # Divergência detectada: sem fase intermediária — vai direto para a
        # fila de Auditoria da Secretaria (o laboratório é avisado dos
        # exames faltantes/extras no retorno do upload).
        m.status = "em_revisao_secretaria"
        m.status_auditoria = "aguardando_revisao_secretaria"
        m.laudo_arquivo_id = arquivo_db.id
        db.add(m)
        db.commit()
        db.refresh(m)
        novo_status = "em_revisao_secretaria"

    exames_match_out = [
        LabExameItemMatch(**it) for it in res_conf["exames_solicitados_match"]
    ]

    return LabConferenciaResultadoOut(
        solicitacao_id=mid,
        arquivo_id=arquivo_db.id or 0,
        nome_arquivo=arquivo_db.nome_arquivo_original,
        match_paciente_ok=res_conf["match_paciente_ok"],
        paciente_criterio_match=(res_conf["paciente_criterio_match"] or "")[:200],
        dados_paciente_encontrados=res_conf["dados_paciente_encontrados"],
        status_conferencia=res_conf["status_conferencia"],
        exames_solicitados=exames_match_out,
        exames_encontrados=res_conf["exames_encontrados"],
        exames_faltantes=res_conf["exames_faltantes"],
        exames_adicionais=res_conf["exames_adicionais"],
        requer_justificativa=res_conf["requer_justificativa"],
        novo_status_solicitacao=novo_status,
        mensagem=res_conf["mensagem"],
        total_arquivos=len(recebidos),
        total_paginas=total_paginas or contar_paginas_pdf(conteudo),
    )


@router.post("/exames/solicitacoes/{mid}/justificar-inconsistencia", response_model=dict)
def submeter_justificativa_inconsistencia(
    mid: int,
    dados: LabJustificativaIn,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    """Permite ao laboratório justificar inconsistências (exames faltantes/adicionais).
    Encaminha o pedido para a fila de Auditoria da Secretaria (status: EM_REVISAO_SECRETARIA).
    """
    m = db.get(SolicitacaoMestre, mid)
    if not m:
        raise HTTPException(404, "Solicitação não encontrada.")

    if not bool(getattr(user, "is_superuser", False)):
        lab_id = getattr(user, "laboratorio_id", None)
        if lab_id and m.laboratorio_id != lab_id:
            raise HTTPException(403, "Acesso não autorizado para solicitação de outro laboratório.")

    # Localiza última conferência realizada para a solicitação
    conf = db.exec(
        select(LabConferenciaAutomatica)
        .where(LabConferenciaAutomatica.solicitacao_id == mid)
        .order_by(LabConferenciaAutomatica.id.desc())
    ).first()
    if not conf:
        raise HTTPException(
            400, "Nenhuma conferência automatizada encontrada para esta solicitação. Faça o upload do PDF primeiro."
        )

    usuario_nome = getattr(user, "nome", "") or getattr(user, "username", "") or "Laboratório"
    just = LabInconsistenciaJustificativa(
        solicitacao_id=mid,
        conferencia_id=conf.id or 0,
        motivo_inconsistencia=dados.motivo_inconsistencia,
        justificativa_laboratorio=dados.justificativa.strip(),
        registrado_por=usuario_nome,
        status_revisao="pendente_secretaria",
    )
    db.add(just)

    # Avança para a fila de Auditoria da Secretaria
    m.status = "em_revisao_secretaria"
    m.status_auditoria = "aguardando_revisao_secretaria"
    db.add(m)
    db.commit()

    return {
        "ok": True,
        "status": "em_revisao_secretaria",
        "mensagem": "Justificativa registrada com sucesso. O pedido foi encaminhado para a fila de Auditoria da Secretaria de Saúde.",
    }


@router.get("/exames/solicitacoes/{mid}/resultado-pdf")
def visualizar_resultado_pdf(
    mid: int,
    db: Session = Depends(get_db),
    user=Depends(get_user_from_header_or_query),
):
    """Endpoint seguro para visualização/download do laudo em PDF.
    Protegido por RBAC: acesso concedido apenas à Secretaria, profissionais de saúde e ao laboratório responsável.
    """
    m = db.get(SolicitacaoMestre, mid)
    if not m:
        raise HTTPException(404, "Solicitação de exame não encontrada.")

    telas_user = (getattr(user, "telas", "") or "").split(",")
    tem_acesso_saude = any(
        t in telas_user
        for t in ["lab", "lab_faturamento", "lab_orcamento", "usuarios", "tfd", "tfd_pacientes", "tfd_medico"]
    )
    if not bool(getattr(user, "is_superuser", False)) and not tem_acesso_saude:
        lab_id = getattr(user, "laboratorio_id", None)
        if not lab_id or m.laboratorio_id != lab_id:
            raise HTTPException(403, "Sem permissão de segurança para acessar o laudo desta solicitação.")

    arquivo, caminho = obter_arquivo_laudo_disponivel(db, mid, m.laudo_arquivo_id)
    if not arquivo:
        raise HTTPException(404, "Nenhum arquivo de laudo anexado a esta solicitação.")
    if not caminho:
        raise HTTPException(404, "Arquivo binário do laudo não encontrado no storage do servidor.")

    return FileResponse(
        path=str(caminho),
        media_type="application/pdf",
        filename=arquivo.nome_arquivo_sistema or f"laudo_SL_{mid:06d}.pdf",
    )


@router.get("/exames/publico/{token}/resultado-pdf")
def resultado_pdf_publico(
    token: str,
    cpf: str = Query(default="", max_length=20),
    nascimento: str = Query(default="", max_length=10),
    db: Session = Depends(get_db),
):
    """Download tokenizado do laudo para o paciente, liberado apenas em REALIZADO.

    LGPD: além do token de alta entropia, exige CPF ou data de nascimento do
    próprio paciente como segundo fator de conhecimento.
    """
    tok = (token or "").strip()
    if not tok or len(tok) > 128:
        raise HTTPException(404, "Pedido não encontrado.")
    m = db.exec(
        select(SolicitacaoMestre).where(SolicitacaoMestre.public_token == tok)
    ).first()
    if not m:
        raise HTTPException(404, "Pedido não encontrado.")
    if (m.status or "").strip().lower() != "realizado":
        raise HTTPException(400, "Os resultados ainda não foram liberados para este pedido.")

    pac = db.get(Paciente, m.paciente_id)
    if not pac:
        raise HTTPException(404, "Paciente não encontrado.")
    cpf_d = "".join(ch for ch in (cpf or "") if ch.isdigit())
    cpf_pac = "".join(ch for ch in (pac.cpf or "") if ch.isdigit())
    nasc_d = (nascimento or "").strip()[:10]
    nasc_pac = pac.nascimento.isoformat() if pac.nascimento else ""
    if not ((cpf_d and cpf_pac and cpf_d == cpf_pac) or (nasc_d and nasc_pac and nasc_d == nasc_pac)):
        raise HTTPException(403, "Confirme o CPF ou a data de nascimento do paciente para baixar o resultado.")

    arquivo, caminho = obter_arquivo_laudo_disponivel(db, m.id, m.laudo_arquivo_id)
    if not arquivo:
        raise HTTPException(404, "Nenhum arquivo de resultado anexado a este pedido.")
    if not caminho:
        raise HTTPException(404, "Arquivo de resultado indisponível no storage.")
    return FileResponse(
        path=str(caminho),
        media_type="application/pdf",
        filename=arquivo.nome_arquivo_sistema or f"resultado_{m.codigo_solicitacao or m.id}.pdf",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/exames/auditoria-laudos", response_model=list[LabAuditoriaItemOut])
def listar_auditoria_laudos(
    q: str = Query(default="", max_length=100),
    status: str = Query(default="em_revisao_secretaria"),
    db: Session = Depends(get_db),
    user=Depends(need_any_perm("lab_auditoria_laudos", "lab_audit", "lab", "lab_orcamento", "lab_faturamento")),
):
    """Fila de Auditoria da Secretaria: lista pedidos retidos por inconsistências aguardando parecer da pasta."""

    # Pedidos legados em "aguardando_conferencia" (fase removida) continuam
    # aparecendo na fila de auditoria até serem decididos.
    status_q = (
        [status, "aguardando_conferencia"]
        if status == "em_revisao_secretaria"
        else [status]
    )
    stmt = (
        select(SolicitacaoMestre)
        .where(SolicitacaoMestre.status.in_(status_q))
        .order_by(SolicitacaoMestre.id.desc())
    )
    solics = list(db.exec(stmt).all())

    pac_ids = {s.paciente_id for s in solics}
    pacs = {p.id: p for p in db.exec(select(Paciente).where(Paciente.id.in_(pac_ids))).all()} if pac_ids else {}

    lab_ids = {s.laboratorio_id for s in solics}
    labs = {l.id: l for l in db.exec(select(Laboratorio).where(Laboratorio.id.in_(lab_ids))).all()} if lab_ids else {}

    solic_ids = [s.id for s in solics if s.id]
    confs = (
        db.exec(
            select(LabConferenciaAutomatica)
            .where(LabConferenciaAutomatica.solicitacao_id.in_(solic_ids))
            .order_by(LabConferenciaAutomatica.id.desc())
        ).all()
        if solic_ids
        else []
    )
    confs_map: dict[int, LabConferenciaAutomatica] = {}
    for c in confs:
        if c.solicitacao_id not in confs_map:
            confs_map[c.solicitacao_id] = c

    justs = (
        db.exec(
            select(LabInconsistenciaJustificativa)
            .where(LabInconsistenciaJustificativa.solicitacao_id.in_(solic_ids))
            .order_by(LabInconsistenciaJustificativa.id.desc())
        ).all()
        if solic_ids
        else []
    )
    justs_map: dict[int, LabInconsistenciaJustificativa] = {}
    for j in justs:
        if j.solicitacao_id not in justs_map:
            justs_map[j.solicitacao_id] = j

    arqs = (
        db.exec(
            select(LabResultadoArquivo)
            .where(
                LabResultadoArquivo.solicitacao_id.in_(solic_ids),
                LabResultadoArquivo.ativo == True,  # noqa: E712
            )
            .order_by(LabResultadoArquivo.id.desc())
        ).all()
        if solic_ids
        else []
    )
    arqs_por_solic: dict[int, list[LabResultadoArquivo]] = {}
    for a in arqs:
        arqs_por_solic.setdefault(a.solicitacao_id, []).append(a)

    itens_rows = (
        db.exec(
            select(ItemSolic)
            .where(ItemSolic.solicitacao_id.in_(solic_ids))
            .order_by(ItemSolic.id)
        ).all()
        if solic_ids
        else []
    )
    proc_ids = {it.sigtap_id for it in itens_rows if it.sigtap_id}
    procs_aud = (
        {
            p.id: p
            for p in db.exec(
                select(SigtapProcedimento).where(SigtapProcedimento.id.in_(proc_ids))
            ).all()
        }
        if proc_ids
        else {}
    )
    itens_por_solic: dict[int, list[LabAuditoriaExameOut]] = {}
    for it in itens_rows:
        proc = procs_aud.get(it.sigtap_id)
        itens_por_solic.setdefault(int(it.solicitacao_id), []).append(
            LabAuditoriaExameOut(
                id=it.id,
                sigtap_id=it.sigtap_id,
                codigo=(proc.codigo if proc else "") or "",
                descricao=(proc.descricao if proc else "") or f"Procedimento #{it.sigtap_id}",
                quantidade=int(it.quantidade or 1),
                status_auditoria=it.status_auditoria or "",
                valor_unitario_aplicado=float(it.valor_unitario_aplicado or 0.0),
            )
        )

    itens_out = []
    termo = q.strip().lower()

    for s in solics:
        pac = pacs.get(s.paciente_id)
        lab = labs.get(s.laboratorio_id)
        conf = confs_map.get(s.id or 0)
        just = justs_map.get(s.id or 0)
        candidatos_arq = arqs_por_solic.get(s.id or 0, [])
        arq = next((a for a in candidatos_arq if obter_caminho_arquivo_laudo(a)), None)
        arquivo_disponivel = arq is not None
        if arq is None and candidatos_arq:
            arq = candidatos_arq[0]

        p_nome = pac.nome if pac else ""
        p_cpf = getattr(pac, "cpf", "") or ""
        p_pront = (getattr(pac, "codigo_prontuario", "") or "").strip()
        cod_solic = (getattr(s, "codigo_solicitacao", "") or "").strip() or f"SL-{s.id:06d}"

        if termo:
            match_termo = (
                termo in p_nome.lower()
                or termo in p_cpf.lower()
                or termo in p_pront.lower()
                or termo in (lab.nome if lab else "").lower()
                or termo in cod_solic.lower()
            )
            if not match_termo:
                continue

        faltantes = json.loads(conf.exames_faltantes_json) if conf and conf.exames_faltantes_json else []
        adicionais = json.loads(conf.exames_adicionais_json) if conf and conf.exames_adicionais_json else []
        encontrados = json.loads(conf.exames_encontrados_json) if conf and conf.exames_encontrados_json else []

        itens_out.append(
            LabAuditoriaItemOut(
                solicitacao_id=s.id or 0,
                codigo_solicitacao=cod_solic,
                paciente_id=s.paciente_id,
                paciente_nome=p_nome,
                paciente_cpf=p_cpf,
                paciente_cns=getattr(pac, "cns", "") or "",
                paciente_prontuario=p_pront,
                laboratorio_id=s.laboratorio_id,
                laboratorio_nome=lab.nome if lab else "",
                data_agendada=s.data_agendada,
                status=s.status,
                arquivo_id=arq.id if arq else None,
                nome_arquivo=arq.nome_arquivo_original if arq else None,
                arquivo_disponivel=arquivo_disponivel,
                conferencia_id=conf.id if conf else None,
                match_paciente_ok=conf.match_paciente_ok if conf else False,
                paciente_criterio_match=conf.paciente_criterio_match if conf else "",
                exames_faltantes=faltantes,
                exames_adicionais=adicionais,
                exames_encontrados=encontrados,
                justificativa_laboratorio=just.justificativa_laboratorio if just else None,
                motivo_inconsistencia=just.motivo_inconsistencia if just else None,
                justificado_por=just.registrado_por if just else None,
                justificado_em=just.registrado_em if just else None,
                parecer_secretaria=just.parecer_secretaria if just else None,
                unidade_psf=s.unidade_psf or getattr(pac, "unidade_saude_nome", "") or "",
                itens=itens_por_solic.get(s.id or 0, []),
            )
        )

    return itens_out


@router.post("/exames/auditoria-laudos/{mid}/reconferir", response_model=dict)
def reconferir_laudo_armazenado(
    mid: int,
    db: Session = Depends(get_db),
    user=Depends(need_any_perm("lab_auditoria_laudos", "lab_audit", "lab", "lab_orcamento", acoes=("editar",))),
):
    """Refaz a conferência automática de um laudo já armazenado.

    Serve para aplicar melhorias no motor de match a PDFs recebidos antes da
    atualização, sem exigir novo envio pelo laboratório. Grava uma nova
    fotografia da conferência (histórico preservado) e não altera a decisão
    da Secretaria nem o status do pedido.
    """
    m = db.get(SolicitacaoMestre, mid)
    if not m:
        raise HTTPException(404, "Solicitação não encontrada.")
    if m.status == "cancelado":
        raise HTTPException(400, "Pedido cancelado não pode ter o laudo reconferido.")

    arq, caminho_arq = obter_arquivo_laudo_disponivel(db, mid, m.laudo_arquivo_id)
    if not arq:
        raise HTTPException(409, "Este pedido não possui laudo anexado para reconferir.")
    if not caminho_arq:
        raise HTTPException(
            409,
            "O PDF do laudo não está disponível no storage do servidor; "
            "solicite o reenvio ao laboratório.",
        )

    try:
        conteudo = caminho_arq.read_bytes()
    except OSError:
        raise HTTPException(409, "Não foi possível ler o PDF do laudo no storage.")

    paciente = db.get(Paciente, m.paciente_id)
    if not paciente:
        raise HTTPException(404, "Paciente vinculado à solicitação não encontrado.")

    itens = list(db.exec(select(ItemSolic).where(ItemSolic.solicitacao_id == mid)).all())
    sigtap_ids = [it.sigtap_id for it in itens]
    procs = (
        db.exec(
            select(SigtapProcedimento).where(SigtapProcedimento.id.in_(sigtap_ids))
        ).all()
        if sigtap_ids
        else []
    )
    procs_map = {p.id: p for p in procs}

    res_conf = executar_conferencia_completa(conteudo, paciente, itens, procs_map)

    conf_db = LabConferenciaAutomatica(
        solicitacao_id=mid,
        arquivo_id=arq.id or 0,
        match_paciente_ok=res_conf["match_paciente_ok"],
        paciente_criterio_match=(res_conf["paciente_criterio_match"] or "")[:200],
        dados_paciente_encontrados_json=json.dumps(
            res_conf["dados_paciente_encontrados"], ensure_ascii=False
        ),
        status_conferencia=res_conf["status_conferencia"],
        exames_solicitados_json=json.dumps(
            res_conf["exames_solicitados_match"], ensure_ascii=False
        ),
        exames_encontrados_json=json.dumps(res_conf["exames_encontrados"], ensure_ascii=False),
        exames_faltantes_json=json.dumps(res_conf["exames_faltantes"], ensure_ascii=False),
        exames_adicionais_json=json.dumps(res_conf["exames_adicionais"], ensure_ascii=False),
        total_solicitados=res_conf["total_solicitados"],
        total_encontrados=res_conf["total_encontrados"],
        total_faltantes=res_conf["total_faltantes"],
        total_adicionais=res_conf["total_adicionais"],
        score_confianca=res_conf["score_confianca"],
    )
    db.add(conf_db)

    usuario_nome = getattr(user, "nome", "") or getattr(user, "username", "") or "Auditoria"
    ts = datetime.now().strftime("%d/%m/%Y %H:%M")
    obs = (
        f"[Laudo reconferido por {usuario_nome} em {ts}: "
        f"{res_conf['total_encontrados']}/{res_conf['total_solicitados']} exames conferidos]"
    )
    anexar_observacao_laboratorio(m, obs)
    db.add(m)
    db.commit()
    db.refresh(conf_db)

    # Laudo que agora fecha limpo (por exemplo, adicionais que não bloqueiam ou
    # nomenclatura recém-reconhecida) pode ser liberado sem trabalho manual.
    finalizado = False
    # "aguardando_conferencia" é status legado da fase removida: na prática é
    # a mesma fila de auditoria, então laudo limpo também libera o pedido.
    if res_conf["conferencia_limpa"] and m.status in (
        "em_revisao_secretaria",
        "aguardando_conferencia",
    ):
        ajuste_pendente = db.exec(
            select(LabPedidoAjuste).where(
                LabPedidoAjuste.solicitacao_id == mid,
                LabPedidoAjuste.status == "pendente",
            )
        ).first()
        if not ajuste_pendente:
            vincular_laudo_prontuario(db, m, paciente, arq, usuario_nome)
            db.refresh(m)
            finalizado = True
            # O laboratório também acompanha a liberação automática no sino.
            try:
                from app.services.notificacoes_service import notificar_decisao_laudo

                lab = db.get(Laboratorio, m.laboratorio_id) if m.laboratorio_id else None
                procs = {
                    p.id: p
                    for p in db.exec(
                        select(SigtapProcedimento).where(
                            SigtapProcedimento.id.in_(
                                [it.sigtap_id for it in itens if it.sigtap_id]
                            )
                        )
                    ).all()
                } if itens else {}
                notificar_decisao_laudo(
                    db,
                    solicitacao_id=m.id or mid,
                    laboratorio_id=m.laboratorio_id,
                    paciente_nome=paciente.nome if paciente else "",
                    paciente_cpf=(getattr(paciente, "cpf", "") or "") if paciente else "",
                    laboratorio_nome=(lab.nome if lab else m.laboratorio_nome_snapshot or ""),
                    acao="aprovar",
                    parecer=(
                        "Conferência automática: o PDF enviado contém todos os exames do "
                        "pedido e o paciente foi identificado. Liberação sem pendências."
                    ),
                    auditor=usuario_nome,
                    exames=[procs[it.sigtap_id].descricao for it in itens if it.sigtap_id in procs],
                    data_agendada=m.data_agendada.isoformat() if m.data_agendada else "",
                )
                db.commit()
            except Exception:
                db.rollback()
                _log.warning(
                    "Falha ao notificar liberação automática do laudo %s", mid, exc_info=True
                )

    return {
        "ok": True,
        "solicitacao_id": mid,
        "conferencia_id": conf_db.id,
        "finalizado": finalizado,
        "novo_status": m.status,
        "match_paciente_ok": res_conf["match_paciente_ok"],
        "paciente_criterio_match": res_conf["paciente_criterio_match"],
        "status_conferencia": res_conf["status_conferencia"],
        "exames_encontrados": res_conf["exames_encontrados"],
        "exames_faltantes": res_conf["exames_faltantes"],
        "exames_adicionais": res_conf["exames_adicionais"],
        "total_solicitados": res_conf["total_solicitados"],
        "total_encontrados": res_conf["total_encontrados"],
        "total_faltantes": res_conf["total_faltantes"],
        "total_adicionais": res_conf["total_adicionais"],
        "score_confianca": res_conf["score_confianca"],
        "requer_justificativa": res_conf["requer_justificativa"],
        "mensagem": "Conferência refeita com o motor de match atual.",
    }


@router.post("/exames/auditoria-laudos/{mid}/exames", response_model=dict)
def api_alterar_exames_auditoria_laudo(
    mid: int,
    dados: LabAuditoriaAlterarExamesIn,
    db: Session = Depends(get_db),
    user=Depends(
        need_any_perm(
            "lab_auditoria_laudos", "lab_audit", "lab", "lab_orcamento", acoes=("editar",)
        )
    ),
):
    """Auditor da Secretaria inclui/remove exames do pedido directo na auditoria do laudo."""
    usuario_nome = (
        getattr(user, "nome", "") or getattr(user, "username", "") or "Auditor da Secretaria"
    )
    return alterar_exames_auditoria_laudo(
        db,
        solicitacao_id=mid,
        itens_finais=dados.itens,
        justificativa=dados.justificativa,
        usuario_nome=usuario_nome,
    )


@router.post("/exames/auditoria-laudos/{mid}/paciente", response_model=dict)
def api_alterar_paciente_auditoria_laudo(
    mid: int,
    dados: LabAuditoriaAlterarPacienteIn,
    db: Session = Depends(get_db),
    user=Depends(
        need_any_perm(
            "lab_auditoria_laudos", "lab_audit", "lab", "lab_orcamento", acoes=("editar",)
        )
    ),
):
    """Auditor da Secretaria corrige o paciente vinculado ao pedido na auditoria do laudo."""
    usuario_nome = (
        getattr(user, "nome", "") or getattr(user, "username", "") or "Auditor da Secretaria"
    )
    return alterar_paciente_auditoria_laudo(
        db,
        solicitacao_id=mid,
        paciente_id=dados.paciente_id,
        justificativa=dados.justificativa,
        usuario_nome=usuario_nome,
    )


@router.post("/exames/auditoria-laudos/{mid}/decisao", response_model=dict)
def decidir_auditoria_laudo(
    mid: int,
    dados: LabDecisaoSecretariaIn,
    db: Session = Depends(get_db),
    user=Depends(need_any_perm("lab_auditoria_laudos", "lab_audit", "lab", "lab_orcamento", acoes=("editar",))),
):
    """Decisão do auditor da Secretaria: Aprovar laudo (avança para REALIZADO e anexa ao Prontuário),
    Rejeitar laudo com parecer (retorna para o laboratório corrigir e reenviar) ou
    Solicitar reenvio do PDF quando o binário original não está mais disponível no storage.
    """

    m = db.get(SolicitacaoMestre, mid)
    if not m:
        raise HTTPException(404, "Solicitação não encontrada.")

    just = db.exec(
        select(LabInconsistenciaJustificativa)
        .where(LabInconsistenciaJustificativa.solicitacao_id == mid)
        .order_by(LabInconsistenciaJustificativa.id.desc())
    ).first()

    arq, caminho_arq = obter_arquivo_laudo_disponivel(db, mid, m.laudo_arquivo_id)

    paciente = db.get(Paciente, m.paciente_id)
    usuario_nome = getattr(user, "nome", "") or getattr(user, "username", "") or "Auditor da Secretaria"

    # Notificação ao laboratório sobre a decisão (sino do sistema). Falha aqui
    # nunca pode impedir a decisão em si.
    def _notificar(acao: str, parecer: str) -> None:
        try:
            from app.models.lab_exames import SigtapProcedimento
            from app.services.notificacoes_service import notificar_decisao_laudo

            lab = db.get(Laboratorio, m.laboratorio_id) if m.laboratorio_id else None
            itens = db.exec(
                select(ItemSolic).where(ItemSolic.solicitacao_id == m.id)
            ).all()
            procs = {
                p.id: p
                for p in (
                    db.exec(
                        select(SigtapProcedimento).where(
                            SigtapProcedimento.id.in_([i.sigtap_id for i in itens if i.sigtap_id])
                        )
                    ).all()
                    if itens
                    else []
                )
            }
            notificar_decisao_laudo(
                db,
                solicitacao_id=m.id or mid,
                laboratorio_id=m.laboratorio_id,
                paciente_nome=paciente.nome if paciente else "",
                paciente_cpf=(getattr(paciente, "cpf", "") or "") if paciente else "",
                laboratorio_nome=(lab.nome if lab else m.laboratorio_nome_snapshot or ""),
                acao=acao,
                parecer=parecer,
                auditor=usuario_nome,
                exames=[procs[i.sigtap_id].descricao for i in itens if i.sigtap_id in procs],
                data_agendada=m.data_agendada.isoformat() if m.data_agendada else "",
            )
            db.commit()
        except Exception:
            db.rollback()
            _log.warning("Falha ao notificar o laboratório sobre o laudo %s", mid, exc_info=True)

    if dados.acao == "aprovar":
        if not arq:
            raise HTTPException(400, "Arquivo de laudo não localizado para homologação.")
        if not caminho_arq:
            raise HTTPException(
                409,
                "O PDF do laudo não está mais disponível no storage do servidor. "
                "Não é possível aprovar sem o documento original. "
                "Solicite o reenvio ao laboratório para concluir este pedido.",
            )
        if not paciente:
            raise HTTPException(404, "Paciente não encontrado.")

        # Homologa laudo e vincula ao prontuário do paciente
        vincular_laudo_prontuario(db, m, paciente, arq, usuario_nome)
        if just:
            just.status_revisao = "aprovado"
            just.parecer_secretaria = dados.parecer.strip()
            just.revisado_por = usuario_nome
            just.revisado_em = datetime.utcnow()
            db.add(just)
        m.status = "realizado"
        m.status_auditoria = "aprovado_secretaria"
        db.add(m)
        db.commit()
        _notificar("aprovar", dados.parecer.strip())
        return {
            "ok": True,
            "novo_status": "realizado",
            "mensagem": "Laudo aprovado com sucesso pela Secretaria de Saúde. Exames homologados e anexados ao prontuário do paciente.",
        }
    else:
        parecer = dados.parecer.strip()
        if dados.acao == "rejeitar" and len(parecer) < 5:
            raise HTTPException(400, "Para rejeitar o laudo, informe um parecer com pelo menos 5 caracteres.")
        if dados.acao == "solicitar_reenvio" and len(parecer) < 5:
            parecer = (
                "PDF do laudo indisponível no storage do servidor. "
                "Solicitamos o reenvio do documento original para conclusão da auditoria."
            )

        # Rejeição/reenvio: retorna para o laboratório corrigir e enviar novo PDF
        m.status = "recepcionado"
        m.status_auditoria = "rejeitado_secretaria"
        if just:
            just.status_revisao = "rejeitado"
            just.parecer_secretaria = parecer
            just.revisado_por = usuario_nome
            just.revisado_em = datetime.utcnow()
            db.add(just)
        db.add(m)
        db.commit()
        _notificar(dados.acao, parecer)
        mensagem = (
            "Reenvio de laudo solicitado ao laboratório. O pedido retornou para a fila de coleta e o laboratório poderá anexar um novo PDF."
            if dados.acao == "solicitar_reenvio"
            else "Laudo rejeitado com parecer registrado. O pedido retornou para o laboratório corrigir a divergência e reenviar."
        )
        return {
            "ok": True,
            "novo_status": "recepcionado",
            "mensagem": mensagem,
        }

