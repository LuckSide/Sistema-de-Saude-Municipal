"""Busca da Fila de Espera resolvida no banco.

Antes a listagem carregava a fila inteira e comparava campo a campo em Python;
qualquer tecla digitada virava uma varredura de milhares de pedidos. Estes
testes garantem que a busca no SQL mantém o que o usuário espera encontrar:
nome com acento, CPF/CNS, número do pedido, código do procedimento e "EX-".
"""

from datetime import date

import pytest
from sqlmodel import Session, SQLModel, create_engine

from app.api.v1.tfd import _calcular_duplo_rank, listar_exames
from app.models.tfd import ExameFila, Paciente
from app.models.user import User


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        yield db


@pytest.fixture(name="fila")
def fila_fixture(session):
    admin = User(
        id=1,
        username="admin.busca.fila",
        password_hash="hash",
        nome="Administrador Busca",
        is_superuser=True,
        is_active=True,
        must_change_password=False,
    )
    jose = Paciente(
        id=1,
        nome="José Antônio da Silva",
        cpf="123.456.789-00",
        cns="898001234567890",
        nascimento=date(1980, 3, 15),
        ativo=True,
    )
    maria = Paciente(
        id=2,
        nome="Maria Aparecida Souza",
        nascimento=date(1975, 11, 2),
        ativo=True,
    )
    session.add_all([admin, jose, maria])
    session.commit()

    exames = [
        ExameFila(
            id=123,
            paciente_id=1,
            numero_pedido="SL-222772",
            tipo_fila="ULTRASSONOGRAFIA",
            exame="0205020097 - ULTRASSONOGRAFIA MAMARIA BILATERAL",
            codigo_procedimento="0205020097",
            status="aguardando",
            ativo=True,
            prioridade="rotina",
            data_pedido=date(2026, 12, 10),
        ),
        ExameFila(
            id=456,
            paciente_id=2,
            numero_pedido="SL-333333",
            tipo_fila="MAMOGRAFIA",
            exame="0204030030 - MAMOGRAFIA BILATERAL",
            codigo_procedimento="0204030030",
            status="aguardando",
            ativo=True,
            prioridade="urgente",
            data_pedido=date(2026, 12, 11),
        ),
    ]
    session.add_all(exames)
    session.commit()
    return admin, exames


def _ids(pagina):
    return [item.id for item in pagina["data"]]


def test_busca_por_nome_ignora_acento_e_caixa(session, fila):
    admin, _ = fila

    pagina = listar_exames(q="jose antonio", db=session, ator=admin)

    assert pagina["total"] == 1
    assert _ids(pagina) == [123]


def test_busca_por_cpf_cns_e_numero_do_pedido(session, fila):
    admin, _ = fila

    assert _ids(listar_exames(q="123.456.789-00", db=session, ator=admin)) == [123]
    assert _ids(listar_exames(q="898001234567890", db=session, ator=admin)) == [123]
    assert _ids(listar_exames(q="SL-222772", db=session, ator=admin)) == [123]
    assert _ids(listar_exames(q="222772", db=session, ator=admin)) == [123]


def test_busca_por_data_de_nascimento(session, fila):
    admin, _ = fila

    assert _ids(listar_exames(q="15/03/1980", db=session, ator=admin)) == [123]
    assert _ids(listar_exames(q="15031980", db=session, ator=admin)) == [123]
    assert _ids(listar_exames(q="jose 15/03/1980", db=session, ator=admin)) == [123]
    assert listar_exames(q="02/11/1975", db=session, ator=admin)["total"] == 1
    assert _ids(listar_exames(q="02/11/1975", db=session, ator=admin)) == [456]
    assert listar_exames(q="31/02/1980", db=session, ator=admin)["total"] == 0


def test_busca_por_codigo_do_procedimento_e_prefixo_ex(session, fila):
    admin, _ = fila

    assert _ids(listar_exames(q="0204030030", db=session, ator=admin)) == [456]
    assert _ids(listar_exames(q="EX-000123", db=session, ator=admin)) == [123]
    assert _ids(listar_exames(q="PR-00002", db=session, ator=admin)) == [456]


def test_busca_com_duas_palavras_exige_as_duas(session, fila):
    admin, _ = fila

    assert _ids(listar_exames(q="maria souza", db=session, ator=admin)) == [456]
    assert listar_exames(q="jose souza", db=session, ator=admin)["total"] == 0


def test_paginacao_mantem_total_do_filtro(session, fila):
    admin, _ = fila

    pagina = listar_exames(q="silva", page=1, limit=1, db=session, ator=admin)

    assert pagina["total"] == 1
    assert pagina["pages"] == 1
    assert _ids(pagina) == [123]


def test_ordem_e_paginas_seguem_a_mesma_regra_da_fila(session, fila):
    admin, _ = fila

    # Urgente (456) na frente da rotina (123); empate desempata pela data.
    prioridade = listar_exames(ordenacao="prioridade", db=session, ator=admin)
    assert _ids(prioridade) == [456, 123]
    assert prioridade["pages"] == 1

    segunda = listar_exames(ordenacao="prioridade", page=2, limit=1, db=session, ator=admin)
    assert segunda["total"] == 2
    assert segunda["pages"] == 2
    assert _ids(segunda) == [123]

    cronologica = listar_exames(ordenacao="cronologica", db=session, ator=admin)
    assert _ids(cronologica) == [123, 456]


def test_busca_por_prefixo_ex_com_id_de_cinco_digitos(session, fila):
    admin, _ = fila
    session.add(
        ExameFila(
            id=87098,
            paciente_id=1,
            numero_pedido="SL-571699",
            tipo_fila="ULTRASSONOGRAFIA",
            exame="0205020097 - ULTRASSONOGRAFIA MAMARIA BILATERAL",
            codigo_procedimento="0205020097",
            status="aguardando",
            ativo=True,
            prioridade="rotina",
            data_pedido=date(2026, 12, 16),
        )
    )
    session.commit()

    assert _ids(listar_exames(q="EX-087098", db=session, ator=admin)) == [87098]
    assert _ids(listar_exames(q="SL-571699", db=session, ator=admin)) == [87098]


def test_rank_e_invalidado_quando_entra_pedido_novo(session, fila):
    admin, _ = fila

    antes, _ = _calcular_duplo_rank(session, "aguardando")
    assert antes[456][0] == 1  # urgente na frente

    session.add(
        ExameFila(
            id=789,
            paciente_id=2,
            numero_pedido="SL-444444",
            tipo_fila="MAMOGRAFIA",
            exame="0204030030 - MAMOGRAFIA BILATERAL",
            codigo_procedimento="0204030030",
            status="aguardando",
            ativo=True,
            prioridade="urgente",
            data_pedido=date(2026, 12, 9),
        )
    )
    session.commit()

    depois, _ = _calcular_duplo_rank(session, "aguardando")
    assert depois[789][0] == 1
    assert depois[456][0] == 2
