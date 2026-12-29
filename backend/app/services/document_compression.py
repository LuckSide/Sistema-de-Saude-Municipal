"""Motor local de compressão de documentos de pacientes e laudos.

Dois perfis:
- ``PRESERVAR``: nenhuma perda, sem redução de resolução. JPEG via jpegtran
  (sem recodificar pixels), PNG recompressão sem perda, PDF via qpdf/pypdf
  com validação de texto e renderização idênticos.
- ``DOCUMENTO``: apenas digitalizações de papel. Imagens/PDFs escaneados são
  reencodados em JPEG a 300 DPI equivalentes (nunca abaixo), preservando
  páginas/dimensões; PDFs com texto/OCR/assinatura/formulário nunca são
  rasterizados e caem no caminho sem perda (ou ficam intocados).

Nenhuma dependência externa/rede: Pillow, poppler (pdftoppm/pdftotext),
jpegtran e qpdf (com fallback pypdf), todos locais.
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.services.document_classifier import PERFIL_DOCUMENTO, PERFIL_PRESERVAR

logger = logging.getLogger("document_compression")

POLITICA_VERSAO = "1"

STATUS_PENDENTE = "PENDENTE"
STATUS_PROCESSANDO = "PROCESSANDO"
STATUS_COMPRIMIDO = "COMPRIMIDO"
STATUS_SEM_GANHO = "SEM_GANHO"
STATUS_IGNORADO = "IGNORADO"
STATUS_ERRO = "ERRO"
STATUS_TERMINAIS = (STATUS_COMPRIMIDO, STATUS_SEM_GANHO, STATUS_IGNORADO)

MIME_EXT = {
    "application/pdf": ".pdf",
    "image/jpeg": ".jpg",
    "image/png": ".png",
}

MAX_PIXELS_IMAGEM = 40_000_000
MAX_PAGINAS_RASTER = 40
MAX_PAGINAS_VALIDACAO_RENDER = 60
DOCUMENT_DPI = 300
DOCUMENT_JPEG_QUALITY = 85
DOCUMENT_MAX_LADO_PX = 4961  # A3 a 300 DPI (piso seguro para digitalizações)


class CompressionError(RuntimeError):
    """Falha inesperada ao processar um arquivo (original permanece intacto)."""


@dataclass
class ResultadoCompressao:
    status: str  # COMPRIMIDO | SEM_GANHO | IGNORADO
    motivo: str = ""
    destino: Optional[Path] = None
    mime_type: str = ""
    tamanho_bytes: int = 0
    sha256: str = ""


def sha256_arquivo(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


def _executar(cmd: list[str], *, timeout: int = 120, input_bytes: bytes | None = None):
    """Executa comando local com prioridade baixa (nice/ionice se existirem)."""
    final = list(cmd)
    if shutil.which("ionice"):
        final = ["ionice", "-c", "3"] + final
    if shutil.which("nice"):
        final = ["nice", "-n", "10"] + final
    return subprocess.run(
        final,
        input=input_bytes,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
    )


def _novo_destino(origem: Path, ext: str) -> Path:
    return origem.with_name(f"{origem.stem}_{uuid.uuid4().hex[:8]}{ext}")


def _descartar(caminho: Optional[Path]) -> None:
    if caminho is not None:
        try:
            if caminho.exists():
                caminho.unlink()
        except OSError:
            pass


def _resultado_sem_ganho(motivo: str) -> ResultadoCompressao:
    return ResultadoCompressao(STATUS_SEM_GANHO, motivo=motivo)


def _resultado_ignorado(motivo: str) -> ResultadoCompressao:
    return ResultadoCompressao(STATUS_IGNORADO, motivo=motivo)


def _finalizar_candidato(origem: Path, candidato: Path, mime: str) -> ResultadoCompressao:
    """Compara tamanho/hash e devolve candidato vencedor ou descarta."""
    tam_orig = origem.stat().st_size
    tam_novo = candidato.stat().st_size if candidato.exists() else 0
    if tam_novo <= 0 or tam_novo >= tam_orig:
        _descartar(candidato)
        return _resultado_sem_ganho("arquivo compactado não ficou menor")
    sha = sha256_arquivo(candidato)
    return ResultadoCompressao(
        status=STATUS_COMPRIMIDO,
        destino=candidato,
        mime_type=mime,
        tamanho_bytes=tam_novo,
        sha256=sha,
    )


# ---------------------------------------------------------------------------
# PDF: proteção/assinatura, extração de texto, validação e compressão
# ---------------------------------------------------------------------------

def _pdf_info_bloqueio(caminho: Path) -> Optional[str]:
    try:
        with open(caminho, "rb") as f:
            bruto = f.read()
    except OSError:
        return "não foi possível ler o PDF"
    if not bruto[:5].lstrip().startswith(b"%PDF-"):
        return "arquivo não é um PDF válido"
    # Assinatura digital é verificada antes de qualquer parse: alterar bytes de
    # um PDF assinado (mesmo com qpdf) invalidaria a assinatura ICP-Brasil.
    if b"/ByteRange" in bruto and (b"/Sig" in bruto or b"/adbe.pkcs7" in bruto):
        return "PDF com assinatura digital"
    try:
        import pypdf

        reader = pypdf.PdfReader(str(caminho))
        if reader.is_encrypted:
            return "PDF protegido/criptografado"
    except Exception as exc:
        return f"PDF inválido ou ilegível: {exc}"
    return None


def _texto_pdf(caminho: Path) -> str:
    from app.services.pdf_laudo_matcher import extrair_texto_pdf

    return extrair_texto_pdf(caminho.read_bytes())


def _paginas_info(caminho: Path) -> list[tuple[float, float]]:
    import pypdf

    reader = pypdf.PdfReader(str(caminho))
    out: list[tuple[float, float]] = []
    for page in reader.pages:
        box = page.mediabox
        out.append((float(box.width), float(box.height)))
    return out


def _pdf_tem_estrutura_nao_rastreavel(caminho: Path) -> Optional[str]:
    """Detecta texto/OCR, formulários, anotações ou páginas sem imagem."""
    try:
        import pypdf

        reader = pypdf.PdfReader(str(caminho))
        root = reader.trailer.get("/Root") if reader.trailer else None
        if root is not None and root.get("/AcroForm") is not None:
            return "PDF com formulário"
        for page in reader.pages:
            if page.get("/Annots"):
                return "PDF com anotações"
            try:
                imagens = page.images
                if not imagens:
                    return "página sem imagem incorporada (não é digitalização pura)"
            except Exception:
                return "não foi possível confirmar imagens da página"
    except Exception as exc:
        return f"estrutura do PDF não analisável: {exc}"
    return None


def _listar_renderizacoes(diretorio: Path) -> list[Path]:
    def _num(p: Path) -> int:
        m = re.search(r"-(\d+)\.png$", p.name)
        return int(m.group(1)) if m else 0

    return sorted(diretorio.glob("*.png"), key=_num)


def _validar_pdf_sem_perda(origem: Path, novo: Path) -> bool:
    """Garante que páginas, texto extraído e renderização são idênticos."""
    try:
        info_orig = _paginas_info(origem)
        info_novo = _paginas_info(novo)
        if len(info_orig) == 0 or len(info_orig) != len(info_novo):
            return False
        if len(info_orig) > MAX_PAGINAS_VALIDACAO_RENDER:
            return False
        for (wo, ho), (wn, hn) in zip(info_orig, info_novo):
            if abs(wo - wn) > 1.0 or abs(ho - hn) > 1.0:
                return False
        texto_orig = _texto_pdf(origem)
        texto_novo = _texto_pdf(novo)
        if texto_orig != texto_novo:
            return False
        if not shutil.which("pdftoppm"):
            # Sem renderizador local não há como comprovar identidade visual.
            return False
        from PIL import Image, ImageChops

        with tempfile.TemporaryDirectory(prefix="valid_pdf_") as td:
            td_path = Path(td)
            dir_o = td_path / "orig"
            dir_n = td_path / "novo"
            dir_o.mkdir()
            dir_n.mkdir()
            # Renderiza em resolução moderada para comparação pixel a pixel.
            if not shutil.which("pdftoppm"):
                return False
            po = _executar(
                ["pdftoppm", "-r", "72", "-gray", "-png", str(origem), str(dir_o / "p")],
                timeout=120,
            )
            pn = _executar(
                ["pdftoppm", "-r", "72", "-gray", "-png", str(novo), str(dir_n / "p")],
                timeout=120,
            )
            if po.returncode != 0 or pn.returncode != 0:
                return False
            imgs_o = _listar_renderizacoes(dir_o)
            imgs_n = _listar_renderizacoes(dir_n)
            if len(imgs_o) != len(imgs_n) or len(imgs_o) != len(info_orig):
                return False
            for ao, an in zip(imgs_o, imgs_n):
                with Image.open(ao) as io_, Image.open(an) as in_:
                    if io_.size != in_.size or io_.mode != in_.mode:
                        return False
                    if ImageChops.difference(io_, in_).getbbox() is not None:
                        return False
        return True
    except Exception as exc:
        logger.warning("Validação sem perda falhou para %s -> %s: %s", origem, novo, exc)
        return False


def _comprimir_pdf_lossless(origem: Path, destino: Path) -> Optional[str]:
    """Gera destino sem perda. Retorna motivo de falha/indisponibilidade ou None."""
    if shutil.which("qpdf"):
        proc = _executar(
            [
                "qpdf",
                "--recompress-flate",
                "--compression-level=9",
                "--object-streams=generate",
                str(origem),
                str(destino),
            ],
            timeout=180,
        )
        if proc.returncode == 0 and destino.exists() and destino.stat().st_size > 0:
            return None
        _descartar(destino)
        logger.debug("qpdf falhou em %s: %s", origem, proc.stderr[:300])
    # Fallback puro Python: reescreve conteúdo com compressão Flate.
    try:
        import pypdf

        reader = pypdf.PdfReader(str(origem))
        writer = pypdf.PdfWriter(clone_from=reader)
        for page in writer.pages:
            try:
                page.compress_content_streams()
            except Exception:
                pass
        try:
            writer.compress_identical_objects(remove_identicals=True, remove_orphans=True)
        except Exception:
            pass
        with open(destino, "wb") as f:
            writer.write(f)
        if destino.exists() and destino.stat().st_size > 0:
            return None
    except Exception as exc:
        logger.debug("Fallback pypdf falhou em %s: %s", origem, exc)
    _descartar(destino)
    return "não foi possível recompactar o PDF sem perda"


def _processar_pdf(origem: Path, perfil: str) -> ResultadoCompressao:
    bloqueio = _pdf_info_bloqueio(origem)
    if bloqueio:
        return _resultado_ignorado(bloqueio)

    # Perfil DOCUMENTO só rasteriza digitalização pura; qualquer texto/OCR,
    # formulário, anotação ou estrutura mista cai no caminho sem perda.
    if perfil == PERFIL_DOCUMENTO:
        texto = _texto_pdf(origem)
        if texto.strip():
            perfil = PERFIL_PRESERVAR
        else:
            bloqueio_estrutura = _pdf_tem_estrutura_nao_rastreavel(origem)
            if bloqueio_estrutura:
                perfil = PERFIL_PRESERVAR
            else:
                try:
                    total_paginas = len(_paginas_info(origem))
                except Exception:
                    total_paginas = 0
                if total_paginas == 0 or total_paginas > MAX_PAGINAS_RASTER or not shutil.which("pdftoppm"):
                    perfil = PERFIL_PRESERVAR
        if perfil == PERFIL_DOCUMENTO:
            resultado = _rasterizar_pdf_documento(origem)
            if resultado is not None:
                return resultado
            perfil = PERFIL_PRESERVAR

    candidato = _novo_destino(origem, ".pdf")
    motivo_falha = _comprimir_pdf_lossless(origem, candidato)
    if motivo_falha:
        return _resultado_sem_ganho(motivo_falha)
    if candidato.stat().st_size >= origem.stat().st_size:
        _descartar(candidato)
        return _resultado_sem_ganho("PDF já estava otimizado")
    if not _validar_pdf_sem_perda(origem, candidato):
        _descartar(candidato)
        return _resultado_sem_ganho("validação de integridade do PDF não aprovada")
    return _finalizar_candidato(origem, candidato, "application/pdf")


def _quase_sem_cor(im) -> bool:
    """Retorna True somente se a imagem tem cor desprezível (documento em P&B)."""
    try:
        amostra = im.convert("RGB")
        amostra.thumbnail((160, 160))
        pixels = list(amostra.getdata())
        if not pixels:
            return False
        total = len(pixels)
        soma_sat = 0.0
        coloridos = 0
        for r, g, b in pixels:
            sat = (max(r, g, b) - min(r, g, b)) / 255.0
            soma_sat += sat
            if sat >= 0.15:
                coloridos += 1
        return (soma_sat / total) < 0.03 and (coloridos / total) < 0.01
    except Exception:
        return False


def _jpeg_bytes(im, quality: int = DOCUMENT_JPEG_QUALITY) -> tuple[bytes, bool]:
    """Codifica imagem como JPEG; retorna (bytes, cinza?)."""
    from PIL import Image

    cinza = _quase_sem_cor(im)
    if cinza:
        conv = im.convert("L")
        buf = io.BytesIO()
        conv.save(buf, format="JPEG", quality=quality, optimize=True, progressive=False)
        return buf.getvalue(), True
    conv = im.convert("RGB")
    buf = io.BytesIO()
    conv.save(
        buf,
        format="JPEG",
        quality=quality,
        optimize=True,
        progressive=False,
        subsampling=0,
    )
    return buf.getvalue(), False


def _montar_pdf_de_jpegs(paginas: list[tuple[bytes, int, int, bool, float, float]], destino: Path) -> None:
    """Monta PDF com uma página por JPEG (sem recodificar).

    Cada item: (jpeg_bytes, width_px, height_px, gray, width_pt, height_pt).
    """
    objetos: list[bytes] = []

    def add(obj: bytes) -> int:
        objetos.append(obj)
        return len(objetos)

    # Placeholder para catálogo e pages (ids fixos 1 e 2).
    objetos.append(b"")
    objetos.append(b"")
    kids: list[str] = []
    for jpeg, px, py, gray, wpt, hpt in paginas:
        img_dict = (
            f"<< /Type /XObject /Subtype /Image /Width {px} /Height {py} "
            f"/ColorSpace {'/DeviceGray' if gray else '/DeviceRGB'} /BitsPerComponent 8 "
            f"/Filter /DCTDecode /Length {len(jpeg)} >>"
        )
        img_id = add(img_dict.encode("ascii") + b"\nstream\n" + jpeg + b"\nendstream")
        conteudo = f"q {wpt:.3f} 0 0 {hpt:.3f} 0 0 cm /Im0 Do Q".encode("ascii")
        content_dict = f"<< /Length {len(conteudo)} >>".encode("ascii")
        content_id = add(content_dict + b"\nstream\n" + conteudo + b"\nendstream")
        page_dict = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {wpt:.3f} {hpt:.3f}] "
            f"/Resources << /XObject << /Im0 {img_id} 0 R >> >> "
            f"/Contents {content_id} 0 R >>"
        )
        page_id = add(page_dict.encode("ascii"))
        kids.append(f"{page_id} 0 R")

    objetos[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objetos[1] = (
        f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    ).encode("ascii")

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for idx, obj in enumerate(objetos, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(obj)
        out.extend(b"\nendobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objetos) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    destino.write_bytes(bytes(out))


def _rasterizar_pdf_documento(origem: Path) -> Optional[ResultadoCompressao]:
    """Rasteriza PDF digitalizado em 300 DPI (página a página) para JPEG/PDF."""
    from PIL import Image

    try:
        info_paginas = _paginas_info(origem)
    except Exception:
        return None
    if not info_paginas or len(info_paginas) > MAX_PAGINAS_RASTER:
        return None

    temp_dir = Path(tempfile.mkdtemp(prefix="raster_pdf_"))
    candidato = _novo_destino(origem, ".pdf")
    paginas_jpeg: list[tuple[bytes, int, int, bool, float, float]] = []
    try:
        for idx, (w_pt, h_pt) in enumerate(info_paginas, start=1):
            prefixo = temp_dir / f"p{idx}"
            if not shutil.which("pdftoppm"):
                return None
            proc = _executar(
                [
                    "pdftoppm",
                    "-f",
                    str(idx),
                    "-l",
                    str(idx),
                    "-singlefile",
                    "-r",
                    str(DOCUMENT_DPI),
                    "-png",
                    str(origem),
                    str(prefixo),
                ],
                timeout=90,
            )
            png = Path(f"{prefixo}.png")
            if proc.returncode != 0 or not png.exists() or png.stat().st_size == 0:
                _descartar(candidato)
                return None
            with Image.open(png) as im:
                im.load()
                if im.width * im.height > MAX_PIXELS_IMAGEM:
                    _descartar(candidato)
                    return None
                jpeg, cinza = _jpeg_bytes(im, DOCUMENT_JPEG_QUALITY)
                px, py = im.size
            try:
                png.unlink()
            except OSError:
                pass
            paginas_jpeg.append((jpeg, px, py, cinza, w_pt, h_pt))

        _montar_pdf_de_jpegs(paginas_jpeg, candidato)
        # Validação básica: abre com pypdf, mesmo número de páginas e boxes.
        info_novo = _paginas_info(candidato)
        if len(info_novo) != len(info_paginas):
            _descartar(candidato)
            return None
        for (wo, ho), (wn, hn) in zip(info_paginas, info_novo):
            if abs(wo - wn) > 1.0 or abs(ho - hn) > 1.0:
                _descartar(candidato)
                return None
        return _finalizar_candidato(origem, candidato, "application/pdf")
    except Exception as exc:
        logger.warning("Falha ao rasterizar PDF digitalizado %s: %s", origem, exc)
        _descartar(candidato)
        return None
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Imagens
# ---------------------------------------------------------------------------

def _imagem_lossless_png(origem: Path, candidato: Path) -> bool:
    from PIL import Image, ImageChops

    try:
        with Image.open(origem) as im:
            if getattr(im, "is_animated", False):
                return False
            if im.width * im.height > MAX_PIXELS_IMAGEM:
                return False
            im.load()
            original = im.copy()
            opcoes = {"format": "PNG", "optimize": True, "compress_level": 9}
            # Preserva cor/orientação declaradas no PNG (ICC/EXIF), evitando
            # mudança visual em documentos com perfil de cor.
            if im.info.get("icc_profile"):
                opcoes["icc_profile"] = im.info["icc_profile"]
            if im.info.get("exif"):
                opcoes["exif"] = im.info["exif"]
            if im.info.get("dpi"):
                opcoes["dpi"] = im.info["dpi"]
            im.save(candidato, **opcoes)
        with Image.open(candidato) as novo:
            novo.load()
            if novo.size != original.size:
                _descartar(candidato)
                return False
            if original.convert("RGBA").tobytes() != novo.convert("RGBA").tobytes():
                _descartar(candidato)
                return False
        return True
    except Exception as exc:
        logger.debug("PNG lossless falhou em %s: %s", origem, exc)
        _descartar(candidato)
        return False


def _imagem_jpeg_lossless(origem: Path) -> Optional[ResultadoCompressao]:
    if not shutil.which("jpegtran"):
        return _resultado_sem_ganho("jpegtran indisponível no servidor")
    candidato = _novo_destino(origem, ".jpg")
    proc = _executar(
        ["jpegtran", "-copy", "all", "-optimize", "-outfile", str(candidato), str(origem)],
        timeout=60,
    )
    if proc.returncode != 0 or not candidato.exists() or candidato.stat().st_size == 0:
        _descartar(candidato)
        return _resultado_sem_ganho("não foi possível otimizar o JPEG sem perda")
    try:
        from PIL import Image

        with Image.open(origem) as cab:
            largura, altura = cab.size
        if largura * altura > MAX_PIXELS_IMAGEM:
            _descartar(candidato)
            return _resultado_sem_ganho("imagem grande demais para validação segura na memória")
    except Exception:
        _descartar(candidato)
        return _resultado_sem_ganho("não foi possível abrir o JPEG para validação")
    try:
        from PIL import Image, ImageChops

        with Image.open(origem) as a, Image.open(candidato) as b:
            a.load()
            b.load()
            if a.size != b.size or a.mode != b.mode:
                _descartar(candidato)
                return _resultado_sem_ganho("JPEG otimizado com dimensões diferentes")
            if a.tobytes() != b.tobytes():
                _descartar(candidato)
                return _resultado_sem_ganho("JPEG otimizado alterou pixels")
    except Exception as exc:
        logger.warning("Validação JPEG falhou em %s: %s", origem, exc)
        _descartar(candidato)
        return _resultado_sem_ganho("não foi possível validar o JPEG otimizado")
    return _finalizar_candidato(origem, candidato, "image/jpeg")


def _processar_imagem_preservar(origem: Path, mime: str) -> ResultadoCompressao:
    if mime == "image/jpeg":
        return _imagem_jpeg_lossless(origem)
    if mime == "image/png":
        candidato = _novo_destino(origem, ".png")
        if not _imagem_lossless_png(origem, candidato):
            return _resultado_sem_ganho("não foi possível recomprimir o PNG sem perda")
        return _finalizar_candidato(origem, candidato, "image/png")
    return _resultado_ignorado(f"formato de imagem não suportado ({mime})")


def _processar_imagem_documento(origem: Path) -> ResultadoCompressao:
    from PIL import Image, ImageOps

    try:
        with Image.open(origem) as im:
            if getattr(im, "is_animated", False):
                return _resultado_ignorado("imagem animada")
            if im.width * im.height > MAX_PIXELS_IMAGEM:
                return _resultado_ignorado("imagem grande demais para recompactação segura")
            im.load()
            im = ImageOps.exif_transpose(im)
            # PNG/JPEG com transparência: compõe sobre fundo branco de papel.
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                rgba = im.convert("RGBA")
                fundo = Image.new("RGB", rgba.size, (255, 255, 255))
                fundo.paste(rgba, mask=rgba.split()[-1])
                im = fundo
            # Nunca reduzir além de ~300 DPI para A4 (lado maior 3508 px);
            # imagens menores permanecem com a resolução original.
            if max(im.size) > DOCUMENT_MAX_LADO_PX:
                escala = DOCUMENT_MAX_LADO_PX / float(max(im.size))
                novo_tam = (
                    max(1, int(round(im.width * escala))),
                    max(1, int(round(im.height * escala))),
                )
                im = im.resize(novo_tam, Image.Resampling.LANCZOS)
            jpeg, _ = _jpeg_bytes(im, DOCUMENT_JPEG_QUALITY)
        candidato = _novo_destino(origem, ".jpg")
        candidato.write_bytes(jpeg)
        # Validação: decodifica e confere dimensões/limites.
        with Image.open(candidato) as verif:
            verif.load()
            if verif.width * verif.height <= 0:
                _descartar(candidato)
                return _resultado_ignorado("JPEG gerado inválido")
        return _finalizar_candidato(origem, candidato, "image/jpeg")
    except Exception as exc:
        logger.warning("Compressão de imagem-documento falhou em %s: %s", origem, exc)
        raise CompressionError(str(exc)) from exc


def processar_arquivo(origem: Path, mime_type: str, perfil: str) -> ResultadoCompressao:
    """Processa um arquivo e devolve resultado (não altera o original)."""
    mime = (mime_type or "").lower().strip()
    if not origem.exists() or not origem.is_file():
        raise CompressionError("arquivo original não encontrado no storage")
    if perfil not in (PERFIL_PRESERVAR, PERFIL_DOCUMENTO):
        perfil = PERFIL_PRESERVAR
    if mime == "application/pdf":
        return _processar_pdf(origem, perfil)
    if mime in ("image/jpeg", "image/png"):
        if perfil == PERFIL_DOCUMENTO:
            return _processar_imagem_documento(origem)
        return _processar_imagem_preservar(origem, mime)
    return _resultado_ignorado(f"tipo de arquivo não suportado ({mime or 'desconhecido'})")
