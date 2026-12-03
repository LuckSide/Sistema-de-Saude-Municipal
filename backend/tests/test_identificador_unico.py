"""Identificador único de pedido: numero_pedido canônico + colunas legadas sincronizadas.

Cobre TFD (ExameFila) e laboratório (FilaPsf/SolicitacaoMestre), garantindo que
o número nasce uma única vez e não muda em agendamento/recepção/edição.
"""

from datetime import date

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.api.v1.tfd import (
    atualizar_exame,
    criar_exame,
    recepcionar_exame,
)
from app.db.session import _sincronizar_identificadores_legados
from app.models.cadastros_saude import Medico, UnidadeSaude
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import FilaPsf, Laboratorio, SolicitacaoMestre, VagaLab
from app.models.settings import SystemSettings  # noqa: F401  (registra tabela usada nas notificações)
from app.models.tfd import ExameFila, Paciente
from app.models.user import User
from app.schemas.tfd import ExameIn
from app.services.lab_fase6 import (
    criar_solicitacao_mestre,
    recepcionar_coleta,
)


@pytest.fixture(name="db")
def db_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.fixture(name="ator")
def ator_fixture():
    return User(username="admin_ident", nome="Admin Ident", is_superuser=True, is_active=True)


def _criar_paciente(db: Session, nome: str = "Paciente Identificador") -> Paciente:
    pac = Paciente(nome=nome, cpf="123.456.789-00", cns="700000000000123")
    db.add(pac)
    db.commit()
    db.refresh(pac)
    return pac


def _payload_exame(paciente_id: int, **overrides) -> ExameIn:
    base = dict(
        paciente_id=paciente_id,
        paciente_nome="Paciente Identificador",
        exame="0202010473 · HEMOGRAMA COMPLETO",
        codigo_procedimento="0202010473",
        tipo_fila="Exames Laboratoriais",
        especialidade="Clínica Geral",
        prioridade="rotina",
        justificativa="Investigação clínica de anemia persistente",
        cid_codigo="D50",
        cid_descricao="Anemia por deficiência de ferro",
        data_pedido=date.today(),
    )
    base.update(overrides)
    return ExameIn(**base)


# ---------------------------------------------------------------------------
# (a) criação gera o MESMO código em codigo_curto e numero_pedido
# ---------------------------------------------------------------------------


def test_criacao_exame_gera_codigo_unico_nos_dois_campos(db: Session, ator: User):
    pac = _criar_paciente(db)

    criado = criar_exame(_payload_exame(pac.id), db=db, ator=ator)

    assert criado.numero_pedido
    assert criado.numero_pedido == criado.codigo_curto
    assert criado.numero_pedido.startswith("SL-")


def test_criacao_exame_reaproveita_payload_antigo_com_codigo_curto(db: Session, ator: User):
    pac = _criar_paciente(db)
    codigo_antigo = "SL-2611-777777"

    criado = criar_exame(
        _payload_exame(pac.id, codigo_curto=codigo_antigo),
        db=db,
        ator=ator,
    )

    assert criado.numero_pedido == codigo_antigo
    assert criado.codigo_curto == codigo_antigo


def test_criacao_exame_reaproveita_numero_pedido_informado(db: Session, ator: User):
    pac = _criar_paciente(db)
    numero = "SL-2611-888888"

    criado = criar_exame(_payload_exame(pac.id, numero_pedido=numero), db=db, ator=ator)

    assert criado.numero_pedido == numero
    assert criado.codigo_curto == numero


# ---------------------------------------------------------------------------
# (b) agendamento, edição e recepção não alteram o código
# ---------------------------------------------------------------------------


def test_agendamento_e_recepcao_preservam_o_codigo(db: Session, ator: User):
    pac = _criar_paciente(db)
    med = Medico(nome="Dra. Executante", cpf="999.888.777-66")
    uni = UnidadeSaude(nome="Laboratório Central", cnes="9999999")
    db.add_all([med, uni])
    db.commit()
    db.refresh(med)
    db.refresh(uni)

    criado = criar_exame(_payload_exame(pac.id), db=db, ator=ator)
    numero_original = criado.numero_pedido
    assert numero_original == criado.codigo_curto

    # Edição + agendamento direto: nenhum novo número pode ser gerado.
    payload_agendamento = _payload_exame(
        pac.id,
        numero_pedido=criado.numero_pedido,
        codigo_curto=criado.codigo_curto,
        data_agendada=date.today(),
        hora_agendada="08:30",
        medico_id=med.id,
        unidade_saude_id=uni.id,
        status="agendado",
    )
    agendado = atualizar_exame(criado.id, payload_agendamento, db=db, ator=ator)

    assert agendado.numero_pedido == numero_original
    assert agendado.codigo_curto == numero_original
    assert agendado.status == "agendado"

    # Recepção: idem.
    recepcionado = recepcionar_exame(criado.id, None, db=db, ator=ator)
    assert recepcionado.numero_pedido == numero_original
    assert recepcionado.codigo_curto == numero_original

    # Edição de campos comuns sem enviar identificador também preserva.
    edicao_simples = _payload_exame(pac.id, observacoes="Observação atualizada")
    editado = atualizar_exame(criado.id, edicao_simples, db=db, ator=ator)
    assert editado.numero_pedido == numero_original
    assert editado.codigo_curto == numero_original


# ---------------------------------------------------------------------------
# (c) pedido da fila PSF mantém o mesmo código ao agendar/agendar em lote/recepcionar
# ---------------------------------------------------------------------------


def _lab_fixture(db: Session) -> tuple[Laboratorio, Paciente, SigtapProcedimento]:
    lab = Laboratorio(nome="Laboratório Ident", ativo=True)
    proc = SigtapProcedimento(
        codigo="0202010473",
        descricao="HEMOGRAFIA COMPLETA",
        instrumento="BPA-C",
        valor_sa=4.11,
    )
    pac = _criar_paciente(db, "Paciente Fila PSF")
    db.add_all([lab, proc])
    db.commit()
    db.refresh(lab)
    db.refresh(proc)
    db.add(
        VagaLab(
            laboratorio_id=lab.id,
            data=date.today(),
            vagas_totais=20,
            vagas_ocupadas=0,
        )
    )
    db.commit()
    db.refresh(lab)
    return lab, pac, proc


def test_pedido_da_fila_mantem_codigo_no_agendamento_e_recepcao(db: Session):
    lab, pac, proc = _lab_fixture(db)
    codigo_fila = "SL-2611-555555"
    fila = FilaPsf(
        codigo_solicitacao=codigo_fila,
        paciente_id=pac.id,
        especialidade="Clínica Geral",
        unidade_psf="PSF Central",
        medico_solicitante="Dra. Fila",
        data_solicitacao=date.today(),
        data_pedido=date.today(),
        status="na_fila",
        sigtap_ids_json=f"[{proc.id}]",
    )
    db.add(fila)
    db.commit()
    db.refresh(fila)

    mestre = criar_solicitacao_mestre(
        db,
        paciente_id=pac.id,
        data_agendada=date.today(),
        laboratorio_id=lab.id,
        origem_fila_id=fila.id,
        agendado_por="admin",
        itens={proc.id: 1},
    )

    assert mestre.codigo_solicitacao == codigo_fila
    db.refresh(fila)
    assert fila.codigo_solicitacao == codigo_fila

    recepcionado = recepcionar_coleta(db, mestre.id, "admin")
    assert recepcionado.codigo_solicitacao == codigo_fila
    db.refresh(fila)
    assert fila.codigo_solicitacao == codigo_fila


def test_fila_sem_codigo_gera_um_unico_codigo_no_mestre_e_na_fila(db: Session):
    lab, pac, proc = _lab_fixture(db)
    fila = FilaPsf(
        codigo_solicitacao="",
        paciente_id=pac.id,
        especialidade="Clínica Geral",
        unidade_psf="PSF Central",
        medico_solicitante="Dra. Fila",
        data_solicitacao=date.today(),
        data_pedido=date.today(),
        status="na_fila",
        sigtap_ids_json=f"[{proc.id}]",
    )
    db.add(fila)
    db.commit()
    db.refresh(fila)

    mestre = criar_solicitacao_mestre(
        db,
        paciente_id=pac.id,
        data_agendada=date.today(),
        laboratorio_id=lab.id,
        origem_fila_id=fila.id,
        agendado_por="admin",
        itens={proc.id: 1},
    )

    db.refresh(fila)
    assert mestre.codigo_solicitacao
    assert mestre.codigo_solicitacao == fila.codigo_solicitacao


def test_marcacao_direta_gera_um_unico_codigo(db: Session):
    lab, pac, proc = _lab_fixture(db)

    mestre = criar_solicitacao_mestre(
        db,
        paciente_id=pac.id,
        data_agendada=date.today(),
        laboratorio_id=lab.id,
        agendado_por="admin",
        itens={proc.id: 1},
    )

    assert mestre.codigo_solicitacao
    assert mestre.origem_fila_id is None


# ---------------------------------------------------------------------------
# (d) rotina de sincronização idempotente de legados
# ---------------------------------------------------------------------------


def test_rotina_sincroniza_legados_e_e_idempotente(db: Session):
    lab = Laboratorio(nome="Laboratório Legado", ativo=True)
    pac = _criar_paciente(db, "Paciente Legado")
    db.add(lab)
    db.commit()
    db.refresh(lab)
    db.refresh(pac)

    # TFD: apenas numero_pedido / apenas codigo_curto / divergentes / ambos vazios.
    so_numero = ExameFila(
        paciente_id=pac.id, exame="EXAME SO NUMERO", numero_pedido="SL-2611-100001",
        data_pedido=date.today(),
    )
    so_codigo = ExameFila(
        paciente_id=pac.id, exame="EXAME SO CODIGO", codigo_curto="SL-2611-100002",
        data_pedido=date.today(),
    )
    divergente = ExameFila(
        paciente_id=pac.id, exame="EXAME DIVERGENTE",
        numero_pedido="SL-2611-100003", codigo_curto="EX-ANTIGO",
        data_pedido=date.today(),
    )
    vazio = ExameFila(
        paciente_id=pac.id, exame="EXAME VAZIO", numero_pedido="", codigo_curto="",
        data_pedido=date.today(),
    )
    db.add_all([so_numero, so_codigo, divergente, vazio])
    db.commit()

    # Laboratório: mestre herda da fila; fila herda do mestre; ambos vazios.
    fila_com_codigo = FilaPsf(
        codigo_solicitacao="SL-2611-100010", paciente_id=pac.id,
        data_solicitacao=date.today(), status="na_fila",
    )
    fila_sem_codigo = FilaPsf(
        codigo_solicitacao="", paciente_id=pac.id,
        data_solicitacao=date.today(), status="na_fila",
    )
    db.add_all([fila_com_codigo, fila_sem_codigo])
    db.commit()
    db.refresh(fila_com_codigo)
    db.refresh(fila_sem_codigo)

    mestre_herda = SolicitacaoMestre(
        codigo_solicitacao="", paciente_id=pac.id, data_agendada=date.today(),
        laboratorio_id=lab.id, origem_fila_id=fila_com_codigo.id, status="agendado",
    )
    mestre_fornece = SolicitacaoMestre(
        codigo_solicitacao="SL-2611-100011", paciente_id=pac.id,
        data_agendada=date.today(), laboratorio_id=lab.id,
        origem_fila_id=fila_sem_codigo.id, status="agendado",
    )
    mestre_direto = SolicitacaoMestre(
        codigo_solicitacao="", paciente_id=pac.id, data_agendada=date.today(),
        laboratorio_id=lab.id, status="agendado",
    )
    db.add_all([mestre_herda, mestre_fornece, mestre_direto])
    db.commit()

    stats = _sincronizar_identificadores_legados(db.connection(), force=True)
    db.commit()
    db.expire_all()

    def _um(exame_nome: str) -> ExameFila:
        return db.exec(select(ExameFila).where(ExameFila.exame == exame_nome)).one()

    assert _um("EXAME SO NUMERO").codigo_curto == "SL-2611-100001"
    assert _um("EXAME SO CODIGO").numero_pedido == "SL-2611-100002"
    assert _um("EXAME DIVERGENTE").codigo_curto == "SL-2611-100003"
    assert _um("EXAME DIVERGENTE").numero_pedido == "SL-2611-100003"
    vazio_db = _um("EXAME VAZIO")
    assert vazio_db.numero_pedido == vazio_db.codigo_curto
    assert vazio_db.numero_pedido

    db.refresh(mestre_herda)
    db.refresh(mestre_fornece)
    db.refresh(fila_sem_codigo)
    db.refresh(mestre_direto)
    assert mestre_herda.codigo_solicitacao == "SL-2611-100010"
    assert fila_sem_codigo.codigo_solicitacao == "SL-2611-100011"
    assert mestre_direto.codigo_solicitacao
    assert stats["tfd_exames_fila"] > 0
    assert stats["lab_fila_psf"] > 0 or stats["lab_solic_mestre"] > 0

    # Idempotência: nenhuma linha precisa ser corrigida novamente.
    stats2 = _sincronizar_identificadores_legados(db.connection(), force=True)
    db.commit()
    assert sum(stats2.values()) == 0
