"""Testes automatizados cobrindo o fluxo completo de gestão e marcação de exames de sangue:
- Inclusão e edição na fila do PSF
- Marcação mensal em lote
- Emissão de comprovante com horário e preparo
- Validação e solicitação de ajuste pelo laboratório
- Recepção e coleta de exames
- Consolidação e exportação BPA
"""

from datetime import date, datetime
import asyncio
import io
import json
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    FilaPsf,
    Laboratorio,
    LabPedidoAjuste,
    LabResultadoArquivo,
    SolicitacaoMestre,
    VagaLab,
)
from app.models.tfd import Paciente
from app.models.settings import SystemSettings
from app.models.user import User
from app.services.lab_fase6 import (
    agendar_lote_fila,
    analisar_pedido_ajuste,
    consolidar_bpa_laboratorial,
    criar_solicitacao_mestre,
    determinar_preparo,
    gerar_comprovante_agendamento,
    pedir_ajuste_laboratorio,
    recepcionar_coleta,
)


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:", echo=False)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        # Seed inicial de laboratório
        lab = Laboratorio(nome="Laboratório Central de Guapé", ativo=True)
        session.add(lab)
        session.add(SystemSettings(id=1, cidade="Guapé", uf="MG"))
        session.flush()

        # Seed de procedimentos SIGTAP
        p1 = SigtapProcedimento(
            codigo="0202010473",
            descricao="HEMOGRAMA COMPLETO",
            instrumento="BPA-C",
            valor_sa=4.11,
        )
        p2 = SigtapProcedimento(
            codigo="0202010295",
            descricao="DOSAGEM DE GLICOSE",
            instrumento="BPA-C",
            valor_sa=1.85,
        )
        p3 = SigtapProcedimento(
            codigo="0202010287",
            descricao="DOSAGEM DE COLESTEROL TOTAL",
            instrumento="BPA-C",
            valor_sa=1.85,
        )
        session.add_all([p1, p2, p3])
        session.flush()

        # Paciente
        pac = Paciente(
            nome="Jose Aparecido de Oliveira",
            cpf="111.222.333-44",
            cns="700000000000011",
            data_nascimento=date(1975, 5, 20),
            prontuario="PR-01234",
        )
        session.add(pac)
        session.flush()

        # Vagas no laboratório para data atual
        data_vaga = date.today()
        vaga = VagaLab(
            laboratorio_id=lab.id,
            data=data_vaga,
            vagas_totais=20,
            vagas_ocupadas=0,
        )
        session.add(vaga)
        session.commit()
        yield session


def test_determinar_preparo():
    # Sem glicose/colesterol: jejum leve ou dispensável
    jejum, prep, orient = determinar_preparo(["HEMOGRAMA COMPLETO"])
    assert "4 horas" in jejum
    assert len(prep) >= 3

    # Com glicose ou colesterol: jejum estrito de 8 a 12 horas
    jejum_estrito, prep2, _ = determinar_preparo(["HEMOGRAMA COMPLETO", "DOSAGEM DE GLICOSE"])
    assert "8 a 12 horas" in jejum_estrito
    assert any("Jejum alimentar recomendado: 8 a 12 horas" in p for p in prep2)


def test_fluxo_completo_fila_agendamento_comprovante_e_coleta(db_session):
    lab = db_session.exec(select(Laboratorio)).first()
    pac = db_session.exec(select(Paciente)).first()
    procs = list(db_session.exec(select(SigtapProcedimento)).all())

    # 1. Entrada na Fila do PSF
    fila = FilaPsf(
        paciente_id=pac.id,
        unidade_psf="PSF Central Guapé",
        medico_solicitante="Dra. Mariana Silva",
        data_solicitacao=date(2026, 10, 25),
        justificativa="Acompanhamento de rotina para paciente hipertenso",
    )
    db_session.add(fila)
    db_session.commit()
    db_session.refresh(fila)
    assert fila.status == "na_fila"

    # 2. Marcação em lote no início do mês
    hoje = date.today()
    agendados = agendar_lote_fila(
        db_session,
        fila_ids=[fila.id],
        laboratorio_id=lab.id,
        data_agendada=hoje,
        hora_agendada="07:30",
        sigtap_ids=[p.id for p in procs],
        agendado_por="coord_regulacao",
    )
    assert len(agendados) == 1
    mestre = agendados[0]
    assert mestre.status == "agendado"
    assert mestre.hora_agendada == "07:30"
    assert mestre.status_auditoria == "pendente_conferencia"

    # Fila original atualizada para agendado
    db_session.refresh(fila)
    assert fila.status == "agendado"

    # 3. Emissão do Comprovante de Agendamento
    comprovante = gerar_comprovante_agendamento(db_session, mestre.id)
    assert comprovante["paciente_nome"] == pac.nome
    assert comprovante["paciente_cpf"] == pac.cpf
    assert comprovante["hora_agendada"] == "07:30"
    assert comprovante["laboratorio_nome"] == lab.nome
    assert comprovante["agendado_por"] == "coord_regulacao"
    assert len(comprovante["itens"]) == 3
    assert "8 a 12 horas" in comprovante["jejum_horas"]
    assert len(comprovante["preparo_instrucoes"]) >= 3

    # 4. Recepção e Coleta no Laboratório
    mestre_coletado = recepcionar_coleta(db_session, mestre.id, "atendente_lab")
    assert mestre_coletado.status == "coletado"
    assert mestre_coletado.coletado_por == "atendente_lab"
    assert mestre_coletado.coletado_em is not None
    assert mestre_coletado.status_auditoria == "aprovado"

    # 5. Consolidação BPA para a competência
    competencia = hoje.strftime("%Y-%m")
    resumo_bpa = consolidar_bpa_laboratorial(db_session, competencia)
    assert resumo_bpa["competencia"] == competencia
    assert resumo_bpa["total_exames"] == 3
    assert resumo_bpa["total_pacientes"] == 1
    assert resumo_bpa["valor_total"] == pytest.approx(4.11 + 1.85 + 1.85, 0.01)


def test_pedido_ajuste_laboratorio(db_session):
    lab = db_session.exec(select(Laboratorio)).first()
    pac = db_session.exec(select(Paciente)).first()
    proc = db_session.exec(select(SigtapProcedimento)).first()

    # Cria solicitação agendada
    hoje = date.today()
    mestre = criar_solicitacao_mestre(
        db_session,
        paciente_id=pac.id,
        data_agendada=hoje,
        laboratorio_id=lab.id,
        sigtap_ids=[proc.id],
        agendado_por="regulacao",
        justificativa="Investigação de anemia em paciente sintomático",
    )

    # Laboratório submete pedido de ajuste
    ajuste = pedir_ajuste_laboratorio(
        db_session,
        mestre_id=mestre.id,
        laboratorio_id=lab.id,
        tipo_ajuste="inclusao_procedimento",
        justificativa="Pedido médico solicita inclusão de Ferritina Sérica",
        itens_propostos=[{"codigo": "0202010384", "descricao": "FERRITINA", "quantidade": 1}],
        solicitado_por="recepcao_lab",
    )
    assert ajuste.status == "pendente"
    assert ajuste.solicitado_por == "recepcao_lab"

    db_session.refresh(mestre)
    assert mestre.status_auditoria == "aguardando_autorizacao_sec"

    # Secretaria aprova o ajuste
    ajuste_aprovado = analisar_pedido_ajuste(
        db_session,
        ajuste_id=ajuste.id,
        aprovado=True,
        resposta="Inclusão autorizada conforme requisição médica anexada",
        user_nome="auditor_secretaria",
    )
    assert ajuste_aprovado.status == "aprovado"
    assert ajuste_aprovado.analisado_por == "auditor_secretaria"

    db_session.refresh(mestre)
    assert mestre.status_auditoria == "aprovado"
    assert "[Ajuste Aprovado]" in mestre.observacao_laboratorio


def test_pedido_ajuste_aplica_inclusao_e_remocao(db_session):
    """Alteração de exames pelo laboratório é aplicada na hora, sem Secretaria."""
    from app.models.lab_fase6 import ItemSolic
    from app.services.lab_fase6 import enriquecer_mestre, parse_payload_ajuste

    lab = db_session.exec(select(Laboratorio)).first()
    pac = db_session.exec(select(Paciente)).first()
    procs = list(db_session.exec(select(SigtapProcedimento)).all())
    manter, remover, incluir = procs[0], procs[1], procs[2]

    mestre = criar_solicitacao_mestre(
        db_session,
        paciente_id=pac.id,
        data_agendada=date.today(),
        laboratorio_id=lab.id,
        sigtap_ids=[manter.id, remover.id],
        agendado_por="regulacao",
        justificativa="Pedido com exames divergentes para conferência",
    )

    ajuste = pedir_ajuste_laboratorio(
        db_session,
        mestre_id=mestre.id,
        laboratorio_id=lab.id,
        tipo_ajuste="divergencia_pedido",
        justificativa="Eletroforese cadastrada errada e exame faltante",
        itens_propostos=[
            {"acao": "remover", "sigtap_id": remover.id},
            {"acao": "adicionar", "sigtap_id": incluir.id, "quantidade": 1},
        ],
        solicitado_por="recepcao_lab",
    )

    # Aplicou imediatamente: nada de "pendente"/"aguardando_autorizacao_sec".
    assert ajuste.status == "aplicado"
    payload = parse_payload_ajuste(ajuste.itens_propostos)
    assert len(payload["alteracoes"]) == 2
    assert {i["sigtap_id"] for i in payload["antes"]} == {manter.id, remover.id}
    assert {i["sigtap_id"] for i in payload["depois"]} == {manter.id, incluir.id}

    itens_finais = set(
        db_session.exec(
            select(ItemSolic.sigtap_id).where(ItemSolic.solicitacao_id == mestre.id)
        ).all()
    )
    assert itens_finais == {manter.id, incluir.id}
    db_session.refresh(mestre)
    assert mestre.status_auditoria != "aguardando_autorizacao_sec"
    assert "[Alteração do laboratório aplicada" in mestre.observacao_laboratorio
    # A justificativa clínica original do pedido é preservada.
    assert mestre.justificativa == "Pedido com exames divergentes para conferência"

    # O histórico do que o laboratório mudou fica visível no próprio pedido.
    detalhe = enriquecer_mestre(db_session, mestre)
    assert len(detalhe["alteracoes_laboratorio"]) == 1
    registro = detalhe["alteracoes_laboratorio"][0]
    assert registro["id"] == ajuste.id
    assert registro["justificativa"] == "Eletroforese cadastrada errada e exame faltante"
    assert {a["acao"] for a in registro["alteracoes"]} == {"remover", "adicionar"}


def test_pedido_ajuste_aplica_lista_editada_pela_secretaria(db_session):
    """A Secretaria pode substituir o 'depois' proposto pelo laboratório."""
    from app.models.lab_fase6 import ItemSolic
    from app.services.lab_fase6 import parse_payload_ajuste

    lab = db_session.exec(select(Laboratorio)).first()
    pac = db_session.exec(select(Paciente)).first()
    procs = list(db_session.exec(select(SigtapProcedimento)).all())
    manter, remover, incluir_lab = procs[:3]
    incluir_secretaria = SigtapProcedimento(
        codigo="0202010384",
        descricao="DOSAGEM DE FERRITINA",
        instrumento="BPA-C",
        valor_sa=2.5,
    )
    db_session.add(incluir_secretaria)
    db_session.commit()
    db_session.refresh(incluir_secretaria)

    mestre = criar_solicitacao_mestre(
        db_session,
        paciente_id=pac.id,
        data_agendada=date.today(),
        laboratorio_id=lab.id,
        sigtap_ids=[manter.id, remover.id],
        agendado_por="regulacao",
        justificativa="Pedido com exames divergentes para conferência",
    )

    # Ajuste legado/informativo (sem alterações concretas) continua pendente
    # de análise; é nele que a Secretaria edita a lista final antes de aprovar.
    ajuste = pedir_ajuste_laboratorio(
        db_session,
        mestre_id=mestre.id,
        laboratorio_id=lab.id,
        tipo_ajuste="divergencia_pedido",
        justificativa="Laboratório solicitou revisão da lista de exames",
        itens_propostos=[{"codigo": incluir_lab.codigo, "quantidade": 1}],
        solicitado_por="recepcao_lab",
    )
    assert ajuste.status == "pendente"

    analisar_pedido_ajuste(
        db_session,
        ajuste_id=ajuste.id,
        aprovado=True,
        resposta="Secretaria ajustou a lista final antes de aprovar",
        user_nome="auditor_secretaria",
        itens_finais=[
            {"sigtap_id": manter.id, "quantidade": 1},
            {"sigtap_id": incluir_secretaria.id, "quantidade": 2},
        ],
    )

    itens_finais = {
        row.sigtap_id: row.quantidade
        for row in db_session.exec(
            select(ItemSolic).where(ItemSolic.solicitacao_id == mestre.id)
        ).all()
    }
    assert itens_finais == {manter.id: 1, incluir_secretaria.id: 2}

    db_session.refresh(ajuste)
    payload = parse_payload_ajuste(ajuste.itens_propostos)
    assert {i["sigtap_id"] for i in payload["depois"]} == {
        manter.id,
        incluir_secretaria.id,
    }
    acoes = {i["acao"] for i in payload["alteracoes"]}
    assert acoes == {"remover", "adicionar"}


def test_auditoria_lista_exames_com_descricao_e_sem_cancelados(db_session):
    """A fila de conferência mostra os exames e ignora pedidos cancelados."""
    from types import SimpleNamespace

    from app.api.v1.lab_fase6 import listar_auditoria

    lab = db_session.exec(select(Laboratorio)).first()
    pac = db_session.exec(select(Paciente)).first()
    procs = list(db_session.exec(select(SigtapProcedimento)).all())

    ativo = criar_solicitacao_mestre(
        db_session,
        paciente_id=pac.id,
        data_agendada=date.today(),
        laboratorio_id=lab.id,
        sigtap_ids=[procs[0].id],
        agendado_por="regulacao",
        justificativa="Conferir exames do pedido ativo",
    )
    cancelado = criar_solicitacao_mestre(
        db_session,
        paciente_id=pac.id,
        data_agendada=date.today(),
        laboratorio_id=lab.id,
        sigtap_ids=[procs[1].id],
        agendado_por="regulacao",
        justificativa="Pedido que foi cancelado",
    )
    cancelado.status = "cancelado"
    db_session.add(cancelado)
    db_session.commit()

    auditor = SimpleNamespace(is_superuser=True, laboratorio_id=None)
    pagina = listar_auditoria(
        status_auditoria="pendente_conferencia",
        page=1,
        limit=100,
        db=db_session,
        user=auditor,
    )

    ids = {row["id"] for row in pagina["data"]}
    assert ativo.id in ids
    assert cancelado.id not in ids

    linha = next(row for row in pagina["data"] if row["id"] == ativo.id)
    assert linha["itens"][0]["procedimento_codigo"] == procs[0].codigo
    assert linha["itens"][0]["procedimento_descricao"] == procs[0].descricao


def test_filtros_fila_psf_periodo_unidade_e_busca(db_session: Session):
    from app.api.v1.lab_fase6 import listar_fila

    pac1 = Paciente(nome="Carlos Eduardo Silva", cpf="11122233344", cns="700000000000010")
    pac2 = Paciente(nome="Ana Paula Mendes", cpf="55566677788", cns="700000000000020")
    db_session.add(pac1)
    db_session.add(pac2)
    db_session.commit()
    db_session.refresh(pac1)
    db_session.refresh(pac2)

    item1 = FilaPsf(
        paciente_id=pac1.id,
        unidade_psf="PSF Bela Vista",
        medico_solicitante="Dr. Carlos",
        data_solicitacao=date(2026, 10, 10),
        status="na_fila",
        justificativa="Acompanhamento de hipertensao",
        observacoes="SIGTAP_IDS: [1] | Exames: GLICOSE |",
    )
    item2 = FilaPsf(
        paciente_id=pac2.id,
        unidade_psf="PSF Centro - Dr. Celso",
        medico_solicitante="Dra. Roberta",
        data_solicitacao=date(2026, 10, 25),
        status="na_fila",
        justificativa="Investigacao de anemia profunda",
        observacoes="SIGTAP_IDS: [2] | Exames: HEMOGRAMA COMPLETO |",
    )
    db_session.add(item1)
    db_session.add(item2)
    db_session.commit()

    # 1. Filtro por PSF
    res_psf = listar_fila(unidade="Bela Vista", db=db_session, ator=None)
    assert res_psf["total"] == 1
    assert res_psf["data"][0].unidade_psf == "PSF Bela Vista"

    # 2. Filtro por Período (20 a 26 de Outubro)
    res_per = listar_fila(data_de="2026-10-20", data_ate="2026-10-26", db=db_session, ator=None)
    assert res_per["total"] == 1
    assert res_per["data"][0].unidade_psf == "PSF Centro - Dr. Celso"

    # 3. Filtro por Período Total (1 a 31 de Outubro)
    res_total = listar_fila(data_de="2026-10-01", data_ate="2026-10-31", db=db_session, ator=None)
    assert res_total["total"] == 2

    # 4. Filtro por Busca de Paciente / Justificativa
    res_busca = listar_fila(q="anemia", db=db_session, ator=None)
    assert res_busca["total"] == 1
    assert res_busca["data"][0].paciente_nome == "Ana Paula Mendes"

    # 5. Busca por CPF
    res_cpf = listar_fila(q="11122233344", db=db_session, ator=None)
    assert res_cpf["total"] == 1
    assert res_cpf["data"][0].paciente_nome == "Carlos Eduardo Silva"



# ==============================================================================
# Anexo de múltiplos PDFs de laudo (unificação antes da conferência)
# ==============================================================================

def _pdf_minimo(texto: str) -> bytes:
    """Gera um PDF de uma página com texto simples, para testar a unificação."""

    def esc(valor: str) -> str:
        return valor.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")

    conteudo = f"BT /F1 12 Tf 72 720 Td ({esc(texto)}) Tj ET".encode("latin-1")
    objetos = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(conteudo)).encode() + b" >>\nstream\n" + conteudo + b"\nendstream",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for indice, obj in enumerate(objetos, start=1):
        offsets.append(len(pdf))
        pdf += f"{indice} 0 obj\n".encode() + obj + b"\nendobj\n"

    xref_pos = len(pdf)
    pdf += f"xref\n0 {len(objetos) + 1}\n".encode()
    pdf += b"0000000000 65535 f \n"
    for off in offsets:
        pdf += f"{off:010d} 00000 n \n".encode()
    pdf += (
        f"trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n"
    ).encode()
    return bytes(pdf)


def test_unifica_varios_pdfs_do_laudo_em_um_documento():
    import pypdf

    from app.services.pdf_laudo_matcher import extrair_texto_pdf, unificar_pdfs_laudo

    pdf_a = _pdf_minimo("HEMOGRAMA COMPLETO - JOSE APARECIDO")
    pdf_b = _pdf_minimo("DOSAGEM DE GLICOSE - JOSE APARECIDO")

    unificado, paginas = unificar_pdfs_laudo(
        [("hemograma.pdf", pdf_a), ("glicose.pdf", pdf_b)]
    )

    assert paginas == 2
    assert unificado.startswith(b"%PDF-")
    assert len(pypdf.PdfReader(io.BytesIO(unificado)).pages) == 2

    texto = extrair_texto_pdf(unificado).upper()
    assert "HEMOGRAMA" in texto
    assert "GLICOSE" in texto


def test_pdf_unico_permanece_inalterado():
    from app.services.pdf_laudo_matcher import unificar_pdfs_laudo

    pdf = _pdf_minimo("LAUDO UNICO")

    unificado, paginas = unificar_pdfs_laudo([("unico.pdf", pdf)])

    assert unificado == pdf
    assert paginas == 1


def test_unificacao_rejeita_arquivo_que_nao_e_pdf():
    from app.services.pdf_laudo_matcher import PdfUniaoError, unificar_pdfs_laudo

    with pytest.raises(PdfUniaoError):
        unificar_pdfs_laudo([("laudo.pdf", b"isto nao e um pdf")])


def test_upload_endpoint_unifica_multiplos_pdfs(db_session, monkeypatch, tmp_path):
    from starlette.datastructures import UploadFile

    from app.api.v1.lab_fase6 import upload_e_conferir_laudo
    from app.services import laudo_storage

    # Guarda os laudos no diretório temporário do teste, não no storage real.
    monkeypatch.setattr(laudo_storage, "STORAGE_BASE_DIR", tmp_path)

    lab = db_session.exec(select(Laboratorio)).first()
    pac = db_session.exec(select(Paciente)).first()
    procs = list(db_session.exec(select(SigtapProcedimento)).all())

    mestre = criar_solicitacao_mestre(
        db_session,
        paciente_id=pac.id,
        data_agendada=date.today(),
        laboratorio_id=lab.id,
        sigtap_ids=[procs[0].id, procs[1].id],
        agendado_por="regulacao",
        justificativa="Laudo entregue em dois arquivos",
    )

    class UsuarioLab:
        is_superuser = True
        laboratorio_id = None
        nome = "Laboratório Teste"

    arquivos = [
        UploadFile(file=io.BytesIO(_pdf_minimo("HEMOGRAMA COMPLETO")), filename="hemograma.pdf"),
        UploadFile(file=io.BytesIO(_pdf_minimo("DOSAGEM DE GLICOSE")), filename="glicose.pdf"),
    ]

    resposta = asyncio.run(
        upload_e_conferir_laudo(
            mid=mestre.id,
            arquivo=None,
            arquivos=arquivos,
            db=db_session,
            user=UsuarioLab(),
        )
    )

    assert resposta.total_arquivos == 2
    assert resposta.total_paginas == 2

    arquivo = db_session.exec(
        select(LabResultadoArquivo).where(LabResultadoArquivo.solicitacao_id == mestre.id)
    ).one()
    originais = json.loads(arquivo.arquivos_originais_json)
    assert [o["nome"] for o in originais] == ["hemograma.pdf", "glicose.pdf"]
    assert "2 laudos unificados" in arquivo.nome_arquivo_original
    assert Path(arquivo.caminho_storage).exists()


def test_upload_divergente_vai_direto_para_auditoria_e_avisa_exames_extras(
    db_session, monkeypatch, tmp_path
):
    """Sem fase intermediária: faltante/extra no laudo -> em_revisao_secretaria.

    O retorno do upload avisa o laboratório quais exames do laudo não constam
    do pedido (não serão faturados), mesmo quando o pedido não é aprovado.
    """
    from starlette.datastructures import UploadFile

    from app.api.v1.lab_fase6 import upload_e_conferir_laudo
    from app.services import laudo_storage

    monkeypatch.setattr(laudo_storage, "STORAGE_BASE_DIR", tmp_path)

    lab = db_session.exec(select(Laboratorio)).first()
    pac = db_session.exec(select(Paciente)).first()
    proc_pedido = next(
        p for p in db_session.exec(select(SigtapProcedimento)).all()
        if "VITAMINA D" not in (p.descricao or "").upper()
    )

    mestre = criar_solicitacao_mestre(
        db_session,
        paciente_id=pac.id,
        data_agendada=date.today(),
        laboratorio_id=lab.id,
        sigtap_ids=[proc_pedido.id],
        agendado_por="regulacao",
        justificativa="Laudo com exame extra fora do pedido",
    )

    class UsuarioLab:
        is_superuser = True
        laboratorio_id = None
        nome = "Laboratório Teste"

    arquivos = [
        UploadFile(
            file=io.BytesIO(
                _pdf_minimo(
                    f"{pac.nome} VITAMINA D - 25 HIDROXI RESULTADO: 30,0 ng/mL"
                )
            ),
            filename="laudo.pdf",
        )
    ]

    resposta = asyncio.run(
        upload_e_conferir_laudo(
            mid=mestre.id,
            arquivo=None,
            arquivos=arquivos,
            db=db_session,
            user=UsuarioLab(),
        )
    )

    db_session.refresh(mestre)
    assert resposta.novo_status_solicitacao == "em_revisao_secretaria"
    assert mestre.status == "em_revisao_secretaria"
    assert any("VITAMINA D" in a for a in (resposta.exames_adicionais or []))
    assert "não serão faturados" in resposta.mensagem


def test_auditoria_bloqueia_aprovacao_de_laudo_sem_pdf_e_solicita_reenvio(
    db_session, monkeypatch, tmp_path
):
    """Se o binário do laudo sumiu do storage, a Secretaria não pode aprovar.

    O pedido precisa voltar ao laboratório com parecer automático pedindo o
    reenvio do PDF, sem homologar um documento inexistente no prontuário.
    """
    from fastapi import HTTPException

    from app.api.v1.lab_fase6 import decidir_auditoria_laudo, listar_auditoria_laudos
    from app.models.lab_fase6 import LabInconsistenciaJustificativa
    from app.schemas.lab_fase6 import LabDecisaoSecretariaIn
    from app.services import laudo_storage

    monkeypatch.setattr(laudo_storage, "STORAGE_BASE_DIR", tmp_path)

    lab = db_session.exec(select(Laboratorio)).first()
    pac = db_session.exec(select(Paciente)).first()
    procs = list(db_session.exec(select(SigtapProcedimento)).all())

    mestre = criar_solicitacao_mestre(
        db_session,
        paciente_id=pac.id,
        data_agendada=date.today(),
        laboratorio_id=lab.id,
        sigtap_ids=[procs[0].id],
        agendado_por="regulacao",
        justificativa="Laudo com divergência de nomenclatura",
    )
    mestre.status = "em_revisao_secretaria"
    mestre.status_auditoria = "aguardando_revisao_secretaria"
    db_session.add(mestre)
    db_session.commit()
    db_session.refresh(mestre)

    just = LabInconsistenciaJustificativa(
        solicitacao_id=mestre.id,
        conferencia_id=0,
        motivo_inconsistencia="exames_nao_encontrados",
        justificativa_laboratorio="Exame com nomenclatura diferente",
        registrado_por="Laboratório",
        status_revisao="pendente_secretaria",
    )
    db_session.add(just)

    arquivo = LabResultadoArquivo(
        solicitacao_id=mestre.id,
        paciente_id=pac.id,
        laboratorio_id=lab.id,
        nome_arquivo_original="laudo.pdf",
        nome_arquivo_sistema="laudo_SL_000001_abcdef123456.pdf",
        caminho_storage=str(tmp_path / "2026-12" / "laudo_SL_000001_abcdef123456.pdf"),
        sha256_hash="a" * 64,
        tamanho_bytes=100,
    )
    db_session.add(arquivo)
    db_session.commit()
    db_session.refresh(arquivo)
    mestre.laudo_arquivo_id = arquivo.id
    db_session.add(mestre)
    db_session.commit()

    class UsuarioAuditor:
        is_superuser = True
        laboratorio_id = None
        nome = "Auditor da Secretaria"
        telas = "lab,lab_auditoria_laudos"

    itens = listar_auditoria_laudos(
        q="", status="em_revisao_secretaria", db=db_session, user=UsuarioAuditor()
    )
    item = next(i for i in itens if i.solicitacao_id == mestre.id)
    assert item.arquivo_disponivel is False

    with pytest.raises(HTTPException) as exc:
        decidir_auditoria_laudo(
            mid=mestre.id,
            dados=LabDecisaoSecretariaIn(acao="aprovar"),
            db=db_session,
            user=UsuarioAuditor(),
        )
    assert exc.value.status_code == 409
    assert "reenvio" in exc.value.detail.lower()

    db_session.refresh(mestre)
    assert mestre.status == "em_revisao_secretaria"

    resposta = decidir_auditoria_laudo(
        mid=mestre.id,
        dados=LabDecisaoSecretariaIn(acao="solicitar_reenvio"),
        db=db_session,
        user=UsuarioAuditor(),
    )
    assert resposta["ok"] is True
    assert resposta["novo_status"] == "recepcionado"

    db_session.refresh(mestre)
    assert mestre.status == "recepcionado"
    assert mestre.status_auditoria == "rejeitado_secretaria"
    db_session.refresh(just)
    assert "reenvio" in just.parecer_secretaria.lower()
    assert just.status_revisao == "rejeitado"


def test_auditoria_lista_e_aprova_laudo_com_pdf_presente(db_session, monkeypatch, tmp_path):
    from app.api.v1.lab_fase6 import (
        decidir_auditoria_laudo,
        listar_auditoria_laudos,
        visualizar_resultado_pdf,
    )
    from app.schemas.lab_fase6 import LabDecisaoSecretariaIn
    from app.services import laudo_storage

    monkeypatch.setattr(laudo_storage, "STORAGE_BASE_DIR", tmp_path)

    lab = db_session.exec(select(Laboratorio)).first()
    pac = db_session.exec(select(Paciente)).first()
    procs = list(db_session.exec(select(SigtapProcedimento)).all())

    mestre = criar_solicitacao_mestre(
        db_session,
        paciente_id=pac.id,
        data_agendada=date.today(),
        laboratorio_id=lab.id,
        sigtap_ids=[procs[0].id],
        agendado_por="regulacao",
        justificativa="Laudo conferido",
    )
    mestre.status = "em_revisao_secretaria"
    mestre.status_auditoria = "aguardando_revisao_secretaria"
    db_session.add(mestre)
    db_session.commit()
    db_session.refresh(mestre)

    pasta = tmp_path / "2026-12"
    pasta.mkdir(parents=True)
    caminho = pasta / "laudo_SL_000002_abcdef123456.pdf"
    caminho.write_bytes(_pdf_minimo("HEMOGRAMA COMPLETO"))

    arquivo = LabResultadoArquivo(
        solicitacao_id=mestre.id,
        paciente_id=pac.id,
        laboratorio_id=lab.id,
        nome_arquivo_original="laudo.pdf",
        nome_arquivo_sistema=caminho.name,
        caminho_storage=str(caminho),
        sha256_hash="b" * 64,
        tamanho_bytes=caminho.stat().st_size,
    )
    db_session.add(arquivo)
    db_session.commit()
    db_session.refresh(arquivo)

    # O ponteiro do pedido aponta para uma versão perdida; o reenvio válido
    # abaixo não pode ficar invisível por causa disso.
    perdido = LabResultadoArquivo(
        solicitacao_id=mestre.id,
        paciente_id=pac.id,
        laboratorio_id=lab.id,
        nome_arquivo_original="laudo_antigo.pdf",
        nome_arquivo_sistema="laudo_SL_000002_perdido.pdf",
        caminho_storage=str(pasta / "laudo_SL_000002_perdido.pdf"),
        sha256_hash="c" * 64,
        tamanho_bytes=100,
    )
    db_session.add(perdido)
    db_session.commit()
    db_session.refresh(perdido)
    mestre.laudo_arquivo_id = perdido.id
    db_session.add(mestre)
    db_session.commit()

    class UsuarioAuditor:
        is_superuser = True
        laboratorio_id = None
        nome = "Auditor da Secretaria"
        telas = "lab,lab_auditoria_laudos"

    resposta_pdf = visualizar_resultado_pdf(
        mid=mestre.id, db=db_session, user=UsuarioAuditor()
    )
    assert str(resposta_pdf.path) == str(caminho)

    itens = listar_auditoria_laudos(
        q="", status="em_revisao_secretaria", db=db_session, user=UsuarioAuditor()
    )
    item = next(i for i in itens if i.solicitacao_id == mestre.id)
    assert item.arquivo_disponivel is True
    assert len(item.itens) == 1
    assert item.itens[0].sigtap_id == procs[0].id
    assert item.itens[0].codigo == procs[0].codigo
    assert item.itens[0].descricao == procs[0].descricao

    resposta = decidir_auditoria_laudo(
        mid=mestre.id,
        dados=LabDecisaoSecretariaIn(acao="aprovar", parecer="Laudo confere com o pedido."),
        db=db_session,
        user=UsuarioAuditor(),
    )
    assert resposta["ok"] is True
    assert resposta["novo_status"] == "realizado"

    db_session.refresh(mestre)
    assert mestre.status == "realizado"
    assert mestre.status_auditoria == "aprovado_secretaria"


def test_reconferir_laudo_aplica_motor_atual_sem_alterar_status(
    db_session, monkeypatch, tmp_path
):
    """O botão de reconferência atualiza faltantes/adicionais do PDF guardado."""
    from app.api.v1.lab_fase6 import reconferir_laudo_armazenado
    from app.models.lab_fase6 import LabConferenciaAutomatica, ItemSolic
    from app.services import laudo_storage

    monkeypatch.setattr(laudo_storage, "STORAGE_BASE_DIR", tmp_path)

    lab = db_session.exec(select(Laboratorio)).first()
    pac = db_session.exec(select(Paciente)).first()
    procs = list(db_session.exec(select(SigtapProcedimento)).all())
    hemograma = next(p for p in procs if "HEMOGRAMA" in p.descricao)

    mestre = criar_solicitacao_mestre(
        db_session,
        paciente_id=pac.id,
        data_agendada=date.today(),
        laboratorio_id=lab.id,
        sigtap_ids=[hemograma.id],
        agendado_por="regulacao",
        justificativa="Laudo com nomenclatura divergente",
    )
    mestre.status = "em_revisao_secretaria"
    mestre.status_auditoria = "inconsistencia_detectada"
    db_session.add(mestre)
    db_session.commit()
    db_session.refresh(mestre)
    itens_antes = db_session.exec(
        select(ItemSolic).where(ItemSolic.solicitacao_id == mestre.id)
    ).all()
    assert [i.sigtap_id for i in itens_antes] == [hemograma.id]

    pasta = tmp_path / "2026-12"
    pasta.mkdir(parents=True)
    caminho = pasta / "laudo_SL_000003_abcdef123456.pdf"
    caminho.write_bytes(_pdf_minimo("HEMOGRAMA COMPLETO - RESULTADO"))

    arquivo = LabResultadoArquivo(
        solicitacao_id=mestre.id,
        paciente_id=pac.id,
        laboratorio_id=lab.id,
        nome_arquivo_original="laudo.pdf",
        nome_arquivo_sistema=caminho.name,
        caminho_storage=str(caminho),
        sha256_hash="d" * 64,
        tamanho_bytes=caminho.stat().st_size,
    )
    db_session.add(arquivo)
    db_session.commit()
    db_session.refresh(arquivo)
    mestre.laudo_arquivo_id = arquivo.id
    db_session.add(mestre)

    # Fotografia antiga, do motor anterior, marcando o exame como faltante.
    antiga = LabConferenciaAutomatica(
        solicitacao_id=mestre.id,
        arquivo_id=arquivo.id,
        match_paciente_ok=True,
        status_conferencia="inconsistente",
        exames_faltantes_json=json.dumps([hemograma.descricao]),
        total_solicitados=1,
        total_faltantes=1,
    )
    db_session.add(antiga)
    db_session.commit()

    class UsuarioAuditor:
        is_superuser = True
        laboratorio_id = None
        nome = "Auditor da Secretaria"
        telas = "lab,lab_auditoria_laudos"

    resposta = reconferir_laudo_armazenado(
        mid=mestre.id, db=db_session, user=UsuarioAuditor()
    )

    assert resposta["ok"] is True
    assert resposta["exames_faltantes"] == []
    assert resposta["total_encontrados"] == 1
    assert "HEMOGRAMA" in resposta["exames_encontrados"][0]

    db_session.refresh(mestre)
    assert mestre.status == "em_revisao_secretaria"
    assert "[Laudo reconferido" in mestre.observacao_laboratorio

    conferencias = list(
        db_session.exec(
            select(LabConferenciaAutomatica)
            .where(LabConferenciaAutomatica.solicitacao_id == mestre.id)
            .order_by(LabConferenciaAutomatica.id)
        ).all()
    )
    assert len(conferencias) == 2
    assert json.loads(conferencias[-1].exames_faltantes_json) == []
    assert json.loads(conferencias[0].exames_faltantes_json) == [hemograma.descricao]


def test_reconferir_laudo_libera_pedido_quando_conferencia_fica_limpa(
    db_session, monkeypatch, tmp_path
):
    """Sem faltantes, a reconferência conclui o pedido retido sem trabalho manual."""
    from app.api.v1.lab_fase6 import reconferir_laudo_armazenado
    from app.services import laudo_storage

    monkeypatch.setattr(laudo_storage, "STORAGE_BASE_DIR", tmp_path)

    lab = db_session.exec(select(Laboratorio)).first()
    pac = db_session.exec(select(Paciente)).first()
    procs = list(db_session.exec(select(SigtapProcedimento)).all())
    hemograma = next(p for p in procs if "HEMOGRAMA" in p.descricao)

    mestre = criar_solicitacao_mestre(
        db_session,
        paciente_id=pac.id,
        data_agendada=date.today(),
        laboratorio_id=lab.id,
        sigtap_ids=[hemograma.id],
        agendado_por="regulacao",
        justificativa="Laudo retido por exame particular no mesmo PDF",
    )
    mestre.status = "em_revisao_secretaria"
    mestre.status_auditoria = "inconsistencia_detectada"
    db_session.add(mestre)

    pasta = tmp_path / "2026-12"
    pasta.mkdir(parents=True)
    caminho = pasta / "laudo_SL_000004_abcdef123456.pdf"
    caminho.write_bytes(
        _pdf_minimo(
            f"{pac.nome} HEMOGRAMA COMPLETO VITAMINA D - 25 HIDROXI RESULTADO"
        )
    )

    arquivo = LabResultadoArquivo(
        solicitacao_id=mestre.id,
        paciente_id=pac.id,
        laboratorio_id=lab.id,
        nome_arquivo_original="laudo.pdf",
        nome_arquivo_sistema=caminho.name,
        caminho_storage=str(caminho),
        sha256_hash="e" * 64,
        tamanho_bytes=caminho.stat().st_size,
    )
    db_session.add(arquivo)
    db_session.commit()
    db_session.refresh(arquivo)
    mestre.laudo_arquivo_id = arquivo.id
    db_session.add(mestre)
    db_session.commit()

    class UsuarioAuditor:
        is_superuser = True
        laboratorio_id = None
        nome = "Auditor da Secretaria"
        telas = "lab,lab_auditoria_laudos"

    resposta = reconferir_laudo_armazenado(
        mid=mestre.id, db=db_session, user=UsuarioAuditor()
    )

    assert resposta["exames_faltantes"] == []
    assert resposta["finalizado"] is True
    assert resposta["novo_status"] == "realizado"

    db_session.refresh(mestre)
    assert mestre.status == "realizado"
    assert mestre.status_auditoria == "conferido_aprovado"


def test_reconferir_laudo_com_observacao_no_limite_da_coluna(
    db_session, monkeypatch, tmp_path
):
    """Pedido com observacao_laboratorio perto de VARCHAR(500) não pode dar 500.

    Regressão do caso real #148749: o append da reconferência estourava o
    tamanho da coluna no Postgres (commit falhava -> erro interno genérico).
    """
    from app.api.v1.lab_fase6 import reconferir_laudo_armazenado
    from app.services import laudo_storage

    monkeypatch.setattr(laudo_storage, "STORAGE_BASE_DIR", tmp_path)

    lab = db_session.exec(select(Laboratorio)).first()
    pac = db_session.exec(select(Paciente)).first()
    procs = list(db_session.exec(select(SigtapProcedimento)).all())
    hemograma = next(p for p in procs if "HEMOGRAMA" in p.descricao)

    mestre = criar_solicitacao_mestre(
        db_session,
        paciente_id=pac.id,
        data_agendada=date.today(),
        laboratorio_id=lab.id,
        sigtap_ids=[hemograma.id],
        agendado_por="regulacao",
        justificativa="Pedido antigo com historico extenso de ajustes",
    )
    # Histórico acumulado de ajustes/edições deixa a observação perto do limite.
    mestre.observacao_laboratorio = "[Historico] " + ("ajuste anterior registrado; " * 16)
    assert len(mestre.observacao_laboratorio) <= 500
    db_session.add(mestre)
    db_session.commit()
    db_session.refresh(mestre)

    pasta = tmp_path / "2026-12"
    pasta.mkdir(parents=True)
    caminho = pasta / "laudo_SL_999999_abcdef123456.pdf"
    caminho.write_bytes(_pdf_minimo("HEMOGRAMA COMPLETO - RESULTADO"))
    arquivo = LabResultadoArquivo(
        solicitacao_id=mestre.id,
        paciente_id=pac.id,
        laboratorio_id=lab.id,
        nome_arquivo_original="laudo.pdf",
        nome_arquivo_sistema=caminho.name,
        caminho_storage=str(caminho),
        sha256_hash="f" * 64,
        tamanho_bytes=caminho.stat().st_size,
    )
    db_session.add(arquivo)
    db_session.commit()
    db_session.refresh(arquivo)
    mestre.laudo_arquivo_id = arquivo.id
    db_session.add(mestre)
    db_session.commit()

    class UsuarioAuditor:
        is_superuser = True
        laboratorio_id = None
        nome = "Auditor da Secretaria"
        telas = "lab,lab_auditoria_laudos"

    tamanho_antes = len(mestre.observacao_laboratorio)
    resposta = reconferir_laudo_armazenado(
        mid=mestre.id, db=db_session, user=UsuarioAuditor()
    )

    assert resposta["ok"] is True
    db_session.refresh(mestre)
    # Nunca acima do limite da coluna; o registro da reconferência é o mais
    # recente e precisa ser preservado no texto.
    assert len(mestre.observacao_laboratorio) <= 500
    assert len(mestre.observacao_laboratorio) <= tamanho_antes + 120
    assert "[Laudo reconferido" in mestre.observacao_laboratorio


def test_reconferir_laudo_legado_aguardando_conferencia_libera_quando_limpo(
    db_session, monkeypatch, tmp_path
):
    """Status legado "aguardando_conferencia" é a mesma fila de auditoria:
    laudo limpo na reconferência também conclui o pedido (não fica preso)."""
    from app.api.v1.lab_fase6 import reconferir_laudo_armazenado
    from app.services import laudo_storage

    monkeypatch.setattr(laudo_storage, "STORAGE_BASE_DIR", tmp_path)

    lab = db_session.exec(select(Laboratorio)).first()
    pac = db_session.exec(select(Paciente)).first()
    procs = list(db_session.exec(select(SigtapProcedimento)).all())
    hemograma = next(p for p in procs if "HEMOGRAMA" in p.descricao)

    mestre = criar_solicitacao_mestre(
        db_session,
        paciente_id=pac.id,
        data_agendada=date.today(),
        laboratorio_id=lab.id,
        sigtap_ids=[hemograma.id],
        agendado_por="regulacao",
        justificativa="Pedido legado preso na fase antiga de conferencia",
    )
    mestre.status = "aguardando_conferencia"
    mestre.status_auditoria = "inconsistencia_detectada"
    db_session.add(mestre)
    db_session.commit()
    db_session.refresh(mestre)

    pasta = tmp_path / "2026-12"
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / "laudo_legado_abcdef123456.pdf"
    caminho.write_bytes(_pdf_minimo(f"{pac.nome} HEMOGRAMA COMPLETO RESULTADO"))

    arquivo = LabResultadoArquivo(
        solicitacao_id=mestre.id,
        paciente_id=pac.id,
        laboratorio_id=lab.id,
        nome_arquivo_original="laudo.pdf",
        nome_arquivo_sistema=caminho.name,
        caminho_storage=str(caminho),
        sha256_hash="1" * 64,
        tamanho_bytes=caminho.stat().st_size,
    )
    db_session.add(arquivo)
    db_session.commit()
    db_session.refresh(arquivo)
    mestre.laudo_arquivo_id = arquivo.id
    db_session.add(mestre)
    db_session.commit()

    class UsuarioAuditor:
        is_superuser = True
        laboratorio_id = None
        nome = "Auditor da Secretaria"
        telas = "lab,lab_auditoria_laudos"

    resposta = reconferir_laudo_armazenado(
        mid=mestre.id, db=db_session, user=UsuarioAuditor()
    )

    assert resposta["exames_faltantes"] == []
    assert resposta["finalizado"] is True
    assert resposta["novo_status"] == "realizado"


def _pdf_resultado_simples(texto: str) -> bytes:
    return _pdf_minimo(texto)


def test_upload_bloqueia_mesmo_resultado_em_outra_solicitacao_do_paciente(
    db_session, monkeypatch, tmp_path
):
    """O mesmo PDF (ou só com data de emissão alterada) não pode ir para 2 pedidos.

    Cobre:
    - arquivo idêntico (mesmo SHA-256);
    - reimpressão com apenas a data de emissão alterada (mesmo conteúdo clínico);
    - reenvio/retificação na MESMA solicitação continua permitido.
    """
    from fastapi import HTTPException
    from starlette.datastructures import UploadFile

    from app.api.v1.lab_fase6 import upload_e_conferir_laudo
    from app.services import laudo_storage

    monkeypatch.setattr(laudo_storage, "STORAGE_BASE_DIR", tmp_path)

    lab = db_session.exec(select(Laboratorio)).first()
    pac = db_session.exec(select(Paciente)).first()
    procs = list(db_session.exec(select(SigtapProcedimento)).all())
    sigtap_ids = [procs[0].id, procs[1].id]

    mestre_a = criar_solicitacao_mestre(
        db_session,
        paciente_id=pac.id,
        data_agendada=date.today(),
        laboratorio_id=lab.id,
        sigtap_ids=sigtap_ids,
        agendado_por="regulacao",
        justificativa="Primeiro pedido",
    )
    mestre_b = criar_solicitacao_mestre(
        db_session,
        paciente_id=pac.id,
        data_agendada=date.today(),
        laboratorio_id=lab.id,
        sigtap_ids=sigtap_ids,
        agendado_por="regulacao",
        justificativa="Segundo pedido do mesmo paciente",
    )

    texto_base = (
        "Paciente: Jose Aparecido de Oliveira "
        "HEMOGRAMA COMPLETO DOSAGEM DE GLICOSE "
        "Coleta: 09/12/2026 Emissão : 21/12/2026 "
        "Resultado HEMOGLOBINA 12,9 LEUCOCITOS 7980"
    )
    texto_outra_emissao = texto_base.replace("21/12/2026", "23/12/2026")
    pdf_a = _pdf_minimo(texto_base)
    pdf_b = _pdf_minimo(texto_outra_emissao)

    class UsuarioLab:
        is_superuser = True
        laboratorio_id = None
        nome = "Laboratório Teste"

    def _enviar(mid: int, pdf: bytes, nome_arq: str):
        return asyncio.run(
            upload_e_conferir_laudo(
                mid=mid,
                arquivo=UploadFile(file=io.BytesIO(pdf), filename=nome_arq),
                arquivos=None,
                db=db_session,
                user=UsuarioLab(),
            )
        )

    # Primeiro upload salva o resultado do paciente.
    resp_a = _enviar(mestre_a.id, pdf_a, "resultado.pdf")
    assert resp_a.total_arquivos == 1

    # Mesmo arquivo em outro pedido do paciente -> bloqueado.
    with pytest.raises(HTTPException) as exc_identico:
        _enviar(mestre_b.id, pdf_a, "resultado_copia.pdf")
    assert exc_identico.value.status_code == 409
    assert str(mestre_a.id) in exc_identico.value.detail or (mestre_a.codigo_solicitacao or "") in exc_identico.value.detail
    assert "mesmo resultado" in exc_identico.value.detail.lower()

    # Reimpressão com apenas a data de emissão alterada -> também bloqueada.
    with pytest.raises(HTTPException) as exc_reimpresso:
        _enviar(mestre_b.id, pdf_b, "resultado_reimpresso.pdf")
    assert exc_reimpresso.value.status_code == 409

    # Nada foi salvo no segundo pedido.
    arquivos_b = db_session.exec(
        select(LabResultadoArquivo).where(LabResultadoArquivo.solicitacao_id == mestre_b.id)
    ).all()
    assert arquivos_b == []

    # Reenvio/retificação na MESMA solicitação continua permitido.
    resp_a2 = _enviar(mestre_a.id, pdf_a, "resultado_retificado.pdf")
    assert resp_a2.total_arquivos == 1
