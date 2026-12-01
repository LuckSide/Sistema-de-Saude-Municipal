from datetime import date

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.cadastros_saude import Medico, UnidadeSaude
from app.models.tfd import ExameFila, Paciente, TipoFila
from app.models.user import User


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        u1 = UnidadeSaude(
            id=1,
            nome="PSF CENTRO",
            cnes="2145678",
            endereco="Rua Direita",
            numero="100",
            bairro="Centro",
            municipio="Guapé",
            ativo=True,
        )
        med1 = Medico(
            id=1,
            nome="Dra. Ana Solicitante",
            crm="MG-10001",
            cbo_codigo="225125",
            ativo=True,
        )
        med2 = Medico(
            id=2,
            nome="Dr. Bruno Regulador",
            crm="MG-20002",
            cbo_codigo="225125",
            ativo=True,
        )
        pac1 = Paciente(
            id=1,
            nome="JOSE DA SILVA",
            cpf="11122233344",
            cns="700000000000001",
            nascimento=date(1975, 5, 10),
            unidade_saude_id=1,
            unidade_nome="PSF CENTRO",
            unidade_cnes="2145678",
        )
        pac2 = Paciente(
            id=2,
            nome="MARIA OLIVEIRA",
            cpf="22233344455",
            cns="700000000000002",
            nascimento=date(1982, 8, 20),
            unidade_saude_id=1,
            unidade_nome="PSF CENTRO",
            unidade_cnes="2145678",
        )
        tf_usg = TipoFila(id=1, nome="ULTRASSONOGRAFIA", codigo="USG", tipo_fila="REGULACAO_GERAL", ativo=True)
        tf_cardio = TipoFila(id=2, nome="CARDIOLOGIA", codigo="CARD", tipo_fila="REGULACAO_GERAL", ativo=True)

        ex1 = ExameFila(
            id=1,
            paciente_id=1,
            paciente_nome="JOSE DA SILVA",
            paciente_cpf="11122233344",
            paciente_cns="700000000000001",
            exame="ULTRASSONOGRAFIA ABDOMINAL",
            especialidade="Ultrassonografia",
            tipo_fila="ULTRASSONOGRAFIA",
            fila_id=1,
            prioridade="rotina",
            justificativa="Dor abdominal persistente",
            data_pedido=date.today(),
            status="aguardando",
            medico_id=1,
            medico_nome="Dra. Ana Solicitante",
            unidade_saude_id=1,
            unidade_nome="PSF CENTRO",
            ativo=True,
        )
        ex2 = ExameFila(
            id=2,
            paciente_id=2,
            paciente_nome="MARIA OLIVEIRA",
            paciente_cpf="22233344455",
            paciente_cns="700000000000002",
            exame="CONSULTA EM CARDIOLOGIA",
            especialidade="Cardiologia",
            tipo_fila="CARDIOLOGIA",
            fila_id=2,
            prioridade="rotina",
            justificativa="Avaliação cardiológica pré-operatória",
            data_pedido=date.today(),
            status="aguardando",
            medico_id=2,
            medico_nome="Dr. Bruno Regulador",
            unidade_saude_id=1,
            unidade_nome="PSF CENTRO",
            ativo=True,
        )
        db.add_all([u1, med1, med2, pac1, pac2, tf_usg, tf_cardio, ex1, ex2])
        db.commit()
        yield db


def _criar_user(
    username: str,
    telas: str,
    *,
    medico_id: int | None = None,
    acoes: str = "{}",
) -> User:
    return User(
        username=username,
        password_hash="x",
        nome=username,
        area="painel",
        telas=telas,
        acoes=acoes,
        medico_id=medico_id,
        is_superuser=False,
        is_active=True,
        must_change_password=False,
    )


def test_permissao_prioridade_medico_regulador_e_vinculado(session: Session):
    app.dependency_overrides[get_db] = lambda: session
    try:
        client = TestClient(app)

        # 1. Médico regulador (tfd_medico) sem medico_id consegue alterar prioridade de qualquer pedido
        regulador_sem_id = _criar_user("reg_sem_id", "dashboard,tfd_medico")
        app.dependency_overrides[get_current_user_senha_ok] = lambda: regulador_sem_id
        r_ok = client.put(
            "/api/tfd/exames/1/prioridade",
            json={"prioridade": "urgente", "justificativa": "Quadro clínico agudo com risco de complicação."},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["prioridade"] == "urgente"

        # 2. Médico regulador com tfd_medico apenas leitura (acoes={"tfd_medico": ["ver"]}) é bloqueado (403)
        regulador_leitura = _criar_user("reg_leitura", "dashboard,tfd_medico", acoes='{"tfd_medico": ["ver"]}')
        app.dependency_overrides[get_current_user_senha_ok] = lambda: regulador_leitura
        r_ro = client.put(
            "/api/tfd/exames/1/prioridade",
            json={"prioridade": "rotina", "justificativa": "Tentativa sem permissão de edição."},
        )
        assert r_ro.status_code == 403

        # 3. Médico vinculado (medico_id=1) sem tfd_medico (apenas tfd_exames) altera prioridade do próprio pedido
        med_vinculado = _criar_user("med_1", "dashboard,tfd_exames", medico_id=1)
        app.dependency_overrides[get_current_user_senha_ok] = lambda: med_vinculado
        r_own = client.put(
            "/api/tfd/exames/1/prioridade",
            json={"prioridade": "rotina", "justificativa": "Estabilização clínica após reavaliação médica."},
        )
        assert r_own.status_code == 200
        assert r_own.json()["prioridade"] == "rotina"

        # 4. Médico vinculado (medico_id=1) sem tfd_medico NÃO altera prioridade de pedido de outro médico (exame 2 -> medico_id=2)
        r_other = client.put(
            "/api/tfd/exames/2/prioridade",
            json={"prioridade": "urgente", "justificativa": "Tentativa em pedido de outro profissional."},
        )
        assert r_other.status_code == 403

        # 5. Operador sem tfd_medico e sem medico_id é bloqueado (403)
        operador = _criar_user("op_tfd", "dashboard,tfd_exames")
        app.dependency_overrides[get_current_user_senha_ok] = lambda: operador
        r_op = client.put(
            "/api/tfd/exames/1/prioridade",
            json={"prioridade": "urgente", "justificativa": "Operador administrativo tentando priorizar."},
        )
        assert r_op.status_code == 403

        # 6. Lançamento restrito PSF sem medico_id também é bloqueado (403)
        psf_op = _criar_user("psf_op", "dashboard,tfd_fila_lancamento")
        app.dependency_overrides[get_current_user_senha_ok] = lambda: psf_op
        r_psf = client.put(
            "/api/tfd/exames/1/prioridade",
            json={"prioridade": "urgente", "justificativa": "Recepção PSF tentando priorizar."},
        )
        assert r_psf.status_code == 403

        # 7. Médico regulador (tfd_medico) também consegue alterar prioridade em lote (PUT /api/tfd/exames/lote)
        regulador_com_id2 = _criar_user("reg_med2", "dashboard,tfd_medico,tfd_exames", medico_id=2)
        app.dependency_overrides[get_current_user_senha_ok] = lambda: regulador_com_id2
        r_lote = client.put(
            "/api/tfd/exames/lote",
            json={
                "ids": [1, 2],
                "prioridade": "urgente",
                "justificativa_prioridade": "Regulação médica em lote por critério clínico.",
            },
        )
        assert r_lote.status_code == 200
        assert r_lote.json()["atualizados"] == 2
    finally:
        app.dependency_overrides.clear()


def test_filtro_tipo_servico_regulacao(session: Session):
    app.dependency_overrides[get_db] = lambda: session
    try:
        client = TestClient(app)
        regulador = _criar_user("reg_filtro", "dashboard,tfd_medico")
        app.dependency_overrides[get_current_user_senha_ok] = lambda: regulador

        # Sem filtro -> retorna ambos os pedidos
        r_all = client.get("/api/tfd/exames")
        assert r_all.status_code == 200
        assert r_all.json()["total"] == 2

        # Filtro por tipo_servico (nome) -> CARDIOLOGIA
        r_cardio = client.get("/api/tfd/exames", params={"tipo_servico": "CARDIOLOGIA"})
        assert r_cardio.status_code == 200
        dados_cardio = r_cardio.json()["data"]
        assert len(dados_cardio) == 1
        assert dados_cardio[0]["id"] == 2
        assert dados_cardio[0]["tipo_fila"] == "CARDIOLOGIA"

        # Filtro por tipo_servico_id -> 1 (ULTRASSONOGRAFIA)
        r_usg = client.get("/api/tfd/exames", params={"tipo_servico_id": 1})
        assert r_usg.status_code == 200
        dados_usg = r_usg.json()["data"]
        assert len(dados_usg) == 1
        assert dados_usg[0]["id"] == 1
        assert dados_usg[0]["tipo_fila"] == "ULTRASSONOGRAFIA"
    finally:
        app.dependency_overrides.clear()
