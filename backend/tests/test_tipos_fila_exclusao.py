"""Exclusão e desativação de Tipos de Serviço (Tipos de Fila).

Um tipo incorreto ou que não é mais usado precisa poder ser removido. Antes, a
exclusão estourava erro 500 de chave estrangeira quando havia permissões de
usuário, vagas ou orçamentos configurados para o tipo — e o tipo inativado
continuava aparecendo nas listas de seleção da fila.
"""

from datetime import date

import pytest
from fastapi import HTTPException
from sqlmodel import Session, SQLModel, create_engine, select

from app.api.v1.tfd import excluir_tipo, filtros_opcoes
from app.models.lab_fase6 import LabOrcamentoFila, LabVagaFila
from app.models.tfd import ExameFila, Paciente, TipoFila
from app.models.user import User, UsuarioTipoFila


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        admin = User(
            id=1,
            username="admin.tipos.fila",
            password_hash="hash",
            nome="Administrador",
            is_superuser=True,
            is_active=True,
            must_change_password=False,
        )
        paciente = Paciente(id=1, nome="Paciente Fila", ativo=True)
        db.add_all([admin, paciente])
        db.commit()
        yield db


def _tipo(db: Session, nome: str, ativo: bool = True) -> TipoFila:
    obj = TipoFila(nome=nome, codigo="", tipo_fila="REGULACAO_GERAL", ativo=ativo)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj


def test_excluir_tipo_remove_permissoes_vagas_e_orcamentos(session):
    tipo = _tipo(session, "TIPO INCORRETO")
    session.add(UsuarioTipoFila(usuario_id=1, tipo_fila_id=tipo.id))
    session.add(
        LabVagaFila(
            laboratorio_id=1,
            tipo_fila_id=tipo.id,
            data=date(2026, 12, 23),
            vagas_totais=10,
        )
    )
    session.add(
        LabOrcamentoFila(
            competencia="2026-12",
            tipo_fila_id=tipo.id,
            tipo_fila_nome=tipo.nome,
        )
    )
    session.commit()

    excluir_tipo(tipo.id, db=session)

    assert session.get(TipoFila, tipo.id) is None
    assert session.exec(select(UsuarioTipoFila).where(UsuarioTipoFila.tipo_fila_id == tipo.id)).first() is None
    assert session.exec(select(LabVagaFila).where(LabVagaFila.tipo_fila_id == tipo.id)).first() is None
    assert session.exec(select(LabOrcamentoFila).where(LabOrcamentoFila.tipo_fila_id == tipo.id)).first() is None


def test_excluir_tipo_com_pedidos_em_andamento_orienta_desativar(session):
    tipo = _tipo(session, "TIPO EM USO")
    session.add(
        ExameFila(
            paciente_id=1,
            fila_id=tipo.id,
            tipo_fila=tipo.nome,
            exame="0202010473 - HEMOGRAMA COMPLETO",
            status="aguardando",
            ativo=True,
            data_pedido=date(2026, 12, 20),
        )
    )
    session.commit()

    with pytest.raises(HTTPException) as exc:
        excluir_tipo(tipo.id, db=session)

    assert exc.value.status_code == 409
    assert "Desative" in str(exc.value.detail)
    # O tipo continua existindo para preservar os pedidos em andamento.
    assert session.get(TipoFila, tipo.id) is not None


def test_excluir_tipo_com_pedidos_concluidos_preserva_historico(session):
    tipo = _tipo(session, "TIPO ANTIGO")
    session.add_all([
        ExameFila(
            paciente_id=1,
            fila_id=tipo.id,
            tipo_fila=tipo.nome,
            exame="0202010473 - HEMOGRAMA COMPLETO",
            status="realizado",
            ativo=True,
            data_pedido=date(2026, 11, 10),
        ),
        ExameFila(
            paciente_id=1,
            fila_id=tipo.id,
            tipo_fila=tipo.nome,
            exame="0202010473 - HEMOGRAMA COMPLETO",
            status="cancelado",
            ativo=False,
            data_pedido=date(2026, 11, 11),
        ),
    ])
    session.commit()

    excluir_tipo(tipo.id, db=session)

    assert session.get(TipoFila, tipo.id) is None
    # O pedido histórico permanece, sem o vínculo com o tipo removido.
    pedidos = session.exec(select(ExameFila).where(ExameFila.tipo_fila == "TIPO ANTIGO")).all()
    assert len(pedidos) == 2
    assert all(p.fila_id is None for p in pedidos)


def test_filtros_opcoes_oculta_tipo_inativado(session):
    ativo = _tipo(session, "CONSULTAS ATIVAS")
    inativo = _tipo(session, "CONSULTAS ANTIGAS", ativo=False)
    for i, nome in enumerate((ativo.nome, inativo.nome), start=1):
        session.add(
            ExameFila(
                paciente_id=1,
                tipo_fila=nome,
                exame="0301010072 - CONSULTA MEDICA EM ATENCAO ESPECIALIZADA",
                status="aguardando",
                ativo=True,
                data_pedido=date(2026, 12, 20 + i),
            )
        )
    session.commit()

    opcoes = filtros_opcoes(
        status_="aguardando",
        tipo_fila=None,
        cbo=None,
        db=session,
        ator=session.get(User, 1),
    )
    valores = {o.value for o in opcoes.tipos}
    assert "CONSULTAS ATIVAS" in valores
    assert "CONSULTAS ANTIGAS" not in valores
