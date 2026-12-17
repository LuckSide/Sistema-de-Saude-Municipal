"""Verba anual do contrato, divisão mensal automática e alertas de limite."""

from datetime import date

from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import ItemSolic, LabContrato, Laboratorio, SolicitacaoMestre
from app.models.tfd import Paciente
from app.schemas.lab_fase6 import LabContratoIn, LabContratoUpdateIn
from app.services.lab_contratos_service import (
    atualizar_contrato,
    calcular_metricas_contrato,
    criar_contrato,
)

engine_test = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)


def _criar_base(db: Session, sufixo: str = "1") -> tuple[Laboratorio, SigtapProcedimento, Paciente]:
    lab = Laboratorio(nome=f"Laboratório Verba Anual {sufixo}", ativo=True)
    proc = SigtapProcedimento(
        codigo=f"020201018{sufixo}",
        descricao=f"HEMOGRAMA COMPLETO {sufixo}",
        valor_sa=100.0,
        competencia="2026-11",
    )
    pac = Paciente(nome=f"Paciente Verba {sufixo}", cpf=f"1234567890{sufixo}")
    db.add(lab)
    db.add(proc)
    db.add(pac)
    db.commit()
    db.refresh(lab)
    db.refresh(proc)
    db.refresh(pac)
    return lab, proc, pac


def _lancar(db: Session, lab_id: int, pac_id: int, proc_id: int, valor: float) -> None:
    hoje = date.today()
    mestre = SolicitacaoMestre(
        codigo_solicitacao=f"SL-{valor:.0f}",
        paciente_id=pac_id,
        laboratorio_id=lab_id,
        data_agendada=hoje,
        status="agendado",
    )
    db.add(mestre)
    db.commit()
    db.refresh(mestre)
    qtd = max(1, int(round(valor / 100.0)))
    db.add(
        ItemSolic(
            solicitacao_id=mestre.id,
            sigtap_id=proc_id,
            quantidade=qtd,
            valor_unitario_aplicado=100.0,
        )
    )
    db.commit()


def test_verba_anual_divide_em_12_e_alerta_limite_mensal():
    SQLModel.metadata.create_all(engine_test)
    with Session(engine_test) as db:
        lab, proc, pac = _criar_base(db, "1")

        contrato = criar_contrato(
            db,
            LabContratoIn(
                laboratorio_id=lab.id,
                numero_contrato="CONT-ANUAL/2026",
                data_inicio=date(2026, 1, 1),
                data_fim=date(2026, 12, 31),
                valor_total_contrato=120000.0,
                valor_mensal_teto=0.0,
                base_limite_mensal="anual",
            ),
        )
        assert contrato.valor_mensal_teto == 10000.0
        assert contrato.base_limite_mensal == "anual"

        # 90% do limite mensal: alerta sem bloqueio.
        _lancar(db, lab.id, pac.id, proc.id, 9000.0)
        metricas = calcular_metricas_contrato(db, db.get(LabContrato, contrato.id))
        assert metricas.valor_gasto_mes_atual == 9000.0
        assert metricas.valor_gasto_ano_atual == 9000.0
        assert metricas.limite_mensal_alerta is True
        assert metricas.limite_mensal_atingido is False
        assert metricas.saldo_mes_atual == 1000.0

        # Ultrapassa o limite mensal: sinaliza atingido.
        _lancar(db, lab.id, pac.id, proc.id, 1500.0)
        metricas = calcular_metricas_contrato(db, db.get(LabContrato, contrato.id))
        assert metricas.valor_gasto_mes_atual == 10500.0
        assert metricas.limite_mensal_atingido is True
        assert metricas.limite_mensal_alerta is False
        assert metricas.saldo_mes_atual == 0.0
        assert metricas.saldo_ano_atual == 109500.0
        assert metricas.percentual_consumido_ano == 8.8


def test_verba_mensal_informada_por_laboratorio():
    SQLModel.metadata.create_all(engine_test)
    with Session(engine_test) as db:
        lab, _proc, _pac = _criar_base(db, "2")

        contrato = criar_contrato(
            db,
            LabContratoIn(
                laboratorio_id=lab.id,
                numero_contrato="CONT-MENSAL/2026",
                data_inicio=date(2026, 1, 1),
                data_fim=date(2026, 12, 31),
                valor_total_contrato=36000.0,
                valor_mensal_teto=2500.0,
                base_limite_mensal="mensal",
            ),
        )
        assert contrato.valor_mensal_teto == 2500.0
        assert contrato.base_limite_mensal == "mensal"

        # Alterar apenas a base para anual recalcula o teto (36000 / 12).
        atualizado = atualizar_contrato(
            db,
            contrato.id,
            LabContratoUpdateIn(base_limite_mensal="anual"),
        )
        assert atualizado.valor_mensal_teto == 3000.0
        assert atualizado.base_limite_mensal == "anual"

        # Voltar para mensal usa o valor informado.
        atualizado = atualizar_contrato(
            db,
            contrato.id,
            LabContratoUpdateIn(base_limite_mensal="mensal", valor_mensal_teto=2750.0),
        )
        assert atualizado.valor_mensal_teto == 2750.0
        assert atualizado.base_limite_mensal == "mensal"
