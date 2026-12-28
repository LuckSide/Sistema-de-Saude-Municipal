"""Motor de Processamento de PDF e Match Automatizado de Laudos Laboratoriais.

Subagente 1: Engenharia de Extração de PDF e Cruzamento Clínico.
Implementa:
- Extração de texto de PDFs via Poppler pdftotext (com fallbacks);
- Match determinístico e probabilístico dos dados do paciente (CPF, CNS, Nome);
- Conferência cruzada entre exames solicitados no pedido e termos técnicos no laudo;
- Detecção de exames faltantes e exames adicionais/particulares misturados.
"""

from __future__ import annotations

import logging
import re
import subprocess
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    from app.models.lab_exames import SigtapProcedimento
    from app.models.lab_fase6 import ItemSolic
    from app.models.tfd import Paciente

logger = logging.getLogger("pdf_laudo_matcher")


# ==============================================================================
# 1. EXTRAÇÃO DE TEXTO DO PDF
# ==============================================================================

def extrair_texto_pdf(pdf_bytes: bytes) -> str:
    """Extrai o conteúdo textual de um binário PDF com fallback transparente."""
    if not pdf_bytes:
        return ""

    # Estratégia Primária: pdftotext nativo do sistema (rápido, preserva layout e UTF-8)
    try:
        proc = subprocess.run(
            ["pdftotext", "-layout", "-enc", "UTF-8", "-", "-"],
            input=pdf_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=12,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout:
            texto = proc.stdout.decode("utf-8", errors="replace").strip()
            if len(texto) > 20:
                logger.debug("Texto extraído com sucesso via pdftotext (%d caracteres).", len(texto))
                return texto
    except Exception as e:
        logger.warning("Falha ao invocar pdftotext: %s. Tentando fallback...", e)

    # Estratégia Secundária: pypdf (caso esteja instalado)
    try:
        import io
        import pypdf

        leitor = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        paginas = [p.extract_text() or "" for p in leitor.pages]
        texto = "\n".join(paginas).strip()
        if len(texto) > 20:
            return texto
    except ImportError:
        pass
    except Exception as e:
        logger.warning("Falha no fallback pypdf: %s", e)

    # Estratégia Terciária: Parser simples de streams PDF em Python puro
    try:
        import zlib

        texto_blocos = []
        # Encontra blocos de stream descompactados
        for m in re.finditer(rb"stream[\r\n]+(.*?)[\r\n]+endstream", pdf_bytes, re.DOTALL):
            stream_data = m.group(1)
            try:
                decomp = zlib.decompress(stream_data)
                # Extrai texto dentro de operadores Tj e TJ
                strings = re.findall(rb"\((.*?)\)\s*Tj", decomp)
                for s in strings:
                    texto_blocos.append(s.decode("latin1", errors="ignore"))
            except Exception:
                continue
        texto = "\n".join(texto_blocos).strip()
        if len(texto) > 10:
            return texto
    except Exception as e:
        logger.warning("Falha no parser interno de stream: %s", e)

    return ""


class PdfUniaoError(ValueError):
    """Erro amigável ao unificar vários laudos PDF enviados pelo laboratório."""


def unificar_pdfs_laudo(arquivos: list[tuple[str, bytes]]) -> tuple[bytes, int]:
    """Junta vários PDFs em um único documento para conferência automatizada.

    O laboratório pode enviar mais de um laudo (um por exame, turno ou página
    digitalizada). Como a conferência trabalha com um único arquivo, os PDFs
    são concatenados na ordem recebida preservando o conteúdo original.

    Retorna ``(pdf_unificado_bytes, total_de_paginas)``.
    """
    if not arquivos:
        raise PdfUniaoError("Nenhum arquivo PDF foi enviado para o laudo.")

    for nome, conteudo in arquivos:
        if not conteudo:
            raise PdfUniaoError(f"O arquivo {nome} está vazio.")
        if not conteudo.startswith(b"%PDF-"):
            raise PdfUniaoError(
                f"O arquivo {nome} não é um PDF válido (cabeçalho %PDF- ausente)."
            )

    if len(arquivos) == 1:
        # Mantém o binário original quando há apenas um documento.
        return arquivos[0][1], contar_paginas_pdf(arquivos[0][1])

    try:
        import io

        import pypdf
    except ImportError as exc:  # pragma: no cover - pypdf é dependência obrigatória
        raise PdfUniaoError(
            "O servidor não possui o componente necessário para unificar os PDFs."
        ) from exc

    writer = pypdf.PdfWriter()
    leitores = []
    total_paginas = 0
    for nome, conteudo in arquivos:
        try:
            reader = pypdf.PdfReader(io.BytesIO(conteudo))
            leitores.append(reader)  # mantém os objetos de origem vivos até a gravação
            if reader.is_encrypted:
                # Muitos laudos vêm "protegidos" apenas contra edição, sem senha.
                try:
                    liberado = reader.decrypt("")
                except Exception:
                    liberado = 0
                if not liberado:
                    raise PdfUniaoError(
                        f"O arquivo {nome} está protegido por senha e não pôde ser lido."
                    )
            paginas = len(reader.pages)
            if paginas == 0:
                raise PdfUniaoError(f"O arquivo {nome} não possui páginas para unificar.")
            for pagina in reader.pages:
                writer.add_page(pagina)
            total_paginas += paginas
        except PdfUniaoError:
            raise
        except Exception as exc:
            logger.warning("Falha ao ler PDF %s para unificação: %s", nome, exc)
            raise PdfUniaoError(
                f"Não foi possível ler o arquivo {nome}. Verifique se o PDF não está corrompido."
            ) from exc

    try:
        buffer = io.BytesIO()
        writer.write(buffer)
        unificado = buffer.getvalue()
    except Exception as exc:
        logger.error("Falha ao gravar PDF unificado: %s", exc)
        raise PdfUniaoError("Falha ao unificar os PDFs do laudo.") from exc

    return unificado, total_paginas


def contar_paginas_pdf(pdf_bytes: bytes) -> int:
    """Conta páginas de um PDF sem falhar quando o arquivo é atípico."""
    if not pdf_bytes:
        return 0
    try:
        import io

        import pypdf

        return len(pypdf.PdfReader(io.BytesIO(pdf_bytes)).pages)
    except Exception:
        return 0


def normalizar_texto(texto: str) -> str:
    """Remove acentuações, caracteres de controle e padroniza para maiúsculas."""
    if not texto:
        return ""
    nfkd = unicodedata.normalize("NFKD", texto)
    sem_acento = "".join(c for c in nfkd if not unicodedata.combining(c))
    sem_pontuacao = re.sub(r"[^\w\s\-\.\/]", " ", sem_acento)
    return re.sub(r"\s+", " ", sem_pontuacao).strip().upper()


# ==============================================================================
# 2. MATCH DO PACIENTE (CPF, CNS, NOME)
# ==============================================================================

_RE_CPF_CITADO = re.compile(
    r"CPF[^\d\n]{0,60}(\d{3}\.?\d{3}\.?\d{3}-?\d{2})", re.IGNORECASE
)


def _cpfs_citados_no_texto(texto_pdf: str) -> set[str]:
    """CPFs de 11 dígitos impressos no laudo (campo CPF preenchido)."""
    achados: set[str] = set()
    for m in _RE_CPF_CITADO.finditer(texto_pdf or ""):
        digitos = re.sub(r"\D", "", m.group(1))
        if len(digitos) == 11:
            achados.add(digitos)
    return achados


def _fmt_cpf(cpf_digitos: str) -> str:
    return f"{cpf_digitos[:3]}.{cpf_digitos[3:6]}.{cpf_digitos[6:9]}-{cpf_digitos[9:]}"


def _melhor_token_similar(token: str, tokens_texto: set[str]) -> tuple[float, str]:
    """Maior semelhança (0..1) do token do paciente com alguma palavra do laudo."""
    melhor = 0.0
    melhor_alvo = ""
    for candidato in tokens_texto:
        if abs(len(candidato) - len(token)) > 2:
            continue
        nota = SequenceMatcher(None, token, candidato).ratio()
        if nota > melhor:
            melhor = nota
            melhor_alvo = candidato
    return melhor, melhor_alvo


def verificar_match_paciente(texto_pdf: str, paciente: Paciente) -> tuple[bool, str, dict[str, Any]]:
    """Verifica se o laudo pertence ao paciente informado por CPF, CNS ou Nome Completo.

    Regras de bloqueio e aviso:
    - CPF/CNS iguais ao cadastro confirmam a identidade;
    - CPF preenchido no laudo diferente do cadastrado bloqueia sempre;
    - nome exato ou maioria dos tokens exatos confirma a identidade;
    - se o laudo NÃO traz CPF e o nome tem apenas pequena divergência de
      grafia (ex.: ROSANIA × ROSANEA), aceita com AVISO sem bloquear;
    - nome diferente sem CPF no laudo continua bloqueando.

    Retorna:
    - match_ok (bool): True se confirmado pertencer ao paciente.
    - criterio (str): Explicação do critério que validou o match.
    - dados_encontrados (dict): Detalhes dos identificadores localizados no PDF.
    """
    texto_norm = normalizar_texto(texto_pdf)
    somente_numeros_pdf = "".join(c for c in texto_pdf if c.isdigit())

    dados_encontrados: dict[str, Any] = {
        "cpf_encontrado": False,
        "cns_encontrado": False,
        "nome_score": 0.0,
        "cpf_citado_no_laudo": False,
    }

    cpfs_citados = _cpfs_citados_no_texto(texto_pdf)
    dados_encontrados["cpf_citado_no_laudo"] = bool(cpfs_citados)

    # 1. Match de CPF
    cpf_limpo = re.sub(r"\D", "", paciente.cpf or "")
    cpf_fmt = ""
    if len(cpf_limpo) == 11:
        cpf_fmt = _fmt_cpf(cpf_limpo)
        cpf_semi = f"{cpf_limpo[:3]}{cpf_limpo[3:6]}{cpf_limpo[6:9]}-{cpf_limpo[9:]}"
        if (
            cpf_limpo in somente_numeros_pdf
            or cpf_fmt in texto_pdf
            or cpf_semi in texto_pdf
            or cpf_limpo in texto_pdf
        ):
            dados_encontrados["cpf_encontrado"] = True
            dados_encontrados["cpf_valor"] = cpf_fmt
            return True, f"Identificação biométrica/cadastral confirmada via CPF ({cpf_fmt})", dados_encontrados

        # CPF preenchido no laudo que não é o do paciente: bloqueia a conferência.
        outros_cpfs = sorted(cpfs_citados - {cpf_limpo})
        if outros_cpfs:
            outro_fmt = _fmt_cpf(outros_cpfs[0])
            dados_encontrados["cpf_divergente_no_laudo"] = outro_fmt
            return (
                False,
                f"CPF do laudo ({outro_fmt}) diverge do CPF cadastrado ({cpf_fmt}); "
                "laudo bloqueado para correção/auditoria.",
                dados_encontrados,
            )

    # 2. Match de CNS (Cartão SUS - 15 dígitos)
    cns_limpo = re.sub(r"\D", "", paciente.cns or "")
    if len(cns_limpo) == 15 and cns_limpo in somente_numeros_pdf:
        dados_encontrados["cns_encontrado"] = True
        dados_encontrados["cns_valor"] = cns_limpo
        return True, f"Identificação confirmada via Cartão Nacional de Saúde / CNS ({cns_limpo})", dados_encontrados

    # 3. Match de Nome Completo
    nome_pac_norm = normalizar_texto(paciente.nome or "")
    if nome_pac_norm and len(nome_pac_norm) >= 4:
        if nome_pac_norm in texto_norm:
            dados_encontrados["nome_score"] = 100.0
            dados_encontrados["nome_encontrado"] = paciente.nome
            return True, f"Nome completo do paciente localizado no cabeçalho do laudo ({paciente.nome})", dados_encontrados

        # Match aproximado por tokens do nome (elimina preposições comuns)
        stop_words = {"DE", "DA", "DO", "DOS", "DAS", "E"}
        tokens_paciente = [t for t in nome_pac_norm.split() if t not in stop_words and len(t) > 1]
        if tokens_paciente:
            tokens_achados = sum(1 for t in tokens_paciente if t in texto_norm)
            score = (tokens_achados / len(tokens_paciente)) * 100.0
            dados_encontrados["nome_score"] = round(score, 1)

            # Primeiro e último nome devem obrigatoriamente estar presentes + score >= 75%
            primeiro_nome = tokens_paciente[0]
            ultimo_nome = tokens_paciente[-1]
            if primeiro_nome in texto_norm and ultimo_nome in texto_norm and score >= 75.0:
                dados_encontrados["nome_encontrado"] = f"{primeiro_nome} ... {ultimo_nome}"
                return (
                    True,
                    f"Identificação por tokens nominais confirmada ({primeiro_nome} {ultimo_nome} - {score:.0f}% de correspondência)",
                    dados_encontrados,
                )

            # Sem CPF no laudo: pequena divergência de grafia no nome é avisada,
            # sem bloquear o laudo (ex.: cadastro ROSANEA FONSECA × laudo
            # ROSANIA FONCECA). Com CPF divergente o bloqueio já ocorreu acima.
            if (
                len(tokens_paciente) >= 2
                and not cpfs_citados
                and not (len(cpf_limpo) == 11 and cpf_limpo in somente_numeros_pdf)
            ):
                tokens_texto = {
                    t for t in re.findall(r"[A-Z]+", texto_norm) if len(t) >= 3
                }
                avaliacoes = [
                    (tok, *_melhor_token_similar(tok, tokens_texto))
                    for tok in tokens_paciente
                ]
                score_fuzzy = (
                    sum(nota for _, nota, _ in avaliacoes) / len(avaliacoes) * 100.0
                )
                dados_encontrados["nome_score_fuzzy"] = round(score_fuzzy, 1)
                primeiro_ok = avaliacoes[0][1] >= 0.85
                ultimo_ok = avaliacoes[-1][1] >= 0.85
                todos_minimos = all(nota >= 0.80 for _, nota, _ in avaliacoes)
                if primeiro_ok and ultimo_ok and todos_minimos and score_fuzzy >= 85.0:
                    correspondencia = ", ".join(
                        tok if alvo == tok else f"{tok}≈{alvo}"
                        for tok, _, alvo in avaliacoes
                    )
                    aviso = (
                        "CPF não informado no laudo; identificação por semelhança "
                        f"nominal ({correspondencia} - {score_fuzzy:.0f}% de "
                        "correspondência). Laudo liberado com aviso."
                    )
                    dados_encontrados["cpf_ausente_no_laudo"] = True
                    dados_encontrados["aviso"] = aviso
                    dados_encontrados["nome_encontrado"] = correspondencia
                    return True, f"AVISO: {aviso}", dados_encontrados

    return False, "Dados do paciente (CPF, CNS ou Nome) NÃO foram identificados no arquivo enviado", dados_encontrados


# ==============================================================================
# 3. CONFERÊNCIA DE EXAMES (SOLICITADOS VS LAUDO)
# ==============================================================================

@dataclass(frozen=True)
class ConceitoExame:
    """Um exame reconhecível por vários nomes no pedido e no laudo.

    ``descricoes`` são trechos que identificam o procedimento na descrição
    SIGTAP; ``termos_laudo`` são os títulos/termos usados pelos laboratórios.
    ``qualificadores`` resolve sorologias com classes IGG/IGM: o termo do
    laudo só conta quando a classe pedida aparece próxima a ele.
    ``excluir_descricoes`` impede que descrições de exames vizinhos disparem
    este conceito (ex.: "TESTOSTERONA LIVRE" não é "TESTOSTERONA TOTAL").
    ``contextos_negativos`` invalida ocorrências do termo no laudo quando o
    trecho próximo indica outro exame (ex.: "GLICEMIA MÉDIA ESTIMADA" é
    valor derivado da HbA1c, não dosagem de glicose).
    """

    chave: str
    descricoes: tuple[str, ...]
    termos_laudo: tuple[str, ...]
    qualificadores: tuple[str, ...] = ()
    rotulo_adicional: str | None = None
    excluir_descricoes: tuple[str, ...] = ()
    contextos_negativos: tuple[str, ...] = ()


# Catálogo de conceitos clínicos construído a partir das nomenclaturas reais
# dos laudos (Labcon e Hermes Pardini/Ferreira e Oliveira) e do SIGTAP.
CONCEITOS_EXAMES_LAB: tuple[ConceitoExame, ...] = (
    # ------------------------------------------------------------------
    # Hematologia / coagulação / tipagem
    # ------------------------------------------------------------------
    ConceitoExame(
        "HEMOGRAMA",
        ("HEMOGRAMA", "ERITROGRAMA", "LEUCOGRAMA", "SERIE VERMELHA", "SERIE BRANCA"),
        ("HEMOGRAMA", "ERITROGRAMA", "LEUCOGRAMA", "SERIE VERMELHA", "SERIE BRANCA"),
    ),
    ConceitoExame(
        "PLAQUETAS",
        ("CONTAGEM DE PLAQUETAS",),
        ("CONTAGEM DE PLAQUETAS", "PLAQUETAS", "TROMBOCITOS"),
    ),
    ConceitoExame(
        "VHS",
        ("VHS", "HEMOSSEDIMENTACAO", "VELOCIDADE DE SEDIMENTACAO"),
        ("VHS", "HEMOSSEDIMENTACAO", "VELOCIDADE DE SEDIMENTACAO"),
    ),
    ConceitoExame(
        "TAP",
        (
            "TEMPO E ATIVIDADE DA PROTROMBINA",
            "TEMPO DE ATIVIDADE DA PROTROMBINA",
            "ATIVIDADE DE PROTROMBINA",
            "TEMPO DE PROTROMBINA",
            "TAP",
        ),
        (
            "TAP - TEMPO DE ATIVIDADE DA PROTROMBINA",
            "TEMPO DE ATIVIDADE DA PROTROMBINA",
            "TEMPO DE PROTROMBINA",
            "ATIVIDADE DE PROTROMBINA",
            "ATIVIDADE DA PROTROMBINA",
            "TAP",
            # INR (MedLabor/Hermes) e RNI (Labcon) são o mesmo TAP expresso
            # como razão normalizada internacional.
            "INR",
            "RNI",
        ),
    ),
    ConceitoExame(
        "TTPA",
        ("TROMBOPLASTINA PARCIAL", "TROMBOPLASTINA", "TTP ATIVADA", "TTPA"),
        (
            "TEMPO DE TROMBOPLASTINA PARCIAL ATIVADA",
            "TEMPO DE TROMBOPLASTINA P. ATIVADA",
            "TROMBOPLASTINA PARCIAL",
            "TTPA",
            "TTP",
            "TROMBOPLASTINA",
        ),
    ),
    ConceitoExame(
        "COAGULOGRAMA",
        ("COAGULOGRAMA",),
        ("COAGULOGRAMA",),
        rotulo_adicional="COAGULOGRAMA COMPLETO",
    ),
    ConceitoExame(
        "GRUPO_ABO",
        ("GRUPO ABO", "GRUPO SANGUINEO", "TIPAGEM SANGUINEA", "ABO"),
        ("GRUPO ABO", "GRUPO SANGUINEO", "TIPAGEM SANGUINEA", "ABO"),
    ),
    ConceitoExame(
        "FATOR_RH",
        ("FATOR RH", "FATOR RHO", "RH D"),
        ("FATOR RH", "FATOR RHO", "RH D"),
    ),
    # ------------------------------------------------------------------
    # Bioquímica básica / lipídios
    # ------------------------------------------------------------------
    ConceitoExame(
        "GLICOSE",
        ("GLICOSE", "GLICEMIA"),
        ("GLICOSE JEJUM", "GLICEMIA DE JEJUM", "GLICOSE", "GLICEMIA"),
        # HbA1c e curva glicêmica contêm "GLICOSE/GLICEMIA" na descrição, mas
        # são procedimentos próprios (conceitos abaixo), não glicose isolada.
        excluir_descricoes=("GLICOSILADA", "GLICADA", "CURVA", "TOLERANCIA", "MEDIA ESTIMADA", "HBA1C"),
        # "GLICEMIA MÉDIA ESTIMADA" impressa no laudo de HbA1c é valor
        # derivado, não dosagem de glicose (visto nos laudos MedLabor).
        contextos_negativos=("MEDIA ESTIMADA",),
    ),
    ConceitoExame(
        "CURVA_GLICEMICA",
        ("CURVA GLICEMICA", "TOLERANCIA A GLICOSE", "CURVA DE TOLERANCIA"),
        (
            # Título usado pelos laboratórios no laudo
            "CURVA DE TOLERANCIA A GLICOSE",
            "TESTE DE TOLERANCIA A GLICOSE",
            "TOLERANCIA A GLICOSE",
            "CURVA DE TOLERANCIA",
            "CURVA GLICEMICA",
            # Resultados das dosagens (quando o título não é impresso)
            "GLICOSE 1",
            "GLICOSE 2",
            "GLICEMIA 1",
            "GLICEMIA 2",
        ),
    ),
    ConceitoExame(
        "HBA1C",
        ("HEMOGLOBINA GLICOSILADA", "HEMOGLOBINA GLICADA", "GLICO-HEMOGLOBINA", "HBA1C"),
        (
            "HEMOGLOBINA GLICOSILADA",
            "HEMOGLOBINA GLICADA (A1C)",
            "HEMOGLOBINA GLICADA",
            "HEMOGLOBINA A1C",
            "A1C",
            "GLICO-HEMOGLOBINA",
            "HBA1C",
        ),
        rotulo_adicional="DOSAGEM DE HEMOGLOBINA GLICADA (HBA1C)",
    ),
    ConceitoExame(
        "UREIA",
        ("UREIA",),
        ("UREIA",),
    ),
    ConceitoExame(
        "CREATININA",
        ("CREATININA",),
        ("CREATININA",),
    ),
    ConceitoExame(
        "ACIDO_URICO",
        ("ACIDO URICO", "URICEMIA"),
        ("ACIDO URICO", "URICEMIA"),
        rotulo_adicional="DOSAGEM DE ÁCIDO ÚRICO",
    ),
    ConceitoExame(
        "COLESTEROL_TOTAL",
        ("COLESTEROL TOTAL",),
        ("COLESTEROL TOTAL", "COLESTEROL - TOTAL"),
    ),
    ConceitoExame(
        "COLESTEROL_HDL",
        ("COLESTEROL HDL", "HDL COLESTEROL", "LIPOPROTEINA DE ALTA DENSIDADE"),
        ("COLESTEROL HDL", "HDL - COLESTEROL", "HDL COLESTEROL", "LIPOPROTEINA DE ALTA DENSIDADE"),
    ),
    ConceitoExame(
        "COLESTEROL_LDL",
        ("COLESTEROL LDL", "LDL COLESTEROL", "LIPOPROTEINA DE BAIXA DENSIDADE"),
        ("COLESTEROL LDL", "LDL - COLESTEROL", "LDL COLESTEROL", "LIPOPROTEINA DE BAIXA DENSIDADE"),
    ),
    ConceitoExame(
        "TRIGLICERIDEOS",
        ("TRIGLICERIDEOS", "TRIGLICERIDES", "TRIGLICERIDIOS"),
        ("TRIGLICERIDEOS", "TRIGLICERIDES", "TRIGLICERIDIOS"),
    ),
    ConceitoExame(
        "LIPIDOGRAMA",
        ("LIPIDOGRAMA", "PERFIL LIPIDICO"),
        ("LIPIDOGRAMA", "PERFIL LIPIDICO"),
    ),
    ConceitoExame(
        "COLESTEROL_NAO_HDL",
        ("COLESTEROL NAO HDL", "COLESTEROL NAO-HDL", "NAO HDL", "NAO-HDL"),
        ("COLESTEROL NAO - HDL", "COLESTEROL NAO HDL", "COLESTEROL NAO-HDL"),
        rotulo_adicional="COLESTEROL NÃO-HDL",
    ),
    ConceitoExame(
        "VLDL",
        ("VLDL", "LIPOPROTEINA DE MUITO BAIXA DENSIDADE"),
        ("VLDL - COLESTEROL", "VLDL COLESTEROL", "VLDL"),
        # Sem rótulo de adicional: é componente impresso no lipidograma.
    ),
    # ------------------------------------------------------------------
    # Enzimas hepáticas / bilirrubinas
    # ------------------------------------------------------------------
    ConceitoExame(
        "TGO",
        ("TRANSAMINASE GLUTAMICO-OXALACETICA", "TRANSAMINASE GLUTAMICO OXALACETICA", "OXALOACETICA", "TGO", "ASPARTATO AMINOTRANSFERASE"),
        ("TGO", "AST", "OXALOACETICA", "ASPARTATO AMINOTRANSFERASE"),
        rotulo_adicional="TRANSAMINASE TGO / AST",
    ),
    ConceitoExame(
        "TGP",
        ("TRANSAMINASE GLUTAMICO-PIRUVICA", "TRANSAMINASE GLUTAMICO PIRUVICA", "PIRUVICA", "TGP", "ALANINA AMINOTRANSFERASE"),
        ("TGP", "ALT", "PIRUVICA", "ALANINA AMINOTRANSFERASE"),
        rotulo_adicional="TRANSAMINASE TGP / ALT",
    ),
    ConceitoExame(
        "GGT",
        ("GAMA-GLUTAMIL", "GAMA GLUTAMIL", "GAMA GT", "GGT"),
        ("GGT", "GAMA-GLUTAMILTRANSFERASE", "GAMA GLUTAMIL TRANSFERASE", "GAMA GLUTAMIL TRANSPEPTIDASE"),
        rotulo_adicional="GAMA GLUTAMILTRANSFERASE (GGT)",
    ),
    ConceitoExame(
        "FOSFATASE_ALCALINA",
        ("FOSFATASE ALCALINA",),
        ("FOSFATASE ALCALINA",),
    ),
    ConceitoExame(
        "BILIRRUBINA",
        ("BILIRRUBINA",),
        ("BILIRRUBINA TOTAL", "BILIRRUBINA DIRETA", "BILIRRUBINA INDIRETA"),
    ),
    # ------------------------------------------------------------------
    # Urina / fezes / proteínas
    # ------------------------------------------------------------------
    ConceitoExame(
        "URINA_EAS",
        ("ANALISE DE CARACTERES FISICOS", "ELEMENTOS E SEDIMENTO", "URINA ROTINA", "URINA TIPO", "SUMARIO DE URINA", "URINA PARCIAL", "EAS"),
        # "URINA PARCIAL" é o título que a Pro Análise (apoio DBL) imprime
        # para o EAS; sem ele, todo laudo dela caía em revisão só por isso.
        ("URINA ROTINA", "URINA PARCIAL", "EAS", "URINA TIPO I", "URINA TIPO 1", "URINA TIPO", "ELEMENTOS ANORMAIS", "SEDIMENTOSCOPIA"),
    ),
    ConceitoExame(
        "UROCULTURA",
        ("CULTURA DE BACTERIAS", "CULTURA DE URINA", "UROCULTURA"),
        ("UROCULTURA", "CULTURA DE URINA", "CULTURA DE BACTERIAS"),
    ),
    ConceitoExame(
        "ANTIBIOGRAMA",
        ("ANTIBIOGRAMA",),
        ("ANTIBIOGRAMA",),
    ),
    ConceitoExame(
        "BACTERIOSCOPIA",
        ("BACTERIOSCOPIA", "BACTERIOSCOPICO", "COLORACAO DE GRAM"),
        (
            "BACTERIOSCOPIA",
            "BACTERIOSCOPIA (GRAM)",
            "BACTERIOSCOPIA - GRAM",
            "BACTERIOSCOPICO",
            "BACTERIOSCOPICO (GRAM)",
            "COLORACAO DE GRAM",
        ),
        rotulo_adicional="BACTERIOSCOPIA (GRAM)",
    ),
    ConceitoExame(
        "PROTEINA_C_REATIVA",
        (
            "PROTEINA C REATIVA",
            "PROTEINA C ULTRA SENSIVEL",
            "PROTEINA C ULTRASSENSIVEL",
            "PCR ULTRA SENSIVEL",
            "PCR ULTRASSENSIVEL",
        ),
        (
            "PROTEINA C REATIVA",
            "PROTEINA C REATIVA ULTRA SENSIVEL",
            "PROTEINA C REATIVA ULTRASSENSIVEL",
            "PROTEINA C ULTRA SENSIVEL",
            "PROTEINA C ULTRASSENSIVEL",
            "PCR ULTRA SENSIVEL",
            "PCR ULTRASSENSIVEL",
            "PCR ULTRA - SENSIVEL",
        ),
        rotulo_adicional="DOSAGEM DE PROTEÍNA C REATIVA (PCR)",
    ),
    ConceitoExame(
        "PARASITOLOGICO",
        # O SIGTAP pede "PESQUISA DE OVOS E CISTOS DE PARASITAS", mas os
        # laboratórios imprimem "PARASITOLOGICO DE FEZES" (Med Labor) ou
        # "PARASITOLOGICO (QUANTIFICACAO DE OVOS E HELMINTOS)" (Pro Análise):
        # sem ligar a descrição do pedido ao conceito, o exame era sempre
        # dado como faltante mesmo estando no PDF.
        ("PARASITOLOGICO", "PESQUISA DE PARASITAS", "OVOS E CISTOS DE PARASITAS", "PESQUISA DE OVOS E CISTOS", "EPF"),
        ("PARASITOLOGICO", "PARASITOLOGICO DE FEZES", "QUANTIFICACAO DE OVOS E HELMINTOS", "PESQUISA DE PARASITAS", "EPF"),
    ),
    ConceitoExame(
        "SANGUE_OCULTO",
        ("SANGUE OCULTO",),
        ("SANGUE OCULTO",),
    ),
    ConceitoExame(
        "PROTEINAS_URINA_24H",
        ("PROTEINAS URINA", "PROTEINURIA", "PROTEINAS DE 24", "URINA DE 24 HORAS"),
        ("PROTEINURIA", "PROTEINAS - DOSAGEM", "PROTEINAS 24 HORAS", "URINA DE 24 HORAS"),
    ),
    ConceitoExame(
        "MICROALBUMINA_URINA",
        (
            "MICROALBUMINA",
            "MICROALBUMINURIA",
            "ALBUMINURIA",
            "RELACAO ALBUMINA/CREATININA",
        ),
        (
            "MICROALBUMINURIA",
            "MICROALBUMINA",
            "MICROALBUMINA URINARIA",
            "ALBUMINURIA",
            "RELACAO ALBUMINA/CREATININA",
            "RELACAO ALBUMINA / CREATININA",
        ),
        rotulo_adicional="DOSAGEM DE MICROALBUMINA NA URINA",
    ),
    ConceitoExame(
        "PROTEINAS_TOTAIS",
        ("PROTEINAS TOTAIS",),
        ("PROTEINAS TOTAIS", "PROTEINA TOTAL"),
    ),
    ConceitoExame(
        "ELETROFORESE_HB",
        ("ELETROFORESE DE HEMOGLOBINA",),
        ("ELETROFORESE DE HEMOGLOBINA", "ELETROFORESE DE HEMOGLOBINAS"),
        rotulo_adicional="ELETROFORESE DE HEMOGLOBINA",
    ),
    ConceitoExame(
        "ELETROFORESE_PROTEINAS",
        (
            "ELETROFORESE DE PROTEINAS",
            "ELETROFORESE DE PROTEINA",
            "ELETROFORESE DE PROTEINAS SERICAS",
            "PROTEINOGRAMA",
        ),
        (
            "ELETROFORESE DE PROTEINAS",
            "ELETROFORESE DE PROTEINA",
            "ELETROFORESE DE PROTEINAS SERICAS",
            "PROTEINOGRAMA",
            "PROTEINOGRAMA SERICO",
        ),
        rotulo_adicional="ELETROFORESE DE PROTEÍNAS (PROTEINOGRAMA)",
    ),
    ConceitoExame(
        "ELETROFORESE_LIPOPROTEINAS",
        (
            "ELETROFORESE DE LIPOPROTEINAS",
            "ELETROFORESE DE LIPIDEOS",
            "FENOTIPAGEM DE LIPOPROTEINAS",
            "LIPIDOGRAMA POR ELETROFORESE",
        ),
        (
            "ELETROFORESE DE LIPOPROTEINAS",
            "ELETROFORESE DE LIPIDEOS",
            "FENOTIPAGEM DE LIPOPROTEINAS",
            "LIPIDOGRAMA POR ELETROFORESE",
        ),
        rotulo_adicional="ELETROFORESE DE LIPOPROTEÍNAS",
    ),
    ConceitoExame(
        "LIPOPROTEINA_A",
        ("LIPOPROTEINA A", "LIPOPROTEINA (A)", "LP(A)"),
        ("LIPOPROTEINA A", "LIPOPROTEINA (A)", "LP(A)"),
        rotulo_adicional="DOSAGEM DE LIPOPROTEINA A - Lp(a)",
    ),
    # ------------------------------------------------------------------
    # Enzimas / marcadores musculares
    # ------------------------------------------------------------------
    ConceitoExame(
        "CPK",
        (
            "CREATINOFOSFOQUINASE",
            "CREATINO FOSFOQUINASE",
            "CREATINA FOSFOQUINASE",
            "CREATINA QUINASE",
            "FOSFOQUINASE",
            "CPK",
        ),
        (
            "CREATINOFOSFOQUINASE",
            "CREATINO FOSFOQUINASE",
            "CREATINA FOSFOQUINASE",
            "CREATINA QUINASE",
            "CPK",
        ),
        rotulo_adicional="DOSAGEM DE CREATINOFOSFOQUINASE (CPK)",
    ),
    ConceitoExame(
        # Mesmo exame: o SIGTAP pede "DOSAGEM DE DESIDROGENASE LATICA"
        # (02.02.01.036-8) e os laboratórios imprimem "LDH - Lactato
        # Desidrogenase". Não confundir com "DOSAGEM DE LACTATO" (lactato).
        "LDH",
        ("LACTATO DESIDROGENASE", "DESIDROGENASE LATICA", "LDH"),
        ("LDH", "LACTATO DESIDROGENASE", "DESIDROGENASE LATICA", "DHL"),
        rotulo_adicional="DOSAGEM DE DESIDROGENASE LATICA (LDH)",
    ),
    ConceitoExame(
        # Lactato (o substrato) é exame distinto da enzima LDH acima; sem este
        # conceito, o fallback literal fazia "DOSAGEM DE LACTATO" casar com a
        # palavra LACTATO dentro de "LACTATO DESIDROGENASE" no laudo.
        "LACTATO",
        ("DOSAGEM DE LACTATO",),
        ("DOSAGEM DE LACTATO", "LACTATO"),
        rotulo_adicional="DOSAGEM DE LACTATO",
        excluir_descricoes=("DESIDROGENASE",),
        contextos_negativos=("DESIDROGENASE",),
    ),
    ConceitoExame(
        "BNP",
        ("PEPTIDEO NATRIURETICO", "BNP"),
        (
            "BNP - PEPTIDEO NATRIURETICO",
            "PEPTIDEO NATRIURETICO TIPO B",
            "PEPTIDEO NATRIURETICO",
            "BNP",
        ),
        rotulo_adicional="DOSAGEM DE PEPTÍDEO NATRIURÉTICO (BNP)",
    ),
    # ------------------------------------------------------------------
    # Hormônios / vitaminas / minerais
    # ------------------------------------------------------------------
    ConceitoExame(
        "TSH",
        ("TIREOESTIMULANTE", "TIREOTROFINA", "TSH"),
        ("TSH", "TIREOESTIMULANTE", "TIREOTROFINA", "HORMONIO TIREOESTIMULANTE"),
        rotulo_adicional="DOSAGEM DE TSH",
    ),
    ConceitoExame(
        "T4_LIVRE",
        ("TIROXINA LIVRE", "T4 LIVRE"),
        ("T4 LIVRE", "TIROXINA LIVRE"),
        rotulo_adicional="DOSAGEM DE T4 LIVRE",
    ),
    ConceitoExame(
        "PSA",
        ("PSA", "ANTIGENO PROSTATICO ESPECIFICO"),
        ("PSA", "ANTIGENO PROSTATICO ESPECIFICO"),
        rotulo_adicional="DOSAGEM DE ANTÍGENO PROSTÁTICO ESPECÍFICO (PSA)",
    ),
    ConceitoExame(
        "VITAMINA_D",
        ("VITAMINA D", "25-HIDROXIVITAMINA D", "25 HIDROXI", "HIDROXIVITAMINA", "CALCIDIOL"),
        ("VITAMINA D", "25-HIDROXIVITAMINA D", "25 HIDROXI", "HIDROXIVITAMINA", "CALCIDIOL"),
        rotulo_adicional="DOSAGEM DE VITAMINA D / 25-OH",
    ),
    ConceitoExame(
        "VITAMINA_B12",
        ("VITAMINA B12", "CIANOCOBALAMINA"),
        ("VITAMINA B12", "CIANOCOBALAMINA"),
        rotulo_adicional="DOSAGEM DE VITAMINA B12",
    ),
    ConceitoExame(
        "FERRITINA",
        ("FERRITINA",),
        ("FERRITINA",),
        rotulo_adicional="DOSAGEM DE FERRITINA",
    ),
    ConceitoExame(
        "FERRO_SERICO",
        ("FERRO SERICO", "DOSAGEM DE FERRO"),
        ("FERRO SERICO", "DOSAGEM DE FERRO"),
    ),
    ConceitoExame(
        "CALCIO",
        ("CALCIO",),
        ("CALCIO",),
    ),
    ConceitoExame(
        "POTASSIO",
        ("POTASSIO",),
        ("POTASSIO",),
    ),
    ConceitoExame(
        "SODIO",
        ("SODIO",),
        ("SODIO",),
    ),
    ConceitoExame(
        "MAGNESIO",
        ("MAGNESIO",),
        ("MAGNESIO",),
    ),
    # Hormônios sexuais / gonadotrofinas (títulos Hermes Pardini dos laudos)
    ConceitoExame(
        "BETA_HCG",
        (
            "GONADOTROFINA CORIONICA",
            "BETA HCG",
            "BETA-HCG",
            "BETA H.C.G",
            "BETA-H.C.G",
            "BHCG",
            "HCG",
            "H.C.G",
        ),
        (
            "BETA H.C.G QUALITATIVO",
            "BETA HCG QUALITATIVO",
            "BETA H.C.G",
            "BETA-H.C.G",
            "BETA H C G",
            "BETA HCG",
            "BETA-HCG",
            "BHCG",
            "GONADOTROFINA CORIONICA HUMANA",
            "GONADOTROFINA CORIONICA",
            "H.C.G",
            "HCG",
        ),
        rotulo_adicional="DOSAGEM DE BETA-HCG (HCG)",
    ),
    ConceitoExame(
        "FSH",
        ("FOLICULO ESTIMULANTE", "FOLICULO-ESTIMULANTE", "FSH"),
        (
            "HORMONIO FOLICULO ESTIMULANTE",
            "HORMONIO FOLICULO-ESTIMULANTE",
            "FOLICULO ESTIMULANTE",
            "FSH",
        ),
        rotulo_adicional="DOSAGEM DE HORMÔNIO FOLÍCULO-ESTIMULANTE (FSH)",
    ),
    ConceitoExame(
        "LH",
        ("HORMONIO LUTEINIZANTE", "LUTEINIZANTE", "LH"),
        ("HORMONIO LUTEINIZANTE", "LUTEINIZANTE", "LH"),
        rotulo_adicional="DOSAGEM DE HORMÔNIO LUTEINIZANTE (LH)",
    ),
    ConceitoExame(
        "ESTRADIOL",
        ("ESTRADIOL",),
        ("ESTRADIOL 17 BETA", "17 BETA ESTRADIOL", "ESTRADIOL"),
        rotulo_adicional="DOSAGEM DE ESTRADIOL (17-BETA)",
    ),
    ConceitoExame(
        "PROLACTINA",
        ("PROLACTINA",),
        ("PROLACTINA",),
        rotulo_adicional="DOSAGEM DE PROLACTINA",
    ),
    ConceitoExame(
        "TESTOSTERONA_TOTAL",
        ("TESTOSTERONA TOTAL", "DOSAGEM DE TESTOSTERONA"),
        ("TESTOSTERONA TOTAL",),
        # "DOSAGEM DE TESTOSTERONA LIVRE" não pode disparar a total.
        excluir_descricoes=("TESTOSTERONA LIVRE",),
        # Sem rótulo de adicional: a total é componente do cálculo da livre.
    ),
    ConceitoExame(
        "TESTOSTERONA_LIVRE",
        ("TESTOSTERONA LIVRE",),
        ("TESTOSTERONA LIVRE CALCULADA", "TESTOSTERONA LIVRE"),
        rotulo_adicional="DOSAGEM DE TESTOSTERONA LIVRE (CALCULADA)",
    ),
    ConceitoExame(
        "SHBG",
        ("GLOBULINA LIGADORA", "SHBG"),
        ("GLOBULINA LIGADORA DE HORMONIOS SEXUAIS", "GLOBULINA LIGADORA", "SHBG"),
        # Sem rótulo de adicional: SHBG é componente do cálculo da livre.
    ),
    # ------------------------------------------------------------------
    # Marcadores tumorais (títulos Hermes Pardini dos laudos)
    # ------------------------------------------------------------------
    ConceitoExame(
        "CEA",
        ("CARCINOEMBRIONARIO", "CARCINOEMBRIONICO", "CEA"),
        ("ANTIGENO CARCINOEMBRIONARIO", "CEA"),
        rotulo_adicional="PESQUISA DE ANTÍGENO CARCINOEMBRIONÁRIO (CEA)",
    ),
    ConceitoExame(
        "CA_15_3",
        ("CA 15-3", "CA 15 3", "CA 15.3", "CA153"),
        ("CA 15-3", "CA 15 3", "CA 15.3", "CA153"),
        rotulo_adicional="DOSAGEM DE CA 15-3",
    ),
    # ------------------------------------------------------------------
    # Sorologias / imunologia
    # ------------------------------------------------------------------
    ConceitoExame(
        "VDRL",
        ("VDRL", "SIFILIS", "TREPONEMICO"),
        ("VDRL", "LUES", "SIFILIS"),
        rotulo_adicional="TESTE NÃO TREPONÊMICO VDRL",
    ),
    ConceitoExame(
        "HIV",
        ("HIV",),
        ("HIV", "ANTI-HIV"),
        rotulo_adicional="SOROLOGIA HIV",
    ),
    ConceitoExame(
        "HEPATITE_B",
        ("HEPATITE B", "HBSAG"),
        ("HEPATITE B", "HBSAG"),
        # Anti-HBs é exame distinto do HBsAg: a descrição anti-HBs não pode
        # ser satisfeita pela página "HBsAg" do laudo (conceito abaixo).
        excluir_descricoes=("ANTI-HBS", "ANTI HBS"),
    ),
    ConceitoExame(
        "ANTI_HBS",
        ("ANTI-HBS", "ANTI HBS"),
        ("ANTI-HBS", "ANTI HBS"),
        rotulo_adicional="PESQUISA DE ANTICORPOS ANTI-HBS",
    ),
    ConceitoExame(
        "HEPATITE_C",
        ("HEPATITE C", "ANTI-HCV", "HCV"),
        # Medlabor intitula a página "HCV, ANTI" (ordem invertida); Hermes
        # usa "HCV, ANTI" como título e "ANTI-HCV" no resultado.
        ("HEPATITE C", "ANTI-HCV", "HCV ANTI", "HCV"),
    ),
    ConceitoExame(
        "RUBEOLA",
        ("RUBEOLA", "ANTIRUBEOLA"),
        ("RUBEOLA", "ANTIRUBEOLA"),
        qualificadores=("IGG", "IGM"),
        rotulo_adicional="SOROLOGIA RUBÉOLA (IGG/IGM)",
    ),
    ConceitoExame(
        "TOXOPLASMOSE",
        ("TOXOPLASMA", "TOXOPLASMOSE"),
        ("TOXOPLASMOSE",),
        qualificadores=("IGG", "IGM"),
    ),
    ConceitoExame(
        "CITOMEGALOVIRUS",
        ("CITOMEGALOVIRUS",),
        ("CITOMEGALOVIRUS",),
        qualificadores=("IGG", "IGM"),
    ),
    ConceitoExame(
        "HTLV",
        ("HTLV",),
        ("HTLV",),
    ),
    ConceitoExame(
        "COOMBS",
        ("ANTIGLOBULINA HUMANA", "COOMBS"),
        ("COOMBS INDIRETO", "COOMBS", "ANTIGLOBULINA HUMANA", "ANTICORPOS IRREGULARES"),
    ),
)


_PREFIXOS_DESCRICAO = (
    "PESQUISA LABORATORIAL DE ANTICORPOS ",
    "DETERMINACAO DIRETA E REVERSA DE ",
    "PESQUISA LABORATORIAL DE ",
    "DETERMINACAO DE ",
    "PESQUISA DE ",
    "TESTE INDIRETO DE ",
    "TESTE DE ",
    "EXAME DE ",
    "ANALISE DE ",
    "CONTAGEM DE ",
    "DOSAGEM DE ",
)


def _fragmento_em_texto(texto_norm: str, fragmento: str) -> bool:
    """True se o fragmento ocorre como palavra/bloco, não dentro de outra palavra.

    Siglas curtas (CEA, LH, FSH, TAP, ABO...) casadas por substring geravam
    disparos falsos; para elas exige-se fronteira alphanumeric (preservando
    hífens como em "CA 15-3"/"ANTI-HBS"). Fragmentos longos mantêm a busca
    por trecho, pois ocorrem dentro de palavras como "ANTITOXOPLASMA".
    """
    if len(fragmento) > 5:
        return fragmento in texto_norm
    return (
        re.search(r"(?<![A-Z0-9])" + re.escape(fragmento) + r"(?![A-Z0-9])", texto_norm)
        is not None
    )


def _contexto_negativo(texto_norm: str, achado: re.Match[str], conceito: ConceitoExame) -> bool:
    if not conceito.contextos_negativos:
        return False
    janela = texto_norm[max(0, achado.start() - 80) : min(len(texto_norm), achado.end() + 80)]
    return any(fragmento in janela for fragmento in conceito.contextos_negativos)


def _conceitos_da_descricao(desc_norm: str) -> list[tuple[ConceitoExame, str | None]]:
    """Relaciona a descrição SIGTAP aos conceitos clínicos que ela representa."""
    achados: list[tuple[ConceitoExame, str | None]] = []
    for conceito in CONCEITOS_EXAMES_LAB:
        if any(_fragmento_em_texto(desc_norm, f) for f in conceito.excluir_descricoes):
            continue
        if not any(_fragmento_em_texto(desc_norm, fragmento) for fragmento in conceito.descricoes):
            continue

        qualificador: str | None = None
        if conceito.qualificadores:
            qualificador = next(
                (
                    q
                    for q in conceito.qualificadores
                    if re.search(r"\b" + re.escape(q) + r"\b", desc_norm)
                ),
                None,
            )
            if not qualificador:
                # Sem IGG/IGM explícito não há como diferenciar as sorologias.
                continue
        achados.append((conceito, qualificador))
    return achados


def _termo_presente_no_laudo(
    texto_norm: str,
    conceito: ConceitoExame,
    qualificador: str | None = None,
) -> str | None:
    """Procura o termo do conceito no laudo, respeitando o qualificador IGG/IGM."""
    for termo in conceito.termos_laudo:
        padrao = r"\b" + re.escape(termo) + r"\b"
        for achado in re.finditer(padrao, texto_norm):
            if _contexto_negativo(texto_norm, achado, conceito):
                continue
            if not conceito.qualificadores or not qualificador:
                return termo
            janela = texto_norm[max(0, achado.start() - 40) : achado.end() + 100]
            if re.search(r"\b" + re.escape(qualificador) + r"\b", janela):
                return termo
    return None


# Exames cuja exigência pode ser satisfeita por outro achado do laudo.
# Antibiograma só existe quando há crescimento bacteriano; cultura negativa
# encerra o procedimento, mesmo sem página própria de antibiograma.
EVIDENCIAS_ALTERNATIVAS: dict[str, tuple[tuple[str, str], ...]] = {
    "ANTIBIOGRAMA": (
        (r"\bCULTURA\b.{0,120}\bNEGATIV", "CULTURA NEGATIVA (sem antibiograma)"),
        (r"\bAUSENCIA DE CRESCIMENTO", "AUSÊNCIA DE CRESCIMENTO"),
        (r"\bSEM CRESCIMENTO", "SEM CRESCIMENTO BACTERIANO"),
        (r"\bNAO HOUVE CRESCIMENTO", "SEM CRESCIMENTO BACTERIANO"),
    ),
}


def _evidencia_alternativa(texto_norm: str, conceito: ConceitoExame) -> str | None:
    for padrao, rotulo in EVIDENCIAS_ALTERNATIVAS.get(conceito.chave, ()):
        if re.search(padrao, texto_norm):
            return rotulo
    return None


def _variantes_literais(desc_norm: str) -> list[str]:
    """Fallback para descrições ainda não mapeadas no catálogo de conceitos."""
    variantes = [desc_norm]

    limpo = desc_norm
    for prefixo in _PREFIXOS_DESCRICAO:
        if limpo.startswith(prefixo):
            limpo = limpo[len(prefixo) :].strip()
            break
    if limpo and limpo != desc_norm:
        variantes.append(limpo)

    sem_parenteses = re.sub(r"\s*\([^)]*\)", "", desc_norm).strip()
    if sem_parenteses and sem_parenteses not in variantes:
        variantes.append(sem_parenteses)

    return list(dict.fromkeys(v for v in variantes if v))


def _termo_com_contexto_de_resultado(
    texto_norm: str, conceito: ConceitoExame
) -> bool:
    """Confirma que o exame aparece no laudo como resultado, não só em nota.

    Percorre todas as ocorrências do termo (não apenas a primeira) e aceita
    quando alguma delas está próxima de elementos típicos de um resultado
    laboratorial (título do exame, método, material, valores de referência).
    """
    marcadores = (
        "RESULTADO",
        "VALOR DE REFERENCIA",
        "VALORES DE REFERENCIA",
        "VALORES REFERENCIAIS",
        "METODO",
        "CONCENTRACAO",
        "VR",
    )
    for termo in conceito.termos_laudo:
        padrao = r"\b" + re.escape(termo) + r"\b"
        for achado in re.finditer(padrao, texto_norm):
            if _contexto_negativo(texto_norm, achado, conceito):
                continue
            contexto = texto_norm[
                max(0, achado.start() - 60) : min(len(texto_norm), achado.end() + 300)
            ]
            if any(marcador in contexto for marcador in marcadores):
                return True
    return False


def verificar_procedimentos_laudo(
    texto_pdf: str,
    itens_solicitados: list[Any],
    procs_map: dict[int, Any],
) -> dict[str, Any]:
    """Cruza os exames do pedido com os procedimentos contidos no corpo do laudo."""
    texto_norm = normalizar_texto(texto_pdf)

    exames_solicitados_match: list[dict[str, Any]] = []
    exames_encontrados: list[str] = []
    exames_faltantes: list[str] = []
    chaves_solicitadas_detectadas: set[str] = set()

    # Coagulograma completo: quando o laboratório libera o exame sob esse
    # título único, ele equivale a TAP + TTPA + contagem de plaquetas.
    # Exceção: com hemograma no pedido, a contagem já vem na seção do
    # hemograma, então plaquetas NÃO é adicionada pelo coagulograma.
    conceito_coagulograma = next(
        (c for c in CONCEITOS_EXAMES_LAB if c.chave == "COAGULOGRAMA"), None
    )
    tem_coagulograma_no_laudo = bool(
        conceito_coagulograma
        and _termo_com_contexto_de_resultado(texto_norm, conceito_coagulograma)
    )
    tem_hemograma_no_pedido = False
    for _item_h in itens_solicitados:
        _proc_h = procs_map.get(_item_h.sigtap_id)
        _desc_h = normalizar_texto(_proc_h.descricao if _proc_h else "")
        if any(c.chave == "HEMOGRAMA" for c, _q in _conceitos_da_descricao(_desc_h)):
            tem_hemograma_no_pedido = True
            break

    for item in itens_solicitados:
        proc = procs_map.get(item.sigtap_id)
        desc = proc.descricao if proc else f"Procedimento #{item.sigtap_id}"
        cod = proc.codigo if proc else ""
        desc_norm = normalizar_texto(desc)

        conceitos = _conceitos_da_descricao(desc_norm)
        # Mesmo que o exame não seja localizado, se ele foi pedido não pode ser
        # classificado como "adicional/particular" no laudo.
        for conceito, _ in conceitos:
            chaves_solicitadas_detectadas.add(conceito.chave)

        encontrado = False
        termo_achado: str | None = None

        for conceito, qualificador in conceitos:
            termo_achado = _termo_presente_no_laudo(texto_norm, conceito, qualificador)
            if not termo_achado:
                termo_achado = _evidencia_alternativa(texto_norm, conceito)
            if not termo_achado and tem_coagulograma_no_laudo:
                # O título COAGULOGRAMA COMPLETO libera TAP/TTPA pedidos; e
                # plaquetas também, salvo com hemograma no pedido (a
                # contagem já vem dele — plaquetas não é adicionada).
                if conceito.chave in ("TAP", "TTPA"):
                    termo_achado = "COAGULOGRAMA COMPLETO"
                elif conceito.chave == "PLAQUETAS" and not tem_hemograma_no_pedido:
                    termo_achado = "COAGULOGRAMA COMPLETO"
            if not termo_achado and conceito.chave == "COAGULOGRAMA":
                # Inverso: TAP e TTPA liberados separadamente no PDF
                # satisfazem um item "coagulograma" do pedido.
                conceito_tap = next((c for c in CONCEITOS_EXAMES_LAB if c.chave == "TAP"), None)
                conceito_ttpa = next((c for c in CONCEITOS_EXAMES_LAB if c.chave == "TTPA"), None)
                if (
                    conceito_tap
                    and conceito_ttpa
                    and _termo_presente_no_laudo(texto_norm, conceito_tap)
                    and _termo_presente_no_laudo(texto_norm, conceito_ttpa)
                ):
                    termo_achado = "TAP + TTPA"
            if termo_achado:
                encontrado = True
                break

        # Fallback literal apenas para descrições ainda não catalogadas.
        # Com conceito mapeado, aceitar a palavra literal solta reintroduz
        # falsos positivos (ex.: "TESTOSTERONA" dentro de "TESTOSTERONA LIVRE"
        # satisfazendo um pedido de testosterona total).
        if not encontrado and not conceitos:
            for candidato in _variantes_literais(desc_norm):
                if re.search(r"\b" + re.escape(candidato) + r"\b", texto_norm):
                    encontrado = True
                    termo_achado = candidato
                    break

        # Tenta também pelo código SIGTAP explícito (ex: 02.02.01.012-0 ou 0202010120)
        if not encontrado and cod:
            cod_limpo = re.sub(r"\D", "", cod)
            if cod_limpo and cod_limpo in texto_norm:
                encontrado = True
                termo_achado = cod

        if encontrado:
            exames_encontrados.append(desc)
        else:
            exames_faltantes.append(desc)

        exames_solicitados_match.append({
            "codigo": cod,
            "descricao": desc,
            "encontrado": encontrado,
            "termo_identificado": termo_achado,
        })

    # Detecção de exames adicionais / procedimentos particulares misturados
    exames_adicionais: list[str] = []
    for conceito in CONCEITOS_EXAMES_LAB:
        if not conceito.rotulo_adicional:
            continue
        if conceito.chave in chaves_solicitadas_detectadas:
            continue
        if (
            conceito.chave == "COAGULOGRAMA"
            and tem_coagulograma_no_laudo
            and ({"TAP", "TTPA"} & chaves_solicitadas_detectadas)
        ):
            # O coagulograma do laudo é o conjunto TAP/TTPA já pedido, não
            # um exame extra fora do pedido.
            continue
        if _termo_com_contexto_de_resultado(texto_norm, conceito):
            exames_adicionais.append(conceito.rotulo_adicional)

    total_solic = len(itens_solicitados)
    total_enc = len(exames_encontrados)
    score = (total_enc / total_solic * 100.0) if total_solic > 0 else 0.0

    return {
        "exames_solicitados_match": exames_solicitados_match,
        "exames_encontrados": exames_encontrados,
        "exames_faltantes": exames_faltantes,
        "exames_adicionais": exames_adicionais,
        "total_solicitados": total_solic,
        "total_encontrados": total_enc,
        "total_faltantes": len(exames_faltantes),
        "total_adicionais": len(exames_adicionais),
        "score_confianca": round(score, 1),
    }


def executar_conferencia_completa(
    pdf_bytes: bytes,
    paciente: Any,
    itens_solicitados: list[Any],
    procs_map: dict[int, Any],
) -> dict[str, Any]:
    """Executa a esteira completa: extração, match do paciente e cruzamento de exames."""
    texto_pdf = extrair_texto_pdf(pdf_bytes)

    if not texto_pdf or len(texto_pdf.strip()) < 15:
        return {
            "texto_extraido": "",
            "match_paciente_ok": False,
            "paciente_criterio_match": "Arquivo PDF ilegível, escaneado como imagem pura sem OCR ou corrompido.",
            "dados_paciente_encontrados": {},
            "exames_solicitados_match": [],
            "exames_encontrados": [],
            "exames_faltantes": [procs_map.get(i.sigtap_id).descricao for i in itens_solicitados if procs_map.get(i.sigtap_id)],
            "exames_adicionais": [],
            "total_solicitados": len(itens_solicitados),
            "total_encontrados": 0,
            "total_faltantes": len(itens_solicitados),
            "total_adicionais": 0,
            "score_confianca": 0.0,
            "status_conferencia": "inconsistente",
            "conferencia_limpa": False,
            "requer_justificativa": True,
            "mensagem": "O PDF enviado não contém texto digitalizável. Verifique o arquivo do laudo.",
        }

    match_paciente, criterio_pac, dados_pac = verificar_match_paciente(texto_pdf, paciente)
    conf_exames = verificar_procedimentos_laudo(texto_pdf, itens_solicitados, procs_map)

    faltantes = conf_exames["exames_faltantes"]
    adicionais = conf_exames["exames_adicionais"]

    # Critério de Aprovação Automática Limpa:
    # 1. Match do paciente confirmado (CPF, CNS ou Nome)
    # 2. Nenhum exame faltante (todos os solicitados presentes)
    # Exames fora do pedido SUS (particulares) que o laboratório executou no
    # mesmo material são apenas informativos: não bloqueiam a liberação.
    conferencia_limpa = bool(match_paciente and len(faltantes) == 0)

    aviso_adicionais = ""
    if adicionais:
        aviso_adicionais = (
            f" Atenção: o laudo também traz {len(adicionais)} exame(s) que não constam "
            "do pedido SUS e não serão faturados "
            f"({', '.join(adicionais)}), registrados apenas para conferência e sem impacto "
            "na liberação. Se algum deles deveria constar do pedido, solicite à Secretaria "
            "a inclusão do exame antes da conclusão."
        )

    if conferencia_limpa:
        status_conf = "aprovado_automatico"
        aviso_paciente = ""
        if dados_pac.get("aviso"):
            aviso_paciente = f" Aviso: {dados_pac['aviso']}"
        mensagem = (
            "Conferência aprovada: paciente e todos os exames solicitados foram "
            "conferidos com sucesso no PDF."
            + aviso_paciente
            + aviso_adicionais
        )
    elif not match_paciente:
        status_conf = "inconsistente"
        mensagem = (
            "Divergência Crítica de Paciente: O laudo anexado não aparenta pertencer ao cidadão informado."
            + aviso_adicionais
        )
    else:
        status_conf = "inconsistente"
        mensagem = (
            f"Inconsistências identificadas no laudo: {len(faltantes)} exame(s) "
            "faltante(s). O pedido foi encaminhado para a Auditoria da Secretaria."
            + aviso_adicionais
        )

    return {
        "texto_extraido": texto_pdf,
        "match_paciente_ok": match_paciente,
        "paciente_criterio_match": criterio_pac,
        "dados_paciente_encontrados": dados_pac,
        "exames_solicitados_match": conf_exames["exames_solicitados_match"],
        "exames_encontrados": conf_exames["exames_encontrados"],
        "exames_faltantes": faltantes,
        "exames_adicionais": adicionais,
        "total_solicitados": conf_exames["total_solicitados"],
        "total_encontrados": conf_exames["total_encontrados"],
        "total_faltantes": len(faltantes),
        "total_adicionais": len(adicionais),
        "score_confianca": conf_exames["score_confianca"],
        "status_conferencia": status_conf,
        "conferencia_limpa": conferencia_limpa,
        "requer_justificativa": not conferencia_limpa,
        "mensagem": mensagem,
    }
