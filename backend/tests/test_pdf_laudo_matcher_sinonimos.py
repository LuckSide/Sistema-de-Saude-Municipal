"""Testes do dicionário de nomenclaturas reais dos laudos laboratoriais.

Os casos abaixo reproduzem títulos encontrados nos laudos da rede (Labcon e
Hermes Pardini/Ferreira e Oliveira) e as descrições do SIGTAP usadas nos
pedidos, garantindo que o match automático reconheça as variações.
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
    ],
)
def test_reconhece_nomenclaturas_reais_dos_laudos(descricao: str, texto: str):
    resultado = _rodar(descricao, texto)

    assert resultado["exames_faltantes"] == []
    assert resultado["exames_encontrados"] == [descricao]
    assert resultado["exames_solicitados_match"][0]["termo_identificado"]


def test_sorologia_igg_nao_casa_com_pagina_igm():
    texto = "TOXOPLASMOSE IgM, ANTICORPOS\nRESULTADO: NAO REAGENTE"

    resultado = _rodar("PESQUISA DE ANTICORPOS IGG ANTITOXOPLASMA", texto)

    assert resultado["exames_faltantes"] == ["PESQUISA DE ANTICORPOS IGG ANTITOXOPLASMA"]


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
