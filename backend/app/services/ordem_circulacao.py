"""Ordem de Circulação de Veículos e Prestação de Contas de Viagem (.docx).

Gera o documento oficial a partir dos dados da viagem, no layout do modelo
usado pela Secretaria: cabeçalho de identificação do município (definido nas
configurações da instalação, nunca embutido no código), até 3 blocos de
viagem (viagem dobrada), despesas de viagem com vistos/empenho e relação de
passageiros agrupada por viagem.
"""

from __future__ import annotations

import base64
import binascii
from io import BytesIO

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

MAX_VIAGENS = 3
LINHAS_POR_VIAGEM = 5
TITULO = "ORDEM DE CIRCULAÇÃO DE VEÍCULOS E PRESTAÇÃO DE CONTAS DE VIAGEM"

# Rótulos das despesas, na ordem do modelo oficial.
DESPESAS = [
    ("DIÁRIA DO MOTORISTA – ALIMENTAÇÃO (PLANEJADA)", True),
    ("COMPLEMENTAÇÃO DE DIÁRIA – ALIMENTAÇÃO (EXTRAORDINÁRIA)", True),
    ("HOSPEDAGEM", True),
    ("COMBUSTÍVEL", True),
    ("PEÇAS", True),
    ("SERVIÇOS", True),
    ("TÁXI / ÔNIBUS / PEDÁGIO", True),
    ("OUTROS", True),
]

UF_PARA_ESTADO = {
    "AC": "ACRE",
    "AL": "ALAGOAS",
    "AP": "AMAPÁ",
    "AM": "AMAZONAS",
    "BA": "BAHIA",
    "CE": "CEARÁ",
    "DF": "DISTRITO FEDERAL",
    "ES": "ESPÍRITO SANTO",
    "GO": "GOIÁS",
    "MA": "MARANHÃO",
    "MT": "MATO GROSSO",
    "MS": "MATO GROSSO DO SUL",
    "MG": "MINAS GERAIS",
    "PA": "PARÁ",
    "PB": "PARAÍBA",
    "PR": "PARANÁ",
    "PE": "PERNAMBUCO",
    "PI": "PIAUÍ",
    "RJ": "RIO DE JANEIRO",
    "RN": "RIO GRANDE DO NORTE",
    "RS": "RIO GRANDE DO SUL",
    "RO": "RONDÔNIA",
    "RR": "RORAIMA",
    "SC": "SANTA CATARINA",
    "SP": "SÃO PAULO",
    "SE": "SERGIPE",
    "TO": "TOCANTINS",
}


# ---------------------------------------------------------------------------
# Utilidades de tabela/estilo
# ---------------------------------------------------------------------------
def _borda(tab, tamanho: int = 6) -> None:
    tbl_pr = tab._tbl.tblPr
    bordas = OxmlElement("w:tblBorders")
    for nome in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{nome}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), str(tamanho))
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), "000000")
        bordas.append(el)
    tbl_pr.append(bordas)


def _sem_borda(tab) -> None:
    tbl_pr = tab._tbl.tblPr
    bordas = OxmlElement("w:tblBorders")
    for nome in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{nome}")
        el.set(qn("w:val"), "nil")
        bordas.append(el)
    tbl_pr.append(bordas)


def _larguras(tab, larguras_cm: list[float]) -> None:
    tab.autofit = False
    tab.allow_autofit = False
    for i, larg in enumerate(larguras_cm):
        if i >= len(tab.columns):
            break
        for cel in tab.columns[i].cells:
            cel.width = Cm(larg)


def _centralizar(tab) -> None:
    tbl_pr = tab._tbl.tblPr
    jc = tbl_pr.find(qn("w:jc"))
    if jc is None:
        jc = OxmlElement("w:jc")
        tbl_pr.append(jc)
    jc.set(qn("w:val"), "center")


def _altura(linha, cm: float) -> None:
    tr_pr = linha._tr.get_or_add_trPr()
    h = OxmlElement("w:trHeight")
    h.set(qn("w:val"), str(int(cm * 567)))
    h.set(qn("w:hRule"), "atLeast")
    tr_pr.append(h)


def _vertical(cel) -> None:
    """Texto rotacionado (de baixo para cima), como a coluna VIAGEM do modelo."""
    tc_pr = cel._tc.get_or_add_tcPr()
    direcao = OxmlElement("w:textDirection")
    direcao.set(qn("w:val"), "btLr")
    tc_pr.append(direcao)
    cel.vertical_alignment = WD_ALIGN_VERTICAL.CENTER


def _celula(cel, texto: str, *, negrito=False, centralizar=False, tamanho=8,
            alinhamento=WD_ALIGN_PARAGRAPH.LEFT):
    cel.text = ""
    p = cel.paragraphs[0]
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.0
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER if centralizar else alinhamento
    run = p.add_run(texto or "")
    run.font.size = Pt(tamanho)
    run.bold = negrito
    cel.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    return cel


def _rotulo_valor(cel, rotulo: str, valor: str, *, tamanho=8) -> None:
    """Célula com rótulo em negrito e valor ao lado (ex.: 'DATA SAÍDA: 01/12/2026')."""
    cel.text = ""
    p = cel.paragraphs[0]
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.0
    r1 = p.add_run(f"{rotulo} ")
    r1.bold = True
    r1.font.size = Pt(tamanho)
    r2 = p.add_run(valor or "")
    r2.font.size = Pt(tamanho)
    cel.vertical_alignment = WD_ALIGN_VERTICAL.CENTER


def _titulo(doc, texto: str, tamanho=12, negrito=True):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(2)
    r = p.add_run(texto)
    r.bold = negrito
    r.font.size = Pt(tamanho)
    return p


def _data_br(iso: str) -> str:
    s = (iso or "")[:10]
    return f"{s[8:10]}/{s[5:7]}/{s[0:4]}" if len(s) == 10 and s[4] == "-" else (iso or "")


def _nasc_br(iso: str) -> str:
    return _data_br(iso) if (iso or "").strip() else ""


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
        return None  # download feito pelo chamador (sem rede aqui)
    try:
        with open(fonte, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def _cabecalho(doc, dados: dict) -> None:
    """Faixa de identificação: brasão + prefeitura/estado + título do documento."""
    mostrar = bool(dados.get("mostrar_cabecalho", True))
    prefeitura = (dados.get("prefeitura") or "").strip()
    uf = (dados.get("uf") or "").strip().upper()
    estado = (dados.get("estado") or UF_PARA_ESTADO.get(uf, "") or uf).strip()
    brasao = dados.get("brasao_bytes") if dados.get("mostrar_brasao", True) else None

    if mostrar and (prefeitura or estado or brasao):
        tab = doc.add_table(rows=1, cols=2)
        tab.alignment = 1
        _borda(tab, 4)
        _larguras(tab, [2.3, 16.7])
        cel_logo, cel_txt = tab.rows[0].cells
        if brasao:
            try:
                p = cel_logo.paragraphs[0]
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.add_run().add_picture(BytesIO(brasao), width=Cm(1.7))
            except Exception:
                _celula(cel_logo, "", tamanho=8)
        else:
            _celula(cel_logo, "", tamanho=8)
        cel_txt.text = ""
        linhas = []
        if prefeitura:
            linhas.append((prefeitura.upper(), 10, True))
        if estado:
            linhas.append((f"ESTADO DE {estado}".upper(), 9, True))
        linhas.append((TITULO, 11, True))
        for i, (texto, tam, negrito) in enumerate(linhas):
            p = cel_txt.paragraphs[0] if i == 0 else cel_txt.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(1)
            r = p.add_run(texto)
            r.bold = negrito
            r.font.size = Pt(tam)
        cel_txt.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    else:
        _titulo(doc, TITULO, tamanho=11)


def _linha_motorista(doc, motorista: str, departamento: str) -> None:
    tab = doc.add_table(rows=1, cols=2)
    _borda(tab, 4)
    _larguras(tab, [10.5, 8.5])
    _rotulo_valor(tab.rows[0].cells[0], "MOTORISTA/FAVORECIDO:", motorista)
    _rotulo_valor(tab.rows[0].cells[1], "DEPARTAMENTO:", departamento)
    _altura(tab.rows[0], 0.62)


def _bloco_viagem(doc, indice: int, v: dict) -> None:
    """Bloco de uma viagem: cabeçalho do veículo/destino e horários/km."""
    tab = doc.add_table(rows=3, cols=9)
    _borda(tab, 4)
    _centralizar(tab)
    _larguras(tab, [1.05, 1.5, 3.0, 1.25, 2.05, 1.3, 1.6, 1.4, 2.15])

    # Coluna "VIAGEM n" ocupa as 3 linhas.
    cel_viagem = tab.cell(0, 0).merge(tab.cell(2, 0))
    _celula(cel_viagem, f"VIAGEM {indice}", negrito=True, centralizar=True, tamanho=8)
    _vertical(cel_viagem)

    def par(linha: int, col_a: int, col_b: int, rotulo: str, valor: str) -> None:
        """Célula única com rótulo + valor (como as caixas do modelo)."""
        cel = tab.cell(linha, col_a).merge(tab.cell(linha, col_b))
        _rotulo_valor(cel, rotulo, valor)

    # Linha 1: veículo / placa / destino
    par(0, 1, 2, "VEÍCULO:", v.get("veiculo", ""))
    par(0, 3, 4, "PLACA:", v.get("placa", ""))
    par(0, 5, 8, "DESTINO:", v.get("destino", ""))

    # Linha 2: saída
    par(1, 1, 2, "DATA SAÍDA:", _data_br(v.get("data_saida", "")))
    par(1, 3, 4, "HORA SAÍDA:", v.get("hora_saida", ""))
    par(1, 5, 6, "KM INICIAL:", v.get("km_inicial", ""))
    par(1, 7, 8, "HORAS VIAGEM:", v.get("horas_viagem", ""))

    # Linha 3: retorno
    par(2, 1, 2, "DATA RETORNO:", _data_br(v.get("data_retorno", "")))
    par(2, 3, 4, "HORA RETORNO:", v.get("hora_retorno", ""))
    par(2, 5, 6, "KM FINAL:", v.get("km_final", ""))
    par(2, 7, 8, "KM RODADO:", v.get("km_rodado", ""))

    for linha in tab.rows:
        _altura(linha, 0.52)


def _despesas_e_vistos(doc, motorista: str) -> None:
    """Despesas de viagem à esquerda e vistos/empenho à direita (como no modelo)."""
    externa = doc.add_table(rows=1, cols=2)
    externa.autofit = False
    externa.allow_autofit = False
    _larguras(externa, [11.6, 7.4])
    cel_esq, cel_dir = externa.rows[0].cells

    # --- Despesas (tabela aninhada) ---
    cel_esq.text = ""
    cab = cel_esq.paragraphs[0]
    cab.paragraph_format.space_after = Pt(1)
    r = cab.add_run("DESPESAS DE VIAGEM")
    r.bold = True
    r.font.size = Pt(8)
    obs = cel_esq.add_paragraph()
    obs.paragraph_format.space_after = Pt(1)
    r = obs.add_run("(OBS: DOCUMENTO FISCAL ELETRÔNICO DAS DESPESAS)")
    r.font.size = Pt(6)

    tab_desp = cel_esq.add_table(rows=1 + len(DESPESAS) + 1, cols=3)
    _borda(tab_desp, 4)
    _larguras(tab_desp, [6.7, 2.2, 2.7])
    _celula(tab_desp.rows[0].cells[0], "DESPESA", negrito=True, tamanho=7)
    _celula(tab_desp.rows[0].cells[1], "R$", negrito=True, centralizar=True, tamanho=7)
    _celula(tab_desp.rows[0].cells[2], "VISTOS", negrito=True, centralizar=True, tamanho=7)
    for i, (rotulo, _) in enumerate(DESPESAS, start=1):
        _celula(tab_desp.rows[i].cells[0], rotulo, tamanho=6)
        _celula(tab_desp.rows[i].cells[1], "", centralizar=True, tamanho=6)
        _celula(tab_desp.rows[i].cells[2], "", centralizar=True, tamanho=6)
        _altura(tab_desp.rows[i], 0.5)
    ultima = tab_desp.rows[len(DESPESAS) + 1]
    _celula(ultima.cells[0], "TOTAL DAS DESPESAS", negrito=True, tamanho=7)
    _celula(ultima.cells[1], "R$", negrito=True, centralizar=True, tamanho=7)
    _celula(ultima.cells[2], "", centralizar=True, tamanho=7)

    # --- Vistos e conferência (tabela aninhada) ---
    cel_dir.text = ""
    p = cel_dir.paragraphs[0]
    p.paragraph_format.space_after = Pt(1)
    r = p.add_run("VISTOS E CONFERÊNCIA")
    r.bold = True
    r.font.size = Pt(8)

    linhas = [
        ("MOTORISTA / FAVORECIDO", motorista or ""),
        ("ASS./MATRÍCULA:", ""),
        ("CHEFE DO DEPARTAMENTO:", ""),
        ("ASS./MATRÍCULA:", ""),
        ("SECRETÁRIA MUNICIPAL", ""),
        ("ASS./MATRÍCULA:", ""),
    ]
    tab_vistos = cel_dir.add_table(rows=len(linhas) + 4, cols=3)
    _borda(tab_vistos, 4)
    _larguras(tab_vistos, [3.5, 2.0, 1.9])
    for i, (rotulo, valor) in enumerate(linhas):
        _celula(tab_vistos.rows[i].cells[0], rotulo, negrito=rotulo.endswith(":") or rotulo.isupper(), tamanho=6)
        merge = tab_vistos.rows[i].cells[1].merge(tab_vistos.rows[i].cells[2])
        _celula(merge, valor, tamanho=6)
    for j in range(4):
        linha = tab_vistos.rows[len(linhas) + j]
        _celula(linha.cells[0], "EMPENHO Nº:", negrito=True, tamanho=6)
        _celula(linha.cells[1], "", tamanho=6)
        _celula(linha.cells[2], "OP:", negrito=True, tamanho=6)
        _altura(linha, 0.45)

    _sem_borda(externa)


def _intercorrencias(doc) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(2)
    r = p.add_run("(  ) Sem intercorrências        "
                  "(  ) Houve alteração do planejamento / urgência / OUTROS - VERIFICAR VERSO")
    r.font.size = Pt(7)


def _passageiros(doc, passageiros: list[dict], n_viagens: int) -> None:
    n_viagens = max(1, min(MAX_VIAGENS, n_viagens))
    total_linhas = n_viagens * LINHAS_POR_VIAGEM
    tab = doc.add_table(rows=2 + total_linhas, cols=6)
    _borda(tab, 4)
    _centralizar(tab)
    _larguras(tab, [1.5, 5.6, 4.2, 3.4, 1.6, 3.0])

    titulo = tab.cell(0, 0).merge(tab.cell(0, 5))
    _celula(
        titulo,
        "RELAÇÃO DE PASSAGEIROS — ACESSO RESTRITO (DADOS PESSOAIS)",
        negrito=True,
        centralizar=True,
        tamanho=8,
    )

    cabecalhos = [
        "Nº VIAGEM",
        "PASSAGEIRO",
        "FINALIDADE / TRATAMENTO",
        "UNIDADE",
        "HORÁRIO",
        "CIDADE",
    ]
    for i, texto in enumerate(cabecalhos):
        _celula(tab.rows[1].cells[i], texto, negrito=True, centralizar=True, tamanho=7)

    por_viagem: dict[int, list[dict]] = {}
    for ps in passageiros:
        idx = int(ps.get("viagem_indice") or 1)
        if 1 <= idx <= n_viagens:
            por_viagem.setdefault(idx, []).append(ps)

    for viagem_idx in range(1, n_viagens + 1):
        base = 2 + (viagem_idx - 1) * LINHAS_POR_VIAGEM
        lista = por_viagem.get(viagem_idx, [])
        for pos in range(LINHAS_POR_VIAGEM):
            linha = tab.rows[base + pos]
            _celula(
                linha.cells[0],
                f"{viagem_idx:02d}" if pos == 0 else "",
                negrito=pos == 0,
                centralizar=True,
                tamanho=7,
            )
            if pos < len(lista):
                ps = lista[pos]
                trat = (ps.get("tratamento") or "").strip()
                obs = (ps.get("observacoes") or "").strip()
                import re as _re

                obs = _re.sub(r"(?i)obs\s*:?\s*acompanhante do paciente", "", obs).strip()
                finalidade = f"{trat} - Obs.: {obs}" if obs else trat
                valores = [
                    ps.get("paciente_nome", ""),
                    finalidade,
                    ps.get("unidade", ""),
                    ps.get("hora_consulta", ""),
                    ps.get("cidade", ""),
                ]
            else:
                valores = ["", "", "", "", ""]
            for i, valor in enumerate(valores, start=1):
                _celula(linha.cells[i], valor, tamanho=7, centralizar=(i == 4))
            _altura(linha, 0.42)


def _configurar_pagina(doc) -> None:
    for secao in doc.sections:
        secao.orientation = WD_ORIENT.PORTRAIT
        secao.page_width = Cm(21.0)
        secao.page_height = Cm(29.7)
        secao.top_margin = Cm(0.9)
        secao.bottom_margin = Cm(0.8)
        secao.left_margin = Cm(0.9)
        secao.right_margin = Cm(0.9)

    estilo = doc.styles["Normal"]
    estilo.font.name = "Arial"
    estilo.font.size = Pt(8)
    estilo.paragraph_format.space_after = Pt(0)
    estilo.paragraph_format.space_before = Pt(0)


def gerar_ordem(
    *,
    cabecalho: dict | None = None,
    motorista: str = "",
    departamento: str = "",
    viagens: list[dict] | None = None,
    passageiros: list[dict] | None = None,
) -> bytes:
    """Gera o .docx da Ordem de Circulação.

    ``cabecalho``: prefeitura, uf, estado, brasao_bytes, mostrar_cabecalho,
    mostrar_brasao. Sem ele (ou vazio), o documento sai sem identificação
    municipal — nada de dados do município ficam embutidos no código.
    ``viagens``: até 3 blocos, cada um com veiculo/placa/destino/datas/km.
    ``passageiros``: itens com ``viagem_indice`` (1..3) para agrupar na
    relação de passageiros.
    """
    dados_cab = dict(cabecalho or {})
    lista_viagens = list(viagens or [])[:MAX_VIAGENS]
    if not lista_viagens:
        lista_viagens = [{}]

    doc = Document()
    _configurar_pagina(doc)
    _cabecalho(doc, dados_cab)
    _linha_motorista(doc, motorista, departamento)

    for i, v in enumerate(lista_viagens, start=1):
        _bloco_viagem(doc, i, v)

    _despesas_e_vistos(doc, motorista)
    _intercorrencias(doc)
    _passageiros(doc, list(passageiros or []), len(lista_viagens))

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()
