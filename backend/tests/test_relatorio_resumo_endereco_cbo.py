"""Regressão: endereço do paciente no resumo PSF/comprovante (ZIP de exames
de sangue) e CBO/especialidade + permissão de edição no relatório de agendados."""

from datetime import date
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlmodel import Session, SQLModel, create_engine


@pytest.fixture
def session():
    import app.models.cadastros_saude  # noqa: F401
    import app.models.tfd  # noqa: F401

    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _ator():
    return SimpleNamespace(id=1, nome="Operador TFD", username="tfd", is_superuser=True)


def _paciente(session, **kw):
    from app.models.tfd import Paciente

    base = dict(nome="Paciente Exemplo", cpf="11122233396", ativo=True)
    base.update(kw)
    p = Paciente(**base)
    session.add(p)
    session.commit()
    session.refresh(p)
    return p


def _exame(session, pac, **kw):
    from app.models.tfd import ExameFila

    base = dict(
        paciente_id=pac.id,
        exame="0301010072 - CONSULTA MEDICA EM ATENÇÃO ESPECIALIZADA",
        especialidade="Cardiologia",
        nome_especialidade="Médico Cardiologista",
        codigo_especialidade="225120",
        codigo_procedimento="0301010072",
        tipo_fila="CONSULTAS ESPECIALIZADAS",
        status="agendado",
        ativo=True,
        prioridade="rotina",
        data_pedido=date(2026, 12, 1),
        data_agendada=date(2026, 12, 20),
        hora_agendada="08:00",
        justificativa="Justificativa clínica do pedido de consulta.",
    )
    base.update(kw)
    e = ExameFila(**base)
    session.add(e)
    session.commit()
    session.refresh(e)
    return e


# ------------------------------------------------------------------------------
# Endereço no resumo PSF e no comprovante oficial (ZIP de exames de sangue)
# ------------------------------------------------------------------------------


def test_endereco_completo_paciente():
    from app.models.tfd import Paciente
    from app.services.lab_comprovantes_lote_service import endereco_completo_paciente

    pac = Paciente(
        nome="Paciente Exemplo",
        endereco="Rua das Flores",
        endereco_numero="123",
        complemento="Casa 2",
        bairro="Centro",
        municipio="Guapé",
        cep="37150-000",
    )
    assert endereco_completo_paciente(pac) == (
        "Rua das Flores, 123 - Casa 2 - Centro - Guapé - CEP 37150-000"
    )
    assert endereco_completo_paciente(Paciente(nome="Sem Endereço")) == "Guapé"


def test_resumo_psf_traz_endereco_sem_cortar():
    from app.services.lab_comprovantes_lote_service import _linhas_resumo_psf, _montar_pdf

    endereco_longo = (
        "Rua Coronel Joaquim Gomes Pereira, 2456 - fundos - Bairro Nossa "
        "Senhora Aparecida - Guapé - CEP 37150-000"
    )
    psf = {
        "unidade_id": 1,
        "unidade_nome": "ESF Exemplo",
        "acs_nomes": ["ACS Exemplo"],
        "qtd_pacientes": 1,
        "qtd_exames": 2,
        "valor_consumido": "50.00",
        "datas_coleta": ["2026-12-20"],
        "pacientes": [
            {
                "pedido": "SL-000001",
                "paciente_nome": "Paciente Exemplo",
                "data_agendada": "2026-12-20",
                "hora_agendada": "07:00",
                "qtd_exames": 2,
                "valor_total": "50.00",
                "paciente_endereco": endereco_longo,
            }
        ],
        "totais_por_codigo": [],
    }
    linhas = _linhas_resumo_psf(psf, ["LOTE-1"])
    textos = [t for _, t in linhas]
    assert all(len(t) <= 100 for t in textos)
    assert any(t.strip().startswith("Endereço:") for t in textos)
    assert " ".join(textos).count("Rua Coronel Joaquim Gomes Pereira, 2456") == 1
    assert "CEP 37150-000" in " ".join(textos)

    from io import BytesIO

    from pypdf import PdfReader

    texto_pdf = PdfReader(BytesIO(_montar_pdf(linhas))).pages[0].extract_text()
    assert "Endereço" in texto_pdf
    assert "37150-000" in texto_pdf.replace("\n", " ")


def test_comprovante_oficial_traz_endereco():
    from io import BytesIO

    from pypdf import PdfReader

    from app.services.comprovante_pdf_oficial import gerar_pdf_comprovante_oficial

    pdf = gerar_pdf_comprovante_oficial(
        {
            "pedido": "SL-000002",
            "protocolo": "SL-000002",
            "status": "agendado",
            "paciente_nome": "Paciente Exemplo",
            "paciente_cpf": "111.222.333-96",
            "paciente_endereco": "Rua das Flores, 123 - Centro - Guapé - CEP 37150-000",
            "data_agendada": "2026-12-20",
            "hora_agendada": "07:00",
            "unidade_nome": "ESF Exemplo",
            "itens": [{"codigo": "0202010473", "descricao": "HEMOGRAMA COMPLETO", "quantidade": 1}],
        }
    )
    texto = PdfReader(BytesIO(pdf)).pages[0].extract_text()
    assert "Endereço" in texto
    assert "Rua das Flores, 123" in texto.replace("\n", " ")


# ------------------------------------------------------------------------------
# Relatório de agendados: CBO visível e segmentação correta
# ------------------------------------------------------------------------------


def test_relatorio_agendados_traz_cbo_e_procedimento(session):
    from app.api.v1.tfd import obter_relatorio_agendados

    pac = _paciente(session)
    consulta = _exame(session, pac)

    rel = obter_relatorio_agendados(
        data_de="2026-12-01", data_ate="2026-12-31", escopo="agendados",
        db=session, ator=_ator(),
    )
    item = next(i for i in rel["itens"] if i["id"] == consulta.id)
    assert item["codigo_especialidade"] == "225120"
    assert item["nome_especialidade"] == "Médico Cardiologista"
    assert item["codigo_procedimento"] == "0301010072"


def test_segmentacao_consultas_nao_inclui_exame_com_especialidade(session):
    """Exame com especialidade preenchida não é consulta especializada."""
    from app.api.v1.tfd import obter_relatorio_agendados

    pac = _paciente(session)
    _exame(session, pac)  # consulta
    exame = _exame(
        session, pac,
        exame="0211020053 - ECOCARDIOGRAMA TRANSTORACICO",
        codigo_procedimento="0211020053",
        tipo_fila="EXAMES CARDIOLOGICOS",
        especialidade="Cardiologia",
        nome_especialidade="Médico Cardiologista",
        codigo_especialidade="225320",
    )

    rel_consultas = obter_relatorio_agendados(
        data_de="2026-12-01", data_ate="2026-12-31", escopo="agendados",
        segmentacao="consultas", db=session, ator=_ator(),
    )
    assert not any(i["id"] == exame.id for i in rel_consultas["itens"])
    assert rel_consultas["total"] >= 1

    rel_exames = obter_relatorio_agendados(
        data_de="2026-12-01", data_ate="2026-12-31", escopo="agendados",
        segmentacao="exames", db=session, ator=_ator(),
    )
    assert any(i["id"] == exame.id for i in rel_exames["itens"])


def test_edicao_exame_exige_perfil_tfd(session):
    from app.api.v1.tfd import _exigir_perm_editar_exame_tfd

    psf = SimpleNamespace(
        is_superuser=False, telas="tfd_fila_lancamento", acoes={},
        gerenciar_lancamentos_terceiros=False,
    )
    with pytest.raises(HTTPException) as exc:
        _exigir_perm_editar_exame_tfd(psf)
    assert exc.value.status_code == 403

    tfd = SimpleNamespace(
        is_superuser=False, telas="tfd_exames", acoes={"tfd_exames": ["ver", "editar"]},
        gerenciar_lancamentos_terceiros=False,
    )
    _exigir_perm_editar_exame_tfd(tfd)  # não levanta

    superuser = SimpleNamespace(is_superuser=True, telas=[], acoes={})
    _exigir_perm_editar_exame_tfd(superuser)  # não levanta
