"""Gerador do comprovante oficial de exames de sangue em PDF (A4).

O documento replica o padrão visual usado pelo frontend
(``ComprovanteExameDocumento``): cabeçalho institucional, protocolo com QR Code,
identificação do paciente, local/data da coleta, tabela de exames, preparo e
assinaturas. É usado tanto pelo ZIP de liberação em lote quanto pelo pacote
gerado sob demanda, garantindo o mesmo padrão em todos os downloads.
"""

from __future__ import annotations

import io
import os
import re
import urllib.parse
from datetime import date, datetime
from typing import Any, Iterable

try:  # dependência pura Python, pequena e sem bibliotecas nativas
    import segno
except Exception:  # pragma: no cover - fallback defensivo
    segno = None  # type: ignore[assignment]

A4_LARGURA = 595.28
A4_ALTURA = 841.89
MARGEM = 36.0

_INK = (0.12, 0.16, 0.20)
_TEAL = (0.05, 0.45, 0.42)
_MUTED = (0.40, 0.45, 0.48)
_SAND = (0.97, 0.96, 0.93)
_BORDER = (0.80, 0.82, 0.83)
_WHITE = (1.0, 1.0, 1.0)
_RED = (0.70, 0.16, 0.16)


def _pdf_escape(texto: str) -> str:
    limpo = (texto or "").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return "".join(c if 32 <= ord(c) <= 255 else "?" for c in limpo)


def _fmt_data(valor: Any) -> str:
    if valor is None or valor == "":
        return "—"
    if isinstance(valor, (date, datetime)):
        return valor.strftime("%d/%m/%Y")
    s = str(valor).strip()
    iso = s[:10]
    if re.match(r"^\d{4}-\d{2}-\d{2}$", iso):
        a, m, d = iso.split("-")
        return f"{d}/{m}/{a}"
    return s or "—"


def _fmt_data_hora(valor: Any) -> str:
    if valor is None or valor == "":
        return datetime.now().strftime("%d/%m/%Y %H:%M")
    if isinstance(valor, datetime):
        return valor.strftime("%d/%m/%Y %H:%M")
    s = str(valor).strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})", s)
    if m:
        a, mes, d, hh, mm = m.groups()
        return f"{d}/{mes}/{a} {hh}:{mm}"
    return s


def _status_titulo(status: str | None) -> tuple[str, tuple[float, float, float]]:
    s = (status or "").strip().lower()
    if s in {"cancelado", "cancelada", "desistiu", "recusado"}:
        return "COMPROVANTE DE EXAME DE SANGUE CANCELADO", _RED
    if s in {"realizado", "realizada", "coletado", "concluido", "concluida", "compareceu"}:
        return "COMPROVANTE DE COLETA DE EXAMES DE SANGUE", _TEAL
    if s in {"na_fila", "aguardando", "pendente", "fila"}:
        return "COMPROVANTE DE INCLUSÃO NA FILA DE EXAMES DE SANGUE", _TEAL
    return "COMPROVANTE OFICIAL DE AGENDAMENTO DE EXAMES DE SANGUE", _TEAL


def _status_label(status: str | None) -> str:
    s = (status or "").strip().lower()
    mapa = {
        "na_fila": "Na Fila (Aguardando)",
        "aguardando": "Na Fila (Aguardando)",
        "pendente": "Pendente na Fila",
        "fila": "Na Fila (Aguardando)",
        "agendado": "Agendado",
        "recepcionado": "Recepcionado",
        "realizado": "Realizado",
        "coletado": "Coletado",
        "concluido": "Concluído",
        "cancelado": "Cancelado",
        "desistiu": "Cancelado (Desistência)",
        "recusado": "Cancelado / Recusado",
        "faltou": "Faltou",
    }
    return mapa.get(s, (status or "Agendado").strip() or "Agendado")


class _Pdf:
    """Mini canvas PDF com quebra de página, caixas, tabela e QR Code."""

    def __init__(self) -> None:
        self.paginas: list[list[str]] = []
        self.cmds: list[str] = []
        self.y = A4_ALTURA - MARGEM

    # ---------- primitivas ----------
    def _num(self, n: float) -> str:
        return f"{n:.2f}".rstrip("0").rstrip(".")

    def _cor(self, cor: tuple[float, float, float], stroke: bool = False) -> str:
        op = "RG" if stroke else "rg"
        return f"{self._num(cor[0])} {self._num(cor[1])} {self._num(cor[2])} {op}"

    def _largura_texto(self, texto: str, size: float, bold: bool = False) -> float:
        # Estimativa suficiente para centralizar/limitar linhas no PDF.
        return len(texto or "") * size * (0.54 if bold else 0.50)

    def texto(
        self,
        x: float,
        y: float,
        texto: str,
        size: float = 9,
        bold: bool = False,
        cor: tuple[float, float, float] = _INK,
        align: str = "left",
    ) -> None:
        texto = str(texto or "")
        if align == "center":
            x -= self._largura_texto(texto, size, bold) / 2
        elif align == "right":
            x -= self._largura_texto(texto, size, bold)
        fonte = "F2" if bold else "F1"
        self.cmds.append(self._cor(cor))
        self.cmds.append(
            f"BT /{fonte} {self._num(size)} Tf {self._num(x)} {self._num(y)} Td "
            f"({_pdf_escape(texto)}) Tj ET"
        )

    def retangulo(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        fill: tuple[float, float, float] | None = None,
        stroke: tuple[float, float, float] | None = None,
        linha: float = 0.7,
    ) -> None:
        if fill is not None:
            self.cmds.append(self._cor(fill))
        if stroke is not None:
            self.cmds.append(self._cor(stroke, stroke=True))
            self.cmds.append(f"{self._num(linha)} w")
        op = "B" if fill is not None and stroke is not None else ("f" if fill is not None else "S")
        self.cmds.append(
            f"{self._num(x)} {self._num(y)} {self._num(w)} {self._num(h)} re {op}"
        )

    def linha(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        cor: tuple[float, float, float] = _BORDER,
        espessura: float = 0.7,
    ) -> None:
        self.cmds.append(self._cor(cor, stroke=True))
        self.cmds.append(f"{self._num(espessura)} w")
        self.cmds.append(
            f"{self._num(x1)} {self._num(y1)} m {self._num(x2)} {self._num(y2)} l S"
        )

    def quebra(self, altura: float) -> None:
        if self.y - altura < 55:
            self.nova_pagina(continuacao=True)

    def nova_pagina(self, continuacao: bool = False) -> None:
        self.paginas.append(self.cmds)
        self.cmds = []
        self.y = A4_ALTURA - MARGEM
        if continuacao:
            self.texto(MARGEM, self.y - 2, "COMPROVANTE DE EXAMES DE SANGUE", 9, True, _TEAL)
            self.texto(A4_LARGURA - MARGEM, self.y - 2, "continuação", 7.5, False, _MUTED, "right")
            self.y -= 14
            self.linha(MARGEM, self.y, A4_LARGURA - MARGEM, self.y)
            self.y -= 14

    def wrap(self, texto: str, largura: float, size: float, bold: bool = False) -> list[str]:
        texto = re.sub(r"\s+", " ", str(texto or "")).strip()
        if not texto:
            return [""]
        max_chars = max(8, int(largura / (size * (0.54 if bold else 0.50))))
        palavras = texto.split(" ")
        linhas: list[str] = []
        atual = ""
        for palavra in palavras:
            tentativa = f"{atual} {palavra}".strip()
            if len(tentativa) <= max_chars:
                atual = tentativa
            else:
                if atual:
                    linhas.append(atual)
                atual = palavra
        if atual:
            linhas.append(atual)
        return linhas or [""]

    def paragrafo(
        self,
        texto: str,
        x: float,
        largura: float,
        size: float = 8,
        bold: bool = False,
        cor: tuple[float, float, float] = _INK,
        entrelinha: float | None = None,
    ) -> None:
        entrelinha = entrelinha or (size + 3.2)
        for linha in self.wrap(texto, largura, size, bold):
            self.quebra(entrelinha)
            self.y -= entrelinha
            self.texto(x, self.y, linha, size, bold, cor)

    def qr_code(self, x: float, y: float, tamanho: float, url: str) -> None:
        self.retangulo(x, y, tamanho, tamanho, _WHITE, _BORDER, 0.6)
        if not url or segno is None:
            self.texto(x + tamanho / 2, y + tamanho / 2, "QR", 7, True, _MUTED, "center")
            return
        try:
            qr = segno.make(url, error="m")
            matriz = qr.matrix
        except Exception:
            return
        quiet = 2
        modulos = len(matriz) + quiet * 2
        passo = tamanho / modulos
        for r, linha in enumerate(matriz):
            for c, valor in enumerate(linha):
                if valor:
                    self.retangulo(
                        x + (c + quiet) * passo,
                        y + tamanho - (r + quiet + 1) * passo,
                        passo,
                        passo,
                        _INK,
                    )

    # ---------- documento ----------
    def cabecalho(self, dados: dict, primeira: bool = True) -> None:
        if primeira:
            self.texto(
                A4_LARGURA / 2,
                self.y - 4,
                "REPÚBLICA FEDERATIVA DO BRASIL · SISTEMA ÚNICO DE SAÚDE (SUS)",
                6.8,
                True,
                _MUTED,
                "center",
            )
            self.y -= 20
            self.texto(
                A4_LARGURA / 2,
                self.y,
                "PREFEITURA MUNICIPAL DE GUAPÉ",
                15,
                True,
                _INK,
                "center",
            )
            self.y -= 16
            self.texto(
                A4_LARGURA / 2,
                self.y,
                "SECRETARIA MUNICIPAL DE SAÚDE · SETOR DE LABORATÓRIO E EXAMES DE SANGUE",
                7.6,
                True,
                _TEAL,
                "center",
            )
            self.y -= 18

            titulo, cor = _status_titulo(dados.get("status"))
            largura_titulo = min(470, self._largura_texto(titulo, 9, True) + 28)
            self.retangulo(
                (A4_LARGURA - largura_titulo) / 2,
                self.y - 6,
                largura_titulo,
                20,
                _SAND,
                _BORDER,
            )
            self.texto(A4_LARGURA / 2, self.y, titulo, 8.6, True, cor, "center")
            self.y -= 24
        else:
            self.texto(MARGEM, self.y - 2, "COMPROVANTE DE EXAMES DE SANGUE", 9, True, _TEAL)
            self.y -= 14

    def bloco_protocolo(self, dados: dict) -> None:
        altura = 54
        self.quebra(altura + 8)
        y0 = self.y - altura
        self.retangulo(MARGEM, y0, A4_LARGURA - 2 * MARGEM, altura, _SAND, _BORDER)
        x = MARGEM + 10
        protocolo = dados.get("protocolo") or dados.get("pedido") or "—"
        self.texto(x, y0 + altura - 16, "Número do Pedido:", 7, False, _MUTED)
        self.texto(x + 78, y0 + altura - 17, protocolo, 10.5, True, _INK)
        situacao = _status_label(dados.get("status"))
        self.texto(x, y0 + 17, "Situação:", 7, False, _MUTED)
        self.texto(x + 40, y0 + 17, situacao, 8, True, _TEAL if situacao != "Cancelado" else _RED)
        self.texto(x, y0 + 6, f"Emitido em: {_fmt_data_hora(dados.get('emitido_em'))}", 7, False, _MUTED)
        lote = (dados.get("lote_codigo") or "").strip()
        if lote:
            self.texto(x + 220, y0 + 17, f"Lote: {lote}", 7.5, True, _MUTED)
        qr_url = dados.get("qr_url") or dados.get("public_url") or ""
        if not qr_url and dados.get("public_token"):
            base = (
                dados.get("base_url")
                or os.getenv("APP_URL")
                or "https://sigsm.duckdns.org"
            ).rstrip("/")
            token = urllib.parse.quote(str(dados["public_token"]))
            qr_url = f"{base}/acompanhar/{token}"
        if qr_url:
            tam = 44
            qx = A4_LARGURA - MARGEM - tam - 8
            self.qr_code(qx, y0 + 5, tam, str(qr_url))
        self.y = y0 - 10

    def bloco_paciente(self, dados: dict) -> None:
        endereco = str(dados.get("paciente_endereco") or "").strip()
        x = MARGEM + 10
        largura = A4_LARGURA - 2 * MARGEM - 20
        linhas_endereco = self.wrap(f"Endereço: {endereco}", largura, 7) if endereco else []
        altura = 78 + len(linhas_endereco) * 11
        self.quebra(altura + 8)
        y0 = self.y - altura
        self.retangulo(MARGEM, y0, A4_LARGURA - 2 * MARGEM, altura, None, _BORDER)
        self.texto(MARGEM + 10, y0 + altura - 14, "IDENTIFICAÇÃO DO PACIENTE", 7.4, True, _TEAL)
        self.texto(x, y0 + altura - 30, "Nome Completo", 6.4, False, _MUTED)
        self.texto(x, y0 + altura - 42, dados.get("paciente_nome") or "—", 9.5, True, _INK)
        col = largura / 4
        campos = [
            ("CPF", dados.get("paciente_cpf") or "—"),
            ("Cartão SUS (CNS)", dados.get("paciente_cns") or "—"),
            ("Prontuário", dados.get("paciente_prontuario") or "—"),
            ("Data de Nascimento", _fmt_data(dados.get("paciente_nascimento") or dados.get("paciente_data_nascimento"))),
        ]
        desloc_end = len(linhas_endereco) * 11
        for i, (rotulo, valor) in enumerate(campos):
            cx = x + i * col
            self.texto(cx, y0 + 27 + desloc_end, rotulo, 6.2, False, _MUTED)
            self.texto(cx, y0 + 15 + desloc_end, str(valor), 8, False, _INK)
        for j, linha_end in enumerate(linhas_endereco):
            self.texto(x, y0 + 16 + desloc_end - 11 - j * 11, linha_end, 7, False, _INK)
        unidade = dados.get("unidade_psf") or dados.get("unidade_nome") or "Secretaria de Saúde"
        medico = (dados.get("medico_solicitante") or "").strip()
        self.texto(x, y0 + 5, f"Unidade Solicitante / Profissional: {unidade}" + (f" · Dr(a). {medico}" if medico else ""), 7, False, _INK)
        self.y = y0 - 10

    def bloco_coleta(self, dados: dict) -> None:
        altura = 50
        self.quebra(altura + 8)
        y0 = self.y - altura
        self.retangulo(MARGEM, y0, A4_LARGURA - 2 * MARGEM, altura, None, _BORDER)
        self.texto(MARGEM + 10, y0 + altura - 14, "LOCAL E DATA DA COLETA", 7.4, True, _TEAL)
        largura = (A4_LARGURA - 2 * MARGEM - 20) / 3
        x = MARGEM + 10
        campos = [
            ("Data do Exame", _fmt_data(dados.get("data_agendada"))),
            ("Horário de Coleta", dados.get("hora_agendada") or "07:00"),
            ("Laboratório Conveniado", dados.get("laboratorio_nome") or "Laboratório Municipal"),
        ]
        for i, (rotulo, valor) in enumerate(campos):
            cx = x + i * largura
            self.texto(cx, y0 + 22, rotulo, 6.2, False, _MUTED)
            self.texto(cx, y0 + 10, str(valor), 8, True, _INK if i < 2 else _TEAL)
        self.y = y0 - 10

    def bloco_exames(self, dados: dict) -> None:
        itens = dados.get("itens") or dados.get("exames") or []
        self.quebra(44)
        self.texto(MARGEM, self.y, f"PROCEDIMENTOS / EXAMES SOLICITADOS ({len(itens)})", 7.6, True, _TEAL)
        self.y -= 8
        x0 = MARGEM
        largura = A4_LARGURA - 2 * MARGEM
        col_cod = 82
        col_qtd = 30
        col_desc = largura - col_cod - col_qtd
        # cabeçalho
        self.retangulo(x0, self.y - 15, largura, 15, _SAND, _BORDER)
        self.texto(x0 + 6, self.y - 11, "Código SIGTAP", 6.5, True, _MUTED)
        self.texto(x0 + col_cod + 6, self.y - 11, "Procedimento / Exame", 6.5, True, _MUTED)
        self.texto(x0 + col_cod + col_desc + col_qtd / 2, self.y - 11, "Qtd", 6.5, True, _MUTED, "center")
        self.y -= 15

        for idx, item in enumerate(itens):
            codigo = str(item.get("codigo") or item.get("procedimento_codigo") or "—")
            descricao = str(item.get("descricao") or item.get("procedimento_descricao") or "—")
            qtd = int(item.get("quantidade") or 1)
            linhas = self.wrap(descricao, col_desc - 10, 7.4)
            altura = max(15, 8 + len(linhas) * 8.6)
            self.quebra(altura)
            y0 = self.y - altura
            if idx % 2 == 1:
                self.retangulo(x0, y0, largura, altura, (0.995, 0.99, 0.98), None)
            self.linha(x0, y0, x0 + largura, y0)
            self.texto(x0 + 6, y0 + altura - 10, codigo, 7.2, False, _MUTED)
            for j, linha in enumerate(linhas):
                self.texto(x0 + col_cod + 6, y0 + altura - 10 - j * 8.6, linha, 7.4, False, _INK)
            self.texto(x0 + col_cod + col_desc + col_qtd / 2, y0 + altura - 10, str(qtd), 7.6, True, _INK, "center")
            self.y = y0
        self.linha(x0, self.y, x0 + largura, self.y)
        self.y -= 10

    def bloco_preparo(self, dados: dict) -> None:
        instrucoes = [str(x).strip() for x in (dados.get("preparo_instrucoes") or []) if str(x).strip()]
        jejum = (dados.get("jejum_horas") or "").strip()
        if not instrucoes and not jejum:
            return
        self.quebra(40)
        self.texto(MARGEM, self.y, "INSTRUÇÕES DE PREPARO E JEJUM CLÍNICO", 7.6, True, (0.55, 0.35, 0.05))
        self.y -= 12
        if jejum:
            self.paragrafo(f"Jejum: {jejum}", MARGEM + 6, A4_LARGURA - 2 * MARGEM - 12, 7.6, True, _INK)
        for item in instrucoes:
            self.paragrafo(f"- {item}", MARGEM + 6, A4_LARGURA - 2 * MARGEM - 12, 7.4, False, _INK)
        self.y -= 4

    def rodape(self, dados: dict) -> None:
        if self.y < 90:
            self.nova_pagina(continuacao=True)
        self.y = max(self.y, 92)
        self.linha(MARGEM, self.y, A4_LARGURA - MARGEM, self.y)
        self.y -= 26
        meio = A4_LARGURA / 2
        self.linha(MARGEM + 20, self.y, meio - 20, self.y, _MUTED, 0.6)
        self.linha(meio + 20, self.y, A4_LARGURA - MARGEM - 20, self.y, _MUTED, 0.6)
        self.texto((MARGEM + meio) / 2, self.y - 9, "Assinatura do Paciente / Responsável", 6.8, False, _MUTED, "center")
        self.texto((meio + A4_LARGURA - MARGEM) / 2, self.y - 9, "Secretaria Municipal de Saúde / Carimbo", 6.8, False, _MUTED, "center")
        self.texto(
            A4_LARGURA / 2,
            self.y - 24,
            f"Documento gerado pelo Sistema Municipal de Regulação de Saúde de Guapé em {_fmt_data_hora(dados.get('emitido_em'))}.",
            6.2,
            False,
            _MUTED,
            "center",
        )

    def finalizar(self) -> bytes:
        self.paginas.append(self.cmds)
        objetos: list[str | bytes] = [
            "<< /Type /Catalog /Pages 2 0 R >>",
            "",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        ]
        kids: list[str] = []
        for indice, cmds in enumerate(self.paginas):
            page_id = 5 + indice * 2
            content_id = page_id + 1
            kids.append(f"{page_id} 0 R")
            stream = "\n".join(cmds).encode("latin-1", "replace")
            objetos.append(
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {A4_LARGURA:.2f} {A4_ALTURA:.2f}] "
                f"/Contents {content_id} 0 R /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>"
            )
            objetos.append(
                f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")
                + stream
                + b"\nendstream"
            )
        objetos[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"

        saida = b"%PDF-1.4\n"
        offsets: list[int] = []
        for numero, obj in enumerate(objetos, start=1):
            offsets.append(len(saida))
            if isinstance(obj, bytes):
                saida += f"{numero} 0 obj\n".encode("ascii") + obj + b"\nendobj\n"
            else:
                saida += f"{numero} 0 obj\n{obj}\nendobj\n".encode("latin-1", "replace")
        xref = len(saida)
        saida += b"xref\n"
        saida += f"0 {len(objetos) + 1}\n".encode("ascii")
        saida += b"0000000000 65535 f \n"
        for offset in offsets:
            saida += f"{offset:010d} 00000 n \n".encode("ascii")
        saida += (
            f"trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n"
        ).encode("ascii")
        return saida


def gerar_pdf_comprovante_oficial(dados: dict[str, Any]) -> bytes:
    """Gera o comprovante oficial em A4 no padrão visual do sistema."""
    pdf = _Pdf()
    pdf.cabecalho(dados)
    pdf.bloco_protocolo(dados)
    pdf.bloco_paciente(dados)
    pdf.bloco_coleta(dados)
    pdf.bloco_exames(dados)
    pdf.bloco_preparo(dados)
    pdf.rodape(dados)
    return pdf.finalizar()


def gerar_zip_comprovantes_por_psf(itens: Iterable[dict[str, Any]]) -> bytes:
    """Compacta um PDF oficial por paciente em pastas ``por_psf/<slug>``."""
    import zipfile

    from app.services.lab_comprovantes_lote_service import slug_psf, _nome_arquivo_pessoa

    buf = io.BytesIO()
    slugs_por_unidade: dict[tuple, str] = {}
    slugs_usados: set[str] = set()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in itens:
            unidade = (
                item.get("unidade_psf")
                or item.get("unidade_nome")
                or "Secretaria de Saúde"
            )
            chave_unidade = (item.get("unidade_id"), str(unidade).strip().casefold())
            slug = slugs_por_unidade.get(chave_unidade)
            if slug is None:
                slug_base = slug_psf(str(unidade), item.get("unidade_id"))
                slug = slug_base
                contador = 2
                while slug in slugs_usados:
                    slug = f"{slug_base}-{contador}"
                    contador += 1
                slugs_usados.add(slug)
                slugs_por_unidade[chave_unidade] = slug

            protocolo = item.get("protocolo") or item.get("pedido") or f"pedido_{item.get('paciente_id', 0)}"
            nome = item.get("paciente_nome") or f"paciente_{item.get('paciente_id', 0)}"
            nome_arquivo = f"{_nome_arquivo_pessoa(str(protocolo), 'pedido')}_{_nome_arquivo_pessoa(str(nome), 'paciente')}.pdf"
            zf.writestr(
                f"por_psf/{slug}/comprovantes/{nome_arquivo}",
                gerar_pdf_comprovante_oficial(dict(item)),
            )
    return buf.getvalue()
