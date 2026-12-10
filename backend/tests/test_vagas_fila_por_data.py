"""Vagas por data para filas de exame de sangue (calendário + liberação).

Cobre:
1. ``vagas_padrao_dia`` no cadastro de tipos de fila (POST/PUT/GET);
2. ``GET /api/vagas/calendario`` reportando fim de semana, feriado/bloqueio,
   laboratório fechado no dia da semana e dia útil válido;
3. ``POST /api/vagas/fila/liberar`` criando cotas apenas nos dias válidos e
   ignorando (com motivo) fim de semana/feriado/laboratório fechado;
4. ``POST /api/vagas/fila/remover`` removendo dias livres e preservando dias
   com ocupação;
5. isolamento do teto mensal por tipo de fila (``LabOrcamentoFila``).
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    FilaPsf,
    LabFeriadoBloqueio,
    LabOrcamentoFila,
    Laboratorio,
    LabVagaFila,
    VagaLab,
)
from app.models.settings import SystemSettings
from app.models.tfd import Paciente, TipoFila
from app.models.user import User
from app.services.lab_fase6 import criar_solicitacao_mestre
from app.services.lab_orcamento_fila_service import saldo_disponivel_fila

MES_REF = (date.today().year + 2, 3)  # março de um ano futuro
DESCRICAO_FERIADO = "Aniversário da cidade"


def _primeiro_dia_semana(ano: int, mes: int, weekday: int) -> date:
    """Primeira data do mês caindo no dia da semana informado (0=seg ... 6=dom)."""
    primeiro = date(ano, mes, 1)
    return primeiro + timedelta(days=(weekday - primeiro.weekday()) % 7)


def _competencia(dia: date) -> str:
    return dia.strftime("%Y-%m")


@pytest.fixture(name="db")
def db_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(
            User(
                id=1,
                username="admin.vagas.fila",
                password_hash="hash",
                nome="Administrador Vagas Fila",
                is_superuser=True,
                is_active=True,
                must_change_password=False,
            )
        )
        db.add_all(
            [
                Laboratorio(
                    id=1,
                    nome="Municipal",
                    ativo=True,
                    dias_funcionamento_semana="0,1,2,3,4",
                ),
                # Fecha na quarta-feira (2) para exercitar o bloqueio por dia.
                Laboratorio(
                    id=2,
                    nome="Lab Sem Quarta",
                    ativo=True,
                    dias_funcionamento_semana="0,1,3,4",
                ),
                Paciente(
                    id=1,
                    nome="Paciente Teste",
                    cpf="12345678901",
                    cns="898000000000002",
                    ativo=True,
                ),
                SigtapProcedimento(
                    id=1,
                    codigo="0202020380",
                    descricao="HEMOGLOBINA GLICOSILADA",
                    valor_sa=5.0,
                ),
                SystemSettings(id=1),
            ]
        )
        db.commit()
        yield db


@pytest.fixture(name="client")
def client_fixture(db: Session):
    anteriores = dict(app.dependency_overrides)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user_senha_ok] = lambda: db.get(User, 1)
    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()
    app.dependency_overrides.update(anteriores)


def _criar_tipo_fila(
    client: TestClient, nome: str, codigo: str, vagas_padrao_dia: int
) -> dict:
    r = client.post(
        "/api/tfd/tipos",
        json={
            "nome": nome,
            "codigo": codigo,
            "tipo_fila": "EXAME_LABORATORIAL",
            "vagas_padrao_dia": vagas_padrao_dia,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_vagas_padrao_dia_roundtrip_no_cadastro_de_tipos(client: TestClient):
    fila_a = _criar_tipo_fila(client, "FILA SANGUE A", "31", 25)
    fila_b = _criar_tipo_fila(client, "FILA SANGUE B", "32", 15)
    assert fila_a["vagas_padrao_dia"] == 25
    assert fila_b["vagas_padrao_dia"] == 15

    lista = client.get("/api/tfd/tipos", params={"q": "FILA SANGUE"})
    assert lista.status_code == 200, lista.text
    por_nome = {t["nome"]: t for t in lista.json()["data"]}
    assert por_nome["FILA SANGUE A"]["vagas_padrao_dia"] == 25
    assert por_nome["FILA SANGUE B"]["vagas_padrao_dia"] == 15

    # Atualização parcial preserva a categoria e altera só a sugestão diária.
    r = client.put(
        f"/api/tfd/tipos/{fila_a['id']}",
        json={"nome": "FILA SANGUE A", "vagas_padrao_dia": 30},
    )
    assert r.status_code == 200, r.text
    assert r.json()["vagas_padrao_dia"] == 30
    assert r.json()["tipo_fila"] == "EXAME_LABORATORIAL"

    detalhe = client.get("/api/tfd/tipos", params={"q": "FILA SANGUE A"})
    assert detalhe.status_code == 200, detalhe.text
    assert detalhe.json()["data"][0]["vagas_padrao_dia"] == 30


def test_calendario_fila_reporta_bloqueios_e_dia_valido(
    db: Session, client: TestClient
):
    ano, mes = MES_REF
    fila = _criar_tipo_fila(client, "CALENDARIO SANGUE", "40", 25)

    sabado = _primeiro_dia_semana(ano, mes, 5)
    domingo = _primeiro_dia_semana(ano, mes, 6)
    feriado = _primeiro_dia_semana(ano, mes, 3)  # quinta-feira
    util = _primeiro_dia_semana(ano, mes, 1)  # terça-feira
    quarta_fechada = _primeiro_dia_semana(ano, mes, 2)  # quarta-feira

    db.add(
        LabFeriadoBloqueio(
            data=feriado,
            descricao=DESCRICAO_FERIADO,
            bloquear_agendamento=True,
            laboratorio_id=None,
        )
    )
    db.commit()

    r = client.get(
        "/api/vagas/calendario",
        params={
            "month": f"{ano}-{mes:02d}",
            "laboratorio_id": 1,
            "tipo_fila_id": fila["id"],
        },
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["mes"] == f"{ano}-{mes:02d}"
    dias = {d["data"]: d for d in corpo["dias"]}
    assert len(dias) == 31  # todos os dias do mês

    dia_sabado = dias[sabado.isoformat()]
    assert dia_sabado["fim_semana"] is True
    assert dia_sabado["valido"] is False
    assert "Fim de semana" in dia_sabado["motivo_bloqueio"]

    dia_domingo = dias[domingo.isoformat()]
    assert dia_domingo["fim_semana"] is True
    assert dia_domingo["valido"] is False

    dia_feriado = dias[feriado.isoformat()]
    assert dia_feriado["feriado"] is True
    assert dia_feriado["feriado_bloqueante"] is True
    assert DESCRICAO_FERIADO in dia_feriado["feriado_descricao"]
    assert dia_feriado["valido"] is False
    assert DESCRICAO_FERIADO in dia_feriado["motivo_bloqueio"]

    dia_util = dias[util.isoformat()]
    assert dia_util["valido"] is True
    assert dia_util["motivo_bloqueio"] == ""
    assert dia_util["laboratorio_funciona"] is True
    assert dia_util["vagas_padrao_dia"] == 25

    # Laboratório que não funciona na quarta-feira.
    r2 = client.get(
        "/api/vagas/calendario",
        params={
            "month": f"{ano}-{mes:02d}",
            "laboratorio_id": 2,
            "tipo_fila_id": fila["id"],
        },
    )
    assert r2.status_code == 200, r2.text
    dias_lab2 = {d["data"]: d for d in r2.json()["dias"]}
    dia_quarta = dias_lab2[quarta_fechada.isoformat()]
    assert dia_quarta["laboratorio_funciona"] is False
    assert dia_quarta["valido"] is False
    assert "não funciona" in dia_quarta["motivo_bloqueio"]


def test_liberar_vagas_fila_por_data_cria_so_dias_validos(
    db: Session, client: TestClient
):
    ano, mes = MES_REF
    fila = _criar_tipo_fila(client, "LIBERAR SANGUE", "41", 10)

    util = _primeiro_dia_semana(ano, mes, 1)  # terça
    sabado = _primeiro_dia_semana(ano, mes, 5)
    feriado = _primeiro_dia_semana(ano, mes, 3)  # quinta
    quarta_fechada = _primeiro_dia_semana(ano, mes, 2)  # quarta

    db.add(
        LabFeriadoBloqueio(
            data=feriado,
            descricao=DESCRICAO_FERIADO,
            bloquear_agendamento=True,
        )
    )
    db.commit()

    r = client.post(
        "/api/vagas/fila/liberar",
        json={
            "laboratorio_id": 1,
            "tipo_fila_id": fila["id"],
            "dias": [
                {"data": util.isoformat(), "vagas": 10},
                {"data": sabado.isoformat(), "vagas": 5},
                {"data": feriado.isoformat(), "vagas": 4},
            ],
        },
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    por_data = {d["data"]: d for d in corpo["dias"]}
    assert por_data[util.isoformat()]["criado"] is True
    assert por_data[util.isoformat()]["ignorado"] is False
    assert por_data[sabado.isoformat()]["ignorado"] is True
    assert "Fim de semana" in por_data[sabado.isoformat()]["motivo"]
    assert por_data[feriado.isoformat()]["ignorado"] is True
    assert DESCRICAO_FERIADO in por_data[feriado.isoformat()]["motivo"]
    assert corpo["total_liberadas"] == 1
    assert corpo["total_ignoradas"] == 2

    rows = list(
        db.exec(
            select(LabVagaFila).where(
                LabVagaFila.laboratorio_id == 1,
                LabVagaFila.tipo_fila_id == fila["id"],
            )
        ).all()
    )
    assert len(rows) == 1
    assert rows[0].data == util
    assert rows[0].vagas_totais == 10
    assert rows[0].vagas_ocupadas == 0

    # Redefinição do total (complementar=False) e acréscimo (complementar=True).
    r = client.post(
        "/api/vagas/fila/liberar",
        json={
            "laboratorio_id": 1,
            "tipo_fila_id": fila["id"],
            "dias": [{"data": util.isoformat(), "vagas": 12}],
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["total_atualizadas"] == 1
    r = client.post(
        "/api/vagas/fila/liberar",
        json={
            "laboratorio_id": 1,
            "tipo_fila_id": fila["id"],
            "dias": [{"data": util.isoformat(), "vagas": 3}],
            "complementar": True,
        },
    )
    assert r.status_code == 200, r.text
    db.expire_all()
    row = db.exec(
        select(LabVagaFila).where(
            LabVagaFila.laboratorio_id == 1,
            LabVagaFila.tipo_fila_id == fila["id"],
            LabVagaFila.data == util,
        )
    ).one()
    assert row.vagas_totais == 15

    # Laboratório fechado na quarta: dia recusado com motivo.
    r = client.post(
        "/api/vagas/fila/liberar",
        json={
            "laboratorio_id": 2,
            "tipo_fila_id": fila["id"],
            "dias": [{"data": quarta_fechada.isoformat(), "vagas": 6}],
        },
    )
    assert r.status_code == 200, r.text
    info = r.json()["dias"][0]
    assert info["ignorado"] is True
    assert "não funciona" in info["motivo"]
    assert r.json()["total_liberadas"] == 0
    assert (
        db.exec(
            select(LabVagaFila).where(
                LabVagaFila.laboratorio_id == 2,
                LabVagaFila.data == quarta_fechada,
            )
        ).first()
        is None
    )


def test_remover_vagas_fila_preserva_dia_ocupado(db: Session, client: TestClient):
    ano, mes = MES_REF
    fila = _criar_tipo_fila(client, "REMOVER SANGUE", "42", 5)
    dia_livre = _primeiro_dia_semana(ano, mes, 1)
    dia_ocupado = _primeiro_dia_semana(ano, mes, 2)

    db.add_all(
        [
            LabVagaFila(
                laboratorio_id=1,
                tipo_fila_id=fila["id"],
                tipo_fila_nome="REMOVER SANGUE",
                data=dia_livre,
                vagas_totais=5,
                vagas_ocupadas=0,
            ),
            LabVagaFila(
                laboratorio_id=1,
                tipo_fila_id=fila["id"],
                tipo_fila_nome="REMOVER SANGUE",
                data=dia_ocupado,
                vagas_totais=5,
                vagas_ocupadas=2,
            ),
        ]
    )
    db.commit()

    r = client.post(
        "/api/vagas/fila/remover",
        json={
            "laboratorio_id": 1,
            "tipo_fila_id": fila["id"],
            "datas": [dia_livre.isoformat(), dia_ocupado.isoformat()],
        },
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"removidas": 1, "preservadas": 1}

    db.expire_all()
    restantes = list(
        db.exec(
            select(LabVagaFila).where(
                LabVagaFila.laboratorio_id == 1,
                LabVagaFila.tipo_fila_id == fila["id"],
            )
        ).all()
    )
    assert len(restantes) == 1
    assert restantes[0].data == dia_ocupado
    # Preservado: total reduzido ao número efetivamente ocupado.
    assert restantes[0].vagas_totais == 2
    assert restantes[0].vagas_ocupadas == 2


def test_orcamento_por_fila_isola_saldo_e_bloqueia_excesso(
    db: Session, client: TestClient
):
    ano, mes = MES_REF
    dia = _primeiro_dia_semana(ano, mes, 1)
    competencia = _competencia(dia)

    fila_a = _criar_tipo_fila(client, "ORCAMENTO SANGUE A", "43", 10)
    fila_b = _criar_tipo_fila(client, "ORCAMENTO SANGUE B", "44", 10)

    db.add_all(
        [
            LabOrcamentoFila(
                competencia=competencia,
                tipo_fila_id=fila_a["id"],
                tipo_fila_nome="ORCAMENTO SANGUE A",
                teto_mensal=Decimal("1.00"),
            ),
            LabOrcamentoFila(
                competencia=competencia,
                tipo_fila_id=fila_b["id"],
                tipo_fila_nome="ORCAMENTO SANGUE B",
                teto_mensal=Decimal("100.00"),
            ),
            FilaPsf(
                id=1,
                paciente_id=1,
                unidade_psf="PSF Central",
                data_solicitacao=dia - timedelta(days=5),
                status="na_fila",
                fila_id=fila_a["id"],
                tipo_fila="ORCAMENTO SANGUE A",
                sigtap_ids_json="[1]",
            ),
            FilaPsf(
                id=2,
                paciente_id=1,
                unidade_psf="PSF Central",
                data_solicitacao=dia - timedelta(days=5),
                status="na_fila",
                fila_id=fila_b["id"],
                tipo_fila="ORCAMENTO SANGUE B",
                sigtap_ids_json="[1]",
            ),
        ]
    )
    db.commit()

    saldo_b_antes = saldo_disponivel_fila(db, competencia, fila_b["id"])
    assert saldo_b_antes == Decimal("100.00")

    with pytest.raises(HTTPException) as exc:
        criar_solicitacao_mestre(
            db,
            paciente_id=1,
            data_agendada=dia,
            laboratorio_id=1,
            sigtap_ids=[1],
            origem_fila_id=1,
            agendado_por="admin.vagas.fila",
        )
    assert exc.value.status_code == 400
    assert "fila" in str(exc.value.detail).lower()

    # A fila A estourou seu próprio teto; a fila B permanece intacta.
    assert saldo_disponivel_fila(db, competencia, fila_b["id"]) == saldo_b_antes
    assert saldo_disponivel_fila(db, competencia, fila_a["id"]) == Decimal("1.00")

    # Nenhuma solicitação foi criada pela tentativa bloqueada.
    from app.models.lab_fase6 import SolicitacaoMestre

    assert db.exec(select(SolicitacaoMestre)).first() is None

    # E a fila B ainda pode agendar dentro do próprio teto.
    mestre = criar_solicitacao_mestre(
        db,
        paciente_id=1,
        data_agendada=dia,
        laboratorio_id=1,
        sigtap_ids=[1],
        origem_fila_id=2,
        agendado_por="admin.vagas.fila",
    )
    assert mestre.origem_fila_id == 2
    assert saldo_disponivel_fila(db, competencia, fila_b["id"]) == Decimal("95.00")


def test_agendamento_individual_consome_cota_da_fila_por_data(
    db: Session, client: TestClient
):
    """A cota da fila no dia é a fonte de verdade na marcação individual."""
    ano, mes = MES_REF
    fila_tipo = _criar_tipo_fila(client, "COTA SANGUE DIA", "45", 1)
    dia = _primeiro_dia_semana(ano, mes, 1)  # terça
    sabado = _primeiro_dia_semana(ano, mes, 5)

    db.add_all(
        [
            LabVagaFila(
                laboratorio_id=1,
                tipo_fila_id=fila_tipo["id"],
                tipo_fila_nome="COTA SANGUE DIA",
                data=dia,
                vagas_totais=1,
                vagas_ocupadas=0,
            ),
            # Cota indevida criada fora do endpoint (fim de semana): a marcação
            # individual precisa recusar mesmo assim.
            LabVagaFila(
                laboratorio_id=1,
                tipo_fila_id=fila_tipo["id"],
                tipo_fila_nome="COTA SANGUE DIA",
                data=sabado,
                vagas_totais=5,
                vagas_ocupadas=0,
            ),
            FilaPsf(
                id=1,
                paciente_id=1,
                unidade_psf="PSF Central",
                data_solicitacao=dia - timedelta(days=5),
                status="na_fila",
                fila_id=fila_tipo["id"],
                sigtap_ids_json="[1]",
            ),
            FilaPsf(
                id=2,
                paciente_id=1,
                unidade_psf="PSF Central",
                data_solicitacao=dia - timedelta(days=5),
                status="na_fila",
                fila_id=fila_tipo["id"],
                sigtap_ids_json="[1]",
            ),
            FilaPsf(
                id=3,
                paciente_id=1,
                unidade_psf="PSF Central",
                data_solicitacao=dia - timedelta(days=5),
                status="na_fila",
                fila_id=fila_tipo["id"],
                sigtap_ids_json="[1]",
            ),
        ]
    )
    db.commit()

    mestre = criar_solicitacao_mestre(
        db,
        paciente_id=1,
        data_agendada=dia,
        laboratorio_id=1,
        sigtap_ids=[1],
        origem_fila_id=1,
        agendado_por="admin.vagas.fila",
    )
    assert mestre.id is not None

    db.expire_all()
    cota = db.exec(
        select(LabVagaFila).where(
            LabVagaFila.laboratorio_id == 1,
            LabVagaFila.tipo_fila_id == fila_tipo["id"],
            LabVagaFila.data == dia,
        )
    ).one()
    assert cota.vagas_ocupadas == 1
    # A cota própria da fila não abre cota legada agregada em VagaLab.
    assert db.exec(select(VagaLab)).first() is None

    # Esgotou a única vaga da fila no dia.
    with pytest.raises(HTTPException) as exc:
        criar_solicitacao_mestre(
            db,
            paciente_id=1,
            data_agendada=dia,
            laboratorio_id=1,
            sigtap_ids=[1],
            origem_fila_id=2,
            agendado_por="admin.vagas.fila",
        )
    assert exc.value.status_code == 400
    assert "Sem vaga livre" in str(exc.value.detail)

    # Marcar a fila no sábado é recusado mesmo com cota indevida cadastrada.
    with pytest.raises(HTTPException) as exc_sabado:
        criar_solicitacao_mestre(
            db,
            paciente_id=1,
            data_agendada=sabado,
            laboratorio_id=1,
            sigtap_ids=[1],
            origem_fila_id=3,
            agendado_por="admin.vagas.fila",
        )
    assert exc_sabado.value.status_code == 400
    assert "Fim de semana" in str(exc_sabado.value.detail)


def test_tipo_fila_fora_de_exame_laboratorial_e_recusado(
    db: Session, client: TestClient
):
    tipo = TipoFila(
        nome="CONSULTA ESPECIALIZADA",
        codigo="99",
        tipo_fila="REGULACAO_GERAL",
        ativo=True,
    )
    db.add(tipo)
    db.commit()
    db.refresh(tipo)

    r = client.post(
        "/api/vagas/fila/liberar",
        json={
            "laboratorio_id": 1,
            "tipo_fila_id": tipo.id,
            "dias": [{"data": _primeiro_dia_semana(*MES_REF, 1).isoformat(), "vagas": 5}],
        },
    )
    assert r.status_code == 400, r.text
    assert "exame" in r.json()["detail"].lower()
