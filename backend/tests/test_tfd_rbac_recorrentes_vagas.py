"""Testes: RBAC por CBO, vagas de fila automáticas e viagens recorrentes."""

from datetime import date, timedelta

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.api.v1 import lab_fase6 as lab_api
from app.api.v1 import tfd as tfd_api
from app.api.v1.auth import get_current_user
from app.core.deps import get_db
from app.main import app
from app.models.cadastros_saude import Medico, UnidadeSaude
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import FilaPsf, Laboratorio, SolicitacaoMestre, VagaLab
from app.models.tfd import (
    Motorista,
    Paciente,
    TipoFila,
    Veiculo,
    Viagem,
    ViagemFila,
    ViagemPaciente,
    ViagemRecorrente,
)
from app.models.user import User
from app.schemas.lab_fase6 import VagaIn
from app.schemas.tfd import ExameIn
from app.services.lab_fase6 import agendar_lote_fila, criar_solicitacao_mestre
from app.services.restricoes_profissionais import validar_lancamento_tfd_por_cbo
from app.services.sigtap_hierarquia import (
    parse_cbos_lista,
    seed_regras_padrao_tipos_servico,
)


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


@pytest.fixture(name="client")
def client_fixture(session: Session):
    admin = User(
        id=1,
        username="admin",
        nome="Administrador",
        password_hash="x",
        is_superuser=True,
        is_active=True,
        must_change_password=False,
        telas="tfd,tfd_viagens,tfd_exames,tfd_fila_lancamento,lab_fila,lab_marcacao",
    )
    session.add(admin)
    session.commit()

    def override_db():
        yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: session.get(User, 1)
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def _cenario(db: Session):
    unidade = UnidadeSaude(nome="UBS Central", ativo=True)
    lab = Laboratorio(nome="Lab Central", ativo=True)
    proc = SigtapProcedimento(
        codigo="0205020143",
        descricao="ULTRASSONOGRAFIA OBSTETRICA",
        instrumento="BPA-C",
        valor_sa=100.0,
        exige_cbo=False,
    )
    pac = Paciente(nome="Maria Gestante", cpf="", cns="")
    db.add_all([unidade, lab, proc, pac])
    db.commit()
    for obj in (unidade, lab, proc, pac):
        db.refresh(obj)
    return unidade, lab, proc, pac


def _usuario(db: Session, *, username: str, cbo: str, conselho: str) -> User:
    med = Medico(
        nome=f"Profissional {username}",
        cbo_codigo=cbo,
        cbo_descricao="",
        conselho_tipo=conselho,
        ativo=True,
    )
    db.add(med)
    db.commit()
    db.refresh(med)
    user = User(
        username=username,
        nome=med.nome,
        password_hash="x",
        is_active=True,
        must_change_password=False,
        medico_id=med.id,
        telas="tfd,tfd_exames,tfd_fila_lancamento",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def test_enfermeira_nao_pode_ultrassom_obstetrico_mas_medico_pode(session: Session):
    unidade, _lab, proc, pac = _cenario(session)
    enfermeira = _usuario(session, username="enf", cbo="223580", conselho="COREN")
    medica = _usuario(session, username="gineco", cbo="225250", conselho="CRM")

    with pytest.raises(HTTPException) as exc:
        validar_lancamento_tfd_por_cbo(
            session,
            enfermeira,
            exame="ULTRASSONOGRAFIA OBSTETRICA",
            codigo_procedimento=proc.codigo,
            medico_id=enfermeira.medico_id,
        )
    assert exc.value.status_code == 403
    assert "Ultrassom Obstétrico" in exc.value.detail

    # Médica/ginecologista pode lançar o mesmo procedimento.
    validar_lancamento_tfd_por_cbo(
        session,
        medica,
        exame="ULTRASSONOGRAFIA OBSTETRICA",
        codigo_procedimento=proc.codigo,
        medico_id=medica.medico_id,
    )

    from app.services.users import to_out

    perfil_enf = to_out(enfermeira, session)
    assert perfil_enf["restringe_ultrassom"] is True
    assert perfil_enf["perfil_profissional"]["e_enfermeiro"] is True
    perfil_med = to_out(medica, session)
    assert perfil_med["restringe_ultrassom"] is False


def test_cbo_enfermagem_liberado_na_fila_autoriza_ultrassom(session: Session):
    _unidade, _lab, proc, _pac = _cenario(session)
    fila = TipoFila(
        nome="ULTRASSONOGRAFIA",
        codigo="USG",
        tipo_fila="REGULACAO_GERAL",
        ativo=True,
        cbos_permitidos='["225320"]',
    )
    session.add(fila)
    session.commit()
    session.refresh(fila)
    enfermeira = _usuario(session, username="enf_fila", cbo="223580", conselho="COREN")

    # Sem o CBO da enfermagem na fila, continua bloqueado.
    with pytest.raises(HTTPException) as exc:
        validar_lancamento_tfd_por_cbo(
            session,
            enfermeira,
            exame="ULTRASSONOGRAFIA OBSTETRICA",
            codigo_procedimento=proc.codigo,
            tipo_fila=fila.nome,
            fila_id=fila.id,
            medico_id=enfermeira.medico_id,
        )
    assert exc.value.status_code == 403

    # Ao adicionar o CBO da enfermagem nas regras do tipo de fila, libera o lançamento.
    fila.cbos_permitidos = '["225320", "223580"]'
    session.add(fila)
    session.commit()
    validar_lancamento_tfd_por_cbo(
        session,
        enfermeira,
        exame="ULTRASSONOGRAFIA OBSTETRICA",
        codigo_procedimento=proc.codigo,
        tipo_fila=fila.nome,
        fila_id=fila.id,
        medico_id=enfermeira.medico_id,
    )

    # Sem fila_id, a resolução pelo nome do tipo de fila também libera.
    validar_lancamento_tfd_por_cbo(
        session,
        enfermeira,
        exame="ULTRASSONOGRAFIA MORFOLOGICA",
        codigo_procedimento=proc.codigo,
        tipo_fila=fila.nome,
        medico_id=enfermeira.medico_id,
    )


def test_rota_exame_bloqueia_enfermeira_com_403(client: TestClient, session: Session):
    unidade, _lab, proc, pac = _cenario(session)
    enfermeira = _usuario(session, username="enf2", cbo="223580", conselho="COREN")
    # Perfil PSF somente de lançamento (sem tela de fila): isento da trava
    # global dos 11 tipos, preservando a validação profissional específica.
    enfermeira.telas = "tfd_fila_lancamento"
    session.add(enfermeira)
    session.commit()
    app.dependency_overrides[get_current_user] = lambda: session.get(User, enfermeira.id)

    payload = {
        "paciente_id": pac.id,
        "exame": "ULTRASSONOGRAFIA MORFOLOGICA",
        "especialidade": "Ginecologia",
        "tipo_fila": "ULTRASSONOGRAFIA",
        "codigo_procedimento": proc.codigo,
        "prioridade": "rotina",
        "status": "aguardando",
        "data_pedido": str(date.today()),
        "justificativa": "Avaliação morfológica gestacional",
        "unidade_saude_id": unidade.id,
        "medico_id": enfermeira.medico_id,
    }
    resp = client.post("/api/tfd/exames", json=payload)
    assert resp.status_code == 403, resp.text
    assert "restrito" in resp.json()["detail"].lower()


def test_rota_exame_libera_enfermeira_quando_cbo_liberado_na_fila(
    client: TestClient, session: Session
):
    unidade, _lab, proc, pac = _cenario(session)
    fila = TipoFila(
        nome="ULTRASSONOGRAFIA",
        codigo="USG",
        tipo_fila="REGULACAO_GERAL",
        ativo=True,
        cbos_permitidos='["223580"]',
    )
    session.add(fila)
    session.commit()
    enfermeira = _usuario(session, username="enf3", cbo="223580", conselho="COREN")
    enfermeira.telas = "tfd_fila_lancamento"
    session.add(enfermeira)
    session.commit()
    app.dependency_overrides[get_current_user] = lambda: session.get(User, enfermeira.id)

    payload = {
        "paciente_id": pac.id,
        "exame": "ULTRASSONOGRAFIA OBSTETRICA",
        "especialidade": "Ginecologia",
        "tipo_fila": fila.nome,
        "codigo_procedimento": proc.codigo,
        "prioridade": "rotina",
        "status": "aguardando",
        "data_pedido": str(date.today()),
        "justificativa": "Avaliação obstétrica gestacional",
        "unidade_saude_id": unidade.id,
        "medico_id": enfermeira.medico_id,
    }
    resp = client.post("/api/tfd/exames", json=payload)
    assert resp.status_code == 201, resp.text


def test_regras_pre_natal_incluem_ginecologista(session: Session):
    session.add(
        TipoFila(
            nome="EX. LAB. PRÉ-NATAL",
            codigo="44",
            tipo_fila="EXAME_LABORATORIAL",
            ativo=True,
            cbos_permitidos='["225335"]',
        )
    )
    session.commit()
    seed_regras_padrao_tipos_servico(session)
    fila = session.exec(
        select(TipoFila).where(TipoFila.nome == "EX. LAB. PRÉ-NATAL")
    ).one()
    assert "225250" in parse_cbos_lista(fila.cbos_permitidos)


def test_abertura_manual_rejeita_cota_de_fila(session: Session):
    unidade, lab, proc, pac = _cenario(session)
    dia = date.today() + timedelta(days=2)
    with pytest.raises(HTTPException) as exc:
        lab_api.criar_vaga(
            VagaIn(
                laboratorio_id=lab.id,
                data=dia,
                vagas_totais=5,
                vagas_diretas_totais=4,
                vagas_fila_totais=1,
            ),
            db=session,
            _=None,
        )
    assert exc.value.status_code == 400
    assert "autom" in exc.value.detail.lower()


def test_fila_abre_vaga_automaticamente_na_marcacao(session: Session):
    unidade, lab, proc, pac = _cenario(session)
    dia = date.today() + timedelta(days=3)
    fila = FilaPsf(
        codigo_solicitacao="FILA-1",
        paciente_id=pac.id,
        especialidade="Ginecologia",
        unidade_psf=unidade.nome,
        medico_solicitante="Dra. Gineco",
        data_solicitacao=date.today(),
        data_pedido=date.today(),
        status="na_fila",
        sigtap_ids_json=f"[{proc.id}]",
        tipo_fila="EX. LAB. PRÉ-NATAL",
        unidade_saude_id=unidade.id,
    )
    session.add(fila)
    session.commit()
    session.refresh(fila)

    mestre = criar_solicitacao_mestre(
        session,
        paciente_id=pac.id,
        data_agendada=dia,
        laboratorio_id=lab.id,
        sigtap_ids=[proc.id],
        origem_fila_id=fila.id,
        agendado_por="teste",
        unidade_saude_id=unidade.id,
    )
    assert mestre.origem_fila_id == fila.id
    vaga = session.exec(
        select(VagaLab).where(
            VagaLab.laboratorio_id == lab.id, VagaLab.data == dia
        )
    ).one()
    assert vaga.vagas_fila_totais >= 1
    assert vaga.vagas_fila_ocupadas == 1
    assert vaga.vagas_diretas_ocupadas == 0


def test_lote_de_fila_abre_cota_suficiente_para_todos(session: Session):
    unidade, lab, proc, pac = _cenario(session)
    pac2 = Paciente(nome="Segundo Paciente", cpf="", cns="")
    session.add(pac2)
    session.commit()
    session.refresh(pac2)
    dia = date.today() + timedelta(days=6)
    filas = []
    for idx, p in enumerate((pac, pac2), start=1):
        f = FilaPsf(
            codigo_solicitacao=f"FILA-LOTE-{idx}",
            paciente_id=p.id,
            especialidade="Ginecologia",
            unidade_psf=unidade.nome,
            medico_solicitante="Dra. Gineco",
            data_solicitacao=date.today(),
            data_pedido=date.today(),
            status="na_fila",
            sigtap_ids_json=f"[{proc.id}]",
            tipo_fila="EX. LAB. PRÉ-NATAL",
            unidade_saude_id=unidade.id,
        )
        session.add(f)
        filas.append(f)
    session.commit()
    for f in filas:
        session.refresh(f)

    agendados = agendar_lote_fila(
        session,
        fila_ids=[f.id for f in filas],
        laboratorio_id=lab.id,
        data_agendada=dia,
        hora_agendada="07:00",
        sigtap_ids=[proc.id],
        agendado_por="teste",
    )
    assert len(agendados) == 2
    vaga = session.exec(
        select(VagaLab).where(
            VagaLab.laboratorio_id == lab.id, VagaLab.data == dia
        )
    ).one()
    assert vaga.vagas_fila_totais >= 2
    assert vaga.vagas_fila_ocupadas == 2
    assert vaga.vagas_diretas_ocupadas == 0


def test_viagem_recorrente_cria_viagem_com_pacientes(client: TestClient, session: Session):
    unidade, _lab, _proc, pac = _cenario(session)
    veiculo = Veiculo(placa="ABC1D23", modelo="Van", capacidade=10, tipo="van")
    motorista = Motorista(nome="João Motorista", ativo=True)
    session.add_all([veiculo, motorista])
    session.commit()
    session.refresh(veiculo)
    session.refresh(motorista)

    payload = {
        "nome": "Hemodiálise segunda",
        "destino": "ALFENAS",
        "unidade": "Santa Casa",
        "hora_saida": "05:00",
        "hora_retorno": "14:00",
        "veiculo_id": veiculo.id,
        "motorista_id": motorista.id,
        "motorista": motorista.nome,
        "finalidade": "consulta",
        "ativo": True,
        "pacientes": [
            {
                "paciente_id": pac.id,
                "tratamento": "Hemodiálise",
                "hora_consulta": "08:00",
                "acompanhante": False,
            }
        ],
    }
    resp = client.post("/api/tfd/viagens-recorrentes", json=payload)
    assert resp.status_code == 201, resp.text
    rec = resp.json()
    assert rec["nome"] == "Hemodiálise segunda"
    assert len(rec["pacientes"]) == 1

    data_viagem = str(date.today() + timedelta(days=4))
    gerar = client.post(
        f"/api/tfd/viagens-recorrentes/{rec['id']}/gerar",
        json={"data_viagem": data_viagem},
    )
    assert gerar.status_code == 201, gerar.text
    assert gerar.json()["passageiros"] == 1

    viagem = session.exec(
        select(Viagem).where(Viagem.data_viagem == date.fromisoformat(data_viagem))
    ).one()
    passag = session.exec(
        select(ViagemPaciente).where(ViagemPaciente.viagem_id == viagem.id)
    ).one()
    assert passag.paciente_id == pac.id


def test_remover_passageiro_volta_ou_cancela_fila(session: Session):
    _unidade, _lab, _proc, pac = _cenario(session)
    pac2 = Paciente(nome="João Paciente", cpf="", cns="")
    session.add(pac2)
    session.commit()
    session.refresh(pac2)
    viagem = Viagem(destino="ALFENAS", data_viagem=date.today() + timedelta(days=5))
    session.add(viagem)
    session.commit()
    session.refresh(viagem)

    f1 = ViagemFila(paciente_id=pac.id, destino="ALFENAS", status="alocado")
    f2 = ViagemFila(paciente_id=pac2.id, destino="ALFENAS", status="alocado")
    session.add_all([f1, f2])
    session.commit()
    session.refresh(f1)
    session.refresh(f2)
    p1 = ViagemPaciente(viagem_id=viagem.id, paciente_id=pac.id, viagem_fila_id=f1.id)
    p2 = ViagemPaciente(viagem_id=viagem.id, paciente_id=pac2.id, viagem_fila_id=f2.id)
    session.add_all([p1, p2])
    session.commit()
    session.refresh(p1)
    session.refresh(p2)

    admin = session.exec(select(User).where(User.id == 1)).first()
    if admin is None:
        admin = User(id=1, username="admin", password_hash="x", is_superuser=True)
        session.add(admin)
        session.commit()

    tfd_api.remover_passageiro(
        viagem.id, p1.id, acao="voltar_fila", db=session, ator=admin
    )
    session.refresh(f1)
    assert f1.status == "aguardando"

    tfd_api.remover_passageiro(
        viagem.id,
        p2.id,
        acao="remover_fila",
        motivo="Desistência do paciente",
        db=session,
        ator=admin,
    )
    session.refresh(f2)
    assert f2.status == "cancelado"
