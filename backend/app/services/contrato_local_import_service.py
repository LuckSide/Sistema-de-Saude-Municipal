"""Importação em lote do Valor Contrato Local (`valor_combinado`) a partir de contratos/tabelas.

Suporta arquivos:
- `.doc` (Word 97-2003 binário OLE2 nativo via parser CFBF/PieceTable em Python puro,
  além de fallback automático para `.docx`/RTF/HTML renomeados como `.doc`)
- `.docx` (Word moderno OOXML)
- `.xlsx` (Planilha Excel)
- `.csv` / `.txt` (Separado por `;`, `,` ou tabulação)
- `.pdf` (PDF com camada de texto selecionável)

Regra de Ouro (Risco Zero):
- NUNCA altera os valores oficiais SIGTAP (`valor_sa`, `valor_sp`, `valor_sh`), códigos ou descrições.
- Atualiza exclusivamente o campo `valor_combinado` ("Valor Contrato Local") em `SigtapProcedimento`
  e sincroniza `SystemSettings.valores_combinados_sigtap_json`, dentro de transação atômica
  protegida por `pg_advisory_xact_lock`.
- A prévia expõe `itens_revisao` (somente itens acionáveis) e mantém `itens` com o arquivo
  inteiro para auditoria; comparações monetárias são feitas em centavos (`Decimal`).
"""

from __future__ import annotations

import csv
import io
import json
import re
import struct
import unicodedata
import zipfile
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from difflib import SequenceMatcher
from html import unescape
from typing import Any

from sqlalchemy import or_, text
from sqlmodel import Session, select

from app.models.lab_exames import SigtapProcedimento
from app.models.settings import SystemSettings

MAX_CONTRATO_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB
LOCK_CONTRATO_LOCAL_IMPORT = 847292311


def _centavos(valor: Any) -> int:
    """Converte um valor monetário em centavos inteiros, sem erros de ponto flutuante.

    Todas as comparações monetárias deste serviço devem passar por aqui
    (`Decimal` -> centavos) para que R$ 1,85 e R$ 1,8500000001 sejam iguais.
    """
    try:
        dec = Decimal(str(valor if valor is not None else 0)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    except (InvalidOperation, ValueError, TypeError):
        return 0
    return int(dec * 100)


def _reais(valor: Any) -> float:
    """Normaliza um valor monetário para 2 casas decimais (representação de banco)."""
    return float(Decimal(_centavos(valor)) / Decimal(100))


_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_RE_VALOR_BRL = re.compile(r"(?:R\$\s*)?(\d{1,3}(?:\.\d{3})*,\d{2}|\d+[,\.]\d{2})$", re.IGNORECASE)
_RE_VALOR_TOKEN = re.compile(r"^(?:R\$\s*)?(\d{1,3}(?:\.\d{3})*,\d{2}|\d+[,\.]\d{2})$", re.IGNORECASE)
_RE_VALOR_LINHA_PDF = re.compile(
    r"^\s*(?:(?P<item>\d{1,4})\s+)?(?P<desc>.+?)\s+(?:R\$\s*)?(?P<val>\d{1,3}(?:\.\d{3})*,\d{2})\s*$"
)
_RE_COD_SIGTAP = re.compile(r"\b(\d{10})\b")

# Correções ortográficas e sinônimos clínicos comuns em termos de referência e tabelas locais
_SUBSTITUICOES_FRASES: tuple[tuple[str, str], ...] = (
    ("FERRATINA", "FERRITINA"),
    ("FOFATASE", "FOSFATASE"),
    ("GRUTAMICO", "GLUTAMICO"),
    ("GRUTAMIL", "GLUTAMIL"),
    ("GLICOPROEINAS", "GLICOPROTEINAS"),
    ("PEPITIDEO", "PEPTIDEO"),
    ("GONODOTROFICO", "GONADOTROFINA"),
    ("GONADOTROFICO", "GONADOTROFINA"),
    ("CARIONICO", "CORIONICA"),
    ("CORIONICO", "CORIONICA"),
    ("MOELCULAR", "MOLECULAR"),
    ("CRIPITOCOCCO", "CRIPTOCOCCO"),
    ("CLEARENCE", "CLEARANCE"),
    ("PROVIRAL", "PRO VIRAL"),
    ("DEIDROGENASE", "DESIDROGENASE"),
    ("HEMATROCRITO", "HEMATOCRITO"),
    ("HEMOSSEDIMENTACAO", "HEMOSSEDIMENTACAO"),
    ("HEMOSSIMENTACAO", "HEMOSSEDIMENTACAO"),
    ("TIROEOESTIMULANTE", "TIREOESTIMULANTE"),
    ("TIREOEOESTIMULANTE", "TIREOESTIMULANTE"),
    ("ESPECIFCO", "ESPECIFICO"),
    ("ANTICARDIOLIPINA", "ANTICARDIOLIPINA"),
    ("ANTICPARDIOLIPINA", "ANTICARDIOLIPINA"),
    ("CARCINOEMBRIONICO", "CARCINOEMBRIONARIO"),
    ("TIPATIVADA", "ATIVADA"),
    ("AVIDEZ DE IGG ARA", "AVIDEZ DE IGG PARA"),
    ("CONTA O VIRUS", "CONTRA O VIRUS"),
    ("VIRUSDA", "VIRUS DA"),
    ("BACTERIAS ANAEROBIAS", "BACTERIAS ANAEROBICAS"),
    ("PARACOCCIDIOIDES", "PARACOCCIDIOIDOMICOSE"),
    ("CULTURA PARA BAR", "CULTURA PARA BAAR"),
    ("ANTI HTLV", "ANTI HTLV"),
    ("ANTI HIV", "ANTI HIV"),
    ("COLESTEROL HDL", "COLESTEROL HDL"),
    ("COLESTEROL LDL", "COLESTEROL LDL"),
    ("POS PRANDIAL", "POS PRANDIAL"),
    ("URINA TIPO I", "ANALISE DE CARACTERES FISICOS ELEMENTOS E SEDIMENTO DA URINA"),
    ("URINA ROTINA", "ANALISE DE CARACTERES FISICOS ELEMENTOS E SEDIMENTO DA URINA"),
    ("ROTINA DE URINA", "ANALISE DE CARACTERES FISICOS ELEMENTOS E SEDIMENTO DA URINA"),
    ("ACIDO FOLICO", "FOLATO"),
    ("FOLATO ACIDO FOLICO", "FOLATO"),
    ("VITAMINA B9", "FOLATO"),
    ("HEMOGLOBINA GLICADA A1 TOTAL", "HEMOGLOBINA GLICOSILADA"),
    ("HEMOGLOBINA GLICADA", "HEMOGLOBINA GLICOSILADA"),
    ("HBA1C", "HEMOGLOBINA GLICOSILADA"),
    ("BETA HCG", "GONADOTROFINA CORIONICA HUMANA HCG"),
    ("HCG BETA", "GONADOTROFINA CORIONICA HUMANA HCG"),
    ("TGO AST", "TRANSAMINASE GLUTAMICO OXALACETICA TGO"),
    ("TGP ALT", "TRANSAMINASE GLUTAMICO PIRUVICA TGP"),
    ("GAMA GT", "GAMA GLUTAMIL TRANSFERASE"),
    ("GAMA GLUTAMIL TRANSFERASE GGT", "GAMA GLUTAMIL TRANSFERASE"),
    ("CALCIO IONICO", "CALCIO IONIZAVEL"),
    ("CALCIO IONIZADO", "CALCIO IONIZAVEL"),
    ("VDRL", "TESTE NAO TREPONEMICO PARA DETECCAO DE SIFILIS"),
    ("FAN", "ANTICORPOS ANTINUCLEO"),
    ("ASLO", "ANTIESTREPTOLISINA O ASLO"),
    ("ASO", "ANTIESTREPTOLISINA O ASLO"),
    ("TRAB", "ANTICORPO ANTI RECEPTOR DE TSH"),
)

_STOPWORDS_CLINICAS = {
    "DOSAGEM",
    "DETERMINACAO",
    "PESQUISA",
    "TESTE",
    "EXAME",
    "CONTAGEM",
    "ANALISE",
    "PROVA",
    "IDENTIFICACAO",
    "DE",
    "DA",
    "DO",
    "DOS",
    "DAS",
    "E",
    "OU",
    "EM",
    "NO",
    "NA",
    "NOS",
    "NAS",
    "PARA",
    "P",
    "POR",
    "COM",
    "C",
    "CONTRA",
    "CADA",
    "TIPO",
    "NO",
    "SORO",
    "O",
    "A",
    "OS",
    "AS",
    "SOROLOGICA",
    "SOROLOGICO",
    "REACAO",
    "VIRUS",
    "DIAGNOSTICO",
    "DETECCAO",
}

# Palavras genéricas de classe que sozinhas não identificam um exame específico
_TOKENS_GENERICOS_CLASSE = {
    "ANTICORPO",
    "ANTI",
    "ANTIGENO",
    "FATOR",
    "PROTEINA",
    "HORMONIO",
    "TEMPO",
    "SANGUE",
    "FEZES",
    "URINA",
    "LIQUOR",
    "QUANTITATIVA",
    "QUANTITATIVO",
    "QUALITATIVA",
    "QUALITATIVO",
    "HUMANA",
    "HUMANO",
}

_TOKENS_EQUIVALENTES: dict[str, str] = {
    "TRYPANOSOMA": "TRIPANOSSOMA",
    "CRUZI": "CRUZI",
    "LACTACAO": "LACTATO",
    "LATICA": "LATICA",
    "TIREOESTIMULANTE": "TSH",
    "TGP": "TGP",
    "TGO": "TGO",
    "EPSTEIN": "EPSTEIN",
    "BARR": "BARR",
    "IGG": "IGG",
    "IGM": "IGM",
    "IGA": "IGA",
    "IGE": "IGE",
    "ANTICORPOS": "ANTICORPO",
    "PLAQUETAS": "PLAQUETA",
    "RETICULOCITOS": "RETICULOCITO",
    "LEUCOCITOS": "LEUCOCITO",
    "HEMACIAS": "HEMACIA",
    "OVOS": "OVO",
    "CISTOS": "CISTO",
    "LARVAS": "LARVA",
    "PARASITAS": "PARASITA",
    "PROTEINAS": "PROTEINA",
    "GLICOPROTEINAS": "GLICOPROTEINA",
    "TRIGLICERIDEOS": "TRIGLICERIDES",
    "TRIGLICERIDIOS": "TRIGLICERIDES",
    "FOSFOLIPIDIOS": "FOSFOLIPIDES",
    "BARBITURICOS": "BARBITURATO",
    "BARBITURATOS": "BARBITURATO",
    "CHLAMYDIA": "CLAMIDIA",
    "ANTICLAMIDIA": "CLAMIDIA",
    "MICOBACTERIAS": "MICOBACTERIA",
    "ESTREPTOCOCCUS": "STREPTOCOCCUS",
    "ESTREPTOCOCO": "STREPTOCOCCUS",
    "OXALACETICA": "OXALACETICA",
    "PIRUVICA": "PIRUVICA",
    "GAMA": "GAMA",
    "SIFILIS": "SIFILIS",
    "TOXOPLASMOSE": "TOXOPLASMA",
    "ANTITOXOPLASMA": "TOXOPLASMA",
    "LEISHMANIOSE": "LEISHMANIA",
    "ANTILEISHMANIAS": "LEISHMANIA",
    "CITOMEGALOVIRUS": "CITOMEGALOVIRUS",
    "ANTICITOMEGALOVIRUS": "CITOMEGALOVIRUS",
    "RUBÉOLA": "RUBEOLA",
    "RUBÉOLA": "RUBEOLA",
    "ESQUISTOSSOMOSE": "SCHISTOSOMAS",
    "SCHISTOSOMAS": "SCHISTOSOMAS",
    "ANTISCHISTOSOMAS": "SCHISTOSOMAS",
}


class ContratoLocalArquivoError(ValueError):
    """Erro controlado de formato ou leitura de arquivo contratual."""


@dataclass
class _LinhaExtraida:
    secao: str
    item_numero: str
    codigo_sigtap: str
    nome_arquivo: str
    valor_contrato: float


def _strip_accents(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", s or "")
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _normalizar_espacos(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("\xa0", " ")).strip()


def _parsear_valor_brl(texto: Any) -> float | None:
    if texto is None:
        return None
    if isinstance(texto, (int, float)):
        v = float(texto)
        return round(v, 2) if v > 0 else None
    raw = _normalizar_espacos(str(texto))
    if not raw:
        return None
    m = _RE_VALOR_TOKEN.match(raw)
    if not m:
        return None
    num_s = m.group(1)
    if "," in num_s:
        num_s = num_s.replace(".", "").replace(",", ".")
    try:
        v = round(float(num_s), 2)
    except ValueError:
        return None
    return v if v > 0 else None


def _detectar_secao(texto: str, secao_atual: str) -> str | None:
    up = _strip_accents(_normalizar_espacos(texto)).upper()
    if up in {"EXAMES PPI", "EXAME PPI", "TABELA PPI", "PPI"}:
        return "EXAMES PPI"
    if up in {"EXAMES LABORATORIAIS", "EXAMES DE LABORATORIO", "TABELA SUS", "EXAMES SUS"}:
        return "EXAMES LABORATORIAIS"
    if "EXAMES PPI" in up and len(up) <= 40:
        return "EXAMES PPI"
    if "EXAMES LABORATORIAIS" in up and len(up) <= 45:
        return "EXAMES LABORATORIAIS"
    return None


def _eh_cabecalho_tabela(texto: str) -> bool:
    up = _strip_accents(_normalizar_espacos(texto)).upper()
    return up in {"ITEM", "EXAME", "EXAMES", "VALOR", "VALOR LABORATORIO", "PROCEDIMENTO", "DESCRICAO"}


# ==============================================================================
# PARSER OLE2 (.DOC) EM PYTHON PURO + FALLBACK DOCX/RTF/HTML
# ==============================================================================


def _extrair_texto_doc_ole2(raw: bytes) -> str:
    """Extrai o fluxo textual Unicode/CP1252 de um `.doc` (Word 97-2003 OLE2)."""
    if len(raw) < 512 or raw[:8] != _OLE2_MAGIC:
        raise ContratoLocalArquivoError("Assinatura OLE2 inválida para arquivo .doc.")

    sector_shift = struct.unpack_from("<H", raw, 30)[0]
    mini_sector_shift = struct.unpack_from("<H", raw, 32)[0]
    if sector_shift < 7 or sector_shift > 16:
        raise ContratoLocalArquivoError("Tamanho de setor OLE2 inválido no arquivo .doc.")

    sec_size = 1 << sector_shift
    mini_sec_size = 1 << mini_sector_shift
    first_dir_sec = struct.unpack_from("<I", raw, 48)[0]
    mini_cutoff = struct.unpack_from("<I", raw, 56)[0]
    first_minifat_sec = struct.unpack_from("<I", raw, 60)[0]
    num_minifat = struct.unpack_from("<I", raw, 64)[0]
    first_difat_sec = struct.unpack_from("<I", raw, 68)[0]
    num_difat = struct.unpack_from("<I", raw, 72)[0]

    def _sec_off(s: int) -> int:
        return (s + 1) * sec_size

    # Monta DIFAT completa (109 entradas do header + setores encadeados se houver)
    difat: list[int] = [s for s in struct.unpack_from("<109I", raw, 76) if s < 0xFFFFFFFC]
    cur_difat = first_difat_sec
    vistos_difat: set[int] = set()
    for _ in range(num_difat):
        if cur_difat >= 0xFFFFFFFA or cur_difat in vistos_difat:
            break
        vistos_difat.add(cur_difat)
        off_d = _sec_off(cur_difat)
        if off_d + sec_size > len(raw):
            break
        entries_per_sec = sec_size // 4
        vals = struct.unpack_from(f"<{entries_per_sec}I", raw, off_d)
        for s in vals[:-1]:
            if s < 0xFFFFFFFC:
                difat.append(s)
        cur_difat = vals[-1]

    fat: list[int] = []
    entries_per_sec = sec_size // 4
    for s in difat:
        off_f = _sec_off(s)
        if off_f + sec_size <= len(raw):
            fat.extend(struct.unpack_from(f"<{entries_per_sec}I", raw, off_f))

    def _read_fat_chain(start_sec: int, max_bytes: int | None = None) -> bytes:
        out = bytearray()
        s = start_sec
        seen: set[int] = set()
        while s < 0xFFFFFFFA and s not in seen:
            seen.add(s)
            off_s = _sec_off(s)
            if off_s >= len(raw):
                break
            out.extend(raw[off_s : off_s + sec_size])
            if max_bytes is not None and len(out) >= max_bytes:
                break
            s = fat[s] if s < len(fat) else 0xFFFFFFFE
        return bytes(out[:max_bytes] if max_bytes is not None else out)

    dir_bytes = _read_fat_chain(first_dir_sec)
    entries: dict[str, tuple[int, int, int]] = {}
    root_entry: tuple[int, int, int] | None = None
    for i in range(0, len(dir_bytes), 128):
        e = dir_bytes[i : i + 128]
        if len(e) < 128:
            break
        nlen = struct.unpack_from("<H", e, 64)[0]
        etype = e[66]
        if etype == 0:
            continue
        name = e[: max(0, min(64, nlen - 2))].decode("utf-16-le", errors="ignore")
        start_sec, size = struct.unpack_from("<II", e, 116)
        if etype == 5 and root_entry is None:
            root_entry = (etype, start_sec, size)
        entries[name] = (etype, start_sec, size)

    if "WordDocument" not in entries:
        raise ContratoLocalArquivoError("O arquivo .doc não possui o fluxo WordDocument.")

    minifat: list[int] = []
    ministream = b""
    if num_minifat > 0 and first_minifat_sec < 0xFFFFFFFA and root_entry is not None:
        mf_bytes = _read_fat_chain(first_minifat_sec)
        minifat = list(struct.unpack_from(f"<{len(mf_bytes) // 4}I", mf_bytes, 0))
        ministream = _read_fat_chain(root_entry[1], root_entry[2])

    def _read_stream(name: str) -> bytes:
        _et, start_sec, size = entries[name]
        if size == 0:
            return b""
        if size < mini_cutoff and ministream and minifat:
            out = bytearray()
            ms = start_sec
            seen: set[int] = set()
            while ms < 0xFFFFFFFA and ms not in seen:
                seen.add(ms)
                off_m = ms * mini_sec_size
                out.extend(ministream[off_m : off_m + mini_sec_size])
                if len(out) >= size:
                    break
                ms = minifat[ms] if ms < len(minifat) else 0xFFFFFFFE
            return bytes(out[:size])
        return _read_fat_chain(start_sec, size)

    word_doc = _read_stream("WordDocument")
    if len(word_doc) < 64:
        raise ContratoLocalArquivoError("Fluxo WordDocument corrompido ou truncado.")

    flags = struct.unpack_from("<H", word_doc, 10)[0]
    if flags & 0x0100:
        raise ContratoLocalArquivoError(
            "O arquivo .doc está criptografado/protegido por senha e não pode ser lido."
        )

    table_name = "1Table" if (flags & 0x0200) else "0Table"
    if table_name not in entries:
        raise ContratoLocalArquivoError(f"O arquivo .doc não possui o fluxo '{table_name}'.")
    tbl = _read_stream(table_name)

    # Lê estrutura variável FIB: FibBase(32) -> csw -> FibRgW -> cslw -> FibRgLw -> cfclcb -> FibRgFcLcb
    csw = struct.unpack_from("<H", word_doc, 32)[0]
    off = 34 + csw * 2
    cslw = struct.unpack_from("<H", word_doc, off)[0]
    ccp_text = struct.unpack_from("<I", word_doc, off + 2 + 3 * 4)[0]
    off_fclcb = off + 2 + cslw * 4
    cfclcb = struct.unpack_from("<H", word_doc, off_fclcb)[0]
    if cfclcb <= 33 or off_fclcb + 2 + 34 * 8 > len(word_doc):
        raise ContratoLocalArquivoError("Estrutura FIB/PieceTable não suportada neste .doc.")

    fc_clx, lcb_clx = struct.unpack_from("<II", word_doc, off_fclcb + 2 + 33 * 8)
    if lcb_clx <= 0 or fc_clx + lcb_clx > len(tbl):
        raise ContratoLocalArquivoError("Tabela de texto (PieceTable) ausente ou truncada no .doc.")

    clx = tbl[fc_clx : fc_clx + lcb_clx]
    p = 0
    while p < len(clx) and clx[p] == 1:
        if p + 3 > len(clx):
            break
        cb = struct.unpack_from("<H", clx, p + 1)[0]
        p += 3 + cb

    if p + 5 > len(clx) or clx[p] != 2:
        raise ContratoLocalArquivoError("Bloco Pcdt inválido na PieceTable do arquivo .doc.")

    lcb_pcd = struct.unpack_from("<I", clx, p + 1)[0]
    pcd_data = clx[p + 5 : p + 5 + lcb_pcd]
    n_pieces = (lcb_pcd - 4) // 12
    if n_pieces <= 0:
        raise ContratoLocalArquivoError("Nenhum bloco de texto encontrado no arquivo .doc.")

    cps = struct.unpack_from(f"<{n_pieces + 1}I", pcd_data, 0)
    parts: list[str] = []
    for i in range(n_pieces):
        cp0, cp1 = cps[i], cps[i + 1]
        n_chars = cp1 - cp0
        if n_chars <= 0:
            continue
        pcd_off = (n_pieces + 1) * 4 + i * 8
        fc_raw = struct.unpack_from("<I", pcd_data, pcd_off + 2)[0]
        is_compressed = bool(fc_raw & 0x40000000)
        fc = fc_raw & 0x3FFFFFFF
        if is_compressed:
            byte_off = fc // 2
            parts.append(word_doc[byte_off : byte_off + n_chars].decode("cp1252", errors="replace"))
        else:
            parts.append(word_doc[fc : fc + n_chars * 2].decode("utf-16-le", errors="replace"))

    return "".join(parts)[:ccp_text]


def _extrair_itens_de_tokens_word(tokens: list[str]) -> list[_LinhaExtraida]:
    """Extrai (secao, item, codigo_sigtap, nome, valor) de sequência de células `\x07` do Word."""
    itens: list[_LinhaExtraida] = []
    secao = "GERAL"
    i = 0
    n = len(tokens)
    while i < n:
        tok = _normalizar_espacos(tokens[i].replace("\r", " ").replace("\n", " "))
        if not tok:
            i += 1
            continue
        sec_nova = _detectar_secao(tok, secao)
        if sec_nova:
            secao = sec_nova
            i += 1
            continue
        if _eh_cabecalho_tabela(tok):
            i += 1
            continue

        # Caso padrão de tabela com número do item na 1ª coluna: `01`, `146`, etc.
        if re.fullmatch(r"\d{1,4}", tok):
            item_num = tok
            nome_partes: list[str] = []
            cod_sigtap = ""
            valor: float | None = None
            consumiu_ate = i
            for j in range(i + 1, min(i + 7, n)):
                tj = _normalizar_espacos(tokens[j].replace("\r", " ").replace("\n", " "))
                if not tj:
                    continue
                if _detectar_secao(tj, secao):
                    break
                if _eh_cabecalho_tabela(tj):
                    continue
                val_cand = _parsear_valor_brl(tj)
                if val_cand is not None:
                    valor = val_cand
                    consumiu_ate = j
                    break
                if re.fullmatch(r"\d{1,4}", tj) and nome_partes:
                    break
                if re.fullmatch(r"\d{10}", tj) and not cod_sigtap:
                    cod_sigtap = tj
                else:
                    m_cod = _RE_COD_SIGTAP.search(tj)
                    if m_cod and not cod_sigtap:
                        cod_sigtap = m_cod.group(1)
                        tj = _normalizar_espacos(_RE_COD_SIGTAP.sub("", tj))
                    if tj:
                        nome_partes.append(tj)
                consumiu_ate = j
            if nome_partes and valor is not None:
                itens.append(
                    _LinhaExtraida(
                        secao=secao,
                        item_numero=item_num,
                        codigo_sigtap=cod_sigtap,
                        nome_arquivo=" ".join(nome_partes).strip(),
                        valor_contrato=valor,
                    )
                )
                i = consumiu_ate + 1
                continue

        # Caso sem coluna ITEM: [codigo_sigtap?] + nome + valor em tokens consecutivos
        if i + 1 < n and not re.fullmatch(r"\d{1,4}", tok):
            # Verifica se o próximo token não-vazio (até 2 posições) é um valor em R$
            prox_val: float | None = None
            prox_idx = -1
            for j in range(i + 1, min(i + 4, n)):
                tj = _normalizar_espacos(tokens[j].replace("\r", " ").replace("\n", " "))
                if not tj:
                    continue
                val_cand = _parsear_valor_brl(tj)
                if val_cand is not None:
                    prox_val = val_cand
                    prox_idx = j
                break
            if prox_val is not None and not _RE_VALOR_TOKEN.match(tok) and len(tok) >= 3:
                cod_sigtap = ""
                nome = tok
                m_cod = _RE_COD_SIGTAP.search(nome)
                if m_cod:
                    cod_sigtap = m_cod.group(1)
                    nome = _normalizar_espacos(_RE_COD_SIGTAP.sub("", nome))
                if nome and not _eh_cabecalho_tabela(nome):
                    itens.append(
                        _LinhaExtraida(
                            secao=secao,
                            item_numero="",
                            codigo_sigtap=cod_sigtap,
                            nome_arquivo=nome,
                            valor_contrato=prox_val,
                        )
                    )
                    i = prox_idx + 1
                    continue

        i += 1
    return itens


def _extrair_itens_linhas_texto(texto: str) -> list[_LinhaExtraida]:
    itens: list[_LinhaExtraida] = []
    secao = "GERAL"
    for raw_line in (texto or "").replace("\r\n", "\n").replace("\r", "\n").splitlines():
        line = _normalizar_espacos(raw_line)
        if not line:
            continue
        sec_nova = _detectar_secao(line, secao)
        if sec_nova:
            secao = sec_nova
            continue
        if _eh_cabecalho_tabela(line):
            continue
        m = _RE_VALOR_LINHA_PDF.match(line)
        if not m:
            continue
        desc = _normalizar_espacos(m.group("desc"))
        if len(desc) < 2 or _eh_cabecalho_tabela(desc):
            continue
        val = _parsear_valor_brl(m.group("val"))
        if val is None:
            continue
        cod_sigtap = ""
        m_cod = _RE_COD_SIGTAP.search(desc)
        if m_cod:
            cod_sigtap = m_cod.group(1)
            desc = _normalizar_espacos(_RE_COD_SIGTAP.sub("", desc))
        itens.append(
            _LinhaExtraida(
                secao=secao,
                item_numero=(m.group("item") or "").strip(),
                codigo_sigtap=cod_sigtap,
                nome_arquivo=desc,
                valor_contrato=val,
            )
        )
    return itens


def _extrair_itens_rtf(raw: bytes) -> list[_LinhaExtraida]:
    txt = raw.decode("cp1252", errors="replace")
    txt = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes.fromhex(m.group(1)).decode("cp1252", errors="ignore"), txt)
    txt = txt.replace("\\cell", "\x07").replace("\\row", "\x07\n").replace("\\par", "\n")
    txt = re.sub(r"\\[a-zA-Z]+-?\d*\s?", " ", txt)
    txt = txt.replace("{", "").replace("}", "")
    itens = _extrair_itens_de_tokens_word(txt.split("\x07"))
    return itens or _extrair_itens_linhas_texto(txt)


def _extrair_itens_html(raw: bytes) -> list[_LinhaExtraida]:
    txt = raw.decode("utf-8", errors="ignore")
    if "" in txt:
        txt = raw.decode("cp1252", errors="replace")
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", txt, flags=re.IGNORECASE | re.DOTALL)
    tokens: list[str] = []
    for r in rows:
        cells = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, flags=re.IGNORECASE | re.DOTALL)
        for c in cells:
            limpo = unescape(re.sub(r"<[^>]+>", " ", c))
            tokens.append(_normalizar_espacos(limpo))
        tokens.append("")
    if tokens:
        itens = _extrair_itens_de_tokens_word(tokens)
        if itens:
            return itens
    limpo_geral = unescape(re.sub(r"<[^>]+>", "\n", txt))
    return _extrair_itens_linhas_texto(limpo_geral)


def _extrair_itens_docx(raw: bytes) -> list[_LinhaExtraida]:
    try:
        from docx import Document  # type: ignore
    except ImportError as exc:
        raise ContratoLocalArquivoError("Biblioteca python-docx indisponível no servidor.") from exc

    try:
        doc = Document(io.BytesIO(raw))
    except Exception as exc:
        raise ContratoLocalArquivoError(f"Arquivo .docx inválido ou corrompido: {exc}") from exc

    itens: list[_LinhaExtraida] = []
    secao = "GERAL"

    # Percorre parágrafos e tabelas na ordem real do corpo XML
    body = doc.element.body
    tables_iter = iter(doc.tables)
    paras_iter = iter(doc.paragraphs)
    for child in body:
        tag = child.tag.rsplit("}", 1)[-1].lower()
        if tag == "p":
            try:
                p = next(paras_iter)
                sec_nova = _detectar_secao(p.text, secao)
                if sec_nova:
                    secao = sec_nova
                else:
                    itens.extend(
                        _LinhaExtraida(
                            secao=secao,
                            item_numero=x.item_numero,
                            codigo_sigtap=x.codigo_sigtap,
                            nome_arquivo=x.nome_arquivo,
                            valor_contrato=x.valor_contrato,
                        )
                        for x in _extrair_itens_linhas_texto(p.text)
                    )
            except StopIteration:
                pass
        elif tag == "tbl":
            try:
                tbl = next(tables_iter)
                tokens: list[str] = []
                for row in tbl.rows:
                    row_cells = [_normalizar_espacos(c.text) for c in row.cells]
                    # Remove duplicações consecutivas de células mescladas horizontalmente
                    dedup_cells: list[str] = []
                    for c in row_cells:
                        if not dedup_cells or c != dedup_cells[-1] or not c:
                            dedup_cells.append(c)
                    tokens.extend(dedup_cells)
                    tokens.append("")
                extraidos = _extrair_itens_de_tokens_word(tokens)
                for x in extraidos:
                    if x.secao == "GERAL" and secao != "GERAL":
                        x.secao = secao
                    elif x.secao != "GERAL":
                        secao = x.secao
                itens.extend(extraidos)
            except StopIteration:
                pass
    return itens


def _extrair_itens_linhas_tabular(linhas: list[list[Any]]) -> list[_LinhaExtraida]:
    """Converte linhas de CSV/XLSX em `_LinhaExtraida` detectando cabeçalhos ou layout flexível."""
    itens: list[_LinhaExtraida] = []
    secao = "GERAL"
    idx_item = -1
    idx_cod = -1
    idx_desc = -1
    idx_val = -1
    idx_sec = -1

    for row in linhas:
        vals_str = [_normalizar_espacos(str(c if c is not None else "")) for c in row]
        if not any(vals_str):
            continue

        nao_vazios = [v for v in vals_str if v]
        if len(nao_vazios) == 1:
            sec_nova = _detectar_secao(nao_vazios[0], secao)
            if sec_nova:
                secao = sec_nova
                continue

        ups = [_strip_accents(v).upper() for v in vals_str]
        # Detecta linha de cabeçalho
        if any(k in u for u in ups for k in ("EXAME", "PROCEDIMENTO", "DESCRICAO")) and any(
            k in u for u in ups for k in ("VALOR", "PRECO", "CONTRATO")
        ):
            idx_item = next((i for i, u in enumerate(ups) if u in {"ITEM", "Nº", "NO", "#"}), -1)
            idx_cod = next((i for i, u in enumerate(ups) if "COD" in u or "SIGTAP" in u), -1)
            idx_desc = next(
                (i for i, u in enumerate(ups) if any(k in u for k in ("EXAME", "PROCEDIMENTO", "DESCRICAO"))),
                -1,
            )
            # Prefere coluna "VALOR CONTRATO" / "VALOR LABORATORIO" / "VALOR"
            idx_val = next(
                (
                    i
                    for i, u in enumerate(ups)
                    if any(k in u for k in ("VALOR_CONTRATO", "VALOR CONTRATO", "VALOR LOCAL", "PRECO"))
                ),
                -1,
            )
            if idx_val == -1:
                idx_val = next((i for i, u in enumerate(ups) if "VALOR" in u and "SIGTAP" not in u), -1)
            if idx_val == -1:
                idx_val = next((i for i, u in enumerate(ups) if "VALOR" in u), -1)
            idx_sec = next((i for i, u in enumerate(ups) if "SECAO" in u or "GRUPO" in u or "TABELA" in u), -1)
            continue

        if idx_desc >= 0 and idx_val >= 0:
            desc = vals_str[idx_desc] if idx_desc < len(vals_str) else ""
            raw_val: Any = row[idx_val] if idx_val < len(row) else None
            val = _parsear_valor_brl(raw_val)
            if val is None:
                # Fallback: procura outro valor positivo na mesma linha (ex: coluna "Valor laboratório")
                for j in range(len(row) - 1, -1, -1):
                    if j in (idx_item, idx_cod, idx_desc, idx_sec):
                        continue
                    v_alt = _parsear_valor_brl(row[j])
                    if v_alt is not None:
                        val = v_alt
                        break
            if not desc or val is None or _eh_cabecalho_tabela(desc):
                continue
            cod = ""
            if idx_cod >= 0 and idx_cod < len(vals_str):
                m_cod = _RE_COD_SIGTAP.search(vals_str[idx_cod])
                if m_cod:
                    cod = m_cod.group(1)
            if not cod:
                m_cod = _RE_COD_SIGTAP.search(desc)
                if m_cod:
                    cod = m_cod.group(1)
                    desc = _normalizar_espacos(_RE_COD_SIGTAP.sub("", desc))
            item_num = vals_str[idx_item] if (idx_item >= 0 and idx_item < len(vals_str)) else ""
            sec_linha = (
                vals_str[idx_sec] if (idx_sec >= 0 and idx_sec < len(vals_str) and vals_str[idx_sec]) else secao
            )
            itens.append(
                _LinhaExtraida(
                    secao=sec_linha,
                    item_numero=item_num,
                    codigo_sigtap=cod,
                    nome_arquivo=desc,
                    valor_contrato=val,
                )
            )
            continue

        # Layout sem cabeçalho: pega tokens não-vazios [item?] [cod?] [desc] [valor]
        val_row: float | None = None
        val_pos = -1
        for j in range(len(row) - 1, -1, -1):
            v_cand = _parsear_valor_brl(row[j])
            if v_cand is not None:
                val_row = v_cand
                val_pos = j
                break
        if val_row is None:
            continue
        antes = [vals_str[j] for j in range(val_pos) if vals_str[j]]
        if not antes:
            continue
        item_num = ""
        cod = ""
        partes_desc: list[str] = []
        for a in antes:
            if not item_num and not partes_desc and re.fullmatch(r"\d{1,4}", a):
                item_num = a
            elif not cod and re.fullmatch(r"\d{10}", a):
                cod = a
            else:
                partes_desc.append(a)
        desc = " ".join(partes_desc).strip()
        if desc and not _eh_cabecalho_tabela(desc):
            itens.append(
                _LinhaExtraida(
                    secao=secao,
                    item_numero=item_num,
                    codigo_sigtap=cod,
                    nome_arquivo=desc,
                    valor_contrato=val_row,
                )
            )

    return itens


def _extrair_itens_xlsx(raw: bytes) -> list[_LinhaExtraida]:
    try:
        from openpyxl import load_workbook  # type: ignore
    except ImportError as exc:
        raise ContratoLocalArquivoError("Biblioteca openpyxl indisponível no servidor.") from exc

    try:
        wb = load_workbook(io.BytesIO(raw), data_only=True, read_only=True)
    except Exception as exc:
        raise ContratoLocalArquivoError(f"Planilha .xlsx inválida ou corrompida: {exc}") from exc

    itens: list[_LinhaExtraida] = []
    try:
        for ws in wb.worksheets:
            linhas = [list(r) for r in ws.iter_rows(values_only=True)]
            itens.extend(_extrair_itens_linhas_tabular(linhas))
    finally:
        wb.close()
    return itens


def _extrair_itens_csv(raw: bytes) -> list[_LinhaExtraida]:
    texto = ""
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            texto = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not texto:
        raise ContratoLocalArquivoError("Não foi possível decodificar o arquivo CSV.")

    amostra = "\n".join(texto.splitlines()[:10])
    delim = ";"
    try:
        dialect = csv.Sniffer().sniff(amostra, delimiters=";\t,|")
        delim = dialect.delimiter
    except csv.Error:
        if amostra.count(";") >= amostra.count(","):
            delim = ";"
        elif amostra.count("\t") > amostra.count(","):
            delim = "\t"
        else:
            delim = ","

    reader = csv.reader(io.StringIO(texto), delimiter=delim)
    return _extrair_itens_linhas_tabular([list(r) for r in reader])


def _extrair_itens_pdf(raw: bytes) -> list[_LinhaExtraida]:
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError as exc:
        raise ContratoLocalArquivoError("Biblioteca pypdf indisponível no servidor.") from exc

    try:
        reader = PdfReader(io.BytesIO(raw))
    except Exception as exc:
        raise ContratoLocalArquivoError(f"Arquivo PDF inválido ou corrompido: {exc}") from exc

    if getattr(reader, "is_encrypted", False):
        try:
            reader.decrypt("")
        except Exception as exc:
            raise ContratoLocalArquivoError("Arquivo PDF protegido por senha.") from exc

    paginas_txt: list[str] = []
    for page in reader.pages:
        txt = ""
        try:
            txt = page.extract_text(extraction_mode="layout") or ""
        except Exception:
            txt = ""
        if not txt.strip():
            txt = page.extract_text() or ""
        if txt.strip():
            paginas_txt.append(txt)

    if not paginas_txt:
        raise ContratoLocalArquivoError(
            "Este PDF não contém texto selecionável (parece ser um documento escaneado em imagem). "
            "Envie o arquivo original em .doc/.docx ou uma planilha .xlsx/.csv."
        )

    return _extrair_itens_linhas_texto("\n".join(paginas_txt))


def extrair_linhas_arquivo_contrato(filename: str, raw: bytes) -> tuple[str, list[_LinhaExtraida]]:
    """Identifica o formato real do arquivo pelos magic bytes/extensão e extrai os exames."""
    if not raw:
        raise ContratoLocalArquivoError("Arquivo enviado está vazio.")
    if len(raw) > MAX_CONTRATO_UPLOAD_BYTES:
        raise ContratoLocalArquivoError(
            f"Arquivo excede o limite de {MAX_CONTRATO_UPLOAD_BYTES // (1024 * 1024)} MB."
        )

    ext = (filename or "").lower().rsplit(".", 1)[-1] if "." in (filename or "") else ""
    cab = raw[:64].lstrip()

    # Detecção por assinatura binária primeiro (previne falhas com arquivos renomeados)
    if raw[:4] == b"%PDF":
        return "pdf", _extrair_itens_pdf(raw)

    if raw[:8] == _OLE2_MAGIC:
        if ext == "xls":
            raise ContratoLocalArquivoError(
                "Planilha Excel antiga (.xls) não suportada diretamente. Salve como .xlsx ou .csv."
            )
        texto_doc = _extrair_texto_doc_ole2(raw)
        if "\x07" in texto_doc:
            itens = _extrair_itens_de_tokens_word(texto_doc.split("\x07"))
            if itens:
                return "doc", itens
        return "doc", _extrair_itens_linhas_texto(texto_doc)

    if raw[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                nomes = set(zf.namelist())
            if any(n.startswith("word/") for n in nomes):
                return "docx", _extrair_itens_docx(raw)
            if any(n.startswith("xl/") for n in nomes):
                return "xlsx", _extrair_itens_xlsx(raw)
        except zipfile.BadZipFile:
            pass

    if cab.startswith(b"{\\rtf"):
        return "doc_rtf", _extrair_itens_rtf(raw)

    if cab.lower().startswith((b"<html", b"<!doctype html", b"<table")):
        return "doc_html", _extrair_itens_html(raw)

    if ext == "docx":
        return "docx", _extrair_itens_docx(raw)
    if ext == "xlsx":
        return "xlsx", _extrair_itens_xlsx(raw)
    if ext in {"csv", "txt"}:
        return "csv", _extrair_itens_csv(raw)
    if ext == "pdf":
        return "pdf", _extrair_itens_pdf(raw)
    if ext == "doc":
        texto_plano = raw.decode("cp1252", errors="replace")
        return "doc_texto", _extrair_itens_linhas_texto(texto_plano)

    # Última tentativa: texto/CSV
    itens_csv = _extrair_itens_csv(raw)
    if itens_csv:
        return "csv", itens_csv

    raise ContratoLocalArquivoError(
        "Formato de arquivo não reconhecido. Envie .doc, .docx, .xlsx, .csv ou .pdf com texto."
    )


# ==============================================================================
# NORMALIZAÇÃO CLÍNICA E MATCHING INTELIGENTE COM SIGTAP
# ==============================================================================


def _normalizar_texto_clinico(texto: str) -> str:
    s = _strip_accents(_normalizar_espacos(texto)).upper()
    s = re.sub(r"[^A-Z0-9]+", " ", s)
    s = _normalizar_espacos(s)
    # "PCR" significa Proteína C Reativa somente quando NÃO for exame molecular PCR
    if " PCR" in f" {s} " and not any(k in s for k in ("DNA", "RNA", "MOLECULAR", "HTLV", "COVID", "VIRUS", "RT PCR")):
        s = re.sub(r"\bPCR\b", "PROTEINA C REATIVA", s)
    for antigo, novo in _SUBSTITUICOES_FRASES:
        if antigo in s:
            s = s.replace(antigo, novo)
    tokens = [_TOKENS_EQUIVALENTES.get(t, t) for t in s.split()]
    return " ".join(tokens)


def _tokens_nucleo(norm: str) -> list[str]:
    return [t for t in norm.split() if t not in _STOPWORDS_CLINICAS and len(t) > 1]


def _extrair_marcadores_criticos(norm: str) -> dict[str, set[str]]:
    tokens = set(norm.split())
    imuno = tokens & {"IGG", "IGM", "IGA", "IGE"}
    if "IGG" in tokens and "IGM" in tokens:
        imuno = {"IGG", "IGM"}
    lipid = tokens & {"HDL", "LDL", "VLDL"}
    tireo = tokens & {"TSH", "T3", "T4"}
    if "TIREOESTIMULANTE" in tokens:
        tireo.add("TSH")
    qual = tokens & {"LIVRE", "TOTAL", "INIBIDOR", "REVERSO", "IONIZAVEL", "AVIDEZ"}
    amostra = tokens & {"URINA", "FEZES", "LIQUOR"}
    return {
        "imuno": imuno,
        "lipid": lipid,
        "tireo": tireo,
        "qual": qual,
        "amostra": amostra,
    }


@dataclass
class _CandidatoIndexado:
    proc: SigtapProcedimento
    valor_sigtap: float
    valor_combinado: float
    norm_full: str
    norm_core: str
    tokens_core: set[str]
    marcadores: dict[str, set[str]]


def _preparar_indice_sigtap(procs: list[SigtapProcedimento]) -> tuple[dict[str, _CandidatoIndexado], list[_CandidatoIndexado]]:
    por_codigo: dict[str, _CandidatoIndexado] = {}
    indice: list[_CandidatoIndexado] = []
    for p in procs:
        norm_full = _normalizar_texto_clinico(p.descricao or "")
        core_list = _tokens_nucleo(norm_full)
        norm_core = " ".join(core_list)
        cand = _CandidatoIndexado(
            proc=p,
            valor_sigtap=round(float(p.valor_sa or 0.0) + float(p.valor_sp or 0.0), 2),
            valor_combinado=round(float(getattr(p, "valor_combinado", 0.0) or 0.0), 2),
            norm_full=norm_full,
            norm_core=norm_core,
            tokens_core=set(core_list),
            marcadores=_extrair_marcadores_criticos(norm_full),
        )
        por_codigo[p.codigo] = cand
        indice.append(cand)
    return por_codigo, indice


def _pontuar_match(
    norm_q: str,
    core_q_str: str,
    tokens_q: set[str],
    marc_q: dict[str, set[str]],
    cand: _CandidatoIndexado,
) -> float:
    if not norm_q or not cand.norm_full:
        return 0.0
    if norm_q == cand.norm_full:
        return 1.0
    if core_q_str and core_q_str == cand.norm_core:
        return 0.97

    # Penalidades fortes para não confundir variantes clínicas críticas
    penalidade = 0.0
    if marc_q["imuno"] and cand.marcadores["imuno"] and marc_q["imuno"] != cand.marcadores["imuno"]:
        penalidade += 0.55
    if marc_q["lipid"] and cand.marcadores["lipid"] and marc_q["lipid"] != cand.marcadores["lipid"]:
        penalidade += 0.55
    if marc_q["tireo"] and cand.marcadores["tireo"] and marc_q["tireo"] != cand.marcadores["tireo"]:
        penalidade += 0.45
    if ("LIVRE" in marc_q["qual"]) != ("LIVRE" in cand.marcadores["qual"]):
        penalidade += 0.22
    if ("INIBIDOR" in marc_q["qual"]) != ("INIBIDOR" in cand.marcadores["qual"]):
        penalidade += 0.30
    if ("REVERSO" in marc_q["qual"]) != ("REVERSO" in cand.marcadores["qual"]):
        penalidade += 0.35
    if ("IONIZAVEL" in marc_q["qual"]) != ("IONIZAVEL" in cand.marcadores["qual"]):
        penalidade += 0.25
    if marc_q["amostra"] and cand.marcadores["amostra"] and marc_q["amostra"] != cand.marcadores["amostra"]:
        penalidade += 0.35
    metodos = {"WESTERN", "BLOT", "ELISA", "IMUNOBLOT", "IMUNOFLUORESCENCIA"}
    met_q = set(norm_q.split()) & metodos
    met_c = set(cand.norm_full.split()) & metodos
    if met_q and met_c and not (met_q & met_c):
        penalidade += 0.35

    if penalidade >= 0.50:
        return 0.0

    # Similaridade de tokens do núcleo clínico
    if tokens_q and cand.tokens_core:
        inter = tokens_q & cand.tokens_core
        inter_especifica = inter - _TOKENS_GENERICOS_CLASSE
        if not inter:
            seq = SequenceMatcher(None, core_q_str or norm_q, cand.norm_core or cand.norm_full).ratio()
            return max(0.0, min(0.45, round(seq * 0.6 - penalidade, 4)))
        if not inter_especifica:
            # Compartilha apenas palavras genéricas como ANTICORPO/ANTI/FATOR/PROTEINA
            return 0.30
        n_inter = len(inter)
        recall_q = n_inter / len(tokens_q)
        recall_c = n_inter / len(cand.tokens_core)
        jaccard = n_inter / len(tokens_q | cand.tokens_core)
        token_score = 0.50 * recall_q + 0.30 * recall_c + 0.20 * jaccard
    else:
        token_score = 0.0

    seq_full = SequenceMatcher(None, norm_q, cand.norm_full).ratio()
    seq_core = SequenceMatcher(None, core_q_str or norm_q, cand.norm_core or cand.norm_full).ratio()
    score = 0.55 * token_score + 0.30 * seq_core + 0.15 * seq_full - penalidade
    return max(0.0, min(0.99, round(score, 4)))


def gerar_previa_importacao_contrato_local(
    db: Session,
    filename: str,
    raw: bytes,
) -> dict[str, Any]:
    """Extrai o arquivo contratual e cruza com os procedimentos locais/SIGTAP sem gravar nada."""
    formato, linhas = extrair_linhas_arquivo_contrato(filename, raw)
    if not linhas:
        raise ContratoLocalArquivoError(
            "Nenhum item com nome de exame e valor em R$ foi encontrado no arquivo enviado."
        )

    # Carrega procedimentos laboratoriais (0202%), diagnósticos gerais (02%) e manuais (99%)
    procs = db.exec(
        select(SigtapProcedimento)
        .where(
            or_(
                SigtapProcedimento.codigo.like("0202%"),
                SigtapProcedimento.codigo.like("02%"),
                SigtapProcedimento.origem_manual == True,
                SigtapProcedimento.sem_codigo_especifico == True,
            )
        )
        .order_by(SigtapProcedimento.descricao)
    ).all()

    por_codigo, indice = _preparar_indice_sigtap(procs)

    # Códigos SIGTAP citados explicitamente no arquivo podem estar fora do
    # recorte do catálogo carregado acima (ex.: grupo 03). Busca-os para não
    # classificá-los erroneamente como "novo".
    codigos_arquivo = {ln.codigo_sigtap for ln in linhas if ln.codigo_sigtap}
    faltantes_no_recorte = sorted(c for c in codigos_arquivo if c and c not in por_codigo)
    if faltantes_no_recorte:
        extras = db.exec(
            select(SigtapProcedimento).where(SigtapProcedimento.codigo.in_(faltantes_no_recorte))
        ).all()
        if extras:
            por_codigo_extra, indice_extra = _preparar_indice_sigtap(extras)
            por_codigo.update(por_codigo_extra)
            indice.extend(indice_extra)

    # Prévia cruzada + detecção de conflitos quando duas linhas apontam ao mesmo SIGTAP
    itens_previa: list[dict[str, Any]] = []
    ocorrencias_por_sigtap: dict[str, list[int]] = {}
    secoes_encontradas: list[str] = []

    for idx_linha, ln in enumerate(linhas, start=1):
        if ln.secao and ln.secao not in secoes_encontradas:
            secoes_encontradas.append(ln.secao)

        candidatos_out: list[dict[str, Any]] = []
        status = "nao_encontrado"
        confianca = 0.0
        melhor: _CandidatoIndexado | None = None

        if ln.codigo_sigtap and ln.codigo_sigtap in por_codigo:
            melhor = por_codigo[ln.codigo_sigtap]
            status = "exato"
            confianca = 1.0
            candidatos_out = [
                {
                    "codigo": melhor.proc.codigo,
                    "descricao": melhor.proc.descricao,
                    "valor_sigtap": melhor.valor_sigtap,
                    "valor_combinado_atual": melhor.valor_combinado,
                    "score": 1.0,
                }
            ]
        elif ln.codigo_sigtap:
            # Código SIGTAP válido informado no arquivo, porém ainda ausente do
            # catálogo local. Não tenta adivinhar outro procedimento por
            # similaridade: o item é sinalizado como "novo" para cadastro.
            status = "novo"
            confianca = 1.0
            candidatos_out = []
        else:
            norm_q = _normalizar_texto_clinico(ln.nome_arquivo)
            core_list_q = _tokens_nucleo(norm_q)
            core_q_str = " ".join(core_list_q)
            tokens_q = set(core_list_q)
            marc_q = _extrair_marcadores_criticos(norm_q)

            ranqueados: list[tuple[float, _CandidatoIndexado]] = []
            for cand in indice:
                sc = _pontuar_match(norm_q, core_q_str, tokens_q, marc_q, cand)
                if sc >= 0.42:
                    ranqueados.append((sc, cand))

            ranqueados.sort(
                key=lambda x: (
                    x[0],
                    1 if x[1].proc.codigo.startswith("0202") else 0,
                ),
                reverse=True,
            )
            top5 = ranqueados[:5]
            candidatos_out = [
                {
                    "codigo": c.proc.codigo,
                    "descricao": c.proc.descricao,
                    "valor_sigtap": c.valor_sigtap,
                    "valor_combinado_atual": c.valor_combinado,
                    "score": round(sc, 3),
                }
                for sc, c in top5
            ]

            if top5:
                top_sc, top_c = top5[0]
                seg_sc = top5[1][0] if len(top5) > 1 else 0.0
                margem = top_sc - seg_sc
                confianca = round(top_sc, 3)

                if top_sc >= 0.94 and (margem >= 0.04 or len(top5) == 1):
                    status = "exato"
                    melhor = top_c
                elif top_sc >= 0.78 and margem >= 0.05:
                    status = "sugerido"
                    melhor = top_c
                elif top_sc >= 0.52:
                    status = "ambiguo"
                    melhor = top_c
                else:
                    status = "nao_encontrado"

        if status == "novo":
            cod_sel = ln.codigo_sigtap
        elif melhor and status in ("exato", "sugerido", "ambiguo"):
            cod_sel = melhor.proc.codigo
        else:
            cod_sel = ""
        if cod_sel and status in ("exato", "sugerido", "novo"):
            ocorrencias_por_sigtap.setdefault(cod_sel, []).append(len(itens_previa))

        itens_previa.append(
            {
                "linha_id": idx_linha,
                "secao": ln.secao,
                "item_numero": ln.item_numero,
                "nome_arquivo": ln.nome_arquivo,
                "valor_contrato": _reais(ln.valor_contrato),
                "status": status,
                "confianca": confianca,
                "codigo_sigtap": cod_sel,
                "descricao_sigtap": (
                    melhor.proc.descricao
                    if cod_sel and melhor and status != "novo"
                    else (ln.nome_arquivo if status == "novo" else "")
                ),
                "valor_sigtap_atual": melhor.valor_sigtap if cod_sel and melhor and status != "novo" else 0.0,
                "valor_combinado_atual": melhor.valor_combinado if cod_sel and melhor and status != "novo" else 0.0,
                "diferenca_sigtap": _reais(ln.valor_contrato - melhor.valor_sigtap)
                if cod_sel and melhor and status != "novo"
                else 0.0,
                "selecionado_padrao": status in ("exato", "sugerido", "novo"),
                "conflito_mesmo_sigtap": False,
                "candidatos": candidatos_out,
                "precisa_criar": status == "novo",
                "classificacao": "nao_identificado",
                "oculto_identico": False,
            }
        )

    # Marca duplicidades no mesmo arquivo (ex: EXAMES PPI vs EXAMES LABORATORIAIS apontando ao mesmo SIGTAP)
    conflitos_sigtap = 0
    for _cod, posicoes in ocorrencias_por_sigtap.items():
        if len(posicoes) <= 1:
            continue
        conflitos_sigtap += 1
        # Prioriza manter selecionado o item vindo de EXAMES PPI (ou o primeiro encontrado)
        pos_preferida = next(
            (p for p in posicoes if itens_previa[p]["secao"] == "EXAMES PPI"),
            posicoes[0],
        )
        for p in posicoes:
            itens_previa[p]["conflito_mesmo_sigtap"] = True
            if p != pos_preferida:
                itens_previa[p]["selecionado_padrao"] = False

    # Classificação para a revisão: apenas itens acionáveis vão para `itens_revisao`.
    # "Valor vigente" = Valor Contrato Local quando já cadastrado; senão, SIGTAP oficial.
    # A comparação é feita em centavos para não gerar falso positivo de ponto flutuante.
    for it in itens_previa:
        if it["status"] == "novo":
            it["classificacao"] = "novo"
        elif it["codigo_sigtap"] and it["status"] in ("exato", "sugerido"):
            if it["conflito_mesmo_sigtap"]:
                it["classificacao"] = "modificado"
            else:
                cent_combinado = _centavos(it["valor_combinado_atual"])
                cent_vigente = cent_combinado if cent_combinado > 0 else _centavos(it["valor_sigtap_atual"])
                if abs(_centavos(it["valor_contrato"]) - cent_vigente) < 1:
                    it["classificacao"] = "identico"
                else:
                    it["classificacao"] = "modificado"
        else:
            it["classificacao"] = "nao_identificado"
        it["oculto_identico"] = it["classificacao"] == "identico"

    itens_revisao = [it for it in itens_previa if not it["oculto_identico"]]

    stats = {
        "total_extraidos": len(itens_previa),
        "exatos": sum(1 for it in itens_previa if it["status"] == "exato"),
        "sugeridos": sum(1 for it in itens_previa if it["status"] == "sugerido"),
        "ambiguos": sum(1 for it in itens_previa if it["status"] == "ambiguo"),
        "nao_encontrados": sum(1 for it in itens_previa if it["status"] == "nao_encontrado"),
        "novos": sum(1 for it in itens_previa if it["classificacao"] == "novo"),
        "modificados": sum(1 for it in itens_previa if it["classificacao"] == "modificado"),
        "nao_identificados": sum(1 for it in itens_previa if it["classificacao"] == "nao_identificado"),
        "identicos_ocultados": sum(1 for it in itens_previa if it["oculto_identico"]),
        "itens_revisao": len(itens_revisao),
        "selecionados_padrao": sum(1 for it in itens_previa if it["selecionado_padrao"]),
        "conflitos_sigtap": conflitos_sigtap,
    }

    catalogo_opcoes = [
        {
            "codigo": c.proc.codigo,
            "descricao": c.proc.descricao,
            "valor_sigtap": c.valor_sigtap,
            "valor_combinado_atual": c.valor_combinado,
        }
        for c in indice
    ]

    return {
        "arquivo": filename,
        "formato": formato,
        "secoes_encontradas": secoes_encontradas,
        "estatisticas": stats,
        # `itens` mantém o arquivo inteiro (transparência/auditoria);
        # `itens_revisao` é exatamente o que a tela deve listar.
        "itens": itens_previa,
        "itens_revisao": itens_revisao,
        "catalogo_opcoes": catalogo_opcoes,
    }


def proximo_sequencial_codigo_local_99(db: Session) -> int:
    """Retorna o maior sufixo numérico de códigos locais `99...` (ignorando legados `99999...`)."""
    registros = db.exec(
        select(SigtapProcedimento.codigo).where(SigtapProcedimento.codigo.like("99%"))
    ).all()
    seq_max = 0
    for r in registros:
        cod_r = str(r or "").strip()
        if len(cod_r) == 10 and cod_r[2:].isdigit() and not cod_r.startswith("99999"):
            val = int(cod_r[2:])
            if val > seq_max:
                seq_max = val
    return seq_max


def gerar_proximo_codigo_local_99(db: Session) -> str:
    """Gera o próximo código interno `9900000001..` sem colidir com códigos legados `99999...`."""
    return f"99{proximo_sequencial_codigo_local_99(db) + 1:08d}"


def confirmar_importacao_contrato_local(
    db: Session,
    itens: list[dict[str, Any]],
    *,
    modo: str = "mesclar",
) -> dict[str, Any]:
    """Grava apenas `valor_combinado` (Valor Contrato Local).

    Cria códigos locais `99...` para exames sem SIGTAP e, quando o arquivo traz
    um código SIGTAP válido ainda ausente do catálogo, cadastra a referência
    com valores oficiais zerados. Nunca altera valores oficiais existentes
    (`valor_sa`, `valor_sp`, `valor_sh`).
    """
    if db.get_bind() is not None and db.get_bind().dialect.name == "postgresql":
        db.execute(text(f"SELECT pg_advisory_xact_lock({LOCK_CONTRATO_LOCAL_IMPORT})"))

    mapa_novos: dict[str, float] = {}
    itens_criar: list[dict[str, Any]] = []
    itens_criar_sigtap: list[dict[str, Any]] = []
    for it in itens:
        val = _reais(it.get("valor_contrato") or 0.0)
        if val <= 0:
            raise ValueError("Todos os itens selecionados precisam ter valor maior que zero.")
        cod = _normalizar_espacos(str(it.get("codigo_sigtap") or ""))
        criar_novo = bool(it.get("criar_novo"))
        criar_sigtap = bool(it.get("criar_sigtap"))
        if criar_sigtap:
            # Código SIGTAP válido lido do arquivo e ainda ausente do catálogo local:
            # cadastra o procedimento com o código oficial e grava o valor do contrato.
            if not re.fullmatch(r"\d{10}", cod):
                raise ValueError("Informe um código SIGTAP de 10 dígitos para cadastrar o novo procedimento.")
            nome_ex = _normalizar_espacos(str(it.get("nome_exame") or "")).upper() or f"PROCEDIMENTO SIGTAP {cod}"
            itens_criar_sigtap.append(
                {
                    "codigo": cod,
                    "nome_exame": nome_ex[:1000],
                    "valor_contrato": val,
                }
            )
        elif cod and not criar_novo:
            mapa_novos[cod] = val
        elif criar_novo:
            nome_ex = _normalizar_espacos(str(it.get("nome_exame") or "")).upper()
            if len(nome_ex) < 2:
                raise ValueError("Informe o nome do exame para criar um código local sem SIGTAP.")
            cod_custom = _normalizar_espacos(str(it.get("codigo_interno") or "")).upper()
            if cod_custom and cod_custom.startswith("99999"):
                raise ValueError(
                    "Código interno não pode iniciar com '99999' (reservado a códigos legados). Deixe vazio para gerar 99... automaticamente."
                )
            itens_criar.append(
                {
                    "nome_exame": nome_ex[:1000],
                    "codigo_interno": cod_custom[:20],
                    "valor_contrato": val,
                }
            )

    if not mapa_novos and not itens_criar and not itens_criar_sigtap:
        raise ValueError("Nenhum procedimento válido selecionado para aplicar o Valor Contrato Local.")

    procs_por_cod: dict[str, SigtapProcedimento] = {}
    codigos_criados_sigtap: list[str] = []
    if itens_criar_sigtap:
        from app.services.sigtap_hierarquia import decompor_codigo_sigtap

        comp_cadastro = date.today().strftime("%Y-%m")
        for item in itens_criar_sigtap:
            cod_oficial = item["codigo"]
            val = item["valor_contrato"]
            existente = procs_por_cod.get(cod_oficial) or db.exec(
                select(SigtapProcedimento).where(SigtapProcedimento.codigo == cod_oficial)
            ).first()
            if existente is not None:
                # Corrida/duplicidade: o código passou a existir; apenas atualiza o valor.
                procs_por_cod[cod_oficial] = existente
                mapa_novos[cod_oficial] = val
                continue

            hier = decompor_codigo_sigtap(cod_oficial)
            novo_proc = SigtapProcedimento(
                codigo=cod_oficial,
                descricao=item["nome_exame"],
                complexidade="NA",
                instrumento="BPA-C",
                valor_sa=0.0,
                valor_sp=0.0,
                valor_sh=0.0,
                valor_combinado=val,
                competencia=comp_cadastro,
                grupo_codigo=hier["grupo_codigo"][:2],
                grupo_nome=hier["grupo_nome"],
                subgrupo_codigo=hier["subgrupo_codigo"][:4],
                subgrupo_nome=hier["subgrupo_nome"],
                forma_organizacao_codigo=hier["forma_organizacao"][:6],
                origem_manual=False,
                sem_codigo_especifico=False,
                codigo_faturamento_sigtap="",
            )
            db.add(novo_proc)
            procs_por_cod[cod_oficial] = novo_proc
            mapa_novos[cod_oficial] = val
            codigos_criados_sigtap.append(cod_oficial)

    if mapa_novos:
        procs_alvo = db.exec(
            select(SigtapProcedimento).where(SigtapProcedimento.codigo.in_(sorted(mapa_novos.keys())))
        ).all()
        for p in procs_alvo:
            procs_por_cod[p.codigo] = p
        faltantes = [c for c in mapa_novos if c not in procs_por_cod]
        if faltantes:
            raise ValueError(f"Código(s) SIGTAP não encontrados no catálogo: {', '.join(faltantes[:5])}")

    # Anti-duplicidade ao criar exames sem SIGTAP: reutiliza item local existente com mesma descrição normalizada
    codigos_criados: list[str] = []
    if itens_criar:
        locais_existentes = db.exec(
            select(SigtapProcedimento).where(
                or_(
                    SigtapProcedimento.sem_codigo_especifico == True,
                    SigtapProcedimento.codigo.like("99%"),
                )
            )
        ).all()
        por_norm_local: dict[str, SigtapProcedimento] = {
            _normalizar_texto_clinico(p.descricao or ""): p
            for p in locais_existentes
            if p.descricao
        }
        por_cod_local: dict[str, SigtapProcedimento] = {p.codigo: p for p in locais_existentes}
        seq_atual = proximo_sequencial_codigo_local_99(db)
        hoje_comp = date.today().strftime("%Y-%m")

        for item_novo in itens_criar:
            nome_ex = item_novo["nome_exame"]
            norm_ex = _normalizar_texto_clinico(nome_ex)
            val = item_novo["valor_contrato"]
            cod_custom = item_novo["codigo_interno"]

            existente = por_cod_local.get(cod_custom) if cod_custom else None
            if not existente and norm_ex:
                existente = por_norm_local.get(norm_ex)

            if existente:
                procs_por_cod[existente.codigo] = existente
                mapa_novos[existente.codigo] = val
                continue

            if cod_custom:
                ja_existe_cod = db.exec(
                    select(SigtapProcedimento).where(SigtapProcedimento.codigo == cod_custom)
                ).first()
                if ja_existe_cod:
                    raise ValueError(f"O código interno '{cod_custom}' já existe no catálogo.")
                novo_cod = cod_custom
            else:
                seq_atual += 1
                novo_cod = f"99{seq_atual:08d}"
                while db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == novo_cod)).first():
                    seq_atual += 1
                    novo_cod = f"99{seq_atual:08d}"

            novo_proc = SigtapProcedimento(
                codigo=novo_cod,
                descricao=nome_ex,
                complexidade="NA",
                instrumento="BPA-C",
                valor_sa=0.0,
                valor_sp=0.0,
                valor_sh=0.0,
                valor_combinado=val,
                competencia=hoje_comp,
                grupo_codigo="99",
                subgrupo_codigo="9999",
                forma_organizacao_codigo="999999",
                origem_manual=True,
                sem_codigo_especifico=True,
                codigo_faturamento_sigtap="",
            )
            db.add(novo_proc)
            por_cod_local[novo_cod] = novo_proc
            if norm_ex:
                por_norm_local[norm_ex] = novo_proc
            procs_por_cod[novo_cod] = novo_proc
            mapa_novos[novo_cod] = val
            codigos_criados.append(novo_cod)

    s = db.exec(select(SystemSettings)).first()
    if not s:
        s = SystemSettings(id=1)

    try:
        valores_existentes = json.loads(getattr(s, "valores_combinados_sigtap_json", "{}") or "{}")
        if not isinstance(valores_existentes, dict):
            valores_existentes = {}
    except Exception:
        valores_existentes = {}

    if modo == "substituir":
        valores_finais: dict[str, float] = dict(mapa_novos)
        todos_com_comb = db.exec(
            select(SigtapProcedimento).where(SigtapProcedimento.valor_combinado > 0)
        ).all()
        for p in todos_com_comb:
            if p.codigo not in mapa_novos:
                p.valor_combinado = 0.0
                db.add(p)
    else:
        valores_finais = {
            str(k).strip(): _reais(v)
            for k, v in valores_existentes.items()
            if str(k).strip() and _centavos(v) > 0
        }
        valores_finais.update(mapa_novos)

    atualizados = 0
    criados_set = set(codigos_criados) | set(codigos_criados_sigtap)
    for cod, novo_val in mapa_novos.items():
        proc = procs_por_cod[cod]
        if cod in criados_set:
            continue
        # Comparação decimal: só grava quando o valor realmente muda.
        # Itens idênticos ao valor vigente não geram escrita desnecessária.
        if _centavos(getattr(proc, "valor_combinado", 0.0)) != _centavos(novo_val):
            atualizados += 1
            proc.valor_combinado = novo_val
            db.add(proc)

    s.valores_combinados_sigtap_json = json.dumps(valores_finais, ensure_ascii=False)
    db.add(s)
    db.commit()

    return {
        "ok": True,
        "modo": modo,
        "total_recebidos": len(mapa_novos),
        "total_atualizados": atualizados,
        "total_criados_sem_sigtap": len(codigos_criados),
        "codigos_criados": codigos_criados,
        "total_criados_sigtap": len(codigos_criados_sigtap),
        "codigos_criados_sigtap": codigos_criados_sigtap,
        "total_valores_combinados_ativos": len(valores_finais),
        "valores_combinados": valores_finais,
    }
