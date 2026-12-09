from app.services.sigtap_descricoes import (
    normalizar_descricao,
    preservar_descricao_completa,
)


COMPLETO = (
    "TESTE FTA-ABS TOTAL PARA DIAGNÓSTICO DA SÍFILIS PARA POPULAÇÃO GERAL "
    "(EXCETO GESTANTE, PARCEIRO OU PARCERIA)"
)
TRUNCADO = "TESTE FTA-ABS TOTAL PARA DIAGNOSTICO DA SiFILIS PARA POPULAC"


def test_sia_truncado_nao_sobrescreve_nome_oficial_completo():
    assert preservar_descricao_completa(COMPLETO, TRUNCADO) == COMPLETO


def test_nome_oficial_completo_substitui_versao_truncada():
    assert preservar_descricao_completa(TRUNCADO, COMPLETO) == COMPLETO


def test_acentuacao_oficial_prevalece_quando_texto_e_equivalente():
    sem_acento = "TESTE TREPONEMICO LABORATORIAL PARA DETECCAO DE SIFILIS"
    com_acento = "TESTE TREPONÊMICO LABORATORIAL PARA DETECÇÃO DE SÍFILIS"
    assert preservar_descricao_completa(sem_acento, com_acento) == com_acento


def test_nome_realmente_diferente_e_atualizado():
    assert (
        preservar_descricao_completa("COLESTEROL TOTAL (NOME ANTIGO)", "DOSAGEM DE COLESTEROL TOTAL")
        == "DOSAGEM DE COLESTEROL TOTAL"
    )


def test_normalizacao_remove_acentos_e_espacos_extras():
    assert normalizar_descricao("  SÍFILIS   congênita ") == "SIFILIS CONGENITA"
