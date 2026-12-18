import json as _json
import logging
import re
import threading
import time
import unicodedata
from datetime import date, datetime
from difflib import SequenceMatcher
from typing import Optional

from sqlalchemy import inspect as sa_inspect
from sqlalchemy import text
from sqlmodel import Session, select

from app.models.audit import AuditLog
from app.models.cadastros_saude import UnidadeSaude
from app.models.integracoes import IntegrationSettings, PecSyncLog
from app.models.settings import SystemSettings
from app.models.tfd import ExameFila, Paciente, PacienteHistorico, ViagemFila
from app.services.geradores import gerar_prontuario_aleatorio
from app.services.pec_tunnel import garantir_tunel_db

logger = logging.getLogger(__name__)

ADVISORY_LOCK_SYNC = 847291992
_SYNC_LOCK = threading.Lock()
_SYNC_RUNNING = False

_PREPOSICOES_NOME = frozenset({"DE", "DA", "DO", "DOS", "DAS", "E"})
_PLACEHOLDERS_MAE = frozenset({
    "NAO INFORMADO",
    "NAO INFORMADA",
    "NAO DECLARADO",
    "NAO DECLARADA",
    "DESCONHECIDO",
    "DESCONHECIDA",
    "IGNORADO",
    "IGNORADA",
    "SEM DECLARACAO",
    "NAO CONSTA",
    "NI",
    "N I",
    "NDA",
    "SEM MAE",
    "MAE DESCONHECIDA",
    "NAO SABE",
    "NAO POSSUI",
    "SEM INFORMACAO",
})
_NOMES_INVALIDOS = frozenset({
    "NAO IDENTIFICADO",
    "NAO IDENTIFICADA",
    "DESCONHECIDO",
    "DESCONHECIDA",
    "PACIENTE TESTE",
    "TESTE",
    "SEM NOME",
    "INDIGENTE",
    "IGNORADO",
})
_MUNICIPIOS_IGNORADOS = frozenset({
    "NAO INFORMADO",
    "IGNORADO",
    "SEM INFORMACAO",
    "NAO DECLARADO",
})

# Todas as tabelas com FK/referência direta a tfd_pacientes.id
_REFERENCIAS_SIMPLES_PACIENTE: tuple[tuple[str, str], ...] = (
    ("tfd_exames_fila", "paciente_id"),
    ("tfd_viagem_pacientes", "acompanhante_id"),
    ("tfd_viagem_fila", "paciente_id"),
    ("tfd_viagem_fila", "acompanhante_id"),
    ("tfd_paciente_unidades", "paciente_id"),
    ("tfd_viagem_recorrente_pacientes", "paciente_id"),
    ("tfd_viagem_recorrente_pacientes", "acompanhante_id"),
    ("tfd_pacientes_historico", "paciente_id"),
    ("usuarios", "paciente_id"),
    ("oxigenio_emprestimos", "paciente_id"),
    ("oxigenio_trocas_historico", "paciente_id"),
    ("oxigenio_cilindros_vazios", "paciente_id"),
    ("lab_fila_psf", "paciente_id"),
    ("lab_solic_mestre", "paciente_id"),
    ("lab_solicitacoes", "paciente_id"),
    ("lab_lote_itens", "paciente_id"),
    ("lab_resultado_arquivos", "paciente_id"),
    ("paciente_documentos", "paciente_id"),
    ("producoes_ambulatoriais", "paciente_id"),
    ("rmds_devolutiva_eventos", "paciente_id"),
    ("rnds_envio_logs", "paciente_id"),
    ("agendamentos_profissionais", "paciente_id"),
    ("whatsapp_logs", "paciente_id"),
    ("apac_solicitacoes", "paciente_id"),
)


def is_sync_running() -> bool:
    return _SYNC_RUNNING


def limpar_cpf(cpf: Optional[str]) -> str:
    if not cpf:
        return ""
    digits = re.sub(r"\D", "", str(cpf))
    if len(digits) != 11:
        return ""
    # Rejeita CPFs com todos os dígitos iguais
    if digits == digits[0] * 11:
        return ""
    return digits


def limpar_cns(cns: Optional[str]) -> str:
    if not cns:
        return ""
    digits = re.sub(r"\D", "", str(cns))
    if len(digits) != 15:
        return ""
    if digits == digits[0] * 15:
        return ""
    return digits


def normalizar_nome(texto: Optional[str]) -> str:
    if not texto:
        return ""
    n = unicodedata.normalize("NFKD", str(texto)).encode("ASCII", "ignore").decode("ASCII")
    n = re.sub(r"[^A-Za-z0-9\s]", " ", n)
    return re.sub(r"\s+", " ", n).strip().upper()


def normalizar_nome_sem_prep(texto: Optional[str]) -> str:
    tokens = [t for t in normalizar_nome(texto).split() if t and t not in _PREPOSICOES_NOME]
    return " ".join(tokens)


def limpar_nome_mae(mae: Optional[str]) -> str:
    n = normalizar_nome(mae)
    if not n or len(n) <= 1 or n in _PLACEHOLDERS_MAE:
        return ""
    return n


def comparar_nomes_mae(mae1: Optional[str], mae2: Optional[str]) -> bool:
    """Verifica compatibilidade entre nomes de mãe.

    Ignora placeholders ("NAO INFORMADO", "IGNORADA", etc.). Quando ambos são válidos,
    aceita igualdade, equivalência sem preposições, mesmo primeiro nome ou alta
    similaridade ortográfica.
    """
    n1 = limpar_nome_mae(mae1)
    n2 = limpar_nome_mae(mae2)
    if not n1 or not n2:
        return True
    if n1 == n2:
        return True
    s1 = normalizar_nome_sem_prep(n1)
    s2 = normalizar_nome_sem_prep(n2)
    if s1 == s2:
        return True
    t1 = s1.split()
    t2 = s2.split()
    if t1 and t2 and t1[0] == t2[0]:
        return True
    return SequenceMatcher(None, s1, s2).ratio() >= 0.86


def nomes_mae_iguais_fortes(mae1: Optional[str], mae2: Optional[str]) -> bool:
    """Igualdade estrita entre nomes de mãe válidos (para regras de alta confiança).

    Diferente de :func:`comparar_nomes_mae`, não aceita só o primeiro nome nem
    similaridade parcial: exige o nome completo da mãe idêntico após normalização.
    """
    n1 = normalizar_nome_sem_prep(limpar_nome_mae(mae1))
    n2 = normalizar_nome_sem_prep(limpar_nome_mae(mae2))
    return bool(n1 and n2 and n1 == n2)


def sexos_compativeis(sexo1: Optional[str], sexo2: Optional[str]) -> bool:
    """Conflita apenas quando os dois sexos são conhecidos e diferentes."""
    s1 = normalizar_nome(sexo1)
    s2 = normalizar_nome(sexo2)
    c1 = s1[:1] if s1[:1] in ("M", "F") else ""
    c2 = s2[:1] if s2[:1] in ("M", "F") else ""
    return not c1 or not c2 or c1 == c2


def identificadores_complementares(
    cpf1: Optional[str],
    cns1: Optional[str],
    cpf2: Optional[str],
    cns2: Optional[str],
) -> bool:
    """Um cadastro só tem CPF e o outro só tem CNS (sem sobreposição de documento)."""
    cpf1, cns1 = limpar_cpf(cpf1), limpar_cns(cns1)
    cpf2, cns2 = limpar_cpf(cpf2), limpar_cns(cns2)
    return bool(
        (cpf1 and not cns1 and cns2 and not cpf2)
        or (cpf2 and not cns2 and cns1 and not cpf1)
    )


def mesma_pessoa_por_nome_mae_e_nascimento(p1: Paciente, p2: Paciente) -> bool:
    """Alta confiança: mesmo nome completo + mesma mãe + sexo compatível.

    Normalmente exige nascimento com diferença de no máximo 1 dia. Cobre o
    caso em que um cadastro tem CPF e outro só CNS (comum quando o PEC gera um
    cidadão duplicado com a data de nascimento deslocada em um dia), sem
    confundir homônimos com mães diferentes ou CPFs divergentes.

    Quando os documentos são complementares (um só tem CPF, o outro só tem
    CNS), aceita um deslocamento maior de data (até 366 dias), pois o nome
    completo e a mãe idênticos já apontam para o mesmo cidadão.
    """
    nome1 = normalizar_nome_sem_prep(p1.nome)
    nome2 = normalizar_nome_sem_prep(p2.nome)
    if not nome1 or nome1 != nome2 or len(nome1.split()) < 2:
        return False
    if not p1.nascimento or not p2.nascimento:
        return False
    if not nomes_mae_iguais_fortes(p1.nome_mae, p2.nome_mae):
        return False
    if not sexos_compativeis(p1.sexo, p2.sexo):
        return False
    cpf1, cpf2 = limpar_cpf(p1.cpf), limpar_cpf(p2.cpf)
    if cpf1 and cpf2 and cpf1 != cpf2:
        return False
    diff_dias = abs((p1.nascimento - p2.nascimento).days)
    if diff_dias > 1:
        complementares = identificadores_complementares(p1.cpf, p1.cns, p2.cpf, p2.cns)
        if not (complementares and diff_dias <= 366):
            return False
    return True


def nomes_sao_compativeis(nome1: Optional[str], nome2: Optional[str]) -> bool:
    """Compara dois nomes completos de cidadão tolerando preposições e sobrenome de casado,
    sem confundir gêmeos ou irmãos (ex: MARIA CLARA SILVA vs MARIA PAULA SILVA -> False).
    """
    s1 = normalizar_nome_sem_prep(nome1)
    s2 = normalizar_nome_sem_prep(nome2)
    if not s1 or not s2:
        return False
    if s1 == s2:
        return True
    t1 = s1.split()
    t2 = s2.split()
    if len(t1) < 2 or len(t2) < 2:
        return False
    if t1[0] != t2[0]:
        return False
    curto, longo = (t1, t2) if len(t1) <= len(t2) else (t2, t1)
    idx = 0
    for tok in curto:
        achou = False
        while idx < len(longo):
            if longo[idx] == tok:
                achou = True
                idx += 1
                break
            idx += 1
        if not achou:
            return False
    return True


def _nomes_similares_mesmo_documento(nome1: Optional[str], nome2: Optional[str]) -> bool:
    """Aceita pequenas variações ortográficas ou troca de ordem de sobrenomes quando CPF/CNS já coincide."""
    if nomes_sao_compativeis(nome1, nome2):
        return True
    s1 = normalizar_nome_sem_prep(nome1)
    s2 = normalizar_nome_sem_prep(nome2)
    if not s1 or not s2:
        return False
    t1 = s1.split()
    t2 = s2.split()
    if len(t1) >= 2 and sorted(t1) == sorted(t2):
        return True
    if t1 and t2 and SequenceMatcher(None, s1, s2).ratio() >= 0.82:
        if SequenceMatcher(None, t1[0], t2[0]).ratio() >= 0.75 and SequenceMatcher(None, t1[-1], t2[-1]).ratio() >= 0.75:
            return True
    return False


def calcular_completude_endereco(logr: str, num: str, comp: str, bairro: str, cep: str) -> int:
    """Calcula score de completude e qualidade do endereço para priorização contra duplicatas."""
    score = 0
    l_clean = (logr or "").strip().upper()
    if l_clean and len(l_clean) > 3 and not any(x in l_clean for x in ("SEM NOME", "NAO INFORMADO", "NÃO INFORMADO", "IGNORADO", "SN", "S/N")):
        score += 4
    n_clean = (num or "").strip().upper()
    if n_clean and n_clean not in ("S/N", "SN", "0", "SEM NUMERO", "SEM NÚMERO", "NAO INFORMADO", "NÃO INFORMADO"):
        score += 3
    b_clean = (bairro or "").strip().upper()
    if b_clean and len(b_clean) > 2 and not any(x in b_clean for x in ("NAO INFORMADO", "NÃO INFORMADO", "IGNORADO")):
        score += 2
    c_clean = "".join(c for c in (cep or "") if c.isdigit())
    if len(c_clean) == 8:
        score += 2
    if comp and comp.strip():
        score += 1
    return score


def _eh_verdadeiro(val) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return int(val) == 1
    s = normalizar_nome(str(val or ""))
    return s in ("1", "TRUE", "T", "S", "SIM", "YES")


def _eh_explicitamente_falso(val) -> bool:
    if val is None:
        return False
    if isinstance(val, bool):
        return val is False
    if isinstance(val, (int, float)):
        return int(val) == 0
    s = normalizar_nome(str(val))
    if not s:
        return False
    return s in ("0", "FALSE", "F", "N", "NAO", "NO")


def _parse_data_opcional(val) -> date | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except Exception:
            continue
    return None


def _eh_cadastro_valido_pec(row_map: dict, cpf: str, cns: str, dt_nasc: date | None) -> bool:
    """Rejeita registros incompletos sem nenhum identificador civil ou nomes genéricos."""
    nome_norm = normalizar_nome(row_map.get("no_cidadao"))
    if not nome_norm or len(nome_norm) < 3 or nome_norm in _NOMES_INVALIDOS:
        return False
    return bool(cpf or cns or dt_nasc)


def classificar_situacao_pec(row_map: dict, municipio_sede: str = "Guapé") -> tuple[str, str, date | None]:
    """Identifica se o registro do e-SUS PEC indica Óbito, Mudança/Outro Município, Inativo ou Ativo.

    Retorna `(situacao, detalhe, data_obito)` onde `situacao` é `'obito'`,
    `'mudanca_municipio'`, `'mudanca_territorio'`, `'inativo'` ou `'ativo'`.

    PEC 6.x: o tipo de saída 2 de ``tb_dim_tipo_saida_cadastro`` é
    "Mudança de território" (saída da área da equipe), NÃO mudança de
    município. ``mudanca_municipio`` só quando o município de residência
    diverge da sede (ou a saída é explicitamente para outro município);
    saída de território sozinha vira ``mudanca_territorio`` — sinaliza para
    revisão do vínculo sem baixar pedidos da fila.
    """
    st_faleceu = any(
        _eh_verdadeiro(row_map.get(k))
        for k in ("st_faleceu_pec", "st_faleceu", "faleceu", "c_st_faleceu", "f_st_faleceu", "st_faleceu_fci")
    ) or _eh_explicitamente_falso(row_map.get("st_vivo_pec") if "st_vivo_pec" in row_map else row_map.get("st_vivo"))

    dt_obito = None
    for k in ("dt_obito_pec", "dt_obito", "dt_obito_fci"):
        dt_obito = _parse_data_opcional(row_map.get(k))
        if dt_obito:
            break

    ds_saida = normalizar_nome(
        row_map.get("ds_tipo_saida_pec") or row_map.get("ds_tipo_saida") or ""
    )
    co_saida = row_map.get("co_tipo_saida_pec") or row_map.get("co_dim_tipo_saida_cadastro") or row_map.get("co_tipo_saida_fci")
    try:
        co_saida_int = int(co_saida) if co_saida is not None and str(co_saida).strip().isdigit() else None
    except Exception:
        co_saida_int = None

    if st_faleceu or dt_obito is not None or "OBITO" in ds_saida or co_saida_int == 1:
        dt_str = f" em {dt_obito.strftime('%d/%m/%Y')}" if dt_obito else ""
        return "obito", f"Óbito identificado no e-SUS PEC{dt_str}.", dt_obito

    unificado_pec = _eh_verdadeiro(row_map.get("st_unificado_pec"))
    st_mudanca = not unificado_pec and any(
        _eh_verdadeiro(row_map.get(k))
        for k in (
            "st_mudanca_pec",
            "st_mudanca_territorio",
            "st_mudanca_municipio",
            "st_mudanca",
            "st_mudanca_fci",
            "st_saida_territorio_pec",
            "st_fora_area_pec",
            "st_fora_area",
        )
    )
    muni_raw = str(
        row_map.get("no_municipio_raw")
        or row_map.get("no_municipio_domicilio")
        or row_map.get("no_municipio_tb_cidadao")
        or row_map.get("no_municipio_cad")
        or row_map.get("no_municipio")
        or ""
    ).strip()
    muni_norm = normalizar_nome(muni_raw)
    sede_norm = normalizar_nome(municipio_sede or "Guapé") or "GUAPE"

    mudanca_por_saida = not unificado_pec and (
        st_mudanca
        or "MUDANCA" in ds_saida
        or "OUTRO MUNICIPIO" in ds_saida
        or "FORA DE AREA" in ds_saida
        or co_saida_int == 2
    )
    mudanca_por_cidade = not unificado_pec and (
        bool(muni_norm)
        and len(muni_norm) >= 3
        and muni_norm not in _MUNICIPIOS_IGNORADOS
        and sede_norm not in muni_norm
    )

    if mudanca_por_cidade or (not unificado_pec and "OUTRO MUNICIPIO" in ds_saida):
        detalhe = (
            f"Residente fora do município ({muni_raw}) / Mudança identificada no e-SUS PEC."
            if mudanca_por_cidade
            else "Mudança para outro município registrada no e-SUS PEC."
        )
        return "mudanca_municipio", detalhe, None

    if mudanca_por_saida:
        return (
            "mudanca_territorio",
            "Saída de território da equipe registrada no e-SUS PEC (revisar vínculo; pedidos mantidos).",
            None,
        )

    # Inativação interna no próprio PEC.
    # DIRETRIZ ARQUITETURAL 1 (PEC): Pacientes com status 'unificado' (st_unificado) ou vinculados a cidadão master
    # são considerados cidadãos comuns e ATIVOS, e não como inativos.
    inativo_pec = (
        _eh_explicitamente_falso(row_map.get("st_ativo"))
        or _eh_explicitamente_falso(row_map.get("st_ativo_para_exibicao"))
    )
    # Se o paciente é unificado no PEC, ele é considerado ativo/comum
    if _eh_verdadeiro(row_map.get("st_unificado_pec")):
        inativo_pec = False

    if not inativo_pec and _eh_verdadeiro(row_map.get("st_ficha_inativa_fci")) and not _eh_verdadeiro(row_map.get("tem_vinculo_v")) and not _eh_verdadeiro(row_map.get("st_unificado_pec")):
        inativo_pec = True

    if inativo_pec:
        return "inativo", "Cadastro inativo no e-SUS PEC.", None

    return "ativo", "", None


def aplicar_baixa_automatica_paciente(
    db: Session,
    paciente: Paciente,
    situacao: str,
    detalhe: str,
    data_obito: date | None = None,
    origem: str = "e-SUS PEC",
    agora: datetime | None = None,
) -> int:
    """Remove automaticamente o paciente da fila de espera ativa e registra histórico no prontuário."""
    if situacao not in ("obito", "mudanca_municipio") or not paciente.id:
        return 0

    agora = agora or datetime.utcnow()
    rotulo = "Óbito" if situacao == "obito" else "Mudança de Município"
    situacao_anterior = (getattr(paciente, "situacao_cadastral", None) or "ativo").strip().lower()

    paciente.situacao_cadastral = situacao
    paciente.motivo_situacao = (detalhe or rotulo)[:255]
    paciente.situacao_atualizada_em = agora
    if situacao == "obito" and data_obito is not None:
        paciente.data_obito = data_obito

    motivo_fila = f"Baixa automática ({rotulo}) via {origem}: {detalhe}".strip()[:500]
    itens_ativos = list(
        db.exec(
            select(ExameFila).where(
                ExameFila.paciente_id == paciente.id,
                ExameFila.ativo == True,  # noqa: E712
                ExameFila.status.in_(["aguardando", "agendado"]),
            )
        ).all()
    )

    ids_baixados: list[int] = []
    for ex in itens_ativos:
        ex.status_anterior = ex.status or ""
        ex.status = "cancelado"
        ex.ativo = False
        ex.motivo_remocao = motivo_fila
        ex.removido_em = agora
        ex.removido_por = f"Sincronização {origem}"[:120]
        db.add(ex)
        if ex.id:
            ids_baixados.append(ex.id)
        db.add(
            AuditLog(
                user_id=None,
                user_name=f"Sincronização {origem}"[:120],
                action="EXAM_REMOVE_AUTO",
                entity="EXAM",
                entity_id=ex.id,
                details=_json.dumps(
                    {
                        "situacao": situacao,
                        "motivo": motivo_fila,
                        "paciente_id": paciente.id,
                    },
                    ensure_ascii=False,
                ),
            )
        )

    viagens_ativas = list(
        db.exec(
            select(ViagemFila).where(
                ViagemFila.paciente_id == paciente.id,
                ViagemFila.status.in_(["aguardando", "alocado"]),
            )
        ).all()
    )
    for vf in viagens_ativas:
        vf.status = "cancelado"
        obs_atual = (vf.observacoes or "").strip()
        if motivo_fila not in obs_atual:
            vf.observacoes = f"{obs_atual} | {motivo_fila}"[:500] if obs_atual else motivo_fila
        db.add(vf)

    mudou_situacao = situacao_anterior != situacao
    if ids_baixados or mudou_situacao:
        tipo_ev = "OBITO_PEC" if situacao == "obito" else "MUDANCA_MUNICIPIO_PEC"
        resumo_hist = (
            f"{detalhe} {len(ids_baixados)} solicitação(ões) removida(s) automaticamente da fila ativa."
            if ids_baixados
            else f"{detalhe} Nenhuma solicitação ativa pendente na fila."
        )[:500]
        db.add(
            PacienteHistorico(
                paciente_id=paciente.id,
                tipo_evento=tipo_ev,
                motivo=rotulo,
                descricao=resumo_hist,
                origem=origem[:50],
                exames_baixados_qtd=len(ids_baixados),
                exames_baixados_ids=",".join(str(x) for x in ids_baixados)[:500],
                registrado_por=f"Sincronização {origem}"[:120],
                registrado_em=agora,
            )
        )
        carimbo_obs = f"[{agora.strftime('%d/%m/%Y')}] {rotulo} ({origem}): {detalhe}"
        obs_pac = (paciente.observacoes or "").strip()
        if carimbo_obs not in obs_pac:
            paciente.observacoes = f"{obs_pac}\n{carimbo_obs}"[-500:] if obs_pac else carimbo_obs[:500]

    db.add(paciente)
    return len(ids_baixados)


def _inspecionar_colunas_pec(pec_conn) -> dict[str, set[str]]:
    """Descobre colunas existentes nas tabelas do e-SUS PEC para compatibilidade entre versões (PEC 3/4 e PEC 5+)."""
    mapa: dict[str, set[str]] = {}
    try:
        rows = pec_conn.execute(
            text(
                """
                SELECT table_name, column_name
                FROM information_schema.columns
                WHERE table_schema IN ('public', current_schema())
                  AND table_name IN (
                      'tb_cidadao',
                      'tb_ods_cidadaos_vinculados',
                      'tb_acomp_cidadaos_vinculados',
                      'tb_fat_cidadao_pec',
                      'tb_dim_tipo_saida_cadastro',
                      'tb_dim_unidade_saude',
                      'tb_dim_equipe',
                      'tb_localidade',
                      'tb_municipio',
                      'tb_dim_municipio',
                      'tb_cds_cad_individual',
                      'tb_cidadao_nucleo_familiar',
                      'tb_cds_prof',
                      'tb_prof',
                      'tb_profissional',
                      'tb_dim_profissional',
                      'tb_fat_cad_individual',
                      'tb_fat_cidadao_territorio',
                      'tb_fat_visita_domiciliar',
                      'tb_cds_cad_domiciliar',
                      'tb_cidadao_vinculacao_equipe',
                      'tb_familia',
                      'tb_lotacao',
                      'tb_equipe',
                      'tb_cbo',
                      'tb_dim_cbo'
                  )
                """
            )
        ).all()
        for tname, cname in rows:
            mapa.setdefault(str(tname), set()).add(str(cname))
    except Exception:
        pass
    return mapa


def _filtrar_tabelas_acessiveis_pec(pec_conn, cols_pec: dict[str, set[str]]) -> tuple[dict[str, set[str]], list[str]]:
    """Testa SELECT 1 nas tabelas opcionais de ACS/profissionais para evitar falha por falta de permissão."""
    opcionais = (
        "tb_cidadao_nucleo_familiar",
        "tb_cidadao_vinculacao_equipe",
        "tb_familia",
        "tb_prof",
        "tb_profissional",
        "tb_dim_profissional",
        "tb_cds_prof",
        "tb_fat_cidadao_territorio",
        "tb_fat_cad_individual",
        "tb_fat_visita_domiciliar",
        "tb_lotacao",
    )
    filtrado = {k: set(v) for k, v in cols_pec.items()}
    sem_perm: list[str] = []
    for tbl in opcionais:
        if not filtrado.get(tbl):
            continue
        try:
            with pec_conn.begin_nested():
                pec_conn.execute(text(f"SELECT 1 FROM {tbl} LIMIT 1"))
        except Exception as exc:
            logger.warning("PEC Sync: sem permissão de leitura na tabela '%s': %s", tbl, exc)
            filtrado.pop(tbl, None)
            sem_perm.append(tbl)
    return filtrado, sem_perm


def _resolver_tabela_vinculados_pec(cols_pec: dict[str, set[str]]) -> tuple[str | None, set[str]]:
    """Detecta automaticamente a tabela de cidadãos vinculados do e-SUS PEC:
    - PEC 5.x+: `tb_ods_cidadaos_vinculados`
    - PEC 3.x / 4.x (legado): `tb_acomp_cidadaos_vinculados`
    - Fallback seguro: `(None, set())` caso nenhuma exista.
    """
    for cand in ("tb_ods_cidadaos_vinculados", "tb_acomp_cidadaos_vinculados"):
        cols = cols_pec.get(cand, set())
        if cols and "co_cidadao" in cols:
            return cand, cols
    return None, set()


def _coalesce_colunas_v(
    v_cols: set[str],
    colunas_v: tuple[str, ...],
    fallback_expr: str,
) -> str:
    """Monta COALESCE seguro usando apenas colunas realmente presentes na tabela de vinculados `v`."""
    partes = [f"NULLIF(TRIM(v.{col}::text), '')" for col in colunas_v if col in v_cols]
    if not partes:
        return fallback_expr
    return f"COALESCE({', '.join(partes)}, {fallback_expr})"


def _construir_query_pec(cols_pec: dict[str, set[str]]) -> str:
    """Constrói SELECT deduplicado por `co_seq_cidadao` adaptando-se às colunas da versão do e-SUS PEC."""
    c_cols = cols_pec.get("tb_cidadao", set())
    tabela_v, v_cols = _resolver_tabela_vinculados_pec(cols_pec)
    f_cols = cols_pec.get("tb_fat_cidadao_pec", set())
    ts_cols = cols_pec.get("tb_dim_tipo_saida_cadastro", set())
    u_cols = cols_pec.get("tb_dim_unidade_saude", set())
    e_cols = cols_pec.get("tb_dim_equipe", set())
    loc_cols = cols_pec.get("tb_localidade", set())
    mun_cols = cols_pec.get("tb_municipio", set())
    dm_cols = cols_pec.get("tb_dim_municipio", set())
    fci_cols = cols_pec.get("tb_cds_cad_individual", set())
    cnf_cols = cols_pec.get("tb_cidadao_nucleo_familiar", set())
    cds_prof_cols = cols_pec.get("tb_cds_prof", set())
    prof_cols = cols_pec.get("tb_prof", set()) or cols_pec.get("tb_profissional", set())
    prof_tbl = "tb_prof" if cols_pec.get("tb_prof") else ("tb_profissional" if cols_pec.get("tb_profissional") else "")
    dp_cols = cols_pec.get("tb_dim_profissional", set())
    fat_fci_cols = cols_pec.get("tb_fat_cad_individual", set())
    fat_terr_cols = cols_pec.get("tb_fat_cidadao_territorio", set())
    fat_vd_cols = cols_pec.get("tb_fat_visita_domiciliar", set())
    dcbo_cols = cols_pec.get("tb_dim_cbo", set())
    vinc_cols = cols_pec.get("tb_cidadao_vinculacao_equipe", set())
    fam_cols = cols_pec.get("tb_familia", set())

    def _primeira_col(cols: set[str], cands: tuple[str, ...]) -> str | None:
        for c_name in cands:
            if c_name in cols:
                return c_name
        return None

    logger.info(
        "PEC Sync: tabela de cidadãos vinculados detectada = %s",
        tabela_v or "nenhuma (usando apenas tb_cidadao)",
    )

    join_v = f"LEFT JOIN {tabela_v} v ON v.co_cidadao = c.co_seq_cidadao" if tabela_v else ""
    tem_f = bool(f_cols and "co_cidadao" in f_cols)
    join_f = "LEFT JOIN tb_fat_cidadao_pec f ON f.co_cidadao = c.co_seq_cidadao" if tem_f else ""
    tem_u = bool(tem_f and "co_dim_unidade_saude_vinc" in f_cols and (not u_cols or "co_seq_dim_unidade_saude" in u_cols))
    join_u = "LEFT JOIN tb_dim_unidade_saude u ON u.co_seq_dim_unidade_saude = f.co_dim_unidade_saude_vinc" if tem_u else ""
    tem_e = bool(tem_f and "co_dim_equipe_vinc" in f_cols and (not e_cols or "co_seq_dim_equipe" in e_cols))
    join_e = "LEFT JOIN tb_dim_equipe e ON e.co_seq_dim_equipe = f.co_dim_equipe_vinc" if tem_e else ""

    # ------------------------------------------------------------------
    # FONTE DE VERDADE DO VÍNCULO TERRITORIAL (PEC 5+)
    # 1) tb_cidadao_vinculacao_equipe = cadastro individual VIGENTE (1 linha
    #    por cidadão, atualizada a cada FCI) -> equipe/INE e unidade/CNES atuais.
    # 2) tb_familia (via tb_cidadao_nucleo_familiar) = cadastro domiciliar
    #    vigente -> usado quando o cadastro individual não traz vínculo.
    # 3) Somente então o snapshot do DW (tb_ods_cidadaos_vinculados /
    #    tb_fat_cidadao_pec), que fica defasado após mudança de território.
    # ------------------------------------------------------------------
    tem_ve = bool("co_cidadao" in vinc_cols and "nu_ine" in vinc_cols)
    join_ve = ""
    if tem_ve:
        ve_where = ["ve.co_cidadao = c.co_seq_cidadao"]
        if "st_saida_cadastro_obito" in vinc_cols:
            ve_where.append("COALESCE(ve.st_saida_cadastro_obito, 0) = 0")
        if "st_saida_cadastro_territorio" in vinc_cols:
            ve_where.append("COALESCE(ve.st_saida_cadastro_territorio, 0) = 0")
        if "dt_atualizacao_cadastro" in vinc_cols:
            ve_order = "ve.dt_atualizacao_cadastro DESC NULLS LAST"
        elif "co_seq_cidadao_vinculacao_eqp" in vinc_cols:
            ve_order = "ve.co_seq_cidadao_vinculacao_eqp DESC"
        else:
            ve_order = "1"
        ve_sel = ["ve.nu_ine"]
        ve_sel.append("ve.nu_cnes" if "nu_cnes" in vinc_cols else "NULL::text AS nu_cnes")
        ve_sel.append(
            "ve.co_prof_cadastrante_cds"
            if "co_prof_cadastrante_cds" in vinc_cols
            else "NULL::bigint AS co_prof_cadastrante_cds"
        )
        join_ve = (
            f"LEFT JOIN LATERAL (SELECT {', '.join(ve_sel)} "
            f"FROM tb_cidadao_vinculacao_equipe ve "
            f"WHERE {' AND '.join(ve_where)} ORDER BY {ve_order} LIMIT 1) ve ON TRUE"
        )

    tem_fam = bool("co_familia" in cnf_cols and "nu_ine" in fam_cols)
    join_fam = ""
    if tem_fam:
        fam_sel = ["tf.nu_ine"]
        fam_sel.append("tf.nu_cnes" if "nu_cnes" in fam_cols else "NULL::text AS nu_cnes")
        fam_order = (
            "cnf_fam.co_seq_cidadao_nucleo_familiar DESC"
            if "co_seq_cidadao_nucleo_familiar" in cnf_cols
            else "1"
        )
        join_fam = (
            f"LEFT JOIN LATERAL (SELECT {', '.join(fam_sel)} "
            f"FROM tb_cidadao_nucleo_familiar cnf_fam "
            f"JOIN tb_familia tf ON tf.co_seq_familia = cnf_fam.co_familia "
            f"WHERE cnf_fam.co_cidadao = c.co_seq_cidadao "
            f"AND NULLIF(TRIM(tf.nu_ine), '') IS NOT NULL "
            f"ORDER BY {fam_order} LIMIT 1) fam ON TRUE"
        )

    # Nomes de unidade/equipe a partir dos códigos vigentes (subselect evita
    # multiplicar linhas caso a dimensão tenha histórico duplicado).
    u_nu_cnes = "nu_cnes" in u_cols
    u_nome_col = "no_unidade_saude" if "no_unidade_saude" in u_cols else ""
    e_nu_ine = "nu_ine" in e_cols
    e_nome_col = "no_equipe" if "no_equipe" in e_cols else ""
    u_ve_pk = "co_seq_dim_unidade_saude" if "co_seq_dim_unidade_saude" in u_cols else (u_nome_col or "1")
    e_ve_pk = "co_seq_dim_equipe" if "co_seq_dim_equipe" in e_cols else (e_nome_col or "1")
    nome_unidade_ve = (
        f"(SELECT {u_nome_col} FROM tb_dim_unidade_saude WHERE nu_cnes = NULLIF(TRIM(ve.nu_cnes), '') "
        f"ORDER BY {u_ve_pk} LIMIT 1)"
        if (tem_ve and u_nu_cnes and u_nome_col)
        else ""
    )
    nome_equipe_ve = (
        f"(SELECT {e_nome_col} FROM tb_dim_equipe WHERE nu_ine = NULLIF(TRIM(ve.nu_ine), '') "
        f"ORDER BY {e_ve_pk} LIMIT 1)"
        if (tem_ve and e_nu_ine and e_nome_col)
        else ""
    )
    nome_unidade_fam = (
        f"(SELECT {u_nome_col} FROM tb_dim_unidade_saude WHERE nu_cnes = NULLIF(TRIM(fam.nu_cnes), '') "
        f"ORDER BY {u_ve_pk} LIMIT 1)"
        if (tem_fam and u_nu_cnes and u_nome_col)
        else ""
    )
    nome_equipe_fam = (
        f"(SELECT {e_nome_col} FROM tb_dim_equipe WHERE nu_ine = NULLIF(TRIM(fam.nu_ine), '') "
        f"ORDER BY {e_ve_pk} LIMIT 1)"
        if (tem_fam and e_nu_ine and e_nome_col)
        else ""
    )
    partes_equipe_ine = []
    if tem_ve:
        partes_equipe_ine.append("NULLIF(TRIM(ve.nu_ine), '')")
    if tem_fam:
        partes_equipe_ine.append("NULLIF(TRIM(fam.nu_ine), '')")
    equipe_atual = f"COALESCE({', '.join(partes_equipe_ine)})" if partes_equipe_ine else "NULL"

    # Join de localidade -> município real de residência
    join_loc = ""
    mun_loc_expr = None
    if "co_localidade_endereco" in c_cols and "co_localidade" in loc_cols:
        join_loc = "LEFT JOIN tb_localidade loc ON loc.co_localidade = c.co_localidade_endereco"
        if "co_municipio" in loc_cols and "co_municipio" in mun_cols and "no_municipio" in mun_cols:
            join_loc += " LEFT JOIN tb_municipio mun ON mun.co_municipio = loc.co_municipio"
            mun_loc_expr = "NULLIF(TRIM(mun.no_municipio), '')"
    elif "co_municipio_endereco" in c_cols and "co_municipio" in mun_cols and "no_municipio" in mun_cols:
        join_loc = "LEFT JOIN tb_municipio mun ON mun.co_municipio = c.co_municipio_endereco"
        mun_loc_expr = "NULLIF(TRIM(mun.no_municipio), '')"

    join_dm = ""
    dm_expr = None
    if tem_f and "co_dim_municipio" in f_cols and "co_seq_dim_municipio" in dm_cols and "no_municipio" in dm_cols:
        join_dm = "LEFT JOIN tb_dim_municipio dm ON dm.co_seq_dim_municipio = f.co_dim_municipio"
        dm_expr = "NULLIF(TRIM(dm.no_municipio), '')"

    # Join lateral na FCI mais recente (quando existir) sem multiplicar linhas.
    # PEC 6.x: tb_cds_cad_individual NÃO tem co_cidadao; o vínculo oficial é
    # co_unico_ficha = tb_cidadao.co_unico_ultima_ficha (mesmo join do DML de
    # tb_cidadao_nucleo_familiar no migrador 6.0.2). Legado mantém co_cidadao.
    join_fci = ""
    fci_link = ""
    if "co_cidadao" in fci_cols:
        fci_link = "fci_sub.co_cidadao = c.co_seq_cidadao"
    elif "co_unico_ficha" in fci_cols and "co_unico_ultima_ficha" in c_cols:
        fci_link = "fci_sub.co_unico_ficha = c.co_unico_ultima_ficha"
    elif "nu_cns_cidadao" in fci_cols and "nu_cns" in c_cols:
        fci_link = "NULLIF(TRIM(fci_sub.nu_cns_cidadao::text), '') = NULLIF(TRIM(c.nu_cns::text), '')"
    if fci_link:
        fci_order = []
        if "st_versao_atual" in fci_cols:
            fci_order.append("st_versao_atual DESC NULLS LAST")
        if "dt_cad_individual" in fci_cols:
            fci_order.append("dt_cad_individual DESC NULLS LAST")
        if "co_seq_cds_cad_individual" in fci_cols:
            fci_order.append("co_seq_cds_cad_individual DESC")
        order_fci_sql = ", ".join(fci_order) or "1"
        fci_sel = [
            col
            for col in (
                "st_ficha_inativa",
                "st_mudanca",
                "st_fora_area",
                "dt_obito",
                "tp_cds_origem",
                "st_faleceu",
                "co_tipo_saida",
                "tp_saida_cadastro",
                "co_cds_tipo_saida",
                "tp_cds_tipo_saida",
                "co_dim_tipo_saida_cadastro",
                "co_cds_prof",
                "co_cds_prof_cadastrante",
                "co_prof",
                "co_profissional",
                "no_profissional",
            )
            if col in fci_cols
        ]
        if fci_sel:
            join_fci = (
                f"LEFT JOIN LATERAL ("
                f"SELECT {', '.join(fci_sel)} FROM tb_cds_cad_individual fci_sub "
                f"WHERE {fci_link} "
                f"ORDER BY {order_fci_sql} LIMIT 1"
                f") fci ON TRUE"
            )

    # Joins opcionais para descobrir o ACS / profissional responsável pelo cadastro
    acs_exprs: list[str] = []
    if tabela_v:
        for ac in ("no_acs", "no_profissional_acs", "no_agente_saude", "no_profissional"):
            if ac in v_cols:
                acs_exprs.append(f"NULLIF(TRIM(v.{ac}::text), '')")

    join_cds_prof = ""
    join_cds_prof_nome = ""
    cds_prof_pk = _primeira_col(cds_prof_cols, ("co_seq_cds_prof", "co_cds_prof"))
    cds_prof_nome = _primeira_col(cds_prof_cols, ("no_profissional", "no_prof", "no_pessoa"))
    cds_prof_cns = _primeira_col(cds_prof_cols, ("nu_cns", "co_cns_prof", "nu_cns_profissional"))
    fci_cds_fk = _primeira_col(fci_cols, ("co_cds_prof", "co_cds_prof_cadastrante"))
    prof_pk = _primeira_col(prof_cols, ("co_seq_prof", "co_seq_profissional", "co_prof", "co_profissional"))
    prof_nome = _primeira_col(prof_cols, ("no_civil_profissional", "no_profissional", "no_prof", "no_pessoa"))
    prof_cns = _primeira_col(prof_cols, ("nu_cns", "nu_cns_profissional"))
    dp_pk = _primeira_col(dp_cols, ("co_seq_dim_profissional", "co_dim_profissional"))
    dp_nome = _primeira_col(dp_cols, ("no_profissional", "no_civil_profissional", "no_prof"))
    dp_cns = _primeira_col(dp_cols, ("nu_cns",))

    # Prioridade 1: tb_cidadao_nucleo_familiar (co_cidadao -> nu_cns_profissional + nu_cbo2002 = 515105 -> tb_prof/tb_dim_profissional)
    join_cnf_acs = ""
    sel_ine_acs = "'' AS nu_ine_acs"
    cnf_cns_col = _primeira_col(cnf_cols, ("nu_cns_profissional", "nu_cns_prof"))
    cnf_cbo_col = _primeira_col(cnf_cols, ("nu_cbo2002", "nu_cbo_2002", "co_cbo"))
    if "co_cidadao" in cnf_cols and cnf_cns_col and ((prof_tbl and prof_cns and prof_nome) or (dp_cns and dp_nome)):
        cnf_wh = [
            "cnf_sub.co_cidadao = c.co_seq_cidadao",
            f"NULLIF(TRIM(cnf_sub.{cnf_cns_col}::text), '') IS NOT NULL",
        ]
        if cnf_cbo_col:
            # 515105 = ACS; 322255 = Técnico em Agente Comunitário de Saúde
            # (codificação usada por parte dos municípios no PEC 5). CBO vazio
            # não pode descartar o vínculo: muitas bases gravam o ACS da
            # família sem CBO. O nome é validado contra a lista de ACS do CNES
            # em _resolver_acs_linha.
            cnf_wh.append(
                f"(NULLIF(TRIM(cnf_sub.{cnf_cbo_col}::text), '') IS NULL"
                f" OR TRIM(cnf_sub.{cnf_cbo_col}::text) LIKE '5151%'"
                f" OR TRIM(cnf_sub.{cnf_cbo_col}::text) = '322255')"
            )
        cnf_ord = []
        # Prefere o núcleo familiar da equipe vigente do cidadão.
        if "nu_ine" in cnf_cols and partes_equipe_ine:
            cnf_ord.append(
                f"CASE WHEN NULLIF(TRIM(cnf_sub.nu_ine::text), '') = {equipe_atual} THEN 0 ELSE 1 END"
            )
        if cnf_cbo_col:
            # 0 = CBO de ACS, 1 = CBO vazio, 2 = outro profissional.
            cnf_ord.append(
                f"CASE WHEN TRIM(cnf_sub.{cnf_cbo_col}::text) LIKE '5151%'"
                f" OR TRIM(cnf_sub.{cnf_cbo_col}::text) = '322255' THEN 0"
                f" WHEN NULLIF(TRIM(cnf_sub.{cnf_cbo_col}::text), '') IS NULL THEN 1"
                f" ELSE 2 END"
            )
        if "st_mudou_se" in cnf_cols:
            cnf_ord.append(
                "CASE WHEN COALESCE(cnf_sub.st_mudou_se::text, '0') IN ('0', 'false', 'f', 'FALSE') THEN 0 ELSE 1 END"
            )
        if "st_ativo" in cnf_cols:
            cnf_ord.append("CASE WHEN COALESCE(cnf_sub.st_ativo::text, '1') IN ('1', 'true', 't', 'TRUE') THEN 0 ELSE 1 END")
        if "dt_ultima_atualizacao" in cnf_cols:
            cnf_ord.append("cnf_sub.dt_ultima_atualizacao DESC NULLS LAST")
        if "co_seq_cidadao_nucleo_familiar" in cnf_cols:
            cnf_ord.append("cnf_sub.co_seq_cidadao_nucleo_familiar DESC")
        elif "co_familia" in cnf_cols:
            cnf_ord.append("cnf_sub.co_familia DESC NULLS LAST")
        cnf_ord_sql = ", ".join(cnf_ord) or "1"

        if prof_tbl and prof_cns and prof_nome:
            cnf_prof_join = f"JOIN {prof_tbl} cnf_pf ON NULLIF(TRIM(cnf_pf.{prof_cns}::text), '') = NULLIF(TRIM(cnf_sub.{cnf_cns_col}::text), '')"
            cnf_prof_sel = f"cnf_pf.{prof_nome}"
        else:
            cnf_prof_join = f"JOIN tb_dim_profissional cnf_dp ON NULLIF(TRIM(cnf_dp.{dp_cns}::text), '') = NULLIF(TRIM(cnf_sub.{cnf_cns_col}::text), '')"
            cnf_prof_sel = f"cnf_dp.{dp_nome}"

        cnf_ine_sel = (
            "NULLIF(TRIM(cnf_sub.nu_ine::text), '') AS nu_ine_cnf"
            if "nu_ine" in cnf_cols
            else "NULL::text AS nu_ine_cnf"
        )
        join_cnf_acs = (
            f"LEFT JOIN LATERAL ("
            f"SELECT {cnf_prof_sel} AS no_acs_cnf, {cnf_ine_sel} "
            f"FROM tb_cidadao_nucleo_familiar cnf_sub "
            f"{cnf_prof_join} "
            f"WHERE {' AND '.join(cnf_wh)} "
            f"ORDER BY {cnf_ord_sql} LIMIT 1"
            f") cnf_acs ON TRUE"
        )
        acs_exprs.insert(0, "NULLIF(TRIM(cnf_acs.no_acs_cnf::text), '')")
        sel_ine_acs = "NULLIF(TRIM(cnf_acs.nu_ine_cnf::text), '') AS nu_ine_acs"

    join_ve_prof = ""
    if tem_ve and "co_prof_cadastrante_cds" in vinc_cols and cds_prof_pk and cds_prof_cns and dp_cns and dp_nome:
        # Profissional cadastrante do vínculo vigente (PEC 6.x):
        # tb_cidadao_vinculacao_equipe.co_prof_cadastrante_cds -> tb_cds_prof
        # (CNS/CBO) -> tb_dim_profissional (nome). Fonte de ACS quando o
        # núcleo familiar não traz o profissional.
        join_ve_prof = (
            f"LEFT JOIN tb_cds_prof ve_p ON ve_p.{cds_prof_pk} = ve.co_prof_cadastrante_cds "
            f"LEFT JOIN tb_dim_profissional ve_dp ON NULLIF(TRIM(ve_dp.{dp_cns}::text), '') = NULLIF(TRIM(ve_p.{cds_prof_cns}::text), '')"
        )
        acs_exprs.append(f"NULLIF(TRIM(ve_dp.{dp_nome}::text), '')")

    if join_fci and fci_cds_fk and cds_prof_pk:
        join_cds_prof = f"LEFT JOIN tb_cds_prof cds_p ON cds_p.{cds_prof_pk} = fci.{fci_cds_fk}"
        if cds_prof_nome:
            acs_exprs.append(f"NULLIF(TRIM(cds_p.{cds_prof_nome}::text), '')")
        elif cds_prof_cns and prof_tbl and prof_cns and prof_nome:
            join_cds_prof_nome = f"LEFT JOIN {prof_tbl} pf_cds ON NULLIF(TRIM(pf_cds.{prof_cns}::text), '') = NULLIF(TRIM(cds_p.{cds_prof_cns}::text), '')"
            acs_exprs.append(f"NULLIF(TRIM(pf_cds.{prof_nome}::text), '')")
        elif cds_prof_cns and dp_cns and dp_nome:
            join_cds_prof_nome = f"LEFT JOIN tb_dim_profissional dp_cds ON NULLIF(TRIM(dp_cds.{dp_cns}::text), '') = NULLIF(TRIM(cds_p.{cds_prof_cns}::text), '')"
            acs_exprs.append(f"NULLIF(TRIM(dp_cds.{dp_nome}::text), '')")

    join_prof_fci = ""
    fci_prof_fk = _primeira_col(fci_cols, ("co_prof", "co_profissional"))
    if join_fci and fci_prof_fk and prof_tbl and prof_pk and prof_nome:
        join_prof_fci = f"LEFT JOIN {prof_tbl} pf_fci ON pf_fci.{prof_pk} = fci.{fci_prof_fk}"
        acs_exprs.append(f"NULLIF(TRIM(pf_fci.{prof_nome}::text), '')")

    if join_fci and "no_profissional" in fci_cols:
        acs_exprs.append("NULLIF(TRIM(fci.no_profissional::text), '')")

    def _montar_lateral_fat_acs(
        tbl: str,
        tbl_cols: set[str],
        alias: str,
        seq_col: str,
        only_acs_cbo: bool,
        exigir_equipe: bool = False,
    ) -> str:
        fk_col = "co_fat_cidadao_pec" if (tem_f and "co_seq_fat_cidadao_pec" in f_cols and "co_fat_cidadao_pec" in tbl_cols) else (
            "co_cidadao" if "co_cidadao" in tbl_cols else ""
        )
        parent_expr = "f.co_seq_fat_cidadao_pec" if fk_col == "co_fat_cidadao_pec" else "c.co_seq_cidadao"
        if not (fk_col and "co_dim_profissional" in tbl_cols and dp_pk and dp_nome):
            return ""
        wh = [f"{alias}_sub.{fk_col} = {parent_expr}"]
        if "st_ficha_inativa" in tbl_cols:
            wh.append(f"COALESCE({alias}_sub.st_ficha_inativa, 0) = 0")
        dcbo_join = ""
        ord_parts = []
        dcbo_pk = _primeira_col(dcbo_cols, ("co_seq_dim_cbo", "co_dim_cbo"))
        dcbo_num = _primeira_col(dcbo_cols, ("nu_cbo", "co_cbo"))
        acs_cbo_expr = ""
        if "co_dim_cbo" in tbl_cols and dcbo_pk and dcbo_num:
            dcbo_join = f"LEFT JOIN tb_dim_cbo {alias}_cbo ON {alias}_cbo.{dcbo_pk} = {alias}_sub.co_dim_cbo"
            acs_cbo_expr = (
                f"({alias}_cbo.{dcbo_num}::text LIKE '5151%' OR {alias}_cbo.{dcbo_num}::text = '322255')"
            )
            if only_acs_cbo:
                wh.append(acs_cbo_expr)
            else:
                ord_parts.append(f"CASE WHEN {acs_cbo_expr} THEN 0 ELSE 1 END")
        # Evita herdar o ACS de uma visita antiga de OUTRA equipe (ex.: paciente
        # que mudou de território mas cuja última visita foi na equipe anterior).
        eq_join = ""
        eq_pk_col = _primeira_col(e_cols, ("co_seq_dim_equipe", "co_equipe"))
        if exigir_equipe and "co_dim_equipe" in tbl_cols and eq_pk_col:
            eq_join = f"JOIN tb_dim_equipe {alias}_eq ON {alias}_eq.{eq_pk_col} = {alias}_sub.co_dim_equipe"
            wh.append(
                f"({equipe_atual} IS NULL"
                f" OR NULLIF(TRIM({alias}_eq.nu_ine::text), '') = {equipe_atual})"
                if "nu_ine" in e_cols
                else "TRUE"
            )
        if "co_dim_tempo" in tbl_cols:
            ord_parts.append(f"{alias}_sub.co_dim_tempo DESC NULLS LAST")
        if seq_col in tbl_cols:
            ord_parts.append(f"{alias}_sub.{seq_col} DESC")
        ord_sql = ", ".join(ord_parts) or "1"
        acs_exprs.append(f"NULLIF(TRIM({alias}.no_prof_fat::text), '')")
        return (
            f"LEFT JOIN LATERAL ("
            f"SELECT {alias}_dp.{dp_nome} AS no_prof_fat "
            f"FROM {tbl} {alias}_sub "
            f"{dcbo_join} "
            f"{eq_join} "
            f"JOIN tb_dim_profissional {alias}_dp ON {alias}_dp.{dp_pk} = {alias}_sub.co_dim_profissional "
            f"WHERE {' AND '.join(wh)} "
            f"ORDER BY {ord_sql} LIMIT 1"
            f") {alias} ON TRUE"
        )

    join_fat_terr = _montar_lateral_fat_acs("tb_fat_cidadao_territorio", fat_terr_cols, "fat_terr", "co_seq_fat_cidadao_territorio", False)
    join_fat_fci = _montar_lateral_fat_acs("tb_fat_cad_individual", fat_fci_cols, "fat_acs", "co_seq_fat_cad_individual", False)
    join_fat_vd = _montar_lateral_fat_acs(
        "tb_fat_visita_domiciliar", fat_vd_cols, "fat_vd", "co_seq_fat_visita_domiciliar", True, exigir_equipe=True
    )

    sel_acs = f"COALESCE({', '.join(acs_exprs)}, '') AS no_acs_pec" if acs_exprs else "'' AS no_acs_pec"

    faleceu_exprs = []
    if "st_faleceu" in c_cols:
        faleceu_exprs.append("NULLIF(TRIM(c.st_faleceu::text), '')")
    if tem_f and "st_faleceu" in f_cols:
        faleceu_exprs.append("NULLIF(TRIM(f.st_faleceu::text), '')")
    if join_fci and "st_faleceu" in fci_cols:
        faleceu_exprs.append("NULLIF(TRIM(fci.st_faleceu::text), '')")
    sel_faleceu = f"COALESCE({', '.join(faleceu_exprs)}, '') AS st_faleceu_pec" if faleceu_exprs else "'' AS st_faleceu_pec"

    sel_st_vivo = "c.st_vivo::text AS st_vivo_pec" if "st_vivo" in c_cols else "'' AS st_vivo_pec"
    dt_obito_exprs = []
    if "dt_obito" in c_cols:
        dt_obito_exprs.append("c.dt_obito::date")
    if join_fci and "dt_obito" in fci_cols:
        dt_obito_exprs.append("fci.dt_obito::date")
    sel_dt_obito = (
        f"COALESCE({', '.join(dt_obito_exprs)}) AS dt_obito_pec"
        if dt_obito_exprs
        else "NULL::date AS dt_obito_pec"
    )

    mudanca_exprs = []
    if tabela_v and "st_mudanca_territorio" in v_cols:
        mudanca_exprs.append("NULLIF(TRIM(v.st_mudanca_territorio::text), '')")
    if "st_mudanca" in c_cols:
        mudanca_exprs.append("NULLIF(TRIM(c.st_mudanca::text), '')")
    if tem_f and "st_mudou_se" in f_cols:
        mudanca_exprs.append("NULLIF(TRIM(f.st_mudou_se::text), '')")
    if join_fci and "st_mudanca" in fci_cols:
        mudanca_exprs.append("NULLIF(TRIM(fci.st_mudanca::text), '')")
    sel_mudanca = f"COALESCE({', '.join(mudanca_exprs)}, '') AS st_mudanca_pec" if mudanca_exprs else "'' AS st_mudanca_pec"

    sel_fora_area = (
        "COALESCE(fci.st_fora_area::text, '') AS st_fora_area_pec"
        if join_fci and "st_fora_area" in fci_cols
        else "'' AS st_fora_area_pec"
    )
    sel_ficha_inativa = (
        "COALESCE(fci.st_ficha_inativa::text, '') AS st_ficha_inativa_fci"
        if join_fci and "st_ficha_inativa" in fci_cols
        else "'' AS st_ficha_inativa_fci"
    )

    co_saida_exprs = []
    if tem_f and "co_dim_tipo_saida_cadastro" in f_cols:
        co_saida_exprs.append("NULLIF(TRIM(f.co_dim_tipo_saida_cadastro::text), '')")
    if join_fci:
        for fc in ("co_tipo_saida", "tp_saida_cadastro", "co_cds_tipo_saida", "tp_cds_tipo_saida", "co_dim_tipo_saida_cadastro"):
            if fc in fci_cols:
                co_saida_exprs.append(f"NULLIF(TRIM(fci.{fc}::text), '')")
    sel_co_saida = (
        f"COALESCE({', '.join(co_saida_exprs)}, '') AS co_tipo_saida_pec"
        if co_saida_exprs
        else "'' AS co_tipo_saida_pec"
    )

    if tem_f and "co_dim_tipo_saida_cadastro" in f_cols and ts_cols and "ds_tipo_saida" in ts_cols:
        join_saida = "LEFT JOIN tb_dim_tipo_saida_cadastro ts ON ts.co_seq_dim_tipo_saida_cadastro = f.co_dim_tipo_saida_cadastro"
        sel_ds_saida = "COALESCE(ts.ds_tipo_saida, '') AS ds_tipo_saida_pec"
    else:
        join_saida = ""
        sel_ds_saida = "'' AS ds_tipo_saida_pec"

    sel_exibicao = "c.st_ativo_para_exibicao::text AS st_ativo_para_exibicao" if "st_ativo_para_exibicao" in c_cols else "'' AS st_ativo_para_exibicao"
    sel_no_pai = "c.no_pai" if "no_pai" in c_cols else "'' AS no_pai"
    sel_unificado = "c.st_unificado::text AS st_unificado_pec" if "st_unificado" in c_cols else "'' AS st_unificado_pec"
    master_col = "co_cidadao_master" if "co_cidadao_master" in c_cols else ("co_unico_cidadao_master" if "co_unico_cidadao_master" in c_cols else "")
    sel_master = f"c.{master_col}::text AS co_cidadao_master_pec" if master_col else "'' AS co_cidadao_master_pec"

    muni_exprs = []
    # Endereço do cadastro individual vigente prevalece sobre o domicílio do
    # snapshot do DW, que fica congelado na data do ETL. O município do
    # domicílio costuma continuar sendo o da família (Guapé) mesmo quando o
    # cidadão já se mudou; usar o individual detecta a mudança de município.
    if mun_loc_expr:
        muni_exprs.append(mun_loc_expr)
    if tabela_v:
        for mc in ("no_municipio_tb_cidadao", "no_municipio_domicilio"):
            if mc in v_cols:
                muni_exprs.append(f"NULLIF(TRIM(v.{mc}::text), '')")
    if "no_municipio" in c_cols:
        muni_exprs.append("NULLIF(TRIM(c.no_municipio), '')")
    if dm_expr:
        muni_exprs.append(dm_expr)
    co_muni_sql = f"COALESCE({', '.join(muni_exprs)}, '')" if muni_exprs else "''"

    # Endereço: prioriza o cadastro INDIVIDUAL vigente (tb_cidadao / colunas
    # *_tb_cidadao do snapshot) sobre o domicílio do snapshot do DW, que fica
    # congelado na data do ETL e não acompanha mudanças de endereço.
    sel_logradouro = _coalesce_colunas_v(v_cols, ("ds_logradouro_tb_cidadao", "ds_logradouro_domicilio"), "c.ds_logradouro")
    sel_numero = _coalesce_colunas_v(v_cols, ("nu_numero_tb_cidadao", "nu_numero_domicilio"), "c.nu_numero")
    sel_complemento = _coalesce_colunas_v(v_cols, ("ds_complemento_tb_cidadao", "ds_complemento_domicilio"), "c.ds_complemento")
    sel_bairro = _coalesce_colunas_v(v_cols, ("no_bairro_tb_cidadao", "no_bairro_domicilio"), "c.no_bairro")
    sel_cep = _coalesce_colunas_v(v_cols, ("ds_cep_tb_cidadao", "ds_cep_domicilio"), "c.ds_cep")
    micro_exprs = []
    if "nu_micro_area" in c_cols:
        micro_exprs.append("NULLIF(TRIM(c.nu_micro_area::text), '')")
    for mc in ("nu_micro_area_tb_cidadao", "nu_micro_area_domicilio"):
        if mc in v_cols:
            micro_exprs.append(f"NULLIF(TRIM(v.{mc}::text), '')")
    if "nu_micro_area" in c_cols:
        micro_exprs.append("c.nu_micro_area")
    sel_micro_area = f"COALESCE({', '.join(micro_exprs)}, '')" if micro_exprs else "''"
    # Saída do cadastro por mudança de território (PEC 5+): o vínculo vigente
    # é encerrado com st_saida_cadastro_territorio = 1 e nenhum vínculo novo
    # (saída = 0) é criado. É o "Mudança de território" mostrado no PEC e não
    # pode continuar passando como ativo.
    if "st_saida_cadastro_territorio" in vinc_cols:
        sel_saida_territorio = (
            "CASE WHEN EXISTS ("
            "SELECT 1 FROM tb_cidadao_vinculacao_equipe ve_s "
            "WHERE ve_s.co_cidadao = c.co_seq_cidadao "
            "AND COALESCE(ve_s.st_saida_cadastro_territorio, 0) = 1"
            ") AND NOT EXISTS ("
            "SELECT 1 FROM tb_cidadao_vinculacao_equipe ve_a "
            "WHERE ve_a.co_cidadao = c.co_seq_cidadao "
            "AND COALESCE(ve_a.st_saida_cadastro_territorio, 0) = 0"
            ") THEN '1' ELSE '' END AS st_saida_territorio_pec"
        )
    else:
        sel_saida_territorio = "'' AS st_saida_territorio_pec"

    sel_tem_vinculo = "CASE WHEN v.co_cidadao IS NOT NULL THEN 1 ELSE 0 END AS tem_vinculo_v" if tabela_v else "0 AS tem_vinculo_v"

    # Unidade/equipe: cadastro individual vigente -> cadastro domiciliar
    # vigente -> snapshot do DW (ODS/fat).
    cnes_dw = _coalesce_colunas_v(v_cols, ("nu_cnes_vinc_equipe",), "u.nu_cnes" if tem_u else "NULL")
    ine_dw = _coalesce_colunas_v(v_cols, ("nu_ine_vinc_equipe",), "e.nu_ine" if tem_e else "NULL")
    partes_cnes = []
    if tem_ve and "nu_cnes" in vinc_cols:
        partes_cnes.append("NULLIF(TRIM(ve.nu_cnes), '')")
    if tem_fam and "nu_cnes" in fam_cols:
        partes_cnes.append("NULLIF(TRIM(fam.nu_cnes), '')")
    partes_cnes.append(cnes_dw)
    sel_cnes = f"COALESCE({', '.join(partes_cnes)})"

    partes_unidade = [expr for expr in (nome_unidade_ve, nome_unidade_fam) if expr]
    if tem_u:
        partes_unidade.append("u.no_unidade_saude")
    sel_unidade = f"COALESCE({', '.join(partes_unidade)}) AS no_unidade_saude" if partes_unidade else "NULL AS no_unidade_saude"

    partes_ine = [expr for expr in (["NULLIF(TRIM(ve.nu_ine), '')"] if tem_ve else []) + (["NULLIF(TRIM(fam.nu_ine), '')"] if tem_fam else [])]
    partes_ine.append(ine_dw)
    sel_ine = f"COALESCE({', '.join(partes_ine)})"

    partes_equipe = [expr for expr in (nome_equipe_ve, nome_equipe_fam) if expr]
    if tem_e:
        partes_equipe.append("e.no_equipe")
    sel_equipe = f"COALESCE({', '.join(partes_equipe)})" if partes_equipe else "NULL"

    inner_order = ["c.co_seq_cidadao DESC"]
    if tabela_v:
        inner_order.append("(v.co_cidadao IS NOT NULL) DESC")
    if tem_f and "co_dim_tipo_saida_cadastro" in f_cols:
        inner_order.append("(f.co_dim_tipo_saida_cadastro IS NOT NULL) DESC")
    if tem_f and "co_seq_fat_cidadao_pec" in f_cols:
        inner_order.append("f.co_seq_fat_cidadao_pec DESC NULLS LAST")
    inner_order_sql = ", ".join(inner_order)

    return f"""
        SELECT * FROM (
            SELECT DISTINCT ON (c.co_seq_cidadao)
                c.co_seq_cidadao,
                c.no_cidadao,
                c.no_social,
                c.nu_cpf,
                c.nu_cns,
                c.dt_nascimento,
                c.no_sexo,
                c.no_mae,
                {sel_no_pai},
                c.nu_telefone_celular,
                c.nu_telefone_contato,
                c.nu_telefone_residencial,
                {sel_logradouro} AS ds_logradouro,
                {sel_numero} AS nu_numero,
                {sel_complemento} AS ds_complemento,
                {sel_bairro} AS no_bairro,
                {sel_cep} AS ds_cep,
                c.ds_ponto_referencia,
                {sel_micro_area} AS nu_micro_area,
                {co_muni_sql} AS no_municipio,
                {co_muni_sql} AS no_municipio_raw,
                {sel_faleceu},
                {sel_st_vivo},
                {sel_dt_obito},
                {sel_mudanca},
                {sel_saida_territorio},
                {sel_fora_area},
                {sel_ficha_inativa},
                {sel_co_saida},
                {sel_ds_saida},
                {sel_exibicao},
                {sel_unificado},
                {sel_master},
                {sel_tem_vinculo},
                c.dt_atualizado,
                c.st_ativo,
                {sel_cnes} AS nu_cnes,
                {sel_unidade},
                {sel_ine} AS nu_ine,
                {sel_equipe} AS no_equipe,
                {sel_acs},
                {sel_ine_acs}
            FROM tb_cidadao c
            {join_ve}
            {join_fam}
            {join_v}
            {join_f}
            {join_loc}
            {join_dm}
            {join_saida}
            {join_fci}
            {join_cnf_acs}
            {join_cds_prof}
            {join_cds_prof_nome}
            {join_prof_fci}
            {join_ve_prof}
            {join_fat_terr}
            {join_fat_fci}
            {join_fat_vd}
            {join_u}
            {join_e}
            ORDER BY {inner_order_sql}
        ) sub_pec
        ORDER BY CASE WHEN COALESCE(sub_pec.st_ativo::text, '1') IN ('1', 'true', 't', 'TRUE') THEN 0 ELSE 1 END,
                 sub_pec.dt_atualizado DESC NULLS LAST,
                 sub_pec.co_seq_cidadao DESC;
    """


def _carregar_mapa_acs_lotacao_pec(pec_conn, cols_pec: dict[str, set[str]]) -> dict[tuple[str, str], str]:
    """Carrega mapa (nu_ine, nu_micro_area) -> nome do ACS a partir de tb_lotacao quando disponível."""
    lot_cols = cols_pec.get("tb_lotacao", set())
    eq_cols = cols_pec.get("tb_equipe", set())
    prof_cols = cols_pec.get("tb_prof", set()) or cols_pec.get("tb_profissional", set())
    prof_tbl = "tb_prof" if cols_pec.get("tb_prof") else ("tb_profissional" if cols_pec.get("tb_profissional") else "")
    cbo_cols = cols_pec.get("tb_cbo", set())

    micro_col = next((c for c in ("nu_micro_area", "nu_microarea", "no_micro_area") if c in lot_cols), None)
    if not (lot_cols and micro_col and eq_cols and prof_tbl and prof_cols):
        return _carregar_mapa_acs_visitas_pec(pec_conn, cols_pec)

    eq_pk = next((c for c in ("co_seq_equipe", "co_equipe") if c in eq_cols), None)
    lot_eq_fk = next((c for c in ("co_equipe", "co_seq_equipe") if c in lot_cols), None)
    lot_prof_fk = next((c for c in ("co_prof", "co_profissional", "co_ator_papel") if c in lot_cols), None)
    prof_pk = next((c for c in ("co_seq_prof", "co_seq_profissional", "co_prof", "co_profissional") if c in prof_cols), None)
    prof_nome = next((c for c in ("no_civil_profissional", "no_profissional", "no_prof", "no_pessoa") if c in prof_cols), None)
    if not (eq_pk and "nu_ine" in eq_cols and lot_eq_fk and lot_prof_fk and prof_pk and prof_nome):
        return _carregar_mapa_acs_visitas_pec(pec_conn, cols_pec)

    cbo_join = ""
    cbo_filter = ""
    lot_cbo_fk = next((c for c in ("co_cbo", "co_seq_cbo") if c in lot_cols), None)
    cbo_pk = next((c for c in ("co_seq_cbo", "co_cbo") if c in cbo_cols), None)
    cbo_cod = next((c for c in ("co_cbo", "nu_cbo") if c in cbo_cols), None)
    if lot_cbo_fk and cbo_pk and cbo_cod:
        cbo_join = f"LEFT JOIN tb_cbo cb ON cb.{cbo_pk} = l.{lot_cbo_fk}"
        cbo_filter = f"AND (cb.{cbo_cod}::text LIKE '5151%' OR cb.{cbo_cod}::text = '322255')"
    elif "co_cbo" in lot_cols:
        cbo_filter = "AND (l.co_cbo::text LIKE '5151%' OR l.co_cbo::text = '322255')"

    ativo_filter = "AND COALESCE(l.st_ativo::text, '1') IN ('1', 'true', 't', 'TRUE')" if "st_ativo" in lot_cols else ""
    sql = f"""
        SELECT DISTINCT ON (TRIM(e.nu_ine::text), TRIM(l.{micro_col}::text))
            TRIM(e.nu_ine::text) AS nu_ine,
            TRIM(l.{micro_col}::text) AS microarea,
            TRIM(p.{prof_nome}::text) AS no_acs
        FROM tb_lotacao l
        JOIN tb_equipe e ON e.{eq_pk} = l.{lot_eq_fk}
        JOIN {prof_tbl} p ON p.{prof_pk} = l.{lot_prof_fk}
        {cbo_join}
        WHERE NULLIF(TRIM(l.{micro_col}::text), '') IS NOT NULL
          AND TRIM(l.{micro_col}::text) NOT IN ('-', '--')
          AND NULLIF(TRIM(e.nu_ine::text), '') IS NOT NULL
          AND TRIM(e.nu_ine::text) <> '-'
          AND NULLIF(TRIM(p.{prof_nome}::text), '') IS NOT NULL
          {cbo_filter}
          {ativo_filter}
    """
    mapa: dict[tuple[str, str], str] = {}
    try:
        for r in pec_conn.execute(text(sql)).mappings():
            ine = str(r.get("nu_ine") or "").strip()
            ma = str(r.get("microarea") or "").strip()
            acs = str(r.get("no_acs") or "").strip()
            if ine and ma and acs:
                mapa[(ine, ma)] = acs
                if ma.isdigit():
                    mapa[(ine, ma.zfill(2))] = acs
                    mapa[(ine, str(int(ma)))] = acs
    except Exception:
        pass
    if not mapa:
        return _carregar_mapa_acs_visitas_pec(pec_conn, cols_pec)
    return mapa


def _carregar_mapa_acs_visitas_pec(pec_conn, cols_pec: dict[str, set[str]]) -> dict[tuple[str, str], str]:
    """Fallback do mapa de ACS: (nu_ine, nu_micro_area) -> ACS pelas visitas domiciliares.

    Bases do e-SUS PEC 5+/DW normalmente não expõem ``tb_lotacao`` ao usuário
    de leitura, mas ``tb_fat_visita_domiciliar`` guarda a microárea e o ACS de
    cada visita. Usamos o ACS com mais visitas por (equipe, microárea), sem
    cruzar microáreas de equipes diferentes (números como 01/02/03 se repetem
    entre PSFs). A última visita não serve: uma visita isolada de outro ACS
    trocaria o responsável de toda a microárea.
    """
    vd_cols = cols_pec.get("tb_fat_visita_domiciliar", set())
    eq_cols = cols_pec.get("tb_dim_equipe", set())
    dp_cols = cols_pec.get("tb_dim_profissional", set())
    dcbo_cols = cols_pec.get("tb_dim_cbo", set())
    if not (vd_cols and eq_cols and dp_cols and dcbo_cols):
        return {}
    if not all(c in vd_cols for c in ("co_dim_equipe", "co_dim_profissional", "co_dim_cbo", "nu_micro_area")):
        return {}
    eq_pk = next((c for c in ("co_seq_dim_equipe", "co_equipe") if c in eq_cols), None)
    dp_pk = next((c for c in ("co_seq_dim_profissional", "co_dim_profissional") if c in dp_cols), None)
    dp_nome = next((c for c in ("no_profissional", "no_civil_profissional", "no_prof") if c in dp_cols), None)
    cbo_pk = next((c for c in ("co_seq_dim_cbo", "co_dim_cbo") if c in dcbo_cols), None)
    cbo_num = next((c for c in ("nu_cbo", "co_cbo") if c in dcbo_cols), None)
    if not (eq_pk and "nu_ine" in eq_cols and dp_pk and dp_nome and cbo_pk and cbo_num):
        return {}

    mapa: dict[tuple[str, str], str] = {}
    contagem: dict[tuple[str, str], dict[str, int]] = {}

    def _coletar(desde: str = "", somente_lacunas: bool = False) -> None:
        filtro_data = f"AND v.co_dim_tempo >= {desde}" if (desde and "co_dim_tempo" in vd_cols) else ""
        sql = f"""
            SELECT TRIM(e.nu_ine::text) AS nu_ine,
                   TRIM(v.nu_micro_area::text) AS microarea,
                   TRIM(p.{dp_nome}::text) AS no_acs,
                   COUNT(*) AS visitas
            FROM tb_fat_visita_domiciliar v
            JOIN tb_dim_equipe e ON e.{eq_pk} = v.co_dim_equipe
            JOIN tb_dim_profissional p ON p.{dp_pk} = v.co_dim_profissional
            LEFT JOIN tb_dim_cbo c ON c.{cbo_pk} = v.co_dim_cbo
            WHERE NULLIF(TRIM(v.nu_micro_area::text), '') IS NOT NULL
              AND TRIM(v.nu_micro_area::text) NOT IN ('-', '--')
              AND NULLIF(TRIM(e.nu_ine::text), '') IS NOT NULL
              AND TRIM(e.nu_ine::text) <> '-'
              AND NULLIF(TRIM(p.{dp_nome}::text), '') IS NOT NULL
              AND (c.{cbo_num}::text LIKE '5151%' OR c.{cbo_num}::text = '322255')
              {filtro_data}
            GROUP BY 1, 2, 3
        """
        try:
            for r in pec_conn.execute(text(sql)).mappings():
                ine = str(r.get("nu_ine") or "").strip()
                ma = str(r.get("microarea") or "").strip()
                acs = str(r.get("no_acs") or "").strip()
                if not (ine and ma and acs):
                    continue
                chave = (ine, ma)
                if somente_lacunas and chave in contagem:
                    continue
                atual = contagem.setdefault(chave, {})
                atual[acs] = atual.get(acs, 0) + int(r.get("visitas") or 0)
        except Exception:
            pass

    # 1) equipe/microárea dos últimos 24 meses; 2) histórico completo apenas
    # para as lacunas.
    _coletar("20240101")
    _coletar("", somente_lacunas=True)

    # Usa o ACS com MAIS visitas na microárea, não a última visita: uma visita
    # isolada de outro ACS não pode trocar o responsável de toda a microárea.
    for (ine, ma), cont in contagem.items():
        if not cont:
            continue
        acs = max(sorted(cont), key=lambda nome: cont[nome])
        mapa[(ine, ma)] = acs
        if ma.isdigit():
            mapa[(ine, ma.zfill(2))] = acs
            mapa[(ine, str(int(ma)))] = acs
    return mapa


def _construir_query_enderecos_pec(cols_pec: dict[str, set[str]]) -> str:
    """Constrói SELECT de enriquecimento de endereços adaptando-se automaticamente ao PEC 4 e PEC 5+."""
    tabela_v, v_cols = _resolver_tabela_vinculados_pec(cols_pec)
    join_v = f"LEFT JOIN {tabela_v} v ON v.co_cidadao = c.co_seq_cidadao" if tabela_v else ""
    sel_logradouro = _coalesce_colunas_v(v_cols, ("ds_logradouro_tb_cidadao", "ds_logradouro_domicilio"), "c.ds_logradouro")
    sel_numero = _coalesce_colunas_v(v_cols, ("nu_numero_tb_cidadao", "nu_numero_domicilio"), "c.nu_numero")
    sel_complemento = _coalesce_colunas_v(v_cols, ("ds_complemento_tb_cidadao", "ds_complemento_domicilio"), "c.ds_complemento")
    sel_bairro = _coalesce_colunas_v(v_cols, ("no_bairro_tb_cidadao", "no_bairro_domicilio"), "c.no_bairro")
    sel_cep = _coalesce_colunas_v(v_cols, ("ds_cep_tb_cidadao", "ds_cep_domicilio"), "c.ds_cep")
    sel_municipio = _coalesce_colunas_v(v_cols, ("no_municipio_domicilio", "no_municipio_tb_cidadao"), "'Guapé'")
    sel_microarea = _coalesce_colunas_v(v_cols, ("nu_micro_area_tb_cidadao", "nu_micro_area_domicilio"), "c.nu_micro_area")
    order_extra = ", (v.co_cidadao IS NOT NULL) DESC" if tabela_v else ""

    return f"""
        SELECT DISTINCT ON (c.co_seq_cidadao)
            c.co_seq_cidadao,
            c.nu_cpf,
            c.nu_cns,
            c.no_cidadao,
            c.dt_nascimento,
            {sel_logradouro} as logradouro,
            {sel_numero} as numero,
            {sel_complemento} as complemento,
            {sel_bairro} as bairro,
            {sel_cep} as cep,
            {sel_municipio} as municipio,
            c.ds_ponto_referencia as ponto_ref,
            {sel_microarea} as microarea
        FROM tb_cidadao c
        {join_v}
        WHERE COALESCE(c.st_ativo::text, '1') IN ('1', 'true', 't', 'TRUE')
          AND (
              {sel_logradouro} IS NOT NULL
              OR {sel_bairro} IS NOT NULL
          )
        ORDER BY c.co_seq_cidadao DESC{order_extra}
    """


def _tabelas_existentes(db: Session) -> set[str]:
    try:
        return set(sa_inspect(db.connection()).get_table_names())
    except Exception:
        try:
            bind = db.get_bind()
            if bind is None:
                return set()
            return set(sa_inspect(bind).get_table_names())
        except Exception:
            return set()


def _coletar_ids_com_vinculo(
    db: Session,
    tabelas: set[str] | None = None,
    com_mapa_tabelas: bool = False,
):
    """Retorna `(ids_com_vinculo, ids_usuario)` (ou também `tabela_ids_map` por tabela/coluna)."""
    tabs = tabelas if tabelas is not None else _tabelas_existentes(db)
    vinculados: set[int] = set()
    usuarios_pac: set[int] = set()
    tabela_ids_map: dict[tuple[str, str], set[int]] = {}

    for tabela, col in _REFERENCIAS_SIMPLES_PACIENTE + (("tfd_viagem_pacientes", "paciente_id"), ("tfd_faturamento", "paciente_id")):
        if tabela not in tabs:
            continue
        try:
            rows = db.execute(text(f"SELECT DISTINCT {col} FROM {tabela} WHERE {col} IS NOT NULL")).all()
            ids_t = {int(pid) for (pid,) in rows if pid is not None}
            tabela_ids_map[(tabela, col)] = ids_t
            if tabela == "tfd_pacientes_historico":
                continue
            vinculados.update(ids_t)
            if tabela == "usuarios":
                usuarios_pac.update(ids_t)
        except Exception:
            continue

    if com_mapa_tabelas:
        return vinculados, usuarios_pac, tabela_ids_map
    return vinculados, usuarios_pac


def _registros_compatíveis_para_mescla(p1: Paciente, p2: Paciente) -> bool:
    """Confirma que dois cadastros locais podem ser da mesma pessoa sem conflito rígido."""
    cpf1, cpf2 = limpar_cpf(p1.cpf), limpar_cpf(p2.cpf)
    cns1, cns2 = limpar_cns(p1.cns), limpar_cns(p2.cns)
    mesmo_cpf = bool(cpf1 and cpf1 == cpf2)
    mesmo_cns = bool(cns1 and cns2 and cns1 == cns2)
    nomes_doc_ok = _nomes_similares_mesmo_documento(p1.nome, p2.nome)
    mesmo_cns_forte = bool(
        mesmo_cns
        and p1.nascimento
        and p2.nascimento
        and abs((p1.nascimento - p2.nascimento).days) <= 2
        and nomes_doc_ok
        and comparar_nomes_mae(p1.nome_mae, p2.nome_mae)
    )
    # Mesmo nome completo + mesma mãe + sexo compatível e nascimento a até 1 dia:
    # é o padrão de duplicidade em que um cadastro tem CPF e o outro só CNS.
    mesmo_nome_mae_proximo = mesma_pessoa_por_nome_mae_e_nascimento(p1, p2)
    if cpf1 and cpf2 and cpf1 != cpf2 and not mesmo_cns_forte:
        return False
    # Mesmo CNS sem conflito de CPF e nome compatível/similar = mesma pessoa (tolera erro de digitação em nascimento/mãe)
    if mesmo_cns and nomes_doc_ok and not (cpf1 and cpf2 and cpf1 != cpf2):
        return True
    nome_sp1 = normalizar_nome_sem_prep(p1.nome)
    nome_sp2 = normalizar_nome_sem_prep(p2.nome)
    mesmo_nome_completo_e_nasc = bool(
        nome_sp1
        and nome_sp1 == nome_sp2
        and len(nome_sp1.split()) >= 3
        and p1.nascimento
        and p2.nascimento
        and p1.nascimento == p2.nascimento
        and not (cpf1 and cpf2)
    )
    if (
        cns1
        and cns2
        and cns1 != cns2
        and not mesmo_cpf
        and not mesmo_nome_completo_e_nasc
        and not mesmo_nome_mae_proximo
    ):
        return False
    if p1.nascimento and p2.nascimento and p1.nascimento != p2.nascimento:
        diff_dias = abs((p1.nascimento - p2.nascimento).days)
        if not mesmo_cpf and not (mesmo_cns and diff_dias <= 2 and nomes_doc_ok) and not mesmo_nome_mae_proximo:
            return False
    if not comparar_nomes_mae(p1.nome_mae, p2.nome_mae):
        if not mesmo_cpf and not mesmo_nome_completo_e_nasc and not mesmo_nome_mae_proximo:
            return False
    return True


def _score_paciente_master(
    p: Paciente,
    ids_vinculo: set[int],
    ids_usuario: set[int],
) -> tuple:
    """Quanto maior a tupla, melhor candidato para permanecer como registro principal (`PR-...`)."""
    pid = p.id or 0
    sit = (getattr(p, "situacao_cadastral", None) or "ativo").strip().lower()
    cpf = limpar_cpf(p.cpf)
    cns = limpar_cns(p.cns)
    return (
        1 if pid in ids_usuario else 0,
        1 if pid in ids_vinculo else 0,
        1 if sit == "ativo" else 0,
        1 if cpf else 0,
        1 if cns else 0,
        1 if p.nascimento is not None else 0,
        1 if p.co_seq_cidadao_pec is not None else 0,
        calcular_completude_endereco(
            p.endereco or "",
            p.endereco_numero or "",
            p.complemento or "",
            p.bairro or "",
            p.cep or "",
        ),
        1 if limpar_nome_mae(p.nome_mae) else 0,
        1 if (p.telefone or "").strip() else 0,
        -pid,
    )


def _consolidar_campos_master_em_memoria(
    master: Paciente,
    dup: Paciente,
    ids_vinculo: set[int],
    ids_usuario: set[int],
) -> None:
    """Enriquece `master` com os dados mais completos de `dup` sem emitir SQL individual."""
    if not master.id or not dup.id:
        return
    mid, did = int(master.id), int(dup.id)

    if not limpar_cpf(master.cpf) and limpar_cpf(dup.cpf):
        master.cpf = limpar_cpf(dup.cpf)
    if not limpar_cns(master.cns) and limpar_cns(dup.cns):
        master.cns = limpar_cns(dup.cns)
    if not master.nascimento and dup.nascimento:
        master.nascimento = dup.nascimento
    if not master.nome_social and dup.nome_social:
        master.nome_social = dup.nome_social
    if not limpar_nome_mae(master.nome_mae) and limpar_nome_mae(dup.nome_mae):
        master.nome_mae = dup.nome_mae
    if not limpar_nome_mae(getattr(master, "nome_pai", "")) and limpar_nome_mae(getattr(dup, "nome_pai", "")):
        master.nome_pai = dup.nome_pai
    if not master.sexo and dup.sexo:
        master.sexo = dup.sexo
    if not master.telefone and dup.telefone:
        master.telefone = dup.telefone
    if not master.codigo_prontuario and dup.codigo_prontuario:
        master.codigo_prontuario = dup.codigo_prontuario
    if not master.co_seq_cidadao_pec and dup.co_seq_cidadao_pec:
        master.co_seq_cidadao_pec = dup.co_seq_cidadao_pec

    score_m = calcular_completude_endereco(
        master.endereco or "",
        master.endereco_numero or "",
        master.complemento or "",
        master.bairro or "",
        master.cep or "",
    )
    score_d = calcular_completude_endereco(
        dup.endereco or "",
        dup.endereco_numero or "",
        dup.complemento or "",
        dup.bairro or "",
        dup.cep or "",
    )
    if score_d > score_m:
        for campo in ("endereco", "endereco_numero", "complemento", "bairro", "municipio", "cep", "ponto_referencia"):
            val_d = getattr(dup, campo, "")
            if val_d:
                setattr(master, campo, val_d)
    else:
        for campo in ("endereco", "endereco_numero", "complemento", "bairro", "municipio", "cep", "ponto_referencia"):
            if not getattr(master, campo, "") and getattr(dup, campo, ""):
                setattr(master, campo, getattr(dup, campo))

    if not master.unidade_saude_id and dup.unidade_saude_id:
        master.unidade_saude_id = dup.unidade_saude_id
    if not master.unidade_cnes and dup.unidade_cnes:
        master.unidade_cnes = dup.unidade_cnes
        master.unidade_nome = dup.unidade_nome
    if not master.equipe_ine and dup.equipe_ine:
        master.equipe_ine = dup.equipe_ine
        master.equipe_esf = dup.equipe_esf
    if not master.microarea and dup.microarea:
        master.microarea = dup.microarea
    if not master.acs_nome and dup.acs_nome:
        master.acs_nome = dup.acs_nome

    sit_m = (getattr(master, "situacao_cadastral", None) or "ativo").lower()
    sit_d = (getattr(dup, "situacao_cadastral", None) or "ativo").lower()
    if sit_m != "ativo" and sit_d == "ativo":
        master.situacao_cadastral = "ativo"
        master.motivo_situacao = ""
        master.data_obito = None
    elif sit_m == "ativo" and sit_d in ("obito", "mudanca_municipio", "mudanca_territorio"):
        if dup.sincronizado_em and (not master.sincronizado_em or dup.sincronizado_em > master.sincronizado_em):
            master.situacao_cadastral = sit_d
            master.motivo_situacao = dup.motivo_situacao
            if dup.data_obito and not master.data_obito:
                master.data_obito = dup.data_obito

    if did in ids_vinculo:
        ids_vinculo.add(mid)
    if did in ids_usuario:
        ids_usuario.add(mid)
    master.updated_at = datetime.utcnow()


def _mesclar_pacientes(
    db: Session,
    master: Paciente,
    dup: Paciente,
    tabelas: set[str],
    ids_vinculo: set[int],
    ids_usuario: set[int],
) -> int:
    """Transfere todas as referências de `dup` para `master`, consolida campos e remove `dup`."""
    if not master.id or not dup.id or master.id == dup.id:
        return 0

    mid, did = int(master.id), int(dup.id)
    migrados = 0

    # Trata constraints únicas ANTES do UPDATE
    if "tfd_viagem_pacientes" in tabelas:
        db.execute(
            text(
                "DELETE FROM tfd_viagem_pacientes "
                "WHERE paciente_id = :did "
                "AND viagem_id IN (SELECT viagem_id FROM tfd_viagem_pacientes WHERE paciente_id = :mid)"
            ),
            {"did": did, "mid": mid},
        )
        res = db.execute(
            text("UPDATE tfd_viagem_pacientes SET paciente_id = :mid WHERE paciente_id = :did"),
            {"did": did, "mid": mid},
        )
        migrados += getattr(res, "rowcount", 0) or 0

    if "tfd_faturamento" in tabelas:
        conflitos = db.execute(
            text(
                "SELECT f_dup.id FROM tfd_faturamento f_dup "
                "JOIN tfd_faturamento f_mas ON f_mas.paciente_id = :mid "
                "AND ((f_mas.viagem_id IS NULL AND f_dup.viagem_id IS NULL) OR f_mas.viagem_id = f_dup.viagem_id) "
                "AND f_mas.codigo_sigtap = f_dup.codigo_sigtap "
                "WHERE f_dup.paciente_id = :did"
            ),
            {"did": did, "mid": mid},
        ).all()
        if conflitos:
            for (cid,) in conflitos:
                db.execute(text("DELETE FROM tfd_faturamento WHERE id = :cid"), {"cid": int(cid)})
        res = db.execute(
            text("UPDATE tfd_faturamento SET paciente_id = :mid WHERE paciente_id = :did"),
            {"did": did, "mid": mid},
        )
        migrados += getattr(res, "rowcount", 0) or 0

    _preparar_colisoes_unicas_paciente(db, mid, did, tabelas)

    for tabela, col in _REFERENCIAS_SIMPLES_PACIENTE:
        if tabela not in tabelas:
            continue
        res = db.execute(
            text(f"UPDATE {tabela} SET {col} = :mid WHERE {col} = :did"),
            {"mid": mid, "did": did},
        )
        migrados += getattr(res, "rowcount", 0) or 0

    _consolidar_campos_master_em_memoria(master, dup, ids_vinculo, ids_usuario)
    db.add(master)
    db.flush()
    db.delete(dup)
    db.flush()
    return migrados


def _preparar_colisoes_unicas_paciente(
    db: Session, mid: int, did: int, tabelas: set[str]
) -> None:
    """Remove vínculos do duplicado que colidiriam com o master em constraints únicas.

    Deve rodar antes do UPDATE genérico de FKs. Sem isso, o merge de duplicados
    falha em `uq_tfd_paciente_unidade`/`uq_tfd_recorrente_paciente`.
    """
    if "tfd_paciente_unidades" in tabelas:
        db.execute(
            text(
                "DELETE FROM tfd_paciente_unidades "
                "WHERE paciente_id = :did "
                "AND unidade_saude_id IN ("
                "SELECT unidade_saude_id FROM tfd_paciente_unidades WHERE paciente_id = :mid)"
            ),
            {"did": did, "mid": mid},
        )
    if "tfd_viagem_recorrente_pacientes" in tabelas:
        db.execute(
            text(
                "DELETE FROM tfd_viagem_recorrente_pacientes "
                "WHERE paciente_id = :did "
                "AND recorrente_id IN ("
                "SELECT recorrente_id FROM tfd_viagem_recorrente_pacientes WHERE paciente_id = :mid)"
            ),
            {"did": did, "mid": mid},
        )


def _executar_lote_updates_fk(
    db: Session,
    tabela: str,
    col: str,
    pares: list[tuple[int, int]],
    chunk_size: int = 200,
) -> int:
    """Atualiza FK em lotes de `chunk_size` via `CASE` parametrizado (compatível PostgreSQL e SQLite)."""
    migrados = 0
    for ini in range(0, len(pares), chunk_size):
        bloco = pares[ini : ini + chunk_size]
        cases = " ".join(f"WHEN :d{i} THEN :m{i}" for i in range(len(bloco)))
        in_clause = ", ".join(f":d{i}" for i in range(len(bloco)))
        params = {}
        for i, (did, mid) in enumerate(bloco):
            params[f"d{i}"] = did
            params[f"m{i}"] = mid
        res = db.execute(
            text(f"UPDATE {tabela} SET {col} = CASE {col} {cases} END WHERE {col} IN ({in_clause})"),
            params,
        )
        migrados += getattr(res, "rowcount", 0) or 0
    return migrados


def _deletar_ids_em_lote(db: Session, tabela: str, col: str, ids: list[int], chunk_size: int = 500) -> None:
    for ini in range(0, len(ids), chunk_size):
        bloco = ids[ini : ini + chunk_size]
        in_clause = ", ".join(f":x{i}" for i in range(len(bloco)))
        params = {f"x{i}": v for i, v in enumerate(bloco)}
        db.execute(text(f"DELETE FROM {tabela} WHERE {col} IN ({in_clause})"), params)


def consolidar_pacientes_duplicados(
    db: Session,
    remover_inelegiveis_sem_vinculo: bool = True,
) -> dict:
    """Unifica cidadãos duplicados em `tfd_pacientes` (CPF, CNS, Nome+Nascimento+Mãe) em lote
    de alta velocidade e remove cadastros oriundos do PEC sem vínculos que estejam em óbito,
    mudança de município ou inativos.

    Também une o caso em que um cadastro tem CPF e o outro só tem CNS, com o
    mesmo nome completo, a mesma mãe e a data de nascimento deslocada em até
    um dia (ou documentos complementares com data mais distante).
    """
    tabelas = _tabelas_existentes(db)
    ids_vinculo, ids_usuario, tabela_ids_map = _coletar_ids_com_vinculo(db, tabelas, com_mapa_tabelas=True)
    pacientes = list(db.exec(select(Paciente).order_by(Paciente.id.asc())).all())
    total_antes = len(pacientes)
    por_id: dict[int, Paciente] = {p.id: p for p in pacientes if p.id}
    removidos_ids: set[int] = set()
    dup_to_master: dict[int, int] = {}
    masters_sujos: set[int] = set()
    duplicados_mesclados = 0
    referencias_migradas = 0
    inelegiveis_removidos = 0

    def _mesclar_grupo_mem(grupo_ids: list[int], apenas_ancora_unica: bool = False) -> Optional[Paciente]:
        nonlocal duplicados_mesclados
        vivos = [por_id[pid] for pid in grupo_ids if pid in por_id and pid not in removidos_ids]
        if len(vivos) <= 1:
            return vivos[0] if vivos else None
        if apenas_ancora_unica:
            ancoras = [p for p in vivos if p.nascimento is not None or limpar_cpf(p.cpf) or limpar_cns(p.cns)]
            sem_nasc = [p for p in vivos if p.nascimento is None and not limpar_cpf(p.cpf) and not limpar_cns(p.cns)]
            if len(ancoras) != 1 or not sem_nasc:
                return None
            master = ancoras[0]
            alvos_dup = sem_nasc
        else:
            vivos.sort(key=lambda p: _score_paciente_master(p, ids_vinculo, ids_usuario), reverse=True)
            master = vivos[0]
            alvos_dup = vivos[1:]

        if not master.id:
            return None
        for dup in alvos_dup:
            if not dup.id or dup.id == master.id or dup.id in removidos_ids:
                continue
            if not _registros_compatíveis_para_mescla(master, dup):
                continue
            _consolidar_campos_master_em_memoria(master, dup, ids_vinculo, ids_usuario)
            masters_sujos.add(int(master.id))
            dup_to_master[int(dup.id)] = int(master.id)
            removidos_ids.add(int(dup.id))
            duplicados_mesclados += 1
        return master

    # 1. Agrupa por CPF limpo
    por_cpf: dict[str, list[int]] = {}
    for pid, p in por_id.items():
        if pid in removidos_ids:
            continue
        c = limpar_cpf(p.cpf)
        if c:
            por_cpf.setdefault(c, []).append(pid)
    for grupo in por_cpf.values():
        if len(grupo) > 1:
            _mesclar_grupo_mem(grupo)

    # 2. Agrupa por CNS limpo
    por_cns: dict[str, list[int]] = {}
    for pid, p in por_id.items():
        if pid in removidos_ids:
            continue
        cns = limpar_cns(p.cns)
        if cns:
            por_cns.setdefault(cns, []).append(pid)
    for grupo in por_cns.values():
        if len(grupo) > 1:
            _mesclar_grupo_mem(grupo)

    # 2b. Agrupa por co_seq_cidadao_pec idêntico
    por_pec_id: dict[int, list[int]] = {}
    for pid, p in por_id.items():
        if pid in removidos_ids:
            continue
        if p.co_seq_cidadao_pec is not None:
            por_pec_id.setdefault(int(p.co_seq_cidadao_pec), []).append(pid)
    for grupo in por_pec_id.values():
        if len(grupo) > 1:
            _mesclar_grupo_mem(grupo)

    # 3. Agrupa por Nome (sem preposições) + Data de Nascimento
    por_nn: dict[tuple[str, str], list[int]] = {}
    por_nome_so: dict[str, list[int]] = {}
    for pid, p in por_id.items():
        if pid in removidos_ids:
            continue
        nome_sp = normalizar_nome_sem_prep(p.nome)
        if not nome_sp:
            continue
        por_nome_so.setdefault(nome_sp, []).append(pid)
        if p.nascimento:
            por_nn.setdefault((nome_sp, str(p.nascimento)), []).append(pid)

    for grupo in por_nn.values():
        if len(grupo) > 1:
            _mesclar_grupo_mem(grupo)

    # 3b. Mesma data de nascimento + nome da mãe não vazio idêntico/forte + sobrenome de casado ou erro leve de digitação
    por_nasc: dict[str, list[int]] = {}
    for pid, p in por_id.items():
        if pid in removidos_ids or not p.nascimento:
            continue
        if limpar_nome_mae(p.nome_mae):
            por_nasc.setdefault(str(p.nascimento), []).append(pid)
    for g_ids in por_nasc.values():
        if len(g_ids) <= 1 or len(g_ids) > 50:
            continue
        for idx_a in range(len(g_ids)):
            pid_a = g_ids[idx_a]
            if pid_a in removidos_ids:
                continue
            pa = por_id.get(pid_a)
            if not pa:
                continue
            mae_a = normalizar_nome_sem_prep(limpar_nome_mae(pa.nome_mae))
            if len(mae_a.split()) < 2:
                continue
            nome_a = normalizar_nome_sem_prep(pa.nome)
            toks_a = nome_a.split()
            if len(toks_a) < 2:
                continue
            cluster = [pid_a]
            for idx_b in range(idx_a + 1, len(g_ids)):
                pid_b = g_ids[idx_b]
                if pid_b in removidos_ids:
                    continue
                pb = por_id.get(pid_b)
                if not pb or not _registros_compatíveis_para_mescla(pa, pb):
                    continue
                mae_b = normalizar_nome_sem_prep(limpar_nome_mae(pb.nome_mae))
                if SequenceMatcher(None, mae_a, mae_b).ratio() < 0.90:
                    continue
                nome_b = normalizar_nome_sem_prep(pb.nome)
                toks_b = nome_b.split()
                if not toks_b or toks_a[0] != toks_b[0]:
                    continue
                mesmo_com_typo = len(toks_a) == len(toks_b) and SequenceMatcher(None, nome_a, nome_b).ratio() >= 0.92
                if nomes_sao_compativeis(nome_a, nome_b) or mesmo_com_typo:
                    cluster.append(pid_b)
            if len(cluster) > 1:
                _mesclar_grupo_mem(cluster)

    # 3c. Mesmo nome + mesma mãe + mesmo sexo, com nascimento a menos de 2 dias:
    # cobre o caso em que o PEC gerou um cadastro só com CNS e outro com CPF/CNS.
    por_nome_mae: dict[tuple[str, str], list[int]] = {}
    for pid, p in por_id.items():
        if pid in removidos_ids or not p.nascimento:
            continue
        nome_sp = normalizar_nome_sem_prep(p.nome)
        if not nome_sp or len(nome_sp.split()) < 2:
            continue
        mae_sp = normalizar_nome_sem_prep(limpar_nome_mae(p.nome_mae))
        if not mae_sp:
            continue
        por_nome_mae.setdefault((nome_sp, mae_sp), []).append(pid)

    for g_ids in por_nome_mae.values():
        if len(g_ids) <= 1 or len(g_ids) > 50:
            continue
        ordenados = sorted(
            (pid for pid in g_ids if pid not in removidos_ids and por_id[pid].nascimento),
            key=lambda pid: por_id[pid].nascimento,
        )
        cluster: list[int] = []
        for pid in ordenados:
            if not cluster:
                cluster = [pid]
                continue
            base = por_id[cluster[0]]
            cand = por_id[pid]
            if mesma_pessoa_por_nome_mae_e_nascimento(base, cand):
                cluster.append(pid)
            else:
                if len(cluster) > 1:
                    _mesclar_grupo_mem(cluster)
                cluster = [pid]
        if len(cluster) > 1:
            _mesclar_grupo_mem(cluster)

    # 4. Registros legados sem data de nascimento e sem CPF/CNS com âncora única pelo nome completo
    for nome_sp, g_ids in por_nome_so.items():
        if len(g_ids) > 1 and len(nome_sp.split()) >= 2:
            _mesclar_grupo_mem(g_ids, apenas_ancora_unica=True)

    # Compressão de caminho transitiva (A -> B -> C passa a ser A -> C)
    if dup_to_master:
        for did in list(dup_to_master.keys()):
            alvo = dup_to_master[did]
            vistos_c = {did}
            while alvo in dup_to_master and alvo not in vistos_c:
                vistos_c.add(alvo)
                alvo = dup_to_master[alvo]
            dup_to_master[did] = alvo

        # Persiste enriquecimento dos registros sobreviventes antes de migrar FKs e deletar duplicados
        for mid in sorted(masters_sujos):
            if mid not in removidos_ids and mid in por_id:
                db.add(por_id[mid])
        db.flush()

        # Trata constraints únicas apenas quando há colisões nessas duas tabelas
        vp_ids = tabela_ids_map.get(("tfd_viagem_pacientes", "paciente_id"), set())
        for did in [d for d in dup_to_master if d in vp_ids]:
            mid = dup_to_master[did]
            db.execute(
                text(
                    "DELETE FROM tfd_viagem_pacientes "
                    "WHERE paciente_id = :did "
                    "AND viagem_id IN (SELECT viagem_id FROM tfd_viagem_pacientes WHERE paciente_id = :mid)"
                ),
                {"did": did, "mid": mid},
            )
            db.execute(
                text("UPDATE tfd_viagem_pacientes SET paciente_id = :mid WHERE paciente_id = :did"),
                {"did": did, "mid": mid},
            )
            referencias_migradas += 1

        fat_ids = tabela_ids_map.get(("tfd_faturamento", "paciente_id"), set())
        for did in [d for d in dup_to_master if d in fat_ids]:
            mid = dup_to_master[did]
            conflitos = db.execute(
                text(
                    "SELECT f_dup.id FROM tfd_faturamento f_dup "
                    "JOIN tfd_faturamento f_mas ON f_mas.paciente_id = :mid "
                    "AND ((f_mas.viagem_id IS NULL AND f_dup.viagem_id IS NULL) OR f_mas.viagem_id = f_dup.viagem_id) "
                    "AND f_mas.codigo_sigtap = f_dup.codigo_sigtap "
                    "WHERE f_dup.paciente_id = :did"
                ),
                {"did": did, "mid": mid},
            ).all()
            if conflitos:
                _deletar_ids_em_lote(db, "tfd_faturamento", "id", [int(r[0]) for r in conflitos])
            res = db.execute(
                text("UPDATE tfd_faturamento SET paciente_id = :mid WHERE paciente_id = :did"),
                {"did": did, "mid": mid},
            )
            referencias_migradas += getattr(res, "rowcount", 0) or 0

        # Migração em lote apenas nas tabelas que realmente apontam para algum `dup_id`
        for did, mid in dup_to_master.items():
            _preparar_colisoes_unicas_paciente(db, mid, did, tabelas)
        for tabela, col in _REFERENCIAS_SIMPLES_PACIENTE:
            ids_tab = tabela_ids_map.get((tabela, col))
            if not ids_tab:
                continue
            pares = [(did, mid) for did, mid in dup_to_master.items() if did in ids_tab]
            if pares:
                referencias_migradas += _executar_lote_updates_fk(db, tabela, col, pares)

    # 5. Remove apenas cadastros PEC inelegíveis (óbito, mudança de município, inativo) sem nenhum vínculo clínico/usuário
    ghost_ids: list[int] = []
    if remover_inelegiveis_sem_vinculo:
        for pid, p in por_id.items():
            if pid in removidos_ids:
                continue
            sit = (getattr(p, "situacao_cadastral", None) or "ativo").strip().lower()
            if sit not in ("obito", "mudanca_municipio", "inativo"):
                continue
            if p.co_seq_cidadao_pec is None:
                continue
            if pid in ids_vinculo:
                continue
            ghost_ids.append(pid)
            removidos_ids.add(pid)
            inelegiveis_removidos += 1

    todos_excluir = sorted(removidos_ids)
    if todos_excluir:
        for pid in todos_excluir:
            obj = por_id.get(pid)
            if obj is not None:
                try:
                    db.expunge(obj)
                except Exception:
                    pass
        if ghost_ids and "tfd_pacientes_historico" in tabelas:
            _deletar_ids_em_lote(db, "tfd_pacientes_historico", "paciente_id", ghost_ids)
        _deletar_ids_em_lote(db, "tfd_pacientes", "id", todos_excluir)

    db.commit()
    total_depois = len(db.exec(select(Paciente.id)).all())
    return {
        "ok": True,
        "total_antes": total_antes,
        "total_depois": total_depois,
        "duplicados_mesclados": duplicados_mesclados,
        "referencias_migradas": referencias_migradas,
        "inelegiveis_removidos": inelegiveis_removidos,
    }


def encontrar_paciente_duplicado(
    db: Session,
    nome: str = "",
    cpf: str = "",
    cns: str = "",
    nascimento: date | None = None,
    nome_mae: str = "",
    exclude_id: int | None = None,
) -> Paciente | None:
    """Localiza cadastro existente equivalente em `tfd_pacientes` antes de criar/editar manualmente."""
    cpf_c = limpar_cpf(cpf)
    cns_c = limpar_cns(cns)
    nome_sp = normalizar_nome_sem_prep(nome)

    candidatos: list[Paciente] = []
    if cpf_c or cns_c or (nome_sp and nascimento):
        candidatos = list(db.exec(select(Paciente)).all())

    for p in candidatos:
        if exclude_id and p.id == exclude_id:
            continue
        p_cpf = limpar_cpf(p.cpf)
        p_cns = limpar_cns(p.cns)
        if cpf_c and p_cpf and cpf_c == p_cpf:
            return p
        if cns_c and p_cns and cns_c == p_cns:
            return p
        if nome_sp and nascimento and p.nascimento == nascimento:
            if nomes_sao_compativeis(nome, p.nome) and comparar_nomes_mae(nome_mae, p.nome_mae):
                if not (cpf_c and p_cpf and cpf_c != p_cpf):
                    return p
        # Mesmo nome completo + mesma mãe com nascimento próximo: caso clássico
        # de um cadastro com CPF e outro só com CNS (duplicidade criada pelo PEC).
        if (
            nome_sp
            and nascimento
            and p.nascimento
            and len(nome_sp.split()) >= 2
            and nomes_mae_iguais_fortes(nome_mae, p.nome_mae)
        ):
            diff_dias = abs((p.nascimento - nascimento).days)
            documentos_complementares = identificadores_complementares(
                cpf_c, cns_c, p_cpf, p_cns
            )
            if diff_dias <= 1 or (documentos_complementares and diff_dias <= 366):
                if not (cpf_c and p_cpf and cpf_c != p_cpf):
                    return p
    return None


def _resolver_acs_linha(
    row_map: dict,
    ine: str,
    micro: str,
    mapa_acs: dict[tuple[str, str], str],
    *,
    mapa_acs_cnes=None,
    unidade_id: int | None = None,
    ine_atual: str = "",
    micro_atual: str = "",
    mapa_acs_unidade_micro: dict[tuple[int, str], str] | None = None,
) -> str:
    """Resolve o ACS responsável combinando cadastro domiciliar x mapa equipe/microárea.

    O ``no_acs_pec`` da query vem do núcleo familiar (cadastro domiciliar), que é
    a fonte oficial do ACS da família. Quando esse núcleo pertence a OUTRA equipe
    (família desatualizada após mudança de território), vale o ACS da microárea
    da equipe vigente. Sem ACS no núcleo, usa o mapa (lotação ou visitas).

    ``ine_atual``/``micro_atual`` são o vínculo já gravado no paciente. O PEC
    pode vir sem INE/microárea (cadastro individual sem vínculo); nesse caso o
    vínculo atual é usado para consultar o mapa da microárea, em vez de cair no
    fallback da unidade. ``mapa_acs_unidade_micro`` cobre o caso em que só a
    unidade é conhecida.

    O CNES valida o ACS do núcleo familiar (que pode estar desatualizado após
    mudança de território). Se ele não pertence à equipe/unidade, vale o ACS da
    microárea, que já vem das visitas da própria equipe. Sem núcleo, microárea
    nem CNES, o ACS atual é preservado (nunca sorteia o primeiro da lista).
    """
    acs = str(row_map.get("no_acs_pec") or "").strip()
    ine_acs = str(row_map.get("nu_ine_acs") or "").strip()
    ine = (ine or "").strip() or (ine_atual or "").strip()
    micro = (micro or "").strip() or (micro_atual or "").strip()

    acs_mapa = ""
    if micro:
        if ine:
            acs_mapa = (
                mapa_acs.get((ine, micro))
                or (mapa_acs.get((ine, micro.zfill(2))) if micro.isdigit() else "")
                or ""
            )
        if not acs_mapa and unidade_id and mapa_acs_unidade_micro:
            acs_mapa = (
                mapa_acs_unidade_micro.get((int(unidade_id), micro))
                or (
                    mapa_acs_unidade_micro.get((int(unidade_id), micro.zfill(2)))
                    if micro.isdigit()
                    else ""
                )
                or ""
            )

    # Núcleo familiar de outra equipe: não vale como ACS do território atual.
    if acs and ine_acs and ine and ine_acs != ine:
        acs = ""

    if mapa_acs_cnes is not None:
        from app.services.acs_cnes_service import resolver_acs_cnes

        acs_cnes = resolver_acs_cnes(
            mapa_acs_cnes,
            ine=ine,
            unidade_id=unidade_id,
            acs_atual=acs,
        )
        if acs_cnes:
            return acs_cnes
        # Núcleo ausente ou inválido: o mapa da microárea (visitas da própria
        # equipe) é a melhor fonte e não depende de o CNES local estar completo.
        if acs_mapa:
            return acs_mapa
        if acs_cnes is None:
            # O CNES não conhece a equipe/unidade: mantém a cadeia do PEC.
            return acs or ""
        # O CNES conhece a equipe, mas nenhum ACS do PEC pertence a ela:
        # preserva o ACS atual em vez de sortear.
        return ""

    if acs_mapa and (not acs or (ine_acs and ine_acs != ine)):
        return acs_mapa
    return acs or acs_mapa or ""


def sincronizar_pacientes_pec(db: Session, origem: str = "manual") -> PecSyncLog:
    """Executa a rotina completa de importação e upsert com desduplicação
    dos cidadãos do e-SUS PEC para `tfd_pacientes`.
    Filtra automaticamente óbitos, mudanças de município/residentes externos e
    cadastros inativos/unificados, e garante zero duplicidades.
    """
    global _SYNC_RUNNING

    # 1. Trava em memória no processo atual
    if not _SYNC_LOCK.acquire(blocking=False):
        log_ativo = db.exec(
            select(PecSyncLog).where(PecSyncLog.status == "EM_EXECUCAO").order_by(PecSyncLog.iniciado_em.desc())
        ).first()
        return log_ativo or PecSyncLog(
            status="EM_EXECUCAO",
            mensagem="Sincronização já está em execução em segundo plano neste processo.",
            origem=origem,
        )

    # 2. Trava distribuída no PostgreSQL (evita conflito entre múltiplos workers Gunicorn)
    is_pg_locked = False
    try:
        res = db.execute(text(f"SELECT pg_try_advisory_lock({ADVISORY_LOCK_SYNC})")).scalar()
        if res is False:
            _SYNC_LOCK.release()
            log_ativo = db.exec(
                select(PecSyncLog).where(PecSyncLog.status == "EM_EXECUCAO").order_by(PecSyncLog.iniciado_em.desc())
            ).first()
            return log_ativo or PecSyncLog(
                status="EM_EXECUCAO",
                mensagem="Sincronização já em execução em outro processo do servidor.",
                origem=origem,
            )
        if res is True:
            is_pg_locked = True
            # Limpa logs de execuções anteriores que ficaram presos em EM_EXECUCAO.
            # Como a trava foi adquirida, não existe outra sincronização ativa.
            try:
                db.execute(
                    text(
                        "UPDATE pec_sync_logs SET status = 'ERRO', finalizado_em = :fim, "
                        "mensagem = 'Execução anterior interrompida antes de finalizar.' "
                        "WHERE status = 'EM_EXECUCAO'"
                    ),
                    {"fim": datetime.utcnow()},
                )
                db.commit()
            except Exception:
                db.rollback()
    except Exception:
        pass

    _SYNC_RUNNING = True
    t0 = time.time()

    log = PecSyncLog(
        iniciado_em=datetime.utcnow(),
        status="EM_EXECUCAO",
        origem=origem,
        mensagem="Iniciando sincronização inteligente com e-SUS PEC...",
    )
    db.add(log)
    log_id: int | None = None
    try:
        cfg = db.exec(select(IntegrationSettings).where(IntegrationSettings.id == 1)).first()
        if cfg:
            cfg.pec_sync_ultimo_status = "EM_EXECUCAO"
            db.add(cfg)
        db.commit()
        db.refresh(log)
        log_id = int(log.id) if log.id else None
    except Exception:
        db.rollback()

    try:
        cfg = db.exec(select(IntegrationSettings).where(IntegrationSettings.id == 1)).first()
        conectado, dsn = garantir_tunel_db(cfg)
        if not conectado or not dsn:
            raise RuntimeError(
                "Não foi possível conectar ao e-SUS PEC. Verifique se o Túnel SSH ou os parâmetros do PostgreSQL estão configurados."
            )

        # Carrega e indexa todas as Unidades de Saúde locais por CNES
        unidades_locais = db.exec(select(UnidadeSaude)).all()
        unidades_map: dict[str, int] = {}
        for u in unidades_locais:
            if u.cnes and u.id:
                unidades_map[u.cnes.strip()] = u.id

        def obter_ou_criar_unidade(cnes: str, nome_unidade: str) -> Optional[int]:
            cnes = (cnes or "").strip()
            if not cnes:
                return None
            if cnes in unidades_map:
                return unidades_map[cnes]
            nome_limpo = (nome_unidade or f"UBS {cnes}").strip()
            nova_u = UnidadeSaude(
                nome=nome_limpo[:150],
                cnes=cnes[:20],
                tipo="UBS",
                ativo=True,
            )
            db.add(nova_u)
            db.flush()
            unidades_map[cnes] = nova_u.id
            return nova_u.id

        # Pré-consolida duplicatas locais existentes antes de indexar em memória
        pre_limp = consolidar_pacientes_duplicados(db, remover_inelegiveis_sem_vinculo=False)
        tabelas = _tabelas_existentes(db)
        ids_vinculo, ids_usuario = _coletar_ids_com_vinculo(db, tabelas)

        pacientes_locais = db.exec(select(Paciente).order_by(Paciente.id.asc())).all()
        pacientes_cache: dict[int, Paciente] = {}
        cpf_map: dict[str, list[int]] = {}
        cns_map: dict[str, list[int]] = {}
        nome_nasc_map: dict[tuple[str, str], list[int]] = {}
        nome_sp_nasc_map: dict[tuple[str, str], list[int]] = {}
        nome_sp_sem_nasc_map: dict[str, list[int]] = {}
        nome_sp_map: dict[str, list[int]] = {}
        pec_id_map: dict[int, int] = {}
        prontuarios_usados: set[str] = {
            (p.codigo_prontuario or "").strip()
            for p in pacientes_locais
            if (p.codigo_prontuario or "").strip()
        }

        def _indexar_paciente(p: Paciente) -> None:
            if not p.id:
                return
            pid = p.id
            pacientes_cache[pid] = p
            cpf_p = limpar_cpf(p.cpf)
            if cpf_p:
                lst = cpf_map.setdefault(cpf_p, [])
                if pid not in lst:
                    lst.append(pid)
            cns_p = limpar_cns(p.cns)
            if cns_p:
                lst = cns_map.setdefault(cns_p, [])
                if pid not in lst:
                    lst.append(pid)
            n_norm = normalizar_nome(p.nome)
            n_sp = normalizar_nome_sem_prep(p.nome)
            dt_s = str(p.nascimento) if p.nascimento else ""
            if n_norm and dt_s:
                lst = nome_nasc_map.setdefault((n_norm, dt_s), [])
                if pid not in lst:
                    lst.append(pid)
            if n_sp and dt_s:
                lst = nome_sp_nasc_map.setdefault((n_sp, dt_s), [])
                if pid not in lst:
                    lst.append(pid)
            if n_sp:
                lst = nome_sp_map.setdefault(n_sp, [])
                if pid not in lst:
                    lst.append(pid)
            if n_sp and not dt_s and not cpf_p and not cns_p:
                lst = nome_sp_sem_nasc_map.setdefault(n_sp, [])
                if pid not in lst:
                    lst.append(pid)
            if p.co_seq_cidadao_pec:
                pec_id_map[int(p.co_seq_cidadao_pec)] = pid

        for p in pacientes_locais:
            _indexar_paciente(p)

        from sqlalchemy import create_engine
        pec_engine = create_engine(dsn, pool_pre_ping=True, connect_args={"connect_timeout": 8})

        sys_cfg = db.exec(select(SystemSettings).where(SystemSettings.id == 1)).first()
        municipio_sede = (getattr(sys_cfg, "cidade", None) or "Guapé").strip() or "Guapé"

        total_lidos = 0
        total_inseridos = 0
        total_atualizados = 0
        total_duplicados_mesclados = pre_limp["duplicados_mesclados"]
        total_baixas_fila = 0
        total_ignorados_pec = 0
        total_removidos_inativos = 0
        total_erros = 0
        pacientes_processados_nesta_execucao: set[int] = set()
        pacientes_ativos_nesta_execucao: set[int] = set()
        pec_ids_lidos: set[int] = set()

        with pec_engine.connect() as pec_conn:
            cols_pec_raw = _inspecionar_colunas_pec(pec_conn)
            cols_pec, tabelas_sem_permissao_pec = _filtrar_tabelas_acessiveis_pec(pec_conn, cols_pec_raw)
            query_pec = text(_construir_query_pec(cols_pec))
            mapa_acs_lotacao = _carregar_mapa_acs_lotacao_pec(pec_conn, cols_pec)
            from app.services.acs_cnes_service import carregar_mapa_acs_cnes

            mapa_acs_cnes = carregar_mapa_acs_cnes(db)

            # ACS por (unidade, microárea): o PEC pode vir sem INE, mas com a
            # unidade preenchida. Aproveita o mapa por INE para resolver a
            # microárea nesses casos.
            mapa_acs_unidade_micro: dict[tuple[int, str], str] = {}
            if mapa_acs_lotacao:
                try:
                    ine2unit = {
                        str(ine_eq or "").strip(): int(uid_eq)
                        for ine_eq, uid_eq in db.execute(
                            text("SELECT ine, unidade_saude_id FROM equipes_saude WHERE ativo")
                        ).all()
                        if ine_eq and uid_eq
                    }
                    for (ine_mapa, ma_mapa), nome_mapa in mapa_acs_lotacao.items():
                        uid_mapa = ine2unit.get(ine_mapa)
                        if uid_mapa and nome_mapa:
                            mapa_acs_unidade_micro.setdefault((uid_mapa, ma_mapa), nome_mapa)
                except Exception:
                    logger.warning(
                        "PEC Sync: não foi possível montar o mapa de ACS por unidade/microárea",
                        exc_info=True,
                    )
            result = pec_conn.execute(query_pec)
            batch_count = 0

            for row_map in result.mappings():
                total_lidos += 1
                try:
                    with db.begin_nested():
                        pec_id = int(row_map["co_seq_cidadao"])
                        pec_ids_lidos.add(pec_id)
                        nome_raw = row_map.get("no_cidadao")
                        if not nome_raw or not str(nome_raw).strip():
                            total_ignorados_pec += 1
                            continue

                        nome = str(nome_raw).strip()[:150]
                        nome_norm = normalizar_nome(nome)
                        nome_sp = normalizar_nome_sem_prep(nome)
                        cpf = limpar_cpf(row_map.get("nu_cpf"))
                        cns = limpar_cns(row_map.get("nu_cns"))
                        dt_nasc = _parse_data_opcional(row_map.get("dt_nascimento"))
                        dt_nasc_str = str(dt_nasc) if dt_nasc else ""
                        nome_mae_raw = row_map.get("no_mae")
                        nome_pai_raw = row_map.get("no_pai")

                        situacao_pec, detalhe_pec, dt_obito_pec = classificar_situacao_pec(row_map, municipio_sede)

                        # Busca multi-nível retornando TODOS candidatos compatíveis para eliminar duplicidades
                        candidatos_ids: list[int] = []
                        for cid in cpf_map.get(cpf, []) if cpf else []:
                            cand = pacientes_cache.get(cid)
                            if cand and (
                                not cand.nascimento
                                or not dt_nasc
                                or cand.nascimento == dt_nasc
                                or abs((cand.nascimento - dt_nasc).days) <= 2
                                or _nomes_similares_mesmo_documento(cand.nome, nome)
                            ):
                                if cid not in candidatos_ids:
                                    candidatos_ids.append(cid)

                        for cid in cns_map.get(cns, []) if cns else []:
                            cand = pacientes_cache.get(cid)
                            if not cand:
                                continue
                            cpf_c = limpar_cpf(cand.cpf)
                            nomes_doc_ok = _nomes_similares_mesmo_documento(cand.nome, nome)
                            mesmo_nome_e_mae = nomes_doc_ok and comparar_nomes_mae(cand.nome_mae, nome_mae_raw)
                            if cpf and cpf_c and cpf != cpf_c:
                                if not (dt_nasc and cand.nascimento and abs((cand.nascimento - dt_nasc).days) <= 2 and mesmo_nome_e_mae):
                                    continue
                            elif dt_nasc and cand.nascimento and dt_nasc != cand.nascimento:
                                # Mesmo CNS sem conflito de CPF: aceita qualquer diferença de nascimento se o nome for compatível/similar
                                if not nomes_doc_ok and abs((cand.nascimento - dt_nasc).days) > 2:
                                    continue
                            if cid not in candidatos_ids:
                                candidatos_ids.append(cid)

                        if nome_norm and dt_nasc_str:
                            nome_completo_3_ou_mais = len(nome_sp.split()) >= 3
                            for cid in (nome_nasc_map.get((nome_norm, dt_nasc_str), []) + nome_sp_nasc_map.get((nome_sp, dt_nasc_str), [])):
                                if cid in candidatos_ids:
                                    continue
                                cand = pacientes_cache.get(cid)
                                if not cand:
                                    continue
                                cpf_c = limpar_cpf(cand.cpf)
                                if cpf and cpf_c and cpf != cpf_c:
                                    continue
                                if not comparar_nomes_mae(cand.nome_mae, nome_mae_raw):
                                    # Se nome completo (3+ termos) e nascimento são idênticos e não há conflito de CPF, ainda consolida
                                    if not (nome_completo_3_ou_mais and not (cpf and cpf_c)):
                                        continue
                                candidatos_ids.append(cid)

                        # Mesmo nome completo + mesma mãe com nascimento a 1 dia:
                        # recupera o cadastro local CPF/CNS quando o PEC traz um
                        # cidadão duplicado só com CNS e a data deslocada.
                        if nome_sp and dt_nasc and len(nome_sp.split()) >= 2:
                            for cid in nome_sp_map.get(nome_sp, []):
                                if cid in candidatos_ids:
                                    continue
                                cand = pacientes_cache.get(cid)
                                if not cand or not cand.nascimento:
                                    continue
                                diff_dias = abs((cand.nascimento - dt_nasc).days)
                                if diff_dias > 1 and not (
                                    diff_dias <= 366
                                    and identificadores_complementares(
                                        cpf, cns, cand.cpf, cand.cns
                                    )
                                ):
                                    continue
                                if not nomes_mae_iguais_fortes(cand.nome_mae, nome_mae_raw):
                                    continue
                                if not sexos_compativeis(cand.sexo, row_map.get("no_sexo")):
                                    continue
                                cpf_c = limpar_cpf(cand.cpf)
                                if cpf and cpf_c and cpf != cpf_c:
                                    continue
                                candidatos_ids.append(cid)

                        # Legado sem nascimento e sem CPF/CNS com nome idêntico e mãe compatível
                        if nome_sp and len(nome_sp.split()) >= 2:
                            for cid in nome_sp_sem_nasc_map.get(nome_sp, []):
                                if cid in candidatos_ids:
                                    continue
                                cand = pacientes_cache.get(cid)
                                if cand and comparar_nomes_mae(cand.nome_mae, nome_mae_raw):
                                    candidatos_ids.append(cid)

                        if pec_id in pec_id_map:
                            cid_p = pec_id_map[pec_id]
                            cand = pacientes_cache.get(cid_p)
                            if cand and cid_p not in candidatos_ids:
                                cpf_c = limpar_cpf(cand.cpf)
                                if not (cpf and cpf_c and cpf != cpf_c):
                                    candidatos_ids.append(cid_p)

                        # Se mais de 1 registro local corresponde ao mesmo cidadão, mescla imediatamente no master
                        paciente_id: Optional[int] = None
                        if len(candidatos_ids) > 1:
                            cands_objs = [pacientes_cache[cid] for cid in candidatos_ids if cid in pacientes_cache]
                            cands_objs.sort(key=lambda cp: _score_paciente_master(cp, ids_vinculo, ids_usuario), reverse=True)
                            master_p = cands_objs[0]
                            for dup_p in cands_objs[1:]:
                                if master_p.id and dup_p.id and master_p.id != dup_p.id and _registros_compatíveis_para_mescla(master_p, dup_p):
                                    _mesclar_pacientes(db, master_p, dup_p, tabelas, ids_vinculo, ids_usuario)
                                    pacientes_cache.pop(dup_p.id, None)
                                    total_duplicados_mesclados += 1
                            paciente_id = master_p.id
                        elif len(candidatos_ids) == 1:
                            paciente_id = candidatos_ids[0]

                        # Se o cidadão NÃO está no banco local e é óbito / mudança / inativo / inválido: NÃO IMPORTAR!
                        if not paciente_id:
                            if situacao_pec in ("obito", "mudanca_municipio", "mudanca_territorio", "inativo") or not _eh_cadastro_valido_pec(
                                row_map, cpf, cns, dt_nasc
                            ):
                                total_ignorados_pec += 1
                                continue

                            tel = (
                                row_map.get("nu_telefone_celular")
                                or row_map.get("nu_telefone_contato")
                                or row_map.get("nu_telefone_residencial")
                                or ""
                            )
                            tel_limpo = str(tel).strip()[:50]
                            cnes_raw = str(row_map.get("nu_cnes") or "").strip()
                            unidade_nome_raw = str(row_map.get("no_unidade_saude") or "").strip()
                            uid = obter_ou_criar_unidade(cnes_raw, unidade_nome_raw) if cnes_raw else None
                            ine_raw = str(row_map.get("nu_ine") or "").strip()[:20]
                            micro_raw = str(row_map.get("nu_micro_area") or "").strip()[:20]
                            acs_raw = _resolver_acs_linha(
                                row_map,
                                ine_raw,
                                micro_raw,
                                mapa_acs_lotacao,
                                mapa_acs_cnes=mapa_acs_cnes,
                                unidade_id=uid,
                                mapa_acs_unidade_micro=mapa_acs_unidade_micro,
                            )
                            agora = datetime.utcnow()

                            novo_p = Paciente(
                                nome=nome,
                                nome_social=str(row_map.get("no_social") or "").strip()[:150],
                                cpf=cpf,
                                cns=cns,
                                nascimento=dt_nasc,
                                sexo=str(row_map.get("no_sexo") or "").strip()[:20],
                                nome_mae=str(nome_mae_raw or "").strip()[:150] if limpar_nome_mae(nome_mae_raw) else "",
                                nome_pai=str(nome_pai_raw or "").strip()[:150] if limpar_nome_mae(nome_pai_raw) else "",
                                telefone=tel_limpo,
                                endereco=str(row_map.get("ds_logradouro") or "").strip()[:255],
                                endereco_numero=str(row_map.get("nu_numero") or "").strip()[:20],
                                complemento=str(row_map.get("ds_complemento") or "").strip()[:100],
                                bairro=str(row_map.get("no_bairro") or "").strip()[:100],
                                municipio=str(row_map.get("no_municipio") or municipio_sede).strip()[:100],
                                cep=str(row_map.get("ds_cep") or "").strip()[:10],
                                ponto_referencia=str(row_map.get("ds_ponto_referencia") or "").strip()[:150],
                                unidade_saude_id=uid,
                                unidade_cnes=cnes_raw[:20],
                                unidade_nome=unidade_nome_raw[:150],
                                equipe_ine=ine_raw,
                                equipe_esf=str(row_map.get("no_equipe") or "").strip()[:80],
                                microarea=micro_raw,
                                acs_nome=acs_raw[:150],
                                co_seq_cidadao_pec=pec_id,
                                situacao_cadastral="ativo",
                                sincronizado_em=agora,
                                created_at=agora,
                                updated_at=agora,
                            )
                            db.add(novo_p)
                            db.flush()
                            if novo_p.id and not novo_p.codigo_prontuario:
                                novo_p.codigo_prontuario = gerar_prontuario_aleatorio(db, usados=prontuarios_usados)
                                db.add(novo_p)

                            _indexar_paciente(novo_p)
                            if novo_p.id:
                                pacientes_processados_nesta_execucao.add(novo_p.id)
                                pacientes_ativos_nesta_execucao.add(novo_p.id)
                            total_inseridos += 1
                        else:
                            p = pacientes_cache.get(paciente_id)
                            if not p:
                                continue

                            # Se uma ficha ativa desse mesmo cidadão já foi processada neste ciclo (outro co_seq_cidadao),
                            # não sobrescreve com ficha secundária antiga inativa ou de endereço anterior (óbito sempre prevalece).
                            if (
                                situacao_pec in ("inativo", "mudanca_municipio", "mudanca_territorio")
                                and p.id in pacientes_ativos_nesta_execucao
                                and p.co_seq_cidadao_pec
                                and int(p.co_seq_cidadao_pec) != pec_id
                            ):
                                # Ficha secundária/inativa do mesmo cidadão: não sobrescreve
                                # os dados do cadastro ativo, mas aproveita identificadores
                                # que só ela possui (CNS/CPF), para não perder o vínculo.
                                if not limpar_cpf(p.cpf) and cpf:
                                    p.cpf = cpf
                                if not limpar_cns(p.cns) and cns:
                                    p.cns = cns
                                if not limpar_nome_mae(p.nome_mae) and limpar_nome_mae(nome_mae_raw):
                                    p.nome_mae = str(nome_mae_raw).strip()[:150]
                                if not p.nascimento and dt_nasc:
                                    p.nascimento = dt_nasc
                                db.add(p)
                                _indexar_paciente(p)
                                total_duplicados_mesclados += 1
                                pec_id_map[pec_id] = p.id
                                continue

                            if p.id in pacientes_processados_nesta_execucao or (
                                p.co_seq_cidadao_pec and int(p.co_seq_cidadao_pec) != pec_id
                            ):
                                total_duplicados_mesclados += 1
                            else:
                                total_atualizados += 1

                            agora = datetime.utcnow()
                            tel = (
                                row_map.get("nu_telefone_celular")
                                or row_map.get("nu_telefone_contato")
                                or row_map.get("nu_telefone_residencial")
                                or ""
                            )
                            tel_limpo = str(tel).strip()[:50]
                            cnes_raw = str(row_map.get("nu_cnes") or "").strip()
                            unidade_nome_raw = str(row_map.get("no_unidade_saude") or "").strip()
                            uid = obter_ou_criar_unidade(cnes_raw, unidade_nome_raw) if cnes_raw else None

                            if not limpar_cpf(p.cpf) and cpf:
                                p.cpf = cpf
                            if not limpar_cns(p.cns) and cns:
                                p.cns = cns
                            if not p.nome_social and row_map.get("no_social"):
                                p.nome_social = str(row_map.get("no_social")).strip()[:150]
                            if not limpar_nome_mae(p.nome_mae) and limpar_nome_mae(nome_mae_raw):
                                p.nome_mae = str(nome_mae_raw).strip()[:150]
                            if not limpar_nome_mae(getattr(p, "nome_pai", "")) and limpar_nome_mae(nome_pai_raw):
                                p.nome_pai = str(nome_pai_raw).strip()[:150]
                            if not p.sexo and row_map.get("no_sexo"):
                                p.sexo = str(row_map.get("no_sexo")).strip()[:20]
                            if not p.nascimento and dt_nasc:
                                p.nascimento = dt_nasc
                            if not p.telefone and tel_limpo:
                                p.telefone = tel_limpo

                            logr_p = str(row_map.get("ds_logradouro") or "").strip()
                            num_p = str(row_map.get("nu_numero") or "").strip()
                            comp_p = str(row_map.get("ds_complemento") or "").strip()
                            bairro_p = str(row_map.get("no_bairro") or "").strip()
                            cep_p = str(row_map.get("ds_cep") or "").strip()
                            muni_p = str(row_map.get("no_municipio") or "").strip()
                            pt_ref_p = str(row_map.get("ds_ponto_referencia") or "").strip()

                            score_novo = calcular_completude_endereco(logr_p, num_p, comp_p, bairro_p, cep_p)
                            score_atual = calcular_completude_endereco(
                                p.endereco or "", p.endereco_numero or "", p.complemento or "", p.bairro or "", p.cep or ""
                            )
                            if score_novo >= score_atual and (logr_p or bairro_p):
                                if logr_p:
                                    p.endereco = logr_p[:255]
                                if num_p:
                                    p.endereco_numero = num_p[:20]
                                if comp_p:
                                    p.complemento = comp_p[:100]
                                if bairro_p:
                                    p.bairro = bairro_p[:100]
                                if cep_p:
                                    p.cep = cep_p[:10]
                                if muni_p:
                                    p.municipio = muni_p[:100]
                                if pt_ref_p:
                                    p.ponto_referencia = pt_ref_p[:150]
                            else:
                                if not p.endereco and logr_p:
                                    p.endereco = logr_p[:255]
                                if not p.endereco_numero and num_p:
                                    p.endereco_numero = num_p[:20]
                                if not p.complemento and comp_p:
                                    p.complemento = comp_p[:100]
                                if not p.bairro and bairro_p:
                                    p.bairro = bairro_p[:100]
                                if not p.cep and cep_p:
                                    p.cep = cep_p[:10]
                                if not p.municipio and muni_p:
                                    p.municipio = muni_p[:100]
                                if not p.ponto_referencia and pt_ref_p:
                                    p.ponto_referencia = pt_ref_p[:150]

                            if cnes_raw:
                                p.unidade_cnes = cnes_raw[:20]
                                p.unidade_nome = unidade_nome_raw[:150]
                                if uid:
                                    p.unidade_saude_id = uid
                            ine_upd = str(row_map.get("nu_ine") or "").strip()[:20]
                            micro_upd = str(row_map.get("nu_micro_area") or "").strip()[:20]
                            if ine_upd:
                                p.equipe_ine = ine_upd
                                p.equipe_esf = str(row_map.get("no_equipe") or "").strip()[:80]
                            if micro_upd:
                                p.microarea = micro_upd
                            acs_upd = _resolver_acs_linha(
                                row_map,
                                ine_upd,
                                micro_upd,
                                mapa_acs_lotacao,
                                mapa_acs_cnes=mapa_acs_cnes,
                                unidade_id=uid or p.unidade_saude_id,
                                ine_atual=p.equipe_ine or "",
                                micro_atual=p.microarea or "",
                                mapa_acs_unidade_micro=mapa_acs_unidade_micro,
                            )
                            if acs_upd:
                                p.acs_nome = acs_upd[:150]

                            if situacao_pec == "ativo":
                                p.co_seq_cidadao_pec = pec_id
                                p.situacao_cadastral = "ativo"
                                p.motivo_situacao = ""
                                p.data_obito = None
                                if p.id:
                                    pacientes_ativos_nesta_execucao.add(p.id)

                            if not (p.codigo_prontuario or "").strip():
                                p.codigo_prontuario = gerar_prontuario_aleatorio(db, usados=prontuarios_usados)
                            p.sincronizado_em = agora
                            p.updated_at = agora
                            db.add(p)
                            db.flush()

                            if situacao_pec in ("obito", "mudanca_municipio"):
                                if p.id and p.id in ids_vinculo:
                                    total_baixas_fila += aplicar_baixa_automatica_paciente(
                                        db,
                                        p,
                                        situacao_pec,
                                        detalhe_pec,
                                        data_obito=dt_obito_pec,
                                        origem="e-SUS PEC",
                                        agora=agora,
                                    )
                                else:
                                    p.situacao_cadastral = situacao_pec
                                    p.motivo_situacao = (detalhe_pec or situacao_pec)[:255]
                                    p.situacao_atualizada_em = agora
                                    if dt_obito_pec is not None:
                                        p.data_obito = dt_obito_pec
                                    db.add(p)
                            elif situacao_pec == "mudanca_territorio":
                                # Saída de território da equipe != mudança de município
                                # (tipo 2 do PEC): NÃO baixa pedidos; só sinaliza para
                                # a equipe revisar o vínculo (paciente segue visível).
                                p.situacao_cadastral = "mudanca_territorio"
                                p.motivo_situacao = (detalhe_pec or situacao_pec)[:255]
                                p.situacao_atualizada_em = agora
                                db.add(p)
                            elif situacao_pec == "inativo" and (getattr(p, "situacao_cadastral", "ativo") == "ativo"):
                                p.situacao_cadastral = "inativo"
                                p.motivo_situacao = detalhe_pec[:255]
                                p.situacao_atualizada_em = agora
                                db.add(p)

                            _indexar_paciente(p)
                            if p.id:
                                pacientes_processados_nesta_execucao.add(p.id)
                            pec_id_map[pec_id] = p.id

                        batch_count += 1
                        if batch_count >= 500:
                            db.commit()
                            batch_count = 0

                except Exception as row_exc:
                    logger.debug(f"Erro ao processar registro PEC: {row_exc}")
                    total_erros += 1

            db.commit()

        # Revalida o ACS de pacientes já existentes com o vínculo profissional x
        # equipe/unidade do CNES. Corrige casos em que o PEC ainda aponta um ACS
        # de outra equipe (ex.: paciente do PSF Cidade Nova com ACS de outro PSF).
        total_acs_reconciliados = 0
        try:
            from app.services.acs_cnes_service import reconciliar_acs_pacientes_cnes

            total_acs_reconciliados = reconciliar_acs_pacientes_cnes(db)
            if total_acs_reconciliados:
                db.commit()
        except Exception as exc_acs:
            logger.warning("Aviso ao reconciliar ACS pelo CNES: %s", exc_acs)
            try:
                db.rollback()
            except Exception:
                pass

        # Em sincronizações completas reais (>=100 lidos), marca como inativos os registros PEC órfãos que não existem mais no PEC
        if total_lidos >= 100 and pec_ids_lidos:
            for orphan in db.exec(select(Paciente).where(Paciente.co_seq_cidadao_pec.isnot(None))).all():
                if orphan.co_seq_cidadao_pec and int(orphan.co_seq_cidadao_pec) not in pec_ids_lidos:
                    if (getattr(orphan, "situacao_cadastral", "ativo") or "ativo") == "ativo":
                        orphan.situacao_cadastral = "inativo"
                        orphan.motivo_situacao = "Cadastro não localizado / removido no e-SUS PEC."
                        db.add(orphan)
            db.commit()

        # Passagem final garante unificação de eventuais duplicatas e expurgo seguro de fantasmas PEC inelegíveis sem vínculo
        pos_limp = consolidar_pacientes_duplicados(db, remover_inelegiveis_sem_vinculo=True)
        total_duplicados_mesclados += pos_limp["duplicados_mesclados"]
        total_removidos_inativos = pos_limp["inelegiveis_removidos"]
        total_ativos_base = len(
            db.exec(
                select(Paciente.id).where(Paciente.situacao_cadastral.in_(["ativo", "mudanca_territorio"]))
            ).all()
        )

        duracao = round(time.time() - t0, 2)
        log.finalizado_em = datetime.utcnow()
        log.status = "SUCESSO"
        log.total_lidos = total_lidos
        log.total_inseridos = total_inseridos
        log.total_atualizados = total_atualizados
        log.total_duplicados_mesclados = total_duplicados_mesclados
        log.total_baixas_fila = total_baixas_fila
        log.total_ignorados_pec = total_ignorados_pec
        log.total_removidos_inativos = total_removidos_inativos
        log.total_erros = total_erros
        log.duracao_segundos = duracao
        acs_diag = {
            t: sorted(c for c in cols_pec.get(t, set()) if any(k in c for k in ("prof", "acs", "cbo", "micro", "cns", "cidadao")))[:15]
            for t in (
                "tb_cidadao_nucleo_familiar",
                "tb_ods_cidadaos_vinculados",
                "tb_acomp_cidadaos_vinculados",
                "tb_cds_cad_individual",
                "tb_cds_prof",
                "tb_prof",
                "tb_profissional",
                "tb_dim_profissional",
                "tb_fat_cidadao_territorio",
                "tb_fat_cad_individual",
                "tb_fat_visita_domiciliar",
                "tb_lotacao",
            )
            if cols_pec.get(t)
        }
        log.detalhes = _json.dumps(
            {
                "acs_lotacao_mapa": len(mapa_acs_lotacao),
                "acs_reconciliados_cnes": total_acs_reconciliados,
                "tabelas_sem_permissao": tabelas_sem_permissao_pec,
                "acs_colunas_pec": acs_diag,
            },
            ensure_ascii=False,
        )[:2000]
        aviso_perm = (
            f" Aviso: sem permissão SELECT em {', '.join(tabelas_sem_permissao_pec)}."
            if tabelas_sem_permissao_pec
            else ""
        )
        log.mensagem = (
            f"Sincronização concluída em {duracao}s: {total_lidos} cidadãos lidos do e-SUS PEC, "
            f"{total_inseridos} novos cadastros, {total_atualizados} atualizados, "
            f"{total_ignorados_pec} ignorados (óbitos/mudanças/inativos), "
            f"{total_duplicados_mesclados} duplicados unificados, "
            f"{total_removidos_inativos} fantasmas inativos limpos, "
            f"{total_acs_reconciliados} ACS revalidados pelo CNES e "
            f"{total_baixas_fila} baixa(s) na fila. Ativos no município: {total_ativos_base}.{aviso_perm}"
        )

        cfg = db.exec(select(IntegrationSettings).where(IntegrationSettings.id == 1)).first()
        if cfg:
            cfg.pec_sync_ultima_execucao = datetime.utcnow()
            cfg.pec_sync_ultimo_status = "SUCESSO"
            cfg.pec_sync_total_pacientes = total_ativos_base
            db.add(cfg)

        db.add(log)
        db.commit()
        db.refresh(log)
        return log

    except Exception as e:
        logger.error(f"Erro na sincronização e-SUS PEC: {e}", exc_info=True)
        duracao = round(time.time() - t0, 2)
        try:
            db.rollback()
        except Exception:
            pass

        agora = datetime.utcnow()
        try:
            if log_id:
                db.execute(
                    text(
                        "UPDATE pec_sync_logs SET finalizado_em = :fim, status = 'ERRO', "
                        "duracao_segundos = :dur, mensagem = :msg, detalhes = :det "
                        "WHERE id = :id"
                    ),
                    {
                        "fim": agora,
                        "dur": duracao,
                        "msg": "Falha na sincronização: ocorreu um erro interno.",
                        "det": str(e)[:2000],
                        "id": log_id,
                    },
                )
            db.execute(
                text(
                    "UPDATE integration_settings SET pec_sync_ultima_execucao = :fim, "
                    "pec_sync_ultimo_status = 'ERRO' WHERE id = 1"
                ),
                {"fim": agora},
            )
            db.commit()
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass

        if log_id:
            try:
                fresco = db.get(PecSyncLog, log_id)
                if fresco:
                    return fresco
            except Exception:
                try:
                    db.rollback()
                except Exception:
                    pass
        return log

    finally:
        if is_pg_locked:
            try:
                db.rollback()
            except Exception:
                pass
            try:
                db.execute(text(f"SELECT pg_advisory_unlock({ADVISORY_LOCK_SYNC})"))
                db.commit()
            except Exception:
                pass
        _SYNC_RUNNING = False
        _SYNC_LOCK.release()


def atualizar_enderecos_pacientes_pec(db: Session) -> dict:
    """Sincroniza e atualiza os endereços dos pacientes locais ativos
    a partir das fichas territoriais e domiciliares do e-SUS PEC.
    """
    cfg = db.exec(select(IntegrationSettings).where(IntegrationSettings.id == 1)).first()
    conectado, dsn = garantir_tunel_db(cfg)
    if not conectado or not dsn:
        return {"ok": False, "mensagem": "Não conectado ao e-SUS PEC."}

    from sqlalchemy import create_engine
    pec_engine = create_engine(dsn, pool_pre_ping=True, connect_args={"connect_timeout": 8})
    try:
        with pec_engine.connect() as pec_conn:
            cols_pec = _inspecionar_colunas_pec(pec_conn)
            query = text(_construir_query_enderecos_pec(cols_pec))
            pec_rows = pec_conn.execute(query).mappings().all()
    finally:
        pec_engine.dispose()

    pec_by_co_seq: dict[int, dict] = {}
    pec_by_cpf: dict[str, dict] = {}
    pec_by_cns: dict[str, dict] = {}
    pec_by_nn: dict[tuple[str, str], dict] = {}

    for r in pec_rows:
        cid = int(r["co_seq_cidadao"])
        pec_by_co_seq[cid] = r
        cpf = limpar_cpf(r["nu_cpf"])
        if cpf:
            pec_by_cpf[cpf] = r
        cns = limpar_cns(r["nu_cns"])
        if cns:
            pec_by_cns[cns] = r
        nome_n = normalizar_nome(r["no_cidadao"])
        dt_s = str(r["dt_nascimento"]) if r["dt_nascimento"] else ""
        if nome_n and dt_s:
            pec_by_nn[(nome_n, dt_s)] = r

    pacientes = db.exec(select(Paciente)).all()
    total_analisados = len(pacientes)
    total_atualizados = 0
    agora = datetime.utcnow()

    for p in pacientes:
        m: Optional[dict] = None
        if p.co_seq_cidadao_pec and p.co_seq_cidadao_pec in pec_by_co_seq:
            m = pec_by_co_seq[p.co_seq_cidadao_pec]
        if not m and p.cpf:
            cpf_p = limpar_cpf(p.cpf)
            if cpf_p and cpf_p in pec_by_cpf:
                m = pec_by_cpf[cpf_p]
        if not m and p.cns:
            cns_p = limpar_cns(p.cns)
            if cns_p and cns_p in pec_by_cns:
                m = pec_by_cns[cns_p]
        if not m and p.nome and p.nascimento:
            chave = (normalizar_nome(p.nome), str(p.nascimento))
            if chave in pec_by_nn:
                m = pec_by_nn[chave]

        if m:
            alterou = False
            logr = (m["logradouro"] or "").strip()
            num = (m["numero"] or "").strip()
            compl = (m["complemento"] or "").strip()
            bairro = (m["bairro"] or "").strip()
            cep = (m["cep"] or "").strip()
            muni = (m["municipio"] or "Guapé").strip()
            ponto = (m["ponto_ref"] or "").strip()
            micro = (m["microarea"] or "").strip()

            if logr and p.endereco != logr[:255]:
                p.endereco = logr[:255]
                alterou = True
            if num and p.endereco_numero != num[:20]:
                p.endereco_numero = num[:20]
                alterou = True
            if compl and p.complemento != compl[:100]:
                p.complemento = compl[:100]
                alterou = True
            if bairro and p.bairro != bairro[:100]:
                p.bairro = bairro[:100]
                alterou = True
            if cep and p.cep != cep[:10]:
                p.cep = cep[:10]
                alterou = True
            if muni and (not p.municipio or p.municipio != muni[:100]):
                p.municipio = muni[:100]
                alterou = True
            if ponto and not p.ponto_referencia:
                p.ponto_referencia = ponto[:150]
                alterou = True
            if micro and not p.microarea:
                p.microarea = micro[:20]
                alterou = True
            if not p.co_seq_cidadao_pec and m["co_seq_cidadao"]:
                p.co_seq_cidadao_pec = int(m["co_seq_cidadao"])
                alterou = True

            if alterou:
                p.updated_at = agora
                db.add(p)
                total_atualizados += 1

    db.commit()
    return {
        "ok": True,
        "total_analisados": total_analisados,
        "total_atualizados": total_atualizados,
        "mensagem": f"{total_atualizados} cadastros de pacientes atualizados com seus endereços do e-SUS PEC!",
    }


def obter_preview_reset_pacientes_pec(db: Session) -> dict:
    """Retorna prévia do impacto para limpeza da base de pacientes e ressincronização com o PEC."""
    tabs = _tabelas_existentes(db)
    total_pacientes = 0
    if "tfd_pacientes" in tabs:
        total_pacientes = int(db.execute(text("SELECT COUNT(*) FROM tfd_pacientes")).scalar() or 0)

    pids_com_vinculo: set[int] = set()
    tabelas_vinculadas: dict[str, int] = {}
    usuarios_vinculados = 0

    referencias_operacionais = (
        ("tfd_exames_fila", "paciente_id"),
        ("tfd_viagem_pacientes", "paciente_id"),
        ("tfd_viagem_pacientes", "acompanhante_id"),
        ("tfd_viagem_fila", "paciente_id"),
        ("tfd_viagem_fila", "acompanhante_id"),
        ("tfd_faturamento", "paciente_id"),
        ("lab_fila_psf", "paciente_id"),
        ("lab_solic_mestre", "paciente_id"),
        ("lab_lote_itens", "paciente_id"),
        ("lab_resultado_arquivos", "paciente_id"),
        ("lab_solicitacoes", "paciente_id"),
        ("oxigenio_emprestimos", "paciente_id"),
        ("oxigenio_trocas_historico", "paciente_id"),
        ("oxigenio_cilindros_vazios", "paciente_id"),
        ("apac_solicitacoes", "paciente_id"),
    )
    for t, col in referencias_operacionais:
        if t in tabs:
            try:
                rows = db.execute(text(f"SELECT DISTINCT {col} FROM {t} WHERE {col} IS NOT NULL")).all()
                ids_t = {int(r[0]) for r in rows if r[0] is not None}
                if ids_t:
                    pids_com_vinculo.update(ids_t)
                    qtd_tab = int(db.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar() or 0)
                    if qtd_tab > 0:
                        tabelas_vinculadas[t] = qtd_tab
            except Exception:
                pass

    if "usuarios" in tabs:
        try:
            rows_u = db.execute(text("SELECT DISTINCT paciente_id FROM usuarios WHERE paciente_id IS NOT NULL")).all()
            ids_u = {int(r[0]) for r in rows_u if r[0] is not None}
            usuarios_vinculados = len(ids_u)
            pids_com_vinculo.update(ids_u)
        except Exception:
            pass

    pacientes_com_vinculo = len(pids_com_vinculo)
    pacientes_sem_vinculo = max(0, total_pacientes - pacientes_com_vinculo)

    return {
        "total_pacientes": total_pacientes,
        "pacientes_sem_vinculo": pacientes_sem_vinculo,
        "pacientes_com_vinculo": pacientes_com_vinculo,
        "usuarios_vinculados": usuarios_vinculados,
        "tabelas_vinculadas": tabelas_vinculadas,
        "em_execucao": is_sync_running(),
    }


def resetar_e_ressincronizar_pacientes_pec(
    db: Session,
    *,
    limpar_vinculos_operacionais: bool = False,
    disparar_sync: bool = True,
    admin=None,
    senha: str = "",
    confirmacao_explicita: bool = False,
    client_ip: str = "",
    user_agent: str = "",
) -> dict:
    """Limpa a base de pacientes (modo seguro sem vínculos ou reset total 100%) e dispara ressincronização com o PEC."""
    from fastapi import HTTPException, status
    from app.core.security import verify_password
    from app.services.gerenciamento_dados import (
        LOCK_DATA_CLEANUP,
        acquire_advisory_lock,
        invalidar_cache_diagnostico,
        registrar_auditoria,
    )

    if not confirmacao_explicita:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A confirmação explícita é obrigatória para limpar os pacientes do banco.",
        )
    if not senha or not senha.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A senha do administrador é obrigatória.",
        )
    if admin is None or not verify_password(senha.strip(), admin.password_hash):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Senha de administrador incorreta. Operação abortada.",
        )
    if is_sync_running():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Já existe uma sincronização com o e-SUS PEC em andamento. Aguarde a conclusão.",
        )

    acquire_advisory_lock(db, LOCK_DATA_CLEANUP)
    tabs = _tabelas_existentes(db)
    detalhes: dict[str, int] = {}
    pacientes_removidos = 0
    pacientes_preservados = 0

    try:
        if limpar_vinculos_operacionais:
            # Ordem estrita de integridade referencial (filhos -> pais)
            ordem_reset_total = (
                "lab_inconsistencias_justificativas",
                "lab_conferencias_automaticas",
                "lab_resultado_arquivos",
                "lab_pedidos_ajuste",
                "lab_lote_itens",
                "lab_lote_artefatos",
                "lab_solic_itens",
                "lab_solic_mestre",
                "lab_fila_psf",
                "lab_lotes_liberacao",
                "lab_solicitacoes",
                "tfd_faturamento",
                "tfd_viagem_pacientes",
                "tfd_viagem_fila",
                "tfd_exames_fila",
                "tfd_viagens",
                "oxigenio_trocas_historico",
                "oxigenio_emprestimo_itens",
                "oxigenio_cilindros_vazios",
                "oxigenio_emprestimos",
                "apac_anexos",
                "apac_procedimentos_secundarios",
                "apac_solicitacoes",
                "apac_lotes",
                "tfd_pacientes_historico",
            )
            for tab in ordem_reset_total:
                if tab in tabs:
                    qtd_t = int(db.execute(text(f"SELECT COUNT(*) FROM {tab}")).scalar() or 0)
                    if qtd_t > 0:
                        db.execute(text(f"DELETE FROM {tab}"))
                        detalhes[tab] = qtd_t
            if "lab_vagas" in tabs:
                db.execute(text("UPDATE lab_vagas SET vagas_ocupadas = 0 WHERE vagas_ocupadas != 0"))
            if "lab_orcamentos_mensais" in tabs:
                db.execute(text("UPDATE lab_orcamentos_mensais SET valor_consumido = 0 WHERE valor_consumido != 0"))
            if "oxigenio_equipamentos" in tabs:
                try:
                    db.execute(text("UPDATE oxigenio_equipamentos SET status = 'DISPONIVEL' WHERE UPPER(status) IN ('EM_USO', 'EMPRESTADO')"))
                except Exception:
                    pass
            if "usuarios" in tabs:
                db.execute(text("UPDATE usuarios SET paciente_id = NULL WHERE paciente_id IS NOT NULL"))
            if "tfd_pacientes" in tabs:
                pacientes_removidos = int(db.execute(text("SELECT COUNT(*) FROM tfd_pacientes")).scalar() or 0)
                if pacientes_removidos > 0:
                    db.execute(text("DELETE FROM tfd_pacientes"))
                    detalhes["tfd_pacientes"] = pacientes_removidos
        else:
            # Modo seguro: remove todos os pacientes sem vínculos em outros módulos/contas
            prev = obter_preview_reset_pacientes_pec(db)
            pids_vinc: set[int] = set()
            for t, col in (
                ("tfd_exames_fila", "paciente_id"),
                ("tfd_viagem_pacientes", "paciente_id"),
                ("tfd_viagem_pacientes", "acompanhante_id"),
                ("tfd_viagem_fila", "paciente_id"),
                ("tfd_viagem_fila", "acompanhante_id"),
                ("tfd_faturamento", "paciente_id"),
                ("lab_fila_psf", "paciente_id"),
                ("lab_solic_mestre", "paciente_id"),
                ("lab_lote_itens", "paciente_id"),
                ("lab_resultado_arquivos", "paciente_id"),
                ("lab_solicitacoes", "paciente_id"),
                ("oxigenio_emprestimos", "paciente_id"),
                ("oxigenio_trocas_historico", "paciente_id"),
                ("oxigenio_cilindros_vazios", "paciente_id"),
                ("apac_solicitacoes", "paciente_id"),
                ("usuarios", "paciente_id"),
            ):
                if t in tabs:
                    try:
                        rows = db.execute(text(f"SELECT DISTINCT {col} FROM {t} WHERE {col} IS NOT NULL")).all()
                        pids_vinc.update(int(r[0]) for r in rows if r[0] is not None)
                    except Exception:
                        pass

            todos_ids = [
                int(r[0])
                for r in db.execute(text("SELECT id FROM tfd_pacientes")).all()
                if r[0] is not None
            ]
            alvos_ids = [pid for pid in todos_ids if pid not in pids_vinc]
            pacientes_preservados = len(todos_ids) - len(alvos_ids)
            if alvos_ids:
                if "tfd_pacientes_historico" in tabs:
                    for idx_c in range(0, len(alvos_ids), 500):
                        ph = ",".join(str(x) for x in alvos_ids[idx_c: idx_c + 500])
                        db.execute(text(f"DELETE FROM tfd_pacientes_historico WHERE paciente_id IN ({ph})"))
                for idx_c in range(0, len(alvos_ids), 500):
                    ph = ",".join(str(x) for x in alvos_ids[idx_c: idx_c + 500])
                    db.execute(text(f"DELETE FROM tfd_pacientes WHERE id IN ({ph})"))
                pacientes_removidos = len(alvos_ids)
                detalhes["tfd_pacientes"] = pacientes_removidos
            _ = prev

        registrar_auditoria(
            db=db,
            action="DATA_PEC_RESET_RESYNC",
            entity="tfd_pacientes",
            entity_id=None,
            user=admin,
            details={
                "limpar_vinculos_operacionais": limpar_vinculos_operacionais,
                "pacientes_removidos": pacientes_removidos,
                "pacientes_preservados": pacientes_preservados,
                "disparar_sync": disparar_sync,
                "detalhes": detalhes,
                "ip": client_ip,
            },
            device=user_agent,
        )
        invalidar_cache_diagnostico(db)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        logger.exception("Falha ao resetar pacientes antes da ressincronização PEC: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Erro ao limpar pacientes: {exc}",
        )

    sync_iniciada = False
    if disparar_sync:
        try:
            from app.services.pec_worker import sincronizar_em_segundo_plano
            sincronizar_em_segundo_plano(origem="reset_ressincronizacao")
            sync_iniciada = True
        except Exception as exc:
            logger.exception("Pacientes limpos, mas falha ao iniciar ressincronização em segundo plano: %s", exc)

    msg = f"Limpeza concluída: {pacientes_removidos} paciente(s) removido(s)"
    if pacientes_preservados > 0:
        msg += f" ({pacientes_preservados} preservado(s) por possuírem vínculos ativos)"
    if sync_iniciada:
        msg += ". Ressincronização com o e-SUS PEC iniciada em segundo plano com geração de prontuários aleatórios."
    else:
        msg += "."

    return {
        "ok": True,
        "pacientes_removidos": pacientes_removidos,
        "pacientes_preservados": pacientes_preservados,
        "sync_iniciada": sync_iniciada,
        "detalhes": detalhes,
        "mensagem": msg,
    }
