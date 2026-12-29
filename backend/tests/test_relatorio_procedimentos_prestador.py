"""Relatório diário de procedimentos realizados para envio ao prestador."""

from datetime import date
from io import BytesIO
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.tfd import ExameFila, Paciente
from app.models.user import User
from app.services.relatorio_procedimentos_dia import (
    agrupar_procedimentos_realizados,
    multiplicidade_procedimento,
)

DIA = "2026-12-30"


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
            username="admin.relatorio.prestador",
            password_hash="hash",
            nome="Administrador",
            is_superuser=True,
            is_active=True,
            must_change_password=False,
        )
        session.add_all(
            [
                admin,
                Paciente(id=1, nome="Ana", ativo=True),
                Paciente(id=2, nome="Bruno", ativo=True),
                Paciente(id=3, nome="Carla", ativo=True),
                Paciente(id=4, nome="Diego", ativo=True),
                ExameFila(
                    id=1,
                    paciente_id=1,
                    exame="9999900001 - RX BRAÇO AMBOS",
                    codigo_procedimento="9999900001",
                    data_pedido=date(2026, 12, 30),
                    data_agendada=date(2026, 12, 30),
                    status="realizado",
                    ativo=True,
                ),
                ExameFila(
                    id=2,
                    paciente_id=2,
                    exame="RX BRAÇO AP (DIREITO)",
                    data_pedido=date(2026, 12, 30),
                    data_agendada=date(2026, 12, 30),
                    status="realizado",
                    ativo=True,
                ),
                ExameFila(
                    id=3,
                    paciente_id=3,
                    exame="RX BRAÇO AP (DIREITO)",
                    data_pedido=date(2026, 12, 30),
                    data_agendada=date(2026, 12, 30),
                    status="recepcionado",
                    ativo=True,
                ),
                ExameFila(
                    id=4,
                    paciente_id=1,
                    exame="HEMOGRAMA COMPLETO",
                    data_pedido=date(2026, 12, 30),
                    data_agendada=date(2026, 12, 30),
                    status="realizado",
                    ativo=True,
                ),
                ExameFila(
                    id=5,
                    paciente_id=4,
                    exame="RX BRAÇO AP (DIREITO)",
                    data_pedido=date(2026, 12, 30),
                    data_agendada=date(2026, 12, 30),
                    status="faltou",
                    ativo=True,
                ),
                ExameFila(
                    id=6,
                    paciente_id=4,
                    exame="RX BRAÇO AP (DIREITO)",
                    data_pedido=date(2026, 12, 29),
                    data_agendada=date(2026, 12, 29),
                    status="realizado",
                    ativo=True,
                ),
            ]
        )
        session.commit()
        yield session


def test_multiplicidade_reconhece_procedimentos_bilaterais_e_ambos_os_lados():
    assert multiplicidade_procedimento("RX BRAÇO AMBOS") == 2
    assert multiplicidade_procedimento("Raio X de ambos os braços") == 2
    assert multiplicidade_procedimento("MAMOGRAFIA BILATERAL") == 2
    assert multiplicidade_procedimento("RX BRAÇO AP (DIREITO)") == 1
    assert multiplicidade_procedimento("HEMOGRAMA COMPLETO") == 1


def test_agrupar_conta_pessoas_unicas_e_total_com_bilateral():
    itens = [
        SimpleNamespace(paciente_id=1, exame="RX BRAÇO AMBOS", codigo_procedimento="1"),
        SimpleNamespace(paciente_id=2, exame="RX BRAÇO AP (DIREITO)", codigo_procedimento="2"),
        SimpleNamespace(paciente_id=1, exame="HEMOGRAMA COMPLETO", codigo_procedimento="3"),
    ]
    resumo = agrupar_procedimentos_realizados(itens)
    assert resumo["total_pessoas"] == 2
    assert resumo["total_procedimentos"] == 4
    assert resumo["total_atendimentos"] == 3
    por_nome = {p["procedimento"]: p for p in resumo["procedimentos"]}
    braco = por_nome["RX BRAÇO AMBOS"]
    assert braco["pessoas"] == 1
    assert braco["total_procedimentos"] == 2
    assert braco["bilateral"] is True


def test_endpoints_resumo_e_xlsx_do_dia(db: Session):
    admin = db.get(User, 1)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user_senha_ok] = lambda: admin
    try:
        client = TestClient(app)
        resp = client.get(
            "/api/tfd/agenda/procedimentos-realizados",
            params={"dia": DIA, "incluir_recepcionados": True},
        )
        assert resp.status_code == 200, resp.text
        dados = resp.json()
        # Pacientes 1, 2 e 3 (paciente 1 tem 2 procedimentos, um bilateral).
        assert dados["total_pessoas"] == 3
        assert dados["total_procedimentos"] == 5
        assert dados["total_atendimentos"] == 4
        por_nome = {p["procedimento"]: p for p in dados["procedimentos"]}
        braco_ambos = por_nome["RX BRAÇO AMBOS"]
        assert braco_ambos["pessoas"] == 1
        assert braco_ambos["total_procedimentos"] == 2
        assert braco_ambos["bilateral"] is True
        braco_direito = por_nome["RX BRAÇO AP (DIREITO)"]
        assert braco_direito["pessoas"] == 2
        assert braco_direito["total_procedimentos"] == 2

        sem_recepcionados = client.get(
            "/api/tfd/agenda/procedimentos-realizados",
            params={"dia": DIA, "incluir_recepcionados": False},
        )
        assert sem_recepcionados.status_code == 200
        assert sem_recepcionados.json()["total_pessoas"] == 2
        assert sem_recepcionados.json()["total_procedimentos"] == 4

        xlsx = client.get(
            "/api/tfd/agenda/procedimentos-realizados/exportar",
            params={"dia": DIA, "incluir_recepcionados": True},
        )
        assert xlsx.status_code == 200, xlsx.text
        assert "spreadsheetml" in xlsx.headers["content-type"]
        from openpyxl import load_workbook

        wb = load_workbook(BytesIO(xlsx.content))
        ws = wb.active
        valores = [
            [cell.value for cell in row]
            for row in ws.iter_rows(min_row=1, max_row=ws.max_row)
        ]
        texto = "\n".join(" | ".join(str(v or "") for v in row) for row in valores)
        assert "RX BRAÇO AMBOS" in texto
        assert "TOTAL GERAL" in texto
        assert "Procedimento bilateral" in texto
    finally:
        app.dependency_overrides.clear()
