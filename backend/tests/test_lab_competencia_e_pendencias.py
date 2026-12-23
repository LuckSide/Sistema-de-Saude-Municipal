"""Competência de faturamento por conclusão e filtros de pendências do laboratório."""

from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.datas import hoje_local
from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    ItemSolic,
    LabResultadoArquivo,
    Laboratorio,
    SolicitacaoMestre,
)
from app.models.tfd import Paciente
from app.models.user import User
from app.services.lab_faturamento_service import (
    apurar_faturamento_competencia,
    obter_relatorio_prestador,
)


def _engine():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    return engine


def test_pedido_pendente_de_mes_anterior_entra_na_nova_competencia_ao_concluir():
    engine = _engine()
    with Session(engine) as db:
        lab = Laboratorio(nome="Laboratório Competência", ativo=True)
        pac = Paciente(nome="MARIA COMPETÊNCIA", cpf="11122233344", eh_teste=False)
        proc = SigtapProcedimento(
            codigo="0202010473",
            descricao="HEMOGRAFIA",
            valor_sa=4.11,
            valor_sp=0.0,
            competencia="2026-11",
        )
        db.add_all([lab, pac, proc])
        db.commit()
        db.refresh(lab)
        db.refresh(pac)
        db.refresh(proc)

        # Pedido agendado em novembro e ainda pendente.
        pendente_nov = SolicitacaoMestre(
            codigo_solicitacao="NOV-PENDENTE",
            paciente_id=pac.id,
            laboratorio_id=lab.id,
            data_agendada=date(2026, 11, 20),
            status="agendado",
        )
        # Pedido agendado em dezembro, também pendente.
        pendente_dez = SolicitacaoMestre(
            codigo_solicitacao="DEZ-PENDENTE",
            paciente_id=pac.id,
            laboratorio_id=lab.id,
            data_agendada=date(2026, 12, 15),
            status="agendado",
        )
        db.add_all([pendente_nov, pendente_dez])
        db.commit()
        db.refresh(pendente_nov)
        db.refresh(pendente_dez)
        db.add_all(
            [
                ItemSolic(
                    solicitacao_id=pendente_nov.id,
                    sigtap_id=proc.id,
                    quantidade=2,
                    valor_unitario_aplicado=10.0,
                    origem_preco="sigtap_padrao",
                ),
                ItemSolic(
                    solicitacao_id=pendente_dez.id,
                    sigtap_id=proc.id,
                    quantidade=1,
                    valor_unitario_aplicado=5.0,
                    origem_preco="sigtap_padrao",
                ),
            ]
        )
        db.commit()

        # Pendente não entra no oficial de nenhuma competência e continua no
        # sistema. A projeção de novembro mostra o potencial agendado.
        assert apurar_faturamento_competencia(db, lab.id, "2026-11").qtd_solicitacoes == 0
        assert apurar_faturamento_competencia(db, lab.id, "2026-12").qtd_solicitacoes == 0
        rel_nov_proj = obter_relatorio_prestador(db, lab.id, "2026-11", visao="projetado")
        assert rel_nov_proj.qtd_exames_projetados == 2
        assert rel_nov_proj.qtd_exames_pendentes == 2
        assert rel_nov_proj.valor_total_contrato == 20.0

        # Recepcionado em dezembro, mas ainda SEM laudo: continua fora do oficial.
        pendente_nov.status = "coletado"
        pendente_nov.coletado_em = datetime(2026, 12, 5, 12, 0)
        db.add(pendente_nov)
        db.commit()
        assert apurar_faturamento_competencia(db, lab.id, "2026-12").qtd_solicitacoes == 0

        # Laudo anexado/conferido em dezembro -> entra no pagamento de dezembro,
        # e não no de novembro.
        arquivo = LabResultadoArquivo(
            solicitacao_id=pendente_nov.id,
            paciente_id=pac.id,
            laboratorio_id=lab.id,
            nome_arquivo_original="laudo.pdf",
            nome_arquivo_sistema="laudo.pdf",
            sha256_hash="a" * 64,
            enviado_em=datetime(2026, 12, 6, 12, 0),
        )
        db.add(arquivo)
        db.commit()
        db.refresh(arquivo)
        pendente_nov.status = "realizado"
        pendente_nov.laudo_arquivo_id = arquivo.id
        db.add(pendente_nov)
        db.commit()

        fech_nov = apurar_faturamento_competencia(db, lab.id, "2026-11")
        assert fech_nov.qtd_solicitacoes == 0
        assert fech_nov.valor_total_apurado == 0.0

        fech_dez = apurar_faturamento_competencia(db, lab.id, "2026-12")
        assert fech_dez.qtd_solicitacoes == 1
        assert fech_dez.qtd_exames == 2
        assert fech_dez.valor_total_apurado == 20.0

        rel_nov = obter_relatorio_prestador(db, lab.id, "2026-11", visao="concluidos")
        assert rel_nov.total_solicitacoes == 0
        rel_dez = obter_relatorio_prestador(db, lab.id, "2026-12", visao="concluidos")
        assert rel_dez.total_solicitacoes == 1
        assert rel_dez.valor_total_contrato == 20.0

        # Projeção de dezembro continua restrita ao agendado de dezembro;
        # o pedido de novembro concluído agora não vira "pendente" de dezembro.
        rel_dez_proj = obter_relatorio_prestador(db, lab.id, "2026-12", visao="projetado")
        assert rel_dez_proj.total_solicitacoes == 1  # apenas o agendado de dezembro
        assert rel_dez_proj.qtd_exames_concluidos == 2  # pedido antigo concluído
        assert rel_dez_proj.qtd_exames_pendentes == 1  # o de dezembro ainda pendente

        # O pedido continua persistido no sistema.
        assert db.get(SolicitacaoMestre, pendente_nov.id) is not None


def test_vincular_laudo_grava_resultado_em_e_preserva_em_reenvio():
    from app.services.laudo_storage import vincular_laudo_prontuario

    engine = _engine()
    with Session(engine) as db:
        lab = Laboratorio(nome="Laboratório Resultado Em", ativo=True)
        pac = Paciente(nome="JOSE RESULTADO", cpf="55566677788", eh_teste=False)
        db.add_all([lab, pac])
        db.commit()
        db.refresh(lab)
        db.refresh(pac)

        pedido = SolicitacaoMestre(
            codigo_solicitacao="SL-RES-1",
            paciente_id=pac.id,
            laboratorio_id=lab.id,
            data_agendada=date(2026, 11, 25),
            status="coletado",
            coletado_em=datetime(2026, 11, 25, 12, 0),
        )
        db.add(pedido)
        db.commit()
        db.refresh(pedido)

        arq1 = LabResultadoArquivo(
            solicitacao_id=pedido.id,
            paciente_id=pac.id,
            laboratorio_id=lab.id,
            nome_arquivo_original="laudo1.pdf",
            nome_arquivo_sistema="laudo1.pdf",
            sha256_hash="b" * 64,
            enviado_em=datetime(2026, 11, 26, 12, 0),
        )
        db.add(arq1)
        db.commit()
        db.refresh(arq1)

        vincular_laudo_prontuario(db, pedido, pac, arq1, "Laboratório")
        db.refresh(pedido)
        assert pedido.resultado_em is not None
        resultado_original = pedido.resultado_em

        # Reenvio/retificação na mesma solicitação não muda a data original.
        arq2 = LabResultadoArquivo(
            solicitacao_id=pedido.id,
            paciente_id=pac.id,
            laboratorio_id=lab.id,
            nome_arquivo_original="laudo2.pdf",
            nome_arquivo_sistema="laudo2.pdf",
            sha256_hash="c" * 64,
            enviado_em=datetime(2026, 12, 2, 12, 0),
        )
        db.add(arq2)
        db.commit()
        db.refresh(arq2)

        vincular_laudo_prontuario(db, pedido, pac, arq2, "Laboratório")
        db.refresh(pedido)
        assert pedido.resultado_em == resultado_original


def test_filtros_de_pendencias_do_laboratorio():
    engine = _engine()
    with Session(engine) as db:
        db.add(
            User(
                id=1,
                username="admin_lab",
                password_hash="x",
                nome="Administrador Lab",
                is_superuser=True,
                is_active=True,
            )
        )
        lab = Laboratorio(nome="Laboratório Pendências", ativo=True)
        pac = Paciente(id=1, nome="PACIENTE PENDENCIAS", ativo=True)
        db.add_all([lab, pac])
        db.commit()
        db.refresh(lab)

        hoje = hoje_local()
        registros = {
            "hoje": SolicitacaoMestre(
                codigo_solicitacao="HOJE",
                paciente_id=pac.id,
                laboratorio_id=lab.id,
                data_agendada=hoje,
                status="agendado",
            ),
            "ontem": SolicitacaoMestre(
                codigo_solicitacao="ONTEM",
                paciente_id=pac.id,
                laboratorio_id=lab.id,
                data_agendada=hoje - timedelta(days=1),
                status="agendado",
            ),
            "antigo_sem_recepcao": SolicitacaoMestre(
                codigo_solicitacao="ANTIGO-SEM-RECEPCAO",
                paciente_id=pac.id,
                laboratorio_id=lab.id,
                data_agendada=hoje - timedelta(days=8),
                status="agendado",
            ),
            "cancelado": SolicitacaoMestre(
                codigo_solicitacao="CANCELADO",
                paciente_id=pac.id,
                laboratorio_id=lab.id,
                data_agendada=hoje - timedelta(days=10),
                status="cancelado",
            ),
            "coletado_sem_laudo": SolicitacaoMestre(
                codigo_solicitacao="COLETADO-SEM-LAUDO",
                paciente_id=pac.id,
                laboratorio_id=lab.id,
                data_agendada=hoje - timedelta(days=8),
                status="coletado",
                coletado_em=datetime.utcnow() - timedelta(days=8),
            ),
            "antigo_com_laudo": SolicitacaoMestre(
                codigo_solicitacao="ANTIGO-COM-LAUDO",
                paciente_id=pac.id,
                laboratorio_id=lab.id,
                data_agendada=hoje - timedelta(days=8),
                status="agendado",
                laudo_arquivo_id=123,
            ),
        }
        db.add_all(registros.values())
        db.commit()
        ids = {chave: obj.id for chave, obj in registros.items()}

        user = db.get(User, 1)
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user_senha_ok] = lambda: user
        try:
            client = TestClient(app)
            r_venc = client.get("/api/exames/solicitacoes", params={"pendencia": "vencidos", "limit": 100})
            assert r_venc.status_code == 200, r_venc.text
            ids_venc = {x["id"] for x in r_venc.json()["data"]}
            assert ids_venc == {
                ids["ontem"],
                ids["antigo_sem_recepcao"],
                ids["antigo_com_laudo"],
            }

            r_sem = client.get("/api/exames/solicitacoes", params={"pendencia": "sem_laudo_7d", "limit": 100})
            assert r_sem.status_code == 200, r_sem.text
            ids_sem = {x["id"] for x in r_sem.json()["data"]}
            assert ids_sem == {ids["antigo_sem_recepcao"]}

            r_col = client.get("/api/exames/solicitacoes", params={"pendencia": "coletado_sem_laudo_7d", "limit": 100})
            assert r_col.status_code == 200, r_col.text
            ids_col = {x["id"] for x in r_col.json()["data"]}
            assert ids_col == {ids["coletado_sem_laudo"]}

            r_invalida = client.get("/api/exames/solicitacoes", params={"pendencia": "outra"})
            assert r_invalida.status_code == 422
        finally:
            app.dependency_overrides.clear()
