import io
import zipfile
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

import app.api.v1.paciente_documentos as pac_docs_api
import app.services.laudo_storage as laudo_storage_svc
from app.core.deps import get_db
from app.core.security import create_access_token
from app.main import app
from app.models.lab_fase6 import Laboratorio, LabResultadoArquivo, SolicitacaoMestre
from app.models.paciente_documento import PacienteDocumento
from app.models.tfd import Paciente
from app.models.user import User

PDF_MINIMO = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"
PDF_LAB = b"%PDF-1.4\n%LAUDO-LAB\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
PDF_MAMOGRAFIA = b"%PDF-1.4\n%MAMOGRAFIA\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"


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
            username="admin_docs",
            nome="Admin Documentos",
            password_hash="x",
            is_active=True,
            is_superuser=True,
            must_change_password=False,
            telas="tfd,documentos_pacientes,integracoes",
        )
        u_hospital = User(
            username="hospital_raiox",
            nome="Operador Hospital Raio-X",
            password_hash="x",
            is_active=True,
            is_superuser=False,
            must_change_password=False,
            telas="documentos_pacientes",
            acoes='{"documentos_pacientes": ["ver", "criar"]}',
        )
        u_sem_perm = User(
            username="sem_permissao",
            nome="Usuário Sem Acesso",
            password_hash="x",
            is_active=True,
            is_superuser=False,
            must_change_password=False,
            telas="farmacia_estoque",
        )
        db.add_all([u_admin, u_hospital, u_sem_perm])

        p1 = Paciente(
            id=101,
            nome="MARIA DA SILVA",
            cpf="111.222.333-44",
            cns="700000000000101",
            codigo_prontuario="PR-00101",
            nascimento=date(1975, 5, 10),
        )
        p2 = Paciente(
            id=102,
            nome="JOAO PEREIRA",
            cpf="55566677788",
            cns="700000000000102",
            codigo_prontuario="PR-00102",
            nascimento=date(1982, 8, 20),
        )
        db.add_all([p1, p2])

        lab = Laboratorio(id=1, nome="Lab Central", ativo=True)
        db.add(lab)
        db.commit()

        solic = SolicitacaoMestre(
            id=50,
            codigo_solicitacao="SL-2026-000050",
            paciente_id=101,
            laboratorio_id=1,
            data_agendada=date(2026, 11, 20),
            status="realizado",
        )
        db.add(solic)
        db.commit()

        arq_lab = laudo_storage_svc.salvar_arquivo_laudo(
            db=db,
            solicitacao_id=50,
            paciente_id=101,
            laboratorio_id=1,
            nome_original="hemograma_maria.pdf",
            conteudo_bytes=PDF_LAB,
            usuario_nome="Lab Central",
        )

        def override_get_db():
            yield db

        app.dependency_overrides[get_db] = override_get_db
        client = TestClient(app)

        tokens = {
            "admin": create_access_token("admin_docs"),
            "hospital": create_access_token("hospital_raiox"),
            "sem_perm": create_access_token("sem_permissao"),
        }
        try:
            yield {"db": db, "client": client, "tokens": tokens, "arq_lab": arq_lab}
        finally:
            app.dependency_overrides.clear()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_upload_listagem_unificada_filtro_e_download(ctx):
    client: TestClient = ctx["client"]
    tok_hosp = ctx["tokens"]["hospital"]
    arq_lab: LabResultadoArquivo = ctx["arq_lab"]

    # 1. Rejeita arquivo não-PDF
    r_bad = client.post(
        "/api/paciente-documentos/upload",
        headers=_auth(tok_hosp),
        data={"paciente_id": "101", "tipo_documento": "PEDIDO_RAIO_X", "titulo": "Inválido"},
        files={"arquivo": ("teste.txt", b"nao eh pdf", "text/plain")},
    )
    assert r_bad.status_code == 400

    # 2. Upload válido por perfil externo (Hospital)
    r_up1 = client.post(
        "/api/paciente-documentos/upload",
        headers=_auth(tok_hosp),
        data={
            "paciente_id": "101",
            "tipo_documento": "PEDIDO_RAIO_X",
            "titulo": "Raio-X Tórax PA",
            "data_documento": "2026-11-25",
        },
        files={"arquivo": ("rx_torax.pdf", PDF_MINIMO, "application/pdf")},
    )
    assert r_up1.status_code == 200, r_up1.text
    doc1 = r_up1.json()
    assert doc1["tipo_documento"] == "PEDIDO_RAIO_X"
    assert doc1["fonte"] == "documento"

    # 3. Upload de Mamografia
    r_up2 = client.post(
        "/api/paciente-documentos/upload",
        headers=_auth(tok_hosp),
        data={
            "paciente_id": "101",
            "tipo_documento": "MAMOGRAFIA",
            "titulo": "Mamografia Bilateral",
            "data_documento": "2026-11-26",
        },
        files={"arquivo": ("mamografia.pdf", PDF_MAMOGRAFIA, "application/pdf")},
    )
    assert r_up2.status_code == 200

    # 4. Listagem unificada deve conter os 2 documentos + 1 laudo de laboratório
    r_list = client.get("/api/paciente-documentos/paciente/101", headers=_auth(tok_hosp))
    assert r_list.status_code == 200
    body = r_list.json()
    assert body["total"] == 3
    fontes = {item["fonte"] for item in body["itens"]}
    assert fontes == {"documento", "laboratorio"}
    tipos = {item["tipo_documento"] for item in body["itens"]}
    assert {"PEDIDO_RAIO_X", "MAMOGRAFIA", "RESULTADO_EXAME"} == tipos

    # 5. Filtro por tipo_documento=MAMOGRAFIA
    r_mamo = client.get(
        "/api/paciente-documentos/paciente/101?tipo_documento=MAMOGRAFIA",
        headers=_auth(tok_hosp),
    )
    assert r_mamo.status_code == 200
    assert r_mamo.json()["total"] == 1
    assert r_mamo.json()["itens"][0]["titulo"] == "Mamografia Bilateral"

    # 6. Filtro por tipo_documento=RESULTADO_EXAME inclui o laudo de laboratório
    r_res = client.get(
        "/api/paciente-documentos/paciente/101?tipo_documento=RESULTADO_EXAME",
        headers=_auth(tok_hosp),
    )
    assert r_res.status_code == 200
    assert r_res.json()["total"] == 1
    assert r_res.json()["itens"][0]["fonte"] == "laboratorio"

    # 7. Download autenticado (header Bearer e query ?token=...) do documento e do laudo lab
    r_dl_doc = client.get(doc1["download_url"], headers=_auth(tok_hosp))
    assert r_dl_doc.status_code == 200
    assert r_dl_doc.content == PDF_MINIMO

    r_dl_query = client.get(f"{doc1['download_url']}?token={tok_hosp}")
    assert r_dl_query.status_code == 200
    assert r_dl_query.content == PDF_MINIMO

    r_dl_lab = client.get(f"/api/paciente-documentos/lab/{arq_lab.id}/download", headers=_auth(tok_hosp))
    assert r_dl_lab.status_code == 200
    assert r_dl_lab.content == PDF_LAB


def test_upload_multiplos_pdfs_formam_um_lancamento(ctx):
    client: TestClient = ctx["client"]
    db: Session = ctx["db"]
    tok_hosp = ctx["tokens"]["hospital"]
    tok_admin = ctx["tokens"]["admin"]

    r_up = client.post(
        "/api/paciente-documentos/upload",
        headers=_auth(tok_hosp),
        data={
            "paciente_id": "101",
            "tipo_documento": "RESULTADO_RAIO_X",
            "titulo": "Raio X Abdome",
            "data_documento": "2026-11-27",
            "descricao": "Incidências frente e perfil",
        },
        files=[
            ("arquivos", ("rx_abdome_frente.pdf", PDF_MINIMO, "application/pdf")),
            ("arquivos", ("rx_abdome_perfil.pdf", PDF_MAMOGRAFIA, "application/pdf")),
        ],
    )
    assert r_up.status_code == 200, r_up.text
    lote = r_up.json()
    assert lote["total"] == 2
    assert lote["titulo"] == "Raio X Abdome"
    assert len(lote["itens"]) == 2
    grupo_ids = {item["grupo_id"] for item in lote["itens"]}
    assert grupo_ids == {lote["grupo_id"]}

    # A listagem devolve os dois PDFs sob o mesmo grupo.
    r_list = client.get("/api/paciente-documentos/paciente/101", headers=_auth(tok_hosp))
    assert r_list.status_code == 200
    docs = [i for i in r_list.json()["itens"] if i["fonte"] == "documento"]
    assert len(docs) == 2
    assert {d["grupo_id"] for d in docs} == {lote["grupo_id"]}
    assert {d["nome_arquivo"] for d in docs} == {
        "rx_abdome_frente.pdf",
        "rx_abdome_perfil.pdf",
    }

    # Cada PDF continua acessível individualmente para visualizar/baixar.
    for doc in docs:
        r_dl = client.get(doc["download_url"], headers=_auth(tok_hosp))
        assert r_dl.status_code == 200
        assert r_dl.content.startswith(b"%PDF-")

    # Exclusão do lançamento inteiro desativa todos os PDFs de uma vez.
    r_del = client.delete(
        f"/api/paciente-documentos/grupo/{lote['grupo_id']}",
        headers=_auth(tok_admin),
    )
    assert r_del.status_code == 200
    assert r_del.json()["removidos"] == 2

    r_list2 = client.get("/api/paciente-documentos/paciente/101", headers=_auth(tok_hosp))
    assert [i for i in r_list2.json()["itens"] if i["fonte"] == "documento"] == []
    registros = list(
        db.exec(
            select(PacienteDocumento).where(
                PacienteDocumento.grupo_id == lote["grupo_id"]
            )
        ).all()
    )
    assert len(registros) == 2
    assert all(not d.ativo for d in registros)


def test_rbac_bloqueio_sem_permissao(ctx):
    client: TestClient = ctx["client"]
    tok_sem = ctx["tokens"]["sem_perm"]
    tok_hosp = ctx["tokens"]["hospital"]

    # Sem autenticação -> 401
    assert client.get("/api/paciente-documentos/paciente/101").status_code == 401

    # Usuário sem permissão -> 403 em todos os endpoints
    assert client.get("/api/paciente-documentos/paciente/101", headers=_auth(tok_sem)).status_code == 403
    assert (
        client.post(
            "/api/paciente-documentos/upload",
            headers=_auth(tok_sem),
            data={"paciente_id": "101", "tipo_documento": "OUTROS"},
            files={"arquivo": ("a.pdf", PDF_MINIMO, "application/pdf")},
        ).status_code
        == 403
    )
    assert client.get(f"/api/paciente-documentos/lab/{ctx['arq_lab'].id}/download", headers=_auth(tok_sem)).status_code == 403

    # Perfil Hospital tem apenas ["ver", "criar"], não tem "excluir" -> 403 ao tentar excluir
    r_up = client.post(
        "/api/paciente-documentos/upload",
        headers=_auth(tok_hosp),
        data={"paciente_id": "101", "tipo_documento": "RESULTADO_RAIO_X", "titulo": "RX"},
        files={"arquivo": ("rx.pdf", PDF_MINIMO, "application/pdf")},
    )
    doc_id = r_up.json()["id_registro"]
    assert client.delete(f"/api/paciente-documentos/{doc_id}", headers=_auth(tok_hosp)).status_code == 403


def test_importacao_em_massa_zip_csv_e_nomenclatura(ctx):
    client: TestClient = ctx["client"]
    db: Session = ctx["db"]
    tok_admin = ctx["tokens"]["admin"]

    qtd_pacientes_antes = len(list(db.exec(select(Paciente)).all()))

    # Monta ZIP com manifesto.csv cruzando por CPF, CNS e paciente_id + 1 inexistente
    buf_zip = io.BytesIO()
    manifesto_csv = (
        "arquivo;cpf;cns;paciente_id;tipo_documento;titulo;data_documento\n"
        "laudo_maria.pdf;111.222.333-44;;;MAMOGRAFIA;Mamografia Campanha;2026-11-15\n"
        "rx_joao.pdf;;700000000000102;;RESULTADO_RAIO_X;RX Joelho;16/11/2026\n"
        "nao_existe.pdf;99988877766;;;OUTROS;Sem Paciente;2026-11-16\n"
    )
    with zipfile.ZipFile(buf_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifesto.csv", manifesto_csv.encode("utf-8"))
        zf.writestr("laudo_maria.pdf", PDF_MAMOGRAFIA)
        zf.writestr("rx_joao.pdf", PDF_MINIMO)
        zf.writestr("nao_existe.pdf", PDF_MINIMO)

    # 1. Prévia (simular=true) não grava no banco
    r_prev = client.post(
        "/api/paciente-documentos/importar-massa",
        headers=_auth(tok_admin),
        data={"tipo_documento_padrao": "OUTROS", "simular": "true"},
        files={"arquivo_zip": ("pacote.zip", buf_zip.getvalue(), "application/zip")},
    )
    assert r_prev.status_code == 200, r_prev.text
    prev = r_prev.json()
    assert prev["simulacao"] is True
    assert prev["importados"] == 2
    assert prev["pendentes_ou_erros"] == 1
    assert len(list(db.exec(select(PacienteDocumento)).all())) == 0

    # 2. Execução (simular=false) grava os 2 válidos e não cria paciente novo
    r_exec = client.post(
        "/api/paciente-documentos/importar-massa",
        headers=_auth(tok_admin),
        data={"tipo_documento_padrao": "OUTROS", "simular": "false"},
        files={"arquivo_zip": ("pacote.zip", buf_zip.getvalue(), "application/zip")},
    )
    assert r_exec.status_code == 200, r_exec.text
    res = r_exec.json()
    assert res["simulacao"] is False
    assert res["importados"] == 2
    assert res["pendentes_ou_erros"] == 1
    assert len(list(db.exec(select(Paciente)).all())) == qtd_pacientes_antes
    assert len(list(db.exec(select(PacienteDocumento)).all())) == 2

    # 3. Re-importação idempotente marca como duplicado
    r_dup = client.post(
        "/api/paciente-documentos/importar-massa",
        headers=_auth(tok_admin),
        data={"tipo_documento_padrao": "OUTROS", "simular": "false"},
        files={"arquivo_zip": ("pacote.zip", buf_zip.getvalue(), "application/zip")},
    )
    assert r_dup.status_code == 200
    assert r_dup.json()["duplicados"] == 2
    assert r_dup.json()["importados"] == 0

    # 4. ZIP sem manifesto usando padrão de nomenclatura por CPF / ID
    buf_zip2 = io.BytesIO()
    with zipfile.ZipFile(buf_zip2, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("55566677788_pedido.pdf", PDF_LAB)
        zf.writestr("ID_101_outro.pdf", PDF_MINIMO)

    r_nome = client.post(
        "/api/paciente-documentos/importar-massa",
        headers=_auth(tok_admin),
        data={"tipo_documento_padrao": "PEDIDO_RAIO_X", "simular": "false"},
        files={"arquivo_zip": ("sem_manifesto.zip", buf_zip2.getvalue(), "application/zip")},
    )
    assert r_nome.status_code == 200, r_nome.text
    assert r_nome.json()["usou_manifesto"] is False
    assert r_nome.json()["importados"] == 2
    assert len(list(db.exec(select(PacienteDocumento)).all())) == 4
