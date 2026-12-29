#!/usr/bin/env python3
"""Apaga com segurança procedimentos inativos duplicados e sem referências.

Critérios (todos obrigatórios):
- ``tfd_procedimentos.ativo = false``;
- existe procedimento ATIVO com o mesmo código e o mesmo tipo de fila;
- o nome normalizado (sem acentos/caixa e sem prefixo de código) é o mesmo do ativo;
- o código/nome não aparece em nenhuma referência operacional conhecida:
  fila TFD, faturamento, destinos, agenda/produção profissional, FPO de
  laboratório, APAC ou regras de tipos de fila;
- existe um código não vazio.

Por padrão apenas simula. Use ``--aplicar`` para apagar de verdade.
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from pathlib import Path

if "__file__" in globals() and Path(__file__).name not in ("<stdin>", "-"):
    ROOT = Path(__file__).resolve().parent.parent
else:
    ROOT = Path("/code")
for _p in (ROOT, ROOT / "backend"):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from sqlalchemy import inspect, text
from sqlmodel import Session, select

from app.models.tfd import ProcedimentoCatalogo


REFERENCIAS = [
    (
        "tfd_exames_fila",
        "SELECT 1 FROM tfd_exames_fila WHERE codigo_procedimento = :codigo "
        "OR upper(coalesce(exame, '')) LIKE :nome_like LIMIT 1",
    ),
    (
        "tfd_faturamento",
        "SELECT 1 FROM tfd_faturamento WHERE codigo_sigtap = :codigo "
        "OR upper(coalesce(procedimento, '')) LIKE :nome_like LIMIT 1",
    ),
    (
        "tfd_destinos",
        "SELECT 1 FROM tfd_destinos WHERE procedimento_sigtap = :codigo LIMIT 1",
    ),
    (
        "agendamentos_profissionais",
        "SELECT 1 FROM agendamentos_profissionais WHERE procedimento_codigo = :codigo LIMIT 1",
    ),
    (
        "producoes_ambulatoriais",
        "SELECT 1 FROM producoes_ambulatoriais WHERE procedimento_codigo = :codigo LIMIT 1",
    ),
    (
        "lab_fpo_itens",
        "SELECT 1 FROM lab_fpo_itens WHERE codigo_procedimento = :codigo LIMIT 1",
    ),
    (
        "apac_solicitacoes",
        "SELECT 1 FROM apac_solicitacoes WHERE procedimento_principal_codigo = :codigo LIMIT 1",
    ),
    (
        "tfd_tipos_fila",
        "SELECT 1 FROM tfd_tipos_fila WHERE procedimentos_vinculados <> '' "
        "AND procedimentos_vinculados LIKE :codigo_like LIMIT 1",
    ),
]


def _normalizar_nome(texto: str | None, codigo: str | None = None) -> str:
    """Remove acentos, caixa e prefixo de código para comparar procedimentos."""
    s = str(texto or "").strip()
    cod = str(codigo or "").strip()
    if cod:
        s = re.sub(
            r"^\s*" + re.escape(cod) + r"\s*[-·./]\s*",
            "",
            s,
            flags=re.IGNORECASE,
        )
    sem_acento = unicodedata.normalize("NFKD", s)
    sem_acento = "".join(c for c in sem_acento if not unicodedata.combining(c))
    sem_acento = re.sub(r"[-/]+", " ", sem_acento)
    return re.sub(r"\s+", " ", sem_acento).strip().upper()


def _tipo_norm(valor: str | None) -> str:
    return _normalizar_nome(valor)


def _chave_duplicata(p: ProcedimentoCatalogo) -> tuple[str, str] | None:
    codigo = (p.codigo or "").strip().upper()
    if not codigo:
        return None
    return codigo, _tipo_norm(p.tipo_fila)


def _referencias_existentes(
    db: Session,
    codigo: str,
    nome: str,
) -> list[str]:
    bind = db.get_bind()
    tabelas = set(inspect(bind).get_table_names())
    codigo_norm = (codigo or "").strip()
    nome_like = f"%{str(nome or '').strip().upper()}%"
    params = {
        "codigo": codigo_norm,
        "codigo_like": f"%{codigo_norm}%",
        "nome_like": nome_like,
    }
    encontradas: list[str] = []
    for tabela, sql in REFERENCIAS:
        if tabela not in tabelas:
            continue
        if db.execute(text(sql), params).first():
            encontradas.append(tabela)
    return encontradas


def planejar_limpeza(db: Session) -> dict:
    """Identifica duplicados seguros sem alterar o banco."""
    todos = list(db.exec(select(ProcedimentoCatalogo)).all())
    ativos: dict[tuple[str, str], list[ProcedimentoCatalogo]] = {}
    for p in todos:
        if not p.ativo:
            continue
        chave = _chave_duplicata(p)
        if chave:
            ativos.setdefault(chave, []).append(p)

    resumo = {
        "total": len(todos),
        "ativos": sum(1 for p in todos if p.ativo),
        "inativos": sum(1 for p in todos if not p.ativo),
        "inativos_com_duplicata_ativa": 0,
        "elegiveis": [],
        "com_referencia": [],
        "sem_nome_equivalente": [],
        "sem_codigo": [],
    }

    for p in todos:
        if p.ativo:
            continue
        if not (p.codigo or "").strip():
            resumo["sem_codigo"].append(p)
            continue
        chave = _chave_duplicata(p)
        candidatos_ativos = ativos.get(chave, []) if chave else []
        if not candidatos_ativos:
            continue
        resumo["inativos_com_duplicata_ativa"] += 1
        nome_norm = _normalizar_nome(p.nome, p.codigo)
        equivalente = any(
            _normalizar_nome(a.nome, a.codigo) == nome_norm for a in candidatos_ativos
        )
        if not equivalente:
            resumo["sem_nome_equivalente"].append(p)
            continue
        refs = _referencias_existentes(db, p.codigo or "", p.nome or "")
        if refs:
            resumo["com_referencia"].append((p, refs))
            continue
        resumo["elegiveis"].append(p)

    return resumo


def executar_limpeza(db: Session, aplicar: bool = False) -> dict:
    """Executa (ou simula) a limpeza. Retorna o resumo e os ids apagados."""
    resumo = planejar_limpeza(db)
    ids = []
    if aplicar:
        for p in resumo["elegiveis"]:
            if p.id is not None:
                ids.append(int(p.id))
            db.delete(p)
        db.commit()
    resumo["ids_apagados"] = ids
    return resumo


def _fmt_proc(p: ProcedimentoCatalogo) -> str:
    return f"id={p.id} | {p.codigo} | {p.tipo_fila} | {p.nome}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--aplicar", action="store_true", help="apaga os duplicados elegíveis")
    args = parser.parse_args()

    from app.db.session import engine

    with Session(engine) as db:
        resumo = executar_limpeza(db, aplicar=args.aplicar)

    print(f"Catálogo: {resumo['total']} registro(s) · {resumo['ativos']} ativo(s) · {resumo['inativos']} inativo(s)")
    print(f"Inativos com ativo de mesmo código/tipo: {resumo['inativos_com_duplicata_ativa']}")
    print(f"  - sem nome equivalente (mantidos): {len(resumo['sem_nome_equivalente'])}")
    print(f"  - com referência operacional (mantidos): {len(resumo['com_referencia'])}")
    print(f"  - sem referências (elegíveis): {len(resumo['elegiveis'])}")
    if resumo["sem_codigo"]:
        print(f"Inativos sem código (mantidos): {len(resumo['sem_codigo'])}")
    if resumo["elegiveis"]:
        print("Elegíveis:")
        for p in resumo["elegiveis"][:100]:
            print(f"  {_fmt_proc(p)}")
        if len(resumo["elegiveis"]) > 100:
            print(f"  ... e mais {len(resumo['elegiveis']) - 100}")
    if resumo["com_referencia"]:
        print("Mantidos por referência (amostra):")
        for p, refs in resumo["com_referencia"][:20]:
            print(f"  {_fmt_proc(p)} -> {', '.join(refs)}")
    if resumo["sem_nome_equivalente"]:
        print("Mantidos por nome divergente:")
        for p in resumo["sem_nome_equivalente"][:20]:
            print(f"  {_fmt_proc(p)}")
    if args.aplicar:
        print(f"APLICADO: {len(resumo['ids_apagados'])} registro(s) apagado(s).")
    else:
        print("SIMULAÇÃO concluída; nada foi apagado. Use --aplicar para efetivar.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
