"""Reconciliação das filas importadas do Vivver (tfd_exames_fila).

Idempotente e dry-run por padrão: sem --apply, nenhuma alteração é persistida
(a sessão sofre rollback ao final). Com --apply, aplica em transação única.

Correções (nesta ordem):
1. codigo_solicitacao_origem pela chave (CPF, código do procedimento, data do
   pedido) do arquivo 10_... do Vivver; fallback (nome normalizado, código, data).
2. Backfill de fila_id por nome normalizado de tipo_fila + canonicalização de
   tipo_fila pelo nome do catálogo tfd_tipos_fila.
3. Fallback de CBO executante pelo catálogo tfd_procedimentos (código ativo).
4. Saneamento de `especialidade` (== tipo_fila -> nome_especialidade).
5. numero_pedido duplicado: mantém o menor id, regenera os demais.
6. Lançamentos de pacientes de teste: ativo=False (soft-delete).
7. Duplicados na fila (chave segura paciente+exame+especialidade+data):
   mantém o menor id aguardando, demais ativo=False. Nunca DELETE físico.

Uso:
    python backend/scripts/reconciliar_filas_vivver.py                # dry-run
    python backend/scripts/reconciliar_filas_vivver.py --apply        # aplica
    python backend/scripts/reconciliar_filas_vivver.py --vivver-dir /path

O relatório é agregado (sem CPF/CNS/nome em massa).
"""

import argparse
import csv
import glob
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlmodel import Session, select  # noqa: E402

from app.db.session import engine, init_db  # noqa: E402
from app.models.tfd import ExameFila, Paciente, ProcedimentoCatalogo, TipoFila  # noqa: E402
from app.services.geradores import gerar_numero_pedido_aleatorio  # noqa: E402

DELIM = "¦"


def _norm(txt: str | None) -> str:
    nfkd = unicodedata.normalize("NFKD", (txt or "").strip())
    sem = "".join(c for c in nfkd if not unicodedata.combining(c))
    return " ".join(sem.upper().split())


def _dig(txt: str | None) -> str:
    return "".join(c for c in (txt or "") if c.isdigit())


def _data_iso(txt: str | None) -> str:
    s = (txt or "").strip()
    for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:19] if "%H" in fmt else s[:10], fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def montar_mapa_origem(vivver_dir: str) -> tuple[dict, dict, dict]:
    """(cpf,cod,data)->solicitacao e (nome,cod,data)->solicitacao, só FIE."""
    arquivos = sorted(glob.glob(str(Path(vivver_dir) / "10_Demanda_Reprimida_Servico_Web.DADOS_*.csv")))
    if not arquivos:
        raise FileNotFoundError(f"Nenhum arquivo 10_Demanda_Reprimida_Servico_Web.DADOS_*.csv em {vivver_dir}")
    mapa_cpf: dict[tuple[str, str, str], str] = {}
    mapa_nome: dict[tuple[str, str, str], str] = {}
    fieldnames: list[str] | None = None
    linhas_fie = 0
    for arq in arquivos:
        raw = Path(arq).read_bytes()
        try:
            texto = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            texto = raw.decode("latin-1")
        linhas = [ln for ln in texto.splitlines() if ln.strip()]
        if not linhas:
            continue
        cabeca = linhas[0].split(DELIM)
        if fieldnames is None or "codigo_solicitacao" in [_norm(c) for c in cabeca]:
            # Primeiro arquivo (ou qualquer um com cabeçalho reconhecível).
            if _norm(cabeca[0]) == "CODIGO_SOLICITACAO":
                fieldnames = [c.strip() for c in cabeca]
                reader = csv.DictReader(linhas, delimiter=DELIM)
            else:
                reader = csv.DictReader(linhas, fieldnames=fieldnames, delimiter=DELIM)
        else:
            reader = csv.DictReader(linhas, fieldnames=fieldnames, delimiter=DELIM)
        for row in reader:
            if (row.get("status") or "").strip().upper() != "FIE":
                continue
            cod_sol = (row.get("codigo_solicitacao") or "").strip()
            cod_proc = _dig(row.get("codigo_procedimento") or "")
            dt = _data_iso(row.get("data_solicitacao") or "")
            if not cod_sol or not cod_proc or not dt:
                continue
            linhas_fie += 1
            cpf = _dig(row.get("cpf") or "")
            if cpf:
                mapa_cpf.setdefault((cpf, cod_proc, dt), cod_sol)
            nome = _norm(row.get("nome_paciente") or "")
            if nome:
                mapa_nome.setdefault((nome, cod_proc, dt), cod_sol)
    return mapa_cpf, mapa_nome, {"arquivos_vivver": len(arquivos), "linhas_fie_lidas": linhas_fie}


def _contar_fila(itens: list[ExameFila]) -> dict[str, int]:
    return dict(Counter((e.tipo_fila or "(sem tipo)") for e in itens if e.ativo and e.status == "aguardando"))


def reconciliar(db: Session, mapa_cpf: dict, mapa_nome: dict) -> dict:
    """Aplica as correções nas instâncias carregadas (commit fica a cargo do
    chamador; em dry-run o chamador faz rollback). Retorna estatísticas."""
    stats: Counter = Counter()
    todos = list(db.exec(select(ExameFila)).all())
    pacs = {p.id: p for p in db.exec(select(Paciente)).all() if p.id}
    tipos = list(db.exec(select(TipoFila)).all())
    tipo_por_norm = {_norm(t.nome): t for t in tipos if (t.nome or "").strip()}
    cat_por_cod: dict[str, list[ProcedimentoCatalogo]] = defaultdict(list)
    for proc in db.exec(select(ProcedimentoCatalogo).where(ProcedimentoCatalogo.ativo == True)).all():  # noqa: E712
        if (proc.codigo_especialidade or "").strip():
            cat_por_cod[_dig(proc.codigo)].append(proc)

    fila_antes = _contar_fila(todos)
    stats["total_lancamentos"] = len(todos)

    # 1) Número da solicitação de origem (Vivver).
    for e in todos:
        atual = (getattr(e, "codigo_solicitacao_origem", "") or "").strip()
        pac = pacs.get(e.paciente_id)
        cod_proc = _dig(e.codigo_procedimento or "")
        dt = e.data_pedido.isoformat() if e.data_pedido else ""
        achado = ""
        if pac and _dig(pac.cpf or "") and cod_proc and dt:
            achado = mapa_cpf.get((_dig(pac.cpf), cod_proc, dt), "")
        if not achado and pac and cod_proc and dt:
            achado = mapa_nome.get((_norm(pac.nome), cod_proc, dt), "")
        if atual:
            if achado and achado != atual:
                stats["origem_divergente_mantida"] += 1
            continue
        if achado:
            e.codigo_solicitacao_origem = achado[:30]
            stats["origem_preenchida"] += 1
            db.add(e)

    # 2) fila_id + canonicalização de tipo_fila.
    for e in todos:
        tf = db.get(TipoFila, e.fila_id) if e.fila_id else None
        if tf is None:
            tf = tipo_por_norm.get(_norm(e.tipo_fila))
        if tf is not None:
            if not e.fila_id:
                e.fila_id = tf.id
                stats["fila_id_preenchido"] += 1
                db.add(e)
            if (e.tipo_fila or "") != tf.nome:
                e.tipo_fila = tf.nome
                stats["tipo_fila_canonicalizado"] += 1
                db.add(e)

    # 3) Fallback de CBO pelo catálogo.
    for e in todos:
        if (e.codigo_especialidade or "").strip():
            continue
        cands = cat_por_cod.get(_dig(e.codigo_procedimento or ""), [])
        if not cands:
            continue
        exame_norm = _norm(e.exame)
        escolhido = next(
            (c for c in cands if _norm(c.nome) and _norm(c.nome) in exame_norm),
            cands[0],
        )
        e.codigo_especialidade = (escolhido.codigo_especialidade or "").strip()[:10]
        if not (e.nome_especialidade or "").strip() and escolhido.nome_especialidade:
            e.nome_especialidade = escolhido.nome_especialidade[:120]
        stats["cbo_preenchido"] += 1
        db.add(e)

    # 4) Saneamento de especialidade (= tipo_fila -> nome_especialidade).
    for e in todos:
        if (
            (e.especialidade or "").strip()
            and _norm(e.especialidade) == _norm(e.tipo_fila)
            and (e.nome_especialidade or "").strip()
        ):
            e.especialidade = e.nome_especialidade.strip()[:80]
            stats["especialidade_saneada"] += 1
            db.add(e)

    # 5) numero_pedido duplicado: mantém menor id, regenera os demais.
    usados_np = {(e.numero_pedido or "").strip() for e in todos if (e.numero_pedido or "").strip()}
    por_numero: dict[str, list[ExameFila]] = defaultdict(list)
    for e in todos:
        np = (e.numero_pedido or "").strip()
        if np:
            por_numero[np].append(e)
    for np, grupo in por_numero.items():
        if len(grupo) < 2:
            continue
        grupo_ord = sorted(grupo, key=lambda x: x.id or 0)
        for extra in grupo_ord[1:]:
            novo = gerar_numero_pedido_aleatorio(db=None, usados=usados_np)
            usados_np.add(novo)
            extra.numero_pedido = novo
            if (extra.codigo_curto or "") == np:
                extra.codigo_curto = novo
            stats["numero_pedido_regenerado"] += 1
            db.add(extra)

    # 6) Pacientes de teste: soft-delete dos lançamentos ativos.
    ids_teste: list[int] = []
    for e in todos:
        pac = pacs.get(e.paciente_id)
        eh_teste = bool(getattr(pac, "eh_teste", False)) if pac else False
        nome_teste = pac is not None and _norm(pac.nome) in {"TESTE", "TESTES"}
        if (eh_teste or nome_teste) and e.ativo:
            e.ativo = False
            e.motivo_remocao = "lançamento de teste"
            ids_teste.append(e.id or 0)
            stats["teste_desativado"] += 1
            db.add(e)
    stats["ids_teste_desativados"] = ", ".join(str(i) for i in sorted(ids_teste)[:50])

    # 7) Duplicados na fila ativa (chave segura), mantém menor id.
    grupos: dict[tuple, list[ExameFila]] = defaultdict(list)
    for e in todos:
        if not e.ativo or e.status != "aguardando":
            continue
        chave_esp = _norm(e.nome_especialidade) or (e.codigo_especialidade or "").strip().upper()
        chave = (e.paciente_id, (e.exame or "").strip().upper(), chave_esp, e.data_pedido)
        grupos[chave].append(e)
    for grupo in grupos.values():
        if len(grupo) < 2:
            continue
        for extra in sorted(grupo, key=lambda x: x.id or 0)[1:]:
            extra.ativo = False
            extra.motivo_remocao = "duplicidade de importação"
            stats["duplicado_desativado"] += 1
            db.add(extra)

    stats["com_origem"] = sum(1 for e in todos if (getattr(e, "codigo_solicitacao_origem", "") or "").strip())
    stats["com_fila_id_aguardando_ativo"] = sum(
        1 for e in todos if e.ativo and e.status == "aguardando" and e.fila_id
    )
    stats["sem_cbo_aguardando_ativo"] = sum(
        1
        for e in todos
        if e.ativo
        and e.status == "aguardando"
        and not (e.codigo_especialidade or "").strip()
    )
    stats["fila_antes"] = fila_antes  # type: ignore[assignment]
    stats["fila_depois"] = _contar_fila(todos)  # type: ignore[assignment]
    return dict(stats)


def main() -> None:
    ap = argparse.ArgumentParser(description="Reconcilia filas importadas do Vivver (dry-run por padrão).")
    ap.add_argument("--apply", action="store_true", help="Aplica as correções (padrão: apenas simula).")
    ap.add_argument(
        "--vivver-dir",
        default="/home/mateus/Downloads/dados_exportados",
        help="Pasta com os CSVs exportados do Vivver.",
    )
    args = ap.parse_args()

    mapa_cpf, mapa_nome, info = montar_mapa_origem(args.vivver_dir)
    print(f"Modo: {'APPLY' if args.apply else 'DRY-RUN (nada será gravado)'}")
    print(f"Vivver: {info['arquivos_vivver']} arquivo(s), {info['linhas_fie_lidas']} linhas FIE lidas.")

    init_db()
    with Session(engine) as db:
        try:
            stats = reconciliar(db, mapa_cpf, mapa_nome)
            if args.apply:
                db.commit()
            else:
                db.rollback()
        except Exception:
            db.rollback()
            raise

    for chave in (
        "total_lancamentos",
        "origem_preenchida",
        "origem_divergente_mantida",
        "com_origem",
        "fila_id_preenchido",
        "tipo_fila_canonicalizado",
        "cbo_preenchido",
        "especialidade_saneada",
        "numero_pedido_regenerado",
        "teste_desativado",
        "duplicado_desativado",
        "com_fila_id_aguardando_ativo",
        "sem_cbo_aguardando_ativo",
    ):
        print(f"{chave}: {stats.get(chave, 0)}")
    if stats.get("ids_teste_desativados"):
        print(f"ids_teste_desativados (lançamentos): {stats['ids_teste_desativados']}")
    antes: dict = stats.get("fila_antes") or {}
    depois: dict = stats.get("fila_depois") or {}
    print("Fila (aguardando+ativo) por tipo — antes -> depois:")
    for tipo in sorted(set(antes) | set(depois)):
        print(f"  {tipo}: {antes.get(tipo, 0)} -> {depois.get(tipo, 0)}")


if __name__ == "__main__":
    main()
