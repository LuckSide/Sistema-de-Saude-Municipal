"""Congelamento do faturamento lab na aprovação e corte de remessa do BPA."""

from datetime import date, datetime

import pytest
from fastapi import HTTPException
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.datas import hoje_local
from app.models.cadastros_saude import Medico, UnidadeSaude
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    ItemSolic,
    LabResultadoArquivo,
    Laboratorio,
    SolicitacaoMestre,
)
from app.models.producao_ambulatorial import BpaRemessaExportada, ProducaoAmbulatorial
from app.models.tfd import Paciente
from app.schemas.lab_fase6 import LabAprovarFaturamentoIn
from app.services.bpa_export_service import (
    gerar_bpa_completo_municipio,
    registrar_remessa_bpa,
)
from app.services.lab_faturamento_service import (
    aprovar_faturamento_secretaria,
    obter_relatorio_prestador,
)


def _engine():
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    return engine


def _pedido_concluido(db, lab, pac, proc, codigo, agendada, concluida_em, qtd, valor):
    pedido = SolicitacaoMestre(
        codigo_solicitacao=codigo,
        paciente_id=pac.id,
        laboratorio_id=lab.id,
        data_agendada=agendada,
        status="realizado",
        resultado_em=concluida_em,
    )
    db.add(pedido)
    db.commit()
    db.refresh(pedido)
    arquivo = LabResultadoArquivo(
        solicitacao_id=pedido.id,
        paciente_id=pac.id,
        laboratorio_id=lab.id,
        nome_arquivo_original=f"{codigo}.pdf",
        nome_arquivo_sistema=f"{codigo}.pdf",
        sha256_hash=(codigo + "x" * 64)[:64].ljust(64, "0"),
        enviado_em=concluida_em,
    )
    db.add(arquivo)
    db.commit()
    db.refresh(arquivo)
    pedido.laudo_arquivo_id = arquivo.id
    db.add(pedido)
    db.add(
        ItemSolic(
            solicitacao_id=pedido.id,
            sigtap_id=proc.id,
            quantidade=qtd,
            valor_unitario_aplicado=valor,
            origem_preco="sigtap_padrao",
        )
    )
    db.commit()
    db.refresh(pedido)
    return pedido


def test_aprovacao_congela_e_excedente_vai_para_proxima_competencia():
    engine = _engine()
    with Session(engine) as db:
        lab = Laboratorio(nome="Laboratório Congelamento", ativo=True)
        pac = Paciente(nome="MARIA CONGELA", cpf="11122233344", eh_teste=False)
        proc = SigtapProcedimento(
            codigo="0202010473",
            descricao="HEMOGRAFIA",
            instrumento="BPA-C",
            valor_sa=4.11,
            competencia="2026-10",
        )
        db.add_all([lab, pac, proc])
        db.commit()
        db.refresh(lab)
        db.refresh(pac)
        db.refresh(proc)

        p1 = _pedido_concluido(
            db, lab, pac, proc, "OUT-1", date(2026, 10, 10),
            datetime(2026, 10, 10, 12, 0), qtd=2, valor=10.0,
        )

        dados = LabAprovarFaturamentoIn(
            laboratorio_id=lab.id,
            competencia="2026-10",
            liberar_visualizacao_lab=True,
            parecer="Aprovado",
        )
        fech = aprovar_faturamento_secretaria(db, lab.id, "2026-10", dados, "Secretaria")
        assert fech.congelado_em is not None
        assert fech.valor_total_aprovado == 20.0
        assert fech.qtd_exames == 2

        # Laudo concluído DEPOIS da liberação, ainda com data em outubro.
        p2 = _pedido_concluido(
            db, lab, pac, proc, "OUT-2", date(2026, 10, 20),
            datetime(2026, 10, 21, 12, 0), qtd=3, valor=10.0,
        )

        # Outubro NÃO muda: nem detalhe, nem totals, nem o espelho do lab.
        rel_out = obter_relatorio_prestador(db, lab.id, "2026-10", visao="concluidos")
        assert rel_out.congelado_em is not None
        assert rel_out.total_solicitacoes == 1
        assert rel_out.valor_total_contrato == 20.0
        assert rel_out.valor_aprovado == 20.0
        assert rel_out.qtd_solicitacoes_pos_congelamento == 1
        assert rel_out.qtd_exames_pos_congelamento == 3
        assert rel_out.valor_pos_congelamento == 30.0

        # Reaprovar (ex.: religar a visualização) NÃO recaptura o snapshot.
        aprovar_faturamento_secretaria(db, lab.id, "2026-10", dados, "Secretaria")
        rel_out2 = obter_relatorio_prestador(db, lab.id, "2026-10", visao="concluidos")
        assert rel_out2.valor_total_contrato == 20.0
        assert rel_out2.total_solicitacoes == 1

        # O excedente entra automaticamente em novembro (não se perde).
        rel_nov = obter_relatorio_prestador(db, lab.id, "2026-11", visao="concluidos")
        assert rel_nov.total_solicitacoes == 1
        assert rel_nov.valor_total_contrato == 30.0
        assert rel_nov.qtd_exames_total == 3

        # Pedidos continuam existindo no sistema.
        assert db.get(SolicitacaoMestre, p1.id) is not None
        assert db.get(SolicitacaoMestre, p2.id) is not None


def test_schema_aprovacao_aceita_nomes_da_tela():
    dados = LabAprovarFaturamentoIn(
        **{
            "laboratorio_id": 4,
            "competencia": "2026-10",
            "liberado_visualizacao_lab": False,
            "parecer_secretaria": "Conferido",
        }
    )
    assert dados.liberar_visualizacao_lab is False
    assert dados.parecer == "Conferido"


def test_bpa_registra_corte_e_nao_repete_itens():
    engine = _engine()
    with Session(engine) as db:
        proc = SigtapProcedimento(
            codigo="0202010120",
            descricao="HEMOGRAMA COMPLETO",
            instrumento="BPA-C",
            valor_sa=4.11,
        )
        unidade = UnidadeSaude(nome="UBS CENTRAL", cnes="2146479", ativo=True)
        medico = Medico(
            nome="DRA. CORTE",
            cns="700508575563459",
            cbo_codigo="225125",
            ativo=True,
        )
        paciente = Paciente(
            nome="JOSE DA SILVA", cpf="12345678901", nascimento=date(1980, 1, 1), eh_teste=False
        )
        db.add_all([proc, unidade, medico, paciente])
        db.commit()
        db.refresh(unidade)
        db.refresh(medico)

        def _producao(data, qtd, competencia="202610"):
            p = ProducaoAmbulatorial(
                unidade_saude_id=unidade.id,
                medico_id=medico.id,
                procedimento_id=proc.id,
                procedimento_codigo="0202010120",
                procedimento_nome="HEMOGRAMA COMPLETO",
                cbo_codigo="225125",
                competencia=competencia,
                data_atendimento=data,
                instrumento_registro="BPA-C",
                quantidade=qtd,
                valor_unitario=4.11,
                valor_total=round(4.11 * qtd, 2),
                status="VALIDADO",
            )
            db.add(p)
            db.commit()
            db.refresh(p)
            return p

        _producao(date(2026, 10, 10), 2)
        # Fora do mês pela própria data (mesmo com competencia=202610): não entra.
        _producao(date(2026, 11, 5), 7)

        dados1 = gerar_bpa_completo_municipio(db, "2026-10")
        assert dados1["total_ambulatorial"] == 2
        assert dados1["corte_data"] is not None
        assert dados1["total_itens_remessa"] == 1

        remessa = registrar_remessa_bpa(db, dados1)
        assert remessa.competencia == "202610"
        assert remessa.corte_data is not None
        assert remessa.sha256_conteudo
        assert db.exec(select(BpaRemessaExportada)).all()

        # Lançamento posterior ao corte entra somente na próxima remessa.
        _producao(date(2026, 10, 20), 3)
        dados2 = gerar_bpa_completo_municipio(db, "2026-10")
        assert dados2["total_ambulatorial"] == 3
        assert dados2["itens_bpa_c"][0]["quantidade"] == 3
        assert dados2["total_itens_ja_exportados"] == 1

        registrar_remessa_bpa(db, dados2)
        dados3 = gerar_bpa_completo_municipio(db, "2026-10")
        assert dados3["total_ambulatorial"] == 0
        assert dados3["total_linhas"] == 1  # só o header 01


def test_liberacao_imediata_permite_ver_competencia_do_mes_corrente():
    """Homologar a produção do mês e marcar liberação imediata deve abrir o
    relatório no Portal do Prestador mesmo antes do encerramento do mês."""
    engine = _engine()
    with Session(engine) as db:
        lab = Laboratorio(nome="Laboratório Portal", ativo=True)
        db.add(lab)
        db.commit()
        db.refresh(lab)
        comp_atual = hoje_local().strftime("%Y-%m")

        # Sem liberação, o mês vigente segue bloqueado para o perfil do lab.
        with pytest.raises(HTTPException) as exc:
            obter_relatorio_prestador(
                db, lab.id, comp_atual, eh_perfil_laboratorio=True, visao="concluidos"
            )
        assert exc.value.status_code == 403
        assert "em aberto" in exc.value.detail

        dados = LabAprovarFaturamentoIn(
            laboratorio_id=lab.id,
            competencia=comp_atual,
            liberar_visualizacao_lab=True,
            parecer="Produção do mês homologada e liberada.",
        )
        fech = aprovar_faturamento_secretaria(db, lab.id, comp_atual, dados, "Secretaria")
        assert fech.liberado_visualizacao_lab is True

        # Com a liberação explícita, o lab visualiza o mês corrente.
        rel = obter_relatorio_prestador(
            db, lab.id, comp_atual, eh_perfil_laboratorio=True, visao="concluidos"
        )
        assert rel.liberado_visualizacao_lab is True
        assert rel.competencia == comp_atual

        # Se a Secretaria retirar a liberação, volta a bloquear.
        dados_sem = LabAprovarFaturamentoIn(
            laboratorio_id=lab.id,
            competencia=comp_atual,
            liberar_visualizacao_lab=False,
            parecer="",
        )
        aprovar_faturamento_secretaria(db, lab.id, comp_atual, dados_sem, "Secretaria")
        with pytest.raises(HTTPException) as exc2:
            obter_relatorio_prestador(
                db, lab.id, comp_atual, eh_perfil_laboratorio=True, visao="concluidos"
            )
        assert exc2.value.status_code == 403

        # Competência passada continua bloqueada sem liberação.
        with pytest.raises(HTTPException) as exc3:
            obter_relatorio_prestador(
                db, lab.id, "2026-11", eh_perfil_laboratorio=True, visao="concluidos"
            )
        assert "em auditoria" in exc3.value.detail
