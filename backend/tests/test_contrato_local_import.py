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


def test_previa_contrato_local_oculta_identicos_e_mantem_apenas_acionaveis():
    """A revisão lista apenas valores alterados, novos a cadastrar e não identificados.

    Itens já idênticos ao valor vigente (SIGTAP/contrato local) ficam ocultos,
    sem enviar sobrescrita na confirmação. A comparação é feita em centavos.
    """
    engine = _criar_db_memoria()
    with Session(engine) as db:
        admin, _ = _seed_basico(db)
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user_senha_ok] = lambda: admin
        client = TestClient(app)
        try:
            csv_bytes = (
                "EXAME;VALOR\n"
                "Dosagem de glicose;1,85\n"
                "Dosagem de potassio;19,60\n"
                "Hemograma completo;8,50\n"
                "Amostra ZZZ inexistente qqq;3,33\n"
                "0202019999 - Dosagem incomum;5,00\n"
            ).encode("latin-1")

            r_prev = client.post(
                "/api/settings/exames-permitidos/importar-contrato/preview",
                files={"file": ("tabela_contrato.csv", csv_bytes, "text/csv")},
            )
            assert r_prev.status_code == 200, r_prev.text
            prev = r_prev.json()
            est = prev["estatisticas"]

            assert est["total_extraidos"] == 5
            # Glicose: arquivo R$ 1,85 == valor vigente SIGTAP -> oculta.
            assert est["identicos_ocultados"] == 1
            # Potássio (1,85 -> 19,60) e Hemograma (4,11 -> 8,50).
            assert est["modificados"] == 2
            # Código SIGTAP válido (0202019999) ausente do catálogo local.
            assert est["novos"] == 1
            # Descrição sem correspondência clínica.
            assert est["nao_identificados"] == 1
            assert est["itens_revisao"] == 4

            # O arquivo inteiro continua disponível para auditoria/transparência.
            assert len(prev["itens"]) == 5
            assert any(it["nome_arquivo"] == "Dosagem de glicose" for it in prev["itens"])

            revisao = prev["itens_revisao"]
            nomes = {it["nome_arquivo"] for it in revisao}
            assert "Dosagem de glicose" not in nomes  # idêntico oculto

            por_nome = {it["nome_arquivo"]: it for it in revisao}
            potassio = por_nome["Dosagem de potassio"]
            assert potassio["classificacao"] == "modificado"
            assert potassio["codigo_sigtap"] == "0202010600"
            assert potassio["valor_sigtap_atual"] == 1.85
            assert potassio["oculto_identico"] is False

            hemograma = por_nome["Hemograma completo"]
            assert hemograma["classificacao"] == "modificado"
            assert hemograma["valor_combinado_atual"] == 5.00

            nao_identificado = por_nome["Amostra ZZZ inexistente qqq"]
            assert nao_identificado["classificacao"] == "nao_identificado"

            novo = next(it for it in revisao if it["codigo_sigtap"] == "0202019999")
            assert novo["classificacao"] == "novo"
            assert novo["precisa_criar"] is True
            assert novo["valor_contrato"] == 5.00

            # Confirmação grava somente os itens acionáveis. A glicose (idêntica)
            # não é enviada e permanece sem sobrescrita.
            r_conf = client.post(
                "/api/settings/exames-permitidos/importar-contrato/confirmar",
                json={
                    "itens": [
                        {"codigo_sigtap": "0202010600", "valor_contrato": 19.60},
                        {"codigo_sigtap": "0202020380", "valor_contrato": 8.50},
                        {
                            "codigo_sigtap": "0202019999",
                            "valor_contrato": 5.00,
                            "criar_sigtap": True,
                            "nome_exame": "DOSAGEM INCOMUM",
                        },
                    ],
                    "modo": "mesclar",
                },
            )
            assert r_conf.status_code == 200, r_conf.text
            conf = r_conf.json()
            assert conf["total_recebidos"] == 3
            assert conf["total_criados_sigtap"] == 1
            assert conf["codigos_criados_sigtap"] == ["0202019999"]

            glicose = db.exec(
                select(SigtapProcedimento).where(SigtapProcedimento.codigo == "0202010473")
            ).first()
            assert glicose is not None and glicose.valor_combinado == 0.0

            pot = db.exec(
                select(SigtapProcedimento).where(SigtapProcedimento.codigo == "0202010600")
            ).first()
            assert pot is not None
            assert pot.valor_combinado == 19.60
            assert pot.valor_sa == 1.85  # SIGTAP oficial preservado

            hemo = db.exec(
                select(SigtapProcedimento).where(SigtapProcedimento.codigo == "0202020380")
            ).first()
            assert hemo is not None
            assert hemo.valor_combinado == 8.50
            assert hemo.valor_sa == 4.11

            novo_proc = db.exec(
                select(SigtapProcedimento).where(SigtapProcedimento.codigo == "0202019999")
            ).first()
            assert novo_proc is not None
            assert novo_proc.descricao == "DOSAGEM INCOMUM"
            assert novo_proc.valor_combinado == 5.00
            assert novo_proc.valor_sa == 0.0  # valor oficial nunca é inventado
            assert novo_proc.grupo_codigo == "02"
        finally:
            app.dependency_overrides.clear()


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


def test_criar_exames_sem_sigtap_no_importador_sem_colisao_e_idempotente():
    """Cria códigos locais 99... para exames sem SIGTAP (sem colidir com legados 99999...) e sem duplicar."""
    engine = _criar_db_memoria()
    with Session(engine) as db:
        admin, _ = _seed_basico(db)
        # Simula existência de código legado 9999900100 que antes causava overflow ao gerar 99...
        db.add(
            SigtapProcedimento(
                codigo="9999900100",
                descricao="DESLOCAMENTO LEGADO",
                valor_sa=0.0,
                sem_codigo_especifico=True,
                grupo_codigo="99",
            )
        )
        db.commit()

        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user_senha_ok] = lambda: admin
        client = TestClient(app)
        try:
            # 1) Cria em lote via importador (1 auto 9900000001 + 1 código próprio LOC-ALERGIA)
            r1 = client.post(
                "/api/settings/exames-permitidos/importar-contrato/confirmar",
                json={
                    "itens": [
                        {"criar_novo": True, "nome_exame": "IGRA", "valor_contrato": 190.0},
                        {
                            "criar_novo": True,
                            "nome_exame": "PAINEL 36 ALERGENOS",
                            "codigo_interno": "LOC-ALERG36",
                            "valor_contrato": 1389.0,
                        },
                    ],
                    "modo": "mesclar",
                },
            )
            assert r1.status_code == 200, r1.text
            d1 = r1.json()
            assert d1["total_criados_sem_sigtap"] == 2
            assert d1["codigos_criados"] == ["9900000001", "LOC-ALERG36"]

            igra = db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == "9900000001")).first()
            assert igra is not None
            assert igra.descricao == "IGRA"
            assert igra.valor_sa == 0.0
            assert igra.valor_combinado == 190.0
            assert igra.sem_codigo_especifico is True
            assert igra.codigo_faturamento_sigtap == ""

            # Aparecem imediatamente na listagem de Exames Permitidos
            r_perm = client.get("/api/settings/exames-permitidos")
            assert r_perm.status_code == 200
            cods_perm = {p["codigo"]: p for p in r_perm.json()["procedimentos_sigtap"]}
            assert "9900000001" in cods_perm
            assert cods_perm["9900000001"]["valor_combinado"] == 190.0
            assert cods_perm["9900000001"]["sem_codigo_especifico"] is True
            assert "LOC-ALERG36" in cods_perm

            # 2) Reimportar o mesmo nome (IGRA) não duplica: apenas atualiza o valor_combinado
            r2 = client.post(
                "/api/settings/exames-permitidos/importar-contrato/confirmar",
                json={
                    "itens": [
                        {"criar_novo": True, "nome_exame": "IGRA", "valor_contrato": 195.0},
                    ],
                    "modo": "mesclar",
                },
            )
            assert r2.status_code == 200, r2.text
            assert r2.json()["total_criados_sem_sigtap"] == 0
            assert r2.json()["total_atualizados"] == 1
            db.refresh(igra)
            assert igra.valor_combinado == 195.0

            # 3) Cadastro manual único via /api/lab/sigtap gera 9900000002 (não colide com 9999900100)
            r_manual = client.post(
                "/api/lab/sigtap",
                json={
                    "codigo": "",
                    "descricao": "ALUMINIO DOSAGEM NO SORO",
                    "complexidade": "NA",
                    "instrumento": "BPA-C",
                    "valor_sa": 0.0,
                    "valor_sp": 0.0,
                    "valor_sh": 0.0,
                    "valor_combinado": 26.0,
                    "sem_codigo_especifico": True,
                    "codigo_faturamento_sigtap": "",
                },
            )
            assert r_manual.status_code == 201, r_manual.text
            assert r_manual.json()["codigo"] == "9900000002"
            assert r_manual.json()["valor_combinado"] == 26.0
        finally:
            app.dependency_overrides.clear()


def test_exame_sem_sigtap_nao_vai_para_bpa_e_nao_bloqueia_criticas():
    """Exames locais 99... sem código SIGTAP de faturamento são ignorados no BPA e não bloqueiam críticas."""
    from datetime import date

    from app.models.cadastros_saude import Medico, UnidadeSaude
    from app.models.lab_fase6 import ItemSolic, Laboratorio, SolicitacaoMestre
    from app.models.tfd import Paciente
    from app.services.bpa_export_service import gerar_bpa_completo_municipio
    from app.services.cnes_criticas_service import auditar_criticas_bpa_competencia

    engine = _criar_db_memoria()
    with Session(engine) as db:
        _seed_basico(db)
        uni = UnidadeSaude(
            nome="LABORATORIO MUNICIPAL TESTE",
            cnes="2172909",
            codigo_ibge="312810",
            ativo=True,
        )
        lab = Laboratorio(nome="LAB CREDENCIADO", cnes="2172909", ativo=True)
        med = Medico(nome="DR TESTE", cns="701002806867994", cbo_codigo="223415", ativo=True)
        pac = Paciente(nome="PACIENTE BPA", cpf="52998224725", cns="701002806867994")
        proc_sem_sig = SigtapProcedimento(
            codigo="9900000001",
            descricao="IGRA",
            valor_sa=0.0,
            valor_combinado=190.0,
            instrumento="BPA-C",
            grupo_codigo="99",
            sem_codigo_especifico=True,
            codigo_faturamento_sigtap="",
        )
        db.add_all([uni, lab, med, pac, proc_sem_sig])
        db.commit()
        db.refresh(uni)
        db.refresh(lab)
        db.refresh(med)
        db.refresh(pac)
        db.refresh(proc_sem_sig)

        proc_glic = db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == "0202010473")).first()
        assert proc_glic is not None

        solic = SolicitacaoMestre(
            codigo_solicitacao="SOL-TEST-1",
            paciente_id=pac.id,
            unidade_saude_id=uni.id,
            unidade_origem_id=uni.id,
            medico_solicitante_id=med.id,
            laboratorio_id=lab.id,
            data_agendada=date(2026, 11, 10),
            status="realizado",
        )
        db.add(solic)
        db.commit()
        db.refresh(solic)

        db.add(ItemSolic(solicitacao_id=solic.id, sigtap_id=proc_sem_sig.id, quantidade=1))
        db.add(ItemSolic(solicitacao_id=solic.id, sigtap_id=proc_glic.id, quantidade=1))
        db.commit()

        criticas = auditar_criticas_bpa_competencia(db, "2026-11")
        assert criticas["total_bloqueantes"] == 0, criticas

        bpa = gerar_bpa_completo_municipio(db, "2026-11", unidade_saude_id=uni.id)
        assert "0202010473" in bpa["conteudo_out"]
        assert "9900000001" not in bpa["conteudo_out"]
        assert bpa["total_procedimentos_bpa_c"] == 1


def test_fluxo_completo_bpa_sus_vs_pagamento_contrato_laboratorio():
    """Confirma que BPA SUS usa códigos/valores SIGTAP (excluindo 99...) e o pagamento ao laboratório usa os valores do contrato."""
    from datetime import date

    from app.models.cadastros_saude import Medico, UnidadeSaude
    from app.models.lab_fase6 import (
        ItemSolic,
        LabContrato,
        LabContratoPrecoCustomizado,
        Laboratorio,
        SolicitacaoMestre,
    )
    from app.models.tfd import Paciente
    from app.services.bpa_export_service import (
        gerar_bpa_completo_municipio,
        obter_demonstrativo_faturamento,
    )
    from app.services.lab_faturamento_service import (
        obter_relatorio_prestador,
        recalcular_precos_competencia,
    )

    engine = _criar_db_memoria()
    with Session(engine) as db:
        _seed_basico(db)
        uni = UnidadeSaude(
            nome="UBS CENTRAL",
            cnes="2172909",
            codigo_ibge="312810",
            ativo=True,
        )
        lab = Laboratorio(nome="LAB CONVENIADO A", cnes="2172909", ativo=True)
        med = Medico(nome="DR CLINICO", cns="701002806867994", cbo_codigo="223415", ativo=True)
        pac = Paciente(nome="MARIA APARECIDA DA SILVA", cpf="52998224725", cns="701002806867994")
        db.add_all([uni, lab, med, pac])
        db.commit()
        db.refresh(uni)
        db.refresh(lab)
        db.refresh(med)
        db.refresh(pac)

        # 1) Exame SIGTAP padrão (valor_sa=1.85) com Valor Contrato Local importado (valor_combinado=6.50)
        proc_glic = db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == "0202010473")).first()
        assert proc_glic is not None
        proc_glic.valor_combinado = 6.50
        db.add(proc_glic)

        # 2) Código legado mapeado ao mesmo código SIGTAP (0202010473) com preço customizado de contrato R$ 8,00
        proc_pos = SigtapProcedimento(
            codigo="9999900270",
            descricao="GLICOSE POS PRANDIAL",
            valor_sa=0.0,
            valor_combinado=5.00,
            instrumento="BPA-C",
            grupo_codigo="02",
            sem_codigo_especifico=True,
            codigo_faturamento_sigtap="0202010473",
        )
        # 3) Exame extra-SUS sem código SIGTAP (R$ 190,00 no contrato local)
        proc_extra = SigtapProcedimento(
            codigo="9900000001",
            descricao="IGRA",
            valor_sa=0.0,
            valor_combinado=190.0,
            instrumento="BPA-C",
            grupo_codigo="99",
            sem_codigo_especifico=True,
            codigo_faturamento_sigtap="",
        )
        db.add_all([proc_pos, proc_extra])
        db.commit()
        db.refresh(proc_pos)
        db.refresh(proc_extra)

        contrato = LabContrato(
            laboratorio_id=lab.id,
            numero_contrato="CT-001/2026",
            data_inicio=date(2026, 1, 1),
            data_fim=date(2026, 12, 31),
            valor_total_contrato=100000.0,
            status="ativo",
        )
        db.add(contrato)
        db.commit()
        db.refresh(contrato)

        preco_custom = LabContratoPrecoCustomizado(
            contrato_id=contrato.id,
            sigtap_id=proc_pos.id,
            codigo_sigtap=proc_pos.codigo,
            valor_customizado=8.00,
            vigencia_inicio=date(2026, 1, 1),
            ativo=True,
        )
        db.add(preco_custom)

        solic = SolicitacaoMestre(
            codigo_solicitacao="SOL-FLUXO-1",
            paciente_id=pac.id,
            unidade_saude_id=uni.id,
            unidade_origem_id=uni.id,
            medico_solicitante_id=med.id,
            laboratorio_id=lab.id,
            data_agendada=date(2026, 11, 15),
            status="realizado",
        )
        db.add(solic)
        db.commit()
        db.refresh(solic)

        db.add_all([
            ItemSolic(solicitacao_id=solic.id, sigtap_id=proc_glic.id, quantidade=1),
            ItemSolic(solicitacao_id=solic.id, sigtap_id=proc_pos.id, quantidade=1),
            ItemSolic(solicitacao_id=solic.id, sigtap_id=proc_extra.id, quantidade=1),
        ])
        db.commit()

        # Recalcula e apura faturamento do laboratório
        recalc = recalcular_precos_competencia(db, lab.id, "2026-11")
        assert recalc["itens_atualizados"] == 3

        rel = obter_relatorio_prestador(db, lab.id, "2026-11", visao="concluidos")
        # Pagamento Prefeitura -> Laboratório: 6.50 + 8.00 + 190.00 = 204.50
        assert rel.valor_total_contrato == 204.50
        # Repasse SUS (SIGTAP): 1.85 + 1.85 + 0.00 = 3.70
        assert rel.valor_total_sigtap == 3.70
        por_cod = {it.codigo_procedimento: it for it in rel.itens}
        assert por_cod["0202010473"].origem_preco == "combinado_local"
        assert por_cod["9999900270"].origem_preco == "contrato_custom"
        assert por_cod["9900000001"].valor_unitario_contrato == 190.00
        assert por_cod["9900000001"].valor_unitario_sigtap == 0.00

        # Exportação BPA (.OUT) e Demonstrativo BPA SUS:
        bpa = gerar_bpa_completo_municipio(db, "2026-11", unidade_saude_id=uni.id)
        assert "0202010473" in bpa["conteudo_out"]
        assert "9999900270" not in bpa["conteudo_out"]  # convertido em 0202010473
        assert "9900000001" not in bpa["conteudo_out"]  # excluído do BPA
        assert bpa["total_exames"] == 2  # Glicose + Glicose Pós Prandial (1+1)
        assert bpa["valor_total_estimado"] == 3.70

        demo = obter_demonstrativo_faturamento(db, "2026-11", unidade_saude_id=uni.id)
        assert demo["quantidade_total_geral"] == 2
        assert demo["valor_total_ambulatorial"] == 3.70
        cods_demo = {it["codigo"] for it in demo["itens"]}
        assert cods_demo == {"0202010473"}

