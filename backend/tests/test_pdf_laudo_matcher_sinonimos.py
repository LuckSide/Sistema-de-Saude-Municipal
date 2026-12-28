"""Testes do dicionário de nomenclaturas reais dos laudos laboratoriais.

Os casos abaixo reproduzem títulos encontrados nos laudos da rede (Labcon,
Hermes Pardini/Ferreira e Oliveira e MedLabor) e as descrições do SIGTAP
usadas nos pedidos, garantindo que o match automático reconheça as variações.
"""

from types import SimpleNamespace

import pytest

from app.services.pdf_laudo_matcher import verificar_procedimentos_laudo


def _rodar(descricao: str, texto: str) -> dict:
    proc = SimpleNamespace(id=1, descricao=descricao, codigo="0202010120")
    item = SimpleNamespace(sigtap_id=1)
    return verificar_procedimentos_laudo(texto, [item], {1: proc})


@pytest.mark.parametrize(
    ("descricao", "texto"),
    [
        (
            "DOSAGEM DE HEMOGLOBINA GLICOSILADA",
            "HEMOGLOBINA GLICOSILADA\nRESULTADO: HEMOGLOBINA GLICADA (A1C): 6,2 %",
        ),
        (
            "TESTE NÃO TREPONEMICO P/ DETECÇÃO DE SIFILIS EM GESTANTES",
            "VDRL - Lues\nRESULTADO: NAO REAGENTE",
        ),
        (
            "PESQUISA DE ANTICORPOS IGG ANTITOXOPLASMA",
            "TOXOPLASMOSE IgG, ANTICORPOS\nRESULTADO: REAGENTE",
        ),
        (
            "PESQUISA DE ANTICORPOS IGM ANTITOXOPLASMA",
            "TOXOPLASMOSE IgM, ANTICORPOS\nRESULTADO: NAO REAGENTE",
        ),
        (
            "PESQUISA DE ANTICORPOS IGG ANTICITOMEGALOVIRUS",
            "CITOMEGALOVÍRUS IgG, ANTICORPOS\nRESULTADO: REAGENTE",
        ),
        (
            "ANALISE DE CARACTERES FISICOS, ELEMENTOS E SEDIMENTO DA URINA",
            "URINA TIPO I\nMaterial: Urina\nResultado\nExame Fisico",
        ),
        (
            "ANALISE DE CARACTERES FISICOS, ELEMENTOS E SEDIMENTO DA URINA",
            "URINA ROTINA (EAS)\nMaterial biológico: Urina",
        ),
        (
            "CULTURA DE BACTÉRIAS P/ IDENTIFICAÇÃO",
            "Urocultura - Cultura Urina\nMaterial biológico: Urina",
        ),
        (
            "ANTIBIOGRAMA C/ CONCENTRACAO INIBITORIA MINIMA",
            "Antibiograma\nRESULTADO: sensível",
        ),
        (
            "PESQUISA DE FATOR RH (INCLUI D FRACO)",
            "Fator Rh\nFator Rho (D)....................................... Positivo",
        ),
        (
            "DETERMINACAO DIRETA E REVERSA DE GRUPO ABO",
            "Grupo Sanguíneo\nGrupo Sanguíneo................................ A",
        ),
        (
            "TESTE INDIRETO DE ANTIGLOBULINA HUMANA (TIA)",
            "COOMBS INDIRETO - ANTICORPOS IRREGULARES PESQUISA\nRESULTADO: NEGATIVO",
        ),
        (
            "ELETROFORESE DE HEMOGLOBINA",
            "ELETROFORESE DE HEMOGLOBINA\nRESULTADO: padrão normal",
        ),
        (
            "BACTERIOSCOPIA (GRAM)",
            "BACTERIOSCOPICO\nData Coleta: 10/12/2026 às 13:11:52\n"
            "Bacterioscopico: Cocos gram (+).",
        ),
        (
            "DOSAGEM DE PROTEINA C REATIVA",
            "PCR ULTRA SENSIVEL\nData Coleta: 10/12/2026 às 07:01:14\n"
            "RESULTADO: 0,74 mg/L",
        ),
        (
            "DOSAGEM DE MICROALBUMINA NA URINA",
            "MICROALBUMINURIA - AMOSTRA ISOLADA\nData Coleta: 11/12/2026 às 07:03:16\n"
            "MICROALBUMINÚRIA\nRESULTADO: 25,7 mcg/mg creatinina",
        ),
        (
            "DOSAGEM DE CREATINOFOSFOQUINASE (CPK)",
            "CREATINO FOSFOQUINASE-CPK\nData Coleta: 04/12/2026 às 07:16:06\n"
            "RESULTADO: 90 U/L",
        ),
        (
            "ELETROFORESE DE PROTEINAS",
            "PROTEINOGRAMA\nRESULTADO: Albumina 4,2 g/dL\nGamaglobulina 1,2 g/dL",
        ),
        (
            "ELETROFORESE DE PROTEINAS",
            "ELETROFORESE DE PROTEINAS SERICAS\nRESULTADO: padrão policlonal",
        ),
        (
            "ELETROFORESE DE LIPOPROTEINAS",
            "ELETROFORESE DE LIPOPROTEINAS\nRESULTADO: perfil normal",
        ),
        (
            "DOSAGEM DE LIPOPROTEINA A",
            "LIPOPROTEINA A - Lp(a)\nData Coleta: 04/12/2026\nRESULTADO: 18 mg/dL",
        ),
        (
            "DOSAGEM DE BILIRRUBINA TOTAL E FRACOES",
            "Bilirrubinas\nBilirrubina Total ... 0,40 mg/dL\nBilirrubina Direta ... 0,10 mg/dL",
        ),
        (
            "DOSAGEM DE PROTEINAS (URINA DE 24 HORAS)",
            "PROTEÍNAS - DOSAGEM\nMATERIAL - URINA DE 24 HORAS\nRESULTADO: 174 mg/24h",
        ),
        (
            "DOSAGEM DE PROTEINAS TOTAIS",
            "Proteínas Totais ... 6,40 g/dL\nRESULTADO",
        ),
        (
            "DOSAGEM DE GAMA-GLUTAMIL-TRANSFERASE (GAMA GT)",
            "GAMA-GLUTAMILTRANSFERASE - GGT\nRESULTADO: 40 U/L",
        ),
        (
            "DOSAGEM DE CALCIO",
            "CALCIO..............: 8,9 mg/dL",
        ),
        (
            "DOSAGEM DE MAGNESIO",
            "MAGNESIO..............: 1,9 mg/dL",
        ),
        (
            "PESQUISA LABORATORIAL DE ANTICORPOS ANTI-HTLV-1 + HTLV-2 EM GESTANTE",
            "HTLV I E II, ANTICORPOS ANTI - PESQUISA\nRESULTADO",
        ),
        (
            "DETERMINACAO DE CURVA GLICEMICA (2 DOSAGENS)",
            "CURVA DE TOLERANCIA A GLICOSE\n"
            "Glicose Jejum ... 89 mg/dL\n"
            "Glicose 60 min ... 142 mg/dL\n"
            "Glicose 120 min ... 110 mg/dL\n"
            "RESULTADO",
        ),
        # --- Títulos dos laudos anexados (Labcon, Hermes Pardini, MedLabor) ---
        (
            "DOSAGEM DE GONADOTROFINA CORIONICA HUMANA (HCG, BETA HCG)",
            "Beta HCG - Qualitativo (Soro)\n"
            "Material biológico: Soro Método: Imunocromatografia\n"
            "Resultado: Negativo",
        ),
        (
            "DOSAGEM DE HORMONIO FOLICULO-ESTIMULANTE (FSH)",
            "HORMÔNIO FOLÍCULO ESTIMULANTE - FSH\n"
            "MÉTODO: QUIMIOLUMINESCÊNCIA\nRESULTADO: 4,64 mUI/mL",
        ),
        (
            "DOSAGEM DE HORMONIO LUTEINIZANTE (LH)",
            "HORMÔNIO LUTEINIZANTE - LH\n"
            "MÉTODO: QUIMIOLUMINESCÊNCIA\nRESULTADO: 5,02 mUI/mL",
        ),
        (
            "DOSAGEM DE ESTRADIOL",
            "ESTRADIOL, 17 BETA\n"
            "MÉTODO: QUIMIOLUMINESCÊNCIA\nRESULTADO: 39,4 pg/mL",
        ),
        (
            "DOSAGEM DE PROLACTINA",
            "PROLACTINA\nMÉTODO: QUIMIOLUMINESCÊNCIA\nRESULTADO: 9,7 ng/mL",
        ),
        (
            "DOSAGEM DE TESTOSTERONA LIVRE",
            "TESTOSTERONA LIVRE CALCULADA\n"
            "GLOBULINA LIGADORA DE HORMÔNIOS SEXUAIS - SHBG\nRESULTADO: 13,5 nmol/L\n"
            "TESTOSTERONA TOTAL\nRESULTADO: 31 ng/dL\n"
            "TESTOSTERONA LIVRE CALCULADA\nRESULTADO: 0,85 ng/dL",
        ),
        (
            "DOSAGEM DE TESTOSTERONA",
            "TESTOSTERONA LIVRE CALCULADA\n"
            "GLOBULINA LIGADORA DE HORMÔNIOS SEXUAIS - SHBG\nRESULTADO: 13,5 nmol/L\n"
            "TESTOSTERONA TOTAL\nRESULTADO: 31 ng/dL",
        ),
        (
            "DOSAGEM DE GLOBULINA LIGADORA DE HORMONIOS SEXUAIS (SHBG)",
            "GLOBULINA LIGADORA DE HORMÔNIOS SEXUAIS - SHBG\n"
            "RESULTADO: 13,5 nmol/L",
        ),
        (
            "DOSAGEM DE GLOBULINA LIGADORA DE HORMONIOS SEXUAIS (SHBG)",
            "SHBG\nRESULTADO: 13,5 nmol/L",
        ),
        (
            "PESQUISA DE ANTIGENO CARCINOEMBRIONARIO (CEA)",
            "CEA\nMÉTODO: QUIMIOLUMINESCÊNCIA (SIEMENS)\nRESULTADO: 1,0 ng/mL",
        ),
        (
            "DOSAGEM DE CA 15-3",
            "CA 15-3\nMÉTODO: QUIMIOLUMINESCÊNCIA (SIEMENS)\nRESULTADO: 19,8 U/mL",
        ),
        (
            "TEMPO E ATIVIDADE DA PROTROMBINA",
            "TAP - Tempo de Atividade da Protrombina\n"
            "RNI ..... 1,07\nAtividade de Protrombina ..... 93 %\n"
            "Tempo de Atividade de Protrombina ..... 13,6 Segundos",
        ),
        (
            "TEMPO E ATIVIDADE DA PROTROMBINA",
            "TEMPO DE PROTROMBINA\n"
            "PROTROMBINA (CLIENTE): 14,0 seg.\nATIVIDADE DE PROTROMBINA: 75 %\n"
            "RELAÇÃO PADRÃO INTERNACIONAL (INR): 1,18",
        ),
        (
            "DETERMINACAO DO TEMPO DE TROMBOPLASTINA PARCIAL ATIVADA (TTPA)",
            "TEMPO DE TROMBOPLASTINA P. ATIVADA\nResultado: 26 seg\n"
            "Valor de referencia: 25 a 38 segundos",
        ),
        (
            "DOSAGEM DE COLESTEROL NAO HDL",
            "LIPIDOGRAMA\nCOLESTEROL NÃO - HDL\nResultado: 150,0 mg/dL",
        ),
        (
            "DOSAGEM DE VLDL COLESTEROL",
            "LIPIDOGRAMA\nVLDL - COLESTEROL\nResultado: 34,1 mg/dL",
        ),
        (
            "DOSAGEM DE GLICOSE",
            "GLICOSE JEJUM\nResultado: 100 mg/dL\nVALOR DE REFERÊNCIA: 70 - 99 mg/dL",
        ),
        # --- Títulos dos laudos 148768/148823 (Medlabor) e 148955/148962/149025
        # (Labcon + Hermes Pardini) ---
        (
            "PESQUISA DE ANTICORPOS IGG CONTRA O VIRUS DA RUBEOLA",
            "RUBEOLA IgG\nRESULTADO.........: 21,2 UI/ml\nVALOR DE REFERÊNCIA:",
        ),
        (
            "PESQUISA DE ANTICORPOS IGM CONTRA O VIRUS DA RUBEOLA",
            "RUBÉOLA IgM, ANTICORPOS ANTI\nRESULTADO: ÍNDICE 0,13\nVALOR DE REFERÊNCIA:",
        ),
        (
            "PESQUISA DE ANTICORPOS ANTI-HCV",
            "HCV, ANTI\nMATERIAL: SORO MÉTODO: IMUNOCROMATOGRAFIA\n"
            "RESULTADO........: NEGATIVO.\nVALOR DE REFERÊNCIA: NEGATIVO.",
        ),
        (
            "DOSAGEM DE PEPTIDEO NATRIURETICO TIPO B (BNP)",
            "BNP - PEPTÍDEO NATRIURÉTICO TIPO\nData Coleta: 04/12/2026 às 07:16:09\n"
            "MATERIAL: SORO MÉTODO: ELETROQUIMIOLUMINESCÊNCIA\nRESULTADO: 52 pg/mL",
        ),
        (
            "DOSAGEM DE LACTATO DESIDROGENASE",
            "LDH - Lactato Desidrogenase\nRESULTADO: 251,30 U/L\nValores Referenciais",
        ),
        (
            # Nome oficial do SIGTAP (02.02.01.036-8) para a mesma LDH.
            "DOSAGEM DE DESIDROGENASE LATICA",
            "LDH - Lactato Desidrogenase\nData de Coleta....................... 14/12/2026 07:34\n"
            "RESULTADO: 251,30 U/L\nValores Referenciais Adulto: 200- 480",
        ),
        (
            "PESQUISA DE ANTICORPOS CONTRA ANTIGENO DE SUPERFICIE DO VIRUS DA HEPATITE B (ANTI-HBS)",
            "ANTI-HBs\nRESULTADO: 15,0 mUI/mL\nVALOR DE REFERÊNCIA:",
        ),
        (
            "PESQUISA DE ANTICORPOS ANTI-HTLV-1 + HTLV-2 PARA POPULAÇÃO GERAL (EXCETO GESTANTE, PARCEIRO OU PARCERIA)",
            "HTLV I E II, ANTICORPOS ANTI - PESQ\nRESULTADO: NÃO REAGENTE",
        ),
    ],
)
def test_reconhece_nomenclaturas_reais_dos_laudos(descricao: str, texto: str):
    resultado = _rodar(descricao, texto)

    assert resultado["exames_faltantes"] == []
    assert resultado["exames_encontrados"] == [descricao]
    assert resultado["exames_solicitados_match"][0]["termo_identificado"]


def test_glicose_nao_casa_com_glicemia_media_estimada_da_hba1c():
    """A "glicemia média estimada" do laudo de HbA1c não é dosagem de glicose."""
    texto = (
        "HEMOGLOBINA GLICOSILADA\n"
        "RESULTADO: HEMOGLOBINA GLICADA (A1C): 5,1 %\n"
        "GLICEMIA MEDIA ESTIMADA RESULTADO: 99,7 mg/dL"
    )

    resultado = _rodar("DOSAGEM DE GLICOSE", texto)

    assert resultado["exames_faltantes"] == ["DOSAGEM DE GLICOSE"]
    assert "DOSAGEM DE HEMOGLOBINA GLICADA (HBA1C)" in resultado["exames_adicionais"]


def test_testosterona_total_nao_casa_com_testosterona_livre_apenas():
    texto = "TESTOSTERONA LIVRE CALCULADA\nRESULTADO: 0,85 ng/dL"

    resultado = _rodar("DOSAGEM DE TESTOSTERONA", texto)

    assert resultado["exames_faltantes"] == ["DOSAGEM DE TESTOSTERONA"]


def test_beta_hcg_extra_e_listado_como_adicional():
    texto = (
        "GLICOSE JEJUM\nRESULTADO: 92 mg/dL\n"
        "Beta HCG - Qualitativo (Soro)\n"
        "Material biológico: Soro Método: Imunocromatografia\n"
        "Resultado: Negativo"
    )

    resultado = _rodar("DOSAGEM DE GLICOSE", texto)

    assert resultado["exames_faltantes"] == []
    assert "DOSAGEM DE BETA-HCG (HCG)" in resultado["exames_adicionais"]


def test_sorologia_igg_nao_casa_com_pagina_igm():
    texto = "TOXOPLASMOSE IgM, ANTICORPOS\nRESULTADO: NAO REAGENTE"

    resultado = _rodar("PESQUISA DE ANTICORPOS IGG ANTITOXOPLASMA", texto)

    assert resultado["exames_faltantes"] == ["PESQUISA DE ANTICORPOS IGG ANTITOXOPLASMA"]


def test_rubeola_igg_nao_casa_com_pagina_igm():
    texto = (
        "RUBEOLA IgM\nRESULTADO: ÍNDICE........: 0,19\n"
        "VALOR DE REFERÊNCIA: NEGATIVO : INDICE MENOR QUE 1,20"
    )

    resultado = _rodar("PESQUISA DE ANTICORPOS IGG CONTRA O VIRUS DA RUBEOLA", texto)

    assert resultado["exames_faltantes"] == [
        "PESQUISA DE ANTICORPOS IGG CONTRA O VIRUS DA RUBEOLA"
    ]


def test_anti_hbs_nao_casa_com_pagina_hbsag():
    """HBsAg e anti-HBs são exames distintos; a página HBsAg não supre o anti-HBs."""
    texto = "HBsAg\nRESULTADO........: NEGATIVO.\nVALOR DE REFERÊNCIA: NEGATIVO."

    resultado = _rodar(
        "PESQUISA DE ANTICORPOS CONTRA ANTIGENO DE SUPERFICIE DO VIRUS DA HEPATITE B (ANTI-HBS)",
        texto,
    )

    assert resultado["exames_faltantes"] == [
        "PESQUISA DE ANTICORPOS CONTRA ANTIGENO DE SUPERFICIE DO VIRUS DA HEPATITE B (ANTI-HBS)"
    ]
    assert "PESQUISA DE ANTICORPOS ANTI-HBS" not in resultado["exames_adicionais"]


def test_ldh_fora_do_pedido_e_listado_como_adicional():
    texto = (
        "GLICOSE\nRESULTADO: 90 mg/dL\n"
        "LDH - Lactato Desidrogenase\nRESULTADO: 251,30 U/L"
    )

    resultado = _rodar("DOSAGEM DE GLICOSE", texto)

    assert resultado["exames_faltantes"] == []
    assert "DOSAGEM DE DESIDROGENASE LATICA (LDH)" in resultado["exames_adicionais"]


def test_dosagem_de_lactato_nao_casa_com_ldh():
    """Dosagem de lactato (o substrato) é exame distinto da lactato desidrogenase."""
    texto = "LDH - Lactato Desidrogenase\nRESULTADO: 251,30 U/L"

    resultado = _rodar("DOSAGEM DE LACTATO", texto)

    assert resultado["exames_faltantes"] == ["DOSAGEM DE LACTATO"]


def test_exame_pedido_nao_e_listado_como_adicional():
    texto = "VDRL - Lues\nRESULTADO: NAO REAGENTE"

    resultado = _rodar(
        "TESTE NÃO TREPONEMICO P/ DETECÇÃO DE SIFILIS EM GESTANTES", texto
    )

    assert resultado["exames_adicionais"] == []


def test_exame_particular_fora_do_pedido_e_listado_como_adicional():
    texto = (
        "GLICOSE JEJUM\nRESULTADO: 92 mg/dL\n"
        "VITAMINA D - 25 HIDROXI\nRESULTADO: 26,0 ng/mL"
    )

    resultado = _rodar("DOSAGEM DE GLICOSE", texto)

    assert resultado["exames_faltantes"] == []
    assert "DOSAGEM DE VITAMINA D / 25-OH" in resultado["exames_adicionais"]


def test_curva_tolerancia_glicose_reconhecida_pelo_titulo():
    """O laudo usa "Curva de Tolerância a Glicose" para a curva glicêmica."""

    resultado = _rodar(
        "DETERMINACAO DE CURVA GLICEMICA (2 DOSAGENS)",
        "Curva de Tolerância à Glicose\nRESULTADO",
    )

    assert resultado["exames_faltantes"] == []
    termo = resultado["exames_solicitados_match"][0]["termo_identificado"]
    assert "TOLERANCIA" in termo


def test_descricao_desconhecida_usa_fallback_literal():
    descricao = "DOSAGEM DE POTASSIO"
    texto = "POTASSIO..............: 4,1 mEq/L"

    resultado = _rodar(descricao, texto)

    assert resultado["exames_faltantes"] == []


def test_antibiograma_atendido_por_cultura_negativa():
    texto = (
        "Urocultura - Cultura Urina\n"
        "Material biológico: Urina\n"
        "Cultura.................................................. Negativa"
    )

    resultado = _rodar("ANTIBIOGRAMA C/ CONCENTRACAO INIBITORIA MINIMA", texto)

    assert resultado["exames_faltantes"] == []
    termo = resultado["exames_solicitados_match"][0]["termo_identificado"]
    assert "CULTURA NEGATIVA" in termo


def test_antibiograma_sem_cultura_negativa_continua_faltante():
    texto = "Urocultura - Cultura Urina\nCultura ... Positiva (Escherichia coli)"

    resultado = _rodar("ANTIBIOGRAMA C/ CONCENTRACAO INIBITORIA MINIMA", texto)

    assert resultado["exames_faltantes"] == [
        "ANTIBIOGRAMA C/ CONCENTRACAO INIBITORIA MINIMA"
    ]


def _conferencia_completa(monkeypatch, texto: str, descricao: str) -> dict:
    from app.services import pdf_laudo_matcher as matcher

    monkeypatch.setattr(matcher, "extrair_texto_pdf", lambda _pdf: texto)
    proc = SimpleNamespace(id=1, descricao=descricao, codigo="")
    paciente = SimpleNamespace(nome="JOSE APARECIDO DE OLIVEIRA", cpf="", cns="")
    return matcher.executar_conferencia_completa(
        b"%PDF-fake", paciente, [SimpleNamespace(sigtap_id=1)], {1: proc}
    )


def test_exame_particular_nao_bloqueia_aprovacao_automatica(monkeypatch):
    texto = (
        "Paciente: JOSE APARECIDO DE OLIVEIRA\n"
        "GLICOSE JEJUM\nRESULTADO: 92 mg/dL\n"
        "VITAMINA D - 25 HIDROXI\nRESULTADO: 26,0 ng/mL"
    )

    resultado = _conferencia_completa(monkeypatch, texto, "DOSAGEM DE GLICOSE")

    assert resultado["exames_faltantes"] == []
    assert resultado["exames_adicionais"] == ["DOSAGEM DE VITAMINA D / 25-OH"]
    assert resultado["conferencia_limpa"] is True
    assert resultado["status_conferencia"] == "aprovado_automatico"
    assert resultado["requer_justificativa"] is False
    assert "sem impacto na liberação" in resultado["mensagem"]


def test_exame_faltante_continua_bloqueando_aprovacao(monkeypatch):
    texto = "Paciente: JOSE APARECIDO DE OLIVEIRA\nHEMOGRAMA COMPLETO\nRESULTADO"

    resultado = _conferencia_completa(monkeypatch, texto, "DOSAGEM DE GLICOSE")

    assert resultado["exames_faltantes"] == ["DOSAGEM DE GLICOSE"]
    assert resultado["conferencia_limpa"] is False
    assert resultado["status_conferencia"] == "inconsistente"
    assert resultado["requer_justificativa"] is True


def test_urina_parcial_cumpre_eas():
    """Pro Análise (apoio DBL) imprime o EAS como "URINA PARCIAL" (casos reais
    #148831 etc., conferidos nos PDFs em revisão em 23/12/2026)."""
    resultado = _rodar(
        "ANALISE DE CARACTERES FISICOS, ELEMENTOS E SEDIMENTO DA URINA",
        "URINA PARCIAL\nMaterial: URINA AMOSTRA ISOLADA\nRESULTADO: normal",
    )

    assert resultado["exames_faltantes"] == []


def test_parasitologico_de_fezes_cumpre_pesquisa_de_ovos_e_cistos_medlabor():
    """Med Labor imprime "PARASITOLOGICO DE FEZES"; o SIGTAP pede
    "PESQUISA DE OVOS E CISTOS DE PARASITAS" (caso real #148896)."""
    resultado = _rodar(
        "PESQUISA DE OVOS E CISTOS DE PARASITAS",
        "PARASITOLOGICO DE FEZES\nPARASITOLOGICO: 1 AMOSTRA\nRESULTADO: negativo",
    )

    assert resultado["exames_faltantes"] == []


def test_parasitologico_quantificacao_cumpre_pesquisa_de_ovos_e_cistos_proanalise():
    resultado = _rodar(
        "PESQUISA DE OVOS E CISTOS DE PARASITAS",
        "PARASITOLOGICO (QUANTIFICACAO DE OVOS E HELMINTOS)\nMaterial: FEZES\nRESULTADO: negativo",
    )

    assert resultado["exames_faltantes"] == []


def test_eletroforese_de_hemoglobina_nao_cumpre_eletroforese_de_proteinas():
    resultado = _rodar(
        "ELETROFORESE DE PROTEINAS",
        "ELETROFORESE DE HEMOGLOBINA\n"
        "VALORES DE REFERÊNCIA: HEMOGLOBINA A1 SUPERIOR A 95,0%",
    )

    assert resultado["exames_faltantes"] == ["ELETROFORESE DE PROTEINAS"]
    assert "ELETROFORESE DE HEMOGLOBINA" in resultado["exames_adicionais"]


def test_lipoproteina_a_nao_cumpre_eletroforese_de_lipoproteinas():
    """Lp(a) é dosagem distinta da eletroforese de lipoproteínas."""
    resultado = _rodar(
        "ELETROFORESE DE LIPOPROTEINAS",
        "LIPOPROTEINA A - Lp(a)\nData Coleta: 04/12/2026\nRESULTADO: 18 mg/dL",
    )

    assert resultado["exames_faltantes"] == ["ELETROFORESE DE LIPOPROTEINAS"]
    assert "DOSAGEM DE LIPOPROTEINA A - Lp(a)" in resultado["exames_adicionais"]


def test_creatinina_nao_cumpre_dosagem_de_cpk():
    resultado = _rodar(
        "DOSAGEM DE CREATINOFOSFOQUINASE (CPK)",
        "CREATININA\nRESULTADO: 0,9 mg/dL",
    )

    assert resultado["exames_faltantes"] == ["DOSAGEM DE CREATINOFOSFOQUINASE (CPK)"]


def test_paciente_sem_cpf_no_laudo_com_grafia_proxima_avisa_sem_bloquear():
    from app.services.pdf_laudo_matcher import verificar_match_paciente

    paciente = SimpleNamespace(
        nome="PATRICIA ROSANEA FONSECA", cpf="065.716.336-80", cns=""
    )
    texto = (
        "Paciente : PATRICIA ROSANIA FONCECA    Protocolo: 0099165\n"
        "Convênio : SISTEMA UNICO DE SAUDE / PARTICULAR   CPF:    Coleta : 02/12/2026\n"
        "Médico(a): DR TIAGO DE OLIVEIRA PEREIRA           Emissão : 21/12/2026\n"
        "HEMOGRAMA COMPLETO  Data Coleta: 02/12/2026 às 08:42:36\n"
        "RESULTADO: normal"
    )

    ok, criterio, dados = verificar_match_paciente(texto, paciente)

    assert ok is True
    assert criterio.startswith("AVISO:")
    assert "CPF não informado no laudo" in criterio
    assert dados["cpf_ausente_no_laudo"] is True
    assert dados["cpf_citado_no_laudo"] is False
    assert dados["nome_score_fuzzy"] >= 85.0


def test_conferencia_paciente_sem_cpf_e_grafia_proxima_aprova_com_aviso(monkeypatch):
    from app.services import pdf_laudo_matcher as matcher

    texto = (
        "Paciente: PATRICIA ROSANIA FONCECA\n"
        "CPF:\n"
        "HEMOGRAMA COMPLETO\nRESULTADO: normal"
    )
    monkeypatch.setattr(matcher, "extrair_texto_pdf", lambda _pdf: texto)
    proc = SimpleNamespace(id=1, descricao="HEMOGRAMA COMPLETO", codigo="")
    paciente = SimpleNamespace(
        nome="PATRICIA ROSANEA FONSECA", cpf="065.716.336-80", cns=""
    )

    resultado = matcher.executar_conferencia_completa(
        b"%PDF-fake", paciente, [SimpleNamespace(sigtap_id=1)], {1: proc}
    )

    assert resultado["match_paciente_ok"] is True
    assert resultado["conferencia_limpa"] is True
    assert resultado["status_conferencia"] == "aprovado_automatico"
    assert resultado["paciente_criterio_match"].startswith("AVISO:")
    assert "Aviso:" in resultado["mensagem"]


def test_paciente_com_cpf_divergente_no_laudo_continua_bloqueando():
    from app.services.pdf_laudo_matcher import verificar_match_paciente

    paciente = SimpleNamespace(
        nome="KAROLINE LARA SILVA", cpf="095.375.616-58", cns=""
    )
    texto = (
        "Paciente : RAIANY WOSTON CARDOSO\n"
        "CPF do paciente: 148.120.126-35\n"
        "Beta HCG - Qualitativo (Soro)\nRESULTADO: Negativo"
    )

    ok, criterio, dados = verificar_match_paciente(texto, paciente)

    assert ok is False
    assert "diverge do CPF cadastrado" in criterio
    assert dados["cpf_divergente_no_laudo"] == "148.120.126-35"


def test_paciente_com_nome_diferente_sem_cpf_continua_bloqueando():
    from app.services.pdf_laudo_matcher import verificar_match_paciente

    paciente = SimpleNamespace(
        nome="KAROLINE LARA SILVA", cpf="095.375.616-58", cns=""
    )
    texto = (
        "Paciente : RAIANY WOSTON CARDOSO\n"
        "CPF:\n"
        "Beta HCG - Qualitativo (Soro)\nRESULTADO: Negativo"
    )

    ok, criterio, _ = verificar_match_paciente(texto, paciente)

    assert ok is False
    assert "NÃO foram identificados" in criterio


def _rodar_pedido(descricoes: list[str], texto: str) -> dict:
    procs = {
        i + 1: SimpleNamespace(id=i + 1, descricao=d, codigo=f"0202020{i:03d}")
        for i, d in enumerate(descricoes)
    }
    itens = [SimpleNamespace(sigtap_id=i + 1) for i in range(len(descricoes))]
    return verificar_procedimentos_laudo(texto, itens, procs)


_TEXTO_COAGULOGRAMA = (
    "COAGULOGRAMA COMPLETO\n"
    "Material: Sangue total\n"
    "Metodo: Coagulometria\n"
    "RESULTADO: TAP 12s | TTPA 32s | INR 1,0\n"
    "Valores de Referencia: TAP 11-14s | TTPA 28-38s"
)


def test_coagulograma_completo_libera_tap_ttpa_e_plaquetas_pedidos():
    r = _rodar_pedido(
        [
            "DETERMINAÇÃO DE TEMPO E ATIVIDADE DA PROTROMBINA (TAP)",
            "DETERMINAÇÃO DE TEMPO DE TROMBOPLASTINA PARCIAL ATIVADA (TTP ATIVADA)",
            "CONTAGEM DE PLAQUETAS",
        ],
        _TEXTO_COAGULOGRAMA,
    )
    assert r["exames_faltantes"] == []
    assert r["total_encontrados"] == 3
    # O coagulograma não vira "extra" quando TAP/TTPA foram pedidos.
    assert "COAGULOGRAMA COMPLETO" not in r["exames_adicionais"]


def test_coagulograma_com_hemograma_nao_adiciona_plaquetas():
    # Com hemograma no pedido, plaquetas só é liberada pela seção do
    # hemograma — o coagulograma sozinho não a adiciona.
    r = _rodar_pedido(
        [
            "HEMOGRAMA COMPLETO",
            "DETERMINAÇÃO DE TEMPO E ATIVIDADE DA PROTROMBINA (TAP)",
            "CONTAGEM DE PLAQUETAS",
        ],
        _TEXTO_COAGULOGRAMA + "\nHEMOGRAMA\nRESULTADO: Hemoglobina 13,0",
    )
    assert r["exames_faltantes"] == ["CONTAGEM DE PLAQUETAS"]


def test_hemograma_com_plaquetas_na_secao_libera_plaquetas_pedidas():
    r = _rodar_pedido(
        ["HEMOGRAMA COMPLETO", "CONTAGEM DE PLAQUETAS"],
        "HEMOGRAMA\nRESULTADO: Hemoglobina 13,0 | Plaquetas 250.000",
    )
    assert r["exames_faltantes"] == []


def test_tap_e_ttpa_separados_liberam_coagulograma_do_pedido():
    r = _rodar_pedido(
        ["COAGULOGRAMA COMPLETO"],
        "TAP - TEMPO DE ATIVIDADE DA PROTROMBINA\nRESULTADO: 12s\n"
        "TEMPO DE TROMBOPLASTINA PARCIAL ATIVADA\nRESULTADO: 32s",
    )
    assert r["exames_faltantes"] == []
    assert r["total_encontrados"] == 1


def test_coagulograma_sem_resultado_nao_libera_tap_ttpa():
    r = _rodar_pedido(
        ["DETERMINAÇÃO DE TEMPO E ATIVIDADE DA PROTROMBINA (TAP)"],
        "Observacao: o paciente fez coagulograma na semana passada em outro laboratorio.",
    )
    assert r["exames_faltantes"] == [
        "DETERMINAÇÃO DE TEMPO E ATIVIDADE DA PROTROMBINA (TAP)"
    ]


def test_beta_hcg_com_pontos_qualitativo_libera_dosagem_gonadotrofina():
    # Grafia com pontos entre as letras ("BETA H.C.G QUALITATIVO") não casa
    # com o termo "BETA HCG" — precisa do sinônimo explícito.
    r = _rodar_pedido(
        ["DOSAGEM DE GONADOTROFINA CORIONICA HUMANA (HCG, BETA HCG)"],
        "BETA H.C.G QUALITATIVO\nMaterial: Soro\nMetodo: Imunocromatografia\nRESULTADO: Negativo",
    )
    assert r["exames_faltantes"] == []
    assert r["total_encontrados"] == 1


@pytest.mark.parametrize(
    "titulo",
    ["BETA H.C.G", "BETA-H.C.G QUALITATIVO", "BETA H C G", "H.C.G QUALITATIVO"],
)
def test_variacoes_beta_hcg_com_pontos(titulo):
    r = _rodar_pedido(
        ["DOSAGEM DE GONADOTROFINA CORIONICA HUMANA (HCG, BETA HCG)"],
        f"{titulo}\nRESULTADO: Positivo",
    )
    assert r["exames_faltantes"] == []
