#!/usr/bin/env python3
"""Corrige nomes de procedimentos SIGTAP truncados no catálogo.

A carga do SIA/BDSIA usa descrição de 60 caracteres. Quando ela roda depois da
Tabela Unificada oficial, pode substituir nomes completos por versões cortadas
(ex.: "... DA SiFILIS PARA POPULAC"). Este script relê a Tabela Unificada
oficial do DATASUS e restaura o nome completo apenas no campo ``descricao``.

Uso (dentro do container da API, em /code):

    python scripts/corrigir_descricoes_sigtap.py            # simulação
    python scripts/corrigir_descricoes_sigtap.py --aplicar  # grava

O script é idempotente: se os nomes já estão completos, não altera nada.
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import sys
import unicodedata
import zipfile
from pathlib import Path

if "__file__" in globals() and Path(__file__).name not in ("<stdin>", "-"):
    ROOT = Path(__file__).resolve().parent.parent
else:
    ROOT = Path("/code")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlmodel import Session, select  # noqa: E402

from app.db.session import engine  # noqa: E402
from app.models.lab_exames import SigtapProcedimento  # noqa: E402
from app.models.tfd import ProcedimentoCatalogo  # noqa: E402
from app.services.sigtap_sync import baixar_tabela_unificada_datasus  # noqa: E402

try:  # disponível após o deploy que acompanha este script
    from app.services.sigtap_descricoes import preservar_descricao_completa  # noqa: E402
except ImportError:  # permite rodar a correção antes do deploy

    def preservar_descricao_completa(atual: str | None, nova: str | None) -> str:
        def _peso(texto: str) -> tuple[int, int]:
            return (len(texto), sum(1 for c in texto if ord(c) > 127))

        a = (atual or "").strip()
        n = (nova or "").strip()
        if not n:
            return a
        if not a:
            return n
        if a == n:
            return a
        ba = _base(a)
        bn = _base(n)
        if ba == bn or ba.startswith(bn) or bn.startswith(ba):
            return n if _peso(n) > _peso(a) else a
        return n


VIVVER_CSV = ROOT / "app" / "data" / "vivver" / "procedimentos.csv"


def _base(texto: str) -> str:
    s = unicodedata.normalize("NFD", (texto or "").upper())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", s).strip()


def carregar_oficiais(zip_bytes: bytes) -> dict[str, str]:
    """Lê ``tb_procedimento.txt`` do pacote oficial (layout DATASUS)."""
    zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    raw = zf.read("tb_procedimento.txt").decode("latin-1", "ignore")
    nomes: dict[str, str] = {}
    for line in raw.splitlines():
        if len(line) < 260:
            continue
        codigo = line[0:10].strip()
        if not re.fullmatch(r"\d{10}", codigo):
            continue
        nome = line[10:260].strip()
        if nome:
            nomes[codigo] = nome
    return nomes


def carregar_vivver(caminho: Path = VIVVER_CSV) -> dict[str, str]:
    """Nomes completos do contrato local, usados só para códigos fora da Tabela Unificada."""
    nomes: dict[str, str] = {}
    if not caminho.exists():
        return nomes
    with caminho.open(encoding="utf-8-sig", newline="") as fh:
        for linha in csv.reader(fh):
            if len(linha) < 4:
                continue
            codigo = linha[2].strip()
            nome = linha[3].strip()
            if not codigo or not nome:
                continue
            if len(nome) > len(nomes.get(codigo, "")):
                nomes[codigo] = nome
    return nomes


def corrigir(
    db: Session,
    oficiais: dict[str, str],
    vivver: dict[str, str],
    aplicar: bool,
) -> dict:
    stats = {
        "total": 0,
        "oficiais": 0,
        "contrato_local": 0,
        "sem_fonte": 0,
        "alterados": 0,
        "ignorados_manuais": 0,
        "exemplos": [],
    }
    rows = db.exec(select(SigtapProcedimento)).all()
    stats["total"] = len(rows)

    for row in rows:
        codigo = (row.codigo or "").strip()
        atual = (row.descricao or "").strip()
        if not codigo:
            continue

        oficial = oficiais.get(codigo)
        if oficial:
            if getattr(row, "origem_manual", False):
                stats["ignorados_manuais"] += 1
                continue
            escolhida = preservar_descricao_completa(atual, oficial)
            origem = "oficial"
            stats["oficiais"] += 1
        else:
            local = vivver.get(codigo)
            if not local:
                stats["sem_fonte"] += 1
                continue
            escolhida = preservar_descricao_completa(atual, local)
            origem = "contrato_local"
            stats["contrato_local"] += 1

        if escolhida == atual:
            continue

        stats["alterados"] += 1
        if len(stats["exemplos"]) < 20:
            stats["exemplos"].append((codigo, atual, escolhida, origem))
        if aplicar:
            row.descricao = escolhida
            db.add(row)

    if aplicar:
        db.commit()
    return stats


def corrigir_catalogo(
    db: Session,
    oficiais: dict[str, str],
    aplicar: bool,
) -> dict:
    """Restaura nomes cortados no catálogo local (tfd_procedimentos).

    Só atua quando o nome tem exatamente 60 caracteres e é um prefixo do nome
    oficial completo. Nomes curtos escolhidos manualmente não são expandidos.
    """
    stats = {"total": 0, "alterados": 0, "exemplos": []}
    rows = db.exec(select(ProcedimentoCatalogo)).all()
    stats["total"] = len(rows)
    for row in rows:
        codigo = (row.codigo or "").strip()
        atual = (row.nome or "").strip()
        oficial = oficiais.get(codigo)
        # 59/60 caracteres indicam corte pelo campo do conector que gerou o
        # catálogo (o 60º caractere pode ter sido apenas um espaço removido).
        if not oficial or len(atual) < 58 or len(oficial) <= len(atual):
            continue
        if not _base(oficial).startswith(_base(atual)):
            continue
        stats["alterados"] += 1
        if len(stats["exemplos"]) < 20:
            stats["exemplos"].append((codigo, atual, oficial))
        if aplicar:
            row.nome = oficial
            db.add(row)
    if aplicar:
        db.commit()
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Restaura nomes completos de procedimentos SIGTAP.")
    parser.add_argument("--aplicar", action="store_true", help="grava as correções (padrão: simulação)")
    parser.add_argument("--zip", dest="zip_path", help="pacote TabelaUnificada_*.zip local")
    args = parser.parse_args()

    if args.zip_path:
        zip_bytes = Path(args.zip_path).read_bytes()
        origem_zip = args.zip_path
    else:
        pacote = baixar_tabela_unificada_datasus()
        if not pacote:
            print("[ERRO] Não foi possível baixar a Tabela Unificada oficial do DATASUS.")
            return 1
        competencia, nome_arquivo, zip_bytes = pacote
        origem_zip = f"{competencia} · {nome_arquivo}"
        print(f"[INFO] Pacote oficial: {origem_zip} ({len(zip_bytes)} bytes)")

    oficiais = carregar_oficiais(zip_bytes)
    vivver = carregar_vivver()
    print(f"[INFO] Procedimentos oficiais no pacote: {len(oficiais)}")
    print(f"[INFO] Nomes locais no contrato: {len(vivver)}")

    with Session(engine) as db:
        stats = corrigir(db, oficiais, vivver, aplicar=args.aplicar)
        stats_cat = corrigir_catalogo(db, oficiais, aplicar=args.aplicar)

    print(f"[INFO] Registros no catálogo SIGTAP: {stats['total']}")
    print(f"[INFO] Com nome oficial: {stats['oficiais']} · com nome de contrato: {stats['contrato_local']}")
    print(f"[INFO] Ignorados por edição manual: {stats['ignorados_manuais']} · sem fonte: {stats['sem_fonte']}")
    rotulo = "Nomes alterados" if args.aplicar else "Nomes que seriam alterados"
    print(f"[{'OK' if args.aplicar else 'SIMULAÇÃO'}] {rotulo}: {stats['alterados']}")
    for codigo, antes, depois, origem in stats["exemplos"]:
        print(f"  {codigo} [{origem}]")
        print(f"    antes:  {antes}")
        print(f"    depois: {depois}")
    rotulo_cat = "corrigidos" if args.aplicar else "a corrigir"
    print(
        f"[INFO] Catálogo local de procedimentos: {stats_cat['total']} registros · "
        f"nomes cortados {rotulo_cat}: {stats_cat['alterados']}"
    )
    for codigo, antes, depois in stats_cat["exemplos"]:
        print(f"  catálogo {codigo}")
        print(f"    antes:  {antes}")
        print(f"    depois: {depois}")
    if not args.aplicar:
        print("[INFO] Nada foi gravado. Rode com --aplicar para efetivar.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
