"""Relatórios de oxigenoterapia em Word (.docx) editável.

Gera os mesmos dados exibidos/imprimidos na tela de Relatórios Técnicos &
Faturamento em tabelas nativas do Word, permitindo edição posterior.
"""

from __future__ import annotations

from datetime import date, datetime
from io import BytesIO

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor


MESES = [
    "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
]
LABEL_EQUIPAMENTO = {
    "CPAP": "CPAP",
    "BiPAP": "BiPAP",
    "CONCENTRADOR_5L": "Concentrador 5L",
    "CONCENTRADOR_10L": "Concentrador 10L",
}


def _fmt_data(valor) -> str:
    if not valor:
        return "—"
    if isinstance(valor, (date, datetime)):
        return valor.strftime("%d/%m/%Y")
    s = str(valor).strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return f"{s[8:10]}/{s[5:7]}/{s[0:4]}"
    return s


def _fmt_moeda(valor) -> str:
    try:
        n = float(valor or 0)
    except (TypeError, ValueError):
        n = 0.0
    s = f"{n:,.2f}"
    return "R$ " + s.replace(",", "X").replace(".", ",").replace("X", ".")


def _fmt_num(valor) -> str:
    try:
        n = float(valor or 0)
    except (TypeError, ValueError):
        return "0"
    if n == int(n):
        return str(int(n))
    return f"{n:.2f}".replace(".", ",")


def _shade_cell(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def _set_cell_text(cell, text: str, *, bold: bool = False, size: float = 8.5, color: str | None = None) -> None:
    cell.text = ""
    p = cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(1)
    p.paragraph_format.space_after = Pt(1)
    run = p.add_run(str(text if text is not None else ""))
    run.bold = bold
    run.font.size = Pt(size)
    if color:
        run.font.color.rgb = RGBColor.from_string(color)


def _add_table(
    doc: Document,
    headers: list[str],
    rows: list[list[str]],
    *,
    widths_cm: list[float] | None = None,
    font_size: float = 8.5,
) -> None:
    if not rows:
        rows = [["—"] * len(headers)]
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = bool(not widths_cm)
    header_row = table.rows[0]
    for idx, text in enumerate(headers):
        cell = header_row.cells[idx]
        _set_cell_text(cell, text, bold=True, size=font_size, color="FFFFFF")
        _shade_cell(cell, "0A3D62")
    for row_data in rows:
        row = table.add_row()
        for idx, value in enumerate(row_data):
            _set_cell_text(row.cells[idx], value, size=font_size)
    if widths_cm:
        for row in table.rows:
            for idx, width in enumerate(widths_cm):
                if idx < len(row.cells):
                    row.cells[idx].width = Cm(width)
    doc.add_paragraph()


def _add_title(doc: Document, lines: list[tuple[str, float, bool]]) -> None:
    for text, size, bold in lines:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(2)
        run = p.add_run(text)
        run.bold = bold
        run.font.size = Pt(size)


def _add_section(doc: Document, title: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(3)
    run = p.add_run(title.upper())
    run.bold = True
    run.font.size = Pt(10)
    run.font.color.rgb = RGBColor.from_string("0A3D62")


def _add_signatures(doc: Document, left: tuple[str, str], right: tuple[str, str], footer: str) -> None:
    table = doc.add_table(rows=3, cols=2)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for idx, (titulo, subtitulo) in enumerate((left, right)):
        _set_cell_text(table.rows[0].cells[idx], "________________________________________", size=9)
        _set_cell_text(table.rows[1].cells[idx], titulo, bold=True, size=9)
        _set_cell_text(table.rows[2].cells[idx], subtitulo, size=8, color="555555")
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(10)
    run = p.add_run(footer)
    run.font.size = Pt(7.5)
    run.font.color.rgb = RGBColor.from_string("777777")


def _novo_documento() -> Document:
    doc = Document()
    for section in doc.sections:
        section.top_margin = Cm(1.5)
        section.bottom_margin = Cm(1.5)
        section.left_margin = Cm(1.8)
        section.right_margin = Cm(1.8)
    estilo = doc.styles["Normal"]
    estilo.font.name = "Calibri"
    estilo.font.size = Pt(9)
    return doc


def gerar_docx_requisicao_af(dados, usuario_nome: str = "") -> bytes:
    doc = _novo_documento()
    _add_title(
        doc,
        [
            ("PREFEITURA MUNICIPAL DE GUAPÉ · ESTADO DE MINAS GERAIS", 12, True),
            (dados.secretaria, 10.5, True),
            (f"{dados.setor} · SISTEMA MUNICIPAL DE SAÚDE", 8.5, False),
            (f"AUTORIZAÇÃO DE FORNECIMENTO / REQUISIÇÃO TÉCNICA Nº {dados.codigo_requisicao}", 10, True),
        ],
    )

    _add_section(doc, "Identificação da requisição")
    _add_table(
        doc,
        ["Data de emissão", "Setor requisitante", "Destino da demanda", "Munícipes dependentes ativos"],
        [[
            _fmt_data(dados.data_geracao),
            dados.setor,
            "Almoxarifado Central / Compras",
            f"{dados.pacientes_ativos_dependentes} pacientes",
        ]],
        widths_cm=[3.0, 5.0, 4.5, 4.0],
    )

    _add_section(doc, "1. Demonstrativo de saldos, consumo e quantidades sugeridas")
    rows_cil = []
    for item in dados.itens:
        rows_cil.append([
            item.descricao,
            f"{item.saldo_licitacao_atual} unids",
            f"{item.consumo_medio_mensal} unids/mês",
            f"{item.previsao_dias_estoque} dias",
            f"{item.quantidade_sugerida} unids",
            "Crítico" if item.urgente else "Estável",
        ])
    _add_table(
        doc,
        ["Tipo / Item", "Saldo atual (licitação)", "Consumo médio/mês", "Autonomia prevista", "Qtd sugerida", "Status"],
        rows_cil,
        widths_cm=[5.5, 2.5, 2.5, 2.2, 2.0, 1.8],
    )

    if getattr(dados, "saldos_equipamentos", None):
        _add_section(doc, "1.1 Saldo dos equipamentos disponibilizados em licitação x consumo mensal")
        rows_eq = [
            [
                LABEL_EQUIPAMENTO.get(eq.tipo, eq.tipo),
                f"{eq.contratado} unids",
                f"{eq.consumo_mes} unids",
                f"{eq.consumo_acumulado} unids",
                f"{eq.saldo_disponivel} unids",
            ]
            for eq in dados.saldos_equipamentos
        ]
        _add_table(
            doc,
            ["Equipamento", "Contratado", "Gasto no mês (1 por equipamento/mês)", "Gasto acumulado", "Saldo disponível"],
            rows_eq,
            widths_cm=[4.2, 2.2, 3.0, 2.6, 2.5],
        )

    _add_section(doc, "2. Justificativa técnica e fundamentação da demanda")
    p = doc.add_paragraph(dados.justificativa_tecnica)
    p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

    _add_section(doc, "Despacho da Secretaria Municipal de Saúde")
    doc.add_paragraph(
        "Diante do exposto e da essencialidade contínua do fornecimento de oxigênio medicinal "
        "e suporte ventilatório aos munícipes cadastrados, encaminhe-se a presente Requisição ao "
        "Setor de Compras / Licitações para imediata emissão da respectiva Autorização de "
        "Fornecimento (AF) ou abertura de novo procedimento licitatório conforme os saldos "
        "disponíveis em ata."
    )

    _add_signatures(
        doc,
        (dados.solicitante_nome, f"{dados.solicitante_cargo} · Responsável pelo Setor Requisitante"),
        ("Secretário(a) Municipal de Saúde", "Município de Guapé / MG · Ordenador de Despesas"),
        f"Documento gerado eletronicamente pelo Sistema de Gestão de Saúde de Guapé/MG em "
        f"{datetime.now().strftime('%d/%m/%Y %H:%M')} · Código de Controle: {dados.codigo_requisicao}"
        + (f" · Usuário: {usuario_nome}" if usuario_nome else ""),
    )

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def gerar_docx_faturamento(dados, usuario_nome: str = "") -> bytes:
    doc = _novo_documento()
    anual = getattr(dados, "periodo_tipo", "mensal") == "anual"
    periodo = getattr(dados, "periodo_formatado", "")
    titulo = "RELATÓRIO FINANCEIRO ANUAL" if anual else "RELATÓRIO FINANCEIRO DE USO E FATURAMENTO"
    competencia = f"EXERCÍCIO: {dados.ano}" if anual else f"COMPETÊNCIA: {MESES[max(0, (dados.mes or 1) - 1)].upper()} / {dados.ano}"
    _add_title(
        doc,
        [
            ("MUNICÍPIO DE GUAPÉ · SECRETARIA MUNICIPAL DE SAÚDE", 12, True),
            (f"{titulo} DE OXIGÊNIO E EQUIPAMENTOS", 10.5, True),
            (f"{competencia} · {periodo.upper() if periodo else ''}", 8.5, False),
            (f"Emitido em {_fmt_data(getattr(dados, 'data_geracao', None) or date.today())}"
             + (f" · Usuário: {usuario_nome}" if usuario_nome else ""), 8, False),
        ],
    )

    _add_section(doc, "Resumo financeiro do período")
    _add_table(
        doc,
        ["Indicador", "Valor"],
        [
            ["Total a faturar (período)", _fmt_moeda(dados.total_faturamento or dados.total_geral_faturamento)],
            ["Custos contínuos (recargas O2)", _fmt_moeda(dados.total_custo_recargas or dados.subtotal_recargas)],
            ["Custos fixos (locações)", _fmt_moeda(dados.total_custo_locacoes or dados.subtotal_locacoes)],
            ["Munícipes atendidos", f"{dados.total_pacientes_atendidos or dados.pacientes_ativos_total} pacientes"],
            ["Volume de oxigênio", f"{_fmt_num(dados.total_m3_oxigenio)} m³"],
            ["Máquinas locadas", f"{dados.total_maquinas_locadas} equipamento(s)"],
        ],
        widths_cm=[9.0, 6.5],
    )

    if getattr(dados, "faturamento_por_empresa", None):
        _add_section(doc, "1. Apuração e fechamento por fornecedora credenciada")
        rows_emp = [
            [
                str(e.get("empresa_nome") or "—"),
                _fmt_moeda(e.get("total_recargas")),
                _fmt_moeda(e.get("total_locacoes")),
                _fmt_moeda(e.get("total_geral")),
                str(e.get("maquinas_ativas") or 0),
                f"{_fmt_num(e.get('m3_oxigenio'))} m³",
            ]
            for e in dados.faturamento_por_empresa
        ]
        _add_table(
            doc,
            ["Empresa", "Recargas", "Locações", "Total", "Máquinas ativas", "m³ O2"],
            rows_emp,
            widths_cm=[4.8, 2.3, 2.3, 2.3, 2.0, 1.8],
        )

    _add_section(doc, "2. Demonstrativo comparativo: licitação, consumo e cilindros em posse")
    label_rec = "Recargas no ano" if anual else "Recargas no mês"
    rows_cil = []
    for label, q_lic, rec_qtd, saldo, em_pac, comod, unit, subtotal in [
        (
            "Cilindro 10m³ (Grande / Hospitalar)",
            dados.contratado_licitacao_10m3,
            dados.recargas_10m3_qtd,
            dados.saldo_restante_licitacao_10m3,
            dados.cilindros_em_pacientes_10m3,
            dados.comodato_saldo_10m3,
            dados.recargas_10m3_unit,
            dados.recargas_10m3_total,
        ),
        (
            "Cilindro 3m³ (Reserva Concentrador)",
            dados.contratado_licitacao_3m3,
            dados.recargas_3m3_qtd,
            dados.saldo_restante_licitacao_3m3,
            dados.cilindros_em_pacientes_3m3,
            dados.comodato_saldo_3m3,
            dados.recargas_3m3_unit,
            dados.recargas_3m3_total,
        ),
        (
            "Cilindro 1m³ (Transporte / Especial)",
            dados.contratado_licitacao_1m3,
            dados.recargas_1m3_qtd,
            dados.saldo_restante_licitacao_1m3,
            dados.cilindros_em_pacientes_1m3,
            dados.comodato_saldo_1m3,
            dados.recargas_1m3_unit,
            dados.recargas_1m3_total,
        ),
    ]:
        rows_cil.append([
            label,
            _fmt_num(q_lic),
            _fmt_num(rec_qtd),
            _fmt_num(saldo),
            _fmt_num(em_pac),
            _fmt_num(comod),
            _fmt_moeda(unit),
            _fmt_moeda(subtotal),
        ])
    _add_table(
        doc,
        ["Tipo de cilindro", "Qtd licitação", label_rec, "Saldo restante", "Em pacientes", "Comodato", "Valor unit.", "Subtotal"],
        rows_cil,
        widths_cm=[3.8, 1.5, 1.8, 1.8, 1.6, 1.5, 1.7, 1.8],
        font_size=7.5,
    )

    if getattr(dados, "resumo_mensal", None):
        _add_section(doc, "2.1 Resumo mensal do exercício")
        rows_mes = [
            [
                str(m.get("mes_nome") or MESES[int(m.get("mes", 1)) - 1]),
                _fmt_moeda(m.get("recargas")),
                _fmt_moeda(m.get("locacoes")),
                _fmt_moeda(m.get("total")),
                str(m.get("pacientes") or 0),
            ]
            for m in dados.resumo_mensal
        ]
        _add_table(
            doc,
            ["Mês", "Recargas", "Locações", "Total", "Pacientes"],
            rows_mes,
            widths_cm=[3.5, 3.0, 3.0, 3.0, 2.5],
        )

    if getattr(dados, "saldos_equipamentos", None):
        _add_section(doc, "2.2 Saldo dos equipamentos disponibilizados em licitação x consumo mensal")
        label_periodo = "Gasto no ano" if anual else "Gasto no mês"
        rows_eq = [
            [
                LABEL_EQUIPAMENTO.get(eq.tipo, eq.tipo),
                str(eq.contratado),
                str(eq.em_uso),
                str(eq.consumo_periodo),
                str(eq.consumo_acumulado),
                str(eq.saldo_disponivel),
            ]
            for eq in dados.saldos_equipamentos
        ]
        _add_table(
            doc,
            ["Equipamento", "Contratado na licitação", "Em uso", label_periodo, "Gasto acumulado", "Saldo disponível"],
            rows_eq,
            widths_cm=[3.8, 2.5, 1.5, 2.0, 2.2, 2.2],
            font_size=8,
        )

    if getattr(dados, "historico_abastecimentos", None):
        _add_section(doc, "3. Registro de entregas e abastecimentos")
        rows_ab = []
        for item in dados.historico_abastecimentos:
            rows_ab.append([
                _fmt_data(item.get("data")),
                str(item.get("descricao") or ""),
                _fmt_num(item.get("quantidade")),
                _fmt_moeda(item.get("valor_unitario")),
                _fmt_moeda(item.get("valor_total")),
                str(item.get("numero_nf") or "—"),
                str(item.get("empresa") or "—"),
            ])
        _add_table(
            doc,
            ["Data", "Descrição", "Qtd", "Valor unit.", "Valor total", "Nº NF", "Fornecedora"],
            rows_ab,
            widths_cm=[1.8, 3.2, 1.2, 2.0, 2.2, 2.0, 3.5],
            font_size=7.5,
        )

    if getattr(dados, "itens", None):
        _add_section(doc, "4. Detalhamento por paciente, insumo e categoria orçamentária")
        rows_it = []
        for item in dados.itens:
            rows_it.append([
                str(item.paciente_nome or ""),
                str(item.prontuario or "—"),
                str(item.item_descricao or ""),
                "Variável (Recarga m³)" if item.tipo_custo == "VARIAVEL_RECARGA" else "Fixo Mensal (Locação)",
                _fmt_num(item.quantidade),
                _fmt_moeda(item.valor_unitario),
                _fmt_moeda(item.subtotal),
            ])
        # Limita somente linhas vazias; o documento é editável no Word.
        _add_table(
            doc,
            ["Paciente", "Prontuário", "Item / serviço", "Classificação", "Qtd", "Valor unit.", "Subtotal"],
            rows_it,
            widths_cm=[3.8, 1.7, 4.0, 2.8, 1.0, 1.8, 1.9],
            font_size=7.5,
        )

    _add_signatures(
        doc,
        ("Setor de Oxigenoterapia Domiciliar", "Conferência Técnica de Consumo · SMS / Guapé - MG"),
        ("Secretaria Municipal de Saúde", "Autorização e Liquidação de Despesa · Fundo Municipal de Saúde"),
        f"Relatório gerado eletronicamente pelo Sistema de Gestão de Saúde de Guapé/MG em "
        f"{datetime.now().strftime('%d/%m/%Y %H:%M')} · Período: {periodo}"
        + (f" · Usuário: {usuario_nome}" if usuario_nome else ""),
    )

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()
