from datetime import date
from decimal import Decimal
from difflib import get_close_matches

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.core.deps import get_current_user_senha_ok as get_current_user, get_db
from app.models.lab_exames import (
    LabSolicitacao,
    SigtapCbo,
    SigtapOcupacao,
    SigtapProcedimento,
)
from app.models.tfd import Paciente
from app.core.pagination import Pagina, paginar
from app.schemas.lab import (
    FaturarIn,
    LoteOut,
    ResumoLabOut,
    SigtapImportOut,
    SigtapIn,
    SigtapOut,
    SigtapVersaoOut,
    SolicitacaoIn,
    SolicitacaoOut,
    normalizar_complexidade_sigtap,
)
from app.schemas.lab_fase6 import (
    LabAprovarFaturamentoIn,
    LabContratoIn,
    LabContratoOut,
    LabContratoPrecoCustomizadoIn,
    LabContratoPrecoCustomizadoOut,
    LabContratoUpdateIn,
    LabContratosPainelOut,
    LabFaturamentoRelatorioPrestadorOut,
    LabFilaLiberacaoOut,
    LabFPOCompetenciaIn,
    LabFPOCompetenciaOut,
    LabFPOItemIn,
    LabFPOItemOut,
    LabLoteConsolidarIn,
    LabLoteOut,
    LabLotePreviaIn,
    LabLotePreviaOut,
    LabOrcamentoIn,
    LabOrcamentoOut,
    LabOrcamentoFilaIn,
    LabOrcamentoFilaOut,
    PacienteGastoDiaOut,
    PacienteGastosGeraisItemOut,
    PacienteGastosResumoOut,
)
from app.services.lab import (
    competencia_of,
    lote_bpa,
    lote_csv,
    marcar_faturado,
    prontos_faturar,
    resumo_lab,
)
from app.services.sigtap_valores import definir_valor_combinado
from app.services import rel_catalogo

router = APIRouter()


from app.services.busca import ilike_sem_acento
from app.services.permissoes import need_any_perm, need_perm, pode_cancelar_pedido


def _enriquecer(db: Session, obj: LabSolicitacao) -> SolicitacaoOut:
    pac = db.get(Paciente, obj.paciente_id)
    proc = db.get(SigtapProcedimento, obj.sigtap_id)
    return SolicitacaoOut(
        **obj.model_dump(),
        paciente_nome=pac.nome if pac else "?",
        procedimento_codigo=proc.codigo if proc else "?",
        procedimento_descricao=proc.descricao if proc else "?",
    )


def _enriquecer_lote(db: Session, rows: list[LabSolicitacao]) -> list[SolicitacaoOut]:
    if not rows:
        return []
    pac_ids = {o.paciente_id for o in rows if o.paciente_id}
    proc_ids = {o.sigtap_id for o in rows if o.sigtap_id}
    pacs = {p.id: p for p in db.exec(select(Paciente).where(Paciente.id.in_(pac_ids))).all()} if pac_ids else {}
    procs = {p.id: p for p in db.exec(select(SigtapProcedimento).where(SigtapProcedimento.id.in_(proc_ids))).all()} if proc_ids else {}
    return [
        SolicitacaoOut(
            **o.model_dump(),
            paciente_nome=pacs.get(o.paciente_id).nome if pacs.get(o.paciente_id) else "?",
            procedimento_codigo=procs.get(o.sigtap_id).codigo if procs.get(o.sigtap_id) else "?",
            procedimento_descricao=procs.get(o.sigtap_id).descricao if procs.get(o.sigtap_id) else "?",
        )
        for o in rows
    ]


# ---------- Resumo ----------
@router.get("/resumo", response_model=ResumoLabOut)
def resumo(
    competencia: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    db: Session = Depends(get_db),
    _=Depends(need_perm("lab_faturamento")),
):
    return resumo_lab(db, competencia)


# ---------- SIGTAP ----------
def _sigtap_para_out(r: SigtapProcedimento) -> SigtapOut:
    from app.services.sigtap_hierarquia import decompor_codigo_sigtap

    d = r.model_dump()
    d["codigo"] = d.get("codigo") or ""
    d["descricao"] = d.get("descricao") or ""
    d["complexidade"] = normalizar_complexidade_sigtap(d.get("complexidade"), default="")
    d["instrumento"] = (d.get("instrumento") or "BPA-C").strip() or "BPA-C"
    d["sexo"] = d.get("sexo") or ""
    d["tipos_fila_permitidos"] = d.get("tipos_fila_permitidos") or ""
    d["competencia"] = d.get("competencia") or ""
    d["codigo_faturamento_sigtap"] = d.get("codigo_faturamento_sigtap") or ""
    d["valor_sa"] = max(0.0, float(d.get("valor_sa") or 0.0))
    d["valor_sp"] = max(0.0, float(d.get("valor_sp") or 0.0))
    d["valor_sh"] = max(0.0, float(d.get("valor_sh") or 0.0))
    d["valor_combinado"] = max(0.0, float(d.get("valor_combinado") or 0.0))
    d["loinc_codigo"] = rel_catalogo.normalizar_codigo_exame(d.get("loinc_codigo"))
    d["gal_codigo"] = rel_catalogo.normalizar_codigo_exame(d.get("gal_codigo"))
    if not d.get("grupo_codigo") or not d.get("subgrupo_codigo") or not d.get("grupo_nome"):
        info = decompor_codigo_sigtap(r.codigo)
        d["grupo_codigo"] = d.get("grupo_codigo") or info["grupo_codigo"]
        d["grupo_nome"] = d.get("grupo_nome") or info["grupo_nome"]
        d["subgrupo_codigo"] = d.get("subgrupo_codigo") or info["subgrupo_codigo"]
        d["subgrupo_nome"] = d.get("subgrupo_nome") or info["subgrupo_nome"]
        d["forma_organizacao_codigo"] = d.get("forma_organizacao_codigo") or info["forma_organizacao"]
    return SigtapOut(**d)


@router.get("/sigtap/arvore")
def arvore_sigtap(
    grupo_codigo: str = Query(default="", max_length=2),
    subgrupo_codigo: str = Query(default="", max_length=4),
    cbo: str = Query(default="", max_length=10),
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_sigtap", "lab_fila", "lab_marcacao", "lab", "tfd_exames", "tfd_fila_lancamento", "tfd", "tfd_catalogo")),
):
    """Retorna a árvore hierárquica completa do SIGTAP dividida por Área (Grupo), Subgrupo e CBO."""
    from app.services.sigtap_hierarquia import obter_arvore_sigtap

    return obter_arvore_sigtap(
        db,
        grupo_codigo=grupo_codigo if isinstance(grupo_codigo, str) else "",
        subgrupo_codigo=subgrupo_codigo if isinstance(subgrupo_codigo, str) else "",
        cbo=cbo if isinstance(cbo, str) else "",
    )


@router.get("/sigtap", response_model=Pagina[SigtapOut])
def listar_sigtap(
    q: str = "",
    instrumento: str | None = Query(default=None, pattern="^(BPA-C|BPA-I|BPA-F|AIH|APAC|RAAS)?$"),
    apenas_laboratoriais: bool = Query(default=False),
    tipo_fila: str = Query(default=""),
    fila_id: int | None = Query(default=None),
    tipo_servico_id: int | None = Query(default=None),
    tipo_marcacao_direta_id: int | None = Query(default=None),
    grupo_codigo: str = Query(default="", max_length=2),
    subgrupo_codigo: str = Query(default="", max_length=4),
    cbo: str = Query(default="", max_length=10),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=100000),
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_sigtap", "lab_fila", "lab_marcacao", "lab", "tfd_exames", "tfd_fila_lancamento", "tfd", "tfd_catalogo", "cfg_exames", "cfg_geral", "cfg_filas")),
):
    from app.services.cbo_normalizacao import limpar_codigo_cbo

    p_q = q if isinstance(q, str) else ""
    p_inst = instrumento if isinstance(instrumento, str) and instrumento else None
    p_apenas_lab = apenas_laboratoriais if isinstance(apenas_laboratoriais, bool) else False
    p_tipo_fila = (tipo_fila if isinstance(tipo_fila, str) else "").strip()
    p_tipo_md_id = tipo_marcacao_direta_id if isinstance(tipo_marcacao_direta_id, int) else None
    p_fila_id = (
        fila_id
        if isinstance(fila_id, int) and fila_id > 0
        else (tipo_servico_id if isinstance(tipo_servico_id, int) and tipo_servico_id > 0 else None)
    )
    p_page = page if isinstance(page, int) and page > 0 else 1
    p_limit = limit if isinstance(limit, int) and limit > 0 else 100

    base = select(SigtapProcedimento).order_by(SigtapProcedimento.codigo)
    if p_inst:
        base = base.where(SigtapProcedimento.instrumento == p_inst)

    g_limpo = (grupo_codigo if isinstance(grupo_codigo, str) else "").strip()[:2]
    sg_limpo = (subgrupo_codigo if isinstance(subgrupo_codigo, str) else "").strip()[:4]
    cbo_limpo = limpar_codigo_cbo(cbo if isinstance(cbo, str) else "")
    if sg_limpo:
        base = base.where(
            (SigtapProcedimento.subgrupo_codigo == sg_limpo)
            | (SigtapProcedimento.codigo.like(f"{sg_limpo}%"))
        )
    elif g_limpo:
        base = base.where(
            (SigtapProcedimento.grupo_codigo == g_limpo)
            | (SigtapProcedimento.codigo.like(f"{g_limpo}%"))
        )

    if cbo_limpo:
        cods_cbo = list({
            c.procedimento_codigo
            for c in db.exec(select(SigtapCbo).where(SigtapCbo.cbo == cbo_limpo)).all()
            if c.procedimento_codigo
        })
        if not cods_cbo:
            return {"data": [], "total": 0, "page": 1, "pages": 1}
        base = base.where(SigtapProcedimento.codigo.in_(cods_cbo))

    if p_tipo_fila or p_tipo_md_id or p_fila_id or p_apenas_lab:
        from app.services.marcacao_direta_service import (
            resolver_filtro_exames_tipo_lancamento,
        )

        filtro_tipo = resolver_filtro_exames_tipo_lancamento(
            db,
            tipo_marcacao_id=p_tipo_md_id,
            tipo_fila_nome=p_tipo_fila or None,
            tipo_fila_id=p_fila_id,
        )
        if filtro_tipo.tem_restricao:
            if filtro_tipo.codigos or filtro_tipo.adicionais:
                codigos_permitidos = set(filtro_tipo.codigos) | set(
                    filtro_tipo.adicionais
                )
                base = base.where(
                    SigtapProcedimento.codigo.in_(sorted(codigos_permitidos))
                )
            elif filtro_tipo.prefixos:
                condicoes = [
                    SigtapProcedimento.codigo.like(f"{p}%")
                    for p in filtro_tipo.prefixos
                ]
                if not condicoes:
                    return {"data": [], "total": 0, "page": 1, "pages": 1}
                from sqlalchemy import or_

                if filtro_tipo.adicionais:
                    # Exames liberados explicitamente no serviço entram mesmo
                    # fora dos prefixos SIGTAP (ex.: códigos locais 99...).
                    condicoes.append(
                        SigtapProcedimento.codigo.in_(
                            sorted(filtro_tipo.adicionais)
                        )
                    )
                base = base.where(or_(*condicoes))
                for excluir in filtro_tipo.excluir_prefixos:
                    if filtro_tipo.adicionais:
                        base = base.where(
                            or_(
                                ~SigtapProcedimento.codigo.like(f"{excluir}%"),
                                SigtapProcedimento.codigo.in_(
                                    sorted(filtro_tipo.adicionais)
                                ),
                            )
                        )
                    else:
                        base = base.where(
                            ~SigtapProcedimento.codigo.like(f"{excluir}%")
                        )
            else:
                # Chave configurada com lista vazia = nenhum exame autorizado
                return {"data": [], "total": 0, "page": 1, "pages": 1}
        elif p_apenas_lab:
            # Laboratório: exames SIGTAP (0202...) + exames locais sem código
            # SIGTAP usados no contrato do laboratório (CA 15-3, D-Dímero etc.).
            from sqlalchemy import and_, or_

            base = base.where(
                or_(
                    SigtapProcedimento.codigo.like("0202%"),
                    and_(
                        SigtapProcedimento.codigo.like("99%"),
                        SigtapProcedimento.grupo_codigo.in_(["02", "99"]),
                        ~SigtapProcedimento.descricao.ilike("DESLOCAMENTO%"),
                        ~SigtapProcedimento.codigo_faturamento_sigtap.like("0803%"),
                    ),
                )
            )

    rows = list(db.exec(base).all())
    if p_q.strip():
        # Busca tolerante: remove acentos + espaços p/ "hemogra" achar HEMOGRAMA
        import unicodedata

        def norm(s: str) -> str:
            return "".join(
                c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn"
            )

        termo = norm(p_q.strip()).upper()
        rows = [
            r
            for r in rows
            if termo in norm(r.codigo).upper()
            or termo in norm(r.descricao).upper()
        ]
    total = len(rows)
    meta = paginar(total, p_page, p_limit)
    fatia = rows[meta["offset"]:meta["offset"] + p_limit]
    return {
        "data": [_sigtap_para_out(r) for r in fatia],
        "total": total,
        "page": meta["page"],
        "pages": meta["pages"],
    }


def _validar_codigos_rel_sigtap(data: SigtapIn) -> None:
    data.loinc_codigo = rel_catalogo.normalizar_codigo_exame(data.loinc_codigo)
    data.gal_codigo = rel_catalogo.normalizar_codigo_exame(data.gal_codigo)
    if data.loinc_codigo and not rel_catalogo.loinc_valido(data.loinc_codigo):
        raise HTTPException(
            400,
            f"LOINC '{data.loinc_codigo}' não pertence ao ValueSet oficial BRNomeExameLOINC do IG REL.",
        )
    if data.gal_codigo and not rel_catalogo.gal_valido(data.gal_codigo):
        raise HTTPException(
            400,
            f"GAL '{data.gal_codigo}' não pertence ao ValueSet oficial BRNomeExameGAL do IG REL.",
        )


@router.post("/sigtap", response_model=SigtapOut, status_code=201)
def criar_sigtap(
    data: SigtapIn,
    db: Session = Depends(get_db),
    user=Depends(need_any_perm("lab_sigtap", "cfg_exames", "usuarios", "tfd_catalogo", "cfg_filas", acoes=("criar",))),
):
    _validar_codigos_rel_sigtap(data)
    sem_cod = bool(data.sem_codigo_especifico)
    codigo = data.codigo.strip()
    cod_fat = (data.codigo_faturamento_sigtap or "").strip().replace(" ", "")

    if sem_cod:
        if not codigo:
            # Gerar código sequencial interno com prefixo 99 (sem colidir com legados 99999...)
            from app.services.contrato_local_import_service import gerar_proximo_codigo_local_99

            codigo = gerar_proximo_codigo_local_99(db)
        if cod_fat:
            cod_fat_limpo = "".join(filter(str.isdigit, cod_fat))
            if len(cod_fat_limpo) == 10:
                cod_fat = cod_fat_limpo
            proc_fat = db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == cod_fat)).first()
            if proc_fat:
                if not data.valor_sa and not data.valor_sp and not data.valor_sh:
                    data.valor_sa = proc_fat.valor_sa
                    data.valor_sp = proc_fat.valor_sp
                    data.valor_sh = proc_fat.valor_sh
                if not data.complexidade:
                    data.complexidade = proc_fat.complexidade
                if not data.instrumento:
                    data.instrumento = proc_fat.instrumento
    else:
        cod_limpo = "".join(filter(str.isdigit, codigo))
        if len(cod_limpo) != 10:
            raise HTTPException(400, "O código SIGTAP padrão deve conter exatamente 10 dígitos numéricos.")
        codigo = cod_limpo

    if db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == codigo)).first():
        raise HTTPException(400, f"Código SIGTAP ou identificador '{codigo}' já cadastrado.")

    ref_codigo = cod_fat or codigo
    dump = data.model_dump()
    dump["codigo"] = codigo
    dump["descricao"] = data.descricao.strip().upper()
    dump["sem_codigo_especifico"] = sem_cod
    dump["codigo_faturamento_sigtap"] = cod_fat
    dump["origem_manual"] = True
    dump["grupo_codigo"] = ref_codigo[:2] if len(ref_codigo) >= 2 else "99"
    dump["subgrupo_codigo"] = ref_codigo[:4] if len(ref_codigo) >= 4 else "9999"
    dump["forma_organizacao_codigo"] = ref_codigo[:6] if len(ref_codigo) >= 6 else "999999"
    dump["competencia"] = date.today().strftime("%Y-%m")
    obj = SigtapProcedimento(**dump)
    db.add(obj)
    # O valor do contrato local é único por código: grava também no mapa
    # global para que todos os tipos de fila/serviço enxerguem o mesmo valor.
    definir_valor_combinado(
        db,
        obj.codigo,
        obj.valor_combinado,
        atualizar_procedimentos=False,
    )
    db.commit()
    db.refresh(obj)
    return _sigtap_para_out(obj)


@router.put("/sigtap/{sid}", response_model=SigtapOut)
def atualizar_sigtap(
    sid: int,
    data: SigtapIn,
    db: Session = Depends(get_db),
    user=Depends(need_any_perm("lab_sigtap", "cfg_exames", "usuarios", "tfd_catalogo", acoes=("editar",))),
):
    _validar_codigos_rel_sigtap(data)
    obj = db.get(SigtapProcedimento, sid)
    if not obj:
        raise HTTPException(404, "Procedimento SIGTAP não encontrado.")

    codigo_anterior = (obj.codigo or "").strip()
    sem_cod = bool(data.sem_codigo_especifico)
    codigo = (data.codigo or "").strip()
    cod_fat = (data.codigo_faturamento_sigtap or "").strip().replace(" ", "")

    if sem_cod:
        if not codigo:
            codigo = obj.codigo
        if cod_fat:
            cod_fat_limpo = "".join(filter(str.isdigit, cod_fat))
            if len(cod_fat_limpo) != 10:
                raise HTTPException(400, "O código SIGTAP para faturamento deve conter exatamente 10 dígitos numéricos.")
            cod_fat = cod_fat_limpo
            proc_fat = db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == cod_fat)).first()
            if proc_fat:
                if not data.valor_sa and not data.valor_sp and not data.valor_sh:
                    data.valor_sa = proc_fat.valor_sa
                    data.valor_sp = proc_fat.valor_sp
                    data.valor_sh = proc_fat.valor_sh
                if not data.complexidade:
                    data.complexidade = proc_fat.complexidade
                if not data.instrumento:
                    data.instrumento = proc_fat.instrumento
    else:
        cod_limpo = "".join(filter(str.isdigit, codigo))
        if len(cod_limpo) != 10:
            raise HTTPException(400, "O código SIGTAP padrão deve conter exatamente 10 dígitos numéricos.")
        if cod_limpo.startswith("99999"):
            raise HTTPException(400, "Informe um código SIGTAP oficial de 10 dígitos ou marque 'sem código específico' e vincule o código SIGTAP oficial.")
        codigo = cod_limpo

    if codigo != obj.codigo:
        existente = db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == codigo, SigtapProcedimento.id != sid)).first()
        if existente:
            raise HTTPException(
                400,
                f"Já existe outro procedimento com o código '{codigo}'. Para vincular este item legado a esse código oficial no BPA, marque 'Procedimento não tem código específico no SIGTAP' e selecione '{codigo}' no campo de faturamento SUS.",
            )

    ref_codigo = cod_fat or codigo
    obj.codigo = codigo
    obj.descricao = data.descricao.strip().upper()
    obj.complexidade = data.complexidade
    obj.instrumento = data.instrumento
    obj.valor_sa = data.valor_sa
    obj.valor_sp = data.valor_sp
    obj.valor_sh = data.valor_sh
    # Campos que também controlam os tipos de fila/serviço só são alterados
    # quando enviados explicitamente. A tela da Tabela Oficial SIGTAP edita
    # apenas dados cadastrais e não pode apagar o Valor Contrato Local nem as
    # liberações por fila já configuradas.
    campos_enviados = getattr(data, "model_fields_set", set())
    if "valor_combinado" in campos_enviados:
        obj.valor_combinado = data.valor_combinado
    if "tipos_fila_permitidos" in campos_enviados:
        obj.tipos_fila_permitidos = data.tipos_fila_permitidos
    if "sexo" in campos_enviados:
        obj.sexo = data.sexo
    if "loinc_codigo" in campos_enviados:
        obj.loinc_codigo = data.loinc_codigo
    if "gal_codigo" in campos_enviados:
        obj.gal_codigo = data.gal_codigo
    obj.sem_codigo_especifico = sem_cod
    obj.codigo_faturamento_sigtap = cod_fat
    obj.grupo_codigo = ref_codigo[:2] if len(ref_codigo) >= 2 else (obj.grupo_codigo or "99")
    obj.subgrupo_codigo = ref_codigo[:4] if len(ref_codigo) >= 4 else (obj.subgrupo_codigo or "9999")
    obj.forma_organizacao_codigo = ref_codigo[:6] if len(ref_codigo) >= 6 else (obj.forma_organizacao_codigo or "999999")

    # Mantém o mapa global alinhado: o valor vale para todos os tipos de fila.
    definir_valor_combinado(
        db,
        obj.codigo,
        obj.valor_combinado,
        codigo_anterior=codigo_anterior,
    )

    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _sigtap_para_out(obj)


@router.get("/sigtap/cbos")
def listar_cbos_sigtap(
    procedimento_codigo: str = Query(default="", max_length=20),
    grupo_codigo: str = Query(default="", max_length=2),
    subgrupo_codigo: str = Query(default="", max_length=4),
    q: str = Query(default="", max_length=80),
    limit: int = Query(default=1000, ge=1, le=10000),
    incluir_profissionais: bool = Query(default=True),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """CBOs autorizados por procedimento (Tabela Unificada SIGTAP), busca completa em todas as ocupações e profissionais vinculados.

    ``incluir_profissionais=false`` devolve apenas o catálogo (CBO + descrição),
    sem cruzar com a lista de médicos. É o modo usado pelas telas que só precisam
    preencher um seletor de CBO e evita o custo de matching por profissional.
    """
    import re as _re

    from app.models.cadastros_saude import Medico
    from app.models.tfd import Especialidade as _Esp
    from app.api.v1.tfd import MAPA_ESPECIALIDADES_CANONICAS
    from app.services.cbo_normalizacao import (
        CBO_TERMOS_POR_CODIGO,
        chave_semantica_cbo,
        comparar_nomes_cbo,
        limpar_codigo_cbo,
        sanitizar_texto_cbo,
    )

    cod = "".join(c for c in (procedimento_codigo if isinstance(procedimento_codigo, str) else "") if c.isdigit())
    g_cod = (grupo_codigo if isinstance(grupo_codigo, str) else "").strip()[:2]
    sg_cod = (subgrupo_codigo if isinstance(subgrupo_codigo, str) else "").strip()[:4]
    termo_raw = (q if isinstance(q, str) else "").strip()
    p_limit = limit if isinstance(limit, int) and limit > 0 else 1000
    # O enriquecimento com profissionais é a parte cara (matching de CBO).
    # No caminho universal sem procedimento, limita o volume para proteger a API.
    if incluir_profissionais and not cod:
        p_limit = min(p_limit, 2000)
    termo = sanitizar_texto_cbo(termo_raw)
    out: list[dict] = []

    def _eh_tudo_maiusculo(s: str) -> bool:
        return len(s) > 3 and s == s.upper() and s != s.lower()

    _PRIORIDADE_ORIGEM = {"sigtap": 0, "profissional": 1, "catalogo": 2, "canonico": 3}

    medicos_ativos = [
        m
        for m in db.exec(
            select(Medico)
            .where(Medico.ativo != False)  # noqa: E712
            .where(~Medico.cbo_codigo.like("7823%"))
            .order_by(Medico.nome)
        ).all()
        if "motorista" not in (m.nome or "").lower()
    ]

    def _dados_profissional(m) -> dict:
        conselho = (
            f"{m.conselho_tipo or 'CRM'}/{m.conselho_uf or 'MG'} {m.crm}".strip()
            if m.crm
            else ""
        )
        return {
            "id": m.id,
            "nome": m.nome,
            "cbo_codigo": m.cbo_codigo or "",
            "conselho": conselho,
            "especialidades": m.especialidades or m.especialidade or "",
        }

    def _montar_indice_profissionais() -> dict[str, list[dict]]:
        """Indexa cada profissional uma única vez pelos CBOs canônicos que atende.

        A implementação anterior comparava cada item do catálogo com todos os
        médicos usando similaridade de texto (O(itens x médicos)). Com 5.000
        itens e 383 médicos isso passava de 1,9 milhão de comparações fuzzy e
        travava um worker por dezenas de minutos. O índice reduz para O(itens).
        """
        indice: dict[str, list[dict]] = {}
        for m in medicos_ativos:
            dados = _dados_profissional(m)
            codigos: set[str] = set()
            cod = limpar_codigo_cbo(getattr(m, "cbo_codigo", ""))
            if cod:
                codigos.add(cod)
            desc_m = (getattr(m, "cbo_descricao", "") or "").strip()
            if desc_m:
                _chave, sug = chave_semantica_cbo(desc_m)
                if sug:
                    codigos.add(sug)
            partes = [getattr(m, "especialidade", "") or ""]
            partes.extend(_re.split(r"[,;/|]", getattr(m, "especialidades", "") or ""))
            for esp in partes:
                esp = (esp or "").strip()
                if not esp:
                    continue
                _chave, sug = chave_semantica_cbo(esp)
                if sug:
                    codigos.add(sug)
            for c in codigos:
                indice.setdefault(c, []).append(dados)
        return indice

    def _anexar_profissionais(
        itens: list[dict], indice: dict[str, list[dict]]
    ) -> list[dict]:
        for item in itens:
            cod_item = limpar_codigo_cbo(item.get("cbo"))
            cods = {cod_item} if cod_item else set()
            _chave, sug = chave_semantica_cbo(item.get("descricao", "") or "")
            if sug:
                cods.add(sug)
            profs: list[dict] = []
            vistos: set[int] = set()
            for c in cods:
                for p in indice.get(c, ()):
                    pid = p.get("id")
                    if pid is not None:
                        if pid in vistos:
                            continue
                        vistos.add(pid)
                    profs.append(p)
            item["total_profissionais"] = len(profs)
            item["profissionais"] = profs
        return itens

    indice_prof = _montar_indice_profissionais() if incluir_profissionais else {}

    def _filtrar_por_termo(itens: list[dict]) -> list[dict]:
        """Busca textual rápida; só cai na similaridade quando não há match literal."""
        if not termo:
            return itens
        filtrados = [
            c
            for c in itens
            if termo in sanitizar_texto_cbo(c.get("cbo") or "")
            or termo in sanitizar_texto_cbo(c.get("descricao") or "")
        ]
        if filtrados:
            return filtrados

        # 1) Equivalência semântica (ex.: "gastrologista"/"gastrologia" ->
        # Gastroenterologista). Usa os termos canônicos do CBO sugerido, sem
        # recalcular similaridade para cada item do catálogo.
        _chave_alvo, cbo_alvo = chave_semantica_cbo(termo_raw)
        termos_alvo = CBO_TERMOS_POR_CODIGO.get(cbo_alvo, ()) if cbo_alvo else ()
        if termos_alvo:
            normalizados = [
                (sanitizar_texto_cbo(c.get("descricao") or ""), c) for c in itens
            ]
            # Termos mais específicos primeiro ("gastroenterolog" antes de
            # "gastro"), evitando casar "gastronomia" com gastrologia.
            for termo_alvo in sorted(termos_alvo, key=len, reverse=True):
                semanticos = [c for desc, c in normalizados if termo_alvo in desc]
                if semanticos:
                    return semanticos[:p_limit]

        # 2) Erros de digitação: get_close_matches usa real_quick_ratio/
        # quick_ratio como pré-filtro. Antes o termo era comparado com TODOS
        # os itens via comparar_nomes_cbo a cada tecla, travando o worker.
        candidatos: list[tuple[str, dict]] = [
            (sanitizar_texto_cbo(c.get("descricao") or ""), c) for c in itens
        ]
        nomes = [n for n, _ in candidatos if n]
        if nomes:
            proximos = set(
                get_close_matches(termo, nomes, n=min(200, max(50, p_limit)), cutoff=0.6)
            )
            if proximos:
                tolerantes = [
                    c
                    for n, c in candidatos
                    if n in proximos
                    and comparar_nomes_cbo(termo_raw, c.get("descricao") or "") >= 0.85
                ]
                if tolerantes:
                    return tolerantes[:p_limit]

        return []

    def _deduplicar_cbos(itens: list[dict]) -> list[dict]:
        por_cbo: dict[str, dict] = {}
        for item in itens:
            cbo_norm = limpar_codigo_cbo(item.get("cbo")) or (item.get("cbo") or "").strip()
            if not cbo_norm:
                continue
            desc_atual = (item.get("descricao") or "").strip()
            orig_atual = item.get("origem", "sigtap")
            if cbo_norm not in por_cbo:
                por_cbo[cbo_norm] = {"cbo": cbo_norm, "descricao": desc_atual, "origem": orig_atual}
            else:
                prev = por_cbo[cbo_norm]
                desc_prev = prev["descricao"]
                prio_prev = _PRIORIDADE_ORIGEM.get(prev["origem"], 9)
                prio_atual = _PRIORIDADE_ORIGEM.get(orig_atual, 9)
                prefere_nova = (
                    (prio_atual < prio_prev and bool(desc_atual) and not desc_atual.startswith("CBO "))
                    or (
                        prio_atual == prio_prev
                        and (
                            (len(desc_atual) > len(desc_prev) and not desc_atual.startswith("CBO "))
                            or (_eh_tudo_maiusculo(desc_prev) and desc_atual and not _eh_tudo_maiusculo(desc_atual) and not desc_atual.startswith("CBO "))
                        )
                    )
                    or (not desc_prev and bool(desc_atual))
                )
                if prefere_nova:
                    por_cbo[cbo_norm] = {"cbo": cbo_norm, "descricao": desc_atual, "origem": orig_atual}
        base = list(por_cbo.values())[:p_limit]
        if not incluir_profissionais:
            return base
        return _anexar_profissionais(base, indice_prof)

    if cod:
        # Quando um procedimento é informado, traz estritamente os CBOs autorizados para ele no SIGTAP
        for c in db.exec(
            select(SigtapCbo).where(SigtapCbo.procedimento_codigo == cod).order_by(SigtapCbo.cbo)
        ).all():
            out.append({"cbo": c.cbo, "descricao": c.descricao or "", "origem": "sigtap"})

        if out:
            return _deduplicar_cbos(_filtrar_por_termo(out))

    # Filtro opcional por Área / Subgrupo SIGTAP quando nenhum procedimento específico foi passado
    if not cod and (sg_cod or g_cod):
        pref = sg_cod or g_cod
        procs_esc = list(
            db.exec(
                select(SigtapProcedimento.codigo).where(
                    (SigtapProcedimento.subgrupo_codigo == sg_cod)
                    if sg_cod
                    else (SigtapProcedimento.grupo_codigo == g_cod)
                )
            ).all()
        )
        if not procs_esc:
            procs_esc = list(
                db.exec(select(SigtapProcedimento.codigo).where(SigtapProcedimento.codigo.like(f"{pref}%"))).all()
            )
        if procs_esc:
            for ini in range(0, len(procs_esc), 400):
                bloco = procs_esc[ini : ini + 400]
                for sc in db.exec(select(SigtapCbo).where(SigtapCbo.procedimento_codigo.in_(bloco))).all():
                    out.append({"cbo": sc.cbo, "descricao": sc.descricao or "", "origem": "sigtap"})

    if not out and not cod:
        # Busca universal em TODOS os CBOs do SIGTAP, ocupações e profissionais cadastrados (filtra ANTES de limitar)
        for cbo, desc in db.exec(select(SigtapCbo.cbo, SigtapCbo.descricao).distinct()).all():
            out.append({"cbo": cbo, "descricao": desc or "", "origem": "sigtap"})

        for oc in db.exec(select(SigtapOcupacao).where(SigtapOcupacao.ativo == True)).all():  # noqa: E712
            out.append({"cbo": oc.cbo, "descricao": oc.descricao or "", "origem": "sigtap"})

        for m in medicos_ativos:
            mc = limpar_codigo_cbo(getattr(m, "cbo_codigo", ""))
            if mc:
                out.append({"cbo": mc, "descricao": (getattr(m, "cbo_descricao", "") or "").strip() or f"CBO {mc}", "origem": "profissional"})

    # Incluir especialidades locais cadastradas e mapa canônico para cobertura completa
    for e in db.exec(select(_Esp).where(_Esp.ativo == True).limit(500)).all():  # noqa: E712
        out.append({"cbo": e.codigo_cbo, "descricao": e.nome or "", "origem": "catalogo"})

    for _, cbo_canon, nome_canon in MAPA_ESPECIALIDADES_CANONICAS:
        out.append({"cbo": cbo_canon, "descricao": nome_canon, "origem": "canonico"})

    return _deduplicar_cbos(_filtrar_por_termo(out))


# ---------- Solicitações ----------
@router.get("/solicitacoes", response_model=Pagina[SolicitacaoOut])
def listar_solicitacoes(
    status_: str | None = Query(default=None, alias="status"),
    laboratorio: str = "",
    de: date | None = None,
    ate: date | None = None,
    competencia: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=100000),
    db: Session = Depends(get_db),
    _=Depends(need_perm("lab_marcacao")),
):
    from sqlmodel import func as sm_func
    base = select(LabSolicitacao).order_by(LabSolicitacao.data_solicitacao.desc())
    filtros = []
    if status_:
        filtros.append(LabSolicitacao.status == status_)
    if laboratorio:
        filtros.append(ilike_sem_acento(db, LabSolicitacao.laboratorio, laboratorio))
    if de:
        filtros.append(LabSolicitacao.data_solicitacao >= de)
    if ate:
        filtros.append(LabSolicitacao.data_solicitacao <= ate)
    if competencia:
        filtros.append(LabSolicitacao.competencia == competencia)
    if filtros:
        base = (
            select(LabSolicitacao)
            .where(*filtros)
            .order_by(LabSolicitacao.data_solicitacao.desc())
        )
    total = db.exec(select(sm_func.count()).select_from(base.subquery())).one() or 0
    meta = paginar(total, page, limit)
    rows = db.exec(base.offset(meta["offset"]).limit(limit)).all()
    return {
        "data": _enriquecer_lote(db, list(rows)),
        "total": total,
        "page": meta["page"],
        "pages": meta["pages"],
    }


@router.post("/solicitacoes", response_model=SolicitacaoOut, status_code=201)
def criar_solicitacao(
    data: SolicitacaoIn, db: Session = Depends(get_db), ator=Depends(need_perm("lab_marcacao", "criar"))
):
    from app.services.permissoes import exige_sem_retroativo

    exige_sem_retroativo(ator, getattr(data, "data_solicitacao", None), True)
    if not db.get(Paciente, data.paciente_id):
        raise HTTPException(404, "Paciente não encontrado")
    if not db.get(SigtapProcedimento, data.sigtap_id):
        raise HTTPException(404, "Procedimento SIGTAP não encontrado")
    payload = data.model_dump()
    if not payload["competencia"]:
        payload["competencia"] = competencia_of(data.data_solicitacao)
    obj = LabSolicitacao(**payload)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _enriquecer(db, obj)


@router.get("/solicitacoes/{sid}", response_model=SolicitacaoOut)
def obter_solicitacao(sid: int, db: Session = Depends(get_db), _=Depends(need_perm("lab_marcacao"))):
    obj = db.get(LabSolicitacao, sid)
    if not obj:
        raise HTTPException(404, "Solicitação não encontrada")
    return _enriquecer(db, obj)


@router.put("/solicitacoes/{sid}", response_model=SolicitacaoOut)
def atualizar_solicitacao(
    sid: int, data: SolicitacaoIn, db: Session = Depends(get_db), ator=Depends(need_perm("lab_marcacao", "editar"))
):
    from app.services.permissoes import exige_sem_retroativo

    obj = db.get(LabSolicitacao, sid)
    if not obj:
        raise HTTPException(404, "Solicitação não encontrada")
    exige_sem_retroativo(
        ator,
        getattr(data, "data_solicitacao", None),
        getattr(data, "data_solicitacao", None) != obj.data_solicitacao,
    )
    if not db.get(Paciente, data.paciente_id):
        raise HTTPException(404, "Paciente não encontrado")
    if not db.get(SigtapProcedimento, data.sigtap_id):
        raise HTTPException(404, "Procedimento SIGTAP não encontrado")
    payload = data.model_dump()
    if not payload["competencia"]:
        payload["competencia"] = competencia_of(data.data_solicitacao)
    for k, v in payload.items():
        setattr(obj, k, v)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return _enriquecer(db, obj)


@router.delete("/solicitacoes/{sid}", status_code=status.HTTP_204_NO_CONTENT)
def excluir_solicitacao(
    sid: int,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    obj = db.get(LabSolicitacao, sid)
    if not obj:
        raise HTTPException(404, "Solicitação não encontrada")
    pode_cancelar_pedido(
        user,
        obj,
        telas_gestao=("lab_marcacao",),
        status_pendentes_criador=frozenset({"solicitado", "agendado", "pendente", ""}),
        verificar_unidade=False,
        verificar_laboratorio=False,
    )
    db.delete(obj)
    db.commit()


# ---------- Faturamento BPA ----------
@router.get("/prontos-faturar", response_model=Pagina[SolicitacaoOut])
def listar_prontos(
    competencia: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=100000),
    db: Session = Depends(get_db),
    _=Depends(need_perm("lab_faturamento")),
):
    from app.core.pagination import paginar as _paginar
    todos = prontos_faturar(db, competencia)
    total = len(todos)
    meta = _paginar(total, page, limit)
    fatia = todos[meta["offset"]:meta["offset"] + limit]
    return {
        "data": [_enriquecer(db, o) for o in fatia],
        "total": total,
        "page": meta["page"],
        "pages": meta["pages"],
    }


@router.post("/marcar-faturado")
def marcar(
    data: FaturarIn, db: Session = Depends(get_db), _=Depends(need_perm("lab_faturamento", "criar"))
):
    return marcar_faturado(db, data.ids)


@router.get("/lote", response_model=LoteOut)
def ver_lote(
    competencia: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    db: Session = Depends(get_db),
    _=Depends(need_perm("lab_faturamento")),
):
    itens = lote_bpa(db, competencia)
    return {"competencia": competencia, "total": sum(i["qtd"] for i in itens), "itens": itens}


@router.get("/exportar-lote")
def exportar_lote(
    competencia: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    db: Session = Depends(get_db),
    _=Depends(need_perm("lab_faturamento")),
):
    csv = lote_csv(db, competencia)
    return Response(
        content=csv,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=lote_bpa_{competencia}.csv"},
    )


# ---------- Exportações XLSX ----------
@router.get("/sigtap/exportar")
def exportar_sigtap(
    q: str = "",
    instrumento: str | None = Query(default=None, pattern="^(BPA-C|BPA-I|BPA-F|AIH|APAC|RAAS)?$"),
    grupo_codigo: str = Query(default="", max_length=2),
    subgrupo_codigo: str = Query(default="", max_length=4),
    cbo: str = Query(default="", max_length=10),
    db: Session = Depends(get_db),
    ator=Depends(need_perm("lab_sigtap")),
):
    """Tabela SIGTAP em XLSX respeitando busca/instrumento/área/subgrupo/CBO ativos."""
    from app.services.export_xlsx import resposta_xlsx
    from app.services.cbo_normalizacao import limpar_codigo_cbo

    import unicodedata

    def norm(s: str) -> str:
        return "".join(
            c for c in unicodedata.normalize("NFD", s or "") if unicodedata.category(c) != "Mn"
        )

    base = select(SigtapProcedimento).order_by(SigtapProcedimento.codigo)
    if instrumento:
        base = base.where(SigtapProcedimento.instrumento == instrumento)
    sg_limpo = (subgrupo_codigo or "").strip()[:4]
    g_limpo = (grupo_codigo or "").strip()[:2]
    cbo_limpo = limpar_codigo_cbo(cbo)
    if sg_limpo:
        base = base.where((SigtapProcedimento.subgrupo_codigo == sg_limpo) | (SigtapProcedimento.codigo.like(f"{sg_limpo}%")))
    elif g_limpo:
        base = base.where((SigtapProcedimento.grupo_codigo == g_limpo) | (SigtapProcedimento.codigo.like(f"{g_limpo}%")))
    if cbo_limpo:
        cods_cbo = list({c.procedimento_codigo for c in db.exec(select(SigtapCbo).where(SigtapCbo.cbo == cbo_limpo)).all() if c.procedimento_codigo})
        base = base.where(SigtapProcedimento.codigo.in_(cods_cbo)) if cods_cbo else base.where(SigtapProcedimento.id == -1)
    rows = list(db.exec(base).all())
    if q.strip():
        termo = norm(q.strip()).upper()
        rows = [r for r in rows if termo in norm(r.codigo).upper() or termo in norm(r.descricao).upper()]
    linhas = [{
        "codigo": r.codigo, "descricao": r.descricao,
        "complexidade": r.complexidade or "", "instrumento": r.instrumento or "",
        "valor_sa": getattr(r, "valor_sa", 0) or 0,
        "valor_sp": getattr(r, "valor_sp", 0) or 0,
        "valor_sh": getattr(r, "valor_sh", 0) or 0,
    } for r in rows[:20000]]
    return resposta_xlsx(
        "Tabela SIGTAP", getattr(ator, "nome", "") or getattr(ator, "username", ""),
        [
            {"chave": "codigo", "rotulo": "Código", "largura": 16},
            {"chave": "descricao", "rotulo": "Descrição", "largura": 52},
            {"chave": "complexidade", "rotulo": "Complexidade", "largura": 14},
            {"chave": "instrumento", "rotulo": "Instrumento", "largura": 14},
            {"chave": "valor_sa", "rotulo": "Valor SA (R$)", "largura": 14, "formato": "moeda"},
            {"chave": "valor_sp", "rotulo": "Valor SP (R$)", "largura": 14, "formato": "moeda"},
            {"chave": "valor_sh", "rotulo": "Valor SH (R$)", "largura": 14, "formato": "moeda"},
        ],
        linhas, "sigtap",
    )


@router.get("/solicitacoes/exportar")
def exportar_solicitacoes(
    status_: str | None = Query(default=None, alias="status"),
    laboratorio: str = "",
    competencia: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    db: Session = Depends(get_db),
    ator=Depends(need_perm("lab_marcacao")),
):
    """Solicitações lab em XLSX respeitando os filtros ativos."""
    from app.services.export_xlsx import resposta_xlsx

    base = select(LabSolicitacao).order_by(LabSolicitacao.data_solicitacao.desc())
    filtros = []
    if status_:
        filtros.append(LabSolicitacao.status == status_)
    if laboratorio:
        filtros.append(ilike_sem_acento(db, LabSolicitacao.laboratorio, laboratorio))
    if competencia:
        filtros.append(LabSolicitacao.competencia == competencia)
    if filtros:
        base = select(LabSolicitacao).where(*filtros).order_by(LabSolicitacao.data_solicitacao.desc())
    linhas = []
    for o in list(db.exec(base).all())[:20000]:
        e = _enriquecer(db, o)
        linhas.append({
            "paciente": e.paciente_nome, "codigo": e.procedimento_codigo,
            "procedimento": e.procedimento_descricao, "data": o.data_solicitacao,
            "laboratorio": o.laboratorio or "", "status": o.status,
            "competencia": o.competencia or "",
        })
    return resposta_xlsx(
        "Solicitações de exames", getattr(ator, "nome", "") or getattr(ator, "username", ""),
        [
            {"chave": "paciente", "rotulo": "Paciente", "largura": 32},
            {"chave": "codigo", "rotulo": "Código SIGTAP", "largura": 16},
            {"chave": "procedimento", "rotulo": "Procedimento", "largura": 44},
            {"chave": "data", "rotulo": "Data", "largura": 14, "formato": "data"},
            {"chave": "laboratorio", "rotulo": "Laboratório", "largura": 24},
            {"chave": "status", "rotulo": "Status", "largura": 14},
            {"chave": "competencia", "rotulo": "Competência", "largura": 12},
        ],
        linhas, "solicitacoes_lab",
    )


# ---------- SIGTAP: importação Tabela Unificada DATASUS ----------
@router.get("/sigtap/versoes", response_model=list[SigtapVersaoOut])
def versoes_sigtap(
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_sigtap", "lab_fila", "lab_marcacao", "lab", "tfd_exames", "tfd_fila_lancamento", "tfd", "tfd_catalogo", "cfg_exames", "cfg_geral")),
):
    """Histórico de cargas SIGTAP com competência (mês/ano)."""
    from app.models.lab_exames import SigtapVersao

    rows = list(db.exec(select(SigtapVersao).order_by(SigtapVersao.id.desc()).limit(60)).all())
    out = []
    for v in rows:
        d = v.model_dump()
        try:
            d["criado_em"] = v.criado_em.strftime("%d/%m/%Y %H:%M") if v.criado_em else ""
        except Exception:
            d["criado_em"] = ""
        out.append(SigtapVersaoOut(**d))
    return out


@router.get("/sigtap/modelo")
def modelo_sigtap():
    """Modelo CSV de carga (layout esperado)."""
    from fastapi import Response

    csv_text = (
        "CO_PROCEDIMENTO;NO_PROCEDIMENTO;TP_COMPLEXIDADE;TP_SEXO;VL_IDADE_MIN;VL_IDADE_MAX;"
        "QT_MAXIMA;VL_PONTOS;VL_SA;VL_SP;VL_SH;TP_INSTRUMENTO\n"
        "0202010473;DOSAGEM DE GLICOSE;AB;B;0;130;99;0;1,85;0,00;0,00;BPA-C\n"
        "0404010011;TRAQUEOSTOMIA;AC;B;0;130;1;0;0,00;150,00;200,00;AIH\n"
    )
    return Response(
        content=csv_text.encode("utf-8-sig"),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="modelo_sigtap.csv"'},
    )


@router.post("/sigtap/importar", response_model=SigtapImportOut)
def importar_sigtap(
    file: UploadFile = File(...),
    competencia: str = Query(pattern=r"^\d{4}-\d{2}$"),
    simular: bool = Query(default=True),
    db: Session = Depends(get_db),
    ator=Depends(need_any_perm("lab_sigtap", "tfd_catalogo", "usuarios", "cfg_geral", "tfd")),
):
    """Carga mensal SIGTAP (.zip oficial ou .txt/.csv). Simula antes de aplicar."""
    from app.services.sigtap_import import importar_sigtap as _importar

    nome = (file.filename or "arquivo").lower()
    if not nome.endswith((".zip", ".txt", ".csv", ".dat")):
        raise HTTPException(400, "Envie .zip, .txt ou .csv do layout SIGTAP")
    raw = file.file.read(60 * 1024 * 1024 + 1)
    if not raw:
        raise HTTPException(400, "Arquivo vazio")
    if len(raw) > 60 * 1024 * 1024:
        raise HTTPException(400, "Arquivo acima de 60MB")
    stats = _importar(db, [(file.filename or "arquivo", raw)], competencia,
                      getattr(ator, "nome", "") or getattr(ator, "username", ""), simular)
    return SigtapImportOut(**stats)


@router.post("/sigtap/buscar-automatico", response_model=SigtapImportOut)
def buscar_sigtap_automatico(
    competencia: str = Query(pattern=r"^\d{4}-\d{2}$"),
    simular: bool = Query(default=True),
    db: Session = Depends(get_db),
    ator=Depends(need_any_perm("lab_sigtap", "tfd_catalogo", "usuarios", "cfg_geral", "tfd")),
):
    """Tenta baixar o arquivo mensal da Tabela Unificada pelo FTP oficial do DATASUS/TUP.

    A sincronização segue o mesmo modelo da Tabela SIA: conexão anônima ao FTP,
    listagem do diretório oficial e download do pacote da competência.
    Caso o FTP esteja indisponível no momento do disparo, retorna exceção
    amigável orientando o uso do upload manual como fallback.
    Fonte oficial: ftp://ftp2.datasus.gov.br/pub/sistemas/tup/downloads
    """
    from app.services.sigtap_import import importar_sigtap as _importar
    from app.services.sigtap_sync import (
        SIGTAP_FTP_URL,
        baixar_tabela_unificada_datasus,
    )

    pacote = baixar_tabela_unificada_datasus(competencia=competencia, timeout=15)
    if not pacote:
        raise HTTPException(
            status_code=503,
            detail=(
                "O FTP oficial do DATASUS/TUP está temporariamente indisponível ou "
                f"inacessível no momento ({SIGTAP_FTP_URL}). Baixe o arquivo mensal "
                "compactado (.zip) da Tabela Unificada nesse FTP e utilize a importação "
                "manual de arquivo logo abaixo."
            ),
        )

    comp_encontrada, nome_arq, raw_bytes = pacote
    stats = _importar(
        db,
        [(nome_arq, raw_bytes)],
        comp_encontrada or competencia,
        getattr(ator, "nome", "") or getattr(ator, "username", ""),
        simular,
        origem="datasus_auto" if not simular else "simulacao",
    )
    return SigtapImportOut(**stats)


class SigtapAutoSyncConfigIn(BaseModel):
    sigtap_sync_automatica: bool | None = None
    sigtap_sync_intervalo_horas: int | None = Field(default=None, ge=1, le=720)


@router.get("/sigtap/auto-sync")
def status_auto_sync_sigtap(
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_sigtap", "tfd_catalogo", "usuarios", "cfg_geral", "tfd")),
):
    """Status e agendamento da rotina periódica de atualização automática do SIGTAP/DATASUS."""
    from app.models.integracoes import IntegrationSettings
    from app.services.sigtap_sync import is_sigtap_sync_running

    cfg = db.exec(select(IntegrationSettings).where(IntegrationSettings.id == 1)).first()
    if not cfg:
        cfg = IntegrationSettings(id=1)
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return {
        "sigtap_sync_automatica": bool(getattr(cfg, "sigtap_sync_automatica", True)),
        "sigtap_sync_intervalo_horas": int(getattr(cfg, "sigtap_sync_intervalo_horas", 24) or 24),
        "sigtap_sync_ultima_execucao": (
            cfg.sigtap_sync_ultima_execucao.isoformat()
            if getattr(cfg, "sigtap_sync_ultima_execucao", None)
            else None
        ),
        "sigtap_sync_ultimo_status": getattr(cfg, "sigtap_sync_ultimo_status", "") or "",
        "sigtap_sync_ultima_competencia": getattr(cfg, "sigtap_sync_ultima_competencia", "") or "",
        "sigtap_sync_ultimo_erro": getattr(cfg, "sigtap_sync_ultimo_erro", "") or "",
        "em_execucao": is_sigtap_sync_running(),
    }


@router.put("/sigtap/auto-sync")
def atualizar_config_auto_sync_sigtap(
    data: SigtapAutoSyncConfigIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_sigtap", "tfd_catalogo", "usuarios", "cfg_geral", "tfd", acoes=("editar",))),
):
    """Atualiza periodicidade e ativação do serviço agendado SIGTAP/DATASUS."""
    from app.models.integracoes import IntegrationSettings

    cfg = db.exec(select(IntegrationSettings).where(IntegrationSettings.id == 1)).first()
    if not cfg:
        cfg = IntegrationSettings(id=1)
    if data.sigtap_sync_automatica is not None:
        cfg.sigtap_sync_automatica = data.sigtap_sync_automatica
    if data.sigtap_sync_intervalo_horas is not None:
        cfg.sigtap_sync_intervalo_horas = data.sigtap_sync_intervalo_horas
    db.add(cfg)
    db.commit()
    db.refresh(cfg)
    return {"ok": True, "sigtap_sync_automatica": cfg.sigtap_sync_automatica, "sigtap_sync_intervalo_horas": cfg.sigtap_sync_intervalo_horas}


@router.post("/sigtap/auto-sync/executar")
def executar_auto_sync_sigtap_agora(
    competencia: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    forcar: bool = Query(default=False),
    sincronizar_sia: bool = Query(default=True),
    db: Session = Depends(get_db),
    ator=Depends(need_any_perm("lab_sigtap", "tfd_catalogo", "usuarios", "cfg_geral", "tfd")),
):
    """Dispara verificação/importação imediata do FTP DATASUS/TUP (SIGTAP) e Tabela SIA."""
    from app.services.sigtap_sync import executar_sync_automatica_sigtap

    nome_op = getattr(ator, "nome", "") or getattr(ator, "username", "") or "Operador"
    res_sigtap = executar_sync_automatica_sigtap(db, competencia=competencia, usuario=nome_op, forcar=forcar)

    if sincronizar_sia:
        from app.services.sia_sync import executar_sync_automatica_sia
        res_sia = executar_sync_automatica_sia(db, competencia=competencia, usuario=nome_op, forcar=forcar)
        res_sigtap["sia_resultado"] = res_sia
        if res_sigtap.get("ok") and res_sia.get("ok"):
            res_sigtap["mensagem"] = (
                f"{res_sigtap.get('mensagem', 'SIGTAP atualizado.')} "
                f"Tabela SIA (FTP DATASUS): {res_sia.get('mensagem', res_sia.get('status', 'OK'))}"
            )
        elif not res_sigtap.get("ok") and res_sia.get("ok"):
            res_sigtap["ok"] = True
            res_sigtap["status"] = "SUCESSO_PARCIAL"
            res_sigtap["mensagem"] = (
                f"Tabela SIA importada com sucesso via FTP oficial do DATASUS ({res_sia.get('competencia')}). "
                f"Aviso SIGTAP: {res_sigtap.get('mensagem')}"
            )
            res_sigtap["inseridos"] = res_sia.get("inseridos", 0)
            res_sigtap["atualizados"] = res_sia.get("atualizados", 0)

    return res_sigtap


class SiaAutoSyncConfigIn(BaseModel):
    sia_sync_automatica: bool | None = None


@router.get("/sia/auto-sync")
def status_auto_sync_sia(
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_sigtap", "tfd_catalogo", "usuarios", "cfg_geral", "tfd")),
):
    """Status e agendamento da rotina periódica da Tabela SIA (DATASUS FTP)."""
    from app.models.integracoes import IntegrationSettings
    from app.services.sia_sync import is_sia_sync_running

    cfg = db.exec(select(IntegrationSettings).where(IntegrationSettings.id == 1)).first()
    if not cfg:
        cfg = IntegrationSettings(id=1)
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return {
        "sia_sync_automatica": bool(getattr(cfg, "sia_sync_automatica", True)),
        "sia_sync_ultima_execucao": (
            cfg.sia_sync_ultima_execucao.isoformat()
            if getattr(cfg, "sia_sync_ultima_execucao", None)
            else None
        ),
        "sia_sync_ultimo_status": getattr(cfg, "sia_sync_ultimo_status", "") or "",
        "sia_sync_ultima_competencia": getattr(cfg, "sia_sync_ultima_competencia", "") or "",
        "sia_sync_ultimo_erro": getattr(cfg, "sia_sync_ultimo_erro", "") or "",
        "em_execucao": is_sia_sync_running(),
    }


@router.put("/sia/auto-sync")
def atualizar_config_auto_sync_sia(
    data: SiaAutoSyncConfigIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_sigtap", "tfd_catalogo", "usuarios", "cfg_geral", "tfd", acoes=("editar",))),
):
    """Atualiza ativação da rotina periódica da Tabela SIA (DATASUS FTP)."""
    from app.models.integracoes import IntegrationSettings

    cfg = db.exec(select(IntegrationSettings).where(IntegrationSettings.id == 1)).first()
    if not cfg:
        cfg = IntegrationSettings(id=1)
    if data.sia_sync_automatica is not None:
        cfg.sia_sync_automatica = data.sia_sync_automatica
    db.add(cfg)
    db.commit()
    db.refresh(cfg)
    return {"ok": True, "sia_sync_automatica": cfg.sia_sync_automatica}


@router.post("/sia/auto-sync/executar")
def executar_auto_sync_sia_agora(
    competencia: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    forcar: bool = Query(default=False),
    db: Session = Depends(get_db),
    ator=Depends(need_any_perm("lab_sigtap", "tfd_catalogo", "usuarios", "cfg_geral", "tfd")),
):
    """Dispara verificação e importação imediata da Tabela SIA (FTP DATASUS: ftp://ftp.datasus.gov.br/siasus/SIA/)."""
    from app.services.sia_sync import executar_sync_automatica_sia

    nome_op = getattr(ator, "nome", "") or getattr(ator, "username", "") or "Operador"
    return executar_sync_automatica_sia(db, competencia=competencia, usuario=nome_op, forcar=forcar)


# ==============================================================================
# ORÇAMENTO E LANÇAMENTO EM LOTE DE EXAMES (MOTOR ATÔMICO)
# ==============================================================================

@router.get("/orcamentos", response_model=list[LabOrcamentoOut])
def api_listar_orcamentos(
    ano: int | None = Query(default=None, ge=2020, le=2100),
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios")),
):
    """Lista todos os tetos orçamentários mensais cadastrados."""
    from app.services.lab_lote_service import listar_orcamentos

    return listar_orcamentos(db, ano=ano)


@router.get("/orcamentos-fila", response_model=LabOrcamentoFilaOut)
def api_obter_orcamento_fila(
    competencia: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    tipo_fila_id: int = Query(..., ge=1),
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios")),
):
    """Teto mensal próprio de um tipo de fila de exame de sangue.

    Sem linha em ``lab_orcamentos_fila`` devolve ``configurado=False`` e zeros,
    sinalizando à tela que a fila ainda usa o teto compartilhado legado.
    """
    from app.models.tfd import TipoFila
    from app.services.lab_orcamento_fila_service import resumo_orcamento_fila

    tipo = db.get(TipoFila, int(tipo_fila_id))
    if tipo is None:
        raise HTTPException(404, "Tipo de fila não encontrado.")

    resumo = resumo_orcamento_fila(db, competencia, int(tipo_fila_id))
    if not resumo["configurado"]:
        return LabOrcamentoFilaOut(
            id=0,
            competencia=str(competencia).strip(),
            tipo_fila_id=int(tipo_fila_id),
            tipo_fila_nome=tipo.nome or "",
            teto_mensal=Decimal("0.00"),
            valor_consumido=resumo["valor_consumido"],
            saldo_disponivel=Decimal("0.00"),
            percentual_consumido=0.0,
            observacoes="",
            atualizado_por="",
            created_at=None,
            updated_at=None,
            configurado=False,
        )

    config = resumo["config"]
    return LabOrcamentoFilaOut(
        id=int(config.id or 0),
        competencia=config.competencia,
        tipo_fila_id=int(config.tipo_fila_id),
        tipo_fila_nome=config.tipo_fila_nome or tipo.nome or "",
        teto_mensal=resumo["teto_mensal"],
        valor_consumido=resumo["valor_consumido"],
        saldo_disponivel=resumo["saldo_disponivel"],
        percentual_consumido=resumo["percentual_consumido"],
        observacoes=config.observacoes or "",
        atualizado_por=config.atualizado_por or "",
        created_at=config.created_at,
        updated_at=config.updated_at,
        configurado=True,
    )


@router.post("/orcamentos-fila", response_model=LabOrcamentoFilaOut, status_code=201)
def api_definir_orcamento_fila(
    dados: LabOrcamentoFilaIn,
    db: Session = Depends(get_db),
    ator=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios", acoes=("criar", "editar"))),
):
    """Define ou atualiza o teto mensal exclusivo de um tipo de fila."""
    from app.services.lab_orcamento_fila_service import (
        definir_orcamento_fila,
        formatar_out,
    )

    usuario_nome = getattr(ator, "nome", "") or getattr(ator, "username", "") or "Secretaria de Saúde"
    config = definir_orcamento_fila(db, dados, usuario_nome=usuario_nome)
    return formatar_out(db, config)


@router.get("/orcamentos/{competencia}", response_model=LabOrcamentoOut)
def api_obter_orcamento(
    competencia: str,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios")),
):
    """Retorna o orçamento mensal e saldo disponível para uma competência (AAAA-MM)."""
    from app.services.lab_lote_service import obter_orcamento_competencia

    orc = obter_orcamento_competencia(db, competencia)
    if not orc:
        raise HTTPException(404, f"Nenhum orçamento definido para a competência {competencia}.")
    return orc


@router.post("/orcamentos", response_model=LabOrcamentoOut, status_code=201)
def api_definir_orcamento(
    dados: LabOrcamentoIn,
    db: Session = Depends(get_db),
    ator=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios", acoes=("criar", "editar"))),
):
    """Define ou atualiza o teto financeiro mensal para exames laboratoriais."""
    from app.services.lab_lote_service import definir_orcamento_mensal

    usuario_nome = getattr(ator, "nome", "") or getattr(ator, "username", "") or "Secretaria de Saúde"
    return definir_orcamento_mensal(db, dados, usuario_nome=usuario_nome)


@router.get("/filas-liberacao", response_model=list[LabFilaLiberacaoOut])
def api_listar_filas_liberacao(
    db: Session = Depends(get_db),
    ator=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios")),
):
    """Lista os tipos de fila de exames de sangue que o usuário pode liberar."""
    from app.services.lab_lote_service import listar_filas_liberacao

    return listar_filas_liberacao(db, ator)


@router.post("/lotes/previa", response_model=LabLotePreviaOut)
def api_calcular_previa_lote(
    dados: LabLotePreviaIn,
    db: Session = Depends(get_db),
    ator=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios")),
):
    """Calcula a prévia da liberação em lote (seleção da fila + cálculo SIGTAP + cruzamento com vagas)."""
    from app.services.lab_lote_service import calcular_previa_lote
    from app.services.users import validar_acesso_tipo_fila_lab

    if getattr(dados, "fila_id", None) is not None or (dados.tipo_fila or "").strip():
        validar_acesso_tipo_fila_lab(
            db, ator, fila_id=dados.fila_id, tipo_fila_nome=dados.tipo_fila
        )

    return calcular_previa_lote(db, dados)


@router.post("/lotes/consolidar", response_model=LabLoteOut, status_code=201)
def api_consolidar_lote(
    dados: LabLoteConsolidarIn,
    db: Session = Depends(get_db),
    ator=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios", acoes=("criar",))),
):
    """Executa a liberação atômica com lock pessimista, gerando agendamentos e artefatos."""
    from app.models.lab_fase6 import FilaPsf
    from app.services.lab_lote_service import consolidar_lote_atomico
    from app.services.users import validar_acesso_tipo_fila_lab

    if getattr(dados, "fila_id", None) is not None or (dados.tipo_fila or "").strip():
        validar_acesso_tipo_fila_lab(
            db, ator, fila_id=dados.fila_id, tipo_fila_nome=dados.tipo_fila
        )
    if getattr(dados, "fila_ids_confirmados", None):
        for f_obj in db.exec(
            select(FilaPsf).where(FilaPsf.id.in_(dados.fila_ids_confirmados))
        ).all():
            validar_acesso_tipo_fila_lab(
                db, ator, fila_id=f_obj.fila_id, tipo_fila_nome=f_obj.tipo_fila
            )
    for aloc in getattr(dados, "alocacoes_confirmadas", None) or []:
        f_obj = db.get(FilaPsf, aloc.fila_id)
        if f_obj is not None:
            validar_acesso_tipo_fila_lab(
                db, ator, fila_id=f_obj.fila_id, tipo_fila_nome=f_obj.tipo_fila
            )

    usuario_nome = getattr(ator, "nome", "") or getattr(ator, "username", "") or "Operador Lab"
    return consolidar_lote_atomico(db, dados, usuario_nome=usuario_nome)


@router.get("/lotes", response_model=list[LabLoteOut])
def api_listar_lotes(
    competencia: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    laboratorio_id: int | None = None,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios")),
):
    """Lista o histórico de lotes liberados."""
    from app.services.lab_lote_service import listar_lotes_liberacao

    return listar_lotes_liberacao(db, competencia=competencia, laboratorio_id=laboratorio_id)


@router.get("/lotes/{lote_id}", response_model=LabLoteOut)
def api_obter_lote(
    lote_id: int,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios")),
):
    """Retorna os detalhes de um lote específico com os exames e pacientes contemplados."""
    from app.services.lab_lote_service import obter_lote_detalhe

    return obter_lote_detalhe(db, lote_id)


@router.get("/lotes/{lote_id}/artefatos/{tipo}")
def api_baixar_artefato_lote(
    lote_id: int,
    tipo: str,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios")),
):
    """Faz download do artefato gerado para o lote (comprovantes_zip ou relatorio_xlsx)."""
    from app.services.lab_lote_service import obter_artefato_lote

    conteudo, nome_arquivo, mime_type = obter_artefato_lote(db, lote_id, tipo)
    return Response(
        content=conteudo,
        media_type=mime_type,
        headers={
            "Content-Disposition": f'attachment; filename="{nome_arquivo}"',
            "Cache-Control": "no-store",
        },
    )


# ============================================================================
# SUBAGENTE 3: CONTRATOS, PREÇOS CUSTOMIZADOS, FATURAMENTO & FPO/SIA
# ============================================================================

@router.get("/contratos", response_model=LabContratosPainelOut)
def api_listar_contratos_painel(
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios")),
):
    """Painel gerencial de contratos por prestador com métricas de consumo mensal e limites globais."""
    from app.services.lab_contratos_service import listar_contratos_painel

    return listar_contratos_painel(db)


@router.post("/contratos", response_model=LabContratoOut, status_code=201)
def api_criar_contrato(
    dados: LabContratoIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "usuarios", acoes=("criar",))),
):
    """Cadastra um novo contrato com metas financeiras e cotas mensais."""
    from app.services.lab_contratos_service import criar_contrato

    return criar_contrato(db, dados)


@router.get("/contratos/{contrato_id}", response_model=LabContratoOut)
def api_obter_contrato(
    contrato_id: int,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios")),
):
    """Detalhes de um contrato específico com métricas calculadas."""
    from app.models.lab_fase6 import LabContrato
    from app.services.lab_contratos_service import calcular_metricas_contrato

    contrato = db.get(LabContrato, contrato_id)
    if not contrato:
        raise HTTPException(404, "Contrato não encontrado.")
    return calcular_metricas_contrato(db, contrato)


@router.put("/contratos/{contrato_id}", response_model=LabContratoOut)
def api_atualizar_contrato(
    contrato_id: int,
    dados: LabContratoUpdateIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "usuarios", acoes=("editar",))),
):
    """Atualiza termos, valores e status de um contrato."""
    from app.services.lab_contratos_service import atualizar_contrato

    return atualizar_contrato(db, contrato_id, dados)


@router.get("/contratos/{contrato_id}/precos", response_model=list[LabContratoPrecoCustomizadoOut])
def api_listar_precos_contrato(
    contrato_id: int,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios")),
):
    """Lista os preços de procedimentos customizados que sobrepõem a tabela SIGTAP padrão."""
    from app.services.lab_contratos_service import listar_precos_contrato

    return listar_precos_contrato(db, contrato_id)


@router.post("/contratos/{contrato_id}/precos", response_model=LabContratoPrecoCustomizadoOut, status_code=201)
def api_definir_preco_contrato(
    contrato_id: int,
    dados: LabContratoPrecoCustomizadoIn,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "usuarios", acoes=("criar", "editar"))),
):
    """Cadastra ou atualiza o valor negociado de um procedimento para o contrato."""
    from app.services.lab_contratos_service import definir_preco_customizado

    return definir_preco_customizado(db, contrato_id, dados)


@router.delete("/contratos/{contrato_id}/precos/{preco_id}", status_code=204)
def api_remover_preco_contrato(
    contrato_id: int,
    preco_id: int,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "usuarios", acoes=("excluir",))),
):
    """Remove a personalização de preço de um procedimento (retorna ao SIGTAP oficial)."""
    from app.services.lab_contratos_service import remover_preco_customizado

    remover_preco_customizado(db, contrato_id, preco_id)
    return None


@router.get("/faturamento/relatorio-prestador", response_model=LabFaturamentoRelatorioPrestadorOut)
def api_relatorio_faturamento_prestador(
    laboratorio_id: int,
    competencia: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    visao: str = Query("concluidos", pattern=r"^(concluidos|projetado)$"),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    """Emite o espelho de faturamento e produção mensal do prestador.
    
    Perfil laboratorial restrito só acessa seu próprio laboratório e somente se liberado pela Secretaria.
    Permite alternar entre visão de faturamento final (concluídos) e faturamento projetado (total agendado).
    """
    from app.services.lab_faturamento_service import obter_relatorio_prestador

    eh_perfil_lab = False
    if not bool(getattr(user, "is_superuser", False)):
        lab_vinculado = getattr(user, "laboratorio_id", None)
        if lab_vinculado:
            eh_perfil_lab = True
            laboratorio_id = lab_vinculado

    return obter_relatorio_prestador(
        db,
        laboratorio_id=laboratorio_id,
        competencia=competencia,
        eh_perfil_laboratorio=eh_perfil_lab,
        visao=visao,
    )


@router.post("/faturamento/aprovar", response_model=dict)
def api_aprovar_faturamento_secretaria(
    dados: LabAprovarFaturamentoIn,
    db: Session = Depends(get_db),
    ator=Depends(need_any_perm("lab_orcamento", "usuarios", acoes=("editar", "criar"))),
):
    """Aprovação formal e liberação da produção para visualização do prestador."""
    from app.services.lab_faturamento_service import aprovar_faturamento_secretaria

    usuario_nome = getattr(ator, "nome", "") or getattr(ator, "username", "") or "Secretaria de Saúde"
    fech = aprovar_faturamento_secretaria(db, dados.laboratorio_id, dados.competencia, dados, usuario_nome=usuario_nome)
    return {
        "ok": True,
        "status": fech.status,
        "laboratorio_id": fech.laboratorio_id,
        "competencia": fech.competencia,
        "liberado_visualizacao_lab": fech.liberado_visualizacao_lab,
        "aprovado_por": fech.aprovado_por,
        "aprovado_em": fech.aprovado_em.isoformat() if fech.aprovado_em else None,
        "congelado_em": fech.congelado_em.isoformat() if fech.congelado_em else None,
        "parecer": fech.parecer_secretaria,
    }


@router.post("/faturamento/recalcular-precos", response_model=dict)
def api_recalcular_precos_faturamento(
    laboratorio_id: int = Query(...),
    competencia: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "usuarios", acoes=("editar", "criar"))),
):
    """Recalcula os valores unitários dos itens da competência usando o contrato vigente e a Tabela SIGTAP da competência."""
    from app.services.lab_faturamento_service import recalcular_precos_competencia

    return recalcular_precos_competencia(db, laboratorio_id=laboratorio_id, competencia=competencia)


@router.get("/fpo/competencias", response_model=list[LabFPOCompetenciaOut])
def api_listar_fpo_competencias(
    competencia: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    laboratorio_id: int | None = None,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios")),
):
    """Lista as Fichas de Programação Orçamentária (FPO) cadastradas."""
    from app.models.lab_fase6 import LabFPOCompetencia
    from app.services.lab_faturamento_service import formatar_fpo_out

    stmt = select(LabFPOCompetencia)
    if competencia:
        stmt = stmt.where(LabFPOCompetencia.competencia == competencia)
    if laboratorio_id:
        stmt = stmt.where(LabFPOCompetencia.laboratorio_id == laboratorio_id)
    stmt = stmt.order_by(LabFPOCompetencia.competencia.desc(), LabFPOCompetencia.id.desc())

    fpos = list(db.exec(stmt).all())
    return [formatar_fpo_out(db, f) for f in fpos]


@router.post("/fpo/competencias", response_model=LabFPOCompetenciaOut, status_code=201)
def api_criar_fpo_competencia(
    dados: LabFPOCompetenciaIn,
    db: Session = Depends(get_db),
    ator=Depends(need_any_perm("lab_orcamento", "usuarios", acoes=("criar",))),
):
    """Cria ou atualiza a parametrização inicial da FPO para o prestador."""
    from app.services.lab_faturamento_service import criar_ou_obter_fpo

    usuario_nome = getattr(ator, "nome", "") or getattr(ator, "username", "") or "Gestor SUS"
    return criar_ou_obter_fpo(db, dados, usuario_nome=usuario_nome)


@router.post("/fpo/itens", response_model=LabFPOItemOut, status_code=201)
def api_adicionar_item_fpo(
    dados: LabFPOItemIn,
    fpo_id: int = Query(...),
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "usuarios", acoes=("criar", "editar"))),
):
    """Adiciona uma cota orçada de procedimento à FPO."""
    from app.services.lab_faturamento_service import adicionar_item_fpo

    return adicionar_item_fpo(db, fpo_id, dados)


@router.get("/fpo/exportar-sia/{fpo_id}")
def api_exportar_fpo_sia(
    fpo_id: int,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "lab", "usuarios")),
):
    """Gera e exporta o arquivo de programação físico-orçamentária no layout do SIA/SUS."""
    from app.services.lab_faturamento_service import exportar_fpo_sia

    res = exportar_fpo_sia(db, fpo_id)
    conteudo = res["conteudo_txt"]
    nome_arquivo = res["nome_arquivo"]
    return Response(
        content=conteudo,
        media_type="text/plain; charset=iso-8859-1",
        headers={
            "Content-Disposition": f'attachment; filename="{nome_arquivo}"',
            "Cache-Control": "no-store",
        },
    )


# ============================================================================
# SUBAGENTE 4: BI E AUDITORIA DE GASTOS POR PACIENTE
# ============================================================================

@router.get("/bi/gastos-pacientes", response_model=Pagina[PacienteGastosGeraisItemOut])
def api_ranking_gastos_pacientes(
    q: str = "",
    data: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    competencia: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    laboratorio_id: int | None = Query(default=None, ge=1),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    user=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios")),
):
    """Retorna o ranking de recursos municipais investidos em exames por cidadão.

    Com ``data`` (AAAA-MM-DD), considera só os exames daquele dia, permitindo
    conferir os laudos na mesma separação diária em que o laboratório devolve.
    Sem ``data``, ``competencia`` (AAAA-MM) restringe ao mês selecionado na tela.
    ``laboratorio_id`` restringe ao prestador escolhido no topo da página.
    """
    from datetime import date as _date

    from app.services.lab_bi_service import (
        contar_ranking_gastos_pacientes,
        listar_ranking_gastos_pacientes,
    )

    # Perfil laboratorial restrito só enxerga o próprio prestador.
    if not bool(getattr(user, "is_superuser", False)) and getattr(user, "laboratorio_id", None):
        laboratorio_id = user.laboratorio_id

    dia = None
    if data:
        try:
            dia = _date.fromisoformat(data)
        except ValueError:
            dia = None

    total = contar_ranking_gastos_pacientes(
        db, q=q, data=dia, competencia=competencia, laboratorio_id=laboratorio_id
    )
    pag = paginar(total, page, limit)
    itens = listar_ranking_gastos_pacientes(
        db,
        q=q,
        limit=limit,
        offset=pag["offset"],
        data=dia,
        competencia=competencia,
        laboratorio_id=laboratorio_id,
    )
    return Pagina[PacienteGastosGeraisItemOut](
        data=itens, total=pag["total"], page=pag["page"], pages=pag["pages"]
    )


@router.get("/bi/gastos-por-dia", response_model=list[PacienteGastoDiaOut])
def api_gastos_por_dia(
    q: str = "",
    competencia: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    limite: int = Query(default=120, ge=1, le=400),
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios")),
):
    """Totais por dia de atendimento (exames, pacientes e valor investido)."""
    from app.services.lab_bi_service import listar_gastos_por_dia

    return listar_gastos_por_dia(db, q=q, limite=limite, competencia=competencia)


@router.get("/bi/pacientes/{paciente_id}/gastos", response_model=PacienteGastosResumoOut)
def api_obter_gastos_paciente(
    paciente_id: int,
    db: Session = Depends(get_db),
    _=Depends(need_any_perm("lab_orcamento", "lab_marcacao", "lab", "usuarios")),
):
    """Retorna o extrato detalhado de todos os exames realizados e valores despendidos para um paciente."""
    from app.services.lab_bi_service import obter_gastos_paciente

    return obter_gastos_paciente(db, paciente_id)



