"""Seleção do tipo de fila na liberação em lote de exames de sangue.

Cobre:
- listagem das filas autorizadas com contador de pendentes;
- prévia/consolidação filtradas por Rotina e Hiperdia;
- bloqueio RBAC (403) ao forçar uma fila não autorizada;
- restrição de laboratório configurada para o tipo de fila;
- gravação do tipo de fila no lote liberado.
"""

import json
from datetime import date, timedelta

from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.api.v1.auth import get_current_user
from app.core.deps import get_db
from app.main import app
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    FilaPsf,
    Laboratorio,
    LabTipoMarcacaoDireta,
    LabTipoMarcacaoLaboratorio,
    VagaLab,
)
from app.models.tfd import Paciente, TipoFila
from app.models.user import User, UsuarioTipoFila
from app.schemas.lab_fase6 import LabLoteConsolidarIn, LabLotePreviaIn, LabOrcamentoIn
from app.services.lab_lote_service import (
    calcular_previa_lote,
    consolidar_lote_atomico,
    definir_orcamento_mensal,
    listar_filas_liberacao,
)


COMPETENCIA = "2026-12"


def _criar_db_memoria() -> Session:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _seed(db: Session) -> dict:
    rotina = TipoFila(
        codigo="ROT", nome="ROTINA", tipo_fila="EXAME_LABORATORIAL", ativo=True
    )
    hiperdia = TipoFila(
        codigo="HIP", nome="HIPERDIA", tipo_fila="EXAME_LABORATORIAL", ativo=True
    )
    db.add_all([rotina, hiperdia])
    db.flush()

    lab_a = Laboratorio(nome="Laboratório A", ativo=True)
    lab_b = Laboratorio(nome="Laboratório B", ativo=True)
    db.add_all([lab_a, lab_b])
    db.flush()

    proc = SigtapProcedimento(
        codigo="0202010473",
        descricao="HEMOGRAMA COMPLETO",
        instrumento="BPA-C",
        valor_sa=4.11,
    )
    db.add(proc)
    db.flush()

    pac_rotina = Paciente(nome="Maria Rotina", cpf="111.111.111-11")
    pac_hiper = Paciente(nome="João Hiperdia", cpf="222.222.222-22")
    db.add_all([pac_rotina, pac_hiper])
    db.flush()

    hoje = date.today()
    fila_rotina = FilaPsf(
        paciente_id=pac_rotina.id,
        unidade_psf="PSF Centro",
        data_solicitacao=hoje,
        status="na_fila",
        prioridade="rotina",
        fila_id=rotina.id,
        tipo_fila="ROTINA",
        sigtap_ids_json=json.dumps([proc.id]),
    )
    fila_hiper = FilaPsf(
        paciente_id=pac_hiper.id,
        unidade_psf="PSF Centro",
        data_solicitacao=hoje,
        status="na_fila",
        prioridade="rotina",
        fila_id=hiperdia.id,
        tipo_fila="HIPERDIA",
        sigtap_ids_json=json.dumps([proc.id]),
    )
    db.add_all([fila_rotina, fila_hiper])

    dt_agenda = hoje + timedelta(days=3)
    db.add_all(
        [
            VagaLab(
                laboratorio_id=lab_a.id,
                data=dt_agenda,
                vagas_totais=20,
                vagas_ocupadas=0,
            ),
            VagaLab(
                laboratorio_id=lab_b.id,
                data=dt_agenda,
                vagas_totais=20,
                vagas_ocupadas=0,
            ),
        ]
    )

    # Rotina tem matriz de laboratório: somente o Laboratório A pode atender.
    tipo_rotina = LabTipoMarcacaoDireta(nome="ROTINA", codigo="ROTINA", ativo=True)
    db.add(tipo_rotina)
    db.flush()
    db.add(
        LabTipoMarcacaoLaboratorio(
            tipo_marcacao_id=tipo_rotina.id,
            laboratorio_id=lab_a.id,
            permitido=True,
        )
    )

    db.commit()
    definir_orcamento_mensal(
        db,
        LabOrcamentoIn(competencia=COMPETENCIA, teto_mensal=1000.0),
        usuario_nome="Teste",
    )
    return {
        "rotina": rotina,
        "hiperdia": hiperdia,
        "lab_a": lab_a,
        "lab_b": lab_b,
        "proc": proc,
        "fila_rotina": fila_rotina,
        "fila_hiper": fila_hiper,
        "dt_agenda": dt_agenda,
    }


def test_listagem_e_previa_filtram_por_tipo_de_fila():
    db = _criar_db_memoria()
    try:
        dados = _seed(db)

        filas = listar_filas_liberacao(db, None)
        por_nome = {f.nome: f for f in filas}
        assert set(por_nome) == {"ROTINA", "HIPERDIA"}
        assert por_nome["ROTINA"].pendentes == 1
        assert por_nome["HIPERDIA"].pendentes == 1
        # Rotina só pode usar o Laboratório A; Hiperdia não tem restrição.
        assert por_nome["ROTINA"].laboratorio_ids == [dados["lab_a"].id]
        assert set(por_nome["HIPERDIA"].laboratorio_ids) == {
            dados["lab_a"].id,
            dados["lab_b"].id,
        }

        previa_rotina = calcular_previa_lote(
            db,
            LabLotePreviaIn(
                competencia=COMPETENCIA,
                fila_id=dados["rotina"].id,
                laboratorio_ids=[dados["lab_a"].id],
                valor_limite=100.0,
                datas_agendamento=[dados["dt_agenda"]],
            ),
        )
        assert previa_rotina.fila_id == dados["rotina"].id
        assert previa_rotina.fila_nome == "ROTINA"
        assert [p.fila_id for p in previa_rotina.pacientes] == [dados["fila_rotina"].id]

        previa_hiper = calcular_previa_lote(
            db,
            LabLotePreviaIn(
                competencia=COMPETENCIA,
                fila_id=dados["hiperdia"].id,
                laboratorio_ids=[dados["lab_b"].id],
                valor_limite=100.0,
                datas_agendamento=[dados["dt_agenda"]],
            ),
        )
        assert previa_hiper.fila_nome == "HIPERDIA"
        assert [p.fila_id for p in previa_hiper.pacientes] == [dados["fila_hiper"].id]
    finally:
        db.close()


def test_consolidacao_registra_tipo_de_fila_e_nao_libera_outra_fila():
    db = _criar_db_memoria()
    try:
        dados = _seed(db)
        lote = consolidar_lote_atomico(
            db,
            LabLoteConsolidarIn(
                competencia=COMPETENCIA,
                fila_id=dados["rotina"].id,
                laboratorio_ids=[dados["lab_a"].id],
                valor_solicitado=100.0,
                datas_agendamento=[dados["dt_agenda"]],
            ),
            usuario_nome="Teste",
        )
        assert lote.fila_id == dados["rotina"].id
        assert lote.tipo_fila == "ROTINA"
        assert lote.qtd_pacientes == 1

        db.refresh(dados["fila_rotina"])
        db.refresh(dados["fila_hiper"])
        assert dados["fila_rotina"].status == "agendado"
        assert dados["fila_hiper"].status == "na_fila"

        # Forçar um paciente de Hiperdia dentro de um lote de Rotina é recusado.
        import pytest

        with pytest.raises(Exception) as exc:
            consolidar_lote_atomico(
                db,
                LabLoteConsolidarIn(
                    competencia=COMPETENCIA,
                    fila_id=dados["rotina"].id,
                    laboratorio_ids=[dados["lab_a"].id],
                    valor_solicitado=50.0,
                    datas_agendamento=[dados["dt_agenda"]],
                    alocacoes_confirmadas=[
                        {
                            "fila_id": dados["fila_hiper"].id,
                            "laboratorio_id": dados["lab_a"].id,
                            "data_agendada": dados["dt_agenda"],
                        }
                    ],
                ),
            )
        assert "não pertence ao tipo de fila" in str(exc.value)
    finally:
        db.close()


def test_laboratorio_nao_autorizado_para_a_fila_e_bloqueado():
    db = _criar_db_memoria()
    try:
        dados = _seed(db)
        import pytest

        with pytest.raises(Exception) as exc:
            calcular_previa_lote(
                db,
                LabLotePreviaIn(
                    competencia=COMPETENCIA,
                    fila_id=dados["rotina"].id,
                    laboratorio_ids=[dados["lab_b"].id],
                    valor_limite=100.0,
                    datas_agendamento=[dados["dt_agenda"]],
                ),
            )
        assert "não está autorizado para a fila" in str(exc.value)
    finally:
        db.close()


def test_api_rbac_bloqueia_fila_nao_autorizada_e_lista_apenas_permitidas():
    db = _criar_db_memoria()
    try:
        dados = _seed(db)
        restrito = User(
            id=10,
            username="operador_restrito",
            password_hash="x",
            nome="Operador Restrito",
            is_superuser=False,
            telas="lab_orcamento",
            restringir_tipos_fila_lab=True,
            must_change_password=False,
        )
        db.add(restrito)
        db.add(UsuarioTipoFila(usuario_id=10, tipo_fila_id=dados["rotina"].id))
        db.commit()

        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: restrito
        client = TestClient(app)
        try:
            r_lista = client.get("/api/lab/filas-liberacao")
            assert r_lista.status_code == 200, r_lista.text
            nomes = {f["nome"] for f in r_lista.json()}
            assert nomes == {"ROTINA"}

            payload_hiper = {
                "competencia": COMPETENCIA,
                "fila_id": dados["hiperdia"].id,
                "laboratorio_ids": [dados["lab_b"].id],
                "valor_limite": 100.0,
                "datas_agendamento": [dados["dt_agenda"].isoformat()],
            }
            r_prev = client.post("/api/lab/lotes/previa", json=payload_hiper)
            assert r_prev.status_code == 403, r_prev.text
            assert "permissão" in r_prev.json()["detail"].lower()

            payload_hiper_cons = {
                "competencia": COMPETENCIA,
                "fila_id": dados["hiperdia"].id,
                "laboratorio_ids": [dados["lab_b"].id],
                "valor_solicitado": 100.0,
                "datas_agendamento": [dados["dt_agenda"].isoformat()],
            }
            r_cons = client.post("/api/lab/lotes/consolidar", json=payload_hiper_cons)
            assert r_cons.status_code == 403, r_cons.text

            payload_rotina_lab_b = {
                "competencia": COMPETENCIA,
                "fila_id": dados["rotina"].id,
                "laboratorio_ids": [dados["lab_b"].id],
                "valor_limite": 100.0,
                "datas_agendamento": [dados["dt_agenda"].isoformat()],
            }
            r_prev_lab = client.post("/api/lab/lotes/previa", json=payload_rotina_lab_b)
            assert r_prev_lab.status_code == 400, r_prev_lab.text
            assert "não está autorizado para a fila" in r_prev_lab.json()["detail"]

            payload_rotina = {
                "competencia": COMPETENCIA,
                "fila_id": dados["rotina"].id,
                "laboratorio_ids": [dados["lab_a"].id],
                "valor_limite": 100.0,
                "datas_agendamento": [dados["dt_agenda"].isoformat()],
            }
            r_ok = client.post("/api/lab/lotes/previa", json=payload_rotina)
            assert r_ok.status_code == 200, r_ok.text
            prev = r_ok.json()
            assert prev["fila_nome"] == "ROTINA"
            assert [p["fila_id"] for p in prev["pacientes"]] == [dados["fila_rotina"].id]
        finally:
            app.dependency_overrides.clear()
    finally:
        db.close()


def test_especialidade_legada_incorreta_nao_contamina_outra_fila():
    """Pedido com fila_id/tipo_fila de Rotina não pode ser contado em Hiperdia.

    Regressão do caso real em que a especialidade antiga ficou gravada como
    outra fila e o pedido aparecia na prévia/teto de Ginecologia/Hiperdia.
    """
    db = _criar_db_memoria()
    try:
        dados = _seed(db)
        dados["fila_rotina"].especialidade = "HIPERDIA"
        db.commit()

        filas = {f.nome: f for f in listar_filas_liberacao(db, None)}
        assert filas["ROTINA"].pendentes == 1
        assert filas["HIPERDIA"].pendentes == 1

        previa_hiper = calcular_previa_lote(
            db,
            LabLotePreviaIn(
                competencia=COMPETENCIA,
                fila_id=dados["hiperdia"].id,
                laboratorio_ids=[dados["lab_b"].id],
                valor_limite=100.0,
                datas_agendamento=[dados["dt_agenda"]],
            ),
        )
        assert [p.fila_id for p in previa_hiper.pacientes] == [dados["fila_hiper"].id]

        previa_rotina = calcular_previa_lote(
            db,
            LabLotePreviaIn(
                competencia=COMPETENCIA,
                fila_id=dados["rotina"].id,
                laboratorio_ids=[dados["lab_a"].id],
                valor_limite=100.0,
                datas_agendamento=[dados["dt_agenda"]],
            ),
        )
        assert [p.fila_id for p in previa_rotina.pacientes] == [dados["fila_rotina"].id]
    finally:
        db.close()


def test_pedido_legado_sem_fila_id_continua_sendo_encontrado_pelo_tipo():
    db = _criar_db_memoria()
    try:
        dados = _seed(db)
        legado = FilaPsf(
            paciente_id=dados["fila_rotina"].paciente_id,
            unidade_psf="PSF Centro",
            data_solicitacao=date.today(),
            status="na_fila",
            prioridade="rotina",
            fila_id=None,
            tipo_fila="HIPERDIA",
            especialidade="",
            sigtap_ids_json=json.dumps([dados["proc"].id]),
        )
        db.add(legado)
        db.commit()

        filas = {f.nome: f for f in listar_filas_liberacao(db, None)}
        assert filas["ROTINA"].pendentes == 1
        assert filas["HIPERDIA"].pendentes == 2
    finally:
        db.close()
