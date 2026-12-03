"""Testes automatizados do importador em lote de Valor Contrato Local (.doc/.docx/.xlsx/.csv/.pdf).

Garante:
- Extração exata de arquivos .doc OLE2 Word 97-2003 (incluindo todas as seções PPI + Laboratoriais)
- Suporte a .docx, .xlsx e .csv na prévia e confirmação
- Preservação integral dos valores oficiais SIGTAP (`valor_sa`, `valor_sp`, `valor_sh`)
- Guardrails clínicos (não misturar IgG/IgM, livre/total, conflito entre seções)
- Modos `mesclar` vs `substituir` e proteção RBAC
"""

from __future__ import annotations

import io
import json
import struct
from pathlib import Path

from docx import Document
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.lab_exames import SigtapProcedimento
from app.models.settings import SystemSettings
from app.models.user import User


def _criar_db_memoria():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    return engine


def _seed_basico(db: Session) -> tuple[User, User]:
    admin = User(
        id=1,
        username="admin_contrato",
        password_hash="x",
        nome="Admin Contrato",
        is_superuser=True,
        is_active=True,
        must_change_password=False,
        telas="cfg_geral,cfg_exames",
        acoes='{"cfg_geral":["ver","editar"],"cfg_exames":["ver","editar"]}',
    )
    comum = User(
        id=2,
        username="leitor_contrato",
        password_hash="x",
        nome="Leitor Comum",
        is_superuser=False,
        is_active=True,
        must_change_password=False,
        telas="tfd",
        acoes='{"tfd":["ver"]}',
    )
    settings_row = SystemSettings(id=1, cidade="Guapé", uf="MG", codigo_ibge="312810")
    db.add(admin)
    db.add(comum)
    db.add(settings_row)

    procs = [
        SigtapProcedimento(
            codigo="0202010473",
            descricao="DOSAGEM DE GLICOSE",
            valor_sa=1.85,
            valor_sp=0.0,
            valor_sh=0.0,
            valor_combinado=0.0,
        ),
        SigtapProcedimento(
            codigo="0202010600",
            descricao="DOSAGEM DE POTASSIO",
            valor_sa=1.85,
            valor_sp=0.0,
            valor_sh=0.0,
            valor_combinado=0.0,
        ),
        SigtapProcedimento(
            codigo="0202020380",
            descricao="HEMOGRAMA COMPLETO",
            valor_sa=4.11,
            valor_sp=0.0,
            valor_sh=0.0,
            valor_combinado=5.00,
        ),
        SigtapProcedimento(
            codigo="0202010503",
            descricao="DOSAGEM DE HEMOGLOBINA GLICOSILADA",
            valor_sa=7.86,
            valor_sp=0.0,
            valor_sh=0.0,
            valor_combinado=0.0,
        ),
        SigtapProcedimento(
            codigo="0202030210",
            descricao="PESQUISA DE ANTICORPOS IGM ANTI-CLAMIDIA",
            valor_sa=10.00,
            valor_sp=0.0,
            valor_sh=0.0,
            valor_combinado=0.0,
        ),
        SigtapProcedimento(
            codigo="0202010694",
            descricao="DOSAGEM DE UREIA",
            valor_sa=1.85,
            valor_sp=0.0,
            valor_sh=0.0,
            valor_combinado=9.99,
        ),
    ]
    for p in procs:
        db.add(p)
    db.commit()
    return admin, comum


def _construir_ole2_doc_sintetico(texto_word: str) -> bytes:
    """Constrói um arquivo OLE2 `.doc` mínimo válido (Header + Dir + WordDocument + 1Table)."""
    sec_size = 512
    word_bytes = texto_word.encode("cp1252")

    # Monta WordDocument com FIB mínimo (base 32 + RgW(14*2) + RgLw(22*4) + RgFcLcb(93*8))
    fib_base = bytearray(32)
    struct.pack_into("<H", fib_base, 0, 0xA5EC)
    struct.pack_into("<H", fib_base, 2, 0x00C1)
    struct.pack_into("<H", fib_base, 10, 0x0200)  # fWhichTblStm = 1Table

    csw = struct.pack("<H", 14)
    rgw = b"\x00" * (14 * 2)
    cslw = struct.pack("<H", 22)
    rglw = bytearray(22 * 4)
    struct.pack_into("<I", rglw, 3 * 4, len(texto_word))  # ccpText
    cfclcb = struct.pack("<H", 93)
    rgfclcb = bytearray(93 * 8)

    # Tabela 1Table contendo Pcdt (clx type 2) apontando para offset fc onde começa o texto
    text_offset = 32 + 2 + 28 + 2 + 88 + 2 + 93 * 8
    text_offset = ((text_offset + 511) // 512) * 512
    fc_compressed = (text_offset * 2) | 0x40000000
    pcd_data = struct.pack("<II", 0, len(texto_word)) + b"\x00\x00" + struct.pack("<II", fc_compressed, 0)
    clx = b"\x02" + struct.pack("<I", len(pcd_data)) + pcd_data
    struct.pack_into("<II", rgfclcb, 33 * 8, 0, len(clx))

    word_stream = bytearray(fib_base + csw + rgw + cslw + rglw + cfclcb + rgfclcb)
    word_stream.extend(b"\x00" * (text_offset - len(word_stream)))
    word_stream.extend(word_bytes)

    def _pad512(b: bytes) -> bytes:
        rem = len(b) % sec_size
        return b if rem == 0 else b + b"\x00" * (sec_size - rem)

    word_padded = _pad512(bytes(word_stream))
    tbl_padded = _pad512(clx)
    n_word = len(word_padded) // sec_size
    n_tbl = len(tbl_padded) // sec_size

    # Setores: 0=FAT, 1=Dir, 2..2+n_word-1=WordDocument, 2+n_word..=1Table
    dir_sec = bytearray(512)

    def _fill_dir(slot: int, name: str, etype: int, start_sec: int, size: int, child: int = 0xFFFFFFFF):
        off = slot * 128
        nb = name.encode("utf-16-le") + b"\x00\x00"
        dir_sec[off : off + len(nb)] = nb
        struct.pack_into("<H", dir_sec, off + 64, len(nb))
        dir_sec[off + 66] = etype
        dir_sec[off + 67] = 1
        struct.pack_into("<III", dir_sec, off + 68, 0xFFFFFFFF, 0xFFFFFFFF, child)
        struct.pack_into("<II", dir_sec, off + 116, start_sec, size)

    _fill_dir(0, "Root Entry", 5, 0xFFFFFFFE, 0, child=1)
    _fill_dir(1, "WordDocument", 2, 2, len(word_stream))
    _fill_dir(2, "1Table", 2, 2 + n_word, len(clx))
    # Link siblings
    struct.pack_into("<I", dir_sec, 128 + 72, 2)

    fat = [0xFFFFFFFF] * 128
    fat[0] = 0xFFFFFFFD  # FATSEC
    fat[1] = 0xFFFFFFFE  # Dir end
    for k in range(n_word):
        fat[2 + k] = (2 + k + 1) if k + 1 < n_word else 0xFFFFFFFE
    for k in range(n_tbl):
        fat[2 + n_word + k] = (2 + n_word + k + 1) if k + 1 < n_tbl else 0xFFFFFFFE

    header = bytearray(512)
    header[:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    struct.pack_into("<HH", header, 24, 0x003E, 0x0003)
    struct.pack_into("<HHHH", header, 28, 0xFFFE, 9, 6, 0)
    struct.pack_into("<IIIIII", header, 44, 1, 1, 0, 4096, 0xFFFFFFFE, 0)
    struct.pack_into("<II", header, 68, 0xFFFFFFFE, 0)
    difat = [0xFFFFFFFF] * 109
    difat[0] = 0
    struct.pack_into("<109I", header, 76, *difat)

    return bytes(header) + struct.pack("<128I", *fat) + bytes(dir_sec) + word_padded + tbl_padded


def test_importacao_doc_ole2_preserva_sigtap_e_atualiza_valor_combinado():
    """Importar `.doc` atualiza exclusivamente `valor_combinado`, preservando `valor_sa` e bloqueando IgG->IgM."""
    engine = _criar_db_memoria()
    with Session(engine) as db:
        admin, _ = _seed_basico(db)
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user_senha_ok] = lambda: admin
        client = TestClient(app)
        try:
            texto_doc = (
                "EXAMES PPI\x07\x07"
                "ITEM\x07EXAME\x07VALOR\x07\x07"
                "01\x07Hemoglobina glicada ( A1 total)\x07R$12,78\x07\x07\x07"
                "02\x07Chlamydia – IgG\x07R$19,90\x07\x07\x07"
                "EXAMES LABORATORIAIS\x07\x07"
                "ITEM\x07EXAME\x07VALOR\x07\x07"
                "31\x07Dosagem de glicose\x07R$1,85\x07\x07\x07"
                "32\x07Dosagem de hemoglobina glicosilada\x07R$7,86\x07\x07\x07"
                "37\x07Dosagem de potássio\x07R$19,60\x07\x07\x07"
            )
            doc_bytes = _construir_ole2_doc_sintetico(texto_doc)

            r_prev = client.post(
                "/api/settings/exames-permitidos/importar-contrato/preview",
                files={"file": ("contrato_guape.doc", doc_bytes, "application/msword")},
            )
            assert r_prev.status_code == 200, r_prev.text
            prev = r_prev.json()
            assert prev["formato"] == "doc"
            assert prev["secoes_encontradas"] == ["EXAMES PPI", "EXAMES LABORATORIAIS"]
            assert prev["estatisticas"]["total_extraidos"] == 5

            itens = prev["itens"]
            # Item 02 (Chlamydia IgG) NÃO pode casar com PESQUISA DE ANTICORPOS IGM ANTI-CLAMIDIA
            chlam = next(it for it in itens if "Chlamydia" in it["nome_arquivo"])
            assert chlam["status"] == "nao_encontrado"
            assert chlam["selecionado_padrao"] is False

            # Hemoglobina glicada aparece em PPI (12.78) e Lab (7.86): PPI prevalece como selecionado padrão
            hb_ppi = next(it for it in itens if it["secao"] == "EXAMES PPI" and "glicada" in it["nome_arquivo"])
            hb_lab = next(it for it in itens if it["secao"] == "EXAMES LABORATORIAIS" and "glicosilada" in it["nome_arquivo"])
            assert hb_ppi["codigo_sigtap"] == "0202010503"
            assert hb_ppi["selecionado_padrao"] is True
            assert hb_ppi["conflito_mesmo_sigtap"] is True
            assert hb_lab["selecionado_padrao"] is False
            assert hb_lab["conflito_mesmo_sigtap"] is True

            # Confirmar apenas os selecionados em modo mesclar
            selecionados = [
                {"codigo_sigtap": it["codigo_sigtap"], "valor_contrato": it["valor_contrato"]}
                for it in itens
                if it["selecionado_padrao"] and it["codigo_sigtap"]
            ]
            r_conf = client.post(
                "/api/settings/exames-permitidos/importar-contrato/confirmar",
                json={"itens": selecionados, "modo": "mesclar"},
            )
            assert r_conf.status_code == 200, r_conf.text
            conf = r_conf.json()
            assert conf["total_recebidos"] == 3

            # Verifica que valor_combinado foi atualizado e valor_sa permaneceu intacto!
            pot = db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == "0202010600")).first()
            assert pot is not None
            assert pot.valor_combinado == 19.60
            assert pot.valor_sa == 1.85  # Intacto!

            hb = db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == "0202010503")).first()
            assert hb is not None
            assert hb.valor_combinado == 12.78  # PPI prevaleceu!
            assert hb.valor_sa == 7.86  # Intacto!

            # Modo mesclar preservou o valor combinado pré-existente da Ureia
            ureia = db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == "0202010694")).first()
            assert ureia is not None and ureia.valor_combinado == 9.99
        finally:
            app.dependency_overrides.clear()


def test_importacao_xlsx_csv_docx_modo_substituir_e_rbac():
    """Valida upload XLSX, CSV e DOCX, substituição de contrato local e bloqueio RBAC."""
    engine = _criar_db_memoria()
    with Session(engine) as db:
        admin, comum = _seed_basico(db)
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user_senha_ok] = lambda: comum
        client = TestClient(app)
        try:
            # Usuário comum bloqueado
            r_rbac = client.post(
                "/api/settings/exames-permitidos/importar-contrato/preview",
                files={"file": ("tabela.csv", b"EXAME;VALOR\nHemograma completo;9,90\n", "text/csv")},
            )
            assert r_rbac.status_code == 403

            app.dependency_overrides[get_current_user_senha_ok] = lambda: admin

            # 1) XLSX
            wb = Workbook()
            ws = wb.active
            ws.append(["ITEM", "EXAME", "VALOR"])
            ws.append(["01", "Hemograma completo", 8.50])
            ws.append(["02", "0202010473 - Dosagem de glicose", 4.25])
            buf_xlsx = io.BytesIO()
            wb.save(buf_xlsx)

            r_xlsx = client.post(
                "/api/settings/exames-permitidos/importar-contrato/preview",
                files={
                    "file": (
                        "contrato.xlsx",
                        buf_xlsx.getvalue(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
            )
            assert r_xlsx.status_code == 200, r_xlsx.text
            assert r_xlsx.json()["formato"] == "xlsx"
            assert r_xlsx.json()["estatisticas"]["exatos"] == 2

            # 2) DOCX
            doc = Document()
            doc.add_paragraph("EXAMES PPI")
            tbl = doc.add_table(rows=2, cols=3)
            tbl.cell(0, 0).text = "ITEM"
            tbl.cell(0, 1).text = "EXAME"
            tbl.cell(0, 2).text = "VALOR"
            tbl.cell(1, 0).text = "01"
            tbl.cell(1, 1).text = "Dosagem de potássio"
            tbl.cell(1, 2).text = "R$19,60"
            buf_docx = io.BytesIO()
            doc.save(buf_docx)

            r_docx = client.post(
                "/api/settings/exames-permitidos/importar-contrato/preview",
                files={
                    "file": (
                        "contrato.docx",
                        buf_docx.getvalue(),
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
            )
            assert r_docx.status_code == 200, r_docx.text
            assert r_docx.json()["formato"] == "docx"
            assert r_docx.json()["itens"][0]["codigo_sigtap"] == "0202010600"
            assert r_docx.json()["itens"][0]["valor_contrato"] == 19.60

            # 3) Confirmar modo substituir zera outros valor_combinado mas nunca toca valor_sa
            r_sub = client.post(
                "/api/settings/exames-permitidos/importar-contrato/confirmar",
                json={
                    "itens": [{"codigo_sigtap": "0202010600", "valor_contrato": 19.60}],
                    "modo": "substituir",
                },
            )
            assert r_sub.status_code == 200, r_sub.text
            ureia = db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == "0202010694")).first()
            assert ureia is not None and ureia.valor_combinado == 0.0
            assert ureia.valor_sa == 1.85
            s_row = db.exec(select(SystemSettings)).first()
            assert json.loads(s_row.valores_combinados_sigtap_json) == {"0202010600": 19.6}
        finally:
            app.dependency_overrides.clear()


def test_extracao_arquivo_real_guape_349_itens_se_disponivel():
    """Valida extração integral do arquivo real enviado (149 PPI + 200 Laboratoriais = 349 itens)."""
    caminho = Path(
        "/home/mateus/.gemini/antigravity/brain/41b66e37-47fe-4b1d-9205-55df06153ad8/.user_uploaded/media_1796295311242_fcd36ab9.doc"
    )
    if not caminho.exists():
        return

    from app.services.contrato_local_import_service import extrair_linhas_arquivo_contrato

    formato, linhas = extrair_linhas_arquivo_contrato(caminho.name, caminho.read_bytes())
    assert formato == "doc"
    assert len(linhas) == 349
    ppi = [x for x in linhas if x.secao == "EXAMES PPI"]
    lab = [x for x in linhas if x.secao == "EXAMES LABORATORIAIS"]
    assert len(ppi) == 149
    assert len(lab) == 200
    igra = next(x for x in ppi if x.item_numero == "146")
    assert igra.nome_arquivo == "IGRA"
    assert igra.valor_contrato == 190.00
    potassio = next(x for x in lab if "potássio" in x.nome_arquivo.lower())
    assert potassio.valor_contrato == 19.60
