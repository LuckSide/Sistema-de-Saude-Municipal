"""Classificação automática e conservadora de documentos para compressão.

Regra de ouro: na dúvida (ou em qualquer erro), o perfil é ``PRESERVAR``.
Somente digitalizações de papel nítidas (fundo claro predominante, baixa
saturação e tinta escura) são classificadas como ``DOCUMENTO`` — perfil que
admite compactação com perda controlada. Exames de imagem, PDFs com camada de
texto/OCR, assinaturas, formulários e arquivos não reconhecidos ficam sempre
em ``PRESERVAR`` (operações estritamente sem perda).
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

logger = logging.getLogger("document_classifier")

CLASSIFICADOR_VERSAO = "1"
PERFIL_PRESERVAR = "PRESERVAR"
PERFIL_DOCUMENTO = "DOCUMENTO"

# Limites de segurança para análise (não afetam o arquivo armazenado).
_MAX_PIXELS_ANALISE = 40_000_000
_LADO_AMOSTRA = 256


@dataclass(frozen=True)
class ResultadoClassificacao:
    perfil: str
    confianca: float
    motivo: str
    versao: str = CLASSIFICADOR_VERSAO

    @property
    def documento(self) -> bool:
        return self.perfil == PERFIL_DOCUMENTO


def _resultado_preservar(motivo: str, confianca: float = 0.0) -> ResultadoClassificacao:
    return ResultadoClassificacao(PERFIL_PRESERVAR, round(float(confianca), 3), motivo)


def _carregar_amostra(caminho: Path):
    """Abre a imagem com Pillow e devolve uma amostra RGB reduzida."""
    from PIL import Image

    with Image.open(caminho) as im:
        largura, altura = im.size
        if largura <= 0 or altura <= 0 or largura * altura > _MAX_PIXELS_ANALISE:
            raise ValueError("dimensões acima do limite seguro de análise")
        # JPEG: decodifica já em escala reduzida (muito mais rápido em exames grandes).
        try:
            im.draft("RGB", (_LADO_AMOSTRA * 2, _LADO_AMOSTRA * 2))
        except Exception:
            pass
        rgb = im.convert("RGB")
        rgb.thumbnail((_LADO_AMOSTRA, _LADO_AMOSTRA))
        return rgb.copy()


def _estatisticas_amostra(im) -> dict[str, float]:
    """Estatísticas simples de luminância/saturação de uma amostra RGB."""
    pixels = list(im.getdata())
    total = len(pixels) or 1
    brilhos: list[int] = []
    saturacoes: list[float] = []
    brancos = escuros = coloridos = 0
    for r, g, b in pixels:
        maxc = max(r, g, b)
        minc = min(r, g, b)
        lum = (0.299 * r + 0.587 * g + 0.114 * b)
        brilhos.append(lum)
        sat = (maxc - minc) / 255.0
        saturacoes.append(sat)
        if lum >= 225:
            brancos += 1
        elif lum >= 200:
            brancos += 0.5  # fundo de papel levemente acinzentado
        if lum <= 80:
            escuros += 1
        if sat >= 0.18:
            coloridos += 1
    mean_lum = sum(brilhos) / total
    mean_sat = sum(saturacoes) / total
    bright_frac = sum(1 for b in brilhos if b >= 200) / total
    white_frac = brancos / total
    dark_frac = escuros / total
    colorful_frac = coloridos / total
    mid_frac = sum(1 for b in brilhos if 90 < b < 195) / total
    ink_frac = 1.0 - bright_frac
    # Mede "bimodalidade" típica de papel: muito claro + algum traço escuro.
    contraste_papel = white_frac + dark_frac
    return {
        "mean_lum": mean_lum,
        "mean_sat": mean_sat,
        "bright_frac": bright_frac,
        "white_frac": white_frac,
        "dark_frac": dark_frac,
        "ink_frac": ink_frac,
        "colorful_frac": colorful_frac,
        "mid_frac": mid_frac,
        "contraste_papel": contraste_papel,
    }


def _avaliar_amostra(im) -> tuple[bool, float, str]:
    """Decide se uma imagem se parece com digitalização de folha de papel."""
    st = _estatisticas_amostra(im)
    if st["bright_frac"] < 0.45:
        return False, 0.0, f"fundo claro insuficiente ({st['bright_frac']:.2f})"
    if st["white_frac"] < 0.28:
        return False, 0.0, f"pouco branco de papel ({st['white_frac']:.2f})"
    if st["mean_sat"] > 0.15 or st["colorful_frac"] > 0.10:
        return False, 0.0, f"cores demais para digitalização ({st['colorful_frac']:.2f})"
    if st["ink_frac"] < 0.002:
        return False, 0.0, "sem tinta/traço escuro"
    if st["ink_frac"] > 0.60:
        return False, 0.0, f"área escura excessiva ({st['ink_frac']:.2f})"
    if st["dark_frac"] > 0.45:
        return False, 0.0, f"tinta escura excessiva ({st['dark_frac']:.2f})"
    if st["contraste_papel"] < 0.55:
        return False, 0.0, "histograma não compatível com papel"
    # Quanto mais branco e mais contraste tinta/papel, maior a confiança.
    score = (
        0.45
        + min(0.25, (st["white_frac"] - 0.28) * 0.8)
        + min(0.20, (st["contraste_papel"] - 0.55) * 0.7)
        + min(0.10, max(0.0, 0.15 - st["mean_sat"]) * 0.8)
    )
    score = max(0.0, min(0.99, score))
    if score < 0.72:
        return False, score, "confiança insuficiente para documento digitalizado"
    motivo = (
        f"digitalização de papel (branco={st['white_frac']:.2f}, "
        f"tinta={st['dark_frac']:.2f}, cor={st['colorful_frac']:.2f})"
    )
    return True, score, motivo


def _classificar_imagem(caminho: Path) -> ResultadoClassificacao:
    try:
        amostra = _carregar_amostra(caminho)
        eh_doc, score, motivo = _avaliar_amostra(amostra)
    except Exception as exc:
        logger.debug("Classificação de imagem falhou para %s: %s", caminho, exc)
        return _resultado_preservar(f"não foi possível analisar imagem: {exc}")
    if eh_doc:
        return ResultadoClassificacao(PERFIL_DOCUMENTO, score, motivo)
    return _resultado_preservar(f"imagem com detalhes contínuos/cores: {motivo}")


def _extrair_texto_amostra_pdf(caminho: Path, limite_paginas: int = 3) -> str:
    """Extrai texto das primeiras páginas (pdftotext com fallback pypdf)."""
    if shutil.which("pdftotext"):
        try:
            proc = subprocess.run(
                [
                    "pdftotext",
                    "-layout",
                    "-enc",
                    "UTF-8",
                    "-f",
                    "1",
                    "-l",
                    str(limite_paginas),
                    str(caminho),
                    "-",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=20,
                check=False,
            )
            if proc.returncode == 0:
                return proc.stdout.decode("utf-8", errors="replace")
        except Exception as exc:
            logger.debug("pdftotext falhou em %s: %s", caminho, exc)
    try:
        import pypdf

        reader = pypdf.PdfReader(str(caminho))
        partes = []
        for page in list(reader.pages)[:limite_paginas]:
            partes.append(page.extract_text() or "")
        return "\n".join(partes)
    except Exception:
        return ""


def _pdf_protegido_ou_assinado(caminho: Path) -> Optional[str]:
    try:
        import pypdf

        reader = pypdf.PdfReader(str(caminho))
        if reader.is_encrypted:
            return "PDF protegido/criptografado"
    except Exception:
        return "PDF inválido ou ilegível"
    try:
        bruto = caminho.read_bytes()
        if b"/ByteRange" in bruto and (b"/Sig" in bruto or b"/adbe.pkcs7" in bruto):
            return "PDF com assinatura digital"
    except Exception:
        return "não foi possível ler o PDF"
    return None


def _classificar_pdf(caminho: Path) -> ResultadoClassificacao:
    motivo_bloqueio = _pdf_protegido_ou_assinado(caminho)
    if motivo_bloqueio:
        return _resultado_preservar(motivo_bloqueio)

    texto = _extrair_texto_amostra_pdf(caminho)
    if len("".join(texto.split())) >= 20:
        return _resultado_preservar("PDF com camada de texto/vetorial (não é digitalização pura)")

    try:
        import pypdf

        reader = pypdf.PdfReader(str(caminho))
        total_paginas = len(reader.pages)
    except Exception as exc:
        return _resultado_preservar(f"não foi possível abrir o PDF: {exc}")
    if total_paginas <= 0:
        return _resultado_preservar("PDF sem páginas")

    if not shutil.which("pdftoppm"):
        return _resultado_preservar("utilitário de renderização indisponível")

    # Amostra: primeira, do meio e última páginas (até 3).
    paginas = sorted({1, max(1, (total_paginas + 1) // 2), total_paginas})
    tmpdir = Path(tempfile.mkdtemp(prefix="classif_pdf_"))
    try:
        resultados: list[tuple[bool, float, str]] = []
        for num in paginas:
            prefixo = tmpdir / f"p{num}"
            try:
                proc = subprocess.run(
                    [
                        "pdftoppm",
                        "-f",
                        str(num),
                        "-l",
                        str(num),
                        "-singlefile",
                        "-r",
                        "100",
                        "-gray",
                        "-png",
                        str(caminho),
                        str(prefixo),
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=45,
                    check=False,
                )
            except Exception as exc:
                return _resultado_preservar(f"falha ao renderizar amostra do PDF: {exc}")
            arq = Path(f"{prefixo}.png")
            if proc.returncode != 0 or not arq.exists():
                return _resultado_preservar("falha ao renderizar amostra do PDF")
            try:
                amostra = _carregar_amostra(arq)
                resultados.append(_avaliar_amostra(amostra))
            except Exception as exc:
                return _resultado_preservar(f"amostra de PDF inválida: {exc}")
        if not resultados or not all(r[0] for r in resultados):
            pior = min(resultados, key=lambda r: (r[0], r[1])) if resultados else (False, 0.0, "sem amostra")
            return _resultado_preservar(f"PDF não parece digitalização de papel: {pior[2]}")
        confianca = min(r[1] for r in resultados)
        motivo = f"PDF digitalizado (amostras={len(resultados)} páginas; {resultados[0][2]})"
        return ResultadoClassificacao(PERFIL_DOCUMENTO, confianca, motivo)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def classificar_documento(caminho: str | Path, mime_type: str = "") -> ResultadoClassificacao:
    """Classifica o arquivo pelo conteúdo. Nunca lança: erro => PRESERVAR."""
    path = Path(caminho)
    mime = (mime_type or "").lower().strip()
    try:
        if not path.exists() or not path.is_file():
            return _resultado_preservar("arquivo não encontrado para classificação")
        if mime == "application/pdf" or path.suffix.lower() == ".pdf":
            return _classificar_pdf(path)
        if mime in ("image/jpeg", "image/png") or path.suffix.lower() in (".jpg", ".jpeg", ".png"):
            return _classificar_imagem(path)
        return _resultado_preservar(f"tipo não suportado pela classificação ({mime or path.suffix})")
    except Exception as exc:  # pragma: no cover - proteção extrema
        logger.warning("Erro inesperado na classificação de %s: %s", path, exc)
        return _resultado_preservar("erro inesperado na classificação")
