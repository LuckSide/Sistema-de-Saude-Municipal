"""Settings globais (cidade/favicon/título) — leitura pública p/ título, escrita só admin."""

import re
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlmodel import Session, or_, select

from app.core.deps import get_current_user_senha_ok as get_user_ok, get_db
from app.db.session import engine
from app.models.settings import SystemSettings
from app.models.user import User
from app.services.cnes_parser_connector import (
    MAX_CNES_UPLOAD_BYTES,
    CnesArquivoInvalidoError,
    CnesIntegracaoError,
    CnesUnsupportedBckError,
    buscar_dados_cnes_demas,
    parsear_arquivo_cnes,
)
from app.services.cnes_sync_service import (
    executar_upsert_cnes,
    obter_status_cnes,
    registrar_erro_cnes,
)
from app.services.permissoes import need_any_perm, need_perm

router = APIRouter()

URL_MARCA_RE = re.compile(
    r"^(https://[^\s\"'<>]+|data:image/(?:png|jpeg|jpg|webp|gif);base64,[A-Za-z0-9+/=]+|/api/settings/brasao)$",
    re.IGNORECASE,
)

# Brasão/marca enviado pelo gestor: fica no volume de armazenamento do
# servidor (nunca no repositório do código).
BRASAO_URL_LOCAL = "/api/settings/brasao"
BRASAO_MAX_BYTES = 3 * 1024 * 1024
BRASAO_EXTS = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif"}


def _brasa_dir() -> Path:
    from app.services.laudo_storage import STORAGE_BASE_DIR

    d = STORAGE_BASE_DIR.parent / "marca"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _brasa_arquivo() -> Path | None:
    d = _brasa_dir()
    for ext in BRASAO_EXTS:
        arq = d / f"brasao{ext}"
        if arq.is_file():
            return arq
    return None


def _salvar_brasao_bytes(conteudo: bytes, filename: str) -> tuple[Path, str]:
    import os

    ext = Path(filename or "").suffix.lower()
    if ext not in BRASAO_EXTS:
        raise HTTPException(
            status_code=400,
            detail="Envie a imagem do brasão em PNG, JPG ou GIF.",
        )
    if not conteudo:
        raise HTTPException(status_code=400, detail="Arquivo vazio.")
    if len(conteudo) > BRASAO_MAX_BYTES:
        raise HTTPException(status_code=400, detail="Imagem muito grande (máximo 3 MB).")
    assinaturas = {
        ".png": b"\x89PNG\r\n\x1a\n",
        ".jpg": b"\xff\xd8",
        ".jpeg": b"\xff\xd8",
        ".gif": b"GIF8",
    }
    if not conteudo.startswith(assinaturas[ext]):
        raise HTTPException(status_code=400, detail="O arquivo não parece ser uma imagem válida.")
    d = _brasa_dir()
    for outro in BRASAO_EXTS:
        alvo = d / f"brasao{outro}"
        if alvo.is_file() and outro != ext:
            try:
                os.remove(alvo)
            except OSError:
                pass
    destino = d / f"brasao{ext}"
    destino.write_bytes(conteudo)
    return destino, BRASAO_EXTS[ext]


def validar_url_marca(v: str, campo: str) -> str:
    v = (v or "").strip()
    if v and not URL_MARCA_RE.match(v):
        raise HTTPException(
            status_code=400,
            detail=f"{campo} deve ser https://… ou imagem data:image/(png|jpeg|webp|gif);base64,…",
        )
    return v


class SettingsPublicOut(BaseModel):
    cidade: str = "Guapé"
    uf: str = "MG"
    subtitulo: str = "Secretaria Municipal"
    brasao_url: str = ""
    icone_url: str = ""


class SettingsOut(BaseModel):
    cidade: str = "Guapé"
    uf: str = "MG"
    subtitulo: str = "Secretaria Municipal"
    brasao_url: str = ""
    icone_url: str = ""
    codigo_ibge: str = "312810"
    cep_padrao: str = "37177000"
    cnpj_orgao_gestor: str = "18239616000185"
    nome_orgao_gestor: str = "SMS GUAPE"
    sigla_orgao_gestor: str = "312810"
    nome_orgao_destino: str = "SECRETARIA MUNICIPAL DE SAUDE"
    tipo_orgao_destino: str = "M"
    cnes_sms_padrao: str = "2146479"
    cnes_tfd_padrao: str = "2147092"
    cns_responsavel_tfd: str = "703403201915616"
    cbo_responsavel_tfd: str = "225142"
    cnes_lab_padrao: str = "2172909"
    cns_responsavel_lab: str = "700508575563459"
    cbo_responsavel_lab: str = "223415"
    ordem_cabecalho_ativo: bool = True
    ordem_prefeitura: str = ""
    ordem_departamento: str = ""
    ordem_brasao_ativo: bool = True


class SettingsIn(BaseModel):
    cidade: str = Field(min_length=2, max_length=80)
    uf: str = Field(default="MG", min_length=2, max_length=2)
    subtitulo: str = Field(default="Secretaria Municipal", max_length=120)
    brasao_url: str = Field(default="", max_length=500)
    icone_url: str = Field(default="", max_length=500)
    codigo_ibge: str = Field(default="312810", max_length=7)
    cep_padrao: str = Field(default="37177000", max_length=8)
    cnpj_orgao_gestor: str = Field(default="18239616000185", max_length=14)
    nome_orgao_gestor: str = Field(default="SMS GUAPE", max_length=30)
    sigla_orgao_gestor: str = Field(default="312810", max_length=6)
    nome_orgao_destino: str = Field(default="SECRETARIA MUNICIPAL DE SAUDE", max_length=40)
    tipo_orgao_destino: str = Field(default="M", max_length=1)
    cnes_sms_padrao: str = Field(default="2146479", max_length=7)
    cnes_tfd_padrao: str = Field(default="2147092", max_length=7)
    cns_responsavel_tfd: str = Field(default="703403201915616", max_length=15)
    cbo_responsavel_tfd: str = Field(default="225142", max_length=6)
    cnes_lab_padrao: str = Field(default="2172909", max_length=7)
    cns_responsavel_lab: str = Field(default="700508575563459", max_length=15)
    cbo_responsavel_lab: str = Field(default="223415", max_length=6)
    # Ordem de Circulação: None = preserva o valor atual (clientes antigos).
    ordem_cabecalho_ativo: bool | None = None
    ordem_prefeitura: str | None = Field(default=None, max_length=120)
    ordem_departamento: str | None = Field(default=None, max_length=120)
    ordem_brasao_ativo: bool | None = None


def get_settings(db: Session, *, criar: bool = True) -> SystemSettings:
    obj = db.exec(select(SystemSettings).where(SystemSettings.id == 1)).first()
    if not obj:
        obj = SystemSettings(id=1, cidade="Guapé", uf="MG", subtitulo="Secretaria Municipal")
        if criar:
            db.add(obj)
            db.commit()
            db.refresh(obj)
    return obj


def to_out(s: SystemSettings) -> SettingsOut:
    return SettingsOut(
        cidade=s.cidade,
        uf=s.uf,
        subtitulo=s.subtitulo,
        brasao_url=s.brasao_url or "",
        icone_url=s.icone_url or "",
        codigo_ibge=getattr(s, "codigo_ibge", None) or "312810",
        cep_padrao=getattr(s, "cep_padrao", None) or "37177000",
        cnpj_orgao_gestor=getattr(s, "cnpj_orgao_gestor", None) or "18239616000185",
        nome_orgao_gestor=getattr(s, "nome_orgao_gestor", None) or "SMS GUAPE",
        sigla_orgao_gestor=getattr(s, "sigla_orgao_gestor", None) or "312810",
        nome_orgao_destino=getattr(s, "nome_orgao_destino", None) or "SECRETARIA MUNICIPAL DE SAUDE",
        tipo_orgao_destino=getattr(s, "tipo_orgao_destino", None) or "M",
        cnes_sms_padrao=getattr(s, "cnes_sms_padrao", None) or "2146479",
        cnes_tfd_padrao=getattr(s, "cnes_tfd_padrao", None) or "2147092",
        cns_responsavel_tfd=getattr(s, "cns_responsavel_tfd", None) or "703403201915616",
        cbo_responsavel_tfd=getattr(s, "cbo_responsavel_tfd", None) or "225142",
        cnes_lab_padrao=getattr(s, "cnes_lab_padrao", None) or "2172909",
        cns_responsavel_lab=getattr(s, "cns_responsavel_lab", None) or "700508575563459",
        cbo_responsavel_lab=getattr(s, "cbo_responsavel_lab", None) or "223415",
        ordem_cabecalho_ativo=bool(getattr(s, "ordem_cabecalho_ativo", True)),
        ordem_prefeitura=getattr(s, "ordem_prefeitura", "") or "",
        ordem_departamento=getattr(s, "ordem_departamento", "") or "",
        ordem_brasao_ativo=bool(getattr(s, "ordem_brasao_ativo", True)),
    )


@router.get("/settings", response_model=SettingsOut)
def ler_settings(db: Session = Depends(get_db), _=Depends(get_user_ok)):
    return to_out(get_settings(db))


@router.get("/settings/brasao")
def obter_brasao_servidor():
    """Devolve a imagem do brasão salva no servidor (pública, como a marca)."""
    from fastapi.responses import FileResponse

    arq = _brasa_arquivo()
    if arq is None:
        raise HTTPException(status_code=404, detail="Brasão não configurado.")
    media = BRASAO_EXTS.get(arq.suffix.lower(), "image/png")
    return FileResponse(arq, media_type=media, headers={"Cache-Control": "no-cache"})


@router.post("/settings/brasao", response_model=SettingsOut)
async def enviar_brasao_servidor(
    arquivo: UploadFile = File(...),
    db: Session = Depends(get_db),
    _: User = Depends(need_perm("cfg_geral", "editar")),
):
    """Salva o brasão no armazenamento do servidor e o vincula às configurações."""
    conteudo = await arquivo.read()
    _salvar_brasao_bytes(conteudo, arquivo.filename or "")
    s = get_settings(db)
    s.brasao_url = BRASAO_URL_LOCAL
    db.add(s)
    db.commit()
    db.refresh(s)
    return to_out(s)


@router.delete("/settings/brasao", response_model=SettingsOut)
def remover_brasao_servidor(
    db: Session = Depends(get_db),
    _: User = Depends(need_perm("cfg_geral", "editar")),
):
    import os

    arq = _brasa_arquivo()
    if arq is not None:
        try:
            os.remove(arq)
        except OSError:
            pass
    s = get_settings(db)
    if (s.brasao_url or "").strip() == BRASAO_URL_LOCAL:
        s.brasao_url = ""
        db.add(s)
        db.commit()
        db.refresh(s)
    return to_out(s)


@router.get("/settings/public", response_model=SettingsPublicOut)
def ler_settings_public():
    """Sem login: apenas identidade visual pública (cidade/UF/brasão). Sem CNS, CNPJ ou CNES."""
    from sqlmodel import Session as S

    with S(engine) as db:
        s = get_settings(db, criar=False)
        return SettingsPublicOut(
            cidade=s.cidade,
            uf=s.uf,
            subtitulo=s.subtitulo,
            brasao_url=s.brasao_url or "",
            icone_url=s.icone_url or "",
        )


@router.put("/settings", response_model=SettingsOut)
def salvar_settings(
    data: SettingsIn,
    db: Session = Depends(get_db),
    # Cidade/marca: superuser ou cfg_geral+editar (need_perm já bloqueia troca pendente).
    user: User = Depends(need_perm("cfg_geral", "editar")),
):
    _ = user
    try:
        s = get_settings(db)
        s.cidade = data.cidade.strip()
        s.uf = data.uf.strip().upper()
        s.subtitulo = data.subtitulo.strip() or "Secretaria Municipal"
        s.brasao_url = validar_url_marca(data.brasao_url, "Brasão")
        s.icone_url = validar_url_marca(data.icone_url, "Ícone")

        def so_nums(v: str) -> str:
            return re.sub(r"\D", "", v or "")

        s.codigo_ibge = so_nums(data.codigo_ibge)[:7] or "312810"
        s.cep_padrao = so_nums(data.cep_padrao)[:8] or "37177000"
        s.cnpj_orgao_gestor = so_nums(data.cnpj_orgao_gestor)[:14] or "18239616000185"
        s.nome_orgao_gestor = (data.nome_orgao_gestor or "SMS GUAPE").strip().upper()[:30]
        s.sigla_orgao_gestor = (data.sigla_orgao_gestor or s.codigo_ibge[:6]).strip().upper()[:6]
        s.nome_orgao_destino = (data.nome_orgao_destino or "SECRETARIA MUNICIPAL DE SAUDE").strip().upper()[:40]
        tipo_dst = (data.tipo_orgao_destino or "M").strip().upper()[:1]
        s.tipo_orgao_destino = tipo_dst if tipo_dst in ("M", "E") else "M"
        s.cnes_sms_padrao = so_nums(data.cnes_sms_padrao)[:7] or "2146479"
        s.cnes_tfd_padrao = so_nums(data.cnes_tfd_padrao)[:7] or "2147092"
        s.cns_responsavel_tfd = so_nums(data.cns_responsavel_tfd)[:15] or "703403201915616"
        s.cbo_responsavel_tfd = so_nums(data.cbo_responsavel_tfd)[:6] or "225142"
        s.cnes_lab_padrao = so_nums(data.cnes_lab_padrao)[:7] or "2172909"
        s.cns_responsavel_lab = so_nums(data.cns_responsavel_lab)[:15] or "700508575563459"
        s.cbo_responsavel_lab = so_nums(data.cbo_responsavel_lab)[:6] or "223415"
        if data.ordem_cabecalho_ativo is not None:
            s.ordem_cabecalho_ativo = bool(data.ordem_cabecalho_ativo)
        if data.ordem_brasao_ativo is not None:
            s.ordem_brasao_ativo = bool(data.ordem_brasao_ativo)
        if data.ordem_prefeitura is not None:
            s.ordem_prefeitura = data.ordem_prefeitura.strip()[:120]
        if data.ordem_departamento is not None:
            s.ordem_departamento = data.ordem_departamento.strip()[:120]

        if len(s.cidade) < 2:
            raise HTTPException(status_code=400, detail="Cidade inválida")
        db.add(s)
        db.commit()
        db.refresh(s)
    except HTTPException:
        raise
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        raise HTTPException(status_code=500, detail="Falha ao salvar configurações")
    return to_out(s)


@router.get("/settings/conflitos-codigos")
def diagnosticar_conflitos_codigos(
    db: Session = Depends(get_db),
    _: User = Depends(need_any_perm("cfg_geral", "cfg_dados", "usuarios")),
):
    """Analisa códigos duplicados, colisões entre módulos e códigos longos de exames de sangue."""
    from app.services.conflitos_codigos import analisar_e_resolver_codigos

    return analisar_e_resolver_codigos(db, aplicar=False)


@router.post("/settings/resolver-conflitos-codigos")
def executar_resolucao_conflitos_codigos(
    db: Session = Depends(get_db),
    _: User = Depends(need_any_perm("cfg_geral", "cfg_dados", "usuarios", acoes=("editar",))),
):
    """Padroniza e resolve conflitos/duplicidades de códigos de solicitação de forma segura."""
    from app.services.conflitos_codigos import analisar_e_resolver_codigos

    return analisar_e_resolver_codigos(db, aplicar=True)


# ---------- Gestão de Procedimentos / Exames Permitidos (SIGTAP) ----------
class ExamesPermitidosIn(BaseModel):
    codigos: list[str] = Field(default_factory=list)
    exames_por_tipo_fila: dict[str, list[str]] = Field(default_factory=dict)
    valores_combinados: dict[str, float] = Field(default_factory=dict)


@router.get("/settings/exames-permitidos")
def obter_exames_permitidos(
    db: Session = Depends(get_db),
    _user: User = Depends(get_user_ok),
):
    import json
    from app.models.lab_exames import SigtapProcedimento
    from app.models.tfd import TipoFila

    s = get_settings(db)
    raw = getattr(s, "exames_habilitados_sigtap", "") or ""
    codigos_habilitados = [c.strip() for c in raw.split(",") if c.strip()]

    raw_por_fila = getattr(s, "exames_por_tipo_fila_json", "{}") or "{}"
    try:
        exames_por_tipo_fila = json.loads(raw_por_fila)
        if not isinstance(exames_por_tipo_fila, dict):
            exames_por_tipo_fila = {}
    except Exception:
        exames_por_tipo_fila = {}

    raw_val_comb = getattr(s, "valores_combinados_sigtap_json", "{}") or "{}"
    try:
        valores_combinados = json.loads(raw_val_comb)
        if not isinstance(valores_combinados, dict):
            valores_combinados = {}
    except Exception:
        valores_combinados = {}

    # Tipos de fila/serviço que pertencem ao fluxo laboratorial ou à marcação direta.
    # Não há mais lista fixa hardcoded: a fonte é o catálogo tfd_tipos_fila.
    filas_db = db.exec(
        select(TipoFila).where(TipoFila.ativo == True).order_by(TipoFila.nome)
    ).all()

    tipos_fila_nomes: set[str] = set()
    tipos_fila_list: list[dict] = []

    def _anexar_tipo_fila(f: TipoFila, categoria: str) -> None:
        nome_f = (f.nome or "").strip()
        if not nome_f or nome_f in tipos_fila_nomes:
            return
        tipos_fila_nomes.add(nome_f)
        tipos_fila_list.append(
            {
                "id": nome_f,
                "nome": nome_f,
                "codigo": f.codigo or "",
                "categoria": categoria,
                "tipo_fila": f.tipo_fila or "",
            }
        )

    tipados = [
        f
        for f in filas_db
        if (f.tipo_fila or "").strip().upper()
        in ("EXAME_LABORATORIAL", "MARCACAO_DIRETA")
    ]
    for f in tipados:
        categoria = (
            "MARCACAO_DIRETA"
            if (f.tipo_fila or "").strip().upper() == "MARCACAO_DIRETA"
            else "LABORATORIO"
        )
        _anexar_tipo_fila(f, categoria)

    if not tipados:
        # Compatibilidade apenas com bases antigas ainda sem tipagem.
        # Nunca reintroduz a lista fixa: usa somente o que existe no catálogo.
        for f in filas_db:
            nome_upper = (f.nome or "").strip().upper()
            if any(k in nome_upper for k in ("LAB", "SANGUE", "ROTINA")):
                _anexar_tipo_fila(f, "LABORATORIO")

    # Procedimentos laboratoriais da tabela SIGTAP (Grupo 02, Subgrupo 02), exames locais sem SIGTAP (99...) e códigos habilitados/combinados
    cods_extra = sorted({c for c in (codigos_habilitados + list(valores_combinados.keys())) if c})
    cond_procs = or_(
        SigtapProcedimento.codigo.like("0202%"),
        (SigtapProcedimento.sem_codigo_especifico == True) & SigtapProcedimento.grupo_codigo.in_(["02", "99"]),
    )
    if cods_extra:
        cond_procs = or_(cond_procs, SigtapProcedimento.codigo.in_(cods_extra))
    procs = db.exec(
        select(SigtapProcedimento)
        .where(cond_procs)
        .order_by(SigtapProcedimento.descricao)
    ).all()

    lista_sigtap = [
        {
            "id": p.id,
            "codigo": p.codigo,
            "descricao": p.descricao,
            "instrumento": p.instrumento or "BPA-C",
            "valor_sa": round(float(p.valor_sa or 0.0), 2),
            "valor_sp": round(float(p.valor_sp or 0.0), 2),
            "valor_sh": round(float(p.valor_sh or 0.0), 2),
            "valor_sigtap": round(float(p.valor_sa or 0.0) + float(p.valor_sp or 0.0), 2),
            "valor_combinado": round(float(getattr(p, "valor_combinado", 0.0) or valores_combinados.get(p.codigo, 0.0) or 0.0), 2),
            "tipos_fila_permitidos": getattr(p, "tipos_fila_permitidos", "") or "",
            "sem_codigo_especifico": bool(getattr(p, "sem_codigo_especifico", False)),
            "codigo_faturamento_sigtap": getattr(p, "codigo_faturamento_sigtap", "") or "",
        }
        for p in procs
    ]

    return {
        "codigos_habilitados": codigos_habilitados,
        "total_habilitados": len(codigos_habilitados),
        "procedimentos_sigtap": lista_sigtap,
        "tipos_fila": tipos_fila_list,
        "exames_por_tipo_fila": exames_por_tipo_fila,
        "valores_combinados": valores_combinados,
    }


@router.put("/settings/exames-permitidos")
def salvar_exames_permitidos(
    data: ExamesPermitidosIn,
    db: Session = Depends(get_db),
    _user: User = Depends(need_any_perm("cfg_geral", "cfg_exames", acoes=("editar",))),
):
    import json
    from app.models.lab_exames import SigtapProcedimento

    s = get_settings(db)
    limpos = sorted({c.strip() for c in data.codigos if c.strip()})
    s.exames_habilitados_sigtap = ",".join(limpos)

    clean_por_fila = {}
    for tf, cods in (data.exames_por_tipo_fila or {}).items():
        tf_clean = tf.strip()
        if tf_clean:
            clean_por_fila[tf_clean] = sorted({c.strip() for c in cods if c.strip()})
    s.exames_por_tipo_fila_json = json.dumps(clean_por_fila, ensure_ascii=False)

    clean_val_comb = {}
    for cod, val in (data.valores_combinados or {}).items():
        cod_clean = cod.strip()
        if cod_clean:
            clean_val_comb[cod_clean] = max(0.0, round(float(val or 0.0), 2))
    s.valores_combinados_sigtap_json = json.dumps(clean_val_comb, ensure_ascii=False)

    db.add(s)

    # Sincroniza em SigtapProcedimento
    cods_salvar_extra = sorted({c for c in (limpos + list(clean_val_comb.keys())) if c})
    cond_salvar = or_(
        SigtapProcedimento.codigo.like("0202%"),
        (SigtapProcedimento.sem_codigo_especifico == True) & SigtapProcedimento.grupo_codigo.in_(["02", "99"]),
    )
    if cods_salvar_extra:
        cond_salvar = or_(cond_salvar, SigtapProcedimento.codigo.in_(cods_salvar_extra))
    procs = db.exec(select(SigtapProcedimento).where(cond_salvar)).all()
    for p in procs:
        alterado = False
        if p.codigo in clean_val_comb:
            novo_val = clean_val_comb[p.codigo]
            if getattr(p, "valor_combinado", 0.0) != novo_val:
                p.valor_combinado = novo_val
                alterado = True
        elif getattr(p, "valor_combinado", 0.0) > 0:
            # O mapa enviado é a fonte da verdade: código sem valor no mapa
            # precisa ser zerado também no catálogo. Sem isso, a tela voltaria
            # a exibir o valor antigo após limpar o último contrato local.
            p.valor_combinado = 0.0
            alterado = True

        filas_contendo = [tf for tf, cods in clean_por_fila.items() if p.codigo in cods]
        novo_tf_str = ",".join(sorted(filas_contendo))
        if getattr(p, "tipos_fila_permitidos", "") != novo_tf_str:
            p.tipos_fila_permitidos = novo_tf_str
            alterado = True

        if alterado:
            db.add(p)

    db.commit()
    db.refresh(s)
    return {
        "ok": True,
        "total_habilitados": len(limpos),
        "codigos_habilitados": limpos,
        "exames_por_tipo_fila": clean_por_fila,
        "valores_combinados": clean_val_comb,
    }


# ---------- Sincronização & Importação CNES (DATASUS / DEMAS / SCNES) ----------


@router.get("/settings/cnes/status")
def obter_status_integracao_cnes(
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_geral")),
):
    """Retorna o histórico da última sincronização/importação do CNES."""
    _ = user
    return obter_status_cnes(db)


@router.post("/settings/cnes/sincronizar")
async def sincronizar_cnes_demas(
    dry_run: bool = Query(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_geral", "editar")),
):
    """Consulta a API Pública DEMAS (DATASUS) pelo código IBGE configurado e aplica upsert seguro."""
    _ = user
    s = get_settings(db)
    codigo_ibge = re.sub(r"\D", "", getattr(s, "codigo_ibge", "") or "")
    if len(codigo_ibge) < 6:
        raise HTTPException(
            status_code=400,
            detail="Código IBGE do município não configurado nas Configurações Gerais.",
        )

    try:
        payload = await buscar_dados_cnes_demas(codigo_ibge)
        return executar_upsert_cnes(
            db,
            payload,
            origem="api_demas",
            codigo_ibge=codigo_ibge,
            dry_run=dry_run,
        )
    except CnesIntegracaoError as exc:
        if not dry_run:
            try:
                registrar_erro_cnes(db, origem="api_demas", codigo_ibge=codigo_ibge, erro=str(exc))
            except Exception:
                pass
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except HTTPException:
        raise
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        msg_erro = "Falha inesperada ao sincronizar os dados do CNES."
        if not dry_run:
            try:
                registrar_erro_cnes(db, origem="api_demas", codigo_ibge=codigo_ibge, erro=msg_erro)
            except Exception:
                pass
        raise HTTPException(status_code=500, detail=msg_erro)


@router.post("/settings/cnes/importar")
async def importar_arquivo_cnes(
    file: UploadFile = File(...),
    dry_run: bool = Query(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(need_perm("cfg_geral", "editar")),
):
    """Importa arquivo local do CNES (.zip, .xml ou .bck) e aplica upsert seguro."""
    _ = user
    nome_arquivo = (file.filename or "").strip()
    ext = Path(nome_arquivo).suffix.lower()
    if ext not in (".zip", ".xml", ".bck"):
        raise HTTPException(
            status_code=400,
            detail="Formato de arquivo não suportado. Envie um arquivo .zip, .xml ou .bck.",
        )

    conteudo = await file.read(MAX_CNES_UPLOAD_BYTES + 1)
    if not conteudo:
        raise HTTPException(status_code=400, detail="O arquivo enviado está vazio.")
    if len(conteudo) > MAX_CNES_UPLOAD_BYTES:
        raise HTTPException(
            status_code=400,
            detail="O arquivo excede o limite máximo permitido de 150 MB.",
        )

    s = get_settings(db)
    codigo_ibge = re.sub(r"\D", "", getattr(s, "codigo_ibge", "") or "")

    try:
        payload, origem = parsear_arquivo_cnes(
            nome_arquivo,
            conteudo,
            codigo_ibge=codigo_ibge,
        )
    except CnesUnsupportedBckError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except CnesArquivoInvalidoError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    try:
        return executar_upsert_cnes(
            db,
            payload,
            origem=origem,
            codigo_ibge=codigo_ibge,
            dry_run=dry_run,
        )
    except HTTPException:
        raise
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        msg_erro = "Falha inesperada ao processar a importação do arquivo CNES."
        if not dry_run:
            try:
                registrar_erro_cnes(db, origem=origem, codigo_ibge=codigo_ibge, erro=msg_erro)
            except Exception:
                pass
        raise HTTPException(status_code=500, detail=msg_erro)


# ---------- Importação em Lote de Valor Contrato Local (.doc / .docx / .xlsx / .csv / .pdf) ----------


class ContratoLocalItemConfirmarIn(BaseModel):
    codigo_sigtap: str = Field(default="", max_length=20)
    valor_contrato: float = Field(..., gt=0)
    criar_novo: bool = False
    criar_sigtap: bool = False
    nome_exame: str = Field(default="", max_length=1000)
    codigo_interno: str = Field(default="", max_length=20)


class ContratoLocalConfirmarIn(BaseModel):
    itens: list[ContratoLocalItemConfirmarIn] = Field(default_factory=list)
    modo: Literal["mesclar", "substituir"] = "mesclar"


@router.post("/settings/exames-permitidos/importar-contrato/preview")
async def preview_importacao_contrato_local(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _user: User = Depends(need_any_perm("cfg_geral", "cfg_exames", acoes=("editar",))),
):
    """Lê arquivo contratual (.doc/.docx/.xlsx/.csv/.pdf) e gera prévia cruzada com o SIGTAP sem alterar o banco."""
    from app.services.contrato_local_import_service import (
        MAX_CONTRATO_UPLOAD_BYTES,
        ContratoLocalArquivoError,
        gerar_previa_importacao_contrato_local,
    )

    nome_arquivo = (file.filename or "contrato").strip() or "contrato"
    raw = await file.read(MAX_CONTRATO_UPLOAD_BYTES + 1)
    if len(raw) > MAX_CONTRATO_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Arquivo excede o limite de {MAX_CONTRATO_UPLOAD_BYTES // (1024 * 1024)} MB.",
        )

    try:
        return gerar_previa_importacao_contrato_local(db, nome_arquivo, raw)
    except ContratoLocalArquivoError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/settings/exames-permitidos/importar-contrato/confirmar")
def confirmar_importacao_contrato_local_endpoint(
    payload: ContratoLocalConfirmarIn,
    db: Session = Depends(get_db),
    _user: User = Depends(need_any_perm("cfg_geral", "cfg_exames", acoes=("editar",))),
):
    """Aplica exclusivamente o Valor Contrato Local (`valor_combinado`), preservando os valores SIGTAP oficiais."""
    from app.services.contrato_local_import_service import confirmar_importacao_contrato_local

    try:
        return confirmar_importacao_contrato_local(
            db,
            [it.model_dump() for it in payload.itens],
            modo=payload.modo,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


