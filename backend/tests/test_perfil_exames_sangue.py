"""Exames de sangue realizados no prontuário do paciente.

O perfil agregava pedidos do laboratório (``lab_solic_mestre``), mas a consulta
usava ``created_at`` — coluna que não existe no modelo. O bloco inteiro caía no
``except`` e nenhum exame de sangue aparecia no prontuário.
"""

from datetime import date, datetime

import pytest
from sqlmodel import Session, SQLModel, create_engine

from app.api.v1.tfd import perfil_paciente
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import ItemSolic, Laboratorio, SolicitacaoMestre
from app.models.tfd import Paciente
from app.models.user import User


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        yield db


def _preparar(db: Session):
    admin = User(
        id=1,
        username="admin.perfil.lab",
        password_hash="hash",
        nome="Administrador Perfil",
        is_superuser=True,
        is_active=True,
        must_change_password=False,
    )
    pac = Paciente(id=1, nome="Maria Exame Sangue", ativo=True)
    lab = Laboratorio(id=1, nome="Laboratório Central", ativo=True)
    proc = SigtapProcedimento(id=1, codigo="0202010279", descricao="HEMOGRAMA COMPLETO")
    db.add_all([admin, pac, lab, proc])
    db.commit()
    return admin, pac, lab, proc


def test_perfil_mostra_exame_de_sangue_realizado(session):
    admin, pac, lab, proc = _preparar(session)
    mestre = SolicitacaoMestre(
        id=10,
        paciente_id=pac.id,
        data_agendada=date(2026, 12, 10),
        laboratorio_id=lab.id,
        status="realizado",
        medico_solicitante="Dra. Ana",
        agendado_por="João Agendador",
        coletado_em=datetime(2026, 12, 10, 8, 30),
        resultado_em=datetime(2026, 12, 11, 15, 0),
        laudo_arquivo_id=99,
        laboratorio_nome_snapshot="Laboratório Central",
    )
    session.add(mestre)
    session.commit()
    session.add(ItemSolic(solicitacao_id=10, sigtap_id=proc.id, quantidade=1))
    session.commit()

    perfil = perfil_paciente(pid=pac.id, db=session, _=admin)

    item = next(d for d in perfil.demanda if d.id == 10)
    assert item.status == "realizado"
    assert item.status_rotulo == "Realizado"
    assert "HEMOGRAMA COMPLETO" in item.exame
    assert item.link_destino == "/lab/recepcao?q=10"
    assert item.tem_laudo is True
    assert item.realizado_em == date(2026, 12, 11)
    assert item.medico_nome == "Dra. Ana"
    assert item.unidade_nome == "Laboratório Central"


def test_perfil_mostra_exame_de_sangue_agendado(session):
    admin, pac, lab, proc = _preparar(session)
    mestre = SolicitacaoMestre(
        id=11,
        paciente_id=pac.id,
        data_agendada=date(2026, 12, 20),
        laboratorio_id=lab.id,
        status="agendado",
        medico_solicitante="Dra. Ana",
        agendado_por="João Agendador",
    )
    session.add(mestre)
    session.commit()
    session.add(ItemSolic(solicitacao_id=11, sigtap_id=proc.id, quantidade=1))
    session.commit()

    perfil = perfil_paciente(pid=pac.id, db=session, _=admin)

    item = next(d for d in perfil.demanda if d.id == 11)
    assert item.status == "agendado"
    assert item.data_agendada == date(2026, 12, 20)
    assert item.link_destino == "/lab/recepcao?q=11"
    assert item.tem_laudo is False
