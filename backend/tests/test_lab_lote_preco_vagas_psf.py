"""Liberação/agendamento de exames de sangue: preço, vagas, SL e PSF/ACS.

Cobre as invariantes do fluxo de fila em lote:

1. precedência de preço (contrato > combinado local > SIGTAP), com Decimal
   HALF_UP e o mesmo centavo entre prévia, ``ItemSolic`` e ``LabLoteItem``;
2. abatimento do teto mensal isolado da fila exatamente igual ao gravado;
3. bloqueio de fim de semana, feriado, dia sem expediente e data passada;
4. cota diária da fila (``ocupadas < liberadas``) e impossibilidade de alocar
   o mesmo pedido duas vezes;
5. preservação do código único ``SL-XXXXXX``, da unidade PSF e do ACS.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.datas import hoje_local
from app.models.cadastros_saude import UnidadeSaude
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    FilaPsf,
    ItemSolic,
    LabContrato,
    LabContratoPrecoCustomizado,
    LabFeriadoBloqueio,
    LabLoteItem,
    LabLoteLiberacao,
    LabOrcamentoFila,
    Laboratorio,
    LabVagaFila,
    SolicitacaoMestre,
)
from app.models.tfd import Paciente, TipoFila
from app.schemas.lab_fase6 import (
    LabLoteConsolidarIn,
    LabLotePreviaIn,
    LabOrcamentoFilaIn,
)
from app.services.lab_contratos_service import resolver_preco_procedimento
from app.services.lab_lote_service import (
    calcular_previa_lote,
    consolidar_lote_atomico,
)
from app.services.lab_orcamento_fila_service import (
    consumo_orcamento_fila,
    definir_orcamento_fila,
)


def _db() -> Session:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _dia_util(partida: date | None = None, adiante: int = 1) -> date:
    dia = (partida or hoje_local()) + timedelta(days=adiante)
    while dia.weekday() >= 5:
        dia += timedelta(days=1)
    return dia


def _tipo_fila(db: Session, nome: str = "ROTINA SANGUE", codigo: str = "ROT") -> TipoFila:
    tipo = TipoFila(
        nome=nome,
        codigo=codigo,
        tipo_fila="EXAME_LABORATORIO",
        ativo=True,
    )
    db.add(tipo)
    db.commit()
    db.refresh(tipo)
    return tipo


def _lab(db: Session, nome: str, *, dias: str = "0,1,2,3,4") -> Laboratorio:
    lab = Laboratorio(
        nome=nome,
        ativo=True,
        dias_funcionamento_semana=dias,
        responsavel_tecnico="Dra. Responsável",
        horario_funcionamento="07:00 às 16:00",
        cnpj="11.222.333/0001-44",
        cnes="2146479",
        telefone="(35) 3555-0000",
        endereco="Rua Central, 10",
    )
    db.add(lab)
    db.commit()
    db.refresh(lab)
    return lab


def _proc(db: Session, codigo: str, valor_sa: float, *, combinado: float = 0.0) -> SigtapProcedimento:
    proc = SigtapProcedimento(
        codigo=codigo,
        descricao=f"EXAME {codigo}",
        instrumento="BPA-C",
        valor_sa=valor_sa,
        valor_combinado=combinado,
    )
    db.add(proc)
    db.commit()
    db.refresh(proc)
    return proc


def _paciente(
    db: Session,
    nome: str,
    *,
    unidade: UnidadeSaude | None = None,
    acs: str = "",
) -> Paciente:
    pac = Paciente(
        nome=nome,
        cpf="111.111.111-11",
        cns="700000000000001",
        codigo_prontuario="PR-00001",
        unidade_saude_id=unidade.id if unidade else None,
        unidade_nome=unidade.nome if unidade else "",
        acs_nome=acs,
    )
    db.add(pac)
    db.commit()
    db.refresh(pac)
    return pac


def _fila(
    db: Session,
    *,
    tipo: TipoFila,
    paciente: Paciente,
    proc: SigtapProcedimento,
    codigo: str,
    unidade: UnidadeSaude | None = None,
    dia: date | None = None,
) -> FilaPsf:
    fila = FilaPsf(
        codigo_solicitacao=codigo,
        paciente_id=paciente.id,
        unidade_psf=unidade.nome if unidade else "",
        unidade_saude_id=unidade.id if unidade else None,
        data_solicitacao=(dia or hoje_local()) - timedelta(days=2),
        status="na_fila",
        prioridade="rotina",
        fila_id=tipo.id,
        tipo_fila=tipo.nome,
        sigtap_ids_json=json.dumps([proc.id]),
    )
    db.add(fila)
    db.commit()
    db.refresh(fila)
    return fila


def _cota(db: Session, *, lab: Laboratorio, tipo: TipoFila, dia: date, vagas: int = 5, ocupadas: int = 0) -> LabVagaFila:
    cota = LabVagaFila(
        laboratorio_id=lab.id,
        tipo_fila_id=tipo.id,
        tipo_fila_nome=tipo.nome,
        data=dia,
        vagas_totais=vagas,
        vagas_ocupadas=ocupadas,
    )
    db.add(cota)
    db.commit()
    db.refresh(cota)
    return cota


def _contrato(db: Session, lab: Laboratorio, *, inicio: date, fim: date) -> LabContrato:
    contrato = LabContrato(
        laboratorio_id=lab.id,
        numero_contrato="CONT-TESTE",
        data_inicio=inicio,
        data_fim=fim,
        valor_total_contrato=10000.0,
        valor_mensal_teto=5000.0,
        status="ativo",
    )
    db.add(contrato)
    db.commit()
    db.refresh(contrato)
    return contrato


def _previa(db: Session, *, tipo: TipoFila, lab: Laboratorio, dia: date, competencia: str, limite: float = 50.0):
    return calcular_previa_lote(
        db,
        LabLotePreviaIn(
            competencia=competencia,
            fila_id=tipo.id,
            laboratorio_ids=[lab.id],
            valor_limite=limite,
            datas_agendamento=[dia],
        ),
    )


def _consolidar(
    db: Session,
    *,
    tipo: TipoFila,
    lab: Laboratorio,
    dia: date,
    competencia: str,
    alocacoes=None,
    valor: float = 50.0,
):
    return consolidar_lote_atomico(
        db,
        LabLoteConsolidarIn(
            competencia=competencia,
            fila_id=tipo.id,
            laboratorio_ids=[lab.id],
            valor_solicitado=valor,
            datas_agendamento=[dia],
            alocacoes_confirmadas=alocacoes,
        ),
        usuario_nome="Secretaria",
    )


# ==============================================================================
# 1. Preço: precedência e Decimal HALF_UP
# ==============================================================================

def test_preco_contrato_tem_precedencia_e_arredonda_half_up():
    db = _db()
    try:
        dia = _dia_util()
        lab = _lab(db, "Lab Preço")
        proc = _proc(db, "0202010473", 4.11, combinado=3.33)
        contrato = _contrato(db, lab, inicio=dia - timedelta(days=30), fim=dia + timedelta(days=30))
        # 9.995 deve arredondar para 10.00 (HALF_UP), não 9.99.
        db.add(
            LabContratoPrecoCustomizado(
                contrato_id=contrato.id,
                sigtap_id=proc.id,
                codigo_sigtap=proc.codigo,
                valor_customizado=9.995,
                vigencia_inicio=dia - timedelta(days=10),
                ativo=True,
            )
        )
        db.commit()

        valor, origem, contrato_id = resolver_preco_procedimento(db, lab.id, proc.id, dia)
        assert valor == 10.0
        assert origem == "contrato_custom"
        assert contrato_id == contrato.id
    finally:
        db.close()


def test_preco_combinado_local_antes_do_sigtap():
    db = _db()
    try:
        dia = _dia_util()
        lab = _lab(db, "Lab Combinado")
        proc = _proc(db, "0202010295", 4.11, combinado=3.335)

        valor, origem, contrato_id = resolver_preco_procedimento(db, lab.id, proc.id, dia)
        assert valor == 3.34  # HALF_UP
        assert origem == "combinado_local"
        assert contrato_id is None
    finally:
        db.close()


def test_preco_sigtap_arredonda_half_up_sem_contrato():
    db = _db()
    try:
        dia = _dia_util()
        lab = _lab(db, "Lab SIGTAP")
        proc = _proc(db, "0202010473", 4.105)

        valor, origem, contrato_id = resolver_preco_procedimento(db, lab.id, proc.id, dia)
        assert valor == 4.11
        assert origem == "sigtap_padrao"
        assert contrato_id is None
    finally:
        db.close()


# ==============================================================================
# 2. Prévia == gravação == consumo do teto isolado da fila
# ==============================================================================

def test_previa_igual_gravacao_e_abatimento_exato_no_teto_da_fila():
    db = _db()
    try:
        dia = _dia_util()
        competencia = dia.strftime("%Y-%m")
        tipo = _tipo_fila(db)
        lab = _lab(db, "Lab Central")
        unidade = UnidadeSaude(nome="PSF Centro", cnes="2146479", ativo=True)
        db.add(unidade)
        db.commit()
        db.refresh(unidade)
        proc = _proc(db, "0202010473", 4.11)
        paciente = _paciente(db, "Maria Silva", unidade=unidade, acs="Joana ACS")
        fila = _fila(db, tipo=tipo, paciente=paciente, proc=proc, codigo="SL-000123", unidade=unidade, dia=dia)
        _cota(db, lab=lab, tipo=tipo, dia=dia, vagas=5)

        contrato = _contrato(db, lab, inicio=dia - timedelta(days=30), fim=dia + timedelta(days=30))
        db.add(
            LabContratoPrecoCustomizado(
                contrato_id=contrato.id,
                sigtap_id=proc.id,
                codigo_sigtap=proc.codigo,
                valor_customizado=8.50,
                vigencia_inicio=dia - timedelta(days=10),
                ativo=True,
            )
        )
        db.commit()
        definir_orcamento_fila(
            db,
            LabOrcamentoFilaIn(
                competencia=competencia,
                tipo_fila_id=tipo.id,
                teto_mensal=Decimal("100.00"),
            ),
            "Secretaria",
        )

        previa = _previa(db, tipo=tipo, lab=lab, dia=dia, competencia=competencia)
        assert previa.bloqueado is False
        assert previa.total_pacientes_contemplados == 1
        item_previa = previa.pacientes[0]
        assert item_previa.valor_total == pytest.approx(8.50)
        assert item_previa.unidade_psf == "PSF Centro"
        assert item_previa.acs_nome == "Joana ACS"
        assert item_previa.procedimentos[0].origem_preco == "contrato_custom"
        assert item_previa.procedimentos[0].contrato_id == contrato.id

        lote = _consolidar(
            db,
            tipo=tipo,
            lab=lab,
            dia=dia,
            competencia=competencia,
            alocacoes=[
                {
                    "fila_id": fila.id,
                    "laboratorio_id": lab.id,
                    "data_agendada": dia.isoformat(),
                }
            ],
        )

        mestre = db.exec(select(SolicitacaoMestre)).one()
        item = db.exec(select(ItemSolic).where(ItemSolic.solicitacao_id == mestre.id)).one()
        lote_item = db.exec(select(LabLoteItem).where(LabLoteItem.lote_id == lote.id)).one()

        # Prévia, item gravado, item do lote e lote: mesmo centavo.
        assert float(item.valor_unitario_aplicado) == pytest.approx(8.50)
        assert item.origem_preco == "contrato_custom"
        assert item.contrato_id == contrato.id
        assert float(lote_item.valor_consumido) == pytest.approx(8.50)
        assert float(lote.valor_consumido) == pytest.approx(8.50)

        # Teto isolado da fila abatido exatamente pelo valor gravado.
        assert consumo_orcamento_fila(db, competencia, tipo.id) == Decimal("8.50")
        config = db.exec(
            select(LabOrcamentoFila).where(
                LabOrcamentoFila.competencia == competencia,
                LabOrcamentoFila.tipo_fila_id == tipo.id,
            )
        ).one()
        assert config.valor_consumido == Decimal("8.50")

        # SL-XXXXXX e PSF/ACS preservados na marcação.
        assert mestre.codigo_solicitacao == "SL-000123"
        assert mestre.unidade_psf == "PSF Centro"
        assert mestre.unidade_saude_id == unidade.id
        assert mestre.acs_nome == "Joana ACS"
        # Snapshot do laboratório preservado no pedido.
        assert mestre.laboratorio_nome_snapshot == lab.nome
        assert mestre.laboratorio_cnes_snapshot == lab.cnes
        assert mestre.laboratorio_endereco_snapshot == lab.endereco

        db.refresh(fila)
        assert fila.status == "agendado"
        assert fila.codigo_solicitacao == "SL-000123"
    finally:
        db.close()


def test_codigo_sl_herdado_da_solicitacao_mestre_quando_fila_nao_tem_codigo():
    db = _db()
    try:
        dia = _dia_util()
        competencia = dia.strftime("%Y-%m")
        tipo = _tipo_fila(db)
        lab = _lab(db, "Lab Herança")
        proc = _proc(db, "0202010473", 4.11)
        unidade = UnidadeSaude(nome="PSF Bela Vista", cnes="2146479", ativo=True)
        db.add(unidade)
        db.commit()
        db.refresh(unidade)
        paciente = _paciente(db, "João Sem Código", unidade=unidade, acs="Carlos ACS")
        fila = _fila(db, tipo=tipo, paciente=paciente, proc=proc, codigo="", dia=dia)
        _cota(db, lab=lab, tipo=tipo, dia=dia, vagas=2)
        definir_orcamento_fila(
            db,
            LabOrcamentoFilaIn(
                competencia=competencia,
                tipo_fila_id=tipo.id,
                teto_mensal=Decimal("100.00"),
            ),
            "Secretaria",
        )
        # Solicitação anterior (cancelada) já carrega o identificador oficial.
        db.add(
            SolicitacaoMestre(
                codigo_solicitacao="SL-777777",
                paciente_id=paciente.id,
                data_agendada=dia - timedelta(days=1),
                laboratorio_id=lab.id,
                status="cancelado",
                origem_fila_id=fila.id,
            )
        )
        db.commit()

        _consolidar(
            db,
            tipo=tipo,
            lab=lab,
            dia=dia,
            competencia=competencia,
            alocacoes=[
                {
                    "fila_id": fila.id,
                    "laboratorio_id": lab.id,
                    "data_agendada": dia.isoformat(),
                }
            ],
        )

        mestre = db.exec(
            select(SolicitacaoMestre).where(
                SolicitacaoMestre.origem_fila_id == fila.id,
                SolicitacaoMestre.status == "agendado",
            )
        ).one()
        db.refresh(fila)
        assert mestre.codigo_solicitacao == "SL-777777"
        assert fila.codigo_solicitacao == "SL-777777"
        # Sem unidade no pedido, herda a unidade/ACS vigentes do paciente.
        assert mestre.unidade_saude_id == unidade.id
        assert mestre.unidade_psf == "PSF Bela Vista"
        assert mestre.acs_nome == "Carlos ACS"
    finally:
        db.close()


# ==============================================================================
# 3. Bloqueio de datas na cota própria da fila
# ==============================================================================

def test_lenco_de_vagas_bloqueia_fim_de_semana_feriado_e_dia_sem_expediente():
    db = _db()
    try:
        hoje = hoje_local()
        tipo = _tipo_fila(db)
        proc = _proc(db, "0202010473", 4.11)
        paciente = _paciente(db, "Paciente Bloqueio")
        fila_bloqueio = _fila(db, tipo=tipo, paciente=paciente, proc=proc, codigo="SL-000001")

        # Sábado com cota forçada fora do endpoint continua inválido.
        sabado = hoje + timedelta(days=(5 - hoje.weekday()) % 7 or 7)
        assert sabado.weekday() == 5
        lab = _lab(db, "Lab Fim de Semana")
        _cota(db, lab=lab, tipo=tipo, dia=sabado, vagas=10)
        comp_sab = sabado.strftime("%Y-%m")
        definir_orcamento_fila(
            db,
            LabOrcamentoFilaIn(
                competencia=comp_sab,
                tipo_fila_id=tipo.id,
                teto_mensal=Decimal("100.00"),
            ),
            "Secretaria",
        )

        previa = _previa(db, tipo=tipo, lab=lab, dia=sabado, competencia=comp_sab)
        assert previa.total_pacientes_contemplados == 0
        assert any("Fim de semana" in motivo for motivo in previa.dias_ignorados_sem_vaga)

        with pytest.raises(HTTPException) as exc_sab:
            _consolidar(
                db,
                tipo=tipo,
                lab=lab,
                dia=sabado,
                competencia=comp_sab,
                alocacoes=[
                    {
                        "fila_id": fila_bloqueio.id,
                        "laboratorio_id": lab.id,
                        "data_agendada": sabado.isoformat(),
                    }
                ],
            )
        assert exc_sab.value.status_code in (400, 404)

        # Feriado bloqueante em dia útil.
        feriado = _dia_util(hoje, 2)
        lab2 = _lab(db, "Lab Feriado")
        _cota(db, lab=lab2, tipo=tipo, dia=feriado, vagas=10)
        db.add(
            LabFeriadoBloqueio(
                data=feriado,
                descricao="Feriado Municipal",
                bloquear_agendamento=True,
                laboratorio_id=None,
            )
        )
        db.commit()
        comp_fer = feriado.strftime("%Y-%m")
        definir_orcamento_fila(
            db,
            LabOrcamentoFilaIn(
                competencia=comp_fer,
                tipo_fila_id=tipo.id,
                teto_mensal=Decimal("100.00"),
            ),
            "Secretaria",
        )
        previa_fer = _previa(db, tipo=tipo, lab=lab2, dia=feriado, competencia=comp_fer)
        assert previa_fer.total_pacientes_contemplados == 0
        assert any("Feriado" in motivo for motivo in previa_fer.dias_ignorados_sem_vaga)

        # Laboratório que só atende segunda-feira não recebe alocação na terça.
        terca = _dia_util(hoje, 3)
        while terca.weekday() != 1:
            terca = _dia_util(terca, 1)
        lab3 = _lab(db, "Lab Só Segunda", dias="0")
        _cota(db, lab=lab3, tipo=tipo, dia=terca, vagas=10)
        comp_ter = terca.strftime("%Y-%m")
        definir_orcamento_fila(
            db,
            LabOrcamentoFilaIn(
                competencia=comp_ter,
                tipo_fila_id=tipo.id,
                teto_mensal=Decimal("100.00"),
            ),
            "Secretaria",
        )
        previa_ter = _previa(db, tipo=tipo, lab=lab3, dia=terca, competencia=comp_ter)
        assert previa_ter.total_pacientes_contemplados == 0
        assert any(
            "não funciona neste dia" in motivo
            for motivo in previa_ter.dias_ignorados_sem_vaga
        )
    finally:
        db.close()


# ==============================================================================
# 4. Cota diária e dupla alocação
# ==============================================================================

def test_cota_da_fila_e_dupla_alocacao_do_mesmo_pedido():
    db = _db()
    try:
        dia = _dia_util()
        competencia = dia.strftime("%Y-%m")
        tipo = _tipo_fila(db)
        lab = _lab(db, "Lab Cota")
        proc = _proc(db, "0202010473", 4.11)
        pac1 = _paciente(db, "Paciente Um")
        pac2 = _paciente(db, "Paciente Dois")
        f1 = _fila(db, tipo=tipo, paciente=pac1, proc=proc, codigo="SL-000011", dia=dia)
        f2 = _fila(db, tipo=tipo, paciente=pac2, proc=proc, codigo="SL-000012", dia=dia)
        _cota(db, lab=lab, tipo=tipo, dia=dia, vagas=1)
        definir_orcamento_fila(
            db,
            LabOrcamentoFilaIn(
                competencia=competencia,
                tipo_fila_id=tipo.id,
                teto_mensal=Decimal("100.00"),
            ),
            "Secretaria",
        )

        previa = _previa(db, tipo=tipo, lab=lab, dia=dia, competencia=competencia)
        assert previa.total_pacientes_contemplados == 1
        assert previa.tem_deficit_vagas is True

        escolhido = previa.pacientes[0]
        # Duplicar o mesmo pedido na alocação é recusado.
        with pytest.raises(HTTPException) as exc_dup:
            _consolidar(
                db,
                tipo=tipo,
                lab=lab,
                dia=dia,
                competencia=competencia,
                alocacoes=[
                    {
                        "fila_id": escolhido.fila_id,
                        "laboratorio_id": lab.id,
                        "data_agendada": dia.isoformat(),
                    },
                    {
                        "fila_id": escolhido.fila_id,
                        "laboratorio_id": lab.id,
                        "data_agendada": dia.isoformat(),
                    },
                ],
            )
        assert exc_dup.value.status_code == 400

        # Cota ocupada por outro fluxo: a consolidação não estoura.
        cota = db.exec(
            select(LabVagaFila).where(
                LabVagaFila.laboratorio_id == lab.id,
                LabVagaFila.data == dia,
                LabVagaFila.tipo_fila_id == tipo.id,
            )
        ).one()
        cota.vagas_ocupadas = 1
        db.add(cota)
        db.commit()

        with pytest.raises(HTTPException) as exc_cota:
            _consolidar(
                db,
                tipo=tipo,
                lab=lab,
                dia=dia,
                competencia=competencia,
                alocacoes=[
                    {
                        "fila_id": f1.id,
                        "laboratorio_id": lab.id,
                        "data_agendada": dia.isoformat(),
                    }
                ],
            )
        assert exc_cota.value.status_code == 400
        assert db.exec(select(LabLoteLiberacao)).first() is None

        # Reabre a cota e consolida o primeiro; repetir o mesmo pedido falha.
        cota.vagas_ocupadas = 0
        db.add(cota)
        db.commit()
        _consolidar(
            db,
            tipo=tipo,
            lab=lab,
            dia=dia,
            competencia=competencia,
            alocacoes=[
                {
                    "fila_id": f1.id,
                    "laboratorio_id": lab.id,
                    "data_agendada": dia.isoformat(),
                }
            ],
        )
        with pytest.raises(HTTPException) as exc_repetido:
            _consolidar(
                db,
                tipo=tipo,
                lab=lab,
                dia=dia,
                competencia=competencia,
                alocacoes=[
                    {
                        "fila_id": f1.id,
                        "laboratorio_id": lab.id,
                        "data_agendada": dia.isoformat(),
                    }
                ],
            )
        assert exc_repetido.value.status_code == 400
        assert "agendado" in str(exc_repetido.value.detail).lower()
        db.refresh(f2)
        assert f2.status == "na_fila"
    finally:
        db.close()


# ==============================================================================
# 5. Data passada
# ==============================================================================

def test_data_passada_nao_entra_na_previa_nem_na_consolidacao():
    db = _db()
    try:
        passado = hoje_local() - timedelta(days=3)
        tipo = _tipo_fila(db)
        lab = _lab(db, "Lab Passado")
        proc = _proc(db, "0202010473", 4.11)
        paciente = _paciente(db, "Paciente Passado")
        fila = _fila(db, tipo=tipo, paciente=paciente, proc=proc, codigo="SL-000099")
        _cota(db, lab=lab, tipo=tipo, dia=passado, vagas=10)
        definir_orcamento_fila(
            db,
            LabOrcamentoFilaIn(
                competencia=passado.strftime("%Y-%m"),
                tipo_fila_id=tipo.id,
                teto_mensal=Decimal("100.00"),
            ),
            "Secretaria",
        )

        with pytest.raises(HTTPException) as exc_previa:
            _previa(db, tipo=tipo, lab=lab, dia=passado, competencia=passado.strftime("%Y-%m"))
        assert exc_previa.value.status_code == 400

        with pytest.raises(HTTPException) as exc_cons:
            _consolidar(
                db,
                tipo=tipo,
                lab=lab,
                dia=passado,
                competencia=passado.strftime("%Y-%m"),
                alocacoes=[
                    {
                        "fila_id": fila.id,
                        "laboratorio_id": lab.id,
                        "data_agendada": passado.isoformat(),
                    }
                ],
            )
        assert exc_cons.value.status_code == 400
    finally:
        db.close()
