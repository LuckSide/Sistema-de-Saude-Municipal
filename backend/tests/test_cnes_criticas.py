"""Testes automatizados das Críticas Preventivas do CNES e Demonstrativo de Faturamento BPA.

Valida conformidade rigorosa com regras do SIA-SUS / DATASUS:
- Críticas de Profissionais (CNS módulo 11, CBO, Vínculo, CHS)
- Críticas de Unidades de Saúde (CNES 7 dígitos, Tipo Estabelecimento, IBGE, Resp. Técnico)
- Críticas de Procedimentos (BPA-I sem CNS, Faixa Etária SIGTAP, Sexo SIGTAP, Serviço Especializado)
- Bloqueio preventivo na exportação quando houver críticas bloqueantes e bypass com forcar=True
- Demonstrativo formal de faturamento ambulatorial consolidado e por CNES
"""

from datetime import date
import pytest
from sqlmodel import Session, SQLModel, create_engine

from app.models.cadastros_saude import Medico, UnidadeSaude, UnidadeServicoEspecializado
from app.models.lab_exames import SigtapProcedimento
from app.models.producao_ambulatorial import ProducaoAmbulatorial
from app.models.tfd import Paciente
from app.services.bpa_export_service import (
    gerar_bpa_completo_municipio,
    obter_demonstrativo_faturamento,
)
from app.services.cnes_criticas_service import auditar_criticas_bpa_competencia


@pytest.fixture
def db():
    """Banco SQLite em memória com schemas criados."""
    engine = create_engine("sqlite:///:memory:", echo=False)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def test_criticas_unidade_saude(db: Session):
    """Testa detecção de CNES inválido, falta de tipo de estabelecimento e IBGE na Unidade."""
    uni_invalida = UnidadeSaude(
        nome="Posto de Saúde Incompleto",
        cnes="123",  # Menos de 7 dígitos
        tipo_estabelecimento="",  # Ausente
        codigo_ibge="",  # Ausente
        responsavel_tecnico_cns="",  # Ausente
        ativo=True,
    )
    db.add(uni_invalida)
    db.commit()

    resultado = auditar_criticas_bpa_competencia(db, "2026-11", unidade_saude_id=uni_invalida.id)

    modulos = [c["modulo"] for c in resultado["criticas"]]
    tipos = [c["tipo"] for c in resultado["criticas"]]

    assert "UNIDADE" in modulos
    assert "BLOQUEANTE" in tipos
    assert resultado["total_bloqueantes"] >= 3
    assert resultado["bloqueia_exportacao"] is True


def test_criticas_ignora_unidade_inativa(db: Session):
    """Unidade inativa (ex.: CENTRAL DE REGULAÇÃO, sem CNES) não gera críticas
    de unidade — nem selecionada explicitamente, nem referenciada por produção."""
    uni_inativa = UnidadeSaude(
        nome="CENTRAL DE REGULAÇÃO",
        cnes="",
        tipo_estabelecimento="",
        codigo_ibge="",
        responsavel_tecnico_cns="",
        ativo=False,
    )
    db.add(uni_inativa)
    db.commit()

    # Selecionada explicitamente: nenhuma crítica de UNIDADE.
    resultado = auditar_criticas_bpa_competencia(db, "2026-11", unidade_saude_id=uni_inativa.id)
    assert [c for c in resultado["criticas"] if c["modulo"] == "UNIDADE"] == []

    # Referenciada por produção da competência (auditoria geral): idem.
    med = Medico(
        nome="Profissional Valido",
        cns="700508575563459",
        cbo_codigo="225142",
        chs_total=40,
        unidades_ids=str(uni_inativa.id),
        ativo=True,
    )
    proc = SigtapProcedimento(
        codigo="0301010072",
        descricao="CONSULTA MEDICA EM ATENCAO BASICA",
        instrumento="BPA-C",
        valor_sa=10.00,
    )
    db.add_all([med, proc])
    db.commit()
    db.add(ProducaoAmbulatorial(
        unidade_saude_id=uni_inativa.id,
        medico_id=med.id,
        procedimento_id=proc.id,
        procedimento_codigo=proc.codigo,
        procedimento_nome=proc.descricao,
        cbo_codigo=med.cbo_codigo,
        competencia="202611",
        data_atendimento=date(2026, 11, 10),
        instrumento_registro="BPA-C",
        quantidade=1,
    ))
    db.commit()

    resultado = auditar_criticas_bpa_competencia(db, "2026-11")
    mensagens = " ".join(c["mensagem"] for c in resultado["criticas"])
    assert "CENTRAL DE REGULAÇÃO" not in mensagens
    assert [c for c in resultado["criticas"] if c["modulo"] == "UNIDADE"] == []


def test_criticas_ignora_medico_solicitante_exame_lab(db: Session):
    """Médico SOLICITANTE de exame de lab não é o executante do BPA: pedidos de
    médicos externos (sem cadastro/CNS), lançados com o placeholder "Médico da
    Unidade / Responsável Técnico", não podem gerar crítica de PROFISSIONAL nem
    bloquear a exportação. Quem vai ao BPA é o RT do laboratório configurado."""
    from app.models.lab_fase6 import ItemSolic, Laboratorio, SolicitacaoMestre

    uni = UnidadeSaude(
        nome="UBS Centro Guapé",
        cnes="2146479",
        tipo_estabelecimento="02",
        codigo_ibge="312810",
        responsavel_tecnico_cns="700508575563459",
        ativo=True,
    )
    placeholder = Medico(
        nome="Médico da Unidade / Responsável Técnico",
        cns="",
        cbo_codigo="225125",
        chs_total=0,
        unidades_ids="",
        ativo=True,
    )
    solicitante_externo = Medico(
        nome="Dr. Externo Sem Cadastro",
        cns="",
        cbo_codigo="",
        chs_total=0,
        unidades_ids="",
        ativo=True,
    )
    lab = Laboratorio(nome="Laboratório Municipal", cnes="2146479", ativo=True)
    pac = Paciente(
        nome="Paciente BPA Lab",
        cpf="52998224725",
        cns="700508575563459",
        nascimento=date(1990, 5, 10),
    )
    proc = SigtapProcedimento(
        codigo="0202010473",
        descricao="DOSAGEM DE GLICOSE",
        instrumento="BPA-C",
        valor_sa=10.00,
    )
    db.add_all([uni, placeholder, solicitante_externo, lab, pac, proc])
    db.commit()
    db.refresh(lab)
    db.refresh(pac)
    db.refresh(proc)

    for i, med in enumerate([placeholder, solicitante_externo], start=1):
        solic = SolicitacaoMestre(
            codigo_solicitacao=f"SOL-LAB-{i}",
            paciente_id=pac.id,
            unidade_saude_id=uni.id,
            medico_id=med.id,
            medico_solicitante=med.nome,
            laboratorio_id=lab.id,
            data_agendada=date(2026, 11, 10),
            status="realizado",
        )
        db.add(solic)
        db.commit()
        db.refresh(solic)
        db.add(ItemSolic(solicitacao_id=solic.id, sigtap_id=proc.id, quantidade=1))
        db.commit()

    resultado = auditar_criticas_bpa_competencia(db, "2026-11")

    assert [c for c in resultado["criticas"] if c["modulo"] == "PROFISSIONAL"] == []
    assert resultado["bloqueia_exportacao"] is False

    # E os exames continuam exportados ao BPA (com o RT do lab configurado,
    # não com o solicitante) — não é preciso excluir a produção do arquivo.
    bpa = gerar_bpa_completo_municipio(db, "2026-11", unidade_saude_id=uni.id)
    assert "0202010473" in bpa["conteudo_out"]


def test_bpa_exame_lab_usa_cnes_lab_configurado(db: Session):
    """Exames de sangue saem no CNES do laboratório executante (padrão
    2172909 = Centro Diagnóstico, como no arquivo do sistema anterior),
    não no CNES da PSF solicitante."""
    from app.models.lab_fase6 import ItemSolic, Laboratorio, SolicitacaoMestre

    uni_psf = UnidadeSaude(
        nome="ESF Cidade Nova",
        cnes="2147084",
        tipo_estabelecimento="02",
        codigo_ibge="312810",
        responsavel_tecnico_cns="700508575563459",
        ativo=True,
    )
    lab = Laboratorio(nome="Laboratório Credenciado", cnes="7644892", ativo=True)
    pac = Paciente(
        nome="Paciente BPA Lab",
        cpf="52998224725",
        cns="700508575563459",
        nascimento=date(1990, 5, 10),
    )
    proc = SigtapProcedimento(
        codigo="0202010473",
        descricao="DOSAGEM DE GLICOSE",
        instrumento="BPA-C",
        valor_sa=10.00,
    )
    db.add_all([uni_psf, lab, pac, proc])
    db.commit()
    db.refresh(lab)
    db.refresh(pac)
    db.refresh(proc)

    solic = SolicitacaoMestre(
        codigo_solicitacao="SOL-CNes-LAB",
        paciente_id=pac.id,
        unidade_saude_id=uni_psf.id,
        laboratorio_id=lab.id,
        data_agendada=date(2026, 11, 10),
        status="realizado",
    )
    db.add(solic)
    db.commit()
    db.refresh(solic)
    db.add(ItemSolic(solicitacao_id=solic.id, sigtap_id=proc.id, quantidade=2))
    db.commit()

    bpa = gerar_bpa_completo_municipio(db, "2026-11")
    linhas_proc = [
        l for l in bpa["conteudo_out"].splitlines()
        if ("0202010473" in l) and l[:2] in ("02", "03")
    ]
    assert linhas_proc, bpa["conteudo_out"][:500]
    assert all(l[2:9] == "2172909" for l in linhas_proc), linhas_proc


def test_bpa_exame_lab_prefere_bpac_e_agrupa_por_idade(db: Session):
    """Exame de lab com BPA-C permitido (instrumentos_permitidos) vai como
    BPA-C consolidado por idade (como no arquivo do sistema anterior),
    mesmo com instrumento principal BPA-I — sem exigir CNS do paciente."""
    from app.models.lab_fase6 import ItemSolic, Laboratorio, SolicitacaoMestre
    from app.services.cnes_criticas_service import auditar_criticas_bpa_competencia

    uni = UnidadeSaude(
        nome="ESF Cidade Nova", cnes="2147084", tipo_estabelecimento="02",
        codigo_ibge="312810", responsavel_tecnico_cns="700508575563459", ativo=True,
    )
    lab = Laboratorio(nome="Laboratório Credenciado", cnes="7644892", ativo=True)
    proc = SigtapProcedimento(
        codigo="0202010473", descricao="DOSAGEM DE GLICOSE", instrumento="BPA-I",
        instrumentos_permitidos="BPA-C,BPA-I,RAAS", valor_sa=10.00,
    )
    db.add_all([uni, lab, proc])
    db.commit()
    db.refresh(lab)
    db.refresh(proc)

    # Pacientes SEM CNS: em BPA-C o paciente não é identificado.
    for i, nasc in enumerate([date(1996, 1, 1), date(1986, 1, 1)], start=1):  # 30 e 40 anos em 2026-11
        pac = Paciente(nome=f"Paciente Lab {i}", cpf=f"5299822472{i}", cns="", nascimento=nasc)
        db.add(pac)
        db.commit()
        db.refresh(pac)
        solic = SolicitacaoMestre(
            codigo_solicitacao=f"SOL-BPAC-{i}", paciente_id=pac.id,
            unidade_saude_id=uni.id, laboratorio_id=lab.id,
            data_agendada=date(2026, 11, 10), status="realizado",
        )
        db.add(solic)
        db.commit()
        db.refresh(solic)
        db.add(ItemSolic(solicitacao_id=solic.id, sigtap_id=proc.id, quantidade=1))
        db.commit()

    auditoria = auditar_criticas_bpa_competencia(db, "2026-11")
    assert "sem Cartão" not in " ".join(c["mensagem"] for c in auditoria["criticas"])

    bpa = gerar_bpa_completo_municipio(db, "2026-11")
    linhas = [l for l in bpa["conteudo_out"].splitlines() if "0202010473" in l and l[:2] in ("02", "03")]
    assert len(linhas) == 2, linhas
    assert all(l[:2] == "02" and l[2:9] == "2172909" for l in linhas)
    assert sorted(l[36:39] for l in linhas) == ["030", "040"]


def test_bpa_lab_somente_bpai_permanecem_bpai_e_folha_continua(db: Session):
    """Procedimento de lab só com BPA-I permitido (coleta) segue BPA-I; folhas
    são sequenciais globais por bloco de CNES (02+03 do CNES, sem salto)."""
    from app.models.lab_fase6 import ItemSolic, Laboratorio, SolicitacaoMestre

    uni = UnidadeSaude(
        nome="ESF Cidade Nova", cnes="2147084", tipo_estabelecimento="02",
        codigo_ibge="312810", responsavel_tecnico_cns="700508575563459", ativo=True,
    )
    med = Medico(
        nome="Dra. Valida", cns="700508575563459", cbo_codigo="225142",
        chs_total=40, unidades_ids=str(uni.id), ativo=True,
    )
    lab = Laboratorio(nome="Laboratório Credenciado", cnes="7644892", ativo=True)
    proc_coleta = SigtapProcedimento(
        codigo="0202031209", descricao="COLETA DE SANGUE", instrumento="BPA-I",
        instrumentos_permitidos="BPA-I,AIH", valor_sa=10.00,
    )
    proc_cons = SigtapProcedimento(
        codigo="0301010072", descricao="CONSULTA MEDICA", instrumento="BPA-I",
        instrumentos_permitidos="BPA-I", valor_sa=10.00,
    )
    pac = Paciente(
        nome="Paciente Folha", cpf="52998224725", cns="700508575563459",
        nascimento=date(1996, 1, 1), sexo="F",
    )
    db.add_all([uni, med, lab, proc_coleta, proc_cons, pac])
    db.commit()
    for obj in (med, lab, proc_coleta, proc_cons, pac):
        db.refresh(obj)

    solic = SolicitacaoMestre(
        codigo_solicitacao="SOL-COLETA", paciente_id=pac.id, unidade_saude_id=uni.id,
        laboratorio_id=lab.id, data_agendada=date(2026, 11, 10), status="realizado",
    )
    db.add(solic)
    db.commit()
    db.refresh(solic)
    db.add(ItemSolic(solicitacao_id=solic.id, sigtap_id=proc_coleta.id, quantidade=1))
    db.add(ProducaoAmbulatorial(
        unidade_saude_id=uni.id, medico_id=med.id, procedimento_id=proc_cons.id,
        procedimento_codigo=proc_cons.codigo, procedimento_nome=proc_cons.descricao,
        cbo_codigo=med.cbo_codigo, competencia="202611",
        data_atendimento=date(2026, 11, 10), instrumento_registro="BPA-I",
        quantidade=1, paciente_id=pac.id, paciente_nome=pac.nome,
        paciente_cns=pac.cns, paciente_data_nascimento=pac.nascimento,
    ))
    db.commit()

    bpa = gerar_bpa_completo_municipio(db, "2026-11")
    linhas = bpa["conteudo_out"].splitlines()[1:]
    l_coleta = [l for l in linhas if "0202031209" in l]
    l_consulta = [l for l in linhas if "0301010072" in l]
    assert len(l_coleta) == 1 and l_coleta[0][:2] == "03" and l_coleta[0][2:9] == "2172909"
    assert len(l_consulta) == 1 and l_consulta[0][:2] == "03" and l_consulta[0][2:9] == "2147084"
    # Bloco CNES 2147084 (consulta) vem antes do bloco 2172909 (coleta);
    # folha contínua: consulta é folha 001 linha 01, coleta logo em seguida.
    assert linhas.index(l_consulta[0]) < linhas.index(l_coleta[0])
    assert l_consulta[0][44:47] == "001" and l_consulta[0][47:49] == "01"
    assert l_coleta[0][44:47] == "001" and l_coleta[0][47:49] == "02"


def test_criticas_profissional_cns_cbo_chs(db: Session):
    """Testa profissional sem CNS, com CNS inválido no módulo 11, sem CBO e com CHS zerada."""
    uni = UnidadeSaude(
        nome="UBS Centro Guapé",
        cnes="2146479",
        tipo_estabelecimento="02",
        codigo_ibge="312810",
        responsavel_tecnico_cns="700508575563459",
        ativo=True,
    )
    db.add(uni)
    db.commit()

    med_invalido = Medico(
        nome="Dr. Inconsistente",
        cns="123456789012345",  # Dígito verificador inválido
        cbo_codigo="",  # Sem CBO
        chs_total=0,  # CHS zerada
        unidades_ids="",  # Sem vínculo
        ativo=True,
    )
    db.add(med_invalido)
    db.commit()

    proc = SigtapProcedimento(
        codigo="0301010072",
        descricao="CONSULTA MEDICA EM ATENCAO BASICA",
        instrumento="BPA-C",
        valor_sa=10.00,
    )
    db.add(proc)
    db.commit()

    producao = ProducaoAmbulatorial(
        unidade_saude_id=uni.id,
        medico_id=med_invalido.id,
        procedimento_id=proc.id,
        procedimento_codigo=proc.codigo,
        procedimento_nome=proc.descricao,
        cbo_codigo="",
        competencia="202611",
        data_atendimento=date(2026, 11, 10),
        instrumento_registro="BPA-C",
        quantidade=1,
    )
    db.add(producao)
    db.commit()

    resultado = auditar_criticas_bpa_competencia(db, "2026-11", unidade_saude_id=uni.id)

    mensagens = " ".join([c["mensagem"] for c in resultado["criticas"]])
    assert "dígito verificador inválido" in mensagens or "sem Cartão Nacional de Saúde" in mensagens
    assert "CBO" in mensagens
    assert resultado["total_bloqueantes"] > 0
    assert resultado["bloqueia_exportacao"] is True


def test_criticas_procedimento_bpai_sem_cns_faixa_etaria_sexo(db: Session):
    """Testa produção BPA-I sem CNS, idade fora da faixa SIGTAP e sexo incompatível."""
    uni = UnidadeSaude(
        nome="Centro de Especialidades",
        cnes="2146479",
        tipo_estabelecimento="04",
        codigo_ibge="312810",
        responsavel_tecnico_cns="700508575563459",
        ativo=True,
    )
    med = Medico(
        nome="Dra. Valida",
        cns="700508575563459",
        cbo_codigo="225142",
        chs_total=40,
        unidades_ids=str(uni.id),
        ativo=True,
    )
    db.add_all([uni, med])
    db.commit()

    # Procedimento exclusivo Feminino, idade mínima 15 e máxima 60
    proc_fem = SigtapProcedimento(
        codigo="0204030030",
        descricao="MAMOGRAFIA BILATERAL PARA RASTREAMENTO",
        instrumento="BPA-I",
        sexo="F",
        idade_min=40,
        idade_max=69,
        valor_sa=45.00,
    )
    db.add(proc_fem)
    db.commit()

    # Paciente Masculino de 10 anos sem CNS
    paciente_incompativel = Paciente(
        nome="MENINO JOAO",
        cns="",  # Sem CNS em BPA-I
        sexo="M",  # Sexo incompatível com mamografia
        nascimento=date(2016, 5, 10),  # 10 anos na data (abaixo de 40)
    )
    db.add(paciente_incompativel)
    db.commit()

    prod_bpai = ProducaoAmbulatorial(
        unidade_saude_id=uni.id,
        medico_id=med.id,
        procedimento_id=proc_fem.id,
        procedimento_codigo=proc_fem.codigo,
        procedimento_nome=proc_fem.descricao,
        cbo_codigo=med.cbo_codigo,
        competencia="202611",
        data_atendimento=date(2026, 11, 15),
        instrumento_registro="BPA-I",
        quantidade=1,
        paciente_id=paciente_incompativel.id,
        paciente_nome=paciente_incompativel.nome,
        paciente_cns=paciente_incompativel.cns,
        paciente_sexo=paciente_incompativel.sexo,
        paciente_data_nascimento=paciente_incompativel.nascimento,
    )
    db.add(prod_bpai)
    db.commit()

    resultado = auditar_criticas_bpa_competencia(db, "2026-11", unidade_saude_id=uni.id)

    mensagens = " ".join([c["mensagem"] for c in resultado["criticas"]])
    assert "sem Cartão SUS (CNS)" in mensagens or "sem CNS" in mensagens
    assert "abaixo da idade mínima permitida" in mensagens
    assert "exclusivo para o sexo Feminino" in mensagens
    assert resultado["total_bloqueantes"] >= 3


def test_bloqueio_exportacao_e_bypass_com_forcar(db: Session):
    """Verifica que críticas bloqueantes impedem a exportação com forcar=False e liberam com forcar=True."""
    uni = UnidadeSaude(nome="Unidade Sem CNES", cnes="000", tipo_estabelecimento="", ativo=True)
    db.add(uni)
    db.commit()

    # Com verificar_criticas=True e forcar=False: deve lançar ValueError
    with pytest.raises(ValueError) as excinfo:
        gerar_bpa_completo_municipio(
            db,
            "2026-11",
            unidade_saude_id=uni.id,
            forcar=False,
            verificar_criticas=True,
        )
    assert "Exportação BPA bloqueada" in str(excinfo.value)

    # Com forcar=True: deve gerar o arquivo sem erros
    res_forcado = gerar_bpa_completo_municipio(
        db,
        "2026-11",
        unidade_saude_id=uni.id,
        forcar=True,
        verificar_criticas=True,
    )
    assert res_forcado["total_linhas"] >= 1
    assert "PA312810" in res_forcado["arquivo_nome_out"]


def test_demonstrativo_faturamento_por_cnes_e_geral(db: Session):
    """Verifica agregação do Demonstrativo de Faturamento ambulatorial e por CNES."""
    uni1 = UnidadeSaude(nome="UBS Centro", cnes="2146479", ativo=True)
    uni2 = UnidadeSaude(nome="ESF Rural", cnes="2146487", ativo=True)
    db.add_all([uni1, uni2])
    db.commit()

    proc1 = SigtapProcedimento(
        codigo="0301010072",
        descricao="CONSULTA MEDICA EM ATENCAO BASICA",
        instrumento="BPA-C",
        valor_sa=10.00,
        valor_sh=0.0,
    )
    proc2 = SigtapProcedimento(
        codigo="0301060061",
        descricao="ATENDIMENTO DE URGENCIA COM OBSERVACAO",
        instrumento="BPA-C",
        valor_sa=25.50,
        valor_sh=5.0,
    )
    db.add_all([proc1, proc2])
    db.commit()

    p1 = ProducaoAmbulatorial(
        unidade_saude_id=uni1.id,
        medico_id=1,
        procedimento_id=proc1.id,
        procedimento_codigo=proc1.codigo,
        procedimento_nome=proc1.descricao,
        cbo_codigo="225142",
        competencia="202611",
        data_atendimento=date(2026, 11, 5),
        instrumento_registro="BPA-C",
        quantidade=10,
        valor_unitario=10.00,
        valor_total=100.00,
    )
    p2 = ProducaoAmbulatorial(
        unidade_saude_id=uni2.id,
        medico_id=1,
        procedimento_id=proc2.id,
        procedimento_codigo=proc2.codigo,
        procedimento_nome=proc2.descricao,
        cbo_codigo="225142",
        competencia="202611",
        data_atendimento=date(2026, 11, 8),
        instrumento_registro="BPA-C",
        quantidade=4,
        valor_unitario=25.50,
        valor_total=102.00,
    )
    db.add_all([p1, p2])
    db.commit()

    demonstrativo = obter_demonstrativo_faturamento(db, "2026-11")

    assert demonstrativo["competencia"] == "2026-11"
    assert demonstrativo["quantidade_total_geral"] == 14
    assert demonstrativo["valor_total_ambulatorial"] == 202.00
    assert len(demonstrativo["por_cnes"]) == 2

    # Testando filtro de unidade específica
    dem_uni1 = obter_demonstrativo_faturamento(db, "2026-11", unidade_saude_id=uni1.id)
    assert dem_uni1["quantidade_total_geral"] == 10
    assert dem_uni1["valor_total_ambulatorial"] == 100.00


def test_faixa_etaria_sigtap_normaliza_sentinela_999():
    """999 no SIGTAP significa 'não se aplica', não uma idade de 999 anos."""
    from app.services.sigtap_faixa_etaria import faixa_etaria_sigtap_anos

    assert faixa_etaria_sigtap_anos(999, 999) == (0, 0)
    assert faixa_etaria_sigtap_anos(40, 69) == (40, 69)
    assert faixa_etaria_sigtap_anos(0, 131) == (0, 131)
    assert faixa_etaria_sigtap_anos(0, 2400) == (0, 200)


def test_criticas_bpac_sem_paciente_e_procedimento_999_nao_bloqueiam(db: Session):
    """Lançamento consolidado (BPA-C) sem paciente não tem idade a validar.

    Caso real: INSPEÇÃO SANITÁRIA EM SAÚDE DO TRABALHADOR (0102020035) tem
    idade_min/idade_max = 999 (não se aplica no SIGTAP). O BPA-C não identifica
    paciente, então a auditoria não pode acusar "Paciente Não Identificado com
    0 ano(s), abaixo da idade mínima de 999 anos".
    """
    unidade = UnidadeSaude(
        nome="Secretaria Municipal de Saude",
        cnes="6487882",
        tipo_estabelecimento="01",
        codigo_ibge="312810",
        responsavel_tecnico_cns="700508575563459",
        ativo=True,
    )
    medico = Medico(
        nome="Biomédico Vigilância",
        cns="700508575563459",
        cbo_codigo="221205",
        chs_total=40,
        ativo=True,
    )
    db.add_all([unidade, medico])
    db.flush()
    medico.unidades_ids = str(unidade.id)

    proc_sem_idade = SigtapProcedimento(
        codigo="0102020035",
        descricao="INSPEÇÃO SANITÁRIA EM SAÚDE DO TRABALHADOR",
        instrumento="BPA-C",
        instrumentos_permitidos="BPA-C",
        idade_min=999,
        idade_max=999,
        valor_sa=1.00,
    )
    proc_com_idade = SigtapProcedimento(
        codigo="0204030030",
        descricao="MAMOGRAFIA",
        instrumento="BPA-C",
        instrumentos_permitidos="BPA-C",
        idade_min=40,
        idade_max=69,
        valor_sa=45.00,
    )
    db.add_all([proc_sem_idade, proc_com_idade])
    db.commit()

    for proc, qtd in ((proc_sem_idade, 3), (proc_com_idade, 1)):
        db.add(
            ProducaoAmbulatorial(
                unidade_saude_id=unidade.id,
                medico_id=medico.id,
                procedimento_id=proc.id,
                procedimento_codigo=proc.codigo,
                procedimento_nome=proc.descricao,
                cbo_codigo=medico.cbo_codigo,
                competencia="202612",
                data_atendimento=date(2026, 12, 10),
                instrumento_registro="BPA-C",
                quantidade=qtd,
            )
        )
    db.commit()

    resultado = auditar_criticas_bpa_competencia(
        db, "2026-12", unidade_saude_id=unidade.id
    )
    mensagens = " ".join(c["mensagem"] for c in resultado["criticas"])
    assert "idade mínima" not in mensagens
    assert "idade máxima" not in mensagens
    assert "Paciente Não Identificado" not in mensagens


def test_criticas_bpac_com_nascimento_mantem_validacao_de_idade(db: Session):
    """Com data de nascimento conhecida, a faixa etária do SIGTAP continua valendo."""
    unidade = UnidadeSaude(
        nome="Centro de Especialidades",
        cnes="2146479",
        tipo_estabelecimento="04",
        codigo_ibge="312810",
        responsavel_tecnico_cns="700508575563459",
        ativo=True,
    )
    medico = Medico(
        nome="Dra. Valida",
        cns="700508575563459",
        cbo_codigo="225142",
        chs_total=40,
        ativo=True,
    )
    db.add_all([unidade, medico])
    db.flush()
    medico.unidades_ids = str(unidade.id)

    proc = SigtapProcedimento(
        codigo="0204030030",
        descricao="MAMOGRAFIA",
        instrumento="BPA-C",
        instrumentos_permitidos="BPA-C",
        idade_min=40,
        idade_max=69,
        valor_sa=45.00,
    )
    db.add(proc)
    db.commit()
    db.add(
        ProducaoAmbulatorial(
            unidade_saude_id=unidade.id,
            medico_id=medico.id,
            procedimento_id=proc.id,
            procedimento_codigo=proc.codigo,
            procedimento_nome=proc.descricao,
            cbo_codigo=medico.cbo_codigo,
            competencia="202612",
            data_atendimento=date(2026, 12, 10),
            instrumento_registro="BPA-C",
            quantidade=1,
            paciente_nome="Maria da Silva",
            paciente_data_nascimento=date(2020, 1, 1),
        )
    )
    db.commit()

    resultado = auditar_criticas_bpa_competencia(
        db, "2026-12", unidade_saude_id=unidade.id
    )
    mensagens = " ".join(c["mensagem"] for c in resultado["criticas"])
    assert "abaixo da idade mínima permitida (40 anos)" in mensagens


def test_producao_procedimento_999_aceita_bpa_c_sem_faixa_etaria(db: Session):
    """O lançamento de procedimento com 999 (não se aplica) não pode ser recusado."""
    from app.services.producao_service import validar_e_preparar_dados_producao

    unidade = UnidadeSaude(
        nome="Secretaria Municipal de Saude",
        cnes="6487882",
        tipo_estabelecimento="01",
        codigo_ibge="312810",
        responsavel_tecnico_cns="700508575563459",
        ativo=True,
    )
    medico = Medico(
        nome="Biomédico Vigilância",
        cns="700508575563459",
        cbo_codigo="221205",
        chs_total=40,
        ativo=True,
    )
    db.add_all([unidade, medico])
    db.flush()
    medico.unidades_ids = str(unidade.id)

    proc = SigtapProcedimento(
        codigo="0102020035",
        descricao="INSPEÇÃO SANITÁRIA EM SAÚDE DO TRABALHADOR",
        instrumento="BPA-C",
        instrumentos_permitidos="BPA-C",
        idade_min=999,
        idade_max=999,
        exige_idade_bpa=True,
        valor_sa=1.00,
    )
    db.add(proc)
    db.commit()

    preparado = validar_e_preparar_dados_producao(
        db,
        {
            "medico_id": medico.id,
            "unidade_saude_id": unidade.id,
            "procedimento_id": proc.id,
            "procedimento_codigo": proc.codigo,
            "cbo_codigo": medico.cbo_codigo,
            "data_atendimento": date(2026, 12, 10),
            "competencia": "202612",
            "instrumento_registro": "BPA-C",
            "quantidade": 3,
            "idade_paciente_informada": 35,
        },
    )
    assert preparado["instrumento_registro"] == "BPA-C"
    assert preparado["quantidade"] == 3
