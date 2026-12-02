from datetime import date

from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.models.lab_exames import SigtapProcedimento, SigtapProcedimentoCompetencia
from app.models.lab_fase6 import (
    ItemSolic,
    LabContrato,
    LabContratoPrecoCustomizado,
    LabFechamentoFaturamento,
    Laboratorio,
    SolicitacaoMestre,
)
from app.models.tfd import Paciente
from app.services.lab_contratos_service import resolver_preco_procedimento
from app.services.lab_faturamento_service import (
    obter_relatorio_prestador,
    recalcular_precos_competencia,
)
from app.services.sigtap_competencia_service import (
    carregar_mapa_sigtap_competencia,
    deve_atualizar_mestre_sigtap,
    registrar_competencia_sigtap,
)


def _novo_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def test_sigtap_competencia_12_nao_afeta_competencia_11():
    with _novo_session() as db:
        # 1. Sistema tinha SIGTAP 2026-11 carregado (valor_sa = 3.51)
        proc = SigtapProcedimento(
            codigo="0202010279",
            descricao="COLESTEROL TOTAL",
            valor_sa=3.51,
            valor_sp=0.0,
            valor_sh=0.0,
            competencia="2026-11",
        )
        db.add(proc)
        db.commit()
        db.refresh(proc)

        # 2. Importação posterior da competência 2026-12 com reajuste (valor_sa = 5.00)
        existentes = {proc.codigo: proc}
        pend_proc = {
            proc.codigo: {
                "codigo": proc.codigo,
                "descricao": proc.descricao,
                "valor_sa": 5.00,
                "valor_sp": 0.0,
                "valor_sh": 0.0,
                "competencia": "2026-12",
            }
        }
        registrar_competencia_sigtap(db, "2026-12", pend_proc, existentes)
        assert deve_atualizar_mestre_sigtap(proc.competencia, "2026-12") is True
        proc.valor_sa = 5.00
        proc.competencia = "2026-12"
        db.add(proc)
        db.commit()

        # Verifica que tanto 2026-11 (snapshot automático) quanto 2026-12 foram gravados
        hist_11 = db.exec(
            select(SigtapProcedimentoCompetencia).where(
                SigtapProcedimentoCompetencia.codigo == proc.codigo,
                SigtapProcedimentoCompetencia.competencia == "2026-11",
            )
        ).first()
        hist_12 = db.exec(
            select(SigtapProcedimentoCompetencia).where(
                SigtapProcedimentoCompetencia.codigo == proc.codigo,
                SigtapProcedimentoCompetencia.competencia == "2026-12",
            )
        ).first()
        assert hist_11 is not None and hist_11.valor_sa == 3.51
        assert hist_12 is not None and hist_12.valor_sa == 5.00

        # 3. Importar competência antiga (2026-10) NÃO deve rebaixar o mestre 2026-12
        assert deve_atualizar_mestre_sigtap(proc.competencia, "2026-10") is False

        # 4. Resolução de preço para 2026-11 usa R$ 3.51 e para 2026-12 usa R$ 5.00
        lab = Laboratorio(nome="Lab Teste", ativo=True)
        db.add(lab)
        db.commit()
        db.refresh(lab)

        mapa_11 = carregar_mapa_sigtap_competencia(db, "2026-11")
        mapa_12 = carregar_mapa_sigtap_competencia(db, "2026-12")

        v11, orig11, _ = resolver_preco_procedimento(
            db, lab.id, proc.id, date(2026, 11, 15), proc_padrao=proc, sigtap_comp_map=mapa_11
        )
        v12, orig12, _ = resolver_preco_procedimento(
            db, lab.id, proc.id, date(2026, 12, 10), proc_padrao=proc, sigtap_comp_map=mapa_12
        )
        assert v11 == 3.51 and orig11 == "sigtap_padrao"
        assert v12 == 5.00 and orig12 == "sigtap_padrao"


def test_recalcular_precos_competencia_aplica_contrato_e_preserva_sigtap_competencia():
    with _novo_session() as db:
        lab = Laboratorio(nome="Labcon Teste", ativo=True)
        pac = Paciente(nome="Paciente Teste", eh_teste=False)
        proc_contrato = SigtapProcedimento(
            codigo="0202010503",
            descricao="HEMOGLOBINA GLICADA",
            valor_sa=7.86,
            competencia="2026-11",
        )
        proc_sigtap = SigtapProcedimento(
            codigo="0202010600",
            descricao="MICROALBUMINURIA",
            valor_sa=8.12,
            competencia="2026-11",
        )
        db.add_all([lab, pac, proc_contrato, proc_sigtap])
        db.commit()
        db.refresh(lab)
        db.refresh(pac)
        db.refresh(proc_contrato)
        db.refresh(proc_sigtap)

        # Solicitação de 2026-11 gravada inicialmente sem contrato (valores SIGTAP 2026-11)
        sol = SolicitacaoMestre(
            codigo_sol="SOL-202611-001",
            paciente_id=pac.id,
            laboratorio_id=lab.id,
            data_agendada=date(2026, 11, 10),
            status="realizado",
        )
        db.add(sol)
        db.commit()
        db.refresh(sol)

        it1 = ItemSolic(
            solicitacao_id=sol.id,
            sigtap_id=proc_contrato.id,
            quantidade=2,
            valor_unitario_aplicado=7.86,
            origem_preco="sigtap_padrao",
        )
        it2 = ItemSolic(
            solicitacao_id=sol.id,
            sigtap_id=proc_sigtap.id,
            quantidade=1,
            valor_unitario_aplicado=0.0,  # item antigo sem preço
            origem_preco="sigtap_padrao",
        )
        db.add_all([it1, it2])
        db.commit()

        # Simula que a tabela SIGTAP foi atualizada para 2026-12 com aumento em MICROALBUMINURIA
        registrar_competencia_sigtap(
            db,
            "2026-12",
            {
                proc_contrato.codigo: {"valor_sa": 10.00, "valor_sp": 0.0, "valor_sh": 0.0},
                proc_sigtap.codigo: {"valor_sa": 20.00, "valor_sp": 0.0, "valor_sh": 0.0},
            },
            {proc_contrato.codigo: proc_contrato, proc_sigtap.codigo: proc_sigtap},
        )
        proc_contrato.valor_sa = 10.00
        proc_contrato.competencia = "2026-12"
        proc_sigtap.valor_sa = 20.00
        proc_sigtap.competencia = "2026-12"
        db.add_all([proc_contrato, proc_sigtap])
        db.commit()

        # Agora o município cadastra o contrato vigente em 2026-11 com preço negociado para HEMOGLOBINA GLICADA
        contrato = LabContrato(
            laboratorio_id=lab.id,
            numero_contrato="189/2026",
            data_inicio=date(2026, 1, 1),
            data_fim=date(2026, 12, 31),
            status="ativo",
        )
        db.add(contrato)
        db.commit()
        db.refresh(contrato)

        preco_custom = LabContratoPrecoCustomizado(
            contrato_id=contrato.id,
            sigtap_id=proc_contrato.id,
            codigo_sigtap=proc_contrato.codigo,
            valor_customizado=13.00,
            vigencia_inicio=date(2026, 1, 1),
            ativo=True,
        )
        db.add(preco_custom)
        db.commit()

        # Executa recálculo da competência 2026-11
        res = recalcular_precos_competencia(db, lab.id, "2026-11")
        assert res["ok"] is True
        assert res["itens_analisados"] == 2
        assert res["itens_atualizados"] == 2
        # 2 * 13.00 (contrato) + 1 * 8.12 (SIGTAP 2026-11, NÃO 20.00 de 2026-12!) = 34.12
        assert res["valor_total_novo"] == 34.12

        db.refresh(it1)
        db.refresh(it2)
        assert it1.valor_unitario_aplicado == 13.00
        assert it1.origem_preco == "contrato_custom"
        assert it2.valor_unitario_aplicado == 8.12
        assert it2.origem_preco == "sigtap_padrao"

        # Relatório de 2026-11 também deve exibir valor SIGTAP de 2026-11 (2*7.86 + 8.12 = 23.84)
        rel = obter_relatorio_prestador(db, lab.id, "2026-11", eh_perfil_laboratorio=False, visao="concluidos")
        assert rel.valor_total_contrato == 34.12
        assert rel.valor_total_sigtap == 23.84
