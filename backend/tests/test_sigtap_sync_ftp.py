"""Sincronização do SIGTAP via FTP oficial da TUP (DATASUS).

A Tabela Unificada deve ser obtida do mesmo modo que a Tabela SIA: conexão
anônima ao FTP, listagem do diretório oficial e download do .zip mensal.
Endereço oficial: ftp://ftp2.datasus.gov.br/pub/sistemas/tup/downloads
"""

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.models import tfd  # noqa: F401  (registra tfd_pacientes para as FKs)
from app.models.integracoes import IntegrationSettings
from app.services import sigtap_sync


class FakeFTP:
    """Substitui ftplib.FTP registrando host/diretório e servindo arquivos."""

    instances: list["FakeFTP"] = []
    files: dict[str, bytes] = {}

    def __init__(self, host: str, timeout: int | None = None):
        self.host = host
        self.timeout = timeout
        self.diretorio: str | None = None
        FakeFTP.instances.append(self)

    def login(self):
        return "230 ok"

    def cwd(self, diretorio: str):
        self.diretorio = diretorio

    def nlst(self):
        return list(FakeFTP.files)

    def retrbinary(self, cmd: str, callback):
        nome = cmd.split(" ", 1)[1]
        callback(FakeFTP.files[nome])

    def quit(self):
        return "221 bye"

    def close(self):
        pass


@pytest.fixture(autouse=True)
def _limpar_fake():
    FakeFTP.instances = []
    FakeFTP.files = {}
    yield
    FakeFTP.instances = []
    FakeFTP.files = {}


def _instalar_fake(monkeypatch):
    monkeypatch.setattr(sigtap_sync.ftplib, "FTP", FakeFTP)


def test_descobrir_arquivos_ftp_usa_host_e_diretorio_tup(monkeypatch):
    _instalar_fake(monkeypatch)
    FakeFTP.files = {
        "TabelaUnificada_202610_v2610271043.zip": b"PK-antigo",
        "TabelaUnificada_202611_v2611051737.zip": b"PK-novo",
        "TabelaUnificada_202609_v2609181304.zip": b"PK-set",
        "outro_arquivo.zip": b"PK-ruido",
    }

    arqs = sigtap_sync._descobrir_arquivos_ftp("2026-11")

    assert arqs == [("2026-11", "TabelaUnificada_202611_v2611051737.zip")]
    assert FakeFTP.instances, "a descoberta deve abrir conexão FTP"
    inst = FakeFTP.instances[0]
    assert inst.host == "ftp2.datasus.gov.br"
    assert inst.diretorio == "/pub/sistemas/tup/downloads"


def test_descobrir_sem_competencia_ordena_versao_mais_recente(monkeypatch):
    _instalar_fake(monkeypatch)
    FakeFTP.files = {
        "TabelaUnificada_202610_v2610271043.zip": b"PK-out",
        "TabelaUnificada_202611_v2611051737.zip": b"PK-novo",
        "TabelaUnificada_202611_v2610010000.zip": b"PK-revisao-antiga",
    }

    arqs = sigtap_sync._descobrir_arquivos_ftp()

    assert arqs[0] == ("2026-11", "TabelaUnificada_202611_v2611051737.zip")
    assert arqs[1] == ("2026-11", "TabelaUnificada_202611_v2610010000.zip")
    assert arqs[2][0] == "2026-10"


def test_baixar_tabela_prioriza_ftp_e_nao_usa_portal(monkeypatch):
    _instalar_fake(monkeypatch)
    conteudo = b"PK\x03\x04conteudo-oficial"
    FakeFTP.files = {"TabelaUnificada_202611_v2611051737.zip": conteudo}

    def _portal_nao_deveria_ser_chamado(*args, **kwargs):
        raise AssertionError("o portal só deve ser usado como fallback do FTP")

    monkeypatch.setattr(
        sigtap_sync, "_descobrir_links_portal", _portal_nao_deveria_ser_chamado
    )

    pacote = sigtap_sync.baixar_tabela_unificada_datasus(
        competencia="2026-11", timeout=1, max_retries=1
    )

    assert pacote == (
        "2026-11",
        "TabelaUnificada_202611_v2611051737.zip",
        conteudo,
    )
    for inst in FakeFTP.instances:
        assert inst.host == "ftp2.datasus.gov.br"
        assert inst.diretorio == "/pub/sistemas/tup/downloads"


def test_baixar_tabela_usa_portal_como_fallback_quando_ftp_falha(monkeypatch):
    class FTPIndisponivel:
        def __init__(self, *args, **kwargs):
            raise ConnectionError("FTP bloqueado na rede")

    monkeypatch.setattr(sigtap_sync.ftplib, "FTP", FTPIndisponivel)
    monkeypatch.setattr(
        sigtap_sync,
        "_descobrir_links_portal",
        lambda competencia=None, timeout=5: [
            ("2026-11", "http://exemplo/TabelaUnificada_202611.zip")
        ],
    )
    monkeypatch.setattr(
        sigtap_sync,
        "_baixar_url_zip",
        lambda url, timeout=5: b"PK\x03\x04fallback",
    )

    pacote = sigtap_sync.baixar_tabela_unificada_datasus(
        competencia="2026-11", timeout=1, max_retries=1
    )

    assert pacote == (
        "2026-11",
        "TabelaUnificada_202611.zip",
        b"PK\x03\x04fallback",
    )


def test_sigtap_ftp_url_aponta_para_tup_oficial():
    assert (
        sigtap_sync.SIGTAP_FTP_URL
        == "ftp://ftp2.datasus.gov.br/pub/sistemas/tup/downloads"
    )
    assert sigtap_sync.FTP_HOST == "ftp2.datasus.gov.br"
    assert sigtap_sync.FTP_DIR == "/pub/sistemas/tup/downloads"


def test_sync_indisponivel_devolve_link_do_ftp_tup(monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(IntegrationSettings(id=1))
        session.commit()

        monkeypatch.setattr(
            sigtap_sync,
            "baixar_tabela_unificada_datasus",
            lambda *args, **kwargs: None,
        )
        res = sigtap_sync.executar_sync_automatica_sigtap(session)

    assert res["ok"] is False
    assert res["status"] == "INDISPONIVEL"
    assert res["link_oficial"] == sigtap_sync.SIGTAP_FTP_URL
    assert "FTP oficial do DATASUS/TUP" in res["mensagem"]
