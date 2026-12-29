"""Endpoints de Gestão de Documentos de Pacientes (PDF/imagens, aba unificada e importação em massa)."""

from __future__ import annotations

import csv
import hashlib
import io
import logging
import re
import zipfile
from datetime import date, datetime
from pathlib import Path
from typing import Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlmodel import Session, select

from app.core.deps import get_db, get_user_from_header_or_query
from app.core.zip_seguro import (
    ZipLimiteError,
    ler_zip_entry_limitado,
    validar_zip_seguro,
)
from app.models.lab_fase6 import LabResultadoArquivo, SolicitacaoMestre
from app.models.paciente_documento import PacienteDocumento, TIPOS_DOCUMENTO_VALIDOS
from app.models.tfd import Paciente
from app.models.user import User
from app.services.laudo_storage import obter_caminho_arquivo_laudo
from app.services.permissoes import need_any_perm, tem_acao, tem_tela

logger = logging.getLogger("paciente_documentos")

router = APIRouter()

# Diretório base isolado (fora de pastas públicas/static)
STORAGE_DOCS_DIR = Path(__file__).resolve().parent.parent.parent.parent / "storage" / "paciente_documentos"
MAX_FILE_BYTES = 25 * 1024 * 1024  # 25 MB por arquivo (PDF ou imagem)
MAX_PDF_BYTES = MAX_FILE_BYTES  # compatibilidade com o nome antigo
MAX_GRUPO_BYTES = 150 * 1024 * 1024  # 150 MB por lançamento (vários arquivos)
MAX_ZIP_BYTES = 150 * 1024 * 1024  # 150 MB por pacote ZIP
MAX_ZIP_ENTRADAS = 500
MAX_ZIP_UNCOMPRESSED_BYTES = 200 * 1024 * 1024  # limite de descompressão (anti zip bomb)
MAX_MANIFESTO_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 100_000_000  # proteção contra imagens gigantes/bombas

MIME_PDF = "application/pdf"
MIME_JPEG = "image/jpeg"
MIME_PNG = "image/png"
EXT_POR_MIME = {MIME_PDF: ".pdf", MIME_JPEG: ".jpg", MIME_PNG: ".png"}
EXTENSOES_ACEITAS = (".pdf", ".jpg", ".jpeg", ".png")

TELAS_LEITURA_DOCS = (
    "documentos_pacientes",
    "tfd_pacientes",
    "tfd_medico",
    "lab_audit",
    "lab_auditoria_laudos",
)


def _exigir_permissao_leitura_download(user: User) -> User:
    """Valida RBAC para visualização/download autenticado de documentos de pacientes."""
    for tela in TELAS_LEITURA_DOCS:
        if tem_tela(user, tela) and tem_acao(user, tela, "ver"):
            return user
    raise HTTPException(status_code=403, detail="Sem permissão para visualizar documentos de pacientes.")


def _normalizar_tipo_documento(tipo: str) -> str:
    chave = (tipo or "").strip().upper()
    if chave not in TIPOS_DOCUMENTO_VALIDOS:
        validos = ", ".join(TIPOS_DOCUMENTO_VALIDOS.keys())
        raise HTTPException(
            status_code=400,
            detail=f"Tipo de documento inválido '{tipo}'. Valores aceitos: {validos}.",
        )
    return chave


def _parse_data_flexivel(valor: str | date | datetime | None) -> date | None:
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    texto = str(valor).strip()
    if not texto:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(texto[:10], fmt).date()
        except ValueError:
            continue
    raise HTTPException(
        status_code=400,
        detail=f"Data inválida '{texto}'. Use o formato AAAA-MM-DD ou DD/MM/AAAA.",
    )


def _validar_arquivo_bytes(conteudo: bytes, nome_original: str = "") -> tuple[str, str, str]:
    """Valida PDF/JPG/JPEG/PNG pelo conteúdo real.

    Retorna ``(sha256, mime_type, extensao_canonica)``. Rejeita vazio, grande
    demais, extensão fora da lista, assinatura desconhecida, extensão que não
    corresponde ao conteúdo e imagem corrompida/gigante.
    """
    if not conteudo:
        raise HTTPException(status_code=400, detail="O arquivo enviado está vazio.")
    if len(conteudo) > MAX_FILE_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"Arquivo excede o tamanho máximo permitido ({MAX_FILE_BYTES // (1024 * 1024)} MB).",
        )
    ext = Path(nome_original or "").suffix.lower()
    if ext and ext not in EXTENSOES_ACEITAS:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Formato de arquivo não permitido ({ext}). "
                "Envie PDF, JPG, JPEG ou PNG."
            ),
        )

    if conteudo.startswith(b"%PDF-"):
        if ext and ext != ".pdf":
            raise HTTPException(
                status_code=400,
                detail="A extensão do arquivo não corresponde ao conteúdo PDF.",
            )
        return hashlib.sha256(conteudo).hexdigest(), MIME_PDF, ".pdf"

    if conteudo.startswith(b"\xff\xd8\xff"):
        if ext and ext not in (".jpg", ".jpeg"):
            raise HTTPException(
                status_code=400,
                detail="A extensão do arquivo não corresponde ao conteúdo JPEG.",
            )
        mime, ext_canon = MIME_JPEG, ".jpg"
    elif conteudo.startswith(b"\x89PNG\r\n\x1a\n"):
        if ext and ext != ".png":
            raise HTTPException(
                status_code=400,
                detail="A extensão do arquivo não corresponde ao conteúdo PNG.",
            )
        mime, ext_canon = MIME_PNG, ".png"
    else:
        raise HTTPException(
            status_code=400,
            detail="Arquivo inválido. Envie um PDF, JPG, JPEG ou PNG válido.",
        )

    # Confirma que a imagem decodifica e tem dimensões seguras.
    try:
        from PIL import Image

        with Image.open(io.BytesIO(conteudo)) as im:
            largura, altura = im.size
            if (
                largura <= 0
                or altura <= 0
                or largura > 30000
                or altura > 30000
                or largura * altura > MAX_IMAGE_PIXELS
            ):
                raise ValueError("dimensões acima do limite permitido")
            im.verify()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail="Imagem inválida ou corrompida. Envie um JPG, JPEG ou PNG válido.",
        ) from exc

    return hashlib.sha256(conteudo).hexdigest(), mime, ext_canon


def _gravar_documento_storage(
    paciente_id: int, conteudo: bytes, sha256: str, extensao: str = ".pdf"
) -> tuple[str, Path]:
    hoje = datetime.utcnow()
    pasta = STORAGE_DOCS_DIR / hoje.strftime("%Y-%m")
    pasta.mkdir(parents=True, exist_ok=True)
    sufixo = uuid4().hex[:8]
    if not extensao.startswith("."):
        extensao = "." + extensao
    nome_sistema = f"doc_P{paciente_id:06d}_{sha256[:12]}_{sufixo}{extensao}"
    caminho = pasta / nome_sistema
    with open(caminho, "wb") as f:
        f.write(conteudo)
    return nome_sistema, caminho


def _gravar_pdf_storage(paciente_id: int, conteudo: bytes, sha256: str) -> tuple[str, Path]:
    return _gravar_documento_storage(paciente_id, conteudo, sha256, ".pdf")


def _nome_download_documento(doc: PacienteDocumento, doc_id: int) -> str:
    mime = (doc.mime_type or MIME_PDF).lower().strip()
    ext = EXT_POR_MIME.get(mime, "")
    original = (doc.nome_arquivo_original or doc.nome_arquivo_sistema or f"documento_{doc_id}").strip()
    if not ext:
        return original
    sufixo = Path(original).suffix.lower()
    aceitos = (".jpg", ".jpeg") if mime == MIME_JPEG else (ext,)
    if sufixo in aceitos:
        return original
    base = Path(original).stem or f"documento_{doc_id}"
    return f"{base}{ext}"


def obter_caminho_documento(doc: PacienteDocumento) -> Optional[Path]:
    """Retorna o caminho seguro no disco se existir e estiver contido em STORAGE_DOCS_DIR."""
    if not doc or not doc.caminho_storage:
        return None
    base = STORAGE_DOCS_DIR.resolve()
    p = Path(doc.caminho_storage).resolve()
    if not p.is_relative_to(base):
        logger.warning("Tentativa de acesso fora do storage de documentos: %s", p)
        return None
    if p.exists() and p.is_file():
        return p
    return None


def _serializar_documento(doc: PacienteDocumento) -> dict:
    return {
        "id": f"doc-{doc.id}",
        "id_registro": doc.id,
        "fonte": "documento",
        "paciente_id": doc.paciente_id,
        "tipo_documento": doc.tipo_documento,
        "tipo_documento_label": TIPOS_DOCUMENTO_VALIDOS.get(doc.tipo_documento, doc.tipo_documento),
        "titulo": doc.titulo or doc.nome_arquivo_original,
        "descricao": doc.descricao,
        "grupo_id": doc.grupo_id,
        "nome_arquivo": doc.nome_arquivo_original,
        "tamanho_bytes": doc.tamanho_bytes,
        "data_documento": doc.data_documento.isoformat() if doc.data_documento else None,
        "criado_em": doc.created_at.isoformat() if doc.created_at else None,
        "criado_por_nome": doc.criado_por_nome,
        "origem": doc.origem,
        "mime_type": doc.mime_type or MIME_PDF,
        "perfil_compressao": getattr(doc, "perfil_compressao", "PRESERVAR"),
        "status_compressao": getattr(doc, "status_compressao", "PENDENTE"),
        "download_url": f"/api/paciente-documentos/{doc.id}/download",
        "solicitacao_id": None,
    }


def _serializar_laudo_lab(arq: LabResultadoArquivo, sol: SolicitacaoMestre | None) -> dict:
    cod_solic = (getattr(sol, "codigo_solicitacao", "") or "").strip() if sol else ""
    if not cod_solic and arq.solicitacao_id:
        cod_solic = f"SL-{arq.solicitacao_id:06d}"
    data_ref = getattr(sol, "data_agendada", None) if sol else None
    if not data_ref and arq.enviado_em:
        data_ref = arq.enviado_em.date()
    return {
        "id": f"lab-{arq.id}",
        "id_registro": arq.id,
        "fonte": "laboratorio",
        "paciente_id": arq.paciente_id,
        "tipo_documento": "RESULTADO_EXAME",
        "tipo_documento_label": "Resultado de Exame (Laboratório)",
        "titulo": f"Laudo Laboratorial {cod_solic}".strip(),
        "descricao": f"Resultado anexado pelo laboratório ({arq.enviado_por or 'Laboratório'})",
        "nome_arquivo": arq.nome_arquivo_original,
        "tamanho_bytes": arq.tamanho_bytes,
        "data_documento": data_ref.isoformat() if data_ref else None,
        "criado_em": arq.enviado_em.isoformat() if arq.enviado_em else None,
        "criado_por_nome": arq.enviado_por or "Laboratório",
        "origem": "laboratorio_laudo",
        "mime_type": getattr(arq, "mime_type", MIME_PDF) or MIME_PDF,
        "perfil_compressao": "PRESERVAR",
        "status_compressao": getattr(arq, "status_compressao", "PENDENTE"),
        "download_url": f"/api/paciente-documentos/lab/{arq.id}/download",
        "solicitacao_id": arq.solicitacao_id,
    }


def _apenas_digitos(valor: str | None) -> str:
    return "".join(ch for ch in (valor or "") if ch.isdigit())


def _indexar_pacientes_para_match(db: Session) -> dict[str, dict]:
    """Carrega índices em memória dos pacientes oficiais (PEC/local) sem duplicar registros."""
    pacientes = list(db.exec(select(Paciente)).all())
    por_id: dict[int, Paciente] = {}
    por_cpf: dict[str, list[Paciente]] = {}
    por_cns: dict[str, list[Paciente]] = {}
    por_prontuario: dict[str, list[Paciente]] = {}

    for p in pacientes:
        if p.id is not None:
            por_id[p.id] = p
        cpf_d = _apenas_digitos(p.cpf)
        if len(cpf_d) == 11:
            por_cpf.setdefault(cpf_d, []).append(p)
        cns_d = _apenas_digitos(p.cns)
        if len(cns_d) >= 11:
            por_cns.setdefault(cns_d, []).append(p)
        pront = (p.codigo_prontuario or "").strip().upper()
        if pront:
            por_prontuario.setdefault(pront, []).append(p)

    return {
        "por_id": por_id,
        "por_cpf": por_cpf,
        "por_cns": por_cns,
        "por_prontuario": por_prontuario,
    }


def _resolver_paciente_por_chaves(
    indices: dict[str, dict],
    *,
    paciente_id: str | int | None = None,
    cpf: str | None = None,
    cns: str | None = None,
    prontuario: str | None = None,
) -> tuple[Paciente | None, str]:
    """Cruza identificador com pacientes oficiais no banco sem criar novos registros."""
    if paciente_id is not None and str(paciente_id).strip():
        try:
            pid = int(str(paciente_id).strip())
            pac = indices["por_id"].get(pid)
            if pac:
                return pac, ""
            return None, f"Paciente ID {pid} não encontrado na base oficial."
        except ValueError:
            return None, f"ID de paciente inválido: '{paciente_id}'."

    cpf_d = _apenas_digitos(cpf)
    if cpf_d:
        cpf_pad = cpf_d.zfill(11) if len(cpf_d) <= 11 else cpf_d
        cands = indices["por_cpf"].get(cpf_pad, [])
        if len(cands) == 1:
            return cands[0], ""
        if len(cands) > 1:
            return None, f"CPF {cpf_pad} possui múltiplos cadastros ({len(cands)}) — resolva a duplicidade antes de importar."

    cns_d = _apenas_digitos(cns)
    if cns_d:
        cands = indices["por_cns"].get(cns_d, [])
        if len(cands) == 1:
            return cands[0], ""
        if len(cands) > 1:
            return None, f"CNS {cns_d} possui múltiplos cadastros ({len(cands)})."

    pront = (prontuario or "").strip().upper()
    if pront:
        cands = indices["por_prontuario"].get(pront, [])
        if len(cands) == 1:
            return cands[0], ""
        if len(cands) > 1:
            return None, f"Prontuário {pront} possui múltiplos cadastros."

    if cpf_d or cns_d or pront:
        return None, "Paciente não localizado na base oficial (PEC/local) pelos identificadores informados."
    return None, "Nenhum identificador (CPF, CNS, Prontuário ou ID) encontrado para vincular o documento."


def _extrair_identificador_nome_arquivo(nome_arquivo: str) -> dict[str, str | None]:
    """Infere CPF (11 dígitos), CNS (15 dígitos) ou ID (ID_123 / PAC_123) pelo nome do PDF."""
    stem = Path(nome_arquivo).stem
    # Padrão explícito ID_123 ou PAC_123 ou P123_...
    m_id = re.search(r"(?:^|[_\-\s])(?:ID|PAC|P)[_\-]?(\d{1,9})(?:[_\-\s]|$)", stem, re.IGNORECASE)
    if m_id:
        return {"paciente_id": m_id.group(1), "cpf": None, "cns": None}

    # Sequência contínua de 15 dígitos -> CNS
    m_cns = re.search(r"(?<!\d)(\d{15})(?!\d)", stem)
    if m_cns:
        return {"paciente_id": None, "cpf": None, "cns": m_cns.group(1)}

    # Sequência contínua de 11 dígitos (ou CPF pontuado) -> CPF
    digitos_blocos = re.findall(r"\d+", stem)
    juntos = "".join(digitos_blocos)
    m_cpf = re.search(r"(?<!\d)(\d{11})(?!\d)", stem)
    if m_cpf:
        return {"paciente_id": None, "cpf": m_cpf.group(1), "cns": None}
    if len(juntos) == 11:
        return {"paciente_id": None, "cpf": juntos, "cns": None}
    if len(juntos) == 15:
        return {"paciente_id": None, "cpf": None, "cns": juntos}

    return {"paciente_id": None, "cpf": None, "cns": None}


def _ler_manifesto(nome: str, raw: bytes) -> list[dict[str, str]]:
    """Lê manifesto CSV ou XLSX e normaliza nomes de colunas."""
    ext = Path(nome).suffix.lower()
    linhas: list[dict[str, str]] = []

    if ext == ".csv":
        texto = None
        for enc in ("utf-8-sig", "utf-8", "latin-1"):
            try:
                texto = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if texto is None:
            raise HTTPException(status_code=400, detail="Não foi possível decodificar o manifesto CSV.")
        sample = texto[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=";,|\t")
            delim = dialect.delimiter
        except csv.Error:
            delim = ";" if ";" in sample else ","
        reader = csv.DictReader(io.StringIO(texto), delimiter=delim)
        for row in reader:
            norm = {
                (k or "").strip().lower(): (str(v).strip() if v is not None else "")
                for k, v in row.items()
                if k is not None
            }
            if any(norm.values()):
                linhas.append(norm)
        return linhas

    if ext == ".xlsx":
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise HTTPException(
                status_code=400,
                detail="Suporte a manifesto .xlsx indisponível neste servidor; utilize .csv.",
            ) from exc
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        ws = wb.active
        rows_iter = ws.iter_rows(values_only=True)
        header_raw = next(rows_iter, None)
        if not header_raw:
            return []
        headers = [str(h or "").strip().lower() for h in header_raw]
        for vals in rows_iter:
            norm = {
                headers[i]: (str(vals[i]).strip() if i < len(vals) and vals[i] is not None else "")
                for i in range(len(headers))
                if headers[i]
            }
            if any(norm.values()):
                linhas.append(norm)
        return linhas

    raise HTTPException(status_code=400, detail="Formato de manifesto não suportado. Use .csv ou .xlsx.")


@router.get("/tipos")
@router.get("/tipos-documento")
def listar_tipos_documento(
    _user: User = Depends(need_any_perm(*TELAS_LEITURA_DOCS, acoes=("ver",))),
):
    """Lista os tipos de documentos disponíveis para classificação (fonte única: TIPOS_DOCUMENTO_VALIDOS)."""
    return [{"codigo": k, "rotulo": v} for k, v in TIPOS_DOCUMENTO_VALIDOS.items()]


@router.post("/upload")
async def upload_documento_paciente(
    paciente_id: int = Form(...),
    tipo_documento: str = Form(...),
    titulo: str = Form(default=""),
    descricao: str = Form(default=""),
    data_documento: Optional[str] = Form(default=None),
    arquivo: UploadFile | None = File(default=None),
    arquivos: list[UploadFile] | None = File(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(need_any_perm("documentos_pacientes", "tfd_pacientes", acoes=("criar",))),
):
    """Anexa um ou vários PDFs ao prontuário do paciente em storage privado.

    Os arquivos enviados na mesma requisição formam um único lançamento com o
    título informado (ex.: "Raio X Abdome" com as incidências em PDFs
    separados). Mantém ``arquivo`` para compatibilidade com clientes antigos.
    """
    pac = db.get(Paciente, paciente_id)
    if not pac:
        raise HTTPException(status_code=404, detail="Paciente não encontrado.")

    tipo_norm = _normalizar_tipo_documento(tipo_documento)
    data_doc = _parse_data_flexivel(data_documento)

    enviados = [f for f in (arquivos or []) if f is not None]
    if arquivo is not None:
        enviados.insert(0, arquivo)
    if not enviados:
        raise HTTPException(
            status_code=400,
            detail="Selecione ao menos um arquivo (PDF, JPG, JPEG ou PNG).",
        )

    preparados: list[tuple[str, bytes, str, str, str]] = []
    total_bytes = 0
    for ups in enviados:
        conteudo = await ups.read(MAX_FILE_BYTES + 1)
        if len(conteudo) > MAX_FILE_BYTES:
            raise HTTPException(
                status_code=400,
                detail=f"Arquivo excede o tamanho máximo permitido ({MAX_FILE_BYTES // (1024 * 1024)} MB).",
            )
        sha256, mime, ext = _validar_arquivo_bytes(conteudo, ups.filename or "")
        total_bytes += len(conteudo)
        if total_bytes > MAX_GRUPO_BYTES:
            raise HTTPException(
                status_code=400,
                detail=(
                    "A soma dos arquivos do lançamento excede o limite de "
                    f"{MAX_GRUPO_BYTES // (1024 * 1024)} MB."
                ),
            )
        nome_orig = Path(ups.filename or f"documento{ext}").name[:250]
        preparados.append((nome_orig, conteudo, sha256, mime, ext))

    grupo_id = uuid4().hex
    descricao_norm = (descricao or "").strip()[:500]
    titulo_base = (titulo or "").strip()[:200] or Path(preparados[0][0]).stem[:200]
    usuario_nome = (getattr(user, "nome", "") or getattr(user, "username", "") or "")[:120]

    docs: list[PacienteDocumento] = []
    for nome_orig, conteudo, sha256, mime, ext in preparados:
        nome_sistema, caminho = _gravar_documento_storage(paciente_id, conteudo, sha256, ext)
        doc = PacienteDocumento(
            paciente_id=paciente_id,
            tipo_documento=tipo_norm,
            titulo=titulo_base,
            descricao=descricao_norm,
            grupo_id=grupo_id,
            nome_arquivo_original=nome_orig,
            nome_arquivo_sistema=nome_sistema,
            caminho_storage=str(caminho),
            sha256_hash=sha256,
            tamanho_bytes=len(conteudo),
            mime_type=mime,
            data_documento=data_doc,
            criado_por_id=user.id,
            criado_por_nome=usuario_nome,
            origem="upload_manual",
            ativo=True,
            status_compressao="PENDENTE",
            perfil_compressao="PRESERVAR",
            sha256_arquivo_atual=sha256,
            tamanho_original_bytes=len(conteudo),
        )
        db.add(doc)
        docs.append(doc)

    db.commit()
    for doc in docs:
        db.refresh(doc)

    itens = [_serializar_documento(doc) for doc in docs]
    # Mantém o formato antigo no topo (campos do primeiro PDF) e acrescenta o
    # lançamento completo em ``itens`` para o cliente novo.
    resposta = dict(itens[0])
    resposta["grupo_id"] = grupo_id
    resposta["total"] = len(itens)
    resposta["itens"] = itens
    return resposta


@router.get("/paciente/{paciente_id}")
def listar_documentos_paciente(
    paciente_id: int,
    tipo_documento: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(need_any_perm(*TELAS_LEITURA_DOCS, acoes=("ver",))),
):
    """Lista documentos do paciente unificando anexos manuais/massa e laudos PDF de laboratório."""
    pac = db.get(Paciente, paciente_id)
    if not pac:
        raise HTTPException(status_code=404, detail="Paciente não encontrado.")

    tipo_filtro = _normalizar_tipo_documento(tipo_documento) if (tipo_documento or "").strip() else None

    itens: list[dict] = []

    # 1. Documentos anexados diretamente (PacienteDocumento)
    stmt_docs = select(PacienteDocumento).where(
        PacienteDocumento.paciente_id == paciente_id,
        PacienteDocumento.ativo == True,  # noqa: E712
    )
    if tipo_filtro:
        stmt_docs = stmt_docs.where(PacienteDocumento.tipo_documento == tipo_filtro)
    for doc in db.exec(stmt_docs).all():
        itens.append(_serializar_documento(doc))

    # 2. Laudos PDF anexados pelos laboratórios (LabResultadoArquivo) — sem duplicar arquivos
    if tipo_filtro is None or tipo_filtro == "RESULTADO_EXAME":
        arqs_lab = list(
            db.exec(
                select(LabResultadoArquivo).where(
                    LabResultadoArquivo.paciente_id == paciente_id,
                    LabResultadoArquivo.ativo == True,  # noqa: E712
                )
            ).all()
        )
        solic_ids = {a.solicitacao_id for a in arqs_lab if a.solicitacao_id}
        solics_map: dict[int, SolicitacaoMestre] = {}
        if solic_ids:
            for s in db.exec(select(SolicitacaoMestre).where(SolicitacaoMestre.id.in_(solic_ids))).all():
                if s.id is not None:
                    solics_map[s.id] = s
        for arq in arqs_lab:
            itens.append(_serializar_laudo_lab(arq, solics_map.get(arq.solicitacao_id)))

    # Ordena do mais recente para o mais antigo
    itens.sort(
        key=lambda x: (x.get("data_documento") or "", x.get("criado_em") or ""),
        reverse=True,
    )

    return {
        "paciente_id": paciente_id,
        "paciente_nome": pac.nome,
        "total": len(itens),
        "itens": itens,
    }


@router.get("/{doc_id}/download")
def download_documento_paciente(
    doc_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_user_from_header_or_query),
):
    """Download/visualização autenticada de documento PDF do paciente."""
    _exigir_permissao_leitura_download(user)
    doc = db.get(PacienteDocumento, doc_id)
    if not doc or not doc.ativo:
        raise HTTPException(status_code=404, detail="Documento não encontrado.")
    caminho = obter_caminho_documento(doc)
    if not caminho:
        raise HTTPException(status_code=404, detail="Arquivo PDF não encontrado no storage do servidor.")
    media_type = (doc.mime_type or MIME_PDF).strip() or MIME_PDF
    return FileResponse(
        path=str(caminho),
        media_type=media_type,
        filename=_nome_download_documento(doc, doc_id),
        content_disposition_type="inline",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/lab/{arquivo_id}/download")
def download_laudo_lab_unificado(
    arquivo_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_user_from_header_or_query),
):
    """Download/visualização autenticada de laudo PDF de laboratório pela aba unificada."""
    _exigir_permissao_leitura_download(user)
    arq = db.get(LabResultadoArquivo, arquivo_id)
    if not arq or not arq.ativo:
        raise HTTPException(status_code=404, detail="Laudo laboratorial não encontrado.")
    caminho = obter_caminho_arquivo_laudo(arq)
    if not caminho:
        raise HTTPException(status_code=404, detail="Arquivo PDF do laudo não encontrado no storage.")
    return FileResponse(
        path=str(caminho),
        media_type=getattr(arq, "mime_type", None) or "application/pdf",
        filename=arq.nome_arquivo_original or arq.nome_arquivo_sistema or f"laudo_{arquivo_id}.pdf",
        content_disposition_type="inline",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.delete("/grupo/{grupo_id}")
def excluir_grupo_documentos(
    grupo_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(need_any_perm("documentos_pacientes", "tfd_pacientes", acoes=("excluir",))),
):
    """Desativa (soft-delete) todos os PDFs de um lançamento de uma vez."""
    docs = list(
        db.exec(
            select(PacienteDocumento).where(
                PacienteDocumento.grupo_id == grupo_id,
                PacienteDocumento.ativo == True,  # noqa: E712
            )
        ).all()
    )
    if not docs:
        raise HTTPException(status_code=404, detail="Lançamento não encontrado ou já removido.")
    agora = datetime.utcnow()
    for doc in docs:
        doc.ativo = False
        doc.updated_at = agora
        db.add(doc)
    db.commit()
    return {"ok": True, "grupo_id": grupo_id, "removidos": len(docs)}


@router.delete("/{doc_id}")
def excluir_documento_paciente(
    doc_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(need_any_perm("documentos_pacientes", "tfd_pacientes", acoes=("excluir",))),
):
    """Desativa (soft-delete) um documento anexado ao paciente."""
    doc = db.get(PacienteDocumento, doc_id)
    if not doc or not doc.ativo:
        raise HTTPException(status_code=404, detail="Documento não encontrado.")
    doc.ativo = False
    doc.updated_at = datetime.utcnow()
    db.add(doc)
    db.commit()
    return {"ok": True, "id": doc_id}


@router.post("/importar-massa")
async def importar_documentos_em_massa(
    arquivo_zip: UploadFile = File(...),
    manifesto: Optional[UploadFile] = File(default=None),
    tipo_documento_padrao: str = Form(default="OUTROS"),
    simular: bool = Form(default=True),
    db: Session = Depends(get_db),
    user: User = Depends(need_any_perm("cfg_importar", "integracoes", "documentos_pacientes", acoes=("criar",))),
):
    """Importação em massa de PDFs e imagens via ZIP + manifesto CSV/XLSX (ou padrão no nome)."""
    tipo_padrao = _normalizar_tipo_documento(tipo_documento_padrao)
    raw_zip = await arquivo_zip.read()
    if not raw_zip:
        raise HTTPException(status_code=400, detail="O arquivo ZIP enviado está vazio.")
    if len(raw_zip) > MAX_ZIP_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"Arquivo ZIP excede o limite de {MAX_ZIP_BYTES // (1024 * 1024)} MB.",
        )

    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_zip))
    except zipfile.BadZipFile as exc:
        raise HTTPException(status_code=400, detail="Arquivo inválido. Envie um pacote .zip válido.") from exc

    indices = _indexar_pacientes_para_match(db)

    # Mapeia arquivos do ZIP (PDF/JPG/JPEG/PNG) por nome completo e basename
    arquivos_zip: dict[str, tuple[str, bytes]] = {}
    arquivos_por_basename: dict[str, list[str]] = {}
    manifesto_interno: tuple[str, bytes] | None = None

    with zf:
        try:
            infos = validar_zip_seguro(
                zf,
                max_entradas=MAX_ZIP_ENTRADAS,
                max_entrada_bytes=MAX_FILE_BYTES,
                max_total_bytes=MAX_ZIP_UNCOMPRESSED_BYTES,
            )[0]
        except ZipLimiteError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        acumulado = 0
        for info in infos:
            nome_interno = info.filename.replace("\\", "/")
            base = Path(nome_interno).name
            if not base or base.startswith(".") or nome_interno.startswith("__MACOSX/"):
                continue
            ext = Path(base).suffix.lower()
            if ext in EXTENSOES_ACEITAS:
                chave = nome_interno.lower()
                try:
                    conteudo, acumulado = ler_zip_entry_limitado(
                        zf,
                        info,
                        acumulado=acumulado,
                        max_entrada_bytes=MAX_FILE_BYTES,
                        max_total_bytes=MAX_ZIP_UNCOMPRESSED_BYTES,
                    )
                except ZipLimiteError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
                arquivos_zip[chave] = (base, conteudo)
                arquivos_por_basename.setdefault(base.lower(), []).append(chave)
            elif ext in (".csv", ".xlsx") and manifesto is None and manifesto_interno is None:
                try:
                    conteudo_man, acumulado = ler_zip_entry_limitado(
                        zf,
                        info,
                        acumulado=acumulado,
                        max_entrada_bytes=MAX_MANIFESTO_BYTES,
                        max_total_bytes=MAX_ZIP_UNCOMPRESSED_BYTES,
                    )
                except ZipLimiteError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
                manifesto_interno = (base, conteudo_man)

    linhas_manifesto: list[dict[str, str]] = []
    if manifesto is not None:
        raw_man = await manifesto.read(MAX_MANIFESTO_BYTES + 1)
        if len(raw_man) > MAX_MANIFESTO_BYTES:
            raise HTTPException(status_code=400, detail="Manifesto excede o limite de 10 MB.")
        if raw_man:
            linhas_manifesto = _ler_manifesto(manifesto.filename or "manifesto.csv", raw_man)
    elif manifesto_interno is not None:
        linhas_manifesto = _ler_manifesto(manifesto_interno[0], manifesto_interno[1])

    # Hashes já existentes por (paciente_id, tipo_documento) para evitar duplicidade idempotente
    existentes: set[tuple[int, str, str]] = {
        (d.paciente_id, d.tipo_documento, d.sha256_hash)
        for d in db.exec(select(PacienteDocumento).where(PacienteDocumento.ativo == True)).all()  # noqa: E712
    }

    itens_relatorio: list[dict] = []
    importados = 0
    duplicados = 0
    pendentes = 0
    usuario_nome = (getattr(user, "nome", "") or getattr(user, "username", "") or "")[:120]

    def _processar_entrada(
        *,
        nome_ref: str,
        conteudo_arquivo: bytes | None,
        paciente_id_val: str | None,
        cpf_val: str | None,
        cns_val: str | None,
        pront_val: str | None,
        tipo_val: str,
        titulo_val: str,
        data_val: str | None,
    ) -> None:
        nonlocal importados, duplicados, pendentes

        if conteudo_arquivo is None:
            pendentes += 1
            itens_relatorio.append({
                "arquivo": nome_ref,
                "status": "erro",
                "motivo": "Arquivo listado no manifesto não foi encontrado dentro do ZIP.",
                "paciente_id": None,
                "paciente_nome": None,
                "paciente_cpf": None,
                "tipo_documento": tipo_val,
            })
            return

        try:
            tipo_norm = _normalizar_tipo_documento(tipo_val or tipo_padrao)
            sha256, mime, ext = _validar_arquivo_bytes(conteudo_arquivo, nome_ref)
            data_doc = _parse_data_flexivel(data_val)
        except HTTPException as exc:
            pendentes += 1
            itens_relatorio.append({
                "arquivo": nome_ref,
                "status": "erro",
                "motivo": str(exc.detail),
                "paciente_id": None,
                "paciente_nome": None,
                "paciente_cpf": None,
                "tipo_documento": tipo_val or tipo_padrao,
            })
            return

        pac, erro_pac = _resolver_paciente_por_chaves(
            indices,
            paciente_id=paciente_id_val,
            cpf=cpf_val,
            cns=cns_val,
            prontuario=pront_val,
        )
        if not pac or pac.id is None:
            pendentes += 1
            itens_relatorio.append({
                "arquivo": nome_ref,
                "status": "erro",
                "motivo": erro_pac,
                "paciente_id": None,
                "paciente_nome": None,
                "paciente_cpf": cpf_val,
                "tipo_documento": tipo_norm,
            })
            return

        chave_dup = (pac.id, tipo_norm, sha256)
        if chave_dup in existentes:
            duplicados += 1
            itens_relatorio.append({
                "arquivo": nome_ref,
                "status": "duplicado",
                "motivo": "Documento idêntico (mesmo SHA-256 e tipo) já anexado ao paciente.",
                "paciente_id": pac.id,
                "paciente_nome": pac.nome,
                "paciente_cpf": pac.cpf,
                "tipo_documento": tipo_norm,
            })
            return

        if not simular:
            nome_sistema, caminho = _gravar_documento_storage(pac.id, conteudo_arquivo, sha256, ext)
            doc = PacienteDocumento(
                paciente_id=pac.id,
                tipo_documento=tipo_norm,
                titulo=(titulo_val or "").strip()[:200] or Path(nome_ref).name[:200],
                descricao="Importado em massa via pacote ZIP.",
                nome_arquivo_original=Path(nome_ref).name[:250],
                nome_arquivo_sistema=nome_sistema,
                caminho_storage=str(caminho),
                sha256_hash=sha256,
                tamanho_bytes=len(conteudo_arquivo),
                mime_type=mime,
                data_documento=data_doc,
                criado_por_id=user.id,
                criado_por_nome=usuario_nome,
                origem="importacao_massa",
                ativo=True,
                status_compressao="PENDENTE",
                perfil_compressao="PRESERVAR",
                sha256_arquivo_atual=sha256,
                tamanho_original_bytes=len(conteudo_arquivo),
            )
            db.add(doc)

        existentes.add(chave_dup)
        importados += 1
        itens_relatorio.append({
            "arquivo": nome_ref,
            "status": "ok",
            "motivo": "Pronto para importar" if simular else "Importado com sucesso",
            "paciente_id": pac.id,
            "paciente_nome": pac.nome,
            "paciente_cpf": pac.cpf,
            "tipo_documento": tipo_norm,
        })

    if linhas_manifesto:
        for row in linhas_manifesto:
            arq_col = (
                row.get("arquivo")
                or row.get("nome_arquivo")
                or row.get("pdf")
                or row.get("imagem")
                or row.get("filename")
                or ""
            ).replace("\\", "/").strip()
            if not arq_col:
                pendentes += 1
                itens_relatorio.append({
                    "arquivo": "(linha sem nome de arquivo)",
                    "status": "erro",
                    "motivo": "Coluna 'arquivo' vazia no manifesto.",
                    "paciente_id": None,
                    "paciente_nome": None,
                    "paciente_cpf": None,
                    "tipo_documento": tipo_padrao,
                })
                continue

            chave_exact = arq_col.lower()
            conteudo_arquivo: bytes | None = None
            nome_ref = Path(arq_col).name
            if chave_exact in arquivos_zip:
                nome_ref, conteudo_arquivo = arquivos_zip[chave_exact]
            else:
                cands = arquivos_por_basename.get(Path(arq_col).name.lower(), [])
                if len(cands) == 1:
                    nome_ref, conteudo_arquivo = arquivos_zip[cands[0]]

            _processar_entrada(
                nome_ref=nome_ref,
                conteudo_arquivo=conteudo_arquivo,
                paciente_id_val=row.get("paciente_id") or row.get("id"),
                cpf_val=row.get("cpf"),
                cns_val=row.get("cns"),
                pront_val=row.get("prontuario") or row.get("codigo_prontuario"),
                tipo_val=row.get("tipo_documento") or row.get("tipo") or tipo_padrao,
                titulo_val=row.get("titulo") or "",
                data_val=row.get("data_documento") or row.get("data"),
            )
    else:
        for _chave, (base, conteudo_arquivo) in sorted(arquivos_zip.items()):
            ident = _extrair_identificador_nome_arquivo(base)
            _processar_entrada(
                nome_ref=base,
                conteudo_arquivo=conteudo_arquivo,
                paciente_id_val=ident["paciente_id"],
                cpf_val=ident["cpf"],
                cns_val=ident["cns"],
                pront_val=None,
                tipo_val=tipo_padrao,
                titulo_val=Path(base).stem,
                data_val=None,
            )

    if not simular and importados > 0:
        db.commit()

    return {
        "simulacao": simular,
        "usou_manifesto": bool(linhas_manifesto),
        "total_pdfs_zip": len(arquivos_zip),
        "total_arquivos_zip": len(arquivos_zip),
        "total_processados": len(itens_relatorio),
        "importados": importados,
        "duplicados": duplicados,
        "pendentes_ou_erros": pendentes,
        "itens": itens_relatorio,
    }
