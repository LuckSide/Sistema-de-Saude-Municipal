"""Liberação mensal multi-laboratório, tipo de marcação e feriados nacionais.

Cobre:
1. ``POST /api/vagas/lote-mes/multi`` abre cotas por laboratório em uma
   transação, aplicando o tipo de marcação direta escolhido;
2. laboratório fora da matriz do tipo é rejeitado sem gravar nada;
3. ``garantir_feriados_nacionais`` é idempotente e não recria feriado que o
   usuário excluiu (salvo reimportação manual);
4. endpoint de importação manual devolve o resumo do ano.
"""

from datetime import date, timedelta

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.datas import hoje_local
from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import LabFeriadoBloqueio, Laboratorio, VagaLab
from app.models.settings import SystemSettings
from app.models.tfd import Paciente
from app.models.user import User
from app.schemas.lab_fase6 import LabTipoMarcacaoDiretaIn
from app.services.feriados_nacionais import (
    feriados_nacionais,
    garantir_feriados_nacionais,
)
from app.services.lab_fase6 import criar_solicitacao_mestre, vaga_livre
from app.services.marcacao_direta_service import (
    atualizar_matriz_laboratorios,
    criar_tipo,
)

MES_MULTI = (date.today().year + 2, 3)  # março de um ano futuro
ANO_FERIADOS = date.today().year + 5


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
                username="admin.vagas",
                password_hash="hash",
                nome="Administrador Vagas",
                is_superuser=True,
                is_active=True,
                must_change_password=False,
            )
        )
        db.add_all(
            [
                Laboratorio(id=1, nome="Municipal", ativo=True),
                Laboratorio(id=2, nome="Santa Casa", ativo=True),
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
                    descricao="HEMOGRAMA COMPLETO",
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


def _tipo_com_matriz(db: Session, nome: str, codigo: str, labs: list[int]):
    tipo = criar_tipo(
        db,
        LabTipoMarcacaoDiretaIn(
            nome=nome,
            codigo=codigo,
            limite_padrao_mensal=1000,
        ),
    )
    atualizar_matriz_laboratorios(
        db,
        tipo.id,
        [{"laboratorio_id": lid, "permitido": True} for lid in labs],
    )
    return tipo


def test_liberar_mes_multi_aplica_tipo_e_cotas_por_laboratorio(db: Session, client: TestClient):
    tipo = _tipo_com_matriz(db, "MULTI TIPO", "MULTI_TIPO", [1, 2])
    ano, mes = MES_MULTI
    r = client.post(
        "/api/vagas/lote-mes/multi",
        json={
            "ano": ano,
            "mes": mes,
            "tipo_marcacao_direta_id": tipo.id,
            "laboratorios": [
                {"laboratorio_id": 1, "vagas_diarias": 3},
                {"laboratorio_id": 2, "vagas_diarias": 5},
            ],
            "ignorar_fins_semana": True,
            "bloquear_feriados": False,
        },
    )
    assert r.status_code == 201, r.text
    corpo = r.json()
    assert len(corpo["laboratorios"]) == 2
    assert corpo["total_criadas"] > 0
    por_lab = {item["laboratorio_id"]: item for item in corpo["laboratorios"]}
    assert por_lab[1]["criadas"] > 0
    assert por_lab[2]["criadas"] > 0

    vagas = list(
        db.exec(
            select(VagaLab).where(
                VagaLab.laboratorio_id.in_([1, 2]),
                VagaLab.tipo_marcacao_direta_id == tipo.id,
            )
        ).all()
    )
    assert vagas
    assert {v.laboratorio_id for v in vagas} == {1, 2}
    assert all(v.vagas_diretas_totais in (3, 5) for v in vagas)
    assert all(v.vagas_fila_totais == 0 for v in vagas)
    # Cotas respeitam o laboratório escolhido.
    assert {v.laboratorio_id: v.vagas_diretas_totais for v in vagas} == {1: 3, 2: 5}


def test_liberar_mes_multi_rejeita_laboratorio_fora_da_matriz(db: Session, client: TestClient):
    tipo = _tipo_com_matriz(db, "SO MUNICIPAL", "SO_MUNICIPAL", [1])
    ano, mes = MES_MULTI
    r = client.post(
        "/api/vagas/lote-mes/multi",
        json={
            "ano": ano,
            "mes": mes,
            "tipo_marcacao_direta_id": tipo.id,
            "laboratorios": [
                {"laboratorio_id": 1, "vagas_diarias": 2},
                {"laboratorio_id": 2, "vagas_diarias": 2},
            ],
            "bloquear_feriados": False,
        },
    )
    assert r.status_code == 400, r.text
    assert "Santa Casa" in r.json()["detail"]
    # Nada foi gravado para o laboratório válido (transação atômica).
    assert db.exec(select(VagaLab)).first() is None


def test_feriados_nacionais_idempotentes_e_exclusao_preservada(db: Session):
    esperados = feriados_nacionais(ANO_FERIADOS)
    assert any("Sexta-feira Santa" in desc for _, desc in esperados)
    assert len(esperados) == len(feriados_nacionais(ANO_FERIADOS))

    primeiro = garantir_feriados_nacionais(db, [ANO_FERIADOS])
    assert primeiro[ANO_FERIADOS]["criados"] == len(esperados)

    # Rodar de novo no mesmo ano não duplica nada.
    segundo = garantir_feriados_nacionais(db, [ANO_FERIADOS])
    assert segundo == {}
    total = db.exec(
        select(LabFeriadoBloqueio).where(
            LabFeriadoBloqueio.data >= date(ANO_FERIADOS, 1, 1),
            LabFeriadoBloqueio.data <= date(ANO_FERIADOS, 12, 31),
        )
    ).all()
    assert len(list(total)) == len(esperados)

    # Exclusão manual é preservada no próximo boot (ano já semeado).
    alvo = next(
        f
        for f in db.exec(
            select(LabFeriadoBloqueio).where(
                LabFeriadoBloqueio.data == date(ANO_FERIADOS, 1, 1)
            )
        ).all()
    )
    db.delete(alvo)
    db.commit()
    garantir_feriados_nacionais(db, [ANO_FERIADOS])
    assert (
        db.exec(
            select(LabFeriadoBloqueio).where(
                LabFeriadoBloqueio.data == date(ANO_FERIADOS, 1, 1)
            )
        ).first()
        is None
    )

    # Reimportação manual (forcar=True) recria apenas o que falta.
    reimportado = garantir_feriados_nacionais(db, [ANO_FERIADOS], forcar=True)
    assert reimportado[ANO_FERIADOS]["criados"] == 1
    assert (
        db.exec(
            select(LabFeriadoBloqueio).where(
                LabFeriadoBloqueio.data == date(ANO_FERIADOS, 1, 1)
            )
        ).first()
        is not None
    )


def test_endpoint_importar_feriados_nacionais(db: Session, client: TestClient):
    r = client.post("/api/exames/feriados/nacionais", json={"ano": ANO_FERIADOS})
    assert r.status_code == 201, r.text
    corpo = r.json()
    assert corpo["ano"] == ANO_FERIADOS
    assert corpo["total"] == len(feriados_nacionais(ANO_FERIADOS))
    assert corpo["criados"] == corpo["total"]

    # Segunda chamada não duplica e informa os já existentes.
    r2 = client.post("/api/exames/feriados/nacionais", json={"ano": ANO_FERIADOS})
    assert r2.status_code == 201, r2.text
    assert r2.json()["criados"] == 0
    assert r2.json()["existentes"] == corpo["total"]


def test_api_criar_e_listar_vaga_com_tipo(db: Session, client: TestClient):
    tipo = _tipo_com_matriz(db, "API TIPO", "API_TIPO", [1])
    dia = date(date.today().year + 2, 5, 10)
    r = client.post(
        "/api/vagas",
        json={
            "laboratorio_id": 1,
            "data": dia.isoformat(),
            "vagas_totais": 4,
            "vagas_diretas_totais": 4,
            "tipo_marcacao_direta_id": tipo.id,
        },
    )
    assert r.status_code == 201, r.text
    corpo = r.json()
    assert corpo["tipo_marcacao_direta_id"] == tipo.id
    assert corpo["tipo_marcacao_nome"] == "API TIPO"

    lista = client.get("/api/vagas", params={"de": dia.isoformat(), "ate": dia.isoformat()})
    assert lista.status_code == 200, lista.text
    dados = lista.json()
    itens = dados["data"] if isinstance(dados, dict) else dados
    item = next(item for item in itens if item["tipo_marcacao_direta_id"] == tipo.id)
    assert item["encerrada"] is False
    assert item["vagas_livres"] == 4


@pytest.mark.parametrize("tela", ["lab_marcacao", "lab_fila", "lab_recepcao", "lab_agenda"])
def test_listar_feriados_liberado_para_telas_operacionais(
    db: Session, client: TestClient, tela: str
):
    """Contas operacionais precisam ler feriados sem tomar 403.

    A grade de vagas já é acessível a qualquer usuário autenticado; a lista de
    feriados complementa o calendário e não pode derrubar a tela de marcação.
    """
    user = User(
        id=2,
        username=f"operador.{tela}",
        password_hash="hash",
        nome=f"Operador {tela}",
        telas=tela,
        is_superuser=False,
        is_active=True,
        must_change_password=False,
    )
    db.add(user)
    db.commit()
    app.dependency_overrides[get_current_user_senha_ok] = lambda: user
    try:
        r = client.get("/api/exames/feriados", params={"laboratorio_id": 1})
        assert r.status_code == 200, r.text
    finally:
        app.dependency_overrides[get_current_user_senha_ok] = lambda: db.get(User, 1)


def test_agendamento_direto_respeita_tipo_da_cota(db: Session):
    tipo_a = _tipo_com_matriz(db, "TIPO A", "TIPO_A", [1])
    tipo_b = _tipo_com_matriz(db, "TIPO B", "TIPO_B", [1])
    dia = date(date.today().year + 2, 4, 10)
    db.add(
        VagaLab(
            laboratorio_id=1,
            data=dia,
            vagas_totais=2,
            vagas_ocupadas=0,
            vagas_diretas_totais=2,
            tipo_marcacao_direta_id=tipo_a.id,
        )
    )
    db.commit()

    with pytest.raises(HTTPException) as exc:
        criar_solicitacao_mestre(
            db,
            paciente_id=1,
            data_agendada=dia,
            laboratorio_id=1,
            sigtap_ids=[1],
            agendado_por="admin.vagas",
            tipo_marcacao_direta_id=tipo_b.id,
        )
    assert exc.value.status_code == 400
    assert "TIPO A" in str(exc.value.detail)

    mestre = criar_solicitacao_mestre(
        db,
        paciente_id=1,
        data_agendada=dia,
        laboratorio_id=1,
        sigtap_ids=[1],
        agendado_por="admin.vagas",
        tipo_marcacao_direta_id=tipo_a.id,
    )
    assert mestre.tipo_marcacao_direta_id == tipo_a.id
    vaga = db.exec(select(VagaLab).where(VagaLab.data == dia)).one()
    assert vaga.vagas_diretas_ocupadas == 1


def test_dia_passado_encerra_vagas_diretas_na_grade_e_na_listagem(
    db: Session, client: TestClient
):
    """Vagas de dias anteriores deixam de ofertar cotas livres automaticamente."""
    ontem = hoje_local() - timedelta(days=1)
    db.add(
        VagaLab(
            laboratorio_id=1,
            data=ontem,
            vagas_totais=5,
            vagas_ocupadas=1,
            vagas_diretas_totais=5,
            vagas_diretas_ocupadas=1,
            vagas_fila_totais=0,
        )
    )
    db.commit()

    grade = client.get(
        "/api/vagas/grade",
        params={"month": ontem.strftime("%Y-%m"), "laboratorio_id": 1},
    )
    assert grade.status_code == 200, grade.text
    dia = next(x for x in grade.json() if x["data"] == ontem.isoformat())
    assert dia["encerrada"] is True
    assert dia["livres"] == 0
    assert dia["vagas_diretas_livres"] == 0
    # O total histórico é preservado para conferência, sem vagas em aberto.
    assert dia["total"] == 5
    assert dia["ocupadas"] == 1

    lista = client.get(
        "/api/vagas", params={"de": ontem.isoformat(), "ate": ontem.isoformat()}
    )
    assert lista.status_code == 200, lista.text
    item = lista.json()["data"][0]
    assert item["encerrada"] is True
    assert item["vagas_livres"] == 0


def test_tres_tipos_tem_cotas_independentes_no_mesmo_dia(db: Session, client: TestClient):
    """Abrir vagas para um tipo não apaga nem é consumido pelos demais tipos."""
    tipo_a = _tipo_com_matriz(db, "TIPO A", "TIPO_A", [1])
    tipo_b = _tipo_com_matriz(db, "TIPO B", "TIPO_B", [1])
    tipo_c = _tipo_com_matriz(db, "TIPO C", "TIPO_C", [1])
    dia = date(date.today().year + 2, 6, 10)

    ids = []
    for tipo, qtd in ((tipo_a, 1), (tipo_b, 2), (tipo_c, 3)):
        r = client.post(
            "/api/vagas",
            json={
                "laboratorio_id": 1,
                "data": dia.isoformat(),
                "vagas_totais": qtd,
                "vagas_diretas_totais": qtd,
                "tipo_marcacao_direta_id": tipo.id,
            },
        )
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    # Uma única linha de vaga no dia, com as três cotas somadas no agregado.
    assert len(set(ids)) == 1
    vaga = db.exec(select(VagaLab).where(VagaLab.data == dia)).one()
    assert vaga.vagas_diretas_totais == 6

    grade = client.get(
        "/api/vagas/grade",
        params={"month": dia.strftime("%Y-%m"), "laboratorio_id": 1},
    )
    assert grade.status_code == 200, grade.text
    dia_grade = next(x for x in grade.json() if x["data"] == dia.isoformat())
    por_tipo = {
        p["tipo_marcacao_direta_id"]: p for p in dia_grade["vagas_diretas_por_tipo"]
    }
    assert por_tipo[tipo_a.id]["vagas_totais"] == 1
    assert por_tipo[tipo_b.id]["vagas_totais"] == 2
    assert por_tipo[tipo_c.id]["vagas_totais"] == 3

    # Tipo A consome a própria cota e esgota; B e C continuam com as suas.
    criar_solicitacao_mestre(
        db, paciente_id=1, data_agendada=dia, laboratorio_id=1,
        sigtap_ids=[1], tipo_marcacao_direta_id=tipo_a.id,
    )
    with pytest.raises(HTTPException) as exc:
        criar_solicitacao_mestre(
            db, paciente_id=1, data_agendada=dia, laboratorio_id=1,
            sigtap_ids=[1], tipo_marcacao_direta_id=tipo_a.id,
        )
    assert exc.value.status_code == 400
    assert "TIPO A" in str(exc.value.detail)
    criar_solicitacao_mestre(
        db, paciente_id=1, data_agendada=dia, laboratorio_id=1,
        sigtap_ids=[1], tipo_marcacao_direta_id=tipo_b.id,
    )
    db.refresh(vaga)
    assert vaga.vagas_diretas_ocupadas == 2
    assert vaga.vagas_fila_totais == 0


def test_lote_mes_segundo_tipo_soma_sem_sobrescrever_o_primeiro(
    db: Session, client: TestClient
):
    tipo_a = _tipo_com_matriz(db, "LOTE A", "LOTE_A", [1])
    tipo_b = _tipo_com_matriz(db, "LOTE B", "LOTE_B", [1])
    ano, mes = date.today().year + 2, 7
    for tipo, qtd in ((tipo_a, 3), (tipo_b, 2)):
        r = client.post(
            "/api/vagas/lote-mes/multi",
            json={
                "ano": ano,
                "mes": mes,
                "tipo_marcacao_direta_id": tipo.id,
                "laboratorios": [{"laboratorio_id": 1, "vagas_diarias": qtd}],
                "ignorar_fins_semana": True,
                "bloquear_feriados": False,
            },
        )
        assert r.status_code == 201, r.text
    vagas = list(db.exec(select(VagaLab).where(VagaLab.laboratorio_id == 1)).all())
    assert vagas
    assert all(v.vagas_diretas_totais == 5 for v in vagas)
    assert all(v.vagas_fila_totais == 0 for v in vagas)


def test_fila_abre_vaga_automatica_sem_consumir_cota_direta(db: Session):
    from app.models.lab_fase6 import FilaPsf

    tipo = _tipo_com_matriz(db, "DIRETA X", "DIRETA_X", [1])
    dia = date(date.today().year + 2, 8, 10)
    db.add(
        VagaLab(
            laboratorio_id=1,
            data=dia,
            vagas_totais=2,
            vagas_diretas_totais=2,
            tipo_marcacao_direta_id=tipo.id,
        )
    )
    fila = FilaPsf(
        paciente_id=1,
        especialidade="Sangue",
        unidade_psf="UBS Centro",
        data_solicitacao=dia,
        status="na_fila",
        sigtap_ids_json="[1]",
    )
    db.add(fila)
    db.commit()
    db.refresh(fila)

    criar_solicitacao_mestre(
        db, paciente_id=1, data_agendada=dia, laboratorio_id=1, sigtap_ids=[1],
        origem_fila_id=fila.id,
    )
    vaga = db.exec(select(VagaLab).where(VagaLab.data == dia)).one()
    assert vaga.vagas_diretas_ocupadas == 0
    assert vaga.vagas_diretas_totais == 2
    assert vaga.vagas_fila_ocupadas == 1
    assert vaga.vagas_fila_totais == 1


def test_marcacao_direta_em_dia_passado_rejeitada_mesmo_para_superuser(
    db: Session, client: TestClient
):
    """O encerramento vale também para quem pode lançar retroativo."""
    ontem = hoje_local() - timedelta(days=1)
    db.add(
        VagaLab(
            laboratorio_id=1,
            data=ontem,
            vagas_totais=5,
            vagas_ocupadas=0,
            vagas_diretas_totais=5,
        )
    )
    db.commit()

    r = client.post(
        "/api/exames/solicitacoes",
        json={
            "paciente_id": 1,
            "laboratorio_id": 1,
            "data_agendada": ontem.isoformat(),
            "itens": [{"sigtap_id": 1, "quantidade": 1}],
        },
    )
    assert r.status_code == 400, r.text
    assert "encerradas" in r.json()["detail"]

    # O serviço também bloqueia diretamente, protegendo outros fluxos.
    with pytest.raises(HTTPException) as exc:
        vaga_livre(db, 1, ontem, origem="direta")
    assert exc.value.status_code == 400
