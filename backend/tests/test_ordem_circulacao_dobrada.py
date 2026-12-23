"""Ordem de Circulação: modelo oficial com cabeçalho configurável, até 3
blocos de viagem (viagem dobrada) e relação de passageiros por viagem.
"""

from datetime import date
from io import BytesIO

from docx import Document
from fastapi import HTTPException
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.api.v1.tfd import (
    ViagemIn,
    criar_viagem,
    ordem_circulacao,
    ordem_circulacao_dados,
)
from app.models.settings import SystemSettings
from app.models.tfd import Motorista, Paciente, Veiculo, Viagem, ViagemPaciente
from app.models.user import User
from app.services.ordem_circulacao import gerar_ordem


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        yield db


def _admin() -> User:
    return User(
        id=1,
        username="admin",
        nome="Administrador",
        is_superuser=True,
        permite_retroativo=True,
    )


def _texto_docx(blob: bytes) -> str:
    from zipfile import ZipFile

    with ZipFile(BytesIO(blob)) as zf:
        return zf.read("word/document.xml").decode("utf-8", errors="ignore")


def test_gerar_ordem_tres_blocos_e_passageiros_agrupados():
    blob = gerar_ordem(
        cabecalho={
            "prefeitura": "Prefeitura Municipal de Cidade Teste",
            "uf": "MG",
            "mostrar_cabecalho": True,
            "mostrar_brasao": False,
        },
        motorista="JOSE DA SILVA",
        departamento="SECRETARIA DE SAUDE",
        viagens=[
            {"veiculo": "SPIN", "placa": "ABC1D23", "destino": "PASSOS", "hora_saida": "05:00"},
            {"veiculo": "KWID", "placa": "XYZ9K88", "destino": "ALFENAS", "hora_saida": "15:00"},
            {"veiculo": "SPIN", "placa": "ABC1D23", "destino": "VARGINHA", "hora_saida": "19:00"},
            {"veiculo": "IGNORADA", "placa": "ZZZ", "destino": "CIDADEXYZ", "hora_saida": "23:00"},
        ],
        passageiros=[
            {
                "viagem_indice": 1,
                "paciente_nome": "MARIA",
                "tratamento": "Cardiologia",
                "unidade": "HC",
                "hora_consulta": "08:00",
                "cidade": "PASSOS",
            },
            {
                "viagem_indice": 2,
                "paciente_nome": "JOAO",
                "tratamento": "Ortopedia",
                "unidade": "AME",
                "hora_consulta": "16:00",
                "cidade": "ALFENAS",
            },
        ],
    )
    xml = _texto_docx(blob)
    assert "PREFEITURA MUNICIPAL DE CIDADE TESTE" in xml.upper()
    assert "ESTADO DE MINAS GERAIS" in xml.upper()
    # Coluna vertical: leitura "1ª VIAGEM", "2ª VIAGEM", "3ª VIAGEM" de cima para baixo
    assert xml.count(">V</w:t>") == 3 and xml.count(">I</w:t>") == 3
    assert ">1</w:t>" in xml and ">2</w:t>" in xml and ">3</w:t>" in xml
    ordem = [xml.index(">1</w:t>"), xml.index(">V</w:t>"), xml.index(">I</w:t>"), xml.index(">A</w:t>")]
    assert ordem == sorted(ordem)
    assert "PASSOS" in xml and "ALFENAS" in xml and "VARGINHA" in xml
    assert "CIDADEXYZ" not in xml

    doc = Document(BytesIO(blob))
    # Uma única tabela (modelo oficial): 44 linhas (29 fixas + 5 + 5 + 4 passageiros)
    assert len(doc.tables) == 1
    tbl = doc.tables[0]
    assert len(tbl.rows) == 44
    # Relação de passageiros começa na linha 30 (índice 0)
    numeros = [tbl.rows[i].cells[0].text.strip() for i in range(30, 44)]
    grupos = [n for n in numeros if n]
    assert grupos == ["01", "02", "03"]
    assert tbl.rows[30].cells[1].text.strip() == "MARIA"
    assert tbl.rows[30].cells[3].text.strip() == "Cardiologia"
    # A linha "02" abre o grupo da segunda viagem, com o passageiro JOAO
    idx_02 = numeros.index("02")
    assert tbl.rows[30 + idx_02].cells[1].text.strip() == "JOAO"


def test_gerar_ordem_sem_cabecalho_nao_imprime_municipio():
    blob = gerar_ordem(
        cabecalho={
            "prefeitura": "PREFEITURA DE ALGUEM",
            "uf": "SP",
            "mostrar_cabecalho": False,
        },
        motorista="JOSE",
        viagens=[{"destino": "PASSOS"}],
    )
    xml = _texto_docx(blob).upper()
    assert "PREFEITURA DE ALGUEM" not in xml
    assert "ESTADO DE S" not in xml
    assert "ORDEM DE CIRCULA" in xml


def test_conflito_agenda_pergunta_e_confirma_viagem_dobrada(session: Session):
    session.add_all([
        Veiculo(id=1, placa="ABC1D23", modelo="SPIN", capacidade=5, status="disponivel", ativo=True),
        Motorista(id=1, nome="JOSE DA SILVA", ativo=True),
    ])
    session.commit()
    ator = _admin()
    d = date(2026, 12, 28)

    base = dict(
        destino="PASSOS",
        data_viagem=d,
        hora_saida="05:00",
        hora_retorno="14:00",
        veiculo_id=1,
        motorista_id=1,
        motorista="JOSE DA SILVA",
    )
    criar_viagem(ViagemIn(**base), db=session, ator=ator)

    # Mesmo veículo/motorista em horário sobreposto: não grava, devolve 409.
    with pytest.raises(HTTPException) as exc:
        criar_viagem(ViagemIn(**{**base, "destino": "ALFENAS"}), db=session, ator=ator)
    assert exc.value.status_code == 409
    detalhe = exc.value.detail
    assert detalhe["codigo"] == "conflito_agenda"
    assert detalhe["veiculo"] is not None
    assert detalhe["motorista"] is not None
    assert "viagem dobrada" in detalhe["mensagem"].lower()

    # Confirmando que é viagem dobrada, grava e marca a flag.
    criada = criar_viagem(
        ViagemIn(
            **{
                **base,
                "destino": "ALFENAS",
                "hora_saida": "15:00",
                "hora_retorno": "23:00",
                "confirmar_sobreposicao": True,
            }
        ),
        db=session,
        ator=ator,
    )
    assert criada.id is not None
    assert criada.viagem_dobrada is True
    gravada = session.get(Viagem, criada.id)
    assert gravada is not None and gravada.viagem_dobrada is True


def test_ordem_de_viagem_dobrada_agrupa_blocos_e_usa_configuracao(session: Session):
    session.add_all([
        SystemSettings(
            id=1,
            cidade="Cidade Teste",
            uf="MG",
            ordem_prefeitura="Prefeitura Municipal de Cidade Teste",
            ordem_departamento="Secretaria de Saúde",
        ),
        Veiculo(id=1, placa="ABC1D23", modelo="SPIN", capacidade=5, status="disponivel", ativo=True),
        Motorista(id=1, nome="JOSE DA SILVA", ativo=True),
        Paciente(id=1, nome="MARIA", nascimento=date(1980, 5, 10)),
        Paciente(id=2, nome="JOAO", nascimento=date(1975, 1, 2)),
    ])
    session.flush()

    v1 = Viagem(
        destino="PASSOS",
        data_viagem=date(2026, 12, 28),
        hora_saida="05:00",
        hora_retorno="14:00",
        veiculo_id=1,
        motorista_id=1,
        motorista="JOSE DA SILVA",
        status="agendada",
        viagem_dobrada=True,
    )
    v2 = Viagem(
        destino="ALFENAS",
        data_viagem=date(2026, 12, 28),
        hora_saida="15:00",
        hora_retorno="23:00",
        veiculo_id=1,
        motorista_id=1,
        motorista="JOSE DA SILVA",
        status="agendada",
        viagem_dobrada=True,
    )
    session.add_all([v1, v2])
    session.flush()
    session.add_all([
        ViagemPaciente(
            viagem_id=v1.id,
            paciente_id=1,
            tratamento="Cardiologia",
            unidade="HC Passos",
            hora_consulta="08:00",
        ),
        ViagemPaciente(
            viagem_id=v2.id,
            paciente_id=2,
            tratamento="Ortopedia",
            unidade="AME Alfenas",
            hora_consulta="16:00",
        ),
    ])
    session.commit()

    ator = _admin()

    dados = ordem_circulacao_dados(v1.id, db=session, ator=ator)
    assert len(dados["viagens"]) == 2
    assert [b["destino"] for b in dados["viagens"]] == ["PASSOS", "ALFENAS"]
    assert dados["cabecalho"]["prefeitura"] == "Prefeitura Municipal de Cidade Teste"
    assert dados["departamento"] == "Secretaria de Saúde"
    por_indice = {p["viagem_indice"]: p["paciente_nome"] for p in dados["passageiros"]}
    assert por_indice == {1: "MARIA", 2: "JOAO"}

    # A ordem gerada a partir de qualquer uma das duas viagens contém os 2 blocos.
    resp = ordem_circulacao(v2.id, db=session, ator=ator)
    xml = _texto_docx(resp.body).upper()
    assert "PREFEITURA MUNICIPAL DE CIDADE TESTE" in xml
    assert "ESTADO DE MINAS GERAIS" in xml
    assert "PASSOS" in xml and "ALFENAS" in xml
    # Blocos 2 e 3 verticais presentes no documento (3 blocos do modelo)
    assert ">2</W:T>" in xml and ">3</W:T>" in xml


def test_brasao_fica_no_servidor_e_entra_no_docx(session: Session, monkeypatch, tmp_path):
    import asyncio
    import base64 as _b64

    from starlette.datastructures import UploadFile

    from app.api.v1 import settings as settings_api

    monkeypatch.setattr(settings_api, "_brasa_dir", lambda: tmp_path)
    session.add(SystemSettings(id=1, cidade="Cidade Teste", uf="MG"))
    session.add(
        Viagem(
            id=20,
            destino="PASSOS",
            data_viagem=date(2026, 12, 28),
            hora_saida="05:00",
            hora_retorno="14:00",
            motorista="JOSE",
            status="agendada",
        )
    )
    session.commit()

    png = _b64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
    )
    upload = UploadFile(filename="brasao.png", file=BytesIO(png))
    out = asyncio.run(settings_api.enviar_brasao_servidor(arquivo=upload, db=session, _=None))
    assert out.brasao_url == "/api/settings/brasao"
    assert (tmp_path / "brasao.png").is_file()

    resp = ordem_circulacao(20, db=session, ator=_admin())
    from zipfile import ZipFile

    with ZipFile(BytesIO(resp.body)) as zf:
        assert any(n.startswith("word/media/") for n in zf.namelist())

    # Remover apaga o arquivo do servidor e limpa a configuração.
    out2 = settings_api.remover_brasao_servidor(db=session, _=None)
    assert out2.brasao_url == ""
    assert not (tmp_path / "brasao.png").exists()


def test_ordem_respeita_desligar_cabecalho_nas_configuracoes(session: Session):
    session.add_all([
        SystemSettings(
            id=1,
            cidade="Cidade Teste",
            uf="MG",
            ordem_cabecalho_ativo=False,
        ),
        Viagem(
            id=10,
            destino="PASSOS",
            data_viagem=date(2026, 12, 28),
            hora_saida="05:00",
            hora_retorno="14:00",
            motorista="JOSE",
            status="agendada",
        ),
    ])
    session.commit()
    resp = ordem_circulacao(10, db=session, ator=_admin())
    xml = _texto_docx(resp.body).upper()
    assert "PREFEITURA MUNICIPAL DE CIDADE TESTE" not in xml
    assert "ESTADO DE MINAS GERAIS" not in xml
    assert "ORDEM DE CIRCULA" in xml
