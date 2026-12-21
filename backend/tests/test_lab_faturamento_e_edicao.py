import pytest
from datetime import date
from fastapi import HTTPException
from sqlmodel import Session, SQLModel, create_engine, select
import json

# Datas dinâmicas: o agendamento precisa estar no dia atual ou no futuro
# (regra "Dia passado: vagas encerradas") e o faturamento na competência corrente.
HOJE = date.today()
COMPETENCIA = f"{HOJE.year:04d}-{HOJE.month:02d}"

from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    ItemSolic,
    LabConferenciaAutomatica,
    LabContrato,
    LabContratoPrecoCustomizado,
    LabPedidoAjuste,
    LabResultadoArquivo,
    LabTipoMarcacaoDireta,
    LabTipoMarcacaoLaboratorio,
    Laboratorio,
    SolicitacaoMestre,
    VagaLab,
)
from app.models.tfd import Paciente
from app.models.settings import SystemSettings  # noqa: F401 (registra a tabela no metadata dos testes)
from app.models.user import User
from app.services.lab_fase6 import (
    alterar_exames_auditoria_laudo,
    alterar_paciente_auditoria_laudo,
    criar_solicitacao_mestre,
    editar_pedido_exames,
    enriquecer_mestre,
    parse_payload_ajuste,
    remover_item_solicitacao,
)
from app.services.lab_faturamento_service import (
    apurar_faturamento_competencia,
    obter_relatorio_prestador,
)


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:", echo=False)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        # Usuário analista
        u = User(
            username="admin",
            nome="Administrador",
            password_hash="hash",
            is_active=True,
            is_superuser=True,
        )
        s.add(u)

        # Paciente
        pac = Paciente(
            nome="MARIA APARECIDA DA SILVA",
            cpf="111.222.333-44",
            cns="700000000000001",
            data_nascimento=date(1980, 5, 10),
            sexo="F",
        )
        s.add(pac)

        # Laboratório
        lab = Laboratorio(nome="Laboratório Central de Guapé", ativo=True)
        s.add(lab)
        s.commit()
        s.refresh(pac)
        s.refresh(lab)

        # Procedimentos SIGTAP
        p1 = SigtapProcedimento(
            codigo="0202010473",
            descricao="HEMOGRAMA COMPLETO",
            complexidade="MC",
            instrumento="BPA-C",
            valor_sa=4.11,
            valor_sp=0.0,
            competencia=COMPETENCIA,
        )
        p2 = SigtapProcedimento(
            codigo="0202010295",
            descricao="GLICOSE",
            complexidade="MC",
            instrumento="BPA-C",
            valor_sa=1.85,
            valor_sp=0.0,
            competencia=COMPETENCIA,
        )
        p3 = SigtapProcedimento(
            codigo="0202050017",
            descricao="SUMARIO DE URINA (URINA I)",
            complexidade="MC",
            instrumento="BPA-C",
            valor_sa=3.70,
            valor_sp=0.0,
            competencia=COMPETENCIA,
        )
        s.add_all([p1, p2, p3])

        # Vagas para o dia
        dt_exame = HOJE
        vaga = VagaLab(
            laboratorio_id=lab.id,
            data=dt_exame,
            vagas_totais=20,
            vagas_ocupadas=0,
        )
        s.add(vaga)

        # Contrato ativo com preço customizado para o hemograma
        contrato = LabContrato(
            laboratorio_id=lab.id,
            numero_contrato="CT-2026/001",
            status="ativo",
            data_inicio=date(HOJE.year - 1, 1, 1),
            data_fim=date(HOJE.year + 1, 12, 31),
            valor_teto_mensal=50000.0,
        )
        s.add(contrato)
        s.commit()
        s.refresh(contrato)

        # Preço customizado do hemograma no contrato: R$ 8.50 (SUS é 4.11)
        preco_custom = LabContratoPrecoCustomizado(
            contrato_id=contrato.id,
            sigtap_id=p1.id,
            codigo_sigtap=p1.codigo,
            valor_customizado=8.50,
            vigencia_inicio=date(HOJE.year - 1, 1, 1),
            ativo=True,
            justificativa="Pactuação Municipal",
        )
        s.add(preco_custom)
        s.commit()

        yield s


def test_remover_exame_com_justificativa_laboratorio(session: Session):
    pac = session.exec(select(Paciente)).first()
    lab = session.exec(select(Laboratorio)).first()
    procs = session.exec(select(SigtapProcedimento)).all()
    dt = HOJE

    # Cria pedido com 3 exames: Hemograma, Glicose e Urina I
    mestre = criar_solicitacao_mestre(
        session,
        paciente_id=pac.id,
        data_agendada=dt,
        laboratorio_id=lab.id,
        sigtap_ids=[p.id for p in procs],
        justificativa="Controle semestral de rotina",
    )

    itens_antes = session.exec(
        select(ItemSolic).where(ItemSolic.solicitacao_id == mestre.id)
    ).all()
    assert len(itens_antes) == 3

    # Localiza o item de Urina I
    item_urina = next(it for it in itens_antes if it.sigtap_id == procs[2].id)

    # Laboratório remove exame porque paciente não colheu/trouxe urina
    res = remover_item_solicitacao(
        session,
        solicitacao_id=mestre.id,
        item_id=item_urina.id,
        justificativa="Paciente não trouxe frasco com amostra de urina no momento da coleta",
        usuario_nome="Recepção Lab Central",
    )

    # Confere se o item foi retirado do pedido
    itens_depois = session.exec(
        select(ItemSolic).where(ItemSolic.solicitacao_id == mestre.id)
    ).all()
    assert len(itens_depois) == 2
    assert all(it.sigtap_id != procs[2].id for it in itens_depois)

    # Confere se a justificativa foi registrada nas observações do pedido
    mestre_db = session.get(SolicitacaoMestre, mestre.id)
    assert "Paciente não trouxe frasco com amostra" in mestre_db.observacao_laboratorio

    # A remoção direta fica registrada como alteração aplicada do laboratório,
    # com antes/depois visíveis no próprio pedido (sem autorização da Secretaria).
    from app.models.lab_fase6 import LabPedidoAjuste
    from app.services.lab_fase6 import enriquecer_mestre, parse_payload_ajuste

    ajustes = session.exec(
        select(LabPedidoAjuste).where(LabPedidoAjuste.solicitacao_id == mestre.id)
    ).all()
    assert len(ajustes) == 1
    assert ajustes[0].status == "aplicado"
    assert ajustes[0].tipo_ajuste == "remocao_direta"
    payload = parse_payload_ajuste(ajustes[0].itens_propostos)
    assert payload["alteracoes"][0]["acao"] == "remover"
    assert payload["alteracoes"][0]["sigtap_id"] == procs[2].id
    assert {i["sigtap_id"] for i in payload["antes"]} == {p.id for p in procs}
    assert {i["sigtap_id"] for i in payload["depois"]} == {procs[0].id, procs[1].id}

    detalhe = enriquecer_mestre(session, mestre_db)
    assert len(detalhe["alteracoes_laboratorio"]) == 1
    assert detalhe["alteracoes_laboratorio"][0]["solicitado_por"] == "Recepção Lab Central"


def test_remover_ultimo_exame_do_pedido_e_bloqueado(session: Session):
    pac = session.exec(select(Paciente)).first()
    lab = session.exec(select(Laboratorio)).first()
    proc = session.exec(select(SigtapProcedimento)).first()
    dt = HOJE

    mestre = criar_solicitacao_mestre(
        session,
        paciente_id=pac.id,
        data_agendada=dt,
        laboratorio_id=lab.id,
        sigtap_ids=[proc.id],
        justificativa="Exame único do pedido",
    )
    item = session.exec(
        select(ItemSolic).where(ItemSolic.solicitacao_id == mestre.id)
    ).first()

    with pytest.raises(HTTPException) as exc:
        remover_item_solicitacao(
            session,
            solicitacao_id=mestre.id,
            item_id=item.id,
            justificativa="Paciente não colheu este exame",
            usuario_nome="Recepção Lab Central",
        )
    assert exc.value.status_code == 400
    assert "único exame" in exc.value.detail
    session.rollback()
    itens = session.exec(
        select(ItemSolic).where(ItemSolic.solicitacao_id == mestre.id)
    ).all()
    assert len(itens) == 1


def test_editar_pedido_exames_adicionar_e_remover(session: Session):
    pac = session.exec(select(Paciente)).first()
    lab = session.exec(select(Laboratorio)).first()
    p_hemo, p_glico, p_urina = session.exec(select(SigtapProcedimento)).all()
    dt = HOJE

    # Pedido original com apenas Hemograma
    mestre = criar_solicitacao_mestre(
        session,
        paciente_id=pac.id,
        data_agendada=dt,
        laboratorio_id=lab.id,
        sigtap_ids=[p_hemo.id],
        justificativa="Investigação de fadiga e anemia",
    )

    itens = session.exec(select(ItemSolic).where(ItemSolic.solicitacao_id == mestre.id)).all()
    assert len(itens) == 1

    # Operador edita pedido para trocar Hemograma por Glicose e Urina I
    editar_pedido_exames(
        session,
        solicitacao_id=mestre.id,
        itens_novos={p_glico.id: 1, p_urina.id: 2},
        justificativa="Ajuste conforme novo pedido médico apresentado",
        usuario_nome="Operador Central",
    )

    itens_editados = session.exec(
        select(ItemSolic).where(ItemSolic.solicitacao_id == mestre.id)
    ).all()
    assert len(itens_editados) == 2
    sigtap_ids_editados = {it.sigtap_id for it in itens_editados}
    assert p_glico.id in sigtap_ids_editados
    assert p_urina.id in sigtap_ids_editados
    assert p_hemo.id not in sigtap_ids_editados


def test_faturamento_dois_valores_e_somente_concluidos_com_pdf(session: Session):
    pac = session.exec(select(Paciente)).first()
    lab = session.exec(select(Laboratorio)).first()
    p_hemo, p_glico, _ = session.exec(select(SigtapProcedimento)).all()
    dt = HOJE

    # 1. Pedido 1: agendado mas AINDA NÃO RECEPCIONADO/SEM PDF
    solic_pendente = criar_solicitacao_mestre(
        session,
        paciente_id=pac.id,
        data_agendada=dt,
        laboratorio_id=lab.id,
        sigtap_ids=[p_glico.id],
        justificativa="Glicemia de jejum anual",
    )

    # 2. Pedido 2: RECEPCIONADO E CONCLUÍDO COM LAUDO PDF
    solic_concluida = criar_solicitacao_mestre(
        session,
        paciente_id=pac.id,
        data_agendada=dt,
        laboratorio_id=lab.id,
        sigtap_ids=[p_hemo.id],  # Preço Contrato: 8.50 | Preço SUS: 4.11
        justificativa="Hemograma completo pré-operatório",
    )
    solic_concluida.status = "realizado"
    solic_concluida.laudo_arquivo_id = 999  # PDF anexado
    session.add(solic_concluida)
    session.commit()

    # Relatório Oficial (Visão: concluidos)
    rel_concluidos = obter_relatorio_prestador(
        session,
        laboratorio_id=lab.id,
        competencia=COMPETENCIA,
        visao="concluidos",
    )

    # O faturamento final deve incluir APENAS a solicitação com PDF (Hemograma)
    assert rel_concluidos.total_solicitacoes == 1
    assert rel_concluidos.qtd_exames_total == 1
    # Verifica os DOIS VALORES (Contrato e SUS) no relatório oficial
    assert rel_concluidos.valor_total_contrato == 8.50
    assert rel_concluidos.valor_total_sigtap == 4.11

    # Confere os itens agrupados exibindo ambos os valores
    it = rel_concluidos.itens_agrupados[0]
    assert it.codigo_procedimento == "0202010473"
    assert it.valor_unitario_contrato == 8.50
    assert it.valor_unitario_sigtap == 4.11

    # Visão Projetada (Visão: projetado)
    rel_projetado = obter_relatorio_prestador(
        session,
        laboratorio_id=lab.id,
        competencia=COMPETENCIA,
        visao="projetado",
    )
    # Inclui ambos os pedidos agendados (Hemograma 8.50 + Glicemia 1.85 = 10.35)
    assert rel_projetado.total_solicitacoes == 2
    assert rel_projetado.qtd_exames_total == 2
    assert rel_projetado.valor_total_contrato == 10.35
    assert rel_projetado.valor_total_sigtap == round(4.11 + 1.85, 2)
    assert rel_projetado.qtd_exames_concluidos == 1
    assert rel_projetado.qtd_exames_pendentes == 1


def _novo_procedimento(session: Session, codigo: str, descricao: str, valor: float) -> SigtapProcedimento:
    proc = SigtapProcedimento(
        codigo=codigo,
        descricao=descricao,
        complexidade="MC",
        instrumento="BPA-C",
        valor_sa=valor,
        valor_sp=0.0,
        competencia=COMPETENCIA,
    )
    session.add(proc)
    session.commit()
    session.refresh(proc)
    return proc


def test_auditoria_altera_exames_mesmo_com_travas_de_lancamento(session: Session):
    """A Secretaria corrige exames do pedido já realizado sem as travas de lançamento."""
    from app.api.v1.lab_fase6 import api_alterar_exames_auditoria_laudo
    from app.schemas.lab_fase6 import LabAuditoriaAlterarExamesIn

    class UsuarioAuditor:
        is_superuser = True
        laboratorio_id = None
        nome = "Auditora Secretaria"
        telas = "lab,lab_auditoria_laudos"

    pac = session.exec(select(Paciente)).first()
    lab = session.exec(select(Laboratorio)).first()
    p_hemo, p_glico, _ = session.exec(select(SigtapProcedimento)).all()
    p_hb = _novo_procedimento(session, "0202010708", "ELETROFORESE DE HEMOGLOBINA", 4.42)

    mestre = criar_solicitacao_mestre(
        session,
        paciente_id=pac.id,
        data_agendada=HOJE,
        laboratorio_id=lab.id,
        sigtap_ids=[p_hemo.id, p_glico.id],
        justificativa="Investigação de anemia",
    )
    # Tipo de marcação restrito que NÃO autoriza este laboratório: trava de
    # novos lançamentos que não pode impedir a correção pela auditoria.
    tipo = LabTipoMarcacaoDireta(
        nome="Pré Natal Teste",
        codigo="PRE_NATAL_TESTE",
        ativo=True,
    )
    session.add(tipo)
    session.commit()
    session.refresh(tipo)
    session.add(
        LabTipoMarcacaoLaboratorio(
            tipo_marcacao_id=tipo.id,
            laboratorio_id=lab.id,
            permitido=False,
        )
    )
    mestre.tipo_marcacao_direta_id = tipo.id
    session.add(mestre)
    # Ajuste legado pendente do laboratório fica resolvido pela edição da auditoria.
    pendente = LabPedidoAjuste(
        solicitacao_id=mestre.id,
        laboratorio_id=lab.id,
        tipo_ajuste="divergencia_pedido",
        justificativa="Exame cadastrado errado",
        itens_propostos=json.dumps(
            {
                "versao": 2,
                "alteracoes": [
                    {"acao": "remover", "sigtap_id": p_glico.id, "quantidade": 0}
                ],
                "antes": [],
                "depois": [],
            },
            ensure_ascii=False,
        ),
        status="pendente",
        solicitado_por="recepcao_lab",
    )
    session.add(pendente)
    session.commit()
    session.refresh(pendente)

    res = api_alterar_exames_auditoria_laudo(
        mid=mestre.id,
        dados=LabAuditoriaAlterarExamesIn(
            itens=[
                {"sigtap_id": p_hb.id, "quantidade": 1},
                {"sigtap_id": p_glico.id, "quantidade": 1},
            ],
            justificativa="Era eletroforese de hemoglobina, não de proteínas",
        ),
        db=session,
        user=UsuarioAuditor(),
    )

    assert res["ok"] is True
    itens = {
        it.sigtap_id: it.quantidade
        for it in session.exec(
            select(ItemSolic).where(ItemSolic.solicitacao_id == mestre.id)
        ).all()
    }
    assert itens == {p_hb.id: 1, p_glico.id: 1}
    # Exame incluído pela auditoria ganha preço e vira item autorizado do pedido.
    item_hb = session.exec(
        select(ItemSolic).where(
            ItemSolic.solicitacao_id == mestre.id,
            ItemSolic.sigtap_id == p_hb.id,
        )
    ).first()
    assert item_hb.valor_unitario_aplicado > 0

    session.refresh(pendente)
    assert pendente.status == "aprovado"
    assert pendente.analisado_por == "Auditora Secretaria"

    historico = session.exec(
        select(LabPedidoAjuste).where(
            LabPedidoAjuste.solicitacao_id == mestre.id,
            LabPedidoAjuste.tipo_ajuste == "ajuste_auditoria",
        )
    ).all()
    assert len(historico) == 1
    registro = historico[0]
    assert registro.status == "aplicado"
    assert registro.solicitado_por == "Auditora Secretaria"
    payload = parse_payload_ajuste(registro.itens_propostos)
    acoes = {(a["acao"], a["sigtap_id"]) for a in payload["alteracoes"]}
    assert ("remover", p_hemo.id) in acoes
    assert ("adicionar", p_hb.id) in acoes

    db_mestre = session.get(SolicitacaoMestre, mestre.id)
    assert "[Auditoria do laudo: exames alterados" in db_mestre.observacao_laboratorio
    detalhe = enriquecer_mestre(session, db_mestre)
    assert any(
        alt["tipo_ajuste"] == "ajuste_auditoria"
        for alt in detalhe["alteracoes_laboratorio"]
    )


def test_auditoria_troca_paciente_e_registra_historico(session: Session):
    from app.api.v1.lab_fase6 import api_alterar_paciente_auditoria_laudo
    from app.schemas.lab_fase6 import LabAuditoriaAlterarPacienteIn

    class UsuarioAuditor:
        is_superuser = True
        laboratorio_id = None
        nome = "Auditor Secretaria"
        telas = "lab,lab_auditoria_laudos"

    pac = session.exec(select(Paciente)).first()
    lab = session.exec(select(Laboratorio)).first()
    p_hemo = session.exec(select(SigtapProcedimento)).first()
    outro = Paciente(
        nome="JOAO DA SILVA SOUZA",
        cpf="999.888.777-66",
        cns="700000000000099",
        data_nascimento=date(1978, 3, 2),
        sexo="M",
    )
    session.add(outro)
    session.commit()
    session.refresh(outro)

    mestre = criar_solicitacao_mestre(
        session,
        paciente_id=pac.id,
        data_agendada=HOJE,
        laboratorio_id=lab.id,
        sigtap_ids=[p_hemo.id],
        justificativa="Laudo recebido com nome divergente",
    )
    mestre.status = "em_revisao_secretaria"
    mestre.status_auditoria = "aguardando_revisao_secretaria"
    session.add(mestre)
    session.commit()
    session.refresh(mestre)

    arquivo = LabResultadoArquivo(
        solicitacao_id=mestre.id,
        paciente_id=pac.id,
        laboratorio_id=lab.id,
        nome_arquivo_original="laudo.pdf",
        nome_arquivo_sistema="laudo.pdf",
        caminho_storage="/tmp/laudo.pdf",
        sha256_hash="a" * 64,
        tamanho_bytes=100,
    )
    session.add(arquivo)
    session.commit()
    session.refresh(arquivo)

    res = api_alterar_paciente_auditoria_laudo(
        mid=mestre.id,
        dados=LabAuditoriaAlterarPacienteIn(
            paciente_id=outro.id,
            justificativa="Laudo pertence a outro paciente",
        ),
        db=session,
        user=UsuarioAuditor(),
    )

    assert res["ok"] is True
    assert res["paciente_id"] == outro.id
    assert res["paciente_nome"] == "JOAO DA SILVA SOUZA"
    session.refresh(mestre)
    session.refresh(arquivo)
    assert mestre.paciente_id == outro.id
    assert arquivo.paciente_id == outro.id
    assert "[Auditoria do laudo: paciente alterado" in mestre.observacao_laboratorio

    registro = session.exec(
        select(LabPedidoAjuste).where(
            LabPedidoAjuste.solicitacao_id == mestre.id,
            LabPedidoAjuste.tipo_ajuste == "troca_paciente",
        )
    ).first()
    assert registro is not None
    assert registro.status == "aplicado"
    payload = parse_payload_ajuste(registro.itens_propostos)
    assert payload["alteracoes"][0]["acao"] == "trocar_paciente"
    assert payload["alteracoes"][0]["paciente_anterior"]["nome"] == pac.nome
    assert payload["alteracoes"][0]["paciente_novo"]["nome"] == outro.nome

    detalhe = enriquecer_mestre(session, mestre)
    assert any(
        alt["tipo_ajuste"] == "troca_paciente"
        for alt in detalhe["alteracoes_laboratorio"]
    )


def test_faturamento_so_conta_itens_autorizados_no_pedido(session: Session):
    """Exames adicionais detectados no PDF não faturam; removidos saem; auditoria entra."""
    pac = session.exec(select(Paciente)).first()
    lab = session.exec(select(Laboratorio)).first()
    p_hemo, p_glico, _ = session.exec(select(SigtapProcedimento)).all()
    p_extra = _novo_procedimento(session, "0202010341", "DOSAGEM DE VITAMINA D", 25.0)

    # Pedido faturado: Hemograma (contrato 8.50) + Glicose (1.85). Um exame
    # adicional foi detectado no laudo apenas como informativo — não é item do
    # pedido e não pode entrar no faturamento.
    mestre = criar_solicitacao_mestre(
        session,
        paciente_id=pac.id,
        data_agendada=HOJE,
        laboratorio_id=lab.id,
        sigtap_ids=[p_hemo.id, p_glico.id],
        justificativa="Check-up",
    )
    mestre.status = "realizado"
    mestre.laudo_arquivo_id = 999
    session.add(mestre)
    session.commit()
    session.refresh(mestre)
    session.add(
        LabConferenciaAutomatica(
            solicitacao_id=mestre.id,
            arquivo_id=999,
            match_paciente_ok=True,
            status_conferencia="aprovado_automatico",
            exames_adicionais_json=json.dumps(["DOSAGEM DE VITAMINA D / 25-OH"]),
            total_adicionais=1,
        )
    )
    session.commit()

    fechamento = apurar_faturamento_competencia(session, lab.id, COMPETENCIA)
    assert fechamento.qtd_exames == 2
    assert fechamento.valor_total_apurado == round(8.50 + 1.85, 2)
    relatorio = obter_relatorio_prestador(
        session, laboratorio_id=lab.id, competencia=COMPETENCIA, visao="concluidos"
    )
    codigos = {i.codigo_procedimento for i in relatorio.itens_agrupados}
    assert codigos == {p_hemo.codigo, p_glico.codigo}
    assert p_extra.codigo not in codigos

    # A Secretaria inclui a Vitamina D pela auditoria do laudo: passa a ser item
    # autorizado do pedido e entra no faturamento; a Glicose removida sai.
    mestre.status = "em_revisao_secretaria"
    session.add(mestre)
    session.commit()
    alterar_exames_auditoria_laudo(
        session,
        solicitacao_id=mestre.id,
        itens_finais=[
            {"sigtap_id": p_hemo.id, "quantidade": 1},
            {"sigtap_id": p_extra.id, "quantidade": 1},
        ],
        justificativa="Exame solicitado no pedido físico",
        usuario_nome="Auditor Secretaria",
    )
    mestre = session.get(SolicitacaoMestre, mestre.id)
    mestre.status = "realizado"
    mestre.laudo_arquivo_id = 999
    session.add(mestre)
    session.commit()
    fechamento2 = apurar_faturamento_competencia(session, lab.id, COMPETENCIA)
    assert fechamento2.qtd_exames == 2
    # O pedido está 'realizado' e o valor novo inclui a Vitamina D (25.00);
    # o total usa o preço resolvido do procedimento incluído.
    relatorio2 = obter_relatorio_prestador(
        session, laboratorio_id=lab.id, competencia=COMPETENCIA, visao="concluidos"
    )
    codigos2 = {i.codigo_procedimento for i in relatorio2.itens_agrupados}
    assert codigos2 == {p_hemo.codigo, p_extra.codigo}
    assert p_glico.codigo not in codigos2
    assert p_extra.codigo in codigos2
