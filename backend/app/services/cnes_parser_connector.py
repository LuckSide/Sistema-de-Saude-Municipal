"""Conector Online (API Pública DEMAS) e Parsers Locais (ZIP / XML / BCK) do CNES.

Fornece entrada padronizada para o motor de upsert em `cnes_sync_service.py`.
Não depende de bibliotecas externas ausentes em `requirements.txt` (usa `stdlib` + `defusedxml`).
"""

from __future__ import annotations

import asyncio
import csv
import gzip
import io
import json
import re
import shutil
import socket
import ssl
import struct
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from datetime import date
from pathlib import Path
from typing import Any

import defusedxml.ElementTree as ET

from app.core.validators import so_digitos

DEMAS_BASE_URL = "https://apidadosabertos.saude.gov.br"
MAX_CNES_UPLOAD_BYTES = 150 * 1024 * 1024  # 150 MB
MAX_UNCOMPRESSED_ENTRY_BYTES = 300 * 1024 * 1024  # 300 MB por arquivo extraído
MAX_TOTAL_UNCOMPRESSED_BYTES = 600 * 1024 * 1024  # 600 MB total no ZIP
MAX_ZIP_ENTRIES = 250
MAX_HTTP_RESPONSE_BYTES = 50 * 1024 * 1024  # 50 MB por página HTTP
MAX_DEMAS_PAGES = 50
DEMAS_PAGE_LIMIT = 100

MSG_BCK_FIREBIRD_UNSUPPORTED = (
    "O arquivo .bck enviado é um backup binário Firebird (gbak) do SCNES e não pode "
    "ser lido diretamente neste ambiente. Acesse o SCNES, utilize a opção de exportação "
    "em XML e envie o arquivo .xml aqui, ou importe o pacote .zip oficial do DATASUS."
)


class CnesIntegracaoError(Exception):
    """Erro de comunicação ou resposta inválida ao consultar a API pública DEMAS."""

    def __init__(self, message: str, *, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


class CnesArquivoInvalidoError(ValueError):
    """Arquivo CNES inválido, corrompido, vazio ou acima dos limites seguros (HTTP 400)."""


class CnesUnsupportedBckError(ValueError):
    """Arquivo .bck binário Firebird (gbak) sem suporte de leitura direta (HTTP 422)."""


class _DemasNotFoundError(Exception):
    """Sinalizador interno de HTTP 404 para acionamento de endpoint fallback."""


# ---------------------------------------------------------------------------
# Helpers de normalização e preservação LGPD
# ---------------------------------------------------------------------------


def _empty_payload() -> dict[str, Any]:
    return {
        "unidades": [],
        "profissionais": [],
        "servicos": [],
        "equipes": [],
        "avisos": [],
    }


def _clean_str(val: Any) -> str:
    if val is None:
        return ""
    txt = str(val).strip()
    if txt.lower() in ("none", "null"):
        return ""
    return txt


def _is_masked_lgpd(val: Any) -> bool:
    txt = _clean_str(val)
    if not txt:
        return True
    if "*" in txt or "x" in txt.lower():
        return True
    return False


def _limpar_doc_lgpd(val: Any, *, max_len: int | None = None) -> str:
    """Preserva LGPD: campos vazios ou mascarados (*** / XXX) retornam string vazia."""
    if _is_masked_lgpd(val):
        return ""
    dig = so_digitos(str(val))
    if not dig or set(dig) == {"0"}:
        return ""
    if max_len is not None:
        dig = dig[:max_len]
    return dig


def _clean_str(val: Any) -> str:
    if val is None:
        return ""
    txt = str(val).strip()
    if txt.lower() in ("none", "null") or txt == "-":
        return ""
    return txt


def _norm_cnes(val: Any, *, from_codigo_estab: bool = False) -> str:
    dig = so_digitos(_clean_str(val))
    if not dig or set(dig) == {"0"}:
        return ""
    if from_codigo_estab and len(dig) > 7:
        dig = dig[-7:]
    if len(dig) < 7:
        return dig.zfill(7)
    return dig[:7]


def _norm_ibge(val: Any) -> str:
    dig = so_digitos(_clean_str(val))
    if len(dig) >= 6:
        return dig[:6]
    return dig


def _norm_cbo(val: Any) -> str:
    dig = so_digitos(_clean_str(val))
    return dig[:6]


def _norm_tipo_estab(val: Any) -> str:
    txt = _clean_str(val)
    if not txt:
        return ""
    m = re.match(r"^(\d{1,2})\s*-", txt)
    if m:
        return m.group(1).zfill(2)
    if txt.isdigit() and len(txt) < 2:
        return txt.zfill(2)
    return txt[:50]


def _strip_codigo_prefix(val: Any, max_len: int = 150) -> str:
    txt = _clean_str(val)
    if not txt:
        return ""
    # Remove prefixo "145 - " ou "145 -" comum na API DEMAS
    txt = re.sub(r"^\d{1,6}\s*-\s*", "", txt).strip()
    return txt[:max_len]


def _to_int(val: Any, default: int = 0) -> int:
    if val is None:
        return default
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, (int, float)):
        return max(0, int(val))
    txt = _clean_str(val).replace(",", ".")
    if not txt:
        return default
    try:
        return max(0, int(float(txt)))
    except (ValueError, TypeError):
        dig = so_digitos(txt)
        return int(dig) if dig else default


def _norm_ativo(val: Any, *, motivo_desab: Any = None, dt_desativacao: Any = None, default: bool = True) -> bool:
    motivo = _clean_str(motivo_desab)
    if motivo and motivo not in ("0", "00"):
        return False
    if _clean_str(dt_desativacao):
        return False
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    txt = _clean_str(val).upper()
    if not txt:
        return default
    if txt in ("0", "N", "NAO", "NÃO", "FALSE", "F", "INATIVO", "I", "DESATIVADO"):
        return False
    if txt in ("1", "S", "SIM", "TRUE", "T", "ATIVO", "A"):
        return True
    return default


def _norm_caracteristica(val: Any) -> str:
    txt = _clean_str(val).upper()
    if not txt:
        return "PROPRIO"
    if "TERC" in txt or txt in ("2", "T"):
        return "TERCEIRIZADO"
    return "PROPRIO"


def _first(row: dict[str, Any], *keys: str) -> Any:
    """Busca o primeiro valor não vazio em `row` respeitando variações de caixa."""
    if not row:
        return None
    lower_map: dict[str, Any] | None = None
    for k in keys:
        if k in row:
            v = row[k]
            if v is not None and str(v).strip() != "":
                return v
    lower_map = {str(k).strip().lower(): v for k, v in row.items()}
    for k in keys:
        v = lower_map.get(k.lower())
        if v is not None and str(v).strip() != "":
            return v
    return None


def _build_unidade_dict(row: dict[str, Any], *, ibge_fallback: str = "") -> dict[str, Any] | None:
    cnes_raw = _first(row, "codigo_cnes", "co_cnes", "cnes")
    if cnes_raw is not None:
        cnes = _norm_cnes(cnes_raw)
    else:
        cnes = _norm_cnes(_first(row, "codigo_estabelecimento_saude"), from_codigo_estab=True)
    if not cnes:
        return None
    nome = _clean_str(
        _first(
            row,
            "nome_fantasia",
            "no_fantasia",
            "nome_razao_social",
            "no_razao_social",
            "no_empresarial",
            "nome",
            "nome_estabelecimento",
        )
    )
    if not nome:
        nome = f"ESTABELECIMENTO {cnes}"

    ibge = _norm_ibge(
        _first(
            row,
            "codigo_municipio",
            "co_municipio_gestor",
            "co_municipio",
            "codigo_ibge",
            "co_ibge",
        )
    ) or ibge_fallback

    return {
        "cnes": cnes,
        "nome": nome[:150],
        "tipo_estabelecimento": _norm_tipo_estab(
            _first(row, "codigo_tipo_unidade", "tp_unidade", "tipo_estabelecimento", "co_tipo_unidade")
        ),
        "codigo_ibge": ibge,
        "cnpj": so_digitos(
            _clean_str(
                _first(row, "numero_cnpj_entidade", "numero_cnpj", "nu_cnpj", "cnpj", "nu_cnpj_mantenedora")
            )
        )[:14],
        "responsavel_tecnico_nome": _clean_str(
            _first(row, "responsavel_tecnico_nome", "nome_diretor", "no_diretor", "nome_responsavel")
        )[:150],
        "responsavel_tecnico_cns": _limpar_doc_lgpd(
            _first(row, "responsavel_tecnico_cns", "cns_diretor", "co_cns_diretor"),
            max_len=15,
        ),
        "responsavel_tecnico_conselho": _clean_str(
            _first(row, "responsavel_tecnico_conselho", "conselho_diretor")
        )[:50],
        "endereco": _clean_str(
            _first(row, "nome_logradouro", "no_logradouro", "endereco_estabelecimento", "endereco", "logradouro")
        )[:200],
        "numero": _clean_str(
            _first(row, "numero_endereco", "nu_endereco", "numero_estabelecimento", "numero")
        )[:20],
        "bairro": _clean_str(_first(row, "bairro", "no_bairro", "bairro_estabelecimento"))[:100],
        "municipio": _clean_str(_first(row, "nome_municipio", "no_municipio", "municipio", "descricao_municipio"))[:100],
        "cep": so_digitos(
            _clean_str(_first(row, "numero_cep", "nu_cep", "codigo_cep_estabelecimento", "co_cep", "cep"))
        )[:8],
        "telefone": _clean_str(
            _first(row, "numero_telefone_estabelecimento", "nu_telefone", "telefone")
        )[:30],
        "ativo": _norm_ativo(
            _first(row, "estabelecimento_ativo", "st_ativo", "ds_status", "ativo", "tp_situacao"),
            motivo_desab=_first(
                row,
                "codigo_motivo_desabilitacao",
                "codigo_motivo_desabilitacao_estabelecimento",
                "co_motivo_desab",
            ),
            dt_desativacao=_first(row, "dt_desativacao", "data_desativacao"),
            default=True,
        ),
    }


def _build_profissional_dict(row: dict[str, Any], *, cnes_fallback: str = "") -> dict[str, Any] | None:
    cns = _limpar_doc_lgpd(
        _first(row, "cns_profissional", "co_cns", "co_cns_prof", "nu_cns", "cns"),
        max_len=15,
    )
    cpf = _limpar_doc_lgpd(
        _first(row, "cpf_profissional", "nu_cpf", "co_cpf", "cpf"),
        max_len=11,
    )
    nome = _clean_str(_first(row, "nome_profissional", "no_profissional", "nome"))[:150]
    if not (nome or cns or cpf):
        return None

    ds_cbo_raw = _clean_str(_first(row, "descricao_cbo", "ds_cbo", "no_cbo", "cbo_descricao"))
    cbo_codigo = _norm_cbo(_first(row, "codigo_cbo", "co_cbo", "cbo_codigo", "cbo"))
    if not cbo_codigo and ds_cbo_raw:
        m_cbo = re.match(r"^([0-9A-Za-z]{4,6})\s*-\s*(.+)$", ds_cbo_raw)
        if m_cbo:
            cbo_codigo = m_cbo.group(1).upper()[:6]
            cbo_desc = m_cbo.group(2).strip()[:120]
        else:
            cbo_desc = ds_cbo_raw[:120]
    else:
        cbo_desc = _strip_codigo_prefix(ds_cbo_raw, max_len=120) if ds_cbo_raw else ""

    esp = _clean_str(_first(row, "especialidade", "descricao_especialidade"))[:120] or cbo_desc

    chs_amb = _to_int(
        _first(
            row,
            "carga_horaria_ambulatorial",
            "qt_carga_horaria_ambulatorial",
            "nu_carga_horaria_ambul",
            "chs_ambulatorial",
        )
    )
    chs_hosp = _to_int(
        _first(
            row,
            "carga_horaria_hospitalar",
            "qt_carga_horaria_hospitalar",
            "nu_carga_hor_hosp_sus",
            "nu_carga_horaria_hosp",
            "chs_hospitalar",
        )
    )
    chs_out = _to_int(
        _first(
            row,
            "carga_horaria_outros",
            "carga_horaria_outras",
            "qt_carga_horaria_outras",
            "qt_carga_horaria_outros",
            "nu_carga_horaria_outro",
            "chs_outros",
        )
    )
    chs_total = _to_int(
        _first(row, "carga_horaria_total", "nu_carga_horaria_total", "chs_total", "qt_carga_horaria")
    )
    if chs_total == 0:
        chs_total = chs_amb + chs_hosp + chs_out

    cnes_raw = _first(row, "cnes_unidade", "codigo_cnes", "co_cnes", "cnes")
    cnes_unidade = (
        _norm_cnes(cnes_raw)
        if cnes_raw is not None
        else _norm_cnes(_first(row, "codigo_estabelecimento_saude"), from_codigo_estab=True)
    ) or cnes_fallback

    return {
        "cns": cns,
        "cpf": cpf,
        "nome": nome,
        "crm": _clean_str(
            _first(row, "numero_registro_conselho", "nu_registro_conselho", "nu_registro", "crm", "registro_conselho")
        )[:40],
        "conselho_tipo": _clean_str(
            _first(row, "sigla_conselho", "tipo_conselho", "conselho_tipo", "sg_conselho", "co_conselho_classe")
        ).upper()[:20],
        "conselho_uf": _clean_str(
            _first(row, "uf_conselho", "sg_uf_conselho", "sg_uf_crm", "conselho_uf")
        ).upper()[:2],
        "cbo_codigo": cbo_codigo,
        "cbo_descricao": cbo_desc,
        "especialidade": esp,
        "vinculo": _clean_str(
            _first(row, "tipo_vinculo", "descricao_vinculo", "ds_vinculo", "vinculo", "tp_vinculo", "ind_vinculacao")
        ).upper()[:50],
        "chs_total": chs_total,
        "chs_ambulatorial": chs_amb,
        "chs_hospitalar": chs_hosp,
        "chs_outros": chs_out,
        "telefone": _clean_str(_first(row, "telefone_profissional", "nu_telefone", "telefone"))[:30],
        "email": _clean_str(_first(row, "email_profissional", "ds_email", "email"))[:120],
        "cnes_unidade": cnes_unidade,
        "ativo": _norm_ativo(_first(row, "profissional_ativo", "st_ativo", "ativo"), default=True),
    }


def _build_servico_dict(row: dict[str, Any], *, cnes_fallback: str = "") -> dict[str, Any] | None:
    cnes_raw = _first(row, "cnes_unidade", "codigo_cnes", "co_cnes", "cnes")
    cnes_unidade = (
        _norm_cnes(cnes_raw)
        if cnes_raw is not None
        else _norm_cnes(_first(row, "codigo_estabelecimento_saude"), from_codigo_estab=True)
    ) or cnes_fallback
    serv_cod = _clean_str(_first(row, "codigo_servico", "co_servico", "servico_codigo"))[:10]
    if not serv_cod:
        return None
    if serv_cod.isdigit() and len(serv_cod) < 3:
        serv_cod = serv_cod.zfill(3)

    class_cod = _clean_str(_first(row, "codigo_classificacao", "co_classificacao", "classificacao_codigo"))[:10]
    if class_cod.isdigit() and len(class_cod) < 3:
        class_cod = class_cod.zfill(3)

    return {
        "cnes_unidade": cnes_unidade,
        "servico_codigo": serv_cod,
        "servico_descricao": _strip_codigo_prefix(
            _first(row, "descricao_servico", "ds_servico", "no_servico", "servico_descricao"),
            max_len=150,
        ),
        "classificacao_codigo": class_cod,
        "classificacao_descricao": _strip_codigo_prefix(
            _first(row, "descricao_classificacao", "ds_classificacao", "no_classificacao", "classificacao_descricao"),
            max_len=150,
        ),
        "caracteristica": _norm_caracteristica(
            _first(
                row,
                "caracteristica",
                "tp_servico",
                "tp_caracteristica",
                "ind_caracteristica",
                "descricao_caracteristica",
            )
        ),
        "cnes_terceiro": _norm_cnes(
            _first(row, "codigo_cnes_terceiro", "co_cnes_terceiro", "cnes_terceiro")
        ),
        "ativo": _norm_ativo(_first(row, "st_ativo", "ativo"), default=True),
    }


def _build_equipe_dict(
    row: dict[str, Any],
    *,
    cnes_fallback: str = "",
    profissionais: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    ine_raw = _first(row, "codigo_ine", "co_ine", "ine")
    ine = so_digitos(_clean_str(ine_raw))[:10]
    if not ine or set(ine) == {"0"}:
        return None
    if len(ine) < 10:
        ine = ine.zfill(10)

    cnes_raw = _first(row, "cnes_unidade", "codigo_cnes", "co_cnes", "cnes")
    cnes_unidade = (
        _norm_cnes(cnes_raw)
        if cnes_raw is not None
        else _norm_cnes(_first(row, "codigo_estabelecimento_saude"), from_codigo_estab=True)
    ) or cnes_fallback
    nome_equipe = _clean_str(
        _first(row, "nome_equipe", "no_equipe", "no_referencia", "nome_referencia", "no_area_equipe")
    )[:150] or f"EQUIPE {ine}"

    return {
        "ine": ine,
        "cnes_unidade": cnes_unidade,
        "nome_equipe": nome_equipe,
        "tipo_equipe": _clean_str(_first(row, "tipo_equipe", "tp_equipe", "ds_tipo_equipe"))[:100],
        "area": _clean_str(_first(row, "area", "co_area", "co_area_equipe", "ds_area"))[:50],
        "ativo": _norm_ativo(
            _first(row, "st_ativo", "ativo"),
            dt_desativacao=_first(row, "dt_desativacao", "data_desativacao", "dt_desat_equipe"),
            default=True,
        ),
        "profissionais": profissionais if profissionais is not None else [],
    }


# ---------------------------------------------------------------------------
# Conector Online — API Pública DEMAS
# ---------------------------------------------------------------------------


def _http_get_json(url: str, params: dict[str, Any], timeout: float) -> dict[str, Any] | list[Any]:
    """Executa GET síncrono retornando JSON parseado (testável via monkeypatch)."""
    query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None and v != ""})
    full_url = f"{url}?{query}" if query else url
    req = urllib.request.Request(
        full_url,
        headers={
            "Accept": "application/json",
            "User-Agent": "SaudeGuape-CNES/1.0",
        },
        method="GET",
    )
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        raw = resp.read(MAX_HTTP_RESPONSE_BYTES + 1)
        if len(raw) > MAX_HTTP_RESPONSE_BYTES:
            raise CnesIntegracaoError(
                "Resposta da API pública do CNES (DEMAS) excedeu o tamanho máximo permitido.",
                status_code=502,
            )
        return json.loads(raw.decode("utf-8", errors="replace"))


async def _fetch_json_async(
    url: str,
    params: dict[str, Any],
    timeout: float,
    *,
    max_attempts: int = 2,
) -> dict[str, Any] | list[Any]:
    """Wrapper assíncrono sobre `_http_get_json` com retry leve em timeout/5xx."""
    last_exc: Exception | None = None
    for attempt in range(max_attempts):
        try:
            return await asyncio.to_thread(_http_get_json, url, params, timeout)
        except CnesIntegracaoError:
            raise
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise _DemasNotFoundError(url) from exc
            if exc.code >= 500:
                last_exc = exc
                if attempt + 1 < max_attempts:
                    await asyncio.sleep(0.35)
                    continue
                raise CnesIntegracaoError(
                    f"API pública do CNES (DEMAS) retornou erro HTTP {exc.code}.",
                    status_code=502,
                ) from exc
            raise CnesIntegracaoError(
                f"API pública do CNES (DEMAS) recusou a requisição (HTTP {exc.code}).",
                status_code=502,
            ) from exc
        except (TimeoutError, socket.timeout) as exc:
            last_exc = exc
            if attempt + 1 < max_attempts:
                await asyncio.sleep(0.35)
                continue
            raise CnesIntegracaoError(
                "Tempo limite esgotado ao consultar a API pública do CNES (DEMAS).",
                status_code=504,
            ) from exc
        except (urllib.error.URLError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (TimeoutError, socket.timeout)):
                last_exc = exc
                if attempt + 1 < max_attempts:
                    await asyncio.sleep(0.35)
                    continue
                raise CnesIntegracaoError(
                    "Tempo limite esgotado ao consultar a API pública do CNES (DEMAS).",
                    status_code=504,
                ) from exc
            last_exc = exc
            if attempt + 1 < max_attempts:
                await asyncio.sleep(0.35)
                continue
            raise CnesIntegracaoError(
                "Falha de rede ou DNS ao conectar na API pública do CNES (DEMAS).",
                status_code=502,
            ) from exc
        except json.JSONDecodeError as exc:
            raise CnesIntegracaoError(
                "Resposta JSON inválida recebida da API pública do CNES (DEMAS).",
                status_code=502,
            ) from exc

    raise CnesIntegracaoError(
        f"Falha ao consultar a API pública do CNES (DEMAS): {last_exc}",
        status_code=502,
    )


def _extrair_lista_demas(resp: dict[str, Any] | list[Any], preferred_keys: tuple[str, ...]) -> list[dict[str, Any]]:
    if isinstance(resp, list):
        return [item for item in resp if isinstance(item, dict)]
    if not isinstance(resp, dict):
        return []
    for key in (*preferred_keys, "data", "items", "resultados", "records", "results"):
        val = resp.get(key)
        if isinstance(val, list):
            return [item for item in val if isinstance(item, dict)]
    for val in resp.values():
        if isinstance(val, list) and (not val or isinstance(val[0], dict)):
            return [item for item in val if isinstance(item, dict)]
    return []


def _row_matches_ibge(row: dict[str, Any], ibge6: str) -> bool:
    """Garante que o registro retornado pertença ao município solicitado (quando informado)."""
    if not ibge6:
        return True
    row_ibge = _norm_ibge(
        _first(row, "co_ibge", "codigo_municipio", "co_municipio", "co_municipio_gestor", "codigo_ibge")
    )
    return not row_ibge or row_ibge == ibge6


def _competencias_recentes(qtd_meses: int = 18) -> list[str]:
    hoje = date.today()
    y, m = hoje.year, hoje.month
    out: list[str] = []
    for _ in range(qtd_meses):
        out.append(f"{y:04d}{m:02d}")
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    return out


async def _descobrir_competencia_recente_demas(
    ibge6: str,
    *,
    timeout: float,
) -> tuple[str | None, bool]:
    """Descobre a competência `nu_comp` mais recente na API DEMAS `/assistencia-a-saude/*`.

    Retorna `(nu_comp | None, endpoint_nao_encontrado_404)`.
    """
    probe_url = f"{DEMAS_BASE_URL}/assistencia-a-saude/cnes-servicos-especializados"
    fallback_probe_url = f"{DEMAS_BASE_URL}/assistencia-a-saude/cnes-estabelecimentos"
    pref_keys = ("cnes_servicos_especializados", "servicos_especializados", "cnes_estabelecimentos")

    # Pré-checagem rápida sem nu_comp: se vazio/404, evita sondar 18 competências à toa
    try:
        resp0 = await _fetch_json_async(
            probe_url, {"co_ibge": ibge6, "limit": 1, "offset": 0}, timeout
        )
        items0 = [r for r in _extrair_lista_demas(resp0, pref_keys) if _row_matches_ibge(r, ibge6)]
        if not items0:
            return None, False
    except _DemasNotFoundError:
        probe_url = fallback_probe_url
        try:
            resp0 = await _fetch_json_async(
                probe_url, {"co_ibge": ibge6, "limit": 1, "offset": 0}, timeout
            )
            items0 = [r for r in _extrair_lista_demas(resp0, pref_keys) if _row_matches_ibge(r, ibge6)]
            if not items0:
                return None, True
        except _DemasNotFoundError:
            return None, True

    cands = _competencias_recentes(18)
    for ini in range(0, len(cands), 6):
        bloco = cands[ini : ini + 6]

        async def _probe(comp: str) -> tuple[str, bool]:
            try:
                r = await _fetch_json_async(
                    probe_url,
                    {"co_ibge": ibge6, "nu_comp": comp, "limit": 1, "offset": 0},
                    timeout,
                )
                its = [x for x in _extrair_lista_demas(r, pref_keys) if _row_matches_ibge(x, ibge6)]
                return comp, bool(its)
            except _DemasNotFoundError:
                return comp, False

        respostas = await asyncio.gather(*(_probe(c) for c in bloco))
        encontradas = [c for c, ok in respostas if ok]
        if encontradas:
            return max(encontradas), False

    return None, False


async def _consultar_cnes_paginado_offset(
    url: str,
    preferred_keys: tuple[str, ...],
    base_params: dict[str, Any],
    ibge6: str,
    *,
    timeout: float,
    max_items: int = 2500,
    batch_size: int = 12,
) -> list[dict[str, Any]]:
    """Pagina endpoint DEMAS suportando tanto retorno em lote quanto 1 item por offset."""
    resultados: list[dict[str, Any]] = []
    seen_sigs: set[str] = set()

    def _adicionar_se_novo(items: list[dict[str, Any]]) -> bool:
        adicionou = False
        for it in items:
            if not _row_matches_ibge(it, ibge6):
                continue
            sig = json.dumps(it, sort_keys=True, ensure_ascii=False, default=str)
            if sig not in seen_sigs:
                seen_sigs.add(sig)
                resultados.append(it)
                adicionou = True
        return adicionou

    resp0 = await _fetch_json_async(url, {**base_params, "limit": DEMAS_PAGE_LIMIT, "offset": 0}, timeout)
    items0 = _extrair_lista_demas(resp0, preferred_keys)
    if not items0:
        return []
    if not _adicionar_se_novo(items0) and all(_row_matches_ibge(x, ibge6) for x in items0):
        return resultados

    # Caso 1: Endpoint retorna lotes (> 1 item por página, ex: /cnes/estabelecimentos)
    if len(items0) > 1:
        offset = len(items0)
        for _ in range(MAX_DEMAS_PAGES):
            if len(items0) < DEMAS_PAGE_LIMIT and offset >= DEMAS_PAGE_LIMIT:
                # Já veio menos que o limite solicitado -> última página
                break
            resp = await _fetch_json_async(
                url, {**base_params, "limit": DEMAS_PAGE_LIMIT, "offset": offset}, timeout
            )
            items = _extrair_lista_demas(resp, preferred_keys)
            if not items:
                break
            sig_bloco = json.dumps(items[:3], sort_keys=True, ensure_ascii=False, default=str)
            if not _adicionar_se_novo(items) and sig_bloco:
                break
            if len(items) < DEMAS_PAGE_LIMIT:
                break
            offset += len(items)
        return resultados

    # Caso 2: Endpoint retorna 1 item por offset (/assistencia-a-saude/cnes-*)
    # Sonda offset=1 primeiro para detectar mocks sem paginação e evitar chamadas extras.
    resp1 = await _fetch_json_async(url, {**base_params, "limit": DEMAS_PAGE_LIMIT, "offset": 1}, timeout)
    items1 = _extrair_lista_demas(resp1, preferred_keys)
    if not items1 or not _adicionar_se_novo(items1):
        return resultados

    sem = asyncio.Semaphore(batch_size)

    async def _fetch_off(off: int) -> list[dict[str, Any]]:
        async with sem:
            r = await _fetch_json_async(url, {**base_params, "limit": DEMAS_PAGE_LIMIT, "offset": off}, timeout)
            return _extrair_lista_demas(r, preferred_keys)

    offset = 2
    while offset < max_items:
        offsets = list(range(offset, min(offset + batch_size, max_items)))
        lote = await asyncio.gather(*(_fetch_off(off) for off in offsets))
        parar = False
        algum_novo = False
        for items in lote:
            if not items:
                parar = True
                break
            if _adicionar_se_novo(items):
                algum_novo = True
        if parar or not algum_novo:
            break
        offset += len(offsets)

    return resultados


async def _consultar_endpoint_paginado(
    primary_path: str,
    fallback_path: str,
    preferred_keys: tuple[str, ...],
    codigo_municipio: str,
    *,
    timeout: float,
    param_municipio: str = "co_ibge",
    nu_comp: str | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Consulta endpoint DEMAS com fallback 404 e paginação segura.

    Retorna `(registros, encontrou_404_em_ambos)`.
    """
    urls = [f"{DEMAS_BASE_URL}{primary_path}", f"{DEMAS_BASE_URL}{fallback_path}"]
    base_params: dict[str, Any] = {param_municipio: codigo_municipio}
    if nu_comp:
        base_params["nu_comp"] = nu_comp
    ibge6 = _norm_ibge(codigo_municipio)

    for idx, url in enumerate(urls):
        try:
            itens = await _consultar_cnes_paginado_offset(
                url, preferred_keys, base_params, ibge6, timeout=timeout
            )
            return itens, False
        except _DemasNotFoundError:
            if idx == 0 and urls[1] != urls[0]:
                # Se cair no fallback `/cnes/*`, ajusta parâmetro para `codigo_municipio`
                if "/cnes/" in urls[1]:
                    base_params = {"codigo_municipio": codigo_municipio}
                continue
            return [], True

    return [], True


async def buscar_dados_cnes_demas(codigo_ibge: str, *, timeout: float = 15.0) -> dict[str, Any]:
    """Busca estabelecimentos, profissionais e serviços na API Pública DEMAS."""
    ibge_digits = so_digitos(codigo_ibge)
    if len(ibge_digits) < 6:
        raise CnesIntegracaoError(
            "Código IBGE inválido para consulta ao CNES/DEMAS (mínimo de 6 dígitos).",
            status_code=400,
        )
    ibge6 = ibge_digits[:6]
    payload = _empty_payload()

    # Descobre a competência mais recente (nu_comp) para os endpoints /assistencia-a-saude/cnes-*
    nu_comp, assist_404 = await _descobrir_competencia_recente_demas(ibge6, timeout=timeout)

    # 1) Estabelecimentos: prioriza `/cnes/estabelecimentos` (lote único rápido com bairro/endereço)
    #    e complementa com `/assistencia-a-saude/cnes-estabelecimentos` (ds_status / unidades extras).
    raw_estabs_cnes, cnes_404 = await _consultar_endpoint_paginado(
        "/cnes/estabelecimentos",
        "/assistencia-a-saude/cnes-estabelecimentos",
        ("estabelecimentos", "cnes_estabelecimentos"),
        ibge6,
        timeout=timeout,
        param_municipio="codigo_municipio",
    )
    raw_estabs_assist: list[dict[str, Any]] = []
    if not assist_404 and nu_comp:
        try:
            raw_estabs_assist, _ = await _consultar_endpoint_paginado(
                "/assistencia-a-saude/cnes-estabelecimentos",
                "/assistencia-a-saude/cnes-estabelecimentos",
                ("cnes_estabelecimentos", "estabelecimentos"),
                ibge6,
                timeout=timeout,
                param_municipio="co_ibge",
                nu_comp=nu_comp,
            )
        except CnesIntegracaoError:
            raw_estabs_assist = []

    if cnes_404 and not raw_estabs_cnes and not raw_estabs_assist:
        raise CnesIntegracaoError(
            "Endpoint de estabelecimentos da API pública do CNES (DEMAS) não encontrado (HTTP 404).",
            status_code=502,
        )

    unidades_por_cnes: dict[str, dict[str, Any]] = {}
    for row in raw_estabs_cnes:
        item = _build_unidade_dict(row, ibge_fallback=ibge6)
        if item:
            unidades_por_cnes[item["cnes"]] = item
    for row in raw_estabs_assist:
        item = _build_unidade_dict(row, ibge_fallback=ibge6)
        if not item:
            continue
        atual = unidades_por_cnes.get(item["cnes"])
        if atual is None:
            unidades_por_cnes[item["cnes"]] = item
        else:
            # Enriquece campos ausentes e status oficial da competência mais recente
            for k, v in item.items():
                if k == "ativo":
                    atual["ativo"] = v
                elif v and not atual.get(k):
                    atual[k] = v
    payload["unidades"].extend(unidades_por_cnes.values())

    # 2) Profissionais e Equipes (INE) + 3) Serviços Especializados (em paralelo)
    async def _buscar_profs():
        try:
            return await _consultar_endpoint_paginado(
                "/assistencia-a-saude/cnes-profissionais",
                "/cnes/profissionais",
                ("cnes_profissionais", "profissionais"),
                ibge6,
                timeout=timeout,
                param_municipio="co_ibge",
                nu_comp=nu_comp,
            )
        except CnesIntegracaoError as exc:
            payload["avisos"].append(
                f"Profissionais da API DEMAS indisponíveis no momento ({exc}); estabelecimentos preservados."
            )
            return [], False

    async def _buscar_servs():
        try:
            return await _consultar_endpoint_paginado(
                "/assistencia-a-saude/cnes-servicos-especializados",
                "/cnes/servicos-especializados",
                ("cnes_servicos_especializados", "servicos_especializados", "servicos"),
                ibge6,
                timeout=timeout,
                param_municipio="co_ibge",
                nu_comp=nu_comp,
            )
        except CnesIntegracaoError as exc:
            payload["avisos"].append(
                f"Serviços especializados da API DEMAS indisponíveis no momento ({exc}); demais dados preservados."
            )
            return [], False

    (raw_profs, prof_404), (raw_servs, serv_404) = await asyncio.gather(_buscar_profs(), _buscar_servs())

    if prof_404:
        payload["avisos"].append(
            "Endpoint de profissionais da API DEMAS retornou 404; apenas estabelecimentos foram sincronizados."
        )
    else:
        equipes_map: dict[str, dict[str, Any]] = {}
        for row in raw_profs:
            prof = _build_profissional_dict(row)
            if prof:
                payload["profissionais"].append(prof)
            ine_val = so_digitos(_clean_str(_first(row, "codigo_ine", "co_ine", "ine")))
            if ine_val and set(ine_val) != {"0"}:
                eq_item = _build_equipe_dict(row)
                if eq_item:
                    eq = equipes_map.setdefault(eq_item["ine"], eq_item)
                    if prof:
                        eq["profissionais"].append(
                            {
                                "cns": prof["cns"],
                                "cpf": prof["cpf"],
                                "nome": prof["nome"],
                                "cbo_codigo": prof["cbo_codigo"],
                                "funcao": prof["cbo_descricao"] or "PROFISSIONAL",
                                "chs": prof["chs_total"],
                            }
                        )
        payload["equipes"].extend(equipes_map.values())

    if serv_404:
        payload["avisos"].append(
            "Endpoint de serviços especializados da API DEMAS indisponível (404); etapas anteriores preservadas."
        )
    else:
        for row in raw_servs:
            srv = _build_servico_dict(row)
            if srv:
                payload["servicos"].append(srv)

    return payload


# ---------------------------------------------------------------------------
# Parser XML (SCNES) com defusedxml
# ---------------------------------------------------------------------------

_XML_TAGS_ESTAB = frozenset({"ESTABELECIMENTO", "UNIDADE", "UNIDADE_SAUDE", "DADOS_ESTABELECIMENTO"})
_XML_TAGS_PROF = frozenset({"PROFISSIONAL", "DADOS_PROFISSIONAL", "PROFISSIONAL_SUS", "LOTACAO", "CARGA_HORARIA"})
_XML_TAGS_SERV = frozenset({"SERVICO_ESPECIALIZADO", "SERV_ESPEC", "SERVICO", "SERVICO_CLASSIFICACAO"})
_XML_TAGS_EQP = frozenset({"EQUIPE", "DADOS_EQUIPE", "EQUIPE_SAUDE"})
_XML_TAGS_EQP_MEMBRO = frozenset({"PROFISSIONAL", "MEMBRO", "EQUIPE_PROFISSIONAL", "PROFISSIONAL_EQUIPE"})
_XML_WRAPPER_TAGS = frozenset(
    {
        "SCNES",
        "CNES",
        "ESTABELECIMENTOS",
        "PROFISSIONAIS",
        "EQUIPES",
        "SERVICOS",
        "SERVICOS_ESPECIALIZADOS",
    }
)


def _xml_local_tag(tag: Any) -> str:
    txt = str(tag or "")
    if "}" in txt:
        txt = txt.split("}", 1)[1]
    return txt.strip().upper()


def _xml_elem_to_row(elem: Any) -> dict[str, str]:
    row: dict[str, str] = {}
    for k, v in (elem.attrib or {}).items():
        if v is not None:
            row[_xml_local_tag(k)] = str(v).strip()
    for child in list(elem):
        if len(list(child)) == 0:
            ctag = _xml_local_tag(child.tag)
            ctext = (child.text or "").strip()
            if ctext and ctag not in row:
                row[ctag] = ctext
    return row


def _merge_payload(dest: dict[str, Any], src: dict[str, Any]) -> None:
    for k in ("unidades", "profissionais", "servicos", "equipes", "avisos"):
        dest[k].extend(src.get(k, []))


def _parsear_xml_cnes(conteudo: bytes, *, codigo_ibge: str = "") -> dict[str, Any]:
    cab = conteudo[:8192].upper()
    if b"<!DOCTYPE" in cab or b"<!ENTITY" in cab:
        raise CnesArquivoInvalidoError("XML com declarações DOCTYPE/ENTITY não permitido por segurança.")

    try:
        root = ET.fromstring(conteudo)
    except Exception as exc:
        raise CnesArquivoInvalidoError(f"Arquivo XML do CNES inválido ou corrompido: {exc}") from exc

    ibge6 = _norm_ibge(codigo_ibge)
    payload = _empty_payload()
    visited: set[int] = set()
    cnes_aceitos: set[str] = set()
    cnes_rejeitados: set[str] = set()
    reconheceu_estrutura = _xml_local_tag(root.tag) in _XML_WRAPPER_TAGS

    def _processar_equipe_elem(eq_elem: Any, cnes_ctx: str) -> None:
        visited.add(id(eq_elem))
        eq_row = _xml_elem_to_row(eq_elem)
        membros: list[dict[str, Any]] = []
        for sub in eq_elem.iter():
            if sub is eq_elem:
                continue
            if _xml_local_tag(sub.tag) in _XML_TAGS_EQP_MEMBRO:
                visited.add(id(sub))
                m_row = _xml_elem_to_row(sub)
                m_prof = _build_profissional_dict(m_row, cnes_fallback=cnes_ctx)
                if m_prof:
                    if m_prof["nome"]:
                        payload["profissionais"].append(m_prof)
                    membros.append(
                        {
                            "cns": m_prof["cns"],
                            "cpf": m_prof["cpf"],
                            "nome": m_prof["nome"],
                            "cbo_codigo": m_prof["cbo_codigo"],
                            "funcao": _clean_str(_first(m_row, "NO_FUNCAO", "DS_FUNCAO", "FUNCAO"))
                            or m_prof["cbo_descricao"]
                            or "PROFISSIONAL",
                            "chs": m_prof["chs_total"],
                        }
                    )
        eq_dict = _build_equipe_dict(eq_row, cnes_fallback=cnes_ctx, profissionais=membros)
        if eq_dict:
            payload["equipes"].append(eq_dict)

    # 1) Estabelecimentos (e seus filhos aninhados)
    for elem in root.iter():
        tag = _xml_local_tag(elem.tag)
        if tag in _XML_WRAPPER_TAGS:
            reconheceu_estrutura = True
        if tag not in _XML_TAGS_ESTAB:
            continue

        reconheceu_estrutura = True
        visited.add(id(elem))
        row = _xml_elem_to_row(elem)
        estab_ibge_raw = _first(row, "CO_MUNICIPIO_GESTOR", "CO_MUNICIPIO", "CO_IBGE", "CODIGO_IBGE", "CODIGO_MUNICIPIO")
        estab_ibge = _norm_ibge(estab_ibge_raw)
        cnes_val = _norm_cnes(_first(row, "CO_CNES", "CNES", "CODIGO_CNES", "CODIGO_ESTABELECIMENTO_SAUDE"))

        if ibge6 and estab_ibge and estab_ibge != ibge6:
            if cnes_val:
                cnes_rejeitados.add(cnes_val)
            for sub in elem.iter():
                visited.add(id(sub))
            continue

        unid = _build_unidade_dict(row, ibge_fallback=ibge6)
        if unid:
            payload["unidades"].append(unid)
            cnes_aceitos.add(unid["cnes"])
            cnes_ctx = unid["cnes"]
        else:
            cnes_ctx = cnes_val

        for sub in elem.iter():
            if sub is elem or id(sub) in visited:
                continue
            stag = _xml_local_tag(sub.tag)
            if stag in _XML_TAGS_EQP:
                _processar_equipe_elem(sub, cnes_ctx)
            elif stag in _XML_TAGS_SERV:
                visited.add(id(sub))
                srv = _build_servico_dict(_xml_elem_to_row(sub), cnes_fallback=cnes_ctx)
                if srv:
                    payload["servicos"].append(srv)
            elif stag in _XML_TAGS_PROF:
                visited.add(id(sub))
                prof = _build_profissional_dict(_xml_elem_to_row(sub), cnes_fallback=cnes_ctx)
                if prof:
                    payload["profissionais"].append(prof)

    # 2) Coleções irmãs fora de <ESTABELECIMENTO>
    for elem in root.iter():
        if id(elem) in visited:
            continue
        tag = _xml_local_tag(elem.tag)
        if tag not in (_XML_TAGS_EQP | _XML_TAGS_SERV | _XML_TAGS_PROF):
            continue

        reconheceu_estrutura = True
        row = _xml_elem_to_row(elem)
        item_ibge = _norm_ibge(_first(row, "CO_MUNICIPIO_GESTOR", "CO_MUNICIPIO", "CO_IBGE", "CODIGO_IBGE"))
        item_cnes = _norm_cnes(_first(row, "CO_CNES", "CNES", "CODIGO_CNES", "CNES_UNIDADE"))

        if ibge6 and item_ibge and item_ibge != ibge6:
            visited.add(id(elem))
            continue
        if item_cnes and item_cnes in cnes_rejeitados and item_cnes not in cnes_aceitos:
            visited.add(id(elem))
            continue

        if tag in _XML_TAGS_EQP:
            _processar_equipe_elem(elem, item_cnes)
        elif tag in _XML_TAGS_SERV:
            visited.add(id(elem))
            srv = _build_servico_dict(row, cnes_fallback=item_cnes)
            if srv:
                payload["servicos"].append(srv)
        elif tag in _XML_TAGS_PROF:
            visited.add(id(elem))
            prof = _build_profissional_dict(row, cnes_fallback=item_cnes)
            if prof:
                payload["profissionais"].append(prof)

    total_itens = (
        len(payload["unidades"])
        + len(payload["profissionais"])
        + len(payload["servicos"])
        + len(payload["equipes"])
    )
    if total_itens == 0:
        if not reconheceu_estrutura:
            raise CnesArquivoInvalidoError(
                "O arquivo XML não contém estrutura reconhecível do SCNES "
                "(estabelecimentos, profissionais, serviços ou equipes)."
            )
        if cnes_rejeitados and ibge6:
            payload["avisos"].append(
                f"Nenhum registro do arquivo XML pertence ao código IBGE {ibge6}."
            )

    return payload


# ---------------------------------------------------------------------------
# Parser CSV (DATASUS BASE_DE_DADOS_CNES_*.zip e CSVs individuais)
# ---------------------------------------------------------------------------


def _decodificar_texto_csv(conteudo: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return conteudo.decode(enc)
        except UnicodeDecodeError:
            continue
    return conteudo.decode("latin-1", errors="replace")


def _detectar_delimitador_csv(texto: str) -> str:
    for linha in texto.splitlines():
        l = linha.strip()
        if not l:
            continue
        if l.count(";") >= l.count(","):
            return ";" if ";" in l else ","
        return ","
    return ";"


def _iter_csv_dicts(conteudo: bytes) -> tuple[list[str], list[dict[str, str]]]:
    texto = _decodificar_texto_csv(conteudo)
    if not texto.strip():
        return [], []
    delim = _detectar_delimitador_csv(texto)
    reader = csv.DictReader(io.StringIO(texto), delimiter=delim)
    if not reader.fieldnames:
        return [], []
    headers = [h.strip().lstrip("\ufeff").upper() for h in reader.fieldnames if h is not None]
    rows: list[dict[str, str]] = []
    for raw_row in reader:
        norm_row: dict[str, str] = {}
        for k, v in raw_row.items():
            if k is None:
                continue
            norm_row[k.strip().lstrip("\ufeff").upper()] = (v or "").strip()
        if any(norm_row.values()):
            rows.append(norm_row)
    return headers, rows


def _classificar_tabela_csv(nome_arquivo: str, headers: list[str]) -> str:
    nome = Path(nome_arquivo).name.lower()
    hset = set(headers)

    if "tbestabelecimento" in nome or ("CO_CNES" in hset and "NO_FANTASIA" in hset):
        return "estabelecimentos"
    if "tbmunicipio" in nome or ({"CO_MUNICIPIO", "NO_MUNICIPIO"} <= hset and "CO_UNIDADE" not in hset):
        return "municipios"
    if "tbservicoespecializado" in nome or ({"CO_SERVICO", "DS_SERVICO"} <= hset and "CO_UNIDADE" not in hset):
        return "catalogo_servicos"
    if "tbclassificacaoservico" in nome or (
        {"CO_SERVICO", "CO_CLASSIFICACAO"} <= hset and "CO_UNIDADE" not in hset
    ):
        return "catalogo_classificacoes"
    if "rlestabservclass" in nome or (
        ("CO_SERVICO" in hset or "SERVICO_CODIGO" in hset) and ("CO_UNIDADE" in hset or "CO_CNES" in hset)
    ):
        return "servicos"
    if "rlestabequipeprof" in nome or (
        ("CO_INE" in hset or "INE" in hset) and ("CO_PROFISSIONAL_SUS" in hset or "CO_CNS" in hset or "NO_PROFISSIONAL" in hset)
    ):
        return "equipes_prof"
    if "tbequipe" in nome or "CO_INE" in hset or "INE" in hset:
        return "equipes"
    if "tbcargahorariasus" in nome or "rlestabprofissional" in nome or (
        "CO_UNIDADE" in hset and ("CO_CBO" in hset or "CO_PROFISSIONAL_SUS" in hset)
    ):
        return "carga_horaria"
    if "tbdadosprofissionalsus" in nome or (
        {"CO_PROFISSIONAL_SUS", "NO_PROFISSIONAL"} <= hset or "CO_CNS" in hset or "CNS" in hset
    ):
        return "profissionais"
    return "desconhecido"


def _parece_csv_cnes(conteudo: bytes) -> bool:
    amostra = conteudo[:4096]
    if b"\x00" in amostra:
        return False
    texto = _decodificar_texto_csv(amostra)
    primeira = next((ln.strip() for ln in texto.splitlines() if ln.strip()), "")
    if not primeira or (";" not in primeira and "," not in primeira):
        return False
    tokens = {t.strip().strip('"').strip("'").upper() for t in re.split(r"[;,]", primeira)}
    marcadores = {
        "CO_CNES",
        "CNES",
        "CO_UNIDADE",
        "NO_FANTASIA",
        "CO_MUNICIPIO_GESTOR",
        "CO_CNS",
        "CO_PROFISSIONAL_SUS",
        "NO_PROFISSIONAL",
        "CO_SERVICO",
        "CO_INE",
    }
    return bool(tokens & marcadores)


def _processar_csvs_datasus(
    arquivos_csv: list[tuple[str, bytes]],
    *,
    codigo_ibge: str = "",
) -> dict[str, Any]:
    """Processa um ou mais CSVs do DATASUS com cruzamento entre tabelas e filtro IBGE."""
    ibge6 = _norm_ibge(codigo_ibge)
    payload = _empty_payload()

    por_tipo: dict[str, list[tuple[str, list[str], list[dict[str, str]]]]] = {}
    for nome, raw in arquivos_csv:
        headers, rows = _iter_csv_dicts(raw)
        if not headers:
            continue
        tipo = _classificar_tabela_csv(nome, headers)
        por_tipo.setdefault(tipo, []).append((nome, headers, rows))

    if not por_tipo or set(por_tipo.keys()) == {"desconhecido"}:
        raise CnesArquivoInvalidoError("Os arquivos CSV encontrados não correspondem ao layout do CNES/DATASUS.")

    # Catálogos auxiliares opcionais
    municipios_map: dict[str, str] = {}
    for _, _, rows in por_tipo.get("municipios", []):
        for r in rows:
            cod = _norm_ibge(_first(r, "CO_MUNICIPIO", "CO_IBGE"))
            nom = _clean_str(_first(r, "NO_MUNICIPIO", "MUNICIPIO"))
            if cod and nom:
                municipios_map[cod] = nom

    serv_desc_map: dict[str, str] = {}
    for _, _, rows in por_tipo.get("catalogo_servicos", []):
        for r in rows:
            cod = _clean_str(_first(r, "CO_SERVICO")).zfill(3) if _clean_str(_first(r, "CO_SERVICO")).isdigit() else _clean_str(_first(r, "CO_SERVICO"))
            des = _clean_str(_first(r, "DS_SERVICO", "NO_SERVICO"))
            if cod and des:
                serv_desc_map[cod] = des

    class_desc_map: dict[tuple[str, str], str] = {}
    for _, _, rows in por_tipo.get("catalogo_classificacoes", []):
        for r in rows:
            sc = _clean_str(_first(r, "CO_SERVICO"))
            cc = _clean_str(_first(r, "CO_CLASSIFICACAO"))
            if sc.isdigit():
                sc = sc.zfill(3)
            if cc.isdigit():
                cc = cc.zfill(3)
            des = _clean_str(_first(r, "DS_CLASSIFICACAO", "NO_CLASSIFICACAO"))
            if sc and cc and des:
                class_desc_map[(sc, cc)] = des

    # 1) Estabelecimentos (define filtro de CO_UNIDADE -> CO_CNES)
    unidade_to_cnes: dict[str, str] = {}
    tem_estab_table = bool(por_tipo.get("estabelecimentos"))
    for _, _, rows in por_tipo.get("estabelecimentos", []):
        for r in rows:
            mun_cod = _norm_ibge(_first(r, "CO_MUNICIPIO_GESTOR", "CO_MUNICIPIO", "CO_IBGE", "CODIGO_IBGE"))
            if ibge6 and mun_cod and mun_cod != ibge6:
                continue
            unid = _build_unidade_dict(r, ibge_fallback=ibge6)
            if not unid:
                continue
            if not unid["municipio"] and unid["codigo_ibge"] in municipios_map:
                unid["municipio"] = municipios_map[unid["codigo_ibge"]]
            payload["unidades"].append(unid)
            co_unid = _clean_str(_first(r, "CO_UNIDADE"))
            if co_unid:
                unidade_to_cnes[co_unid] = unid["cnes"]

    def _resolver_cnes_row(r: dict[str, Any]) -> tuple[str, bool]:
        """Resolve `cnes_unidade` e indica se o registro deve ser aceito pelo filtro municipal."""
        mun_cod = _norm_ibge(_first(r, "CO_MUNICIPIO_GESTOR", "CO_MUNICIPIO", "CO_IBGE"))
        if ibge6 and mun_cod and mun_cod != ibge6:
            return "", False
        co_unid = _clean_str(_first(r, "CO_UNIDADE"))
        if tem_estab_table and unidade_to_cnes:
            if co_unid and co_unid in unidade_to_cnes:
                return unidade_to_cnes[co_unid], True
            cnes_dir = _norm_cnes(_first(r, "CO_CNES", "CNES", "CNES_UNIDADE"))
            if cnes_dir and cnes_dir in unidade_to_cnes.values():
                return cnes_dir, True
            return "", False
        cnes_dir = _norm_cnes(_first(r, "CO_CNES", "CNES", "CNES_UNIDADE"))
        if not cnes_dir and co_unid and len(co_unid) >= 7:
            cnes_dir = _norm_cnes(co_unid[-7:])
        return cnes_dir, True

    # 2) Serviços especializados
    for _, _, rows in por_tipo.get("servicos", []):
        for r in rows:
            cnes_unid, ok = _resolver_cnes_row(r)
            if not ok:
                continue
            srv = _build_servico_dict(r, cnes_fallback=cnes_unid)
            if not srv:
                continue
            if not srv["servico_descricao"] and srv["servico_codigo"] in serv_desc_map:
                srv["servico_descricao"] = serv_desc_map[srv["servico_codigo"]]
            if (
                not srv["classificacao_descricao"]
                and (srv["servico_codigo"], srv["classificacao_codigo"]) in class_desc_map
            ):
                srv["classificacao_descricao"] = class_desc_map[(srv["servico_codigo"], srv["classificacao_codigo"])]
            payload["servicos"].append(srv)

    # 3) Carga horária / lotações (coleta IDs de profissionais relevantes)
    ch_rows_filtradas: list[tuple[str, dict[str, str]]] = []
    prof_ids_relevantes: set[str] = set()
    for _, _, rows in por_tipo.get("carga_horaria", []):
        for r in rows:
            cnes_unid, ok = _resolver_cnes_row(r)
            if not ok:
                continue
            ch_rows_filtradas.append((cnes_unid, r))
            pid = _clean_str(_first(r, "CO_PROFISSIONAL_SUS"))
            if pid:
                prof_ids_relevantes.add(pid)

    # 4) Equipes + vínculos de profissionais em equipes
    equipes_map: dict[str, dict[str, Any]] = {}
    for _, _, rows in por_tipo.get("equipes", []):
        for r in rows:
            cnes_unid, ok = _resolver_cnes_row(r)
            if not ok:
                continue
            eq = _build_equipe_dict(r, cnes_fallback=cnes_unid)
            if eq:
                equipes_map[eq["ine"]] = eq

    eq_prof_rows_filtradas: list[tuple[str, dict[str, str]]] = []
    for _, _, rows in por_tipo.get("equipes_prof", []):
        for r in rows:
            ine_val = so_digitos(_clean_str(_first(r, "CO_INE", "INE")))[:10].zfill(10)
            cnes_unid, ok = _resolver_cnes_row(r)
            if not ok and ine_val not in equipes_map:
                continue
            eq_prof_rows_filtradas.append((cnes_unid, r))
            pid = _clean_str(_first(r, "CO_PROFISSIONAL_SUS"))
            if pid:
                prof_ids_relevantes.add(pid)

    # 5) Cadastro mestre de profissionais (tbDadosProfissionalSus)
    profs_by_id: dict[str, dict[str, str]] = {}
    for _, _, rows in por_tipo.get("profissionais", []):
        for r in rows:
            pid = _clean_str(_first(r, "CO_PROFISSIONAL_SUS"))
            if pid:
                if prof_ids_relevantes and pid not in prof_ids_relevantes:
                    continue
                profs_by_id[pid] = r
            elif not ch_rows_filtradas:
                mun_cod = _norm_ibge(_first(r, "CO_MUNICIPIO_GESTOR", "CO_MUNICIPIO", "CO_IBGE"))
                if ibge6 and mun_cod and mun_cod != ibge6:
                    continue
                prof = _build_profissional_dict(r)
                if prof:
                    payload["profissionais"].append(prof)

    # Cruza CargaHoraria + DadosProfissionalSus
    if ch_rows_filtradas:
        for cnes_unid, ch_row in ch_rows_filtradas:
            pid = _clean_str(_first(ch_row, "CO_PROFISSIONAL_SUS"))
            merged = dict(profs_by_id.get(pid, {}))
            merged.update({k: v for k, v in ch_row.items() if v})
            prof = _build_profissional_dict(merged, cnes_fallback=cnes_unid)
            if prof:
                payload["profissionais"].append(prof)
    elif profs_by_id and not por_tipo.get("carga_horaria"):
        for r in profs_by_id.values():
            mun_cod = _norm_ibge(_first(r, "CO_MUNICIPIO_GESTOR", "CO_MUNICIPIO", "CO_IBGE"))
            if ibge6 and mun_cod and mun_cod != ibge6:
                continue
            prof = _build_profissional_dict(r)
            if prof:
                payload["profissionais"].append(prof)

    # Cruza Equipes + Profissionais
    for cnes_unid, ep_row in eq_prof_rows_filtradas:
        ine_raw = so_digitos(_clean_str(_first(ep_row, "CO_INE", "INE")))[:10]
        if not ine_raw or set(ine_raw) == {"0"}:
            continue
        ine = ine_raw.zfill(10)
        eq = equipes_map.get(ine)
        if not eq:
            eq = _build_equipe_dict(ep_row, cnes_fallback=cnes_unid)
            if not eq:
                continue
            equipes_map[ine] = eq
        pid = _clean_str(_first(ep_row, "CO_PROFISSIONAL_SUS"))
        merged = dict(profs_by_id.get(pid, {}))
        merged.update({k: v for k, v in ep_row.items() if v})
        m_prof = _build_profissional_dict(merged, cnes_fallback=eq["cnes_unidade"])
        if m_prof:
            eq["profissionais"].append(
                {
                    "cns": m_prof["cns"],
                    "cpf": m_prof["cpf"],
                    "nome": m_prof["nome"],
                    "cbo_codigo": m_prof["cbo_codigo"],
                    "funcao": _clean_str(_first(ep_row, "NO_FUNCAO", "DS_FUNCAO", "FUNCAO"))
                    or m_prof["cbo_descricao"]
                    or "PROFISSIONAL",
                    "chs": m_prof["chs_total"],
                }
            )

    payload["equipes"].extend(equipes_map.values())
    return payload


# ---------------------------------------------------------------------------
# Parser ZIP e tratamento seguro de .bck
# ---------------------------------------------------------------------------


def _ler_zip_entry_seguro(zf: zipfile.ZipFile, info: zipfile.ZipInfo, acumulado: int) -> tuple[bytes, int]:
    if info.file_size > MAX_UNCOMPRESSED_ENTRY_BYTES:
        raise CnesArquivoInvalidoError(
            f"O arquivo interno '{info.filename}' excede o limite seguro de descompressão."
        )
    buf = io.BytesIO()
    lidos = 0
    with zf.open(info, "r") as stream:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            lidos += len(chunk)
            if lidos > MAX_UNCOMPRESSED_ENTRY_BYTES or (acumulado + lidos) > MAX_TOTAL_UNCOMPRESSED_BYTES:
                raise CnesArquivoInvalidoError(
                    "Arquivo compactado excede o limite seguro de descompressão (proteção contra zip bomb)."
                )
            buf.write(chunk)
    return buf.getvalue(), acumulado + lidos


def _parsear_zip_cnes(conteudo: bytes, *, codigo_ibge: str = "") -> dict[str, Any]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(conteudo), "r")
    except zipfile.BadZipFile as exc:
        raise CnesArquivoInvalidoError("Arquivo .zip inválido ou corrompido.") from exc

    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise CnesArquivoInvalidoError(
                f"Arquivo .zip contém mais entradas que o limite permitido ({MAX_ZIP_ENTRIES})."
            )

        xml_entries: list[tuple[str, bytes]] = []
        csv_entries: list[tuple[str, bytes]] = []
        acumulado = 0

        for info in infos:
            if info.is_dir():
                continue
            nome = info.filename
            nome_lower = nome.lower()
            if "__macosx" in nome_lower or Path(nome_lower).name.startswith("._"):
                continue

            ext = Path(nome_lower).suffix
            if ext in (".xml", ".csv"):
                raw, acumulado = _ler_zip_entry_seguro(zf, info, acumulado)
                if ext == ".xml":
                    xml_entries.append((nome, raw))
                else:
                    csv_entries.append((nome, raw))
            elif ext == ".txt":
                raw, acumulado = _ler_zip_entry_seguro(zf, info, acumulado)
                if _parece_csv_cnes(raw):
                    csv_entries.append((nome, raw))

        if not xml_entries and not csv_entries:
            raise CnesArquivoInvalidoError(
                "O arquivo .zip não contém arquivos .xml do SCNES nem .csv oficiais do DATASUS."
            )

        payload = _empty_payload()
        for _, raw_xml in xml_entries:
            _merge_payload(payload, _parsear_xml_cnes(raw_xml, codigo_ibge=codigo_ibge))

        if csv_entries:
            _merge_payload(payload, _processar_csvs_datasus(csv_entries, codigo_ibge=codigo_ibge))

        return payload


def _descomprimir_gzip_seguro(conteudo: bytes) -> bytes:
    buf = io.BytesIO()
    lidos = 0
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(conteudo), mode="rb") as gz:
            while True:
                chunk = gz.read(65536)
                if not chunk:
                    break
                lidos += len(chunk)
                if lidos > MAX_UNCOMPRESSED_ENTRY_BYTES:
                    raise CnesArquivoInvalidoError(
                        "Conteúdo GZIP excede o limite seguro de descompressão."
                    )
                buf.write(chunk)
    except CnesArquivoInvalidoError:
        raise
    except (OSError, EOFError, zipfile.BadZipFile) as exc:
        raise CnesArquivoInvalidoError("Arquivo .bck compactado com GZIP está corrompido.") from exc
    return buf.getvalue()


_SCNES_CONSELHO_MAP: dict[str, str] = {
    "15": "CRBM",
    "17": "CRFa",
    "19": "CREF",
    "26": "CRTR",
    "62": "CRESS",
    "66": "COREN",
    "69": "CRF",
    "70": "CREFITO",
    "71": "CRM",
    "72": "CRMV",
    "74": "CRN",
    "75": "CRO",
    "77": "CRP",
}

_SCNES_TIPO_EQUIPE_DESC: dict[str, str] = {
    "70": "70 - Equipe de Saúde da Família (eSF)",
    "71": "71 - Equipe de Atenção Primária (eAP)",
    "72": "72 - Equipe de Saúde Bucal (eSB)",
    "73": "73 - Equipe de Consultório na Rua (eCR)",
    "74": "74 - Equipe de Saúde Prisional (eESP)",
    "76": "76 - Equipe Multiprofissional (eMulti)",
}

_SCNES_SERVICO_DESC: dict[str, str] = {
    "101": "SERVICO DE ATENCAO BASICA / ESTRATEGIA DE SAUDE DA FAMILIA",
    "106": "SERVICO DE APOIO DIAGNOSTICO",
    "111": "SERVICO DE ATENCAO AO PARTO E NASCIMENTO",
    "112": "SERVICO DE ATENCAO AO PRE-NATAL, PARTO E NASCIMENTO",
    "114": "SERVICO DE SAUDE BUCAL",
    "115": "SERVICO DE ATENCAO A SAUDE DA MULHER",
    "119": "SERVICO DE CONTROLE DE TABAGISMO",
    "120": "SERVICO DE ATENCAO FARMACEUTICA",
    "121": "SERVICO DE VIGILANCIA EM SAUDE",
    "126": "SERVICO DE FISIOTERAPIA",
    "135": "SERVICO DE REABILITACAO",
    "145": "SERVICO DE DIAGNOSTICO DE LABORATORIO CLINICO",
    "159": "SERVICO DE ATENCAO PSICOSSOCIAL",
}


def _zlib_decompress_limitado(comp_bytes: bytes, max_bytes: int) -> bytes:
    decomp = zlib.decompressobj()
    out = decomp.decompress(comp_bytes, max_bytes + 1)
    if len(out) > max_bytes:
        raise CnesArquivoInvalidoError(
            "Arquivo .bck SCNES excede o limite seguro de descompressão."
        )
    rest = decomp.flush(max_bytes - len(out) + 1)
    if len(out) + len(rest) > max_bytes:
        raise CnesArquivoInvalidoError(
            "Arquivo .bck SCNES excede o limite seguro de descompressão."
        )
    return out + rest


def _extrair_tabelas_scnes_cn(conteudo: bytes) -> dict[str, list[dict[str, str]]]:
    """Decodifica container nativo de exportação do SCNES (assinatura `*CN` + XMLs DATAPACKET)."""
    pos = conteudo.find(b"*CN", 0, 512)
    if pos < 0:
        raise CnesArquivoInvalidoError("Assinatura *CN não encontrada no arquivo .bck.")
    off = pos + 3
    if off + 8 > len(conteudo):
        raise CnesArquivoInvalidoError("Cabeçalho *CN truncado no arquivo .bck.")

    _val1, num_files = struct.unpack_from("<II", conteudo, off)
    off += 8
    if num_files <= 0 or num_files > 500:
        raise CnesArquivoInvalidoError("Quantidade inválida de tabelas internas no arquivo .bck SCNES.")

    tabelas: dict[str, list[dict[str, str]]] = {}
    total_dec = 0

    for _ in range(num_files):
        if off + 4 > len(conteudo):
            raise CnesArquivoInvalidoError("Estrutura de tabela truncada no arquivo .bck SCNES.")
        name_len = struct.unpack_from("<I", conteudo, off)[0]
        off += 4
        if name_len > 2048 or off + name_len + 8 > len(conteudo):
            raise CnesArquivoInvalidoError("Nome de entrada inválido no arquivo .bck SCNES.")
        name = conteudo[off : off + name_len].decode("latin-1", errors="replace")
        off += name_len + 8  # pula 8 bytes de metadados do registro

        partes: list[bytes] = []
        arq_dec = 0
        while True:
            if off + 4 > len(conteudo):
                raise CnesArquivoInvalidoError("Bloco comprimido truncado no arquivo .bck SCNES.")
            csize = struct.unpack_from("<I", conteudo, off)[0]
            off += 4
            if csize == 0:
                break
            if off + csize > len(conteudo):
                raise CnesArquivoInvalidoError("Payload zlib truncado no arquivo .bck SCNES.")
            bloco = _zlib_decompress_limitado(
                conteudo[off : off + csize],
                MAX_UNCOMPRESSED_ENTRY_BYTES - arq_dec,
            )
            off += csize
            arq_dec += len(bloco)
            total_dec += len(bloco)
            if total_dec > MAX_TOTAL_UNCOMPRESSED_BYTES:
                raise CnesArquivoInvalidoError(
                    "Arquivo .bck SCNES excede o limite total seguro de descompressão."
                )
            partes.append(bloco)

        dec = b"".join(partes)
        short = name.replace("\\", "/").rsplit("/", 1)[-1].lower()
        stripped = dec.lstrip(b"\xef\xbb\xbf \t\r\n")
        if stripped.startswith(b"<?xml") or stripped.startswith(b"<DATAPACKET"):
            cab = stripped[:4096].upper()
            if b"<!DOCTYPE" in cab or b"<!ENTITY" in cab:
                raise CnesArquivoInvalidoError("XML interno do .bck com DOCTYPE/ENTITY não permitido.")
            try:
                root = ET.fromstring(dec)
                tabelas[short] = [dict(r.attrib) for r in root.findall("./ROWDATA/ROW")]
            except Exception as exc:
                raise CnesArquivoInvalidoError(
                    f"Tabela XML interna '{short}' corrompida no arquivo .bck: {exc}"
                ) from exc

    return tabelas


def _parsear_bck_scnes_cn(conteudo: bytes, *, codigo_ibge: str = "") -> dict[str, Any]:
    """Converte as tabelas `lfces*.xml` extraídas de um `.bck` SCNES (`*CN`) no payload padrão."""
    tabelas = _extrair_tabelas_scnes_cn(conteudo)
    ibge6 = _norm_ibge(codigo_ibge)
    payload = _empty_payload()

    estabs = tabelas.get("lfces004.xml", [])
    profs = tabelas.get("lfces018.xml", [])
    lotacoes = tabelas.get("lfces021.xml", [])
    servicos = tabelas.get("lfces032.xml", [])
    equipes = tabelas.get("lfces037.xml", [])
    equipes_profs = tabelas.get("lfces038.xml", [])

    if not estabs and not profs and not servicos and not equipes:
        raise CnesArquivoInvalidoError(
            "O arquivo .bck SCNES não contém tabelas reconhecíveis de estabelecimentos, profissionais ou serviços."
        )

    # Índice de profissionais por PROF_ID e CPF (para cruzar com Diretor Clínico e lotações)
    profs_by_id: dict[str, dict[str, str]] = {}
    profs_by_cpf: dict[str, dict[str, str]] = {}
    for pr in profs:
        pid = _clean_str(pr.get("PROF_ID"))
        cpf = so_digitos(_clean_str(pr.get("CPF_PROF")))
        if pid:
            profs_by_id[pid] = pr
        if cpf:
            profs_by_cpf[cpf] = pr

    # Conselho por (UNIDADE_ID, PROF_ID) / PROF_ID vindo de lfces021
    conselho_por_prof: dict[str, tuple[str, str, str]] = {}
    for lot in lotacoes:
        pid = _clean_str(lot.get("PROF_ID"))
        cid = _clean_str(lot.get("CONSELHOID"))
        reg = _clean_str(lot.get("N_REGISTRO"))
        uf = _clean_str(lot.get("SG_UF_CRM")).upper()[:2]
        tipo = _SCNES_CONSELHO_MAP.get(cid, "")
        if pid and reg and pid not in conselho_por_prof:
            conselho_por_prof[pid] = (tipo or "CRM", uf, reg)

    # 1) Estabelecimentos (lfces004.xml)
    unidade_to_cnes: dict[str, str] = {}
    for u in estabs:
        mun = _norm_ibge(_first(u, "CODMUNGEST", "COD_MUN", "CO_MUNICIPIO_GESTOR"))
        if ibge6 and mun and mun != ibge6:
            continue
        cnes = _norm_cnes(u.get("CNES") or u.get("UNIDADE_ID"), from_codigo_estab=not u.get("CNES"))
        if not cnes:
            continue
        uid_scnes = _clean_str(u.get("UNIDADE_ID"))
        if uid_scnes:
            unidade_to_cnes[uid_scnes] = cnes

        rt_cpf = so_digitos(_clean_str(u.get("CPFDIRETORCLINICO")))
        rt_reg = _clean_str(u.get("REGDIRETORCLINICO"))
        rt_prof = profs_by_cpf.get(rt_cpf) if rt_cpf else None
        rt_nome = _clean_str(rt_prof.get("NOME_PROF"))[:150] if rt_prof else ""
        rt_cns = _limpar_doc_lgpd(rt_prof.get("COD_CNS"), max_len=15) if rt_prof else ""
        rt_conselho = ""
        if rt_prof:
            c_tipo, c_uf, c_reg = conselho_por_prof.get(_clean_str(rt_prof.get("PROF_ID")), ("", "", rt_reg))
            reg_final = c_reg or rt_reg
            if c_tipo and c_uf and reg_final:
                rt_conselho = f"{c_tipo}/{c_uf} {reg_final}"[:50]
            elif reg_final:
                rt_conselho = reg_final[:50]
        elif rt_reg:
            rt_conselho = rt_reg[:50]

        payload["unidades"].append(
            {
                "cnes": cnes,
                "nome": (_clean_str(u.get("NOME_FANTA")) or _clean_str(u.get("R_SOCIAL")) or f"ESTABELECIMENTO {cnes}")[:150],
                "tipo_estabelecimento": _norm_tipo_estab(u.get("TP_UNID_ID")),
                "codigo_ibge": mun or ibge6,
                "cnpj": so_digitos(_clean_str(u.get("CNPJ") or u.get("CNPJ_MANT")))[:14],
                "responsavel_tecnico_nome": rt_nome,
                "responsavel_tecnico_cns": rt_cns,
                "responsavel_tecnico_conselho": rt_conselho,
                "endereco": _clean_str(u.get("LOGRADOURO"))[:200],
                "numero": _clean_str(u.get("NUMERO"))[:20],
                "bairro": _clean_str(u.get("BAIRRO"))[:100],
                "municipio": "",
                "cep": so_digitos(_clean_str(u.get("COD_CEP")))[:8],
                "telefone": _clean_str(u.get("TELEFONE"))[:30],
                "ativo": _norm_ativo(
                    u.get("STATUS"),
                    motivo_desab=u.get("CD_MOTIVO_DESAB"),
                    default=True,
                ),
            }
        )

    def _resolver_cnes_uid(uid_raw: str) -> tuple[str, bool]:
        uid_s = _clean_str(uid_raw)
        if uid_s and uid_s in unidade_to_cnes:
            return unidade_to_cnes[uid_s], True
        if estabs and unidade_to_cnes:
            return "", False
        if len(uid_s) >= 7:
            return _norm_cnes(uid_s[-7:]), True
        return "", False

    # 2) Profissionais + lotações (lfces018.xml + lfces021.xml)
    profs_vistos: set[str] = set()
    for lot in lotacoes:
        cnes_u, ok = _resolver_cnes_uid(lot.get("UNIDADE_ID", ""))
        if not ok:
            continue
        pid = _clean_str(lot.get("PROF_ID"))
        pr = profs_by_id.get(pid, {})
        if pid:
            profs_vistos.add(pid)

        ch_amb = _to_int(lot.get("CG_HORAAMB"))
        ch_hosp = _to_int(lot.get("CGHORAHOSP"))
        ch_out = _to_int(lot.get("CGHORAOUTR"))
        ch_tot = ch_amb + ch_hosp + ch_out
        cid = _clean_str(lot.get("CONSELHOID"))
        c_tipo = _SCNES_CONSELHO_MAP.get(cid, "")
        c_uf = _clean_str(lot.get("SG_UF_CRM")).upper()[:2]
        c_num = _clean_str(lot.get("N_REGISTRO"))[:40]
        crm_fmt = f"{c_tipo}/{c_uf} {c_num}".strip() if (c_tipo and c_uf and c_num) else c_num

        nome_p = _clean_str(pr.get("NOME_PROF"))[:150]
        cns_p = _limpar_doc_lgpd(pr.get("COD_CNS"), max_len=15)
        cpf_p = _limpar_doc_lgpd(pr.get("CPF_PROF"), max_len=11)
        if not (nome_p or cns_p or cpf_p):
            continue

        payload["profissionais"].append(
            {
                "cns": cns_p,
                "cpf": cpf_p,
                "nome": nome_p,
                "crm": crm_fmt[:40],
                "conselho_tipo": c_tipo or "CRM",
                "conselho_uf": c_uf,
                "cbo_codigo": _norm_cbo(lot.get("COD_CBO")),
                "cbo_descricao": "",
                "especialidade": "",
                "vinculo": _clean_str(lot.get("IND_VINC")).upper()[:50],
                "chs_total": ch_tot,
                "chs_ambulatorial": ch_amb,
                "chs_hospitalar": ch_hosp,
                "chs_outros": ch_out,
                "telefone": _clean_str(pr.get("TELEFONE"))[:30],
                "email": _clean_str(pr.get("NO_EMAIL"))[:120],
                "cnes_unidade": cnes_u,
                "ativo": _norm_ativo(lot.get("STATUS") or pr.get("STATUS"), default=True),
            }
        )

    # Profissionais sem lotação ativa em lfces021
    for pid, pr in profs_by_id.items():
        if pid in profs_vistos:
            continue
        mun_p = _norm_ibge(_first(pr, "COD_MUN_RES", "COD_MUN"))
        if ibge6 and mun_p and mun_p != ibge6:
            continue
        nome_p = _clean_str(pr.get("NOME_PROF"))[:150]
        cns_p = _limpar_doc_lgpd(pr.get("COD_CNS"), max_len=15)
        cpf_p = _limpar_doc_lgpd(pr.get("CPF_PROF"), max_len=11)
        if not (nome_p or cns_p or cpf_p):
            continue
        payload["profissionais"].append(
            {
                "cns": cns_p,
                "cpf": cpf_p,
                "nome": nome_p,
                "crm": "",
                "conselho_tipo": "CRM",
                "conselho_uf": "",
                "cbo_codigo": "",
                "cbo_descricao": "",
                "especialidade": "",
                "vinculo": "",
                "chs_total": 0,
                "chs_ambulatorial": 0,
                "chs_hospitalar": 0,
                "chs_outros": 0,
                "telefone": _clean_str(pr.get("TELEFONE"))[:30],
                "email": _clean_str(pr.get("NO_EMAIL"))[:120],
                "cnes_unidade": "",
                "ativo": _norm_ativo(pr.get("STATUS"), default=True),
            }
        )

    # 3) Serviços Especializados (lfces032.xml)
    for srv in servicos:
        cnes_u, ok = _resolver_cnes_uid(srv.get("UNIDADE_ID", ""))
        if not ok:
            continue
        cod_s = _clean_str(srv.get("CODSERVICO"))[:10]
        if not cod_s:
            continue
        if cod_s.isdigit() and len(cod_s) < 3:
            cod_s = cod_s.zfill(3)
        cod_c = _clean_str(srv.get("COD_CLASS"))[:10]
        if cod_c.isdigit() and len(cod_c) < 3:
            cod_c = cod_c.zfill(3)

        caract = _norm_caracteristica(srv.get("COD_CARACT"))
        terc_raw = _clean_str(srv.get("CNPJCPF"))
        cnes_terc = _norm_cnes(terc_raw) if (terc_raw and so_digitos(terc_raw) and len(so_digitos(terc_raw)) <= 7) else ""

        payload["servicos"].append(
            {
                "cnes_unidade": cnes_u,
                "servico_codigo": cod_s,
                "servico_descricao": _SCNES_SERVICO_DESC.get(cod_s, ""),
                "classificacao_codigo": cod_c,
                "classificacao_descricao": "",
                "caracteristica": caract,
                "cnes_terceiro": cnes_terc,
                "ativo": _norm_ativo(srv.get("STATUS") or srv.get("ST_ATIVO_SN"), default=True),
            }
        )

    # 4) Equipes INE (lfces037.xml) + Membros (lfces038.xml)
    membros_por_seq: dict[str, list[dict[str, Any]]] = {}
    for ep in equipes_profs:
        seq = _clean_str(ep.get("SEQ_EQUIPE"))
        pid = _clean_str(ep.get("PROF_ID"))
        if not seq or not pid:
            continue
        if _clean_str(ep.get("DT_DESLIGAMENTO")):
            continue
        pr = profs_by_id.get(pid, {})
        membros_por_seq.setdefault(seq, []).append(
            {
                "cns": _limpar_doc_lgpd(pr.get("COD_CNS"), max_len=15),
                "cpf": _limpar_doc_lgpd(pr.get("CPF_PROF"), max_len=11),
                "nome": _clean_str(pr.get("NOME_PROF"))[:150],
                "cbo_codigo": _norm_cbo(ep.get("COD_CBO")),
                "funcao": "PROFISSIONAL",
                "chs": 40,
            }
        )

    for eq in equipes:
        mun_eq = _norm_ibge(eq.get("COD_MUN"))
        if ibge6 and mun_eq and mun_eq != ibge6:
            continue
        cnes_u, ok = _resolver_cnes_uid(eq.get("UNIDADE_ID", ""))
        if not ok:
            continue
        ine_dig = so_digitos(_clean_str(eq.get("CO_EQUIPE") or eq.get("SEQ_EQUIPE")))[:10]
        if not ine_dig or set(ine_dig) == {"0"}:
            continue
        ine = ine_dig.zfill(10)
        tp_eq = _clean_str(eq.get("TP_EQUIPE"))
        seq_eq = _clean_str(eq.get("SEQ_EQUIPE"))
        payload["equipes"].append(
            {
                "ine": ine,
                "cnes_unidade": cnes_u,
                "nome_equipe": (_clean_str(eq.get("NM_REFERENCIA")) or f"EQUIPE {ine}")[:150],
                "tipo_equipe": _SCNES_TIPO_EQUIPE_DESC.get(tp_eq, tp_eq)[:100],
                "area": _clean_str(eq.get("COD_AREA"))[:50],
                "ativo": _norm_ativo(None, dt_desativacao=eq.get("DT_DESATIVACAO"), default=True),
                "profissionais": membros_por_seq.get(seq_eq, []),
            }
        )

    return payload


def _parsear_bck_cnes(filename: str, conteudo: bytes, *, codigo_ibge: str = "") -> dict[str, Any]:
    # 0) Container nativo de exportação do SCNES (*CN com XMLs DATAPACKET em zlib)
    if conteudo.find(b"*CN", 0, 512) != -1:
        return _parsear_bck_scnes_cn(conteudo, codigo_ibge=codigo_ibge)

    # 1) ZIP renomeado para .bck
    if conteudo.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        return _parsear_zip_cnes(conteudo, codigo_ibge=codigo_ibge)

    # 2) GZIP renomeado para .bck
    if conteudo.startswith(b"\x1f\x8b"):
        descomprimido = _descomprimir_gzip_seguro(conteudo)
        if not descomprimido:
            raise CnesArquivoInvalidoError("Arquivo .bck GZIP está vazio após descompressão.")
        if descomprimido.startswith((b"PK\x03\x04", b"PK\x05\x06")):
            return _parsear_zip_cnes(descomprimido, codigo_ibge=codigo_ibge)
        stripped = descomprimido.lstrip(b"\xef\xbb\xbf \t\r\n")
        if stripped.startswith(b"<?xml") or re.match(rb"^<[A-Za-z_]", stripped):
            return _parsear_xml_cnes(descomprimido, codigo_ibge=codigo_ibge)
        if _parece_csv_cnes(descomprimido):
            return _processar_csvs_datasus([(filename, descomprimido)], codigo_ibge=codigo_ibge)
        raise CnesArquivoInvalidoError(
            "Conteúdo interno do arquivo .bck não é um XML ou CSV reconhecível do CNES."
        )

    # 3) XML ou CSV renomeado para .bck
    stripped = conteudo.lstrip(b"\xef\xbb\xbf \t\r\n")
    if stripped.startswith(b"<?xml") or re.match(rb"^<[A-Za-z_]", stripped):
        return _parsear_xml_cnes(conteudo, codigo_ibge=codigo_ibge)
    if _parece_csv_cnes(conteudo):
        return _processar_csvs_datasus([(filename, conteudo)], codigo_ibge=codigo_ibge)

    # 4) Backup binário legado Firebird (gbak) ou binário não suportado
    # Verifica existência do utilitário `gbak`, mas não executa restauração sem servidor Firebird.
    _ = shutil.which("gbak")
    raise CnesUnsupportedBckError(MSG_BCK_FIREBIRD_UNSUPPORTED)


def parsear_arquivo_cnes(
    filename: str,
    conteudo: bytes,
    *,
    codigo_ibge: str = "",
) -> tuple[dict[str, Any], str]:
    """Parseia arquivo local `.zip`, `.xml` ou `.bck` retornando `(payload, origem)`."""
    if not conteudo:
        raise CnesArquivoInvalidoError("O arquivo enviado está vazio.")
    if len(conteudo) > MAX_CNES_UPLOAD_BYTES:
        raise CnesArquivoInvalidoError("O arquivo excede o limite máximo permitido de 150 MB.")

    ext = Path((filename or "").strip()).suffix.lower()
    if ext == ".zip":
        return _parsear_zip_cnes(conteudo, codigo_ibge=codigo_ibge), "arquivo_zip"
    if ext == ".xml":
        return _parsear_xml_cnes(conteudo, codigo_ibge=codigo_ibge), "arquivo_xml"
    if ext == ".bck":
        return _parsear_bck_cnes(filename, conteudo, codigo_ibge=codigo_ibge), "arquivo_bck"

    raise CnesArquivoInvalidoError(
        "Extensão de arquivo não suportada. Envie um arquivo .zip, .xml ou .bck."
    )
