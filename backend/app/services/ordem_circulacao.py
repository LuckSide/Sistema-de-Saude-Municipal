"""Ordem de Circulação de Veículos e Prestação de Contas de Viagem (.docx).

Reproduz o modelo oficial da Secretaria como uma ÚNICA tabela (8 colunas,
células mescladas, alturas fixas e sombreamentos do modelo original):

- Linha 0: identificação do município (prefeitura/estado) + título + brasão
  flutuante. Os dados vêm das Configurações da instalação, nunca do código.
- Linhas 1-14: motorista/departamento e 3 blocos de viagem (viagem dobrada).
- Linhas 15-26: despesas de viagem, vistos/conferência e empenhos.
- Linhas 27-43: intercorrências e relação de passageiros por viagem.
"""

from __future__ import annotations

import base64
import binascii
import re
from io import BytesIO

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Emu, Pt, Twips

MAX_VIAGENS = 3
TITULO = "ORDEM DE CIRCULAÇÃO DE VEÍCULOS E PRESTAÇÃO DE CONTAS DE VIAGEM"

# Grade do modelo oficial (twips): 8 colunas.
GRID = [457, 2135, 2125, 1971, 2135, 90, 871, 1356]
LARGURA_TOTAL = sum(GRID)  # 11140

# Alturas das linhas (twips), compactadas em relação ao modelo em papel:
# linhas mais baixas entre os campos, como no modelo base impresso, para o
# documento caber em uma página sem faixas vazias grandes entre os blocos.
ALTURAS = [
    660, 300,  # cabeçalho, motorista
    230, 220, 120, 70, 230,        # bloco 1 (5 linhas)
    230, 190, 120, 260,            # bloco 2 (4 linhas)
    230, 190, 120, 260,            # bloco 3 (4 linhas)
    300, 260, 260, 260, 260, 260, 260,  # despesas cabeçalho + 6
    210, 30, 180, 30, 290,         # táxi, outros, total
    180, 180,  # intercorrências, título passageiros
    250,       # cabeçalho passageiros
]

UF_PARA_ESTADO = {
    "AC": "ACRE", "AL": "ALAGOAS", "AP": "AMAPÁ", "AM": "AMAZONAS", "BA": "BAHIA",
    "CE": "CEARÁ", "DF": "DISTRITO FEDERAL", "ES": "ESPÍRITO SANTO", "GO": "GOIÁS",
    "MA": "MARANHÃO", "MT": "MATO GROSSO", "MS": "MATO GROSSO DO SUL",
    "MG": "MINAS GERAIS", "PA": "PARÁ", "PB": "PARAÍBA", "PR": "PARANÁ",
    "PE": "PERNAMBUCO", "PI": "PIAUÍ", "RJ": "RIO DE JANEIRO",
    "RN": "RIO GRANDE DO NORTE", "RS": "RIO GRANDE DO SUL", "RO": "RONDÔNIA",
    "RR": "RORAIMA", "SC": "SANTA CATARINA", "SP": "SÃO PAULO",
    "SE": "SERGIPE", "TO": "TOCANTINS",
}

DESPESAS = [
    ("DIÁRIA DO MOTORISTA – ALIMENTAÇÃO (PLANEJADA)", "MOTORISTA / FAVORECIDO"),
    ("COMPLEMENTAÇÃO DE DIÁRIA – ALIMENTAÇÃO (EXTRAORDINÁRIA)", "ASS./ MATRÍCULA:"),
    ("HOSPEDAGEM", "CHEFE DO DEPARTAMENTO:"),
    ("COMBUSTÍVEL", "ASS./ MATRÍCULA:"),
    ("PEÇAS", "SECRETÁRIA MUNICIPAL"),
    ("SERVIÇOS", "ASS./ MATRÍCULA:"),
]


def _decodificar_imagem(fonte: str) -> bytes | None:
    """Aceita data:image/...;base64,... ou caminho local; devolve os bytes."""
    fonte = (fonte or "").strip()
    if not fonte:
        return None
    if fonte.startswith("data:image/"):
        try:
            _, _, b64 = fonte.partition(",")
            dados = base64.b64decode(b64, validate=False)
            return dados or None
        except (binascii.Error, ValueError):
            return None
    if fonte.startswith(("http://", "https://")):
        return None
    try:
        with open(fonte, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def _data_br(iso: str) -> str:
    s = (iso or "")[:10]
    return f"{s[8:10]}/{s[5:7]}/{s[0:4]}" if len(s) == 10 and s[4] == "-" else (iso or "")


def _nasc_br(iso: str) -> str:
    return _data_br(iso) if (iso or "").strip() else ""


# ---------------------------------------------------------------------------
# Construção XML das células/linhas da tabela
# ---------------------------------------------------------------------------
def _tc(
    span: int,
    width: int,
    text: str = "",
    *,
    vmerge: str | None = None,
    shade: str | None = None,
    valign: str | None = None,
    align: str | None = None,
    bold: bool = True,
    size: int = 13,
    font: str | None = None,
    spacing: int | None = None,
    bottom_border: int | None = None,
    center_vertical: bool = True,
):
    tc = OxmlElement("w:tc")
    tc_pr = OxmlElement("w:tcPr")
    tc_w = OxmlElement("w:tcW")
    tc_w.set(qn("w:w"), str(width))
    tc_w.set(qn("w:type"), "dxa")
    tc_pr.append(tc_w)
    if span > 1:
        gs = OxmlElement("w:gridSpan")
        gs.set(qn("w:val"), str(span))
        tc_pr.append(gs)
    if vmerge == "restart":
        vm = OxmlElement("w:vMerge")
        vm.set(qn("w:val"), "restart")
        tc_pr.append(vm)
    elif vmerge == "continue":
        vm = OxmlElement("w:vMerge")
        tc_pr.append(vm)
    if bottom_border:
        borders = OxmlElement("w:tcBorders")
        bottom = OxmlElement("w:bottom")
        bottom.set(qn("w:val"), "single")
        bottom.set(qn("w:sz"), str(bottom_border))
        bottom.set(qn("w:space"), "0")
        bottom.set(qn("w:color"), "000000")
        borders.append(bottom)
        tc_pr.append(borders)
    if shade:
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), shade)
        tc_pr.append(shd)
    if valign or center_vertical:
        va = OxmlElement("w:vAlign")
        va.set(qn("w:val"), valign or "center")
        tc_pr.append(va)
    tc.append(tc_pr)

    p = OxmlElement("w:p")
    p_pr = OxmlElement("w:pPr")
    if align:
        jc = OxmlElement("w:jc")
        jc.set(qn("w:val"), align)
        p_pr.append(jc)
    # Sem espaçamento extra do parágrafo: a altura da linha é a do modelo,
    # sem faixas vazias entre os campos.
    spacing_p = OxmlElement("w:spacing")
    spacing_p.set(qn("w:before"), "0")
    spacing_p.set(qn("w:after"), "0")
    p_pr.append(spacing_p)
    p.append(p_pr)
    if text:
        r = OxmlElement("w:r")
        r_pr = OxmlElement("w:rPr")
        if font:
            rf = OxmlElement("w:rFonts")
            rf.set(qn("w:ascii"), font)
            rf.set(qn("w:hAnsi"), font)
            r_pr.append(rf)
        if bold:
            r_pr.append(OxmlElement("w:b"))
        if spacing:
            sp = OxmlElement("w:spacing")
            sp.set(qn("w:val"), str(spacing))
            r_pr.append(sp)
        sz = OxmlElement("w:sz")
        sz.set(qn("w:val"), str(size))
        r_pr.append(sz)
        szcs = OxmlElement("w:szCs")
        szcs.set(qn("w:val"), str(size))
        r_pr.append(szcs)
        r.append(r_pr)
        t = OxmlElement("w:t")
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        t.text = text
        r.append(t)
        p.append(r)
    tc.append(p)
    return tc


def _para_vertical(
    runs: list[tuple[str, dict]],
    *,
    jc: str | None = None,
    before: int | None = None,
    line: int | None = None,
    line_rule: str | None = None,
    ind_left: int | None = None,
    ind_right: int | None = None,
    ind_hanging: int | None = None,
):
    """Parágrafo da célula vertical VIAGEM, com recuos/espaçamentos do modelo."""
    par = OxmlElement("w:p")
    p_pr = OxmlElement("w:pPr")
    if before is not None or line is not None:
        spacing = OxmlElement("w:spacing")
        if before is not None:
            spacing.set(qn("w:before"), str(before))
        if line is not None:
            spacing.set(qn("w:line"), str(line))
        if line_rule:
            spacing.set(qn("w:lineRule"), line_rule)
        p_pr.append(spacing)
    if ind_left is not None or ind_right is not None or ind_hanging is not None:
        ind = OxmlElement("w:ind")
        if ind_left is not None:
            ind.set(qn("w:left"), str(ind_left))
        if ind_right is not None:
            ind.set(qn("w:right"), str(ind_right))
        if ind_hanging is not None:
            ind.set(qn("w:hanging"), str(ind_hanging))
        p_pr.append(ind)
    if jc:
        jc_el = OxmlElement("w:jc")
        jc_el.set(qn("w:val"), jc)
        p_pr.append(jc_el)
    p_pr.append(_run_props(bold=True, size=12))
    par.append(p_pr)
    for texto, opts in runs:
        par.append(_run_xml_vertical(texto, **opts))
    return par


def _run_xml_vertical(texto: str, *, size: int = 12, spacing: int | None = None,
                      position: int | None = None):
    r = OxmlElement("w:r")
    r_pr = OxmlElement("w:rPr")
    r_pr.append(OxmlElement("w:b"))
    if spacing is not None:
        sp = OxmlElement("w:spacing")
        sp.set(qn("w:val"), str(spacing))
        r_pr.append(sp)
    if position is not None:
        pos = OxmlElement("w:position")
        pos.set(qn("w:val"), str(position))
        r_pr.append(pos)
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), str(size))
    r_pr.append(sz)
    r.append(r_pr)
    t = OxmlElement("w:t")
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t.text = texto
    r.append(t)
    return r


def _tc_vertical(paragrafos: list | None, *, vmerge: str | None,
                 top_single: bool, bottom_single: bool):
    """Célula da coluna VIAGEM (457 twips) com as bordas do modelo."""
    tc = OxmlElement("w:tc")
    tc_pr = OxmlElement("w:tcPr")
    tc_w = OxmlElement("w:tcW")
    tc_w.set(qn("w:w"), str(GRID[0]))
    tc_w.set(qn("w:type"), "dxa")
    tc_pr.append(tc_w)
    if vmerge == "restart":
        vm = OxmlElement("w:vMerge")
        vm.set(qn("w:val"), "restart")
        tc_pr.append(vm)
    elif vmerge == "continue":
        tc_pr.append(OxmlElement("w:vMerge"))
    borders = OxmlElement("w:tcBorders")
    for nome, single in (("top", top_single), ("bottom", bottom_single)):
        el = OxmlElement(f"w:{nome}")
        if single:
            el.set(qn("w:val"), "single")
            el.set(qn("w:sz"), "6")
            el.set(qn("w:space"), "0")
            el.set(qn("w:color"), "000000")
        else:
            el.set(qn("w:val"), "nil")
        borders.append(el)
    right = OxmlElement("w:right")
    right.set(qn("w:val"), "nil")
    borders.append(right)
    tc_pr.append(borders)
    tc.append(tc_pr)
    if paragrafos:
        for par in paragrafos:
            tc.append(par)
    else:
        # Célula de continuação vazia (parágrafo mínimo, como no modelo).
        par = OxmlElement("w:p")
        p_pr = OxmlElement("w:pPr")
        p_pr.append(_run_props(bold=False, size=2))
        par.append(p_pr)
        tc.append(par)
    return tc


def _para_letra(letra: str, *, line: int | None = None, before: int | None = None,
                ind_left: int = 282, jc: str | None = None, ind_right: int | None = None,
                ind_hanging: int | None = None):
    return _para_vertical(
        [(letra, {"spacing": -10})],
        jc=jc,
        before=before,
        line=line,
        line_rule=("exact" if line else None),
        ind_left=ind_left,
        ind_right=ind_right,
        ind_hanging=ind_hanging,
    )


def _celulas_verticais_bloco1(numero: int) -> list:
    """Coluna '1ª VIAGEM' do bloco 1: letras empilhadas nos segmentos do modelo.

    Leitura de cima para baixo: 1ª / V / I (segmento A), A / G (segmento B),
    E / M (segmento C).
    """
    digito = str(numero)
    seg_a = [
        _para_vertical(
            [
                (digito, {"size": 17, "position": 1}),
                ("\u00aa", {"size": 17, "position": -3}),
            ],
            before=60, line=172, line_rule="exact", ind_left=102,
        ),
        _para_letra("V", line=160, ind_left=316, ind_right=68, ind_hanging=24, jc="right"),
        _para_letra("I", line=160, ind_left=316, ind_right=68, ind_hanging=24, jc="right"),
    ]
    seg_b = [
        _para_letra("A", line=178, ind_left=119),
        _para_letra("G", line=107, ind_left=292),
    ]
    seg_c = [
        _para_letra("E", before=27, ind_left=282),
        _para_letra("M", ind_left=282),
    ]
    return [
        _tc_vertical(seg_a, vmerge="restart", top_single=True, bottom_single=False),
        _tc_vertical(None, vmerge="continue", top_single=False, bottom_single=False),
        _tc_vertical(seg_b, vmerge="restart", top_single=False, bottom_single=False),
        _tc_vertical(None, vmerge="continue", top_single=False, bottom_single=False),
        _tc_vertical(seg_c, vmerge=None, top_single=False, bottom_single=True),
    ]


def _celulas_verticais_bloco_curto(numero: int) -> list:
    """Coluna '2ª/3ª VIAGEM': número e V/I no segmento de cima; A/G/E/M abaixo."""
    digito = str(numero)
    seg_a = [
        _para_vertical(
            [
                (digito, {"size": 17, "position": 1}),
                ("\u00aa", {"size": 17, "position": -3}),
            ],
            before=40, line=156, line_rule="exact", ind_left=102,
        ),
        _para_letra("V", line=160, ind_left=316, ind_right=68, ind_hanging=24, jc="right"),
        _para_letra("I", line=160, ind_left=316, ind_right=68, ind_hanging=24, jc="right"),
    ]
    seg_b = [
        _para_vertical(
            [
                ("A", {"spacing": -10}),
                (" ", {"spacing": 40}),
                ("G", {"spacing": -10}),
                (" ", {"spacing": 40}),
                ("E", {"spacing": -10}),
                (" ", {"spacing": 40}),
                ("M", {"spacing": -10}),
            ],
            jc="both", before=2, line=166, line_rule="exact",
            ind_left=282, ind_right=58, ind_hanging=164,
        ),
    ]
    return [
        _tc_vertical(seg_a, vmerge="restart", top_single=True, bottom_single=False),
        _tc_vertical(None, vmerge="continue", top_single=False, bottom_single=False),
        _tc_vertical(seg_b, vmerge="restart", top_single=False, bottom_single=True),
        _tc_vertical(None, vmerge="continue", top_single=False, bottom_single=True),
    ]


def _tr(height: int, cells: list) -> object:
    tr = OxmlElement("w:tr")
    tr_pr = OxmlElement("w:trPr")
    h = OxmlElement("w:trHeight")
    h.set(qn("w:val"), str(height))
    tr_pr.append(h)
    tr.append(tr_pr)
    for cell in cells:
        tr.append(cell)
    return tr


def _largura(start_col: int, span: int) -> int:
    return sum(GRID[start_col : start_col + span])


def _linha_simples(
    specs: list[tuple[int, str]],
    *,
    height: int,
    bold: bool = True,
    size: int = 13,
    shade: str | None = None,
    align_by: dict[int, str] | None = None,
    vmerge: list[str | None] | None = None,
    text_size_by: dict[int, int] | None = None,
    font: str | None = None,
    spacing: int | None = None,
    first_cell=None,
):
    """Monta uma linha a partir de [(span, texto), ...] preenchendo a grade."""
    cells = []
    col = 0
    for i, (span, text) in enumerate(specs):
        if i == 0 and first_cell is not None:
            cells.append(first_cell)
            col += span
            continue
        cells.append(
            _tc(
                span,
                _largura(col, span),
                text,
                vmerge=(vmerge[i] if vmerge else None),
                shade=shade,
                align=(align_by or {}).get(i),
                bold=bold,
                size=(text_size_by or {}).get(i, size),
                font=font,
                spacing=spacing,
            )
        )
        col += span
    return _tr(height, cells)


# ---------------------------------------------------------------------------
# Cabeçalho com brasão flutuante
# ---------------------------------------------------------------------------
def _anexar_brasao_flutuante(paragrafo, doc, brasao: bytes) -> None:
    """Insere o brasão ancorado à esquerda, atrás do texto (como no modelo)."""
    try:
        # Dimensões do modelo oficial (brasão levemente achatado como no Word).
        inline = doc.part.new_pic_inline(
            BytesIO(brasao), width=Emu(513715), height=Emu(509270)
        )
    except Exception:
        return
    children = list(inline)
    extent = None
    effect = None
    rest = []
    for ch in children:
        tag = ch.tag.split("}")[-1]
        if tag == "extent":
            extent = ch
        elif tag == "effectExtent":
            effect = ch
        else:
            rest.append(ch)

    anchor = OxmlElement("wp:anchor")
    for k, v in (
        ("distT", "0"), ("distB", "0"), ("distL", "0"), ("distR", "0"),
        ("simplePos", "0"), ("relativeHeight", "487212544"), ("behindDoc", "1"),
        ("locked", "0"), ("layoutInCell", "1"), ("allowOverlap", "1"),
    ):
        anchor.set(k, v)

    simple_pos = OxmlElement("wp:simplePos")
    simple_pos.set("x", "0")
    simple_pos.set("y", "0")
    anchor.append(simple_pos)

    pos_h = OxmlElement("wp:positionH")
    pos_h.set("relativeFrom", "column")
    off_h = OxmlElement("wp:posOffset")
    off_h.text = "146304"
    pos_h.append(off_h)
    anchor.append(pos_h)

    pos_v = OxmlElement("wp:positionV")
    pos_v.set("relativeFrom", "paragraph")
    off_v = OxmlElement("wp:posOffset")
    off_v.text = "-235002"
    pos_v.append(off_v)
    anchor.append(pos_v)

    if extent is not None:
        anchor.append(extent)
    if effect is not None:
        anchor.append(effect)
    else:
        eff = OxmlElement("wp:effectExtent")
        for k in ("l", "t", "r", "b"):
            eff.set(k, "0")
        anchor.append(eff)
    anchor.append(OxmlElement("wp:wrapNone"))
    for ch in rest:
        anchor.append(ch)

    drawing = OxmlElement("w:drawing")
    drawing.append(anchor)
    run = OxmlElement("w:r")
    run.append(drawing)
    paragrafo.append(run)


def _run_props(*, bold=True, size=24, font=None, spacing=None):
    r_pr = OxmlElement("w:rPr")
    if font:
        rf = OxmlElement("w:rFonts")
        rf.set(qn("w:ascii"), font)
        rf.set(qn("w:hAnsi"), font)
        r_pr.append(rf)
    if bold:
        r_pr.append(OxmlElement("w:b"))
    if spacing:
        sp = OxmlElement("w:spacing")
        sp.set(qn("w:val"), str(spacing))
        r_pr.append(sp)
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), str(size))
    r_pr.append(sz)
    szcs = OxmlElement("w:szCs")
    szcs.set(qn("w:val"), str(size))
    r_pr.append(szcs)
    return r_pr


def _run_xml(text: str, *, bold=True, size=24, font=None, spacing=None):
    r = OxmlElement("w:r")
    r.append(_run_props(bold=bold, size=size, font=font, spacing=spacing))
    t = OxmlElement("w:t")
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t.text = text
    r.append(t)
    return r


# ---------------------------------------------------------------------------
# Geração do documento
# ---------------------------------------------------------------------------
def _configurar_pagina(doc) -> None:
    for secao in doc.sections:
        secao.page_width = Twips(11910)
        secao.page_height = Twips(16840)
        secao.top_margin = Twips(280)
        secao.bottom_margin = Twips(280)
        secao.left_margin = Twips(283)
        secao.right_margin = Twips(283)
    estilo = doc.styles["Normal"]
    estilo.paragraph_format.space_before = Pt(0)
    estilo.paragraph_format.space_after = Pt(0)


def _montar_tabela(doc, *, cabecalho: dict, motorista: str, departamento: str,
                   viagens: list[dict], passageiros: list[dict]):
    tbl = OxmlElement("w:tbl")
    tbl_pr = OxmlElement("w:tblPr")
    tbl_style = OxmlElement("w:tblStyle")
    tbl_style.set(qn("w:val"), "TableNormal")
    tbl_pr.append(tbl_style)
    tbl_w = OxmlElement("w:tblW")
    tbl_w.set(qn("w:w"), "0")
    tbl_w.set(qn("w:type"), "auto")
    tbl_pr.append(tbl_w)
    tbl_ind = OxmlElement("w:tblInd")
    tbl_ind.set(qn("w:w"), "83")
    tbl_ind.set(qn("w:type"), "dxa")
    tbl_pr.append(tbl_ind)
    # Margens internas verticais zeradas: sem respiro artificial entre linhas.
    cell_mar = OxmlElement("w:tblCellMar")
    for nome, valor in (("top", "0"), ("bottom", "0"), ("left", "80"), ("right", "80")):
        m_el = OxmlElement(f"w:{nome}")
        m_el.set(qn("w:w"), valor)
        m_el.set(qn("w:type"), "dxa")
        cell_mar.append(m_el)
    tbl_pr.append(cell_mar)
    bordas = OxmlElement("w:tblBorders")
    for nome in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{nome}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "12")
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), "000000")
        bordas.append(el)
    tbl_pr.append(bordas)
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tbl_pr.append(layout)
    tbl.append(tbl_pr)

    grid = OxmlElement("w:tblGrid")
    for w in GRID:
        gc = OxmlElement("w:gridCol")
        gc.set(qn("w:w"), str(w))
        grid.append(gc)
    tbl.append(grid)

    mostrar = bool(cabecalho.get("mostrar_cabecalho", True))
    prefeitura = (cabecalho.get("prefeitura") or "").strip()
    uf = (cabecalho.get("uf") or "").strip().upper()
    estado = (cabecalho.get("estado") or UF_PARA_ESTADO.get(uf, "") or uf).strip()
    brasao = cabecalho.get("brasao_bytes") if cabecalho.get("mostrar_brasao", True) else None

    # ---- Linha 0: cabeçalho --------------------------------------------
    tc0 = _tc(8, LARGURA_TOTAL, "", bottom_border=6, align="center", size=24)
    # Remove o parágrafo vazio criado por _tc e monta os parágrafos do modelo.
    for p in list(tc0.findall(qn("w:p"))):
        tc0.remove(p)

    p1 = OxmlElement("w:p")
    p1_pr = OxmlElement("w:pPr")
    tabs = OxmlElement("w:tabs")
    tab = OxmlElement("w:tab")
    tab.set(qn("w:val"), "left")
    tab.set(qn("w:pos"), "4738")
    tabs.append(tab)
    p1_pr.append(tabs)
    spacing_el = OxmlElement("w:spacing")
    spacing_el.set(qn("w:before"), "93")
    p1_pr.append(spacing_el)
    jc = OxmlElement("w:jc")
    jc.set(qn("w:val"), "center")
    p1_pr.append(jc)
    p1_pr.append(_run_props(bold=True, size=24))
    p1.append(p1_pr)
    if mostrar and (prefeitura or estado):
        if prefeitura:
            p1.append(_run_xml(prefeitura.upper(), size=24))
            if estado:
                r_tab = OxmlElement("w:r")
                r_tab.append(_run_props(size=24))
                r_tab.append(OxmlElement("w:tab"))
                p1.append(r_tab)
        if estado:
            p1.append(_run_xml(f"ESTADO DE {estado}".upper(), size=24))
    tc0.append(p1)

    p2 = OxmlElement("w:p")
    p2_pr = OxmlElement("w:pPr")
    sp2 = OxmlElement("w:spacing")
    sp2.set(qn("w:before"), "96")
    p2_pr.append(sp2)
    jc2 = OxmlElement("w:jc")
    jc2.set(qn("w:val"), "center")
    p2_pr.append(jc2)
    p2_pr.append(_run_props(bold=True, size=24))
    p2.append(p2_pr)
    if mostrar and brasao:
        _anexar_brasao_flutuante(p2, doc, brasao)
    p2.append(_run_xml(TITULO, size=24))
    tc0.append(p2)
    tbl.append(_tr(ALTURAS[0], [tc0]))

    # ---- Linha 1: motorista / departamento ------------------------------
    tbl.append(
        _linha_simples(
            [
                (3, f"MOTORISTA/FAVORECIDO: {motorista}".rstrip()),
                (1, ""),
                (4, f"DEPARTAMENTO: {departamento}".rstrip()),
            ],
            height=ALTURAS[1],
            spacing=-2,
        )
    )

    # ---- Blocos de viagem (linhas 2-14) ---------------------------------
    blocos = list(viagens)[:MAX_VIAGENS]
    while len(blocos) < MAX_VIAGENS:
        blocos.append({})

    v1, v2, v3 = blocos

    def bloco1(v: dict):
        col0 = _celulas_verticais_bloco1(1)
        linhas = [
            _linha_simples(
                [
                    (1, "V I1 A"),
                    (1, f"VEÍCULO:  {v.get('veiculo', '')}".rstrip()),
                    (1, ""),
                    (1, f"PLACA: {v.get('placa', '')}".rstrip()),
                    (4, f"DESTINO: {v.get('destino', '')}".rstrip()),
                ],
                height=ALTURAS[2],
                vmerge=["restart", "none", "none", "none", "none"],
                text_size_by={0: 12},
                spacing=-2,
                first_cell=col0[0],
            ),
            _linha_simples(
                [
                    (1, ""),
                    (1, f"DATA SAÍDA:  {_data_br(v.get('data_saida', ''))}".rstrip()),
                    (1, f"HORA SAÍDA: {v.get('hora_saida', '')}".rstrip()),
                    (1, f"KM INICIAL: {v.get('km_inicial', '')}".rstrip()),
                    (1, ""),
                    (3, f"HORAS VIAGEM: {v.get('horas_viagem', '')}".rstrip()),
                ],
                height=ALTURAS[3],
                vmerge=["continue", "restart", "restart", "restart", "restart", "restart"],
                spacing=-2,
                first_cell=col0[1],
            ),
            _linha_simples(
                [(1, ""), (1, ""), (1, ""), (1, ""), (1, ""), (3, "")],
                height=ALTURAS[4],
                vmerge=["restart", "continue", "continue", "continue", "continue", "continue"],
                spacing=-2,
                first_cell=col0[2],
            ),
            _linha_simples(
                [
                    (1, ""),
                    (1, f"DATA RETORNO:  {_data_br(v.get('data_retorno', ''))}".rstrip()),
                    (1, f"HORA RETORNO: {v.get('hora_retorno', '')}".rstrip()),
                    (1, f"KM FINAL: {v.get('km_final', '')}".rstrip()),
                    (1, ""),
                    (3, f"KM RODADO: {v.get('km_rodado', '')}".rstrip()),
                ],
                height=ALTURAS[5],
                vmerge=["continue", "restart", "restart", "restart", "restart", "restart"],
                spacing=-2,
                first_cell=col0[3],
            ),
            _linha_simples(
                [(1, ""), (1, ""), (1, ""), (1, ""), (1, ""), (3, "")],
                height=ALTURAS[6],
                vmerge=["none", "continue", "continue", "continue", "continue", "continue"],
                spacing=-2,
                first_cell=col0[4],
            ),
        ]
        return linhas

    def bloco_curto(v: dict, numero: int, alturas: list[int]):
        col0 = _celulas_verticais_bloco_curto(numero)
        linhas = [
            _linha_simples(
                [
                    (1, f"V I{numero} A"),
                    (1, f"VEÍCULO:  {v.get('veiculo', '')}".rstrip()),
                    (1, ""),
                    (1, f"PLACA: {v.get('placa', '')}".rstrip()),
                    (1, f"DESTINO: {v.get('destino', '')}".rstrip()),
                    (3, ""),
                ],
                height=alturas[0],
                vmerge=["restart", "none", "none", "none", "none", "none"],
                text_size_by={0: 12},
                spacing=-2,
                first_cell=col0[0],
            ),
            _linha_simples(
                [
                    (1, ""),
                    (1, f"DATA SAÍDA: {_data_br(v.get('data_saida', ''))}".rstrip()),
                    (1, f"HORA SAÍDA: {v.get('hora_saida', '')}".rstrip()),
                    (1, f"KM INICIAL: {v.get('km_inicial', '')}".rstrip()),
                    (1, ""),
                    (3, f"HORAS VIAGEM: {v.get('horas_viagem', '')}".rstrip()),
                ],
                height=alturas[1],
                vmerge=["continue", "restart", "restart", "restart", "restart", "restart"],
                spacing=-2,
                first_cell=col0[1],
            ),
            _linha_simples(
                [(1, ""), (1, ""), (1, ""), (1, ""), (1, ""), (3, "")],
                height=alturas[2],
                vmerge=["restart", "continue", "continue", "continue", "continue", "continue"],
                spacing=-2,
                first_cell=col0[2],
            ),
            _linha_simples(
                [
                    (1, ""),
                    (1, f"DATA RETORNO: {_data_br(v.get('data_retorno', ''))}".rstrip()),
                    (1, f"HORA RETORNO: {v.get('hora_retorno', '')}".rstrip()),
                    (1, f"KM FINAL: {v.get('km_final', '')}".rstrip()),
                    (1, ""),
                    (3, f"KM RODADO: {v.get('km_rodado', '')}".rstrip()),
                ],
                height=alturas[3],
                vmerge=["continue", "none", "none", "none", "none", "none"],
                spacing=-2,
                first_cell=col0[3],
            ),
        ]
        return linhas

    for tr in bloco1(v1):
        tbl.append(tr)
    for tr in bloco_curto(v2, 2, ALTURAS[7:11]):
        tbl.append(tr)
    for tr in bloco_curto(v3, 3, ALTURAS[11:15]):
        tbl.append(tr)

    # ---- Despesas / vistos (linhas 15-26) --------------------------------
    tbl.append(
        _linha_simples(
            [
                (4, "DESPESAS DE VIAGEM (OBS: DOCUMENTO FISCAL ELETRÔNICO DAS DESPESAS)"),
                (4, "VISTOS E CONFERÊNCIA"),
            ],
            height=ALTURAS[15],
            shade="E8E8E8",
            size=17,
            align_by={0: "center"},
        )
    )
    for i, (despesa, visto) in enumerate(DESPESAS):
        tbl.append(
            _linha_simples(
                [(3, despesa), (1, "R$"), (4, visto)],
                height=ALTURAS[16 + i],
            )
        )
    tbl.append(
        _linha_simples(
            [
                (3, "TÁXI / ÔNIBUS / PEDÁGIO"),
                (1, "R$"),
                (2, "EMPENHO Nº:"),
                (2, "OP:"),
            ],
            height=ALTURAS[22],
            vmerge=["restart", "restart", "none", "none"],
        )
    )
    tbl.append(
        _linha_simples(
            [(3, ""), (1, ""), (2, "EMPENHO Nº."), (2, "OP:")],
            height=ALTURAS[23],
            vmerge=["continue", "continue", "none", "none"],
        )
    )
    tbl.append(
        _linha_simples(
            [(3, "OUTROS"), (1, "R$"), (2, "EMPENHO Nº:"), (2, "OP:")],
            height=ALTURAS[24],
            vmerge=["restart", "restart", "none", "none"],
        )
    )
    tbl.append(
        _linha_simples(
            [(3, ""), (1, ""), (2, "EMPENHO Nº."), (2, "OP:")],
            height=ALTURAS[25],
            vmerge=["continue", "continue", "none", "none"],
        )
    )
    # TOTAL DAS DESPESAS: o "R$" tem sombreamento próprio no modelo.
    tbl.append(
        _tr(
            ALTURAS[26],
            [
                _tc(3, _largura(0, 3), "TOTAL DAS DESPESAS"),
                _tc(1, _largura(3, 1), "R$", shade="D8D8D8"),
                _tc(2, _largura(4, 2), "EMPENHO Nº."),
                _tc(2, _largura(6, 2), "OP:"),
            ],
        )
    )

    # ---- Intercorrências e relação de passageiros ------------------------
    tc_int = _tc(
        8,
        LARGURA_TOTAL,
        "(  ) Sem intercorrências        (   ) Houve alteração do planejamento / urgência / OUTROS - VERIFICAR VERSO",
        bold=False,
        size=17,
        align="left",
    )
    tbl.append(_tr(ALTURAS[27], [tc_int]))

    tc_titulo = _tc(
        8,
        LARGURA_TOTAL,
        "RELAÇÃO DE PASSAGEIROS — ACESSO RESTRITO (DADOS PESSOAIS)",
        shade="E8E8E8",
        align="center",
        size=13,
    )
    tbl.append(_tr(ALTURAS[28], [tc_titulo]))

    tbl.append(
        _linha_simples(
            [
                (1, "Nº VIAGEM"),
                (2, "PASSAGEIRO"),
                (1, "FINALIDADE / TRATAMENTO"),
                (1, "UNIDADE"),
                (2, "HORÁRIO"),
                (1, "CIDADE"),
            ],
            height=ALTURAS[29],
            shade="F2F2F2",
            align_by={0: "center", 1: "center", 4: "right"},
            text_size_by={0: 11},
        )
    )

    por_viagem: dict[int, list[dict]] = {}
    for ps in passageiros or []:
        idx = int(ps.get("viagem_indice") or 1)
        if 1 <= idx <= MAX_VIAGENS:
            por_viagem.setdefault(idx, []).append(ps)

    def linha_passageiro(numero: str, ps: dict | None, height: int):
        valores = [numero, "", "", "", "", ""]
        if ps is not None:
            trat = (ps.get("tratamento") or "").strip()
            obs = (ps.get("observacoes") or "").strip()
            obs = re.sub(r"(?i)obs\s*:?\s*acompanhante do paciente", "", obs).strip()
            finalidade = f"{trat} - Obs.: {obs}" if obs else trat
            valores[1] = ps.get("paciente_nome", "") or ""
            valores[2] = finalidade
            valores[3] = ps.get("unidade", "") or ""
            valores[4] = ps.get("hora_consulta", "") or ""
            valores[5] = ps.get("cidade", "") or ""
        cells = []
        col = 0
        for i, (span, valor) in enumerate(zip([1, 2, 1, 1, 2, 1], valores)):
            cells.append(
                _tc(
                    span,
                    _largura(col, span),
                    valor,
                    bold=False,
                    size=14,
                    font="Times New Roman",
                    align="left",
                    center_vertical=False,
                )
            )
            col += span
        return _tr(height, cells)

    # O modelo reserva 5 linhas para a viagem 01, 5 para a 02 e 4 para a 03.
    # Linhas de passageiro mais baixas (310 twips ≈ altura das demais linhas
    # do modelo), sem as faixas vazias altas da versão anterior.
    alturas_grupo = {
        1: [300, 310, 310, 310, 310],
        2: [310, 310, 310, 310, 310],
        3: [310, 310, 310, 305],
    }
    for viagem_idx in range(1, MAX_VIAGENS + 1):
        lista = por_viagem.get(viagem_idx, [])
        base = alturas_grupo[viagem_idx]
        total_linhas = max(len(base), len(lista))
        for pos in range(total_linhas):
            altura = base[pos] if pos < len(base) else 310
            numero = f"{viagem_idx:02d}" if pos == 0 else ""
            ps = lista[pos] if pos < len(lista) else None
            tbl.append(linha_passageiro(numero, ps, altura))

    return tbl


def gerar_ordem(
    *,
    cabecalho: dict | None = None,
    motorista: str = "",
    departamento: str = "",
    viagens: list[dict] | None = None,
    passageiros: list[dict] | None = None,
) -> bytes:
    """Gera o .docx da Ordem de Circulação no modelo oficial (tabela única).

    ``cabecalho``: prefeitura, uf, estado, brasao_bytes, mostrar_cabecalho,
    mostrar_brasao. Sem ele, o documento sai sem identificação municipal.
    ``viagens``: até 3 blocos (viagem dobrada); ``passageiros``: itens com
    ``viagem_indice`` (1..3) para agrupar na relação de passageiros.
    """
    doc = Document()
    _configurar_pagina(doc)
    # Remove o parágrafo vazio inicial criado pelo template padrão.
    for p in list(doc.element.body.findall(qn("w:p"))):
        doc.element.body.remove(p)

    dados_cab = dict(cabecalho or {})
    tbl = _montar_tabela(
        doc,
        cabecalho=dados_cab,
        motorista=motorista or "",
        departamento=departamento or "",
        viagens=list(viagens or []),
        passageiros=list(passageiros or []),
    )
    doc.element.body.append(tbl)
    # Parágrafo final mínimo (Word exige parágrafo após a tabela).
    p_fim = OxmlElement("w:p")
    doc.element.body.append(p_fim)

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()
