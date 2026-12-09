"""Testes dos fluxos: feriados/vagas, múltiplas unidades, agenda profissional e BPA automático."""

from datetime import date, timedelta
import json

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.api.v1 import lab_fase6
from app.api.v1 import producao_ambulatorial as prod_api
from app.api.v1.tfd import (
    PacienteUnidadesIn,
    _unidades_vinculadas_paciente,
    criar_paciente,
    definir_unidades_paciente,
)
from app.models.agenda_profissional import AgendaProfissional, AgendamentoProfissional
from app.models.cadastros_saude import Medico, UnidadeSaude
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import FilaPsf, Laboratorio, SolicitacaoMestre, VagaLab
from app.models.tfd import Paciente, PacienteUnidade
from app.models.user import User
from app.schemas.lab_fase6 import LabFeriadoBloqueioIn
from app.schemas.producao_ambulatorial import ProducaoAmbulatorialCreate
from app.schemas.tfd import PacienteIn
from app.services.lab_fase6 import criar_solicitacao_mestre


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _lab(db: Session, nome: str = "Lab Teste") -> Laboratorio:
    lab = Laboratorio(nome=nome, ativo=True)
    db.add(lab)
    db.commit()
    db.refresh(lab)
    return lab


def _paciente(db: Session, nome: str = "Paciente Teste") -> Paciente:
    p = Paciente(nome=nome, cpf="", cns="")
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def test_feriado_remove_vagas_livres_e_preserva_agendamentos(db: Session):
    lab = _lab(db)
    dia = date.today() + timedelta(days=10)
    com_agenda = VagaLab(
        laboratorio_id=lab.id,
        data=dia,
        vagas_totais=15,
        vagas_ocupadas=2,
        vagas_diretas_totais=5,
        vagas_diretas_ocupadas=0,
        vagas_fila_totais=10,
        vagas_fila_ocupadas=2,
    )
    lab2 = _lab(db, "Lab Teste 2")
    sem_agenda = VagaLab(
        laboratorio_id=lab2.id,
        data=dia,
        vagas_totais=8,
        vagas_ocupadas=0,
        vagas_diretas_totais=3,
        vagas_fila_totais=5,
    )
    db.add(com_agenda)
    db.add(sem_agenda)
    db.commit()
    db.refresh(com_agenda)
    db.refresh(sem_agenda)

    ret = lab_fase6.cadastrar_feriado(
        LabFeriadoBloqueioIn(
            data=dia,
            descricao="Feriado Municipal",
            bloquear_agendamento=True,
            laboratorio_id=None,
        ),
        db=db,
        _=None,
    )
    assert ret.vagas_livres_removidas == 13 + 8
    assert ret.vagas_preservadas_com_agendamento == 1

    db.refresh(com_agenda)
    assert com_agenda.vagas_totais == 2
    assert com_agenda.vagas_diretas_totais == 0
    assert com_agenda.vagas_fila_totais == 2
    assert com_agenda.vagas_diretas_ocupadas == 0
    assert com_agenda.vagas_fila_ocupadas == 2

    assert db.get(VagaLab, sem_agenda.id) is None


def test_vagas_diretas_e_fila_sao_consumidas_separadamente(db: Session):
    lab = _lab(db)
    pac = _paciente(db)
    proc = SigtapProcedimento(codigo="0301010072", descricao="CONSULTA TESTE", instrumento="BPA-C")
    db.add(proc)
    db.commit()
    db.refresh(proc)
    dia = date.today() + timedelta(days=5)
    vaga = VagaLab(
        laboratorio_id=lab.id,
        data=dia,
        vagas_totais=2,
        vagas_ocupadas=0,
        vagas_diretas_totais=1,
        vagas_fila_totais=1,
    )
    db.add(vaga)
    fila = FilaPsf(
        paciente_id=pac.id,
        especialidade="CLINICA",
        unidade_psf="PSF Centro",
        medico_solicitante="Medico",
        data_solicitacao=date.today(),
        status="na_fila",
        sigtap_ids_json=json.dumps([proc.id]),
    )
    db.add(fila)
    db.commit()
    db.refresh(vaga)
    db.refresh(fila)

    criar_solicitacao_mestre(
        db,
        paciente_id=pac.id,
        data_agendada=dia,
        laboratorio_id=lab.id,
        origem_fila_id=fila.id,
        itens={proc.id: 1},
    )
    db.refresh(vaga)
    assert (vaga.vagas_diretas_ocupadas, vaga.vagas_fila_ocupadas) == (0, 1)

    # Segunda marcação é direta e precisa consumir a cota direta.
    criar_solicitacao_mestre(
        db,
        paciente_id=pac.id,
        data_agendada=dia,
        laboratorio_id=lab.id,
        itens={proc.id: 1},
    )
    db.refresh(vaga)
    assert (vaga.vagas_diretas_ocupadas, vaga.vagas_fila_ocupadas) == (1, 1)
    assert vaga.vagas_ocupadas == 2

    # Terceira marcação não deve encontrar vaga livre.
    from fastapi import HTTPException

    with pytest.raises(HTTPException):
        criar_solicitacao_mestre(
            db,
            paciente_id=pac.id,
            data_agendada=dia,
            laboratorio_id=lab.id,
            itens={proc.id: 1},
        )


def test_paciente_com_multiplas_unidades(db: Session):
    u1 = UnidadeSaude(nome="PSF Centro", ativo=True)
    u2 = UnidadeSaude(nome="PSF Rural", ativo=True)
    db.add(u1)
    db.add(u2)
    db.commit()
    db.refresh(u1)
    db.refresh(u2)

    pac = criar_paciente(
        PacienteIn(
            nome="Maria de Teste",
            unidade_saude_id=u1.id,
            unidades_vinculadas=[u1.id, u2.id],
        ),
        db=db,
        _=None,
    )
    vinculos = db.exec(
        select(PacienteUnidade).where(PacienteUnidade.paciente_id == pac.id)
    ).all()
    assert {v.unidade_saude_id for v in vinculos} == {u1.id, u2.id}

    lista = _unidades_vinculadas_paciente(db, pac)
    assert {u["id"] for u in lista} == {u1.id, u2.id}
    assert next(u for u in lista if u["id"] == u1.id)["principal"] is True

    definir_unidades_paciente(
        pac.id, PacienteUnidadesIn(unidades_ids=[u2.id]), db=db, _=None
    )
    db.refresh(pac)
    lista2 = _unidades_vinculadas_paciente(db, pac)
    assert {u["id"] for u in lista2} == {u1.id, u2.id}  # primária é sempre preservada


def test_agenda_profissional_recepciona_e_fatura_bpa_uma_vez(db: Session):
    uni = UnidadeSaude(nome="UBS Centro", ativo=True, cnes="1234567")
    med = Medico(nome="Dra. Agenda", cbo_codigo="225125", ativo=True)
    proc = SigtapProcedimento(
        codigo="0301010072",
        descricao="CONSULTA MEDICA TESTE",
        instrumento="BPA-C",
        valor_sa=10.0,
        exige_cbo=False,
    )
    db.add_all([uni, med, proc])
    db.commit()
    db.refresh(uni)
    db.refresh(med)
    db.refresh(proc)
    pac = _paciente(db, "João Agenda")
    ator = User(username="operador", nome="Operador", is_superuser=True)

    alvo = date.today() + timedelta(days=1)
    agenda = prod_api.criar_agenda_profissional(
        prod_api.AgendaProfissionalIn(
            medico_id=med.id,
            unidade_saude_id=uni.id,
            dia_semana=alvo.weekday(),
            hora_inicio="08:00",
            hora_fim="10:00",
            duracao_minutos=30,
            procedimento_id=proc.id,
            cbo_codigo="225125",
        ),
        db=db,
        ator=ator,
    )
    assert agenda.id

    horarios = prod_api.horarios_disponiveis_agenda(
        medico_id=med.id, data_ref=alvo, db=db, ator=ator
    )
    assert horarios and horarios[0]["hora"] == "08:00"

    ag = prod_api.marcar_agendamento_profissional(
        prod_api.AgendamentoProfissionalIn(
            agenda_id=agenda.id,
            medico_id=med.id,
            unidade_saude_id=uni.id,
            paciente_id=pac.id,
            data=alvo,
            hora="08:00",
            procedimento_id=proc.id,
            cbo_codigo="225125",
        ),
        db=db,
        ator=ator,
    )
    assert ag.status == "agendado"

    r1 = prod_api.recepcionar_agendamento_profissional(ag.id, db=db, ator=ator)
    assert r1["ok"] and not r1["ja_faturado"]
    assert r1["producao_id"]
    ag_db = db.get(AgendamentoProfissional, ag.id)
    assert ag_db.status == "recepcionado"
    assert ag_db.producao_id == r1["producao_id"]

    r2 = prod_api.recepcionar_agendamento_profissional(ag.id, db=db, ator=ator)
    assert r2["ja_faturado"] is True
    assert r2["producao_id"] == r1["producao_id"]


def test_lancamento_em_grupo_grava_multiplos_registros(db: Session):
    uni = UnidadeSaude(nome="UBS Grupo", ativo=True)
    med = Medico(nome="Dr. Grupo", cbo_codigo="225125", ativo=True)
    proc = SigtapProcedimento(
        codigo="0301010072",
        descricao="CONSULTA COLETIVA TESTE",
        instrumento="BPA-C",
        valor_sa=5.0,
        exige_cbo=False,
    )
    db.add_all([uni, med, proc])
    db.commit()
    db.refresh(uni)
    db.refresh(med)
    db.refresh(proc)
    ator = User(username="operador", nome="Operador", is_superuser=True)

    base = dict(
        unidade_saude_id=uni.id,
        medico_id=med.id,
        procedimento_id=proc.id,
        procedimento_codigo=proc.codigo,
        procedimento_nome=proc.descricao,
        cbo_codigo="225125",
        competencia=date.today().strftime("%Y%m"),
        data_atendimento=date.today(),
        instrumento_registro="BPA-C",
    )
    ret = prod_api.cadastrar_producao_em_lote(
        prod_api.ProducaoLoteIn(
            itens=[
                ProducaoAmbulatorialCreate(**base, quantidade=3),
                ProducaoAmbulatorialCreate(**base, quantidade=2),
            ],
            modo="grupo",
        ),
        db=db,
        ator=ator,
    )
    assert ret["total"] == 2
    assert len(ret["ids"]) == 2
