"""Regressões das correções da auditoria de segurança e estabilidade."""

from datetime import date, timedelta
import io
import zipfile

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.api.v1 import indicadores as ind
from app.api.v1.paciente_documentos import (
    MAX_ZIP_UNCOMPRESSED_BYTES,
    MAX_ZIP_BYTES,
)
from app.core.config import app_url_publica
from app.core.deps import get_current_user_senha_ok, get_db
from app.core.security import create_access_token, hash_password
from app.core.zip_seguro import (
    ZipLimiteError,
    ler_zip_entry_limitado,
    validar_zip_seguro,
)
from app.main import app
from app.models.lab_fase6 import Laboratorio, SolicitacaoMestre
from app.models.settings import SystemSettings
from app.models.tfd import ExameFila, Paciente
from app.models.user import User
from app.services.pec import montar_dsn_pec
from app.services.users import ensure_first_superuser


def _sqlite_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    return engine


def test_endpoints_bpa_exigem_autenticacao_e_permissao():
    engine = _sqlite_session()
    with Session(engine) as db:
        comum = User(
            username="sem_bpa",
            password_hash="x",
            nome="Sem BPA",
            is_active=True,
            is_superuser=False,
            must_change_password=False,
            telas="farmacia_estoque",
        )
        db.add(comum)
        db.commit()
        token = create_access_token(comum.username)

        def override_db():
            yield db

        app.dependency_overrides[get_db] = override_db
        try:
            client = TestClient(app)
            for rota in (
                "/api/faturamento-bpa/resumo",
                "/api/faturamento-bpa/criticas-preventivas",
                "/api/faturamento-bpa/demonstrativo-faturamento",
                "/api/faturamento-bpa/download-out",
                "/api/faturamento-bpa/download-csv",
            ):
                assert client.get(rota).status_code == 401, rota
                assert (
                    client.get(rota, headers={"Authorization": f"Bearer {token}"}).status_code
                    == 403
                ), rota
        finally:
            app.dependency_overrides.clear()


def test_rotas_cadastros_e_producao_bloqueiam_troca_de_senha_pendente():
    engine = _sqlite_session()
    with Session(engine) as db:
        pendente = User(
            username="primeiro_acesso",
            password_hash="x",
            nome="Primeiro Acesso",
            is_active=True,
            is_superuser=True,
            must_change_password=True,
            telas="tfd",
        )
        db.add(pendente)
        db.commit()
        token = create_access_token(pendente.username)

        def override_db():
            yield db

        app.dependency_overrides[get_db] = override_db
        try:
            client = TestClient(app)
            headers = {"Authorization": f"Bearer {token}"}
            for rota in (
                "/api/medicos",
                "/api/unidades-saude",
                "/api/v1/producoes-ambulatoriais",
            ):
                assert client.get(rota, headers=headers).status_code == 403, rota
        finally:
            app.dependency_overrides.clear()


def test_zip_bomb_e_limites_de_descompressao():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("grande.pdf", b"A" * 5000)
        zf.writestr("outro.pdf", b"B" * 100)
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as zf:
        with pytest.raises(ZipLimiteError):
            validar_zip_seguro(
                zf,
                max_entradas=10,
                max_entrada_bytes=1000,
                max_total_bytes=10000,
            )
        with pytest.raises(ZipLimiteError):
            validar_zip_seguro(
                zf,
                max_entradas=1,
                max_entrada_bytes=10000,
                max_total_bytes=10000,
            )
        info = next(i for i in zf.infolist() if i.filename == "grande.pdf")
        with pytest.raises(ZipLimiteError):
            ler_zip_entry_limitado(
                zf,
                info,
                acumulado=0,
                max_entrada_bytes=999,
                max_total_bytes=10000,
            )
    assert MAX_ZIP_UNCOMPRESSED_BYTES > MAX_ZIP_BYTES  # permite ZIP de documentos comprimidos


def test_app_url_publica_nunca_usa_localhost_por_padrao(monkeypatch):
    monkeypatch.delenv("APP_URL", raising=False)
    assert app_url_publica() == "https://sigsm.duckdns.org"
    assert app_url_publica(base_url="https://prefeitura.example/") == "https://prefeitura.example"
    monkeypatch.setenv("APP_URL", "https://saude.example/")
    assert app_url_publica() == "https://saude.example"


def test_ensure_first_superuser_valida_senha_em_producao(monkeypatch):
    monkeypatch.setenv("ENV", "production")
    engine = _sqlite_session()
    with Session(engine) as db:
        with pytest.raises(ValueError):
            ensure_first_superuser(db, "admin", "admin123")
        ensure_first_superuser(db, "admin", "Guape#2026")
        admin = db.exec(select(User).where(User.username == "admin")).first()
        assert admin is not None and admin.is_superuser is True


def test_pec_dsn_escapa_credenciais_especiais():
    from sqlalchemy.engine import make_url

    dsn = montar_dsn_pec("usuario", "p@ss#1:/%", "https://pec.example:5432/caminho", "esus_bd")
    url = make_url(dsn)
    assert url.host == "pec.example"
    assert url.username == "usuario"
    assert url.password == "p@ss#1:/%"
    assert url.database == "esus_bd"


def test_settings_public_get_nao_grava_no_banco(monkeypatch):
    import app.api.v1.settings as settings_mod

    engine = _sqlite_session()
    monkeypatch.setattr(settings_mod, "engine", engine)
    out = settings_mod.ler_settings_public()
    assert out.cidade == "Guapé"
    with Session(engine) as db:
        assert db.exec(select(SystemSettings)).all() == []


def test_indicadores_mantem_agregados_com_consultas_em_lote():
    engine = _sqlite_session()
    hoje = date.today()
    with Session(engine) as db:
        pac = Paciente(nome="Paciente Teste")
        lab = Laboratorio(nome="Lab Teste")
        db.add(pac)
        db.add(lab)
        db.commit()
        db.refresh(pac)
        db.refresh(lab)
        db.add_all([
            ExameFila(
                paciente_id=pac.id,
                exame="0201 - HEMOGRAMA",
                tipo_fila="LAB",
                codigo_procedimento="0201",
                status="aguardando",
                prioridade="urgente",
                data_pedido=hoje,
                ativo=True,
            ),
            ExameFila(
                paciente_id=pac.id,
                exame="RAIO X",
                tipo_fila="IMAGEM",
                codigo_procedimento="",
                status="agendado",
                prioridade="rotina",
                data_pedido=hoje,
                data_agendada=hoje,
                ativo=True,
            ),
            ExameFila(
                paciente_id=pac.id,
                exame="RAIO X",
                tipo_fila="IMAGEM",
                codigo_procedimento="",
                status="realizado",
                prioridade="rotina",
                data_pedido=hoje - timedelta(days=2),
                data_agendada=hoje - timedelta(days=1),
                ativo=True,
            ),
            SolicitacaoMestre(
                codigo_solicitacao="SL-TESTE",
                paciente_id=pac.id,
                laboratorio_id=lab.id,
                status="agendado",
                data_agendada=hoje,
            ),
        ])
        db.commit()

        resumo = ind.resumo_impl(db, None, None)
        assert resumo["em_fila"] == 2
        assert resumo["urgentes"] == 1
        assert resumo["agendados"] == 1
        assert resumo["realizados_periodo"] == 1
        assert resumo["agenda_confirmados"] == 1
        assert resumo["tempo_medio_espera_dias"] == 1.0

        volume = ind.volume_impl(db, None, None, "aguardando,agendado,realizado")
        assert volume["total"] == 3
        assert volume["itens"][0]["tipo"] == "IMAGEM"

        agenda = ind.agenda_impl(
            db, (hoje - timedelta(days=5)).isoformat(), hoje.isoformat(), None
        )
        assert agenda["tot_confirmados"] == 2
        assert agenda["tot_realizados"] == 1

        evolucao = ind.evolucao_impl(
            db, (hoje - timedelta(days=31)).isoformat(), hoje.isoformat(), "mes", ""
        )
        assert sum(p["total"] for p in evolucao["pontos"]) == 3
        assert sum(p["realizados"] for p in evolucao["pontos"]) == 1
