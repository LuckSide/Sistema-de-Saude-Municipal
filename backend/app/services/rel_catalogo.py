"""Catálogo oficial de termos do REL (IG REL RNDS v1.0.0).

Extraído do pacote oficial ``br.gov.saude.rel.fhir#1.0.0`` e usado tanto para
validar no salvamento (telas/API) quanto na montagem do Bundle
(``rnds_service.build_bundle_rel``) — impede que códigos fora dos ValueSets do
IG cheguem ao RNDS.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

_CATALOGO_PATH = Path(__file__).resolve().parents[1] / "data" / "rel" / "rel_catalogo.json"

SISTEMA_RESULTADO_QUALITATIVO = (
    "http://www.saude.gov.br/fhir/r4/CodeSystem/BRResultadoQualitativoExame"
)
SISTEMA_AMOSTRA_GAL = (
    "http://www.saude.gov.br/fhir/r4/CodeSystem/BRTipoAmostraGAL"
)
SISTEMA_AMOSTRA_V2 = "http://terminology.hl7.org/CodeSystem/v2-0487"
SISTEMA_PATOGENO = (
    "http://www.saude.gov.br/fhir/r4/CodeSystem/BRTerminologiaPatogeno"
)
SISTEMA_CID10 = "http://www.saude.gov.br/fhir/r4/CodeSystem/BRCID10"


@lru_cache(maxsize=1)
def _dados() -> dict[str, Any]:
    return json.loads(_CATALOGO_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _mapas() -> dict[str, Any]:
    d = _dados()
    cids = {c["codigo"]: c["descricao"] for c in d["cids"]}
    loinc = {c["codigo"]: c["descricao"] for c in d["loinc"]}
    gal = {c["codigo"]: c["descricao"] for c in d["gal"]}
    subgrupos = {c["codigo"]: c["descricao"] for c in d["subgrupos"]}
    patogenos = {c["codigo"]: c["descricao"] for c in d["patogenos"]}
    amostras = {(a["sistema"], a["codigo"]): a["descricao"] for a in d["amostras"]}
    qual: dict[tuple[str, str], str] = {}
    qual_sistemas: list[dict[str, Any]] = []
    for sistema in d["resultados_qualitativos"]:
        conceitos = []
        for c in sistema["conceitos"]:
            qual[(sistema["sistema"], c["codigo"])] = c["descricao"]
            conceitos.append({"codigo": c["codigo"], "descricao": c["descricao"]})
        qual_sistemas.append(
            {
                "sistema": sistema["sistema"],
                "nome": sistema["nome"],
                "conceitos": conceitos,
            }
        )
    interpretacoes = [
        c
        for s in d["resultados_qualitativos"]
        if s["sistema"] == SISTEMA_RESULTADO_QUALITATIVO
        for c in s["conceitos"]
    ]
    return {
        "cids": cids,
        "loinc": loinc,
        "gal": gal,
        "subgrupos": subgrupos,
        "patogenos": patogenos,
        "amostras": amostras,
        "qual": qual,
        "qual_sistemas": qual_sistemas,
        "interpretacoes": {c["codigo"]: c["descricao"] for c in interpretacoes},
        "interpretacao_lista": interpretacoes,
        "urls": d["urls"],
    }


def catalogo_publico() -> dict[str, Any]:
    """Listas para os seletores das telas de REL."""
    d = _dados()
    m = _mapas()
    return {
        "cids": d["cids"],
        "loinc": d["loinc"],
        "gal": d["gal"],
        "subgrupos": d["subgrupos"],
        "patogenos": d["patogenos"],
        "amostras": d["amostras"],
        "resultados_qualitativos": m["qual_sistemas"],
        "interpretacoes": m["interpretacao_lista"],
        "urls": d["urls"],
    }


def normalizar_cid(codigo: str | None) -> str:
    return "".join(ch for ch in (codigo or "").strip().upper() if ch.isalnum())


def normalizar_codigo_exame(codigo: str | None) -> str:
    return (codigo or "").strip().upper().replace(" ", "")


def descricao_cid(codigo: str) -> str:
    return _mapas()["cids"].get(normalizar_cid(codigo), "")


def cid_valido(codigo: str) -> bool:
    return normalizar_cid(codigo) in _mapas()["cids"]


def loinc_valido(codigo: str) -> bool:
    return normalizar_codigo_exame(codigo) in _mapas()["loinc"]


def gal_valido(codigo: str) -> bool:
    return normalizar_codigo_exame(codigo) in _mapas()["gal"]


def subgrupo_valido(codigo: str) -> bool:
    return (codigo or "").strip() in _mapas()["subgrupos"]


def patogeno_valido(codigo: str) -> bool:
    return (codigo or "").strip() in _mapas()["patogenos"]


def amostra_valida(sistema: str, codigo: str) -> bool:
    return ((sistema or "").strip(), (codigo or "").strip()) in _mapas()["amostras"]


def resultado_qualitativo_valido(sistema: str, codigo: str) -> bool:
    return ((sistema or "").strip(), (codigo or "").strip()) in _mapas()["qual"]


def interpretacao_valida(sistema: str, codigo: str) -> bool:
    sis = (sistema or "").strip()
    if sis and sis != SISTEMA_RESULTADO_QUALITATIVO:
        return False
    return (codigo or "").strip() in _mapas()["interpretacoes"]


def descricao_exame(loinc: str, gal: str) -> str:
    m = _mapas()
    return m["loinc"].get(normalizar_codigo_exame(loinc), "") or m["gal"].get(
        normalizar_codigo_exame(gal), ""
    )
