"""Regressão: GET /api/medicos precisa continuar sendo uma rota de listagem."""

from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.api.v1.auth import get_current_user
from app.core.deps import get_db
from app.main import app
from app.models.cadastros_saude import Medico
from app.models.user import User


def test_get_medicos_retorna_lista_sem_exigir_corpo():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    with Session(engine) as db:
        admin = User(
            id=1,
            username="admin",
            password_hash="x",
            nome="Admin",
            is_superuser=True,
            is_active=True,
            must_change_password=False,
        )
        db.add(admin)
        db.add(
            Medico(
                nome="Maria ACS",
                cbo_codigo="515105",
                cbo_descricao="Agente comunitário de saúde",
                ativo=True,
            )
        )
        db.add(Medico(nome="Dr. Clínico", cbo_codigo="225125", ativo=True))
        db.add(
            Medico(
                nome="Médico da Unidade / Responsável Técnico",
                cbo_codigo="225125",
                ativo=True,
            )
        )
        db.add(
            Medico(
                nome="Dr. João Álvares",
                cbo_codigo="225125",
                cbo_descricao="Médico de família",
                ativo=True,
            )
        )
        db.commit()

        def override_db():
            yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = lambda: db.get(User, 1)
        try:
            client = TestClient(app)
            resposta = client.get("/api/medicos")
            assert resposta.status_code == 200, resposta.text
            assert {
                "Maria ACS",
                "Dr. Clínico",
                "Médico da Unidade / Responsável Técnico",
                "Dr. João Álvares",
            } <= {m["nome"] for m in resposta.json()}

            acs = client.get("/api/medicos", params={"tipo": "acs"})
            assert acs.status_code == 200, acs.text
            assert [m["nome"] for m in acs.json()] == ["Maria ACS"]

            # Busca ignora acentos: "medico" encontra "Médico ..." e "joao" encontra "João".
            busca_medico = client.get("/api/medicos", params={"q": "medico"})
            assert busca_medico.status_code == 200, busca_medico.text
            nomes_medico = {m["nome"] for m in busca_medico.json()}
            assert "Médico da Unidade / Responsável Técnico" in nomes_medico
            assert "Dr. João Álvares" in nomes_medico
            assert "Maria ACS" not in nomes_medico

            busca_joao = client.get("/api/medicos", params={"q": "joao alvares"})
            assert busca_joao.status_code == 200, busca_joao.text
            assert [m["nome"] for m in busca_joao.json()] == ["Dr. João Álvares"]

            busca_acentuada = client.get("/api/medicos", params={"q": "Médico"})
            assert busca_acentuada.status_code == 200, busca_acentuada.text
            assert any(
                m["nome"] == "Médico da Unidade / Responsável Técnico"
                for m in busca_acentuada.json()
            )
        finally:
            app.dependency_overrides.clear()


def test_get_acs_filtra_pela_unidade_do_paciente():
    """O cadastro do paciente só pode listar ACS vinculados à unidade escolhida."""
    from app.models.cadastros_saude import (
        EquipeProfissional,
        EquipeSaude,
        UnidadeMedico,
        UnidadeSaude,
    )

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    with Session(engine) as db:
        admin = User(
            id=1,
            username="admin",
            password_hash="x",
            nome="Admin",
            is_superuser=True,
            is_active=True,
            must_change_password=False,
        )
        db.add(admin)
        cidade_nova = UnidadeSaude(nome="ESF Cidade Nova", cnes="1111111", ativo=True)
        central = UnidadeSaude(nome="ESF Central", cnes="2222222", ativo=True)
        db.add_all([cidade_nova, central])
        db.flush()
        ana = Medico(
            nome="Ana ACS",
            cbo_codigo="515105",
            cbo_descricao="Agente comunitário de saúde",
            ativo=True,
        )
        luciene = Medico(
            nome="Luciene ACS",
            cbo_codigo="515105",
            cbo_descricao="Agente comunitário de saúde",
            ativo=True,
        )
        db.add_all([ana, luciene])
        db.flush()
        equipe_cidade_nova = EquipeSaude(
            unidade_saude_id=cidade_nova.id,
            ine="0001111111",
            nome_equipe="ESF Cidade Nova",
            ativo=True,
        )
        db.add(equipe_cidade_nova)
        db.flush()
        db.add_all(
            [
                # Ana só tem vínculo de equipe no CNES (sem UnidadeMedico).
                EquipeProfissional(
                    equipe_id=equipe_cidade_nova.id,
                    medico_id=ana.id,
                    funcao="AGENTE COMUNITARIO DE SAUDE",
                ),
                UnidadeMedico(
                    unidade_saude_id=central.id, medico_id=luciene.id, ativo=True
                ),
            ]
        )
        db.commit()

        def override_db():
            yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = lambda: db.get(User, 1)
        try:
            client = TestClient(app)
            resposta = client.get(
                "/api/medicos",
                params={"tipo": "acs", "unidade_saude_id": cidade_nova.id},
            )
            assert resposta.status_code == 200, resposta.text
            assert [m["nome"] for m in resposta.json()] == ["Ana ACS"]
        finally:
            app.dependency_overrides.clear()
