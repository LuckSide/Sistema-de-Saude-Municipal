import hashlib
import io
import random
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

import app.api.v1.paciente_documentos as pac_docs_api
import app.services.laudo_storage as laudo_storage_svc
from app.core.deps import get_db
from app.core.security import create_access_token
from app.main import app
from app.models.compressao_documentos import DocumentCompressionSettings
from app.models.lab_fase6 import Laboratorio, LabResultadoArquivo, SolicitacaoMestre
from app.models.paciente_documento import PacienteDocumento
from app.models.tfd import Paciente
from app.models.user import User
from app.services import document_classifier as classifier
from app.services import document_compression as compressor
from app.services import document_compression_worker as worker
from app.services.laudo_storage import buscar_laudo_duplicado
from app.services.pdf_laudo_matcher import extrair_texto_pdf


# ---------------------------------------------------------------------------
# Fixtures / geradores
# ---------------------------------------------------------------------------

def _criar_pdf_texto(path: Path, texto: str) -> None:
    stream = f"BT /F1 12 Tf 72 720 Td ({texto}) Tj ET".encode("latin-1", errors="replace")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offs = [0]
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n".encode() + b"0000000000 65535 f \n"
    for off in offs[1:]:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    path.write_bytes(bytes(out))


def _pdf_texto_bytes(texto: str) -> bytes:
    tmp = Path("/tmp/codex_test_pdf.pdf")
    _criar_pdf_texto(tmp, texto)
    data = tmp.read_bytes()
    tmp.unlink(missing_ok=True)
    return data


def _pagina_papel(w=2480, h=3508) -> Image.Image:
    """Simula digitalização de folha com texto e ruído leve (PNG grande, JPEG menor)."""
    random.seed(7)
    im = Image.new("RGB", (w, h), "white")
    px = im.load()
    # fundo levemente ruidoso (como scanner real)
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            v = 244 + (x * 7 + y * 13) % 12
            px[x, y] = (v, v, v)
            if x + 1 < w:
                px[x + 1, y] = (v, v, v)
            if y + 1 < h:
                px[x, y + 1] = (v, v, v)
    d = ImageDraw.Draw(im)
    for y in range(220, int(h * 0.9), 64):
        x = 170
        while x < w - 260:
            comp = 60 + (x * 31 + y * 17) % 180
            d.rectangle((x, y, x + comp, y + 14), fill=(25, 25, 25))
            x += comp + 34
    return im


def _imagem_exame() -> Image.Image:
    """Simula radiografia: fundo escuro e degradê contínuo de cinzas."""
    im = Image.new("L", (900, 1100), 12)
    d = ImageDraw.Draw(im)
    for i in range(0, 700, 3):
        d.ellipse((180 + i // 6, 200 + i // 8, 520 + i // 5, 700 - i // 10), fill=30 + i // 6)
    for i in range(0, 400, 4):
        d.line((60, 150 + i, 840, 180 + i), fill=60 + i // 4, width=2)
    return im.convert("RGB")


@pytest.fixture(name="ctx")
def ctx_fixture(tmp_path, monkeypatch):
    storage_docs = tmp_path / "paciente_documentos"
    storage_laudos = tmp_path / "laudos"
    storage_docs.mkdir(parents=True, exist_ok=True)
    storage_laudos.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(pac_docs_api, "STORAGE_DOCS_DIR", storage_docs)
    monkeypatch.setattr(laudo_storage_svc, "STORAGE_BASE_DIR", storage_laudos)

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        u_admin = User(
            username="admin_comp",
            nome="Admin Compressão",
            password_hash="x",
            is_active=True,
            is_superuser=True,
            must_change_password=False,
            telas="integracoes,documentos_pacientes,tfd",
        )
        u_sem = User(
            username="sem_comp",
            nome="Sem Acesso",
            password_hash="x",
            is_active=True,
            is_superuser=False,
            must_change_password=False,
            telas="farmacia_estoque",
        )
        db.add_all([u_admin, u_sem])
        p = Paciente(
            id=201,
            nome="MARIA TESTE",
            cpf="111.222.333-44",
            cns="700000000000201",
            codigo_prontuario="PR-00201",
            nascimento=date(1980, 1, 1),
        )
        db.add(p)
        db.add(Laboratorio(id=1, nome="Lab Teste", ativo=True))
        db.add(
            SolicitacaoMestre(
                id=1,
                codigo_solicitacao="SL-2026-000001",
                paciente_id=201,
                laboratorio_id=1,
                data_agendada=date(2026, 1, 1),
                status="realizado",
            )
        )
        db.commit()

        def override_get_db():
            yield db

        app.dependency_overrides[get_db] = override_get_db
        client = TestClient(app)
        tokens = {
            "admin": create_access_token("admin_comp"),
            "sem": create_access_token("sem_comp"),
        }
        try:
            yield {
                "db": db,
                "client": client,
                "tokens": tokens,
                "storage_docs": storage_docs,
                "storage_laudos": storage_laudos,
            }
        finally:
            app.dependency_overrides.clear()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _criar_documento_papel(db: Session, docs_dir: Path, paciente_id: int = 201) -> PacienteDocumento:
    docs_dir.mkdir(parents=True, exist_ok=True)
    path = docs_dir / "mamo.png"
    _pagina_papel().save(path, format="PNG", compress_level=0)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    doc = PacienteDocumento(
        paciente_id=paciente_id,
        tipo_documento="MAMOGRAFIA",
        titulo="Mamografia",
        nome_arquivo_original="mamo.png",
        nome_arquivo_sistema=path.name,
        caminho_storage=str(path),
        sha256_hash=sha,
        sha256_arquivo_atual=sha,
        tamanho_bytes=path.stat().st_size,
        tamanho_original_bytes=path.stat().st_size,
        mime_type="image/png",
        origem="upload_manual",
        ativo=True,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


def _criar_laudo_texto(db: Session, laudos_dir: Path, texto: str | None = None) -> LabResultadoArquivo:
    laudos_dir.mkdir(parents=True, exist_ok=True)
    texto = texto or (
        "PACIENTE MARIA TESTE CPF 111.222.333-44 HEMOGRAMA COMPLETO "
        + "VALOR NORMAL 123.45 " * 100
    )
    path = laudos_dir / "laudo_teste.pdf"
    _criar_pdf_texto(path, texto)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    arq = LabResultadoArquivo(
        solicitacao_id=1,
        paciente_id=201,
        laboratorio_id=1,
        nome_arquivo_original="laudo_teste.pdf",
        nome_arquivo_sistema=path.name,
        caminho_storage=str(path),
        sha256_hash=sha,
        sha256_arquivo_atual=sha,
        tamanho_bytes=path.stat().st_size,
        tamanho_original_bytes=path.stat().st_size,
        mime_type="application/pdf",
        texto_extraido=texto,
        arquivos_originais_json='[{"nome":"laudo_teste.pdf","sha256":"%s"}]' % sha,
        enviado_por="Lab Teste",
        ativo=True,
    )
    db.add(arq)
    db.commit()
    db.refresh(arq)
    return arq


# ---------------------------------------------------------------------------
# Upload/download/importação de imagens
# ---------------------------------------------------------------------------

def test_upload_imagens_download_e_validacao(ctx):
    client: TestClient = ctx["client"]
    tok = ctx["tokens"]["admin"]

    buf = io.BytesIO()
    _pagina_papel(600, 800).save(buf, format="JPEG", quality=90)
    jpeg = buf.getvalue()
    buf2 = io.BytesIO()
    _imagem_exame().save(buf2, format="PNG")
    png = buf2.getvalue()

    r = client.post(
        "/api/paciente-documentos/upload",
        headers=_auth(tok),
        data={"paciente_id": "201", "tipo_documento": "MAMOGRAFIA", "titulo": "Mamo imagem"},
        files=[
            ("arquivos", ("mamo.jpg", jpeg, "image/jpeg")),
            ("arquivos", ("rx.png", png, "image/png")),
        ],
    )
    assert r.status_code == 200, r.text
    lote = r.json()
    assert lote["total"] == 2
    mimes = {item["mime_type"] for item in lote["itens"]}
    assert mimes == {"image/jpeg", "image/png"}
    assert all(item["status_compressao"] == "PENDENTE" for item in lote["itens"])

    for item in lote["itens"]:
        dl = client.get(item["download_url"], headers=_auth(tok))
        assert dl.status_code == 200
        assert dl.headers["content-type"].startswith(("image/jpeg", "image/png"))
        assert dl.content.startswith((b"\xff\xd8\xff", b"\x89PNG"))
        assert dl.content[:20]

    # Extensão/texto inválido, assinatura falsa e extensão divergente
    for nome, conteudo, mime in [
        ("teste.txt", b"nao eh imagem", "text/plain"),
        ("falsa.png", b"conteudo qualquer", "image/png"),
        ("falso.jpg", png, "image/jpeg"),
        ("pdf_errado.jpg", b"%PDF-1.4\n%%EOF\n", "image/jpeg"),
    ]:
        bad = client.post(
            "/api/paciente-documentos/upload",
            headers=_auth(tok),
            data={"paciente_id": "201", "tipo_documento": "OUTROS"},
            files={"arquivo": (nome, conteudo, mime)},
        )
        assert bad.status_code == 400, (nome, bad.text)

    # Sem permissão
    neg = client.get("/api/paciente-documentos/paciente/201", headers=_auth(ctx["tokens"]["sem"]))
    assert neg.status_code == 403


def test_importacao_massa_zip_com_imagem(ctx):
    client: TestClient = ctx["client"]
    tok = ctx["tokens"]["admin"]
    buf = io.BytesIO()
    _pagina_papel(500, 700).save(buf, format="PNG")
    png = buf.getvalue()
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifesto.csv", "arquivo;cpf;tipo_documento;titulo\nmamo.png;111.222.333-44;MAMOGRAFIA;Mamo\n")
        zf.writestr("mamo.png", png)
    r = client.post(
        "/api/paciente-documentos/importar-massa",
        headers=_auth(tok),
        data={"tipo_documento_padrao": "OUTROS", "simular": "false"},
        files={"arquivo_zip": ("p.zip", zbuf.getvalue(), "application/zip")},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["importados"] == 1
    assert body["total_arquivos_zip"] == 1


# ---------------------------------------------------------------------------
# Classificador / motor
# ---------------------------------------------------------------------------

def test_classificador_papel_vs_exame_e_pdf_texto(tmp_path):
    papel = tmp_path / "papel.png"
    _pagina_papel(1240, 1754).save(papel)
    cls = classifier.classificar_documento(papel, "image/png")
    assert cls.perfil == classifier.PERFIL_DOCUMENTO
    assert cls.confianca >= 0.72

    exame = tmp_path / "exame.jpg"
    _imagem_exame().save(exame, quality=92)
    cls2 = classifier.classificar_documento(exame, "image/jpeg")
    assert cls2.perfil == classifier.PERFIL_PRESERVAR

    pdf = tmp_path / "texto.pdf"
    _criar_pdf_texto(pdf, "LAUDO DE HEMOGRAMA COM TEXTO")
    cls3 = classifier.classificar_documento(pdf, "application/pdf")
    assert cls3.perfil == classifier.PERFIL_PRESERVAR


def test_motor_preservar_png_lossless_e_documento_limite_300dpi(tmp_path):
    # PNG no perfil PRESERVAR: pixels idênticos
    im = Image.new("RGB", (1000, 1000))
    px = im.load()
    for y in range(1000):
        for x in range(1000):
            px[x, y] = ((x * 3) % 256, (y * 5) % 256, ((x + y) * 2) % 256)
    src = tmp_path / "gradiente.png"
    im.save(src, compress_level=1)
    res = compressor.processar_arquivo(src, "image/png", "PRESERVAR")
    assert res.status == compressor.STATUS_COMPRIMIDO, res.motivo
    with Image.open(src) as a, Image.open(res.destino) as b:
        assert a.size == b.size
        assert a.convert("RGBA").tobytes() == b.convert("RGBA").tobytes()
    assert res.tamanho_bytes < src.stat().st_size

    # Imagem DOCUMENTO: reduz para no máximo 4961 px no maior lado (300 DPI A3)
    grande = tmp_path / "grande.jpg"
    _pagina_papel(4200, 5200).save(grande, format="JPEG", quality=98)
    res2 = compressor.processar_arquivo(grande, "image/jpeg", "DOCUMENTO")
    assert res2.status == compressor.STATUS_COMPRIMIDO, res2.motivo
    assert res2.mime_type == "image/jpeg"
    with Image.open(res2.destino) as out:
        assert max(out.size) <= compressor.DOCUMENT_MAX_LADO_PX
        assert min(out.size) > 2000  # continua legível (~300 DPI A4)
        out.verify()


def test_motor_pdf_texto_lossless_e_assinado_ignorado(tmp_path):
    texto = "PACIENTE MARIA CPF 111.222.333-44 HEMOGRAMA " + "RESULTADO NORMAL 10.0 " * 120
    pdf = tmp_path / "laudo.pdf"
    _criar_pdf_texto(pdf, texto)
    original_bytes = pdf.read_bytes()
    res = compressor.processar_arquivo(pdf, "application/pdf", "PRESERVAR")
    assert res.status == compressor.STATUS_COMPRIMIDO, res.motivo
    assert extrair_texto_pdf(original_bytes) == extrair_texto_pdf(res.destino.read_bytes())
    assert res.tamanho_bytes < len(original_bytes)
    assert compressor._validar_pdf_sem_perda(pdf, res.destino)

    # Assinado: ignora sem tocar
    assinado = tmp_path / "assinado.pdf"
    assinado.write_bytes(original_bytes.replace(b"%%EOF\n", b"% /ByteRange [0 0 0 0] /Sig /adbe.pkcs7\n%%EOF\n"))
    res2 = compressor.processar_arquivo(assinado, "application/pdf", "PRESERVAR")
    assert res2.status == compressor.STATUS_IGNORADO
    assert "assinatura" in res2.motivo.lower()


def test_motor_pdf_digitalizado_e_rasterizado_300dpi(tmp_path):
    scan = tmp_path / "scan.pdf"
    _pagina_papel(2480, 3508).save(scan, "PDF", resolution=300.0)
    orig_size = scan.stat().st_size
    res = compressor.processar_arquivo(scan, "application/pdf", "DOCUMENTO")
    assert res.status == compressor.STATUS_COMPRIMIDO, res.motivo
    assert res.tamanho_bytes < orig_size
    orig_paginas = compressor._paginas_info(scan)
    novas_paginas = compressor._paginas_info(res.destino)
    assert len(orig_paginas) == len(novas_paginas) == 1
    assert abs(orig_paginas[0][0] - novas_paginas[0][0]) < 1
    assert abs(orig_paginas[0][1] - novas_paginas[0][1]) < 1


# ---------------------------------------------------------------------------
# Worker / fila / API / agendamento
# ---------------------------------------------------------------------------

def test_worker_processa_documento_e_laudo_sem_reprocessar(ctx):
    db: Session = ctx["db"]
    doc = _criar_documento_papel(db, ctx["storage_docs"])
    old_doc_path = Path(doc.caminho_storage)
    old_doc_sha = doc.sha256_hash
    arq = _criar_laudo_texto(db, ctx["storage_laudos"])
    old_lab_path = Path(arq.caminho_storage)
    old_lab_sha = arq.sha256_hash
    old_lab_json = arq.arquivos_originais_json
    old_texto = arq.texto_extraido

    cfg = worker.obter_settings(db)
    cfg.hora_inicio = "00:00"
    cfg.hora_fim = "23:59"
    cfg.limite_minutos = 90
    db.add(cfg)
    db.commit()

    run = worker.executar_ciclo(db, sleep_fn=lambda _s: None)
    assert run is not None
    assert run.status == "CONCLUIDA"
    assert run.total_arquivos == 2
    assert run.processados == 2
    assert run.comprimidos == 2
    assert run.erros == 0

    db.expire_all()
    doc = db.get(PacienteDocumento, doc.id)
    arq = db.get(LabResultadoArquivo, arq.id)
    assert doc.status_compressao == "COMPRIMIDO"
    assert doc.perfil_compressao == "DOCUMENTO"
    assert doc.mime_type == "image/jpeg"
    assert doc.sha256_hash == old_doc_sha  # identidade original preservada
    assert doc.sha256_arquivo_atual != old_doc_sha
    assert doc.caminho_storage != str(old_doc_path)
    assert Path(doc.caminho_storage).exists()
    assert not old_doc_path.exists()

    assert arq.status_compressao == "COMPRIMIDO"
    assert arq.sha256_hash == old_lab_sha
    assert arq.arquivos_originais_json == old_lab_json
    assert arq.texto_extraido == old_texto
    assert arq.sha256_arquivo_atual != old_lab_sha
    assert Path(arq.caminho_storage).exists()
    assert not old_lab_path.exists()
    assert extrair_texto_pdf(Path(arq.caminho_storage).read_bytes()) == extrair_texto_pdf(_pdf_texto_bytes(old_texto or ""))

    # Fila vazia: nada é reprocessado
    assert worker.informacoes_fila(db)["total"] == 0
    with pytest.raises(worker.SemDocumentosPendentesError):
        worker.criar_run_manual(db, db.get(User, 1))
    # Mesma janela não cria segunda execução automática
    assert worker.executar_ciclo(db, sleep_fn=lambda _s: None) is None
    assert worker.informacoes_fila(db)["total"] == 0

    # Deduplicação de laudo continua usando o hash original
    dup = buscar_laudo_duplicado(
        db,
        paciente_id=201,
        solicitacao_id=999,
        hashes_novos={old_lab_sha},
        texto_extraido=old_texto,
    )
    assert dup is not None
    assert dup[0].id == arq.id


def test_worker_laudo_duplicado_mesmo_caminho_nao_quebra_irmao(ctx):
    db: Session = ctx["db"]
    arq1 = _criar_laudo_texto(db, ctx["storage_laudos"])
    arq2 = _criar_laudo_texto(db, ctx["storage_laudos"])
    assert arq1.caminho_storage == arq2.caminho_storage
    caminho_antigo = Path(arq1.caminho_storage)

    cfg = worker.obter_settings(db)
    cfg.hora_inicio = "00:00"
    cfg.hora_fim = "23:59"
    db.add(cfg)
    db.commit()

    run = worker.executar_ciclo(db, sleep_fn=lambda _s: None)
    assert run is not None
    assert run.status == "CONCLUIDA"
    assert run.comprimidos == 2
    assert run.erros == 0

    db.expire_all()
    arq1 = db.get(LabResultadoArquivo, arq1.id)
    arq2 = db.get(LabResultadoArquivo, arq2.id)
    assert arq1.status_compressao == "COMPRIMIDO"
    assert arq2.status_compressao == "COMPRIMIDO"
    assert Path(arq1.caminho_storage).exists()
    assert Path(arq2.caminho_storage).exists()
    assert not caminho_antigo.exists()


def test_worker_erro_com_retentativa_limitada(ctx):
    db: Session = ctx["db"]
    doc = _criar_documento_papel(db, ctx["storage_docs"])
    Path(doc.caminho_storage).unlink()  # força erro
    cfg = worker.obter_settings(db)
    cfg.hora_inicio = "00:00"
    cfg.hora_fim = "23:59"
    db.add(cfg)
    db.commit()
    for i in range(3):
        run = worker.criar_run_manual(db, db.get(User, 1))
        assert run.total_arquivos == 1
        worker.processar_run(db, run.id, sleep_fn=lambda _s: None)
        db.expire_all()
        doc = db.get(PacienteDocumento, doc.id)
        assert doc.status_compressao == "ERRO"
        assert doc.compressao_tentativas == i + 1
    assert worker.informacoes_fila(db)["total"] == 0


def test_worker_pausa_cancela_e_limite_de_tempo(ctx):
    db: Session = ctx["db"]
    _criar_documento_papel(db, ctx["storage_docs"])
    run = worker.criar_run_manual(db, db.get(User, 1))
    worker.pausar_run(db)
    db.expire_all()
    assert db.get(worker.DocumentCompressionRun, run.id).status == "PAUSADA"
    worker.retomar_run(db)
    db.expire_all()
    assert db.get(worker.DocumentCompressionRun, run.id).status == "SOLICITADO"
    worker.cancelar_run(db)
    db.expire_all()
    assert db.get(worker.DocumentCompressionRun, run.id).status == "CANCELADA"
    assert db.get(worker.DocumentCompressionRun, run.id).ativa_marker is None
    assert worker.informacoes_fila(db)["total"] == 1  # documento continua pendente

    # Limite de tempo já estourado => PARCIAL sem processar
    run2 = worker.criar_run_manual(db, db.get(User, 1))
    worker.processar_run(db, run2.id, inicio_monotonic=worker.time.monotonic() - 99999)
    db.expire_all()
    r2 = db.get(worker.DocumentCompressionRun, run2.id)
    assert r2.status == "PARCIAL"
    assert r2.processados == 0
    assert worker.informacoes_fila(db)["total"] == 1


def test_janela_e_pacing():
    cfg = DocumentCompressionSettings(hora_inicio="01:00", hora_fim="05:00")
    # 02:00 BRT = 05:00 UTC (considerando fuso de São Paulo UTC-3)
    dentro = worker.janela_info(cfg, datetime(2026, 3, 10, 5, 0, tzinfo=timezone.utc))
    assert dentro["dentro"] is True
    assert dentro["janela_ref"] == "2026-03-10"
    fora = worker.janela_info(cfg, datetime(2026, 3, 10, 9, 0, tzinfo=timezone.utc))
    assert fora["dentro"] is False

    cfg2 = DocumentCompressionSettings(hora_inicio="23:00", hora_fim="02:00")
    assert worker.janela_info(cfg2, datetime(2026, 3, 10, 4, 0, tzinfo=timezone.utc))["dentro"] is True

    sleeps: list[float] = []
    dur = worker._duracao_com_pacing(1.0, 1.0, "EQUILIBRADO", None, sleeps.append)
    assert dur == pytest.approx(2.0, abs=0.05)  # alvo 0.5 CPU => 1s trabalho + 1s pausa
    assert sum(sleeps) == pytest.approx(1.0, abs=0.05)
    sleeps.clear()
    dur_econ = worker._duracao_com_pacing(1.0, 1.0, "ECONOMICO", None, sleeps.append)
    assert dur_econ == pytest.approx(3.0, abs=0.05)  # pausa limitada a 2s


def test_api_configuracao_execucao_pausa_retomada_cancelar(ctx):
    client: TestClient = ctx["client"]
    tok = ctx["tokens"]["admin"]

    r = client.get("/api/compressao-documentos/status", headers=_auth(tok))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["config"]["hora_inicio"] == "01:00"
    assert body["fila"]["total"] == 0
    assert body["execucao_ativa"] is None

    # Sem permissão
    assert client.get("/api/compressao-documentos/status", headers=_auth(ctx["tokens"]["sem"])).status_code == 403

    # Configuração inválida e válida
    bad = client.put(
        "/api/compressao-documentos/configuracao",
        headers=_auth(tok),
        json={"habilitado": True, "hora_inicio": "25:00", "hora_fim": "05:00", "ritmo": "EQUILIBRADO", "limite_minutos": 30},
    )
    assert bad.status_code == 400
    ok = client.put(
        "/api/compressao-documentos/configuracao",
        headers=_auth(tok),
        json={"habilitado": True, "hora_inicio": "23:00", "hora_fim": "03:00", "ritmo": "ECONOMICO", "limite_minutos": 45},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["config"]["ritmo"] == "ECONOMICO"
    assert ok.json()["config"]["limite_minutos"] == 45

    # Sem pendências não dispara
    r_empty = client.post("/api/compressao-documentos/executar", headers=_auth(tok))
    assert r_empty.status_code == 400

    db: Session = ctx["db"]
    _criar_documento_papel(db, ctx["storage_docs"])
    r1 = client.post("/api/compressao-documentos/executar", headers=_auth(tok))
    assert r1.status_code == 200, r1.text
    run_id = r1.json()["execucao"]["id"]
    assert r1.json()["execucao"]["status"] == "SOLICITADO"

    # Segunda execução simultânea é bloqueada
    r2 = client.post("/api/compressao-documentos/executar", headers=_auth(tok))
    assert r2.status_code == 409

    rp = client.post("/api/compressao-documentos/pausar", headers=_auth(tok))
    assert rp.status_code == 200
    assert rp.json()["execucao"]["status"] == "PAUSADA"

    rr = client.post("/api/compressao-documentos/retomar", headers=_auth(tok))
    assert rr.status_code == 200
    assert rr.json()["execucao"]["status"] == "SOLICITADO"

    rc = client.post("/api/compressao-documentos/cancelar", headers=_auth(tok))
    assert rc.status_code == 200
    assert rc.json()["execucao"]["status"] == "CANCELADA"
    db.expire_all()
    assert db.get(worker.DocumentCompressionRun, run_id).ativa_marker is None
    # Documento continua pendente para nova execução
    assert worker.informacoes_fila(db)["total"] == 1
