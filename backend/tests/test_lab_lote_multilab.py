"""Testes da liberação de exames de sangue com divisão entre laboratórios e dias.

Cobrem o novo fluxo da tela de orçamento/liberação:
- distribuição equilibrada da fila entre vários laboratórios e datas;
- uso do preço do contrato do laboratório escolhido;
- criação de um lote por laboratório, sem perder lançamentos;
- geração do BPA após a coleta dos exames liberados.
"""

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlmodel import Session, SQLModel, create_engine, select
from sqlalchemy.pool import StaticPool

from app.models.cadastros_saude import Medico, UnidadeSaude
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    FilaPsf,
    ItemSolic,
    LabContrato,
    LabContratoPrecoCustomizado,
    LabLoteLiberacao,
    LabOrcamentoMensal,
    Laboratorio,
    SolicitacaoMestre,
    VagaLab,
)
from app.models.tfd import Paciente
from app.schemas.lab_fase6 import LabLoteConsolidarIn, LabLotePreviaIn, LabOrcamentoIn
from app.services.bpa_export_service import gerar_bpa_completo_municipio
from app.services.lab_fase6 import criar_solicitacao_mestre
from app.services.lab_lote_service import (
    calcular_previa_lote,
    consolidar_lote_atomico,
    definir_orcamento_mensal,
    obter_orcamento_competencia,
)


@pytest.fixture(name="db")
def db_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _criar_cenario(db: Session):
    hoje = date.today()
    data1 = hoje + timedelta(days=2)
    data2 = hoje + timedelta(days=3)
    comp = data1.strftime("%Y-%m")

    lab1 = Laboratorio(nome="Lab Alfa", ativo=True)
    lab2 = Laboratorio(nome="Lab Beta", ativo=True)
    db.add_all([lab1, lab2])

    unidade = UnidadeSaude(nome="PSF Centro", cnes="2146479", ativo=True)
    medico = Medico(nome="Dra. Ana", crm="12345", cbo_codigo="225125", ativo=True)
    db.add_all([unidade, medico])
    db.flush()

    proc = SigtapProcedimento(
        codigo="0202010473",
        descricao="HEMOGRAMA COMPLETO",
        instrumento="BPA-C",
        valor_sa=4.11,
    )
    db.add(proc)
    db.flush()

    pacientes = []
    for i in range(1, 7):
        pac = Paciente(
            nome=f"Paciente {i}",
            cpf=f"1234567890{i}",
            cns=f"70000000000000{i}",
            codigo_prontuario=f"PR-{i:05d}",
            nascimento=date(1980, 1, 1),
            sexo="F",
            endereco="Rua Central",
            endereco_numero="10",
            bairro="Centro",
            cep="37177000",
            telefone="35999999999",
            eh_teste=False,
        )
        db.add(pac)
        pacientes.append(pac)
    db.flush()

    for i, pac in enumerate(pacientes, start=1):
        db.add(
            FilaPsf(
                codigo_solicitacao=f"F-{i}",
                public_token=f"tok-{i}",
                paciente_id=pac.id,
                unidade_psf="PSF Centro",
                unidade_saude_id=unidade.id,
                medico_solicitante=medico.nome,
                medico_cbo_codigo=medico.cbo_codigo,
                data_solicitacao=hoje - timedelta(days=10 - i),
                status="na_fila",
                prioridade="urgente" if i == 1 else "rotina",
                sigtap_ids_json=json.dumps([proc.id]),
            )
        )

    # Duas vagas por laboratório/dia.
    for lab in (lab1, lab2):
        for d in (data1, data2):
            db.add(VagaLab(laboratorio_id=lab.id, data=d, vagas_totais=2, vagas_ocupadas=0))

    definir_orcamento_mensal(
        db, LabOrcamentoIn(competencia=comp, teto_mensal=1000.0), usuario_nome="Teste"
    )
    db.commit()
    return {
        "hoje": hoje,
        "comp": comp,
        "datas": [data1, data2],
        "lab1": lab1,
        "lab2": lab2,
        "proc": proc,
        "pacientes": pacientes,
    }


def test_previa_distribui_entre_laboratorios_e_dias(db: Session):
    c = _criar_cenario(db)
    previa = calcular_previa_lote(
        db,
        LabLotePreviaIn(
            competencia=c["comp"],
            laboratorio_ids=[c["lab1"].id, c["lab2"].id],
            valor_limite=500.0,
            datas_agendamento=c["datas"],
        ),
    )

    assert previa.bloqueado is False
    assert previa.tem_deficit_vagas is False
    assert previa.total_pacientes_contemplados == 6
    assert len(previa.laboratorios) == 2
    assert sum(r.pacientes for r in previa.laboratorios) == 6

    # Nenhum laboratório/dia pode ultrapassar sua cota.
    for dia in previa.distribuicao_dias:
        assert dia.pacientes_alocados <= dia.vagas_livres
        assert dia.deficit == 0

    # A distribuição usa os dois laboratórios e mais de um dia.
    labs_usados = {p.laboratorio_id for p in previa.pacientes}
    dias_usados = {p.data_agendada_sugerida for p in previa.pacientes}
    assert labs_usados == {c["lab1"].id, c["lab2"].id}
    assert len(dias_usados) >= 2

    # Cada paciente traz o laboratório e o dia que serão efetivamente usados.
    for pac in previa.pacientes:
        assert pac.laboratorio_id in {c["lab1"].id, c["lab2"].id}
        assert pac.data_agendada_sugerida is not None


def test_consolidacao_multilab_usa_preco_do_contrato_e_nao_perde_lancamentos(db: Session):
    c = _criar_cenario(db)
    contrato = LabContrato(
        laboratorio_id=c["lab1"].id,
        numero_contrato="CONT-TESTE-1",
        data_inicio=c["hoje"] - timedelta(days=30),
        data_fim=c["hoje"] + timedelta(days=365),
        valor_total_contrato=10000.0,
        valor_mensal_teto=5000.0,
        status="ativo",
    )
    db.add(contrato)
    db.flush()
    db.add(
        LabContratoPrecoCustomizado(
            contrato_id=contrato.id,
            sigtap_id=c["proc"].id,
            codigo_sigtap=c["proc"].codigo,
            valor_customizado=9.99,
            vigencia_inicio=c["hoje"] - timedelta(days=30),
            ativo=True,
        )
    )
    db.commit()

    previa = calcular_previa_lote(
        db,
        LabLotePreviaIn(
            competencia=c["comp"],
            laboratorio_ids=[c["lab1"].id, c["lab2"].id],
            valor_limite=500.0,
            datas_agendamento=c["datas"],
        ),
    )
    assert previa.bloqueado is False
    # Lab Alfa usa o preço do contrato (9,99); Lab Beta usa o SIGTAP (4,11).
    assert previa.valor_consumido_estimado == pytest.approx(3 * 9.99 + 3 * 4.11, abs=0.01)

    alocacoes = [
        {
            "fila_id": p.fila_id,
            "laboratorio_id": p.laboratorio_id,
            "data_agendada": p.data_agendada_sugerida.isoformat(),
        }
        for p in previa.pacientes
    ]

    lote = consolidar_lote_atomico(
        db,
        LabLoteConsolidarIn(
            competencia=c["comp"],
            laboratorio_ids=[c["lab1"].id, c["lab2"].id],
            valor_solicitado=500.0,
            datas_agendamento=[d.isoformat() for d in c["datas"]],
            fila_ids_confirmados=[p.fila_id for p in previa.pacientes],
            alocacoes_confirmadas=alocacoes,
            hora_padrao="07:30",
            observacoes="Liberação multiprestador",
        ),
        usuario_nome="Secretaria",
    )

    # Um lote por laboratório, ambos no mesmo retorno.
    assert len(lote.lotes) == 2
    assert {l.laboratorio_id for l in lote.lotes} == {c["lab1"].id, c["lab2"].id}
    assert sum(l.qtd_pacientes for l in lote.lotes) == 6
    assert sum(l.qtd_exames for l in lote.lotes) == 6

    lotes_db = db.exec(select(LabLoteLiberacao)).all()
    assert len(lotes_db) == 2
    assert sum(l.qtd_pacientes for l in lotes_db) == 6

    # Todos os pedidos da fila foram agendados e nenhum foi perdido.
    filas = db.exec(select(FilaPsf)).all()
    assert all(f.status == "agendado" for f in filas)
    assert all(f.lote_id is not None for f in filas)

    mestres = db.exec(select(SolicitacaoMestre)).all()
    assert len(mestres) == 6
    assert all(m.unidade_saude_id is not None for m in mestres)
    assert all(m.hora_agendada == "07:30" for m in mestres)

    for mestre in mestres:
        itens = db.exec(select(ItemSolic).where(ItemSolic.solicitacao_id == mestre.id)).all()
        assert len(itens) == 1
        item = itens[0]
        if mestre.laboratorio_id == c["lab1"].id:
            assert float(item.valor_unitario_aplicado) == pytest.approx(9.99)
            assert item.origem_preco == "contrato_custom"
            assert item.contrato_id == contrato.id
        else:
            assert float(item.valor_unitario_aplicado) == pytest.approx(4.11)
            assert item.origem_preco == "sigtap_padrao"

    orc = db.exec(select(LabOrcamentoMensal).where(LabOrcamentoMensal.competencia == c["comp"])).one()
    assert float(orc.valor_consumido) == pytest.approx(3 * 9.99 + 3 * 4.11, abs=0.01)

    # As cotas de cada combinação laboratório/dia foram consumidas sem estourar.
    vagas = db.exec(select(VagaLab)).all()
    assert sum(v.vagas_ocupadas for v in vagas) == 6
    assert all(v.vagas_ocupadas <= v.vagas_totais for v in vagas)
    for lab_id in (c["lab1"].id, c["lab2"].id):
        ocupadas_lab = sum(v.vagas_ocupadas for v in vagas if v.laboratorio_id == lab_id)
        assert ocupadas_lab == 3


def test_bpa_fatura_exames_liberados_pelo_lote_apos_coleta(db: Session):
    c = _criar_cenario(db)
    # Deixa a fila com um paciente só para simplificar a conferência do BPA.
    filas = db.exec(select(FilaPsf).order_by(FilaPsf.id)).all()
    for f in filas[1:]:
        f.status = "cancelado"
    db.commit()

    previa = calcular_previa_lote(
        db,
        LabLotePreviaIn(
            competencia=c["comp"],
            laboratorio_ids=[c["lab1"].id, c["lab2"].id],
            valor_limite=100.0,
            datas_agendamento=c["datas"],
        ),
    )
    assert previa.total_pacientes_contemplados == 1
    aloc = previa.pacientes[0]

    lote = consolidar_lote_atomico(
        db,
        LabLoteConsolidarIn(
            competencia=c["comp"],
            laboratorio_ids=[c["lab1"].id, c["lab2"].id],
            valor_solicitado=100.0,
            datas_agendamento=[d.isoformat() for d in c["datas"]],
            alocacoes_confirmadas=[
                {
                    "fila_id": aloc.fila_id,
                    "laboratorio_id": aloc.laboratorio_id,
                    "data_agendada": aloc.data_agendada_sugerida.isoformat(),
                }
            ],
        ),
        usuario_nome="Secretaria",
    )
    assert lote.qtd_pacientes == 1

    mestre = db.exec(select(SolicitacaoMestre)).one()
    mestre.status = "coletado"
    db.add(mestre)
    db.commit()

    resultado = gerar_bpa_completo_municipio(db, c["comp"])
    assert resultado["total_exames"] >= 1
    assert c["proc"].codigo in resultado["conteudo_csv"]


def test_orcamento_mostra_gasto_de_agendamentos_individuais_da_fila(db: Session):
    c = _criar_cenario(db)
    fila = db.exec(select(FilaPsf).order_by(FilaPsf.id)).first()
    assert fila is not None

    # Simula um agendamento individual feito pela tela de marcação, sem lote.
    mestre = SolicitacaoMestre(
        paciente_id=fila.paciente_id,
        laboratorio_id=c["lab2"].id,
        data_agendada=c["datas"][0],
        status="coletado",
        origem_fila_id=fila.id,
    )
    db.add(mestre)
    db.flush()
    db.add(
        ItemSolic(
            solicitacao_id=mestre.id,
            sigtap_id=c["proc"].id,
            quantidade=2,
            valor_unitario_aplicado=4.11,
        )
    )
    db.commit()

    orc = obter_orcamento_competencia(db, c["comp"])
    assert orc is not None
    assert orc.valor_consumido == pytest.approx(8.22)
    assert orc.saldo_disponivel == pytest.approx(1000.0 - 8.22)

    previa = calcular_previa_lote(
        db,
        LabLotePreviaIn(
            competencia=c["comp"],
            laboratorio_ids=[c["lab1"].id],
            valor_limite=500.0,
            datas_agendamento=c["datas"],
        ),
    )
    assert previa.saldo_orcamento_atual == pytest.approx(1000.0 - 8.22)


def test_marcacao_individual_da_fila_respeita_verba_mensal(db: Session):
    c = _criar_cenario(db)
    definir_orcamento_mensal(
        db, LabOrcamentoIn(competencia=c["comp"], teto_mensal=1.0), usuario_nome="Teste"
    )
    fila = db.exec(select(FilaPsf).order_by(FilaPsf.id)).first()
    assert fila is not None

    with pytest.raises(HTTPException) as exc_info:
        criar_solicitacao_mestre(
            db,
            paciente_id=fila.paciente_id,
            data_agendada=c["datas"][0],
            laboratorio_id=c["lab1"].id,
            itens={c["proc"].id: 1},
            origem_fila_id=fila.id,
            unidade_saude_id=fila.unidade_saude_id,
            unidade_psf=fila.unidade_psf,
            agendado_por="Operador",
        )
    assert exc_info.value.status_code == 400
    assert "Verba mensal" in exc_info.value.detail
    assert db.exec(select(SolicitacaoMestre)).all() == []

    db.refresh(fila)
    assert fila.status == "na_fila"
