"""Unificação e exclusão de tipos de fila do catálogo."""

from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.api.v1.tfd import excluir_tipo
from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.lab_fase6 import (
    FilaPsf,
    LabLoteLiberacao,
    LabOrcamentoFila,
    LabVagaFila,
)
from app.models.tfd import ExameFila, Paciente, ProcedimentoCatalogo, TipoFila
from app.models.user import UsuarioTipoFila, User


@pytest.fixture(name="db")
def db_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        admin = User(
            id=1,
            username="admin.unificar.tipos",
            password_hash="hash",
            nome="Administrador",
            is_superuser=True,
            is_active=True,
            must_change_password=False,
        )
        origem = TipoFila(
            id=10,
            codigo="35",
            nome="ECOCARDIOGRAMA TRANSTORACICO",
            tipo_fila="REGULACAO_GERAL",
            ativo=True,
            prefixos_sigtap="021102",
            procedimentos_vinculados="9999900001",
        )
        destino = TipoFila(
            id=20,
            codigo="36",
            nome="ECOCARDIOGRAMA C/ DOPPLER",
            tipo_fila="REGULACAO_GERAL",
            ativo=True,
            prefixos_sigtap="0205",
            procedimentos_vinculados="9999900002",
        )
        session.add_all(
            [
                admin,
                origem,
                destino,
                Paciente(id=1, nome="Paciente Um", ativo=True),
                Paciente(id=2, nome="Paciente Dois", ativo=True),
                Paciente(id=3, nome="Paciente Três", ativo=True),
                ExameFila(
                    id=100,
                    paciente_id=1,
                    exame="ECOCARDIOGRAMA TRANSTORACICO",
                    tipo_fila=origem.nome,
                    fila_id=origem.id,
                    status="aguardando",
                    ativo=True,
                    data_pedido=date(2026, 12, 20),
                ),
                ExameFila(
                    id=101,
                    paciente_id=2,
                    exame="ECOCARDIOGRAMA C/ DOPPLER",
                    tipo_fila=origem.nome,
                    fila_id=None,
                    status="agendado",
                    ativo=True,
                    data_pedido=date(2026, 12, 21),
                ),
                ExameFila(
                    id=102,
                    paciente_id=3,
                    exame="ECOCARDIOGRAMA C/ DOPPLER",
                    tipo_fila=destino.nome,
                    fila_id=destino.id,
                    status="aguardando",
                    ativo=True,
                    data_pedido=date(2026, 12, 22),
                ),
                ProcedimentoCatalogo(
                    id=1,
                    codigo="9900001111",
                    nome="ECOCARDIOGRAMA TRANSTORACICO",
                    tipo_fila=origem.nome,
                    fila_id=origem.id,
                    ativo=True,
                ),
                ProcedimentoCatalogo(
                    id=2,
                    codigo="9999999988",
                    nome="ECOCARDIOGRAMA C/ DOPPLER",
                    tipo_fila=destino.nome,
                    fila_id=destino.id,
                    ativo=True,
                ),
                FilaPsf(
                    id=50,
                    paciente_id=1,
                    data_solicitacao=date(2026, 12, 20),
                    status="na_fila",
                    fila_id=origem.id,
                    tipo_fila=origem.nome,
                ),
                UsuarioTipoFila(usuario_id=1, tipo_fila_id=origem.id),
                UsuarioTipoFila(usuario_id=1, tipo_fila_id=destino.id),
                LabVagaFila(
                    laboratorio_id=1,
                    data=date(2026, 12, 30),
                    tipo_fila_id=origem.id,
                    tipo_fila_nome=origem.nome,
                    vagas_totais=5,
                    vagas_ocupadas=1,
                ),
                LabVagaFila(
                    laboratorio_id=1,
                    data=date(2026, 12, 30),
                    tipo_fila_id=destino.id,
                    tipo_fila_nome=destino.nome,
                    vagas_totais=10,
                    vagas_ocupadas=2,
                ),
                LabOrcamentoFila(
                    competencia="2026-12",
                    tipo_fila_id=origem.id,
                    tipo_fila_nome=origem.nome,
                    teto_mensal=Decimal("100.00"),
                    valor_consumido=Decimal("20.00"),
                ),
                LabOrcamentoFila(
                    competencia="2026-12",
                    tipo_fila_id=destino.id,
                    tipo_fila_nome=destino.nome,
                    teto_mensal=Decimal("200.00"),
                    valor_consumido=Decimal("30.00"),
                ),
                LabLoteLiberacao(
                    id=70,
                    codigo_lote="LOTE-202612-0001",
                    competencia="2026-12",
                    fila_id=origem.id,
                    tipo_fila=origem.nome,
                    laboratorio_id=1,
                ),
            ]
        )
        session.commit()
        yield session


def test_unificar_tipos_move_pedidos_procedimentos_e_vinculos(db: Session):
    admin = db.get(User, 1)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user_senha_ok] = lambda: admin
    try:
        client = TestClient(app)
        resp = client.post(
            "/api/tfd/tipos/unificar",
            json={"destino_id": 20, "origem_ids": [10]},
        )
        assert resp.status_code == 200, resp.text
        dados = resp.json()
        assert dados["destino_id"] == 20
        assert dados["tipos_removidos"] == 1
        assert dados["registros_tfd"] == 2
        assert dados["procedimentos_atualizados"] == 1
    finally:
        app.dependency_overrides.clear()

    db.expire_all()
    assert db.get(TipoFila, 10) is None
    destino = db.get(TipoFila, 20)
    assert destino is not None
    assert "021102" in destino.prefixos_sigtap and "0205" in destino.prefixos_sigtap
    assert "9999900001" in destino.procedimentos_vinculados
    assert "9999900002" in destino.procedimentos_vinculados

    # Todo mundo que estava nas duas filas foi para a fila de destino.
    for eid in (100, 101, 102):
        exame = db.get(ExameFila, eid)
        assert exame is not None
        assert exame.fila_id == 20
        assert exame.tipo_fila == destino.nome

    proc = db.get(ProcedimentoCatalogo, 1)
    assert proc is not None
    assert proc.fila_id == 20
    assert proc.tipo_fila == destino.nome

    fila_psf = db.get(FilaPsf, 50)
    assert fila_psf is not None
    assert fila_psf.fila_id == 20
    assert fila_psf.tipo_fila == destino.nome

    vinculos = db.exec(select(UsuarioTipoFila)).all()
    assert [(v.usuario_id, v.tipo_fila_id) for v in vinculos] == [(1, 20)]

    vaga = db.exec(select(LabVagaFila)).one()
    assert vaga.tipo_fila_id == 20
    assert vaga.vagas_totais == 15
    assert vaga.vagas_ocupadas == 3

    orc = db.exec(select(LabOrcamentoFila)).one()
    assert orc.tipo_fila_id == 20
    assert orc.teto_mensal == Decimal("300.00")
    assert orc.valor_consumido == Decimal("50.00")

    lote = db.get(LabLoteLiberacao, 70)
    assert lote is not None
    assert lote.fila_id == 20
    assert lote.tipo_fila == destino.nome


def test_unificar_tipos_rejeita_destino_igual_e_categoria_diferente(db: Session):
    db.add(
        TipoFila(
            id=30,
            codigo="LAB",
            nome="EXAMES DE SANGUE",
            tipo_fila="EXAME_LABORATORIAL",
            ativo=True,
        )
    )
    db.commit()
    admin = db.get(User, 1)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user_senha_ok] = lambda: admin
    try:
        client = TestClient(app)
        mesmo = client.post(
            "/api/tfd/tipos/unificar",
            json={"destino_id": 20, "origem_ids": [20]},
        )
        assert mesmo.status_code == 400
        categoria = client.post(
            "/api/tfd/tipos/unificar",
            json={"destino_id": 20, "origem_ids": [30]},
        )
        assert categoria.status_code == 400
    finally:
        app.dependency_overrides.clear()


def test_excluir_tipo_limpa_vinculos_de_procedimentos_e_lotes(db: Session):
    tipo = TipoFila(
        id=40,
        codigo="99",
        nome="TIPO SEM USO",
        tipo_fila="REGULACAO_GERAL",
        ativo=True,
    )
    proc = ProcedimentoCatalogo(
        id=3,
        codigo="9900001111",
        nome="PROCEDIMENTO ANTIGO",
        tipo_fila=tipo.nome,
        fila_id=tipo.id,
        ativo=True,
    )
    lote = LabLoteLiberacao(
        id=71,
        codigo_lote="LOTE-202612-0002",
        competencia="2026-12",
        fila_id=tipo.id,
        tipo_fila=tipo.nome,
        laboratorio_id=1,
    )
    db.add_all([tipo, proc, lote])
    db.commit()

    excluir_tipo(tipo.id, db=db)
    db.expire_all()
    assert db.get(TipoFila, tipo.id) is None
    assert db.get(ProcedimentoCatalogo, proc.id).fila_id is None
    assert db.get(LabLoteLiberacao, lote.id).fila_id is None
