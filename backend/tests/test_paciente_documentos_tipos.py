"""Cobertura dos novos tipos de documento (Tomografia, Ressonância e Ultrassom)."""

import io
import zipfile
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

import app.api.v1.paciente_documentos as pac_docs_api
from app.core.deps import get_db
from app.core.security import create_access_token
from app.main import app
from app.models.paciente_documento import PacienteDocumento
from app.models.tfd import Paciente
from app.models.user import User

NOVOS_TIPOS = {
    "TOMOGRAFIA": "Tomografia",
    "RESSONANCIA": "Ressonância",
    "ULTRASSOM": "Ultrassom",
}


def _pdf(marcador: str) -> bytes:
    return (
        b"%PDF-1.4\n%"
        + marcador.encode("utf-8")
        + b"\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"
    )


@pytest.fixture(name="ctx")
def ctx_fixture(tmp_path, monkeypatch):
    storage_docs = tmp_path / "paciente_documentos"
    storage_docs.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(pac_docs_api, "STORAGE_DOCS_DIR", storage_docs)

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    with Session(engine) as db:
        user = User(
            username="admin_tipos_docs",
            nome="Admin Tipos Documentos",
            password_hash="x",
            is_active=True,
            is_superuser=True,
            must_change_password=False,
            telas="documentos_pacientes,cfg_importar,integracoes",
        )
        paciente = Paciente(
            id=201,
            nome="ANA DOS EXAMES DE IMAGEM",
            cpf="22233344455",
            cns="700000000000201",
            codigo_prontuario="PR-00201",
            nascimento=date(1980, 3, 12),
        )
        db.add_all([user, paciente])
        db.commit()

        def override_get_db():
            yield db

        app.dependency_overrides[get_db] = override_get_db
        client = TestClient(app)
        token = create_access_token("admin_tipos_docs")
        try:
            yield {"db": db, "client": client, "token": token}
        finally:
            app.dependency_overrides.clear()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_endpoint_tipos_documento_inclui_novos_tipos(ctx):
    client: TestClient = ctx["client"]
    for rota in ("/api/paciente-documentos/tipos", "/api/paciente-documentos/tipos-documento"):
        resp = client.get(rota, headers=_auth(ctx["token"]))
        assert resp.status_code == 200, resp.text
        mapa = {item["codigo"]: item["rotulo"] for item in resp.json()}
        for codigo, rotulo in NOVOS_TIPOS.items():
            assert mapa.get(codigo) == rotulo, f"{codigo} ausente/incorreto em {rota}"
        # Mantém os tipos preexistentes
        assert mapa["MAMOGRAFIA"] == "Mamografia"
        assert mapa["OUTROS"] == "Outros"


def test_upload_aceita_e_serializa_cada_novo_tipo(ctx):
    client: TestClient = ctx["client"]
    headers = _auth(ctx["token"])

    for idx, (codigo, rotulo) in enumerate(NOVOS_TIPOS.items(), start=1):
        resp = client.post(
            "/api/paciente-documentos/upload",
            headers=headers,
            data={
                "paciente_id": "201",
                "tipo_documento": codigo,
                "titulo": f"Exame {rotulo}",
                "data_documento": f"2026-11-0{idx}",
            },
            files={"arquivo": (f"exame_{codigo.lower()}.pdf", _pdf(codigo), "application/pdf")},
        )
        assert resp.status_code == 200, resp.text
        doc = resp.json()
        assert doc["tipo_documento"] == codigo
        assert doc["tipo_documento_label"] == rotulo
        assert doc["fonte"] == "documento"
        assert doc["titulo"] == f"Exame {rotulo}"

    listagem = client.get("/api/paciente-documentos/paciente/201", headers=headers)
    assert listagem.status_code == 200, listagem.text
    body = listagem.json()
    assert body["total"] == 3
    assert {item["tipo_documento"] for item in body["itens"]} == set(NOVOS_TIPOS)
    assert {item["tipo_documento_label"] for item in body["itens"]} == set(NOVOS_TIPOS.values())

    # Filtro por cada novo tipo retorna apenas o documento correspondente
    for codigo in NOVOS_TIPOS:
        filtro = client.get(
            f"/api/paciente-documentos/paciente/201?tipo_documento={codigo}",
            headers=headers,
        )
        assert filtro.status_code == 200, filtro.text
        assert filtro.json()["total"] == 1
        assert filtro.json()["itens"][0]["tipo_documento"] == codigo


def test_tipo_invalido_continua_retornando_400(ctx):
    client: TestClient = ctx["client"]
    headers = _auth(ctx["token"])

    upload = client.post(
        "/api/paciente-documentos/upload",
        headers=headers,
        data={"paciente_id": "201", "tipo_documento": "RADIOTERAPIA"},
        files={"arquivo": ("invalido.pdf", _pdf("INVALIDO"), "application/pdf")},
    )
    assert upload.status_code == 400
    assert "RADIOTERAPIA" in upload.json()["detail"]

    filtro = client.get(
        "/api/paciente-documentos/paciente/201?tipo_documento=RADIOTERAPIA",
        headers=headers,
    )
    assert filtro.status_code == 400

    # Importação em massa também rejeita tipo padrão inválido
    buf_zip = io.BytesIO()
    with zipfile.ZipFile(buf_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("22233344455_exame.pdf", _pdf("MASSA-INVALIDA"))
    massa = client.post(
        "/api/paciente-documentos/importar-massa",
        headers=headers,
        data={"tipo_documento_padrao": "RADIOTERAPIA", "simular": "true"},
        files={"arquivo_zip": ("pacote.zip", buf_zip.getvalue(), "application/zip")},
    )
    assert massa.status_code == 400


def test_importacao_em_massa_aceita_novo_tipo_pelo_manifesto(ctx):
    client: TestClient = ctx["client"]
    db: Session = ctx["db"]
    headers = _auth(ctx["token"])

    buf_zip = io.BytesIO()
    manifesto = (
        "arquivo;cpf;tipo_documento;titulo;data_documento\n"
        "tc_ana.pdf;222.333.444-55;TOMOGRAFIA;Tomografia de Tórax;2026-11-20\n"
        "us_ana.pdf;222.333.444-55;ULTRASSOM;Ultrassom Abdominal;2026-11-21\n"
    )
    with zipfile.ZipFile(buf_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifesto.csv", manifesto.encode("utf-8"))
        zf.writestr("tc_ana.pdf", _pdf("TOMOGRAFIA-MASSA"))
        zf.writestr("us_ana.pdf", _pdf("ULTRASSOM-MASSA"))

    resp = client.post(
        "/api/paciente-documentos/importar-massa",
        headers=headers,
        data={"tipo_documento_padrao": "OUTROS", "simular": "false"},
        files={"arquivo_zip": ("pacote.zip", buf_zip.getvalue(), "application/zip")},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["importados"] == 2
    assert body["pendentes_ou_erros"] == 0

    docs = list(db.exec(select(PacienteDocumento)).all())
    assert {d.tipo_documento for d in docs} == {"TOMOGRAFIA", "ULTRASSOM"}
    assert {d.origem for d in docs} == {"importacao_massa"}
