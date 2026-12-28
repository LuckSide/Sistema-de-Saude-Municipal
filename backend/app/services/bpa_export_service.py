"""Serviço de Exportação Oficial do Boletim de Produção Ambulatorial (BPA/SIA-SUS).

Gera um único arquivo binário posicional oficial (.OUT) por competência,
contendo header, BPA-C e BPA-I, além de um CSV de conferência. Unifica a
produção ambulatorial do município de Guapé (MG):
- Produções Ambulatoriais Clínicas (BPA-C e BPA-I)
- Exames Laboratoriais (BPA-C e BPA-I)
- Viagens e Deslocamentos de Carro / TFD (Grupo 08: 0803010125 e 0803010109)

Padrão DATASUS / SIA-SUS:
- Header 01: exatamente 130 caracteres (+ CRLF)
- Registro 02 (BPA-C: Consolidado): exatamente 48 caracteres (+ CRLF)
- Registro 03 (BPA-I: Individualizado): exatamente 351 caracteres (+ CRLF)
- Codificação: ISO-8859-1 (latin-1) com quebras de linha CRLF (\r\n)
- Algoritmo de controle do Header: ((sum(procs) + sum(qtds)) % 1111) + 1111
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import unicodedata
from calendar import monthrange
from datetime import date, datetime
from typing import Any

from sqlmodel import Session, select

from app.models.cadastros_saude import EquipeSaude, Medico, UnidadeSaude
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import ItemSolic, SolicitacaoMestre
from app.models.producao_ambulatorial import BpaRemessaExportada, ProducaoAmbulatorial
from app.models.settings import SystemSettings
from app.models.tfd import Paciente, Viagem, ViagemPaciente
from app.services.cnes_criticas_service import auditar_criticas_bpa_competencia
from app.services.tfd_deslocamento import (
    COD_DESLOC_ACOMPANHANTE,
    COD_DESLOC_PACIENTE,
    VALOR_UNITARIO_DESLOCAMENTO,
    descricao_deslocamento,
    viagem_paciente_eh_acompanhante,
)

# CNES e dados institucionais oficiais de Guapé / SMS
CNES_SMS_PADRAO = "2146479"
CNES_TFD_PADRAO = "2147092"
IBGE_GUAPE = "312810"
CNPJ_SMS_GUAPE = "18239616000185"
NOME_SMS_GUAPE = "SMS GUAPE"
NOME_DESTINO_PADRAO = "SECRETARIA MUNICIPAL DE SAUDE"
CNS_PROFISSIONAL_TFD_PADRAO = "703403201915616"
CBO_PROFISSIONAL_TFD_PADRAO = "225142"  # Médico Clínico / Regulador TFD
CNES_LAB_PADRAO = "2172909"  # Centro Diagnóstico Wellington Amaral Vilela (executante dos exames, como no arquivo do sistema anterior)
CNS_PROFISSIONAL_LAB_PADRAO = "700508575563459"
CBO_PROFISSIONAL_LAB_PADRAO = "223415"  # Farmacêutico-Bioquímico

# Mapeamento preventivo de códigos municipais legados (ex: Vivver) com equivalência exata no SIGTAP oficial
MAPEAMENTO_PROCEDIMENTOS_LEGADOS: dict[str, str] = {
    "9999900270": "0202010473",  # DOSAGEM DE GLICOSE POS PRANDIAL -> DOSAGEM DE GLICOSE (02.02.01.047-3)
    "9999900230": "0202060217",  # HCG QUANTITATIVO -> DOSAGEM DE GONADOTROFINA CORIONICA HUMANA (02.02.06.021-7)
    "9999900217": "0202031411",  # TESTE FTA-ABS IGG -> TESTE FTA-ABS TOTAL PARA DIAGNOSTICO DA SIFILIS (02.02.03.141-1)
    "9999900216": "0202031411",  # TESTE FTA-ABS IGM -> TESTE FTA-ABS TOTAL PARA DIAGNOSTICO DA SIFILIS (02.02.03.141-1)
}


def _instrumentos_permitidos(proc: SigtapProcedimento | None) -> set[str]:
    """Instrumentos de registro permitidos pelo SIGTAP (ex.: 'BPA-C,BPA-I,RAAS')."""
    if proc is None:
        return set()
    raw = (getattr(proc, "instrumentos_permitidos", "") or "").upper()
    return {p.strip() for p in raw.split(",") if p.strip()}


def _instrumento_efetivo_lab(proc: SigtapProcedimento | None) -> str:
    """Instrumento BPA do exame de laboratório.

    Procedimentos com BPA-C E BPA-I permitidos são registrados como BPA-C
    consolidado (Portaria SAS/MS 1.362/2013 permite as duas vias; o arquivo
    do sistema anterior usava BPA-C para os exames de rotina). Somente
    procedimentos sem BPA-C permitido (ex.: coleta) vão como BPA-I.
    Sem metadado de permitidos, usa o campo instrumento principal.
    """
    permitidos = _instrumentos_permitidos(proc)
    if "BPA-C" in permitidos:
        return "BPA-C"
    if "BPA-I" in permitidos:
        return "BPA-I"
    return "BPA-I" if (getattr(proc, "instrumento", "") or "").upper() == "BPA-I" else "BPA-C"


def _resolver_codigo_sigtap_efetivo(codigo_raw: str, proc: SigtapProcedimento | None = None) -> str:
    """Resolve mapeamento de código interno/legado (99...) via tabela fixa ou de-para cadastrado no SIGTAP."""
    cod = (codigo_raw or "").strip()
    if cod in MAPEAMENTO_PROCEDIMENTOS_LEGADOS:
        cod = MAPEAMENTO_PROCEDIMENTOS_LEGADOS[cod]
    if (cod.startswith("99") or (proc is not None and bool(getattr(proc, "sem_codigo_especifico", False)))) and proc is not None:
        cod_fat = (getattr(proc, "codigo_faturamento_sigtap", "") or "").strip()
        if len(cod_fat) == 10 and cod_fat.isdigit() and not cod_fat.startswith("99"):
            return cod_fat
    return cod


def _eh_procedimento_extra_sus_sem_bpa(codigo_efetivo: str, proc: SigtapProcedimento | None) -> bool:
    """Identifica procedimentos municipais sem vínculo SIGTAP que NÃO devem ser exportados para o BPA/SIA."""
    cod = (codigo_efetivo or "").strip()
    if cod.startswith("99"):
        return True
    if proc is not None and bool(getattr(proc, "sem_codigo_especifico", False)):
        cod_fat = (getattr(proc, "codigo_faturamento_sigtap", "") or "").strip()
        if not (len(cod_fat) == 10 and cod_fat.isdigit() and not cod_fat.startswith("99")):
            return True
    return False


def _carregar_parametros_institucionais_bpa(db: Session) -> dict[str, str]:
    """Carrega os parâmetros institucionais do município/gestor salvos em Configurações Gerais."""
    s = db.exec(select(SystemSettings).where(SystemSettings.id == 1)).first()
    if not s:
        return {
            "cidade": "Guapé",
            "uf": "MG",
            "ibge": IBGE_GUAPE,
            "cep_padrao": "37177000",
            "cnpj": CNPJ_SMS_GUAPE,
            "nome_orgao": NOME_SMS_GUAPE,
            "sigla_orgao": IBGE_GUAPE,
            "nome_destino": NOME_DESTINO_PADRAO,
            "tipo_destino": "M",
            "cnes_sms": CNES_SMS_PADRAO,
            "cnes_tfd": CNES_TFD_PADRAO,
            "cns_tfd": CNS_PROFISSIONAL_TFD_PADRAO,
            "cbo_tfd": CBO_PROFISSIONAL_TFD_PADRAO,
            "cnes_lab": CNES_LAB_PADRAO,
            "cns_lab": CNS_PROFISSIONAL_LAB_PADRAO,
            "cbo_lab": CBO_PROFISSIONAL_LAB_PADRAO,
        }
    ibge_val = limpar_numeros(getattr(s, "codigo_ibge", None)) or IBGE_GUAPE
    return {
        "cidade": getattr(s, "cidade", None) or "Guapé",
        "uf": getattr(s, "uf", None) or "MG",
        "ibge": ibge_val,
        "cep_padrao": limpar_numeros(getattr(s, "cep_padrao", None)) or "37177000",
        "cnpj": limpar_numeros(getattr(s, "cnpj_orgao_gestor", None)) or CNPJ_SMS_GUAPE,
        "nome_orgao": getattr(s, "nome_orgao_gestor", None) or NOME_SMS_GUAPE,
        "sigla_orgao": (getattr(s, "sigla_orgao_gestor", None) or ibge_val)[:6],
        "nome_destino": getattr(s, "nome_orgao_destino", None) or NOME_DESTINO_PADRAO,
        "tipo_destino": getattr(s, "tipo_orgao_destino", None) or "M",
        "cnes_sms": limpar_numeros(getattr(s, "cnes_sms_padrao", None)) or CNES_SMS_PADRAO,
        "cnes_tfd": limpar_numeros(getattr(s, "cnes_tfd_padrao", None)) or CNES_TFD_PADRAO,
        "cns_tfd": limpar_numeros(getattr(s, "cns_responsavel_tfd", None)) or CNS_PROFISSIONAL_TFD_PADRAO,
        "cbo_tfd": limpar_numeros(getattr(s, "cbo_responsavel_tfd", None)) or CBO_PROFISSIONAL_TFD_PADRAO,
        "cnes_lab": limpar_numeros(getattr(s, "cnes_lab_padrao", None)) or CNES_LAB_PADRAO,
        "cns_lab": limpar_numeros(getattr(s, "cns_responsavel_lab", None)) or CNS_PROFISSIONAL_LAB_PADRAO,
        "cbo_lab": limpar_numeros(getattr(s, "cbo_responsavel_lab", None)) or CBO_PROFISSIONAL_LAB_PADRAO,
    }

# Tabela de frações de 50km por destino TFD (conforme portarias do SUS e sistema legado de Guapé)
DESTINOS_TFD_QTD = {
    "ALFENAS": 6,
    "PASSOS": 6,
    "POÇOS DE CALDAS": 10,
    "POCOS DE CALDAS": 10,
    "SÃO SEBASTIÃO DO PARAÍSO": 8,
    "SAO SEBASTIAO DO PARAISO": 8,
    "BELO HORIZONTE": 12,
    "BAURU": 20,
    "SÃO PAULO": 18,
    "SAO PAULO": 18,
    "RIBEIRÃO PRETO": 13,
    "RIBEIRAO PRETO": 13,
    "PIUMHI": 2,
    "VARGINHA": 6,
    "CAMPINAS": 17,
    "PIMENTA": 1,
    "TRÊS PONTAS": 2,
    "TRES PONTAS": 2,
    "SOROCABA": 9,
    "ILICÍNEA": 1,
    "ILICINEA": 1,
    "CAMPO BELO": 2,
    "NEPOMUCENO": 2,
    "CÁSSIA": 3,
    "CASSIA": 3,
    "CARMO DO RIO CLARO": 1,
    "POÇO FUNDO": 4,
    "POCO FUNDO": 4,
    "MUZAMBINHO": 4,
    "CONCEIÇÃO DA APARECIDA": 2,
    "CONCEICAO DA APARECIDA": 2,
    "UBERLÂNDIA": 8,
    "UBERLANDIA": 8,
    "SERRANA": 6,
    "LAVRAS": 4,
    "DIVINÓPOLIS": 7,
    "DIVINOPOLIS": 7,
    "AREADO": 5,
    "CABO VERDE": 8,
    "DORESÓPOLIS": 4,
    "DORESOPOLIS": 4,
    "PARAGUAÇU": 7,
    "PARAGUACU": 7,
    "BARRETOS": 15,
}


def remover_acentos(texto: str | None) -> str:
    """Converte texto para maiúsculas e remove caracteres acentuados ou especiais."""
    if not texto:
        return ""
    texto_nfkd = unicodedata.normalize("NFKD", str(texto).upper())
    sem_acento = "".join([c for c in texto_nfkd if not unicodedata.combining(c)])
    sem_acento = re.sub(r"[\r\n\t]+", " ", sem_acento)
    return "".join(c if (32 <= ord(c) <= 126) else " " for c in sem_acento).strip()


def limpar_numeros(valor: str | None) -> str:
    """Extrai somente algarismos de uma string (CPF, CNS, CEP, Telefone)."""
    if not valor:
        return ""
    return re.sub(r"\D", "", str(valor))


def calcular_idade_em_anos(data_nascimento: date | None, data_referencia: date | None) -> int:
    """Calcula a idade em anos completos na data de referência."""
    if not data_nascimento:
        return 0
    ref = data_referencia or date.today()
    anos = ref.year - data_nascimento.year
    if (ref.month, ref.day) < (data_nascimento.month, data_nascimento.day):
        anos -= 1
    return max(0, min(anos, 999))


def eh_paciente_teste(paciente: Paciente | None) -> bool:
    """Detecta se o paciente é um registro de teste que deve ser excluído da exportação oficial."""
    if not paciente:
        return False
    if getattr(paciente, "eh_teste", False):
        return True
    nome = (paciente.nome or "").strip().lower()
    if "teste" in nome or "testes" in nome or nome.startswith("paciente teste"):
        return True
    cpf = limpar_numeros(paciente.cpf)
    if cpf in ("00000000000", "11111111111", "12345678909"):
        return True
    return False


def obter_quantidade_deslocamento(destino_nome: str | None, db: Any = None) -> int:
    """Retorna a quantidade de frações de 50km para o destino TFD (prioriza cadastro do banco Destino)."""
    q_pac, _ = obter_quantidades_deslocamento_pac_acomp(destino_nome, db=db)
    return q_pac


def obter_quantidades_deslocamento_pac_acomp(destino_nome: str | None, db: Any = None) -> tuple[int, int]:
    """Retorna (qtd_paciente, qtd_acompanhante) de frações de 50km para o destino TFD."""
    if not destino_nome:
        return 6, 6
    if db is not None:
        try:
            from sqlalchemy import func
            from app.models.tfd import Destino
            nome_limpo = destino_nome.strip().upper()
            d_db = db.exec(
                select(Destino).where(func.upper(Destino.nome_destino) == nome_limpo)
            ).first()
            if not d_db:
                dest_norm = remover_acentos(destino_nome)
                todos = db.exec(select(Destino)).all()
                for cand in todos:
                    c_norm = remover_acentos(cand.nome_destino)
                    if c_norm == dest_norm or c_norm in dest_norm or dest_norm in c_norm:
                        d_db = cand
                        break
            if d_db:
                q_pac = d_db.qtd_desloc_pac if (d_db.qtd_desloc_pac and d_db.qtd_desloc_pac > 0) else 1
                q_ac = d_db.qtd_desloc_acomp if (d_db.qtd_desloc_acomp and d_db.qtd_desloc_acomp > 0) else q_pac
                return q_pac, q_ac
        except Exception:
            pass

    nome_norm = remover_acentos(destino_nome)
    for d_chave, qtd in DESTINOS_TFD_QTD.items():
        if remover_acentos(d_chave) in nome_norm or nome_norm in remover_acentos(d_chave):
            return qtd, qtd
    return 6, 6


def formatar_header_01(
    competencia_aaaamm: str,
    total_linhas_arquivo: int,
    total_folhas_arquivo: int,
    controle_verificador: int,
    cnes_sms: str = CNES_SMS_PADRAO,
    ibge: str = IBGE_GUAPE,
    cnpj: str = CNPJ_SMS_GUAPE,
    nome_sms: str = NOME_SMS_GUAPE,
    destino: str = NOME_DESTINO_PADRAO,
    tipo_prestador: str = "M",
) -> str:
    """Gera a linha 01 (Header) com exatamente 130 caracteres."""
    parte_fixa = f"01#BPA#{competencia_aaaamm[:6]}"
    linhas_str = f"{total_linhas_arquivo:06d}"
    folhas_str = f"{total_folhas_arquivo:06d}"
    controle_str = f"{controle_verificador:04d}"
    nome_sms_str = remover_acentos(nome_sms)[:30].ljust(30)
    ibge_str = ibge[:6].rjust(6, "0")
    cnpj_str = limpar_numeros(cnpj)[:14].rjust(14, "0")
    destino_str = remover_acentos(destino)[:40].ljust(40)
    tipo_str = (tipo_prestador or "M")[:1].upper()
    reservado = " " * 10

    linha = (
        f"{parte_fixa}"
        f"{linhas_str}"
        f"{folhas_str}"
        f"{controle_str}"
        f"{nome_sms_str}"
        f"{ibge_str}"
        f"{cnpj_str}"
        f"{destino_str}"
        f"{tipo_str}"
        f"{reservado}"
    )
    if len(linha) != 130:
        raise ValueError(f"Header BPA inválido: esperava 130 caracteres, obteve {len(linha)}")
    return linha


def formatar_registro_02(
    cnes: str,
    competencia_aaaamm: str,
    cbo: str,
    folha: int,
    linha_num: int,
    procedimento: str,
    quantidade: int,
    idade: int = 0,
    origem: str = "BPA",
) -> str:
    """Gera o registro 02 (BPA-C: Consolidado) com exatamente 48 caracteres."""
    ident = "02"
    cnes_str = limpar_numeros(cnes)[:7].rjust(7, "0")
    comp_str = competencia_aaaamm[:6]
    cbo_str = limpar_numeros(cbo)[:6].rjust(6, "0")
    folha_str = f"{folha:03d}"
    linha_str = f"{linha_num:02d}"
    proc_str = limpar_numeros(procedimento)[:10].rjust(10, "0")
    idade_str = f"{min(idade, 999):03d}"
    qtd_str = f"{min(quantidade, 999999):06d}"
    origem_str = (origem or "BPA")[:3].ljust(3)

    registro = (
        f"{ident}"
        f"{cnes_str}"
        f"{comp_str}"
        f"{cbo_str}"
        f"{folha_str}"
        f"{linha_str}"
        f"{proc_str}"
        f"{idade_str}"
        f"{qtd_str}"
        f"{origem_str}"
    )
    if len(registro) != 48:
        raise ValueError(f"Registro 02 BPA-C inválido: esperava 48 caracteres, obteve {len(registro)}")
    return registro


def formatar_registro_03(
    cnes: str,
    competencia_aaaamm: str,
    cns_profissional: str,
    cbo_profissional: str,
    data_atendimento: date | datetime | str,
    folha: int,
    linha_num: int,
    procedimento: str,
    cns_paciente: str | None,
    sexo: str | None,
    codigo_ibge: str | None,
    cid: str | None,
    idade: int,
    quantidade: int,
    carater_atendimento: str = "01",
    numero_autorizacao: str = "",
    nome_paciente: str = "",
    data_nascimento: date | datetime | str | None = None,
    raca_cor: str = "01",
    etnia_indigena: str = "",
    nacionalidade: str = "010",
    servico_classificacao: str = "",
    cep: str | None = None,
    tipo_logradouro: str = "081",
    logradouro: str = "",
    complemento: str = "",
    numero: str = "",
    bairro: str = "",
    telefone: str | None = None,
    email: str = "",
    cpf_paciente: str | None = None,
    ine: str = "",
    sem_cpf: bool = False,
) -> str:
    """Gera o registro 03 (BPA-I: Individualizado) com exatamente 351 caracteres."""
    ident = "03"
    cnes_str = limpar_numeros(cnes)[:7].rjust(7, "0")
    comp_str = competencia_aaaamm[:6]
    cns_prof_str = limpar_numeros(cns_profissional)[:15].ljust(15)
    cbo_prof_str = limpar_numeros(cbo_profissional)[:6].rjust(6, "0")

    if isinstance(data_atendimento, (date, datetime)):
        dt_atend_str = data_atendimento.strftime("%Y%m%d")
    else:
        dt_atend_str = limpar_numeros(str(data_atendimento))[:8].rjust(8, "0")

    folha_str = f"{folha:03d}"
    linha_str = f"{linha_num:02d}"
    proc_str = limpar_numeros(procedimento)[:10].rjust(10, "0")

    # Regra oficial DATASUS Layout v05.00 Obs 2:
    # "Deve-se identificar o paciente por apenas um documento: ou o CPF ou o CNS.
    # Sendo assim, se informado o CPF, não informar o CNS e vice-versa."
    cpf_limpo = "" if sem_cpf else limpar_numeros(cpf_paciente)
    cns_limpo = limpar_numeros(cns_paciente)
    if cpf_limpo and len(cpf_limpo) == 11:
        cpf_str = cpf_limpo.rjust(11, "0")
        cns_pac_str = " " * 15
    elif cns_limpo:
        cpf_str = " " * 11
        cns_pac_str = cns_limpo[:15].ljust(15)
    else:
        cpf_str = " " * 11
        cns_pac_str = " " * 15

    sexo_str = (sexo or "I")[:1].upper()
    if sexo_str not in ("M", "F"):
        sexo_str = "M"

    ibge_str = (limpar_numeros(codigo_ibge) or IBGE_GUAPE)[:6].rjust(6, "0")
    cid_limpo = remover_acentos(limpar_numeros(cid) if cid else "")[:4].ljust(4)
    idade_str = f"{min(idade, 999):03d}"
    qtd_str = f"{min(quantidade, 999999):06d}"
    carater_str = (carater_atendimento or "01")[:2].rjust(2, "0")
    num_aut_str = (numero_autorizacao or "").strip()[:13].ljust(13)
    origem_str = "BPA"

    nome_pac_str = remover_acentos(nome_paciente)[:30].ljust(30)

    if isinstance(data_nascimento, (date, datetime)):
        dt_nasc_str = data_nascimento.strftime("%Y%m%d")
    elif data_nascimento:
        dt_nasc_str = limpar_numeros(str(data_nascimento))[:8].rjust(8, "0")
    else:
        dt_nasc_str = "00000000"

    raca_str = (limpar_numeros(raca_cor) or "01")[:2].rjust(2, "0")
    etnia_str = (etnia_indigena or "").strip()[:4].ljust(4)
    nacio_str = (limpar_numeros(nacionalidade) or "010")[:3].rjust(3, "0")
    serv_str = (servico_classificacao or "").strip()[:15].ljust(15)
    res_17 = " " * 17

    cep_limpo = limpar_numeros(cep) or "37177000"
    cep_str = cep_limpo[:8].ljust(8, "0")
    tipo_logr_str = (limpar_numeros(tipo_logradouro) or "081")[:3].rjust(3, "0")
    logr_str = remover_acentos(logradouro)[:30].ljust(30)
    compl_str = remover_acentos(complemento)[:10].ljust(10)
    num_str = remover_acentos(numero)[:5].ljust(5)
    bairro_str = remover_acentos(bairro)[:30].ljust(30)

    tel_limpo = limpar_numeros(telefone)
    tel_str = tel_limpo[:11].ljust(11)
    email_str = remover_acentos(email)[:40].ljust(40)
    ine_limpo = limpar_numeros(ine) if ine else ""
    ine_str = ine_limpo[:10].rjust(10, "0") if ine_limpo else " " * 10

    fim_registro = "NN"

    registro = (
        f"{ident}"
        f"{cnes_str}"
        f"{comp_str}"
        f"{cns_prof_str}"
        f"{cbo_prof_str}"
        f"{dt_atend_str}"
        f"{folha_str}"
        f"{linha_str}"
        f"{proc_str}"
        f"{cns_pac_str}"
        f"{sexo_str}"
        f"{ibge_str}"
        f"{cid_limpo}"
        f"{idade_str}"
        f"{qtd_str}"
        f"{carater_str}"
        f"{num_aut_str}"
        f"{origem_str}"
        f"{nome_pac_str}"
        f"{dt_nasc_str}"
        f"{raca_str}"
        f"{etnia_str}"
        f"{nacio_str}"
        f"{serv_str}"
        f"{res_17}"
        f"{cep_str}"
        f"{tipo_logr_str}"
        f"{logr_str}"
        f"{compl_str}"
        f"{num_str}"
        f"{bairro_str}"
        f"{tel_str}"
        f"{email_str}"
        f"{ine_str}"
        f"{cpf_str}"
        f"{fim_registro}"
    )

    if len(registro) != 351:
        raise ValueError(f"Registro 03 BPA-I inválido: esperava 351 caracteres, obteve {len(registro)}")
    return registro


def calcular_controle_bpa(itens_02: list[dict], itens_03: list[dict]) -> int:
    """Calcula o campo cbc-smt-vrf segundo algoritmo oficial do SIA-SUS / DATASUS.

    Fórmula: ((sum(codigos_procedimento) + sum(quantidades)) % 1111) + 1111
    """
    sum_procs = 0
    sum_qtd = 0

    for it in itens_02:
        try:
            sum_procs += int(limpar_numeros(it["procedimento"]))
            sum_qtd += int(it["quantidade"])
        except (ValueError, TypeError):
            continue

    for it in itens_03:
        try:
            sum_procs += int(limpar_numeros(it["procedimento"]))
            sum_qtd += int(it["quantidade"])
        except (ValueError, TypeError):
            continue

    if sum_procs == 0 and sum_qtd == 0:
        return 1111

    return ((sum_procs + sum_qtd) % 1111) + 1111


def normalizar_competencia(competencia_in: str) -> tuple[str, str, date, date]:
    """Recebe competência em formato 'YYYY-MM' ou 'YYYYMM' e retorna:

    (aaaamm, yyyy_mm, data_inicio, data_fim)
    """
    comp_limpa = limpar_numeros(competencia_in)
    if len(comp_limpa) == 6:
        ano = int(comp_limpa[:4])
        mes = int(comp_limpa[4:6])
    elif "-" in competencia_in:
        partes = competencia_in.strip().split("-")
        ano = int(partes[0])
        mes = int(partes[1])
    else:
        hoje = date.today()
        ano = hoje.year
        mes = hoje.month

    _, ultimo_dia = monthrange(ano, mes)
    de = date(ano, mes, 1)
    ate = date(ano, mes, ultimo_dia)
    aaaamm = f"{ano:04d}{mes:02d}"
    yyyy_mm = f"{ano:04d}-{mes:02d}"
    return aaaamm, yyyy_mm, de, ate


def _chave_item_exportado(entrada: dict) -> tuple:
    tipo = entrada.get("tipo")
    if tipo == "tfd":
        return (
            "tfd",
            entrada.get("viagem_paciente_id"),
            entrada.get("codigo"),
            entrada.get("paciente_id") or entrada.get("paciente_nome"),
        )
    return (tipo, entrada.get("id"))


def _itens_ja_exportados(db: Session) -> tuple[set, int]:
    """Chaves das fontes já incluídas em remessas .OUT registradas + contagem."""
    chaves: set[tuple] = set()
    total = 0
    try:
        remessas = db.exec(select(BpaRemessaExportada)).all()
    except Exception:
        return chaves, 0
    for r in remessas:
        try:
            itens = json.loads(r.itens_json or "[]")
        except Exception:
            continue
        for entrada in itens:
            if isinstance(entrada, dict):
                chaves.add(_chave_item_exportado(entrada))
                total += 1
    return chaves, total


def registrar_remessa_bpa(
    db: Session,
    dados: dict[str, Any],
    gerado_por: str = "",
    gerado_em: datetime | None = None,
) -> BpaRemessaExportada:
    """Registra o corte da remessa .OUT recém-gerada (dia/hora + itens inclusos).

    Chamado somente no download oficial do .OUT. A partir do registro, as
    próximas gerações excluem esses itens: lançamentos posteriores ao corte
    saem apenas na remessa seguinte.
    """
    quando = gerado_em or datetime.utcnow()
    registro = BpaRemessaExportada(
        competencia=dados.get("competencia_aaaamm", ""),
        cnes_exportado=dados.get("cnes_exportado", ""),
        unidade_saude_id=dados.get("unidade_saude_id"),
        gerado_em=quando,
        corte_data=quando.date(),
        gerado_por=gerado_por or "",
        total_linhas=int(dados.get("total_linhas") or 0),
        total_folhas=int(dados.get("total_folhas") or 0),
        controle_verificador=int(dados.get("controle_verificador") or 0),
        arquivo_nome=dados.get("arquivo_nome_out", ""),
        sha256_conteudo=hashlib.sha256(dados.get("conteudo_out_bytes") or b"").hexdigest(),
        itens_json=json.dumps(dados.get("itens_remessa") or []),
    )
    db.add(registro)
    db.commit()
    db.refresh(registro)
    return registro


def obter_ultima_remessa_bpa(db: Session, competencia: str) -> dict[str, Any] | None:
    aaaamm, _, _, _ = normalizar_competencia(competencia)
    try:
        linhas = db.exec(
            select(BpaRemessaExportada)
            .where(BpaRemessaExportada.competencia == aaaamm)
            .order_by(BpaRemessaExportada.id.desc())
        ).all()
    except Exception:
        return None
    if not linhas:
        return None
    r = linhas[0]
    return {
        "id": r.id,
        "competencia": r.competencia,
        "cnes_exportado": r.cnes_exportado,
        "gerado_em": r.gerado_em.isoformat() if r.gerado_em else None,
        "corte_data": r.corte_data.isoformat() if r.corte_data else None,
        "gerado_por": r.gerado_por or "",
        "total_linhas": r.total_linhas,
        "total_folhas": r.total_folhas,
        "controle_verificador": r.controle_verificador,
        "arquivo_nome": r.arquivo_nome or "",
    }


def gerar_bpa_completo_municipio(
    db: Session,
    competencia: str,
    unidade_saude_id: int | None = None,
    cnes: str | None = None,
    forcar: bool = True,
    verificar_criticas: bool = False,
) -> dict[str, Any]:
    """Gera o lote completo do BPA SIA-SUS (Laboratório + Viagens TFD + Produção Ambulatorial).

    Segrega produção em BPA-C (Consolidado) e BPA-I (Individualizado),
    montando rigorosamente os arquivos .OUT e .CSV segundo o layout oficial DATASUS.

    Parâmetros:
    - db: Sessão do banco
    - competencia: Competência no formato YYYY-MM ou YYYYMM
    - unidade_saude_id: Filtro opcional por Unidade de Saúde específica
    - cnes: Filtro opcional por código CNES
    - forcar: Se True, não interrompe a geração mesmo com inconsistências de cadastro
    - verificar_criticas: Se True e forcar=False, bloqueia se houver críticas bloqueantes
    """
    aaaamm, yyyy_mm, dt_inicio, dt_fim = normalizar_competencia(competencia)
    cfg = _carregar_parametros_institucionais_bpa(db)
    corte_geracao = datetime.utcnow()
    chaves_ja_exportadas, total_ja_exportados = _itens_ja_exportados(db)
    itens_remessa: list[dict] = []

    def _ja_exportado(entrada: dict) -> bool:
        return _chave_item_exportado(entrada) in chaves_ja_exportadas

    # Garante que viagens de dias anteriores já estejam concluídas e com os
    # passageiros pendentes confirmados antes de montar a remessa. O worker
    # faz isso periodicamente; aqui a regra também vale no momento da
    # exportação, para a competência nunca sair sem o transporte realizado.
    try:
        from app.services.tfd_viagens_finalizacao import finalizar_viagens_passadas

        finalizar_viagens_passadas(db)
    except Exception:
        # A exportação não deve falhar por causa da finalização automática.
        pass

    from app.services.sigtap_competencia_service import (
        carregar_mapa_sigtap_competencia,
        resolver_valor_sigtap_competencia,
    )

    sigtap_comp_map = carregar_mapa_sigtap_competencia(db, yyyy_mm)

    # 0. Verificação Prévia de Críticas Preventivas (Bloqueantes no SIA-SUS)
    if verificar_criticas and not forcar:
        auditoria_criticas = auditar_criticas_bpa_competencia(
            db, competencia, unidade_saude_id=unidade_saude_id
        )
        if auditoria_criticas.get("bloqueia_exportacao", False):
            msgs_bloq = [
                c["mensagem"]
                for c in auditoria_criticas.get("criticas", [])
                if c.get("tipo") == "BLOQUEANTE"
            ][:4]
            detalhe = " | ".join(msgs_bloq)
            raise ValueError(
                f"Exportação BPA bloqueada por {auditoria_criticas['total_bloqueantes']} inconsistência(s) crítica(s): {detalhe}. "
                "Corrija os dados ou marque 'Forçar Geração' para modo auditoria."
            )

    # Caches auxiliares para desempenho
    paciente_cache: dict[int, Paciente | None] = {}
    proc_cache: dict[int, SigtapProcedimento | None] = {}
    proc_cod_cache: dict[str, SigtapProcedimento | None] = {}
    unidade_cache: dict[int, UnidadeSaude | None] = {}
    medico_cache: dict[int, Medico | None] = {}

    def get_paciente(pid: int | None) -> Paciente | None:
        if not pid:
            return None
        if pid not in paciente_cache:
            paciente_cache[pid] = db.get(Paciente, pid)
        return paciente_cache[pid]

    def get_procedimento(sid: int | None) -> SigtapProcedimento | None:
        if not sid:
            return None
        if sid not in proc_cache:
            proc_cache[sid] = db.get(SigtapProcedimento, sid)
        return proc_cache[sid]

    def get_procedimento_por_codigo(cod: str | None) -> SigtapProcedimento | None:
        if not cod:
            return None
        c_limpo = limpar_numeros(cod).zfill(10)
        if c_limpo not in proc_cod_cache:
            proc = db.exec(
                select(SigtapProcedimento).where(SigtapProcedimento.codigo == c_limpo)
            ).first()
            if not proc:
                proc = db.exec(
                    select(SigtapProcedimento).where(SigtapProcedimento.codigo == cod.strip())
                ).first()
            proc_cod_cache[c_limpo] = proc
        return proc_cod_cache[c_limpo]

    def get_unidade(uid: int | None) -> UnidadeSaude | None:
        if not uid:
            return None
        if uid not in unidade_cache:
            unidade_cache[uid] = db.get(UnidadeSaude, uid)
        return unidade_cache[uid]

    def get_medico(mid: int | None) -> Medico | None:
        if not mid:
            return None
        if mid not in medico_cache:
            medico_cache[mid] = db.get(Medico, mid)
        return medico_cache[mid]

    equipe_cache: dict[int, EquipeSaude | None] = {}

    def get_equipe(eid: int | None) -> EquipeSaude | None:
        if not eid:
            return None
        if eid not in equipe_cache:
            equipe_cache[eid] = db.get(EquipeSaude, eid)
        return equipe_cache[eid]

    unidade_selecionada = get_unidade(unidade_saude_id) if unidade_saude_id else None
    cnes_filtro = (
        limpar_numeros(unidade_selecionada.cnes)
        if (unidade_selecionada and unidade_selecionada.cnes)
        else (limpar_numeros(cnes) if cnes else None)
    )

    # Dicionários de consolidação
    raw_bpac: dict[tuple[Any, ...], dict] = {}
    raw_bpai: list[dict] = []

    total_exames_count = 0
    total_viagens_passageiros = 0
    total_ambulatorial_count = 0

    # =========================================================================
    # 1. COLETA PRODUÇÃO AMBULATORIAL (ProducaoAmbulatorial)
    # =========================================================================
    # O BPA respeita a própria data do atendimento: só entra produção com
    # data_atendimento dentro da competência (como no arquivo oficial, em
    # que todo registro 03 tem a data no mês da competência do arquivo).
    query_prod = select(ProducaoAmbulatorial).where(
        ProducaoAmbulatorial.data_atendimento >= dt_inicio,
        ProducaoAmbulatorial.data_atendimento <= dt_fim,
    )
    if unidade_saude_id:
        query_prod = query_prod.where(ProducaoAmbulatorial.unidade_saude_id == unidade_saude_id)
    elif cnes_filtro:
        unis_cnes = db.exec(select(UnidadeSaude).where(UnidadeSaude.cnes == cnes_filtro)).all()
        u_ids = [u.id for u in unis_cnes if u.id]
        if u_ids:
            query_prod = query_prod.where(ProducaoAmbulatorial.unidade_saude_id.in_(u_ids))

    try:
        producoes_amb = list(db.exec(query_prod).all())
    except Exception:
        producoes_amb = []

    for p_amb in producoes_amb:
        if p_amb.id is not None and _ja_exportado(
            {"tipo": "producao_ambulatorial", "id": int(p_amb.id)}
        ):
            continue
        pac = get_paciente(p_amb.paciente_id)
        if eh_paciente_teste(pac):
            continue

        if not pac and p_amb.paciente_nome:
            pac = Paciente(
                nome=p_amb.paciente_nome,
                cpf=getattr(p_amb, "paciente_cpf", "") or "",
                cns=p_amb.paciente_cns or "",
                nascimento=p_amb.paciente_data_nascimento or date(1980, 1, 1),
                sexo=p_amb.paciente_sexo or "M",
                municipio=p_amb.paciente_municipio_ibge or cfg["ibge"],
                cep=getattr(p_amb, "paciente_cep", "") or cfg["cep_padrao"],
                endereco=getattr(p_amb, "paciente_logradouro", "") or "",
                endereco_numero=getattr(p_amb, "paciente_numero", "") or "",
                complemento=getattr(p_amb, "paciente_complemento", "") or "",
                bairro=getattr(p_amb, "paciente_bairro", "") or "",
                telefone=getattr(p_amb, "paciente_telefone", "") or "",
            )

        med = get_medico(p_amb.medico_id) if p_amb.medico_id else None
        u_exec = get_unidade(p_amb.unidade_saude_id) if p_amb.unidade_saude_id else None
        eq_exec = get_equipe(p_amb.equipe_id) if p_amb.equipe_id else None

        cnes_exec = (
            limpar_numeros(getattr(u_exec, "cnes", ""))
            or cnes_filtro
            or cfg["cnes_sms"]
        )
        cns_prof = (
            limpar_numeros(getattr(med, "cns", ""))
            or cfg["cns_lab"]
        )
        cbo_prof = (
            limpar_numeros(p_amb.cbo_codigo)
            or limpar_numeros(getattr(med, "cbo_codigo", ""))
            or "225142"
        )

        proc_orig = get_procedimento_por_codigo(p_amb.procedimento_codigo)
        if not proc_orig and getattr(p_amb, "procedimento_id", None):
            proc_orig = get_procedimento(p_amb.procedimento_id)

        cod_proc = _resolver_codigo_sigtap_efetivo(limpar_numeros(p_amb.procedimento_codigo).rjust(10, "0"), proc_orig)
        if _eh_procedimento_extra_sus_sem_bpa(cod_proc, proc_orig):
            # Procedimento extra-tabela SUS sem código SIGTAP válido não pode constar no arquivo BPA
            continue
        proc = get_procedimento_por_codigo(cod_proc) or proc_orig
        desc_proc = p_amb.procedimento_nome or (proc_orig.descricao if proc_orig else (proc.descricao if proc else f"PROCEDIMENTO {cod_proc}"))
        qtd = p_amb.quantidade or 1
        total_ambulatorial_count += qtd
        if p_amb.id is not None:
            itens_remessa.append({"tipo": "producao_ambulatorial", "id": int(p_amb.id)})

        v_sa_comp = resolver_valor_sigtap_competencia(db, proc, yyyy_mm, mapa_comp=sigtap_comp_map)[0] if proc else 0.0
        vl_unit = float(
            p_amb.valor_unitario
            or v_sa_comp
            or (getattr(proc, "valor_combinado", 0.0) if proc else 0.0)
            or 0.0
        )
        vl_tot = round(p_amb.valor_total or (qtd * vl_unit), 2)

        instru = (p_amb.instrumento_registro or (proc.instrumento if proc else "BPA-C") or "BPA-C").upper()

        if instru == "BPA-I":
            serv_classif = ""
            if p_amb.servico_codigo:
                serv_classif = f"{p_amb.servico_codigo}{p_amb.classificacao_codigo or ''}"

            sem_cpf_flag = (getattr(p_amb, "paciente_sem_cpf", "N") or "N").strip().upper() == "S"
            cpf_eff = "" if sem_cpf_flag else (getattr(p_amb, "paciente_cpf", "") or getattr(pac, "cpf", ""))

            raw_bpai.append({
                "origem_tipo": "Ambulatório Clínico (BPA-I)",
                "cnes": cnes_exec,
                "cns_profissional": cns_prof,
                "cbo_profissional": cbo_prof,
                "data_atendimento": p_amb.data_atendimento,
                "procedimento": cod_proc,
                "descricao_procedimento": desc_proc,
                "paciente": pac,
                "quantidade": qtd,
                "valor_unitario": vl_unit,
                "valor_total": vl_tot,
                "cid": p_amb.cid10 or "",
                "numero_autorizacao": p_amb.numero_autorizacao or "",
                "servico_classificacao": serv_classif,
                "carater_atendimento": getattr(p_amb, "carater_atendimento", "01") or "01",
                "raca_cor": getattr(p_amb, "paciente_raca_cor", "01") or "01",
                "etnia_indigena": getattr(p_amb, "paciente_etnia", "") or "",
                "nacionalidade": getattr(p_amb, "paciente_nacionalidade", "010") or "010",
                "ine": getattr(eq_exec, "ine", "") or "",
                "cpf_override": cpf_eff,
                "sem_cpf": sem_cpf_flag,
                "cep": getattr(p_amb, "paciente_cep", "") or getattr(pac, "cep", None) or cfg["cep_padrao"],
                "logradouro": getattr(p_amb, "paciente_logradouro", "") or getattr(pac, "endereco", ""),
                "complemento": getattr(p_amb, "paciente_complemento", "") or getattr(pac, "complemento", ""),
                "numero": getattr(p_amb, "paciente_numero", "") or getattr(pac, "endereco_numero", ""),
                "bairro": getattr(p_amb, "paciente_bairro", "") or getattr(pac, "bairro", ""),
                "telefone": getattr(p_amb, "paciente_telefone", "") or getattr(pac, "telefone", None),
            })
        else:
            idade_bpac = int(getattr(p_amb, "idade_paciente_informada", None) or 0)
            if not idade_bpac:
                # Sem idade informada no lançamento, agrupa pela idade real
                # do paciente no atendimento (consolidação por idade do BPA-C).
                idade_bpac = calcular_idade_em_anos(
                    getattr(pac, "nascimento", None), p_amb.data_atendimento
                )
            chave = (cnes_exec, cbo_prof, cod_proc, idade_bpac)
            if chave not in raw_bpac:
                raw_bpac[chave] = {
                    "origem_tipo": "Ambulatório Clínico (BPA-C)",
                    "cnes": cnes_exec,
                    "cbo": cbo_prof,
                    "procedimento": cod_proc,
                    "descricao_procedimento": desc_proc,
                    "quantidade": 0,
                    "idade": idade_bpac,
                    "valor_unitario": vl_unit,
                    "valor_total": 0.0,
                }
            raw_bpac[chave]["quantidade"] += qtd
            raw_bpac[chave]["valor_total"] = round(raw_bpac[chave]["quantidade"] * vl_unit, 2)

    # =========================================================================
    # 2. COLETA EXAMES LABORATORIAIS (SolicitacaoMestre + ItemSolic)
    # =========================================================================
    query_lab = select(SolicitacaoMestre).where(
        SolicitacaoMestre.status.in_(["coletado", "realizado"]),
        SolicitacaoMestre.data_agendada >= dt_inicio,
        SolicitacaoMestre.data_agendada <= dt_fim,
    )
    if unidade_saude_id:
        query_lab = query_lab.where(SolicitacaoMestre.unidade_saude_id == unidade_saude_id)

    solicitacoes = list(db.exec(query_lab).all())

    for solic in solicitacoes:
        pac = get_paciente(solic.paciente_id)
        if eh_paciente_teste(pac):
            continue

        # CNES do registro = estabelecimento EXECUTANTE (laboratório), não a
        # PSF solicitante: padrão configurável 2172909 (Centro Diagnóstico),
        # como no arquivo BPA do sistema anterior. Fallbacks só se o parâmetro
        # estiver vazio (não ocorre com o padrão atual).
        u_solic = get_unidade(solic.unidade_saude_id) if solic.unidade_saude_id else None
        cnes_lab = (
            limpar_numeros(cfg.get("cnes_lab", ""))
            or limpar_numeros(getattr(u_solic, "cnes", ""))
            or cnes_filtro
            or cfg["cnes_sms"]
        )

        itens = list(db.exec(select(ItemSolic).where(ItemSolic.solicitacao_id == solic.id)).all())
        for it in itens:
            if it.id is not None and _ja_exportado({"tipo": "lab_item", "id": int(it.id)}):
                continue
            proc_orig = get_procedimento(it.sigtap_id)
            if not proc_orig:
                continue

            qtd = it.quantidade or 1
            instrumento = _instrumento_efetivo_lab(proc_orig)
            codigo_proc = _resolver_codigo_sigtap_efetivo(proc_orig.codigo.strip(), proc_orig)
            if _eh_procedimento_extra_sus_sem_bpa(codigo_proc, proc_orig):
                # Exame extra-tabela SUS (ex: CA 15-3, D-Dímero) sem código SIGTAP não vai ao BPA/SIA
                continue
            proc = get_procedimento_por_codigo(codigo_proc) or proc_orig
            total_exames_count += qtd
            if it.id is not None:
                itens_remessa.append(
                    {
                        "tipo": "lab_item",
                        "id": int(it.id),
                        "solicitacao_id": int(solic.id) if solic.id is not None else None,
                    }
                )

            v_sa_comp = resolver_valor_sigtap_competencia(db, proc, yyyy_mm, mapa_comp=sigtap_comp_map)[0] if proc else 0.0
            vl_unit = float(
                v_sa_comp
                or getattr(proc, "vl_sa", 0.0)
                or getattr(proc, "valor_ambulatorial", 0.0)
                or getattr(proc_orig, "valor_combinado", 0.0)
                or 0.0
            )

            if instrumento == "BPA-I":
                raw_bpai.append({
                    "origem_tipo": "Laboratório (BPA-I)",
                    "cnes": cnes_lab,
                    "cns_profissional": cfg["cns_lab"],
                    "cbo_profissional": cfg["cbo_lab"],
                    "data_atendimento": solic.data_agendada,
                    "procedimento": codigo_proc,
                    "descricao_procedimento": proc_orig.descricao,
                    "paciente": pac,
                    "quantidade": qtd,
                    "valor_unitario": vl_unit,
                    "valor_total": round(qtd * vl_unit, 2),
                    "cid": "",
                    "numero_autorizacao": "",
                    "servico_classificacao": "",
                })
            else:
                cbo = cfg["cbo_lab"]
                # BPA-C consolidado por CNES + CBO + procedimento + IDADE
                # (Manual BPA/DATASUS; igual ao arquivo do sistema anterior).
                idade_pac = calcular_idade_em_anos(
                    getattr(pac, "nascimento", None), solic.data_agendada
                )
                chave = (cnes_lab, cbo, codigo_proc, idade_pac)
                if chave not in raw_bpac:
                    raw_bpac[chave] = {
                        "origem_tipo": "Laboratório (BPA-C)",
                        "cnes": cnes_lab,
                        "cbo": cbo,
                        "procedimento": codigo_proc,
                        "descricao_procedimento": proc_orig.descricao,
                        "quantidade": 0,
                        "idade": idade_pac,
                        "valor_unitario": vl_unit,
                        "valor_total": 0.0,
                    }
                raw_bpac[chave]["quantidade"] += qtd
                raw_bpac[chave]["valor_total"] = round(raw_bpac[chave]["quantidade"] * vl_unit, 2)

    # =========================================================================
    # 3. COLETA VIAGENS TFD (Grupo 08)
    # =========================================================================
    deve_incluir_tfd = True
    if unidade_saude_id:
        if cnes_filtro not in (cfg["cnes_tfd"], cfg["cnes_sms"]):
            deve_incluir_tfd = False

    if deve_incluir_tfd:
        viagens = list(
            db.exec(
                select(Viagem).where(
                    Viagem.status.in_(["realizada", "concluida"]),
                    Viagem.data_viagem >= dt_inicio,
                    Viagem.data_viagem <= dt_fim,
                )
            ).all()
        )

        proc_tfd_user = db.exec(
            select(SigtapProcedimento).where(
                SigtapProcedimento.codigo == COD_DESLOC_PACIENTE
            )
        ).first()
        vl_tfd_user = float(
            resolver_valor_sigtap_competencia(
                db, proc_tfd_user, yyyy_mm, mapa_comp=sigtap_comp_map
            )[0]
            or VALOR_UNITARIO_DESLOCAMENTO
        )

        proc_tfd_acomp = db.exec(
            select(SigtapProcedimento).where(
                SigtapProcedimento.codigo == COD_DESLOC_ACOMPANHANTE
            )
        ).first()
        vl_tfd_acomp = float(
            resolver_valor_sigtap_competencia(
                db, proc_tfd_acomp, yyyy_mm, mapa_comp=sigtap_comp_map
            )[0]
            or VALOR_UNITARIO_DESLOCAMENTO
        )

        vistos_tfd: set[tuple[int, int, str]] = set()

        def _adicionar_bpai_tfd(
            *,
            paciente: Paciente,
            codigo: str,
            quantidade: int,
            valor_unitario: float,
            origem_tipo: str,
            descricao: str,
            registro_exportacao: dict,
        ) -> bool:
            pid = int(paciente.id) if getattr(paciente, "id", None) else id(paciente)
            chave = (int(v.id or 0), pid, codigo)
            if chave in vistos_tfd:
                return False
            if _ja_exportado(registro_exportacao):
                return False
            vistos_tfd.add(chave)
            itens_remessa.append(registro_exportacao)
            raw_bpai.append({
                "origem_tipo": origem_tipo,
                "cnes": cfg["cnes_tfd"],
                "cns_profissional": cfg["cns_tfd"],
                "cbo_profissional": cfg["cbo_tfd"],
                "data_atendimento": v.data_viagem,
                "procedimento": codigo,
                "descricao_procedimento": descricao,
                "paciente": paciente,
                "quantidade": quantidade,
                "valor_unitario": valor_unitario,
                "valor_total": round(quantidade * valor_unitario, 2),
                "cid": "",
                "numero_autorizacao": "",
                "servico_classificacao": "",
            })
            return True

        for v in viagens:
            passageiros = list(
                db.exec(
                    select(ViagemPaciente).where(
                        ViagemPaciente.viagem_id == v.id
                    )
                ).all()
            )
            qtd_pac, qtd_acomp = obter_quantidades_deslocamento_pac_acomp(
                v.destino, db=db
            )

            for vp in passageiros:
                if not getattr(vp, "presente", True):
                    continue

                pac = get_paciente(vp.paciente_id)
                if not pac or eh_paciente_teste(pac):
                    continue

                # A importação antiga criou acompanhantes como linhas separadas
                # com tratamento "Acompanhante". Nesse caso, esta linha inteira
                # é o acompanhante e não pode ser faturada como paciente.
                if viagem_paciente_eh_acompanhante(vp):
                    if _adicionar_bpai_tfd(
                        paciente=pac,
                        codigo=COD_DESLOC_ACOMPANHANTE,
                        quantidade=qtd_acomp,
                        valor_unitario=vl_tfd_acomp,
                        origem_tipo="TFD - Deslocamento Acompanhante",
                        descricao=descricao_deslocamento(v.destino, True),
                        registro_exportacao={
                            "tipo": "tfd",
                            "viagem_paciente_id": int(vp.id) if vp.id is not None else None,
                            "codigo": COD_DESLOC_ACOMPANHANTE,
                            "paciente_id": int(pac.id) if pac.id is not None else None,
                        },
                    ):
                        total_viagens_passageiros += 1
                    continue

                if _adicionar_bpai_tfd(
                    paciente=pac,
                    codigo=COD_DESLOC_PACIENTE,
                    quantidade=qtd_pac,
                    valor_unitario=vl_tfd_user,
                    origem_tipo="TFD - Deslocamento Usuário",
                    descricao=descricao_deslocamento(v.destino, False),
                    registro_exportacao={
                        "tipo": "tfd",
                        "viagem_paciente_id": int(vp.id) if vp.id is not None else None,
                        "codigo": COD_DESLOC_PACIENTE,
                        "paciente_id": int(pac.id) if pac.id is not None else None,
                    },
                ):
                    total_viagens_passageiros += 1

                tem_acomp = bool(
                    vp.acompanhante or vp.acompanhante_id or vp.acompanhante_cpf
                )
                if not tem_acomp:
                    continue

                pac_acomp = (
                    get_paciente(vp.acompanhante_id) if vp.acompanhante_id else None
                )
                if pac_acomp and eh_paciente_teste(pac_acomp):
                    continue

                if not pac_acomp:
                    pac_acomp = Paciente(
                        nome=remover_acentos(
                            vp.acompanhante
                            or (pac.nome + " ACOMPANHANTE" if pac else "ACOMPANHANTE")
                        ),
                        cpf=limpar_numeros(vp.acompanhante_cpf),
                        cns="",
                        nascimento=date(1980, 1, 1),
                        sexo="M",
                        endereco=pac.endereco if pac else "",
                        bairro=pac.bairro if pac else "",
                        cep=pac.cep if pac else cfg["cep_padrao"],
                        telefone=pac.telefone if pac else "",
                    )

                if _adicionar_bpai_tfd(
                    paciente=pac_acomp,
                    codigo=COD_DESLOC_ACOMPANHANTE,
                    quantidade=qtd_acomp,
                    valor_unitario=vl_tfd_acomp,
                    origem_tipo="TFD - Deslocamento Acompanhante",
                    descricao=descricao_deslocamento(v.destino, True),
                    registro_exportacao={
                        "tipo": "tfd",
                        "viagem_paciente_id": int(vp.id) if vp.id is not None else None,
                        "codigo": COD_DESLOC_ACOMPANHANTE,
                        # Acompanhante sintético (sem cadastro) é identificado pelo nome.
                        "paciente_id": int(pac_acomp.id) if getattr(pac_acomp, "id", None) is not None else None,
                        "paciente_nome": getattr(pac_acomp, "nome", "") or "",
                    },
                ):
                    total_viagens_passageiros += 1

    # =========================================================================
    # 4. CONSISTÊNCIA DE INSTRUMENTO + PAGINAÇÃO E FORMATAÇÃO (20 por folha)
    # =========================================================================
    # Portaria SAS/MS 1.362/2013: o mesmo procedimento, no mesmo CNES e na
    # mesma competência, não pode aparecer em BPA-C e BPA-I. Se um
    # procedimento com BPA-C permitido caiu nos dois instrumentos (ex.:
    # lançado como BPA-I na produção ambulatorial e como BPA-C no lab),
    # consolida tudo em BPA-C (agrupando por idade).
    chaves_bpac = {(v["cnes"], v["procedimento"]) for v in raw_bpac.values()}
    if chaves_bpac and raw_bpai:
        restantes: list[dict] = []
        for item in list(raw_bpai):
            chave = (item["cnes"], item["procedimento"])
            proc_ch = get_procedimento_por_codigo(item["procedimento"])
            if chave in chaves_bpac and "BPA-C" in _instrumentos_permitidos(proc_ch):
                idade_i = calcular_idade_em_anos(
                    getattr(item["paciente"], "nascimento", None), item["data_atendimento"]
                )
                chave_c = (item["cnes"], item["cbo_profissional"], item["procedimento"], idade_i)
                if chave_c not in raw_bpac:
                    raw_bpac[chave_c] = {
                        "origem_tipo": item["origem_tipo"],
                        "cnes": item["cnes"],
                        "cbo": item["cbo_profissional"],
                        "procedimento": item["procedimento"],
                        "descricao_procedimento": item["descricao_procedimento"],
                        "quantidade": 0,
                        "idade": idade_i,
                        "valor_unitario": item["valor_unitario"],
                        "valor_total": 0.0,
                    }
                raw_bpac[chave_c]["quantidade"] += item["quantidade"]
                raw_bpac[chave_c]["valor_total"] = round(
                    raw_bpac[chave_c]["quantidade"] * raw_bpac[chave_c]["valor_unitario"], 2
                )
            else:
                restantes.append(item)
        raw_bpai = restantes

    # Ordem de emissão (como no arquivo do sistema anterior): blocos por CNES
    # em ordem crescente; dentro de cada CNES, registros 02 (BPA-C) e depois
    # 03 (BPA-I). Folha sequencial global contínua (20 linhas/folha), sem
    # salto de folha entre tipos ou CNES.
    LINHAS_POR_FOLHA = 20
    folha_atual = 1
    linha_atual = 1

    registros_02_formatados: list[str] = []
    registros_03_formatados: list[str] = []
    lista_itens_bpac_resumo: list[dict] = []
    lista_itens_bpai_resumo: list[dict] = []
    todas_as_linhas: list[str] = []

    itens_02_sorted = sorted(
        raw_bpac.values(),
        key=lambda x: (x["cnes"], x["procedimento"], x["cbo"], x.get("idade", 0)),
    )
    itens_03_sorted = sorted(
        raw_bpai,
        key=lambda x: (x["cnes"], str(x["data_atendimento"]), x["procedimento"], getattr(x["paciente"], "nome", "")),
    )
    cnes_em_ordem = sorted({i["cnes"] for i in itens_02_sorted} | {i["cnes"] for i in itens_03_sorted})

    def _proxima_linha() -> tuple[int, int]:
        nonlocal folha_atual, linha_atual
        if linha_atual > LINHAS_POR_FOLHA:
            folha_atual += 1
            linha_atual = 1
        folha_i, linha_i = folha_atual, linha_atual
        linha_atual += 1
        return folha_i, linha_i

    for cnes_bloco in cnes_em_ordem:
        for item in [i for i in itens_02_sorted if i["cnes"] == cnes_bloco]:
            folha_i, linha_i = _proxima_linha()
            reg_str = formatar_registro_02(
                cnes=item["cnes"],
                competencia_aaaamm=aaaamm,
                cbo=item["cbo"],
                folha=folha_i,
                linha_num=linha_i,
                procedimento=item["procedimento"],
                quantidade=item["quantidade"],
                idade=item.get("idade", 0),
            )
            registros_02_formatados.append(reg_str)
            todas_as_linhas.append(reg_str)
            lista_itens_bpac_resumo.append({
                "folha": folha_i,
                "linha": linha_i,
                "cnes": item["cnes"],
                "cbo": item["cbo"],
                "procedimento": item["procedimento"],
                "descricao": item["descricao_procedimento"],
                "quantidade": item["quantidade"],
                "valor_unitario": item["valor_unitario"],
                "valor_total": item["valor_total"],
                "origem": item["origem_tipo"],
            })

        for item in [i for i in itens_03_sorted if i["cnes"] == cnes_bloco]:
            folha_i, linha_i = _proxima_linha()
            p: Paciente = item["paciente"]
            dt_atend = item["data_atendimento"]
            idade = calcular_idade_em_anos(getattr(p, "nascimento", None), dt_atend)
            cpf_eff = item.get("cpf_override") if "cpf_override" in item else getattr(p, "cpf", None)
            reg_str = formatar_registro_03(
                cnes=item["cnes"],
                competencia_aaaamm=aaaamm,
                cns_profissional=item["cns_profissional"],
                cbo_profissional=item["cbo_profissional"],
                data_atendimento=dt_atend,
                folha=folha_i,
                linha_num=linha_i,
                procedimento=item["procedimento"],
                cns_paciente=getattr(p, "cns", None),
                sexo=getattr(p, "sexo", "M"),
                codigo_ibge=getattr(p, "municipio", None) or cfg["ibge"],
                cid=item.get("cid"),
                idade=idade,
                quantidade=item["quantidade"],
                carater_atendimento=item.get("carater_atendimento", "01"),
                numero_autorizacao=item.get("numero_autorizacao", ""),
                nome_paciente=getattr(p, "nome", ""),
                data_nascimento=getattr(p, "nascimento", None),
                raca_cor=item.get("raca_cor", "01"),
                etnia_indigena=item.get("etnia_indigena", ""),
                nacionalidade=item.get("nacionalidade", "010"),
                servico_classificacao=item.get("servico_classificacao", ""),
                cep=item.get("cep") or getattr(p, "cep", None) or cfg["cep_padrao"],
                logradouro=item.get("logradouro") or getattr(p, "endereco", ""),
                complemento=item.get("complemento") or getattr(p, "complemento", ""),
                numero=item.get("numero") or getattr(p, "endereco_numero", ""),
                bairro=item.get("bairro") or getattr(p, "bairro", ""),
                telefone=item.get("telefone") or getattr(p, "telefone", None),
                cpf_paciente=cpf_eff,
                ine=item.get("ine", ""),
                sem_cpf=bool(item.get("sem_cpf", False)),
            )
            registros_03_formatados.append(reg_str)
            todas_as_linhas.append(reg_str)
            lista_itens_bpai_resumo.append({
                "folha": folha_i,
                "linha": linha_i,
                "cnes": item["cnes"],
                "cbo": item["cbo_profissional"],
                "data_atendimento": dt_atend.strftime("%Y-%m-%d") if isinstance(dt_atend, date) else str(dt_atend),
                "procedimento": item["procedimento"],
                "descricao": item["descricao_procedimento"],
                "paciente_nome": getattr(p, "nome", ""),
                "paciente_cpf": getattr(p, "cpf", ""),
                "paciente_cns": getattr(p, "cns", ""),
                "quantidade": item["quantidade"],
                "valor_unitario": item["valor_unitario"],
                "valor_total": item["valor_total"],
                "origem": item["origem_tipo"],
            })

    total_folhas_final = folha_atual
    total_linhas_arquivo = 1 + len(registros_02_formatados) + len(registros_03_formatados)

    # 5. Cálculo do Controle Oficial DATASUS
    controle_verificador = calcular_controle_bpa(lista_itens_bpac_resumo, lista_itens_bpai_resumo)

    # 6. Header 01 Oficial
    cnes_header = cnes_filtro or cfg["cnes_sms"]
    nome_header = (
        remover_acentos(unidade_selecionada.nome)[:30]
        if (unidade_selecionada and unidade_selecionada.nome)
        else cfg["nome_orgao"]
    )

    header_str = formatar_header_01(
        competencia_aaaamm=aaaamm,
        total_linhas_arquivo=total_linhas_arquivo,
        total_folhas_arquivo=total_folhas_final,
        controle_verificador=controle_verificador,
        cnes_sms=cnes_header,
        ibge=cfg["sigla_orgao"],
        cnpj=cfg["cnpj"],
        nome_sms=nome_header,
        destino=cfg["nome_destino"],
        tipo_prestador=cfg["tipo_destino"],
    )

    todas_linhas = [header_str] + todas_as_linhas
    conteudo_out_str = "\r\n".join(todas_linhas) + "\r\n"
    conteudo_out_bytes = conteudo_out_str.encode("iso-8859-1")

    # 7. Planilha CSV de Conferência
    csv_buffer = io.StringIO()
    csv_writer = csv.writer(csv_buffer, delimiter=";", quoting=csv.QUOTE_MINIMAL)
    csv_writer.writerow([
        "Tipo_Registro",
        "Folha",
        "Linha",
        "CNES",
        "Competencia",
        "CBO",
        "Codigo_Procedimento",
        "Descricao_Procedimento",
        "Instrumento",
        "Origem",
        "Data_Atendimento",
        "Paciente_Nome",
        "Paciente_CPF",
        "Paciente_CNS",
        "Quantidade",
        "Valor_Unitario_SUS",
        "Valor_Total_SUS",
    ])

    for it in lista_itens_bpac_resumo:
        csv_writer.writerow([
            "02 - BPA-C",
            it["folha"],
            it["linha"],
            it["cnes"],
            yyyy_mm,
            it["cbo"],
            it["procedimento"],
            it["descricao"],
            "BPA-C",
            it["origem"],
            f"{yyyy_mm}-01",
            "PRODUCAO CONSOLIDADA",
            "",
            "",
            it["quantidade"],
            f"{it['valor_unitario']:.2f}".replace(".", ","),
            f"{it['valor_total']:.2f}".replace(".", ","),
        ])

    for it in lista_itens_bpai_resumo:
        csv_writer.writerow([
            "03 - BPA-I",
            it["folha"],
            it["linha"],
            it["cnes"],
            yyyy_mm,
            it["cbo"],
            it["procedimento"],
            it["descricao"],
            "BPA-I",
            it["origem"],
            it["data_atendimento"],
            it["paciente_nome"],
            it["paciente_cpf"],
            it["paciente_cns"],
            it["quantidade"],
            f"{it['valor_unitario']:.2f}".replace(".", ","),
            f"{it['valor_total']:.2f}".replace(".", ","),
        ])

    conteudo_csv_str = csv_buffer.getvalue()
    conteudo_csv_bytes = conteudo_csv_str.encode("utf-8-sig")

    valor_total_estimado = round(
        sum(it["valor_total"] for it in lista_itens_bpac_resumo)
        + sum(it["valor_total"] for it in lista_itens_bpai_resumo),
        2,
    )

    sufixo_arq = f"_{cnes_header}" if unidade_saude_id else ""

    return {
        "competencia": yyyy_mm,
        "competencia_aaaamm": aaaamm,
        "unidade_saude_id": unidade_saude_id,
        "cnes_exportado": cnes_header,
        "total_linhas": total_linhas_arquivo,
        "total_folhas": total_folhas_final,
        "controle_verificador": controle_verificador,
        "total_procedimentos_bpa_c": len(registros_02_formatados),
        "total_procedimentos_bpa_i": len(registros_03_formatados),
        "total_exames": total_exames_count,
        "total_viagens_tfd": total_viagens_passageiros,
        "total_ambulatorial": total_ambulatorial_count,
        "total_geral_itens": len(registros_02_formatados) + len(registros_03_formatados),
        "valor_total_estimado": valor_total_estimado,
        "itens_bpa_c": lista_itens_bpac_resumo,
        "itens_bpa_i": lista_itens_bpai_resumo,
        "conteudo_out": conteudo_out_str,
        "conteudo_out_bytes": conteudo_out_bytes,
        "conteudo_csv": conteudo_csv_str,
        "conteudo_csv_bytes": conteudo_csv_bytes,
        "arquivo_nome_out": f"PA{cfg['ibge'][:6]}{sufixo_arq}.OUT",
        "arquivo_nome_csv": f"bpa_conferencia_{aaaamm}{sufixo_arq}.csv",
        "corte_em": corte_geracao.isoformat(),
        "corte_data": corte_geracao.date().isoformat(),
        "itens_remessa": itens_remessa,
        "total_itens_remessa": len(itens_remessa),
        "total_itens_ja_exportados": total_ja_exportados,
    }


def montar_preview_exportacao(dados: dict[str, Any]) -> dict[str, Any]:
    """Separa o conteúdo que será exportado em transporte TFD e produção dos pacientes.

    A prévia usa exatamente as linhas que entram no arquivo oficial (.OUT):
    os itens BPA-C consolidados e os itens BPA-I individualizados. O transporte
    TFD (deslocamento de usuário e acompanhante) aparece separado da produção
    assistencial, para conferência antes do download.
    """

    itens_c = dados.get("itens_bpa_c") or []
    itens_i = dados.get("itens_bpa_i") or []

    def _eh_transporte(item: dict[str, Any]) -> bool:
        return (item.get("origem") or "").strip().upper().startswith("TFD")

    transporte = [it for it in itens_i if _eh_transporte(it)]
    producao_individual = [it for it in itens_i if not _eh_transporte(it)]

    def _resumo(itens: list[dict[str, Any]]) -> dict[str, Any]:
        pacientes = {
            (it.get("paciente_cpf") or it.get("paciente_cns") or it.get("paciente_nome"))
            for it in itens
            if it.get("paciente_nome")
        }
        return {
            "total_itens": len(itens),
            "total_pacientes": len(pacientes),
            "total_quantidade": sum(int(it.get("quantidade") or 0) for it in itens),
            "valor_total": round(sum(float(it.get("valor_total") or 0) for it in itens), 2),
        }

    por_origem: dict[str, dict[str, Any]] = {}
    for item in transporte + producao_individual:
        chave = item.get("origem") or "Outros"
        atual = por_origem.setdefault(
            chave,
            {"origem": chave, "total_itens": 0, "total_quantidade": 0, "valor_total": 0.0},
        )
        atual["total_itens"] += 1
        atual["total_quantidade"] += int(item.get("quantidade") or 0)
        atual["valor_total"] += float(item.get("valor_total") or 0)

    for atual in por_origem.values():
        atual["valor_total"] = round(atual["valor_total"], 2)

    return {
        "transporte_tfd": {
            **_resumo(transporte),
            "itens": transporte,
        },
        "producao_pacientes": {
            **_resumo(producao_individual),
            "itens": producao_individual,
        },
        "producao_consolidada": {
            "total_itens": len(itens_c),
            "total_quantidade": sum(int(it.get("quantidade") or 0) for it in itens_c),
            "valor_total": round(
                sum(float(it.get("valor_total") or 0) for it in itens_c), 2
            ),
            "itens": itens_c,
        },
        "por_origem": sorted(
            por_origem.values(), key=lambda x: (-x["total_itens"], x["origem"])
        ),
        "total_geral_itens": len(itens_c) + len(itens_i),
        "valor_total_geral": round(
            sum(float(it.get("valor_total") or 0) for it in itens_c + itens_i), 2
        ),
    }


def obter_demonstrativo_faturamento(
    db: Session,
    competencia: str,
    unidade_saude_id: int | None = None,
) -> dict[str, Any]:
    """Retorna o demonstrativo formal de faturamento ambulatorial BPA por CNES e Geral.

    Lista todos os procedimentos com código SIGTAP, descrição, quantidade realizada,
    valor unitário ambulatorial (SA), valor hospitalar (SH), total em BRL,
    separados por Unidade/CNES e consolidado geral municipal.
    """
    aaaamm, yyyy_mm, dt_inicio, dt_fim = normalizar_competencia(competencia)
    cfg = _carregar_parametros_institucionais_bpa(db)

    # Mesmo encerramento aplicado na geração do .OUT: o demonstrativo precisa
    # refletir as viagens passadas como realizadas e os passageiros confirmados.
    try:
        from app.services.tfd_viagens_finalizacao import finalizar_viagens_passadas

        finalizar_viagens_passadas(db)
    except Exception:
        pass

    from app.services.sigtap_competencia_service import (
        carregar_mapa_sigtap_competencia,
        resolver_valor_sigtap_competencia,
    )

    sigtap_comp_map = carregar_mapa_sigtap_competencia(db, yyyy_mm)

    unidade_selecionada = db.get(UnidadeSaude, unidade_saude_id) if unidade_saude_id else None
    cnes_filtro = limpar_numeros(unidade_selecionada.cnes) if unidade_selecionada and unidade_selecionada.cnes else None

    # Mapeamento de unidades
    todas_unidades = db.exec(select(UnidadeSaude)).all()
    unidades_map = {u.id: u for u in todas_unidades if u.id}
    unidades_por_cnes = {limpar_numeros(u.cnes): u.nome for u in todas_unidades if u.cnes}

    # Estruturas de agregação
    # chave: (cnes, codigo_procedimento)
    agregado: dict[tuple[str, str], dict[str, Any]] = {}

    def get_nome_unidade(cnes_code: str) -> str:
        cnes_limpo = limpar_numeros(cnes_code)
        if cnes_limpo in unidades_por_cnes:
            return unidades_por_cnes[cnes_limpo]
        if cnes_limpo == cfg["cnes_sms"]:
            return f"SECRETARIA MUNICIPAL DE SAUDE DE {remover_acentos(cfg['cidade'])}"
        if cnes_limpo == cfg["cnes_tfd"]:
            return "CENTRAL DE REGULACAO E TRANSPORTE TFD"
        return f"UNIDADE CNES {cnes_code}"

    # Cache de procedimento SIGTAP
    sigtap_cache: dict[str, SigtapProcedimento | None] = {}
    from app.services.sigtap_competencia_service import (
        carregar_mapa_sigtap_competencia,
        resolver_valor_sigtap_competencia,
    )

    sigtap_comp_map_demo = carregar_mapa_sigtap_competencia(db, yyyy_mm)

    def get_sigtap(cod: str) -> SigtapProcedimento | None:
        c_limpo = limpar_numeros(cod).zfill(10)
        if c_limpo not in sigtap_cache:
            proc = db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == c_limpo)).first()
            if not proc:
                proc = db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == cod.strip())).first()
            sigtap_cache[c_limpo] = proc
        return sigtap_cache[c_limpo]

    # 1. Produções Ambulatoriais Clínicas (pela data do atendimento, como no .OUT)
    query_prod = select(ProducaoAmbulatorial).where(
        ProducaoAmbulatorial.data_atendimento >= dt_inicio,
        ProducaoAmbulatorial.data_atendimento <= dt_fim,
    )
    if unidade_saude_id:
        query_prod = query_prod.where(ProducaoAmbulatorial.unidade_saude_id == unidade_saude_id)

    try:
        prods_amb = list(db.exec(query_prod).all())
    except Exception:
        prods_amb = []

    for p in prods_amb:
        u = unidades_map.get(p.unidade_saude_id) if p.unidade_saude_id else None
        cnes_u = limpar_numeros(getattr(u, "cnes", "")) or cnes_filtro or cfg["cnes_sms"]
        cod_orig = limpar_numeros(p.procedimento_codigo).zfill(10)
        proc_orig = get_sigtap(cod_orig)
        cod = _resolver_codigo_sigtap_efetivo(cod_orig, proc_orig)
        if _eh_procedimento_extra_sus_sem_bpa(cod, proc_orig):
            continue
        proc = get_sigtap(cod) or proc_orig

        v_sa_c, _, v_sh_c = resolver_valor_sigtap_competencia(db, proc, yyyy_mm, mapa_comp=sigtap_comp_map_demo) if proc else (0.0, 0.0, 0.0)
        vl_sa = float(
            p.valor_unitario
            or v_sa_c
            or (getattr(proc, "valor_combinado", 0.0) if proc else 0.0)
            or 0.0
        )
        vl_sh = float(v_sh_c or 0.0)

        chave = (cnes_u, cod)
        if chave not in agregado:
            agregado[chave] = {
                "cnes": cnes_u,
                "unidade_nome": get_nome_unidade(cnes_u),
                "codigo": cod,
                "descricao": p.procedimento_nome or (proc.descricao if proc else f"PROCEDIMENTO {cod}"),
                "instrumento": (p.instrumento_registro or (proc.instrumento if proc else "BPA-C") or "BPA-C").upper(),
                "quantidade": 0,
                "valor_ambulatorial": vl_sa,
                "valor_hospitalar": vl_sh,
                "valor_total": 0.0,
                "origem": "Ambulatório",
            }
        agregado[chave]["quantidade"] += p.quantidade or 1
        agregado[chave]["valor_total"] = round(agregado[chave]["quantidade"] * vl_sa, 2)

    # 2. Exames Laboratoriais
    query_lab = select(SolicitacaoMestre).where(
        SolicitacaoMestre.status.in_(["coletado", "realizado"]),
        SolicitacaoMestre.data_agendada >= dt_inicio,
        SolicitacaoMestre.data_agendada <= dt_fim,
    )
    if unidade_saude_id:
        query_lab = query_lab.where(SolicitacaoMestre.unidade_saude_id == unidade_saude_id)

    solics_lab = list(db.exec(query_lab).all())
    for s in solics_lab:
        u = unidades_map.get(s.unidade_saude_id) if s.unidade_saude_id else None
        # Coerente com a geração do .OUT: exame sai no CNES executante (lab).
        cnes_u = (
            limpar_numeros(cfg.get("cnes_lab", ""))
            or limpar_numeros(getattr(u, "cnes", ""))
            or cnes_filtro
            or cfg["cnes_sms"]
        )

        itens = list(db.exec(select(ItemSolic).where(ItemSolic.solicitacao_id == s.id)).all())
        for it in itens:
            proc_orig = db.get(SigtapProcedimento, it.sigtap_id)
            if not proc_orig:
                continue

            cod = _resolver_codigo_sigtap_efetivo(limpar_numeros(proc_orig.codigo).zfill(10), proc_orig)
            if _eh_procedimento_extra_sus_sem_bpa(cod, proc_orig):
                continue
            proc = get_sigtap(cod) or proc_orig
            v_sa_c, _, v_sh_c = resolver_valor_sigtap_competencia(db, proc, yyyy_mm, mapa_comp=sigtap_comp_map_demo)
            vl_sa = float(
                v_sa_c
                or getattr(proc, "vl_sa", 0.0)
                or getattr(proc_orig, "valor_combinado", 0.0)
                or 0.0
            )
            vl_sh = float(v_sh_c or 0.0)

            chave = (cnes_u, cod)
            if chave not in agregado:
                agregado[chave] = {
                    "cnes": cnes_u,
                    "unidade_nome": get_nome_unidade(cnes_u),
                    "codigo": cod,
                    "descricao": proc_orig.descricao,
                    "instrumento": _instrumento_efetivo_lab(proc_orig),
                    "quantidade": 0,
                    "valor_ambulatorial": vl_sa,
                    "valor_hospitalar": vl_sh,
                    "valor_total": 0.0,
                    "origem": "Laboratório",
                }
            agregado[chave]["quantidade"] += it.quantidade or 1
            agregado[chave]["valor_total"] = round(agregado[chave]["quantidade"] * vl_sa, 2)

    # 3. Viagens TFD
    deve_incluir_tfd = True
    if unidade_saude_id:
        if cnes_filtro not in (cfg["cnes_tfd"], cfg["cnes_sms"]):
            deve_incluir_tfd = False

    if deve_incluir_tfd:
        viagens = list(
            db.exec(
                select(Viagem).where(
                    Viagem.status.in_(["realizada", "concluida"]),
                    Viagem.data_viagem >= dt_inicio,
                    Viagem.data_viagem <= dt_fim,
                )
            ).all()
        )

        proc_tfd_user = db.exec(
            select(SigtapProcedimento).where(
                SigtapProcedimento.codigo == COD_DESLOC_PACIENTE
            )
        ).first()
        vl_user = float(
            resolver_valor_sigtap_competencia(
                db, proc_tfd_user, yyyy_mm, mapa_comp=sigtap_comp_map_demo
            )[0]
            or VALOR_UNITARIO_DESLOCAMENTO
        )

        proc_tfd_acomp = db.exec(
            select(SigtapProcedimento).where(
                SigtapProcedimento.codigo == COD_DESLOC_ACOMPANHANTE
            )
        ).first()
        vl_acomp = float(
            resolver_valor_sigtap_competencia(
                db, proc_tfd_acomp, yyyy_mm, mapa_comp=sigtap_comp_map_demo
            )[0]
            or VALOR_UNITARIO_DESLOCAMENTO
        )

        def _agregar_tfd(
            *,
            codigo: str,
            quantidade: int,
            valor_unitario: float,
            descricao: str,
        ) -> None:
            chave = (cfg["cnes_tfd"], codigo)
            if chave not in agregado:
                agregado[chave] = {
                    "cnes": cfg["cnes_tfd"],
                    "unidade_nome": get_nome_unidade(cfg["cnes_tfd"]),
                    "codigo": codigo,
                    "descricao": descricao,
                    "instrumento": "BPA-I",
                    "quantidade": 0,
                    "valor_ambulatorial": valor_unitario,
                    "valor_hospitalar": 0.0,
                    "valor_total": 0.0,
                    "origem": "TFD / Transporte",
                }
            agregado[chave]["quantidade"] += quantidade
            agregado[chave]["valor_total"] = round(
                agregado[chave]["quantidade"] * valor_unitario, 2
            )

        for v in viagens:
            qtd_pac, qtd_acomp = obter_quantidades_deslocamento_pac_acomp(
                v.destino, db=db
            )
            passageiros = list(
                db.exec(
                    select(ViagemPaciente).where(
                        ViagemPaciente.viagem_id == v.id
                    )
                ).all()
            )

            for vp in passageiros:
                if not getattr(vp, "presente", True):
                    continue

                if viagem_paciente_eh_acompanhante(vp):
                    _agregar_tfd(
                        codigo=COD_DESLOC_ACOMPANHANTE,
                        quantidade=qtd_acomp,
                        valor_unitario=vl_acomp,
                        descricao=descricao_deslocamento(v.destino, True),
                    )
                    continue

                _agregar_tfd(
                    codigo=COD_DESLOC_PACIENTE,
                    quantidade=qtd_pac,
                    valor_unitario=vl_user,
                    descricao=descricao_deslocamento(v.destino, False),
                )

                if vp.acompanhante or vp.acompanhante_id or vp.acompanhante_cpf:
                    _agregar_tfd(
                        codigo=COD_DESLOC_ACOMPANHANTE,
                        quantidade=qtd_acomp,
                        valor_unitario=vl_acomp,
                        descricao=descricao_deslocamento(v.destino, True),
                    )

    # 4. Agrupamento por CNES e Consolidação
    itens_lista = sorted(agregado.values(), key=lambda x: (x["cnes"], x["codigo"]))

    grupos_por_cnes_dict: dict[str, dict[str, Any]] = {}
    for item in itens_lista:
        cnes_k = item["cnes"]
        if cnes_k not in grupos_por_cnes_dict:
            # Encontra id da unidade se houver
            uid_found = None
            for u in todas_unidades:
                if limpar_numeros(u.cnes) == cnes_k:
                    uid_found = u.id
                    break

            grupos_por_cnes_dict[cnes_k] = {
                "cnes": cnes_k,
                "unidade_id": uid_found,
                "unidade_nome": item["unidade_nome"],
                "total_procedimentos": 0,
                "quantidade_total": 0,
                "valor_total": 0.0,
                "procedimentos": [],
            }
        grupos_por_cnes_dict[cnes_k]["procedimentos"].append(item)
        grupos_por_cnes_dict[cnes_k]["total_procedimentos"] += 1
        grupos_por_cnes_dict[cnes_k]["quantidade_total"] += item["quantidade"]
        grupos_por_cnes_dict[cnes_k]["valor_total"] = round(
            grupos_por_cnes_dict[cnes_k]["valor_total"] + item["valor_total"], 2
        )

    por_cnes_lista = sorted(grupos_por_cnes_dict.values(), key=lambda x: x["cnes"])

    total_procs_distintos = len({it["codigo"] for it in itens_lista})
    qtd_total_geral = sum(it["quantidade"] for it in itens_lista)
    valor_total_amb = round(sum(it["valor_total"] for it in itens_lista), 2)
    valor_total_hosp = round(sum(it["quantidade"] * it["valor_hospitalar"] for it in itens_lista), 2)
    valor_total_geral = round(valor_total_amb + valor_total_hosp, 2)

    return {
        "competencia": yyyy_mm,
        "competencia_aaaamm": aaaamm,
        "unidade_saude_id": unidade_saude_id,
        "unidade_nome": unidade_selecionada.nome if unidade_selecionada else "Todas as Unidades (Geral do Município)",
        "cnes_filtro": cnes_filtro or cfg["cnes_sms"],
        "municipio": cfg["cidade"],
        "uf": cfg["uf"],
        "ibge": cfg["ibge"],
        "data_emissao": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        "total_procedimentos_distintos": total_procs_distintos,
        "total_linhas_demonstrativo": len(itens_lista),
        "quantidade_total_geral": qtd_total_geral,
        "valor_total_ambulatorial": valor_total_amb,
        "valor_total_hospitalar": valor_total_hosp,
        "valor_total_geral": valor_total_geral,
        "itens": itens_lista,
        "por_cnes": por_cnes_lista,
    }
