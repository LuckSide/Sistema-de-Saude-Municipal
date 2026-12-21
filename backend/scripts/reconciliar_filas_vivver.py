"""Reconciliação das filas importadas do Vivver (tfd_exames_fila).

Idempotente e dry-run por padrão: sem --apply, nenhuma alteração é persistida
(a sessão sofre rollback ao final). Com --apply, aplica em transação única.

Correções (nesta ordem):
1. codigo_solicitacao_origem pela chave (CPF, código do procedimento, data e
   especialidade/CBO) do arquivo 10_... do Vivver; fallback (nome normalizado,
   código, data, especialidade). A especialidade evita que duas consultas do
   mesmo dia (mesmo procedimento genérico 0301010072) troquem de solicitação.
2. Backfill de fila_id por nome normalizado de tipo_fila + canonicalização de
   tipo_fila pelo nome do catálogo tfd_tipos_fila.
3. Fallback de CBO executante pelo catálogo tfd_procedimentos (código ativo).
4. Saneamento de `especialidade` (== tipo_fila -> nome_especialidade) e
   preenchimento de `nome_especialidade` vazio (legado/criação antiga).
5. numero_pedido duplicado: mantém o menor id, regenera os demais.
6. Lançamentos de pacientes de teste: ativo=False (soft-delete).
7. Duplicados na fila (chave segura paciente+exame+especialidade+data):
   mantém o menor id aguardando, demais ativo=False. Nunca DELETE físico.
8. Restauração dos pedidos FIE do Vivver que ficaram ausentes (ex.: colisão da
   chave antiga de dedup, que ignorava a especialidade). Só cria quando o
   paciente existe, está apto para lançamento e não há pedido equivalente da
   mesma especialidade (inclusive cancelado); pacientes em óbito, mudança de
   município ou inativo são apenas contabilizados.

Uso:
    python backend/scripts/reconciliar_filas_vivver.py                # dry-run
    python backend/scripts/reconciliar_filas_vivver.py --apply        # aplica
    python backend/scripts/reconciliar_filas_vivver.py --vivver-dir /path
    python backend/scripts/reconciliar_filas_vivver.py --fila-csv /path/filas_espera_saude_guape.csv

O relatório é agregado (sem CPF/CNS/nome em massa).
"""

import argparse
import csv
import glob
import re
import secrets
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlmodel import Session, select  # noqa: E402

from app.db.session import engine  # noqa: E402
from app.models.cadastros_saude import UnidadeSaude  # noqa: E402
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
    for fmt in (
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%d/%m/%Y",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
    ):
        try:
            pedaco = s[:19] if "%S" in fmt else (s[:16] if "%H" in fmt else s[:10])
            return datetime.strptime(pedaco, fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def _data_obj(txt: str | None) -> date | None:
    iso = _data_iso(txt)
    return date.fromisoformat(iso) if iso else None


def _prioridade_vivver(row: dict) -> str:
    """Normaliza a prioridade do Vivver/e-SUS para rotina|urgente."""
    if (row.get("prioridade") or "").strip().lower() in ("urgente", "rotina"):
        return row["prioridade"].strip().lower()
    texto = " ".join(
        str(row.get(k) or "")
        for k in ("prioridade", "nome_prioridade", "codigo_prioridade", "urgencia")
    ).upper()
    texto = _norm(texto)
    if (
        "P1" in texto
        or "URGENT" in texto
        or "MEDICO ESF" in texto
        or "MEDICO CAPS" in texto
        or re.search(r"\bSIM\b", texto)
    ):
        return "urgente"
    return "rotina"


def _normalizar_pedido(row: dict) -> dict | None:
    cod_sol = (
        row.get("codigo_pedido")
        or row.get("codigo_solicitacao")
        or row.get("codigo_solicitacao_origem")
        or ""
    ).strip()
    proc = _dig(
        row.get("codigo_procedimento")
        or row.get("cod_procedimento")
        or ""
    )
    data_raw = (
        row.get("data_hora_solicitacao")
        or row.get("data_solicitacao")
        or row.get("data_pedido")
        or ""
    )
    dt = _data_obj(data_raw)
    if not cod_sol or not proc or not dt:
        return None
    cbo = _dig(
        row.get("codigo_especialidade_executante")
        or row.get("codigo_especialidade")
        or row.get("cbo")
        or ""
    )[:10]
    nome_esp = (
        row.get("nome_especialidade_executante")
        or row.get("nome_cbo_executante")
        or row.get("nome_especialidade")
        or row.get("nome_cbo_especialidade")
        or ""
    ).strip()
    if " - " in nome_esp:
        nome_esp = nome_esp.split(" - ", 1)[1].strip()
    obs = (row.get("observacao") or row.get("observacoes") or "").strip()
    just = (row.get("justificativa") or "").strip()
    if not obs:
        obs = f"Pedido Vivver #{cod_sol} | Primeira consulta"
    unidade = (
        row.get("unidade")
        or row.get("nome_unidade_saude")
        or row.get("destino")
        or row.get("unidade_referencia")
        or ""
    ).strip()
    return {
        "codigo_solicitacao": cod_sol[:30],
        "cpf": _dig(row.get("cpf_paciente") or row.get("cpf") or row.get("num_cpf") or ""),
        "cns": _dig(row.get("numero_cartao") or row.get("cns") or row.get("num_cns") or ""),
        "nome_paciente": (
            row.get("nome_paciente") or row.get("paciente") or row.get("nome") or ""
        ).strip(),
        "codigo_procedimento": proc[:20],
        "nome_procedimento": (
            row.get("nome_procedimento") or row.get("nom_procedimento") or ""
        ).strip(),
        "tipo_fila": (
            row.get("servico_tipo_nome")
            or row.get("tipo_fila")
            or row.get("tipo_servico")
            or ""
        ).strip(),
        "codigo_especialidade": cbo,
        "nome_especialidade": nome_esp[:120],
        "data_pedido": dt.isoformat(),
        "prioridade": _prioridade_vivver(row),
        "unidade": unidade[:150],
        "observacao": obs,
        "justificativa": just,
    }


def _chaves_mapa(ident: str, proc: str, dt: str, cbo: str, nome: str) -> list[tuple]:
    chaves: list[tuple] = []
    if ident and proc and dt:
        if cbo:
            chaves.append((ident, proc, dt, "CBO", cbo))
        if nome:
            chaves.append((ident, proc, dt, "NOME", nome))
    return chaves


def _montar_mapas(pedidos: list[dict]) -> tuple[dict, dict]:
    mapa_cpf: dict[tuple, str] = {}
    mapa_nome: dict[tuple, str] = {}
    for p in pedidos:
        cod = p["codigo_solicitacao"]
        proc = _dig(p.get("codigo_procedimento"))
        dt = p.get("data_pedido") or ""
        cbo = _dig(p.get("codigo_especialidade"))
        nome_esp = _norm(p.get("nome_especialidade"))
        cpf = _dig(p.get("cpf"))
        nome_pac = _norm(p.get("nome_paciente"))
        if cpf:
            for k in _chaves_mapa(cpf, proc, dt, cbo, nome_esp):
                mapa_cpf.setdefault(k, cod)
        if nome_pac:
            for k in _chaves_mapa(nome_pac, proc, dt, cbo, nome_esp):
                mapa_nome.setdefault(k, cod)
    return mapa_cpf, mapa_nome


def _ler_demandas_vivver(vivver_dir: str) -> tuple[list[dict], int]:
    arquivos = sorted(glob.glob(str(Path(vivver_dir) / "10_Demanda_Reprimida_Servico_Web.DADOS_*.csv")))
    if not arquivos:
        return [], 0
    fieldnames: list[str] | None = None
    linhas_out: list[dict] = []
    for arq in arquivos:
        raw = Path(arq).read_bytes()
        try:
            texto = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            texto = raw.decode("latin-1")
        linhas = [ln for ln in texto.splitlines() if ln.strip()]
        if not linhas:
            continue
        cabeca = [c.strip() for c in linhas[0].split(DELIM)]
        if _norm(cabeca[0]) == "CODIGO_SOLICITACAO" or "CODIGO_SOLICITACAO" in [_norm(c) for c in cabeca]:
            fieldnames = cabeca
            reader = csv.DictReader(linhas, delimiter=DELIM)
        elif fieldnames is not None:
            reader = csv.DictReader(linhas, fieldnames=fieldnames, delimiter=DELIM)
        else:
            continue
        for row in reader:
            linhas_out.append(dict(row))
    return linhas_out, len(arquivos)


def _ler_csv_fila(caminho: str) -> list[dict]:
    pedidos: list[dict] = []
    with open(caminho, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, delimiter=";")
        for row in reader:
            status = (row.get("status") or "").strip().lower()
            if status not in ("aguardando", "pendente", "na_fila", "fie", ""):
                continue
            ped = _normalizar_pedido(row)
            if ped:
                pedidos.append(ped)
    return pedidos


def carregar_vivver(
    vivver_dir: str | None,
    fila_csv: str | None = None,
) -> tuple[dict, dict, list[dict], dict]:
    """Carrega mapas de origem e pedidos FIE/aguardando do Vivver.

    Usa os arquivos brutos 10_... quando disponíveis. `--fila-csv` fornece a
    planilha normalizada (filas_espera_saude_guape.csv) usada para restaurar
    pedidos ausentes; se não houver arquivos 10_..., os mapas também são
    montados a partir dela.
    """
    linhas_raw, qtd_arquivos = _ler_demandas_vivver(vivver_dir) if vivver_dir else ([], 0)
    pedidos_raw: list[dict] = []
    for row in linhas_raw:
        if (row.get("status") or "").strip().upper() != "FIE":
            continue
        ped = _normalizar_pedido(row)
        if ped:
            pedidos_raw.append(ped)

    if fila_csv:
        pedidos = _ler_csv_fila(fila_csv)
    else:
        pedidos = list(pedidos_raw)

    # Deduplica pelo código da solicitação, preservando a primeira ocorrência.
    vistos: set[str] = set()
    pedidos_unicos: list[dict] = []
    for ped in pedidos:
        cod = ped["codigo_solicitacao"]
        if cod in vistos:
            continue
        vistos.add(cod)
        pedidos_unicos.append(ped)

    fonte_mapas = pedidos_raw if pedidos_raw else pedidos_unicos
    mapa_cpf, mapa_nome = _montar_mapas(fonte_mapas)
    info = {
        "arquivos_vivver": qtd_arquivos,
        "linhas_fie_lidas": len(pedidos_raw),
        "pedidos_fila_lidos": len(pedidos_unicos),
    }
    if fila_csv:
        info["fila_csv"] = str(fila_csv)
    return mapa_cpf, mapa_nome, pedidos_unicos, info


def montar_mapa_origem(vivver_dir: str) -> tuple[dict, dict, dict]:
    """Compatibilidade: retorna (mapa_cpf, mapa_nome, info) dos arquivos 10_..."""
    mapa_cpf, mapa_nome, _pedidos, info = carregar_vivver(vivver_dir)
    return mapa_cpf, mapa_nome, info


def _buscar_origem(
    mapa: dict,
    ident: str,
    proc: str,
    dt: str,
    cbo: str,
    nome_esp: str,
) -> str:
    if not ident or not proc or not dt:
        return ""
    for k in _chaves_mapa(ident, proc, dt, cbo, nome_esp):
        achado = mapa.get(k)
        if achado:
            return achado
    # Compatibilidade com mapas antigos (sem especialidade). Só é seguro
    # quando existe uma única solicitação para aquele dia/procedimento.
    return (mapa.get((ident, proc, dt)) or "").strip()


def _contar_fila(itens: list[ExameFila]) -> dict[str, int]:
    return dict(Counter((e.tipo_fila or "(sem tipo)") for e in itens if e.ativo and e.status == "aguardando"))


def _canonico_cbo() -> dict[str, str]:
    try:
        from app.services.cbo_normalizacao import CBO_ESPECIALIDADES_CANONICAS

        return {cbo: nome for cbo, nome, *_ in CBO_ESPECIALIDADES_CANONICAS}
    except Exception:
        return {}


def _resolver_paciente_pedido(
    ped: dict,
    pac_por_cpf: dict[str, Paciente],
    pac_por_cns: dict[str, Paciente],
    pac_por_nome: dict[str, list[Paciente]],
) -> Paciente | None:
    cpf = _dig(ped.get("cpf"))
    cns = _dig(ped.get("cns"))
    if cpf and cpf in pac_por_cpf:
        return pac_por_cpf[cpf]
    if cns and cns in pac_por_cns:
        return pac_por_cns[cns]
    nome = _norm(ped.get("nome_paciente"))
    if nome:
        cands = pac_por_nome.get(nome) or []
        if len(cands) == 1:
            return cands[0]
    return None


def _restaurar_ausentes(
    db: Session,
    pedidos_vivver: list[dict],
    todos: list[ExameFila],
    pacs: dict[int, Paciente],
    tipos_por_norm: dict[str, TipoFila],
    unidades_por_norm: dict[str, object],
    usados_np: set[str],
    ids_por_codigo: set[str],
    stats: Counter,
) -> list[ExameFila]:
    if not pedidos_vivver:
        return []

    pac_por_cpf: dict[str, Paciente] = {}
    pac_por_cns: dict[str, Paciente] = {}
    pac_por_nome: dict[str, list[Paciente]] = defaultdict(list)
    for p in pacs.values():
        cpf = _dig(p.cpf)
        cns = _dig(p.cns)
        if cpf:
            pac_por_cpf.setdefault(cpf, p)
        if cns:
            pac_por_cns.setdefault(cns, p)
        if p.nome:
            pac_por_nome[_norm(p.nome)].append(p)

    chaves_existentes: set[tuple] = set()
    for e in todos:
        proc = _dig(e.codigo_procedimento)
        dt = e.data_pedido.isoformat() if e.data_pedido else ""
        cbo = _dig(e.codigo_especialidade)
        nome_esp = _norm(e.nome_especialidade or e.especialidade)
        if cbo:
            chaves_existentes.add((e.paciente_id, proc, dt, "CBO", cbo))
        if nome_esp:
            chaves_existentes.add((e.paciente_id, proc, dt, "NOME", nome_esp))

    canonico_cbo = _canonico_cbo()
    criados: list[ExameFila] = []

    for ped in pedidos_vivver:
        cod = ped["codigo_solicitacao"]
        if cod in ids_por_codigo:
            continue
        proc = _dig(ped.get("codigo_procedimento"))
        dt_iso = ped.get("data_pedido") or ""
        if not proc or not dt_iso:
            continue
        dt = date.fromisoformat(dt_iso)
        cbo = _dig(ped.get("codigo_especialidade"))[:10]
        nome_esp = (ped.get("nome_especialidade") or "").strip()
        if not nome_esp and cbo:
            nome_esp = canonico_cbo.get(cbo, "")
        if not nome_esp:
            nome_esp = (ped.get("nome_procedimento") or ped.get("tipo_fila") or "").strip()
        nome_esp = nome_esp[:120]

        pac = _resolver_paciente_pedido(ped, pac_por_cpf, pac_por_cns, pac_por_nome)
        if not pac or not pac.id:
            stats["ausente_sem_paciente"] += 1
            continue

        sit_pac = (getattr(pac, "situacao_cadastral", None) or "ativo").strip().lower()
        if sit_pac in ("obito", "mudanca_municipio", "inativo") or getattr(pac, "data_obito", None):
            stats["ausente_paciente_inelegivel"] += 1
            continue

        chaves_ped: list[tuple] = []
        if cbo:
            chaves_ped.append((pac.id, proc, dt_iso, "CBO", cbo))
        if _norm(nome_esp):
            chaves_ped.append((pac.id, proc, dt_iso, "NOME", _norm(nome_esp)))
        if any(k in chaves_existentes for k in chaves_ped):
            stats["ausente_equivalente_existente"] += 1
            continue

        tipo_orig = (ped.get("tipo_fila") or "").strip()
        tf = tipos_por_norm.get(_norm(tipo_orig))
        tipo_final = tf.nome if tf else tipo_orig[:80]
        fila_id = tf.id if tf else None

        unidade_nome = (ped.get("unidade") or "").strip()[:150]
        uni = unidades_por_norm.get(_norm(unidade_nome))
        if not uni and unidade_nome:
            alvo_u = _norm(unidade_nome)
            for chave_u, cand in unidades_por_norm.items():
                if alvo_u and (alvo_u in chave_u or chave_u in alvo_u):
                    uni = cand
                    break
        if not uni and getattr(pac, "unidade_saude_id", None):
            uni = db.get(UnidadeSaude, pac.unidade_saude_id)

        nproc = (ped.get("nome_procedimento") or "").strip()
        nproc = re.sub(r"^(\d{4,10}\s*[·.\-/]\s*)+", "", nproc).strip() or nproc
        exame = (f"{proc} - {nproc}" if proc and nproc else (nproc or tipo_orig or "EXAME"))[:120]
        obs = (ped.get("observacao") or "").strip()
        just = (ped.get("justificativa") or "").strip()
        if just:
            obs = f"{obs} | {just}" if obs else just

        numero = gerar_numero_pedido_aleatorio(db=None, usados=usados_np)
        usados_np.add(numero)
        novo = ExameFila(
            paciente_id=pac.id,
            exame=exame,
            especialidade=(nome_esp or tipo_orig)[:80],
            codigo_solicitacao_origem=cod[:30],
            tipo_fila=(tipo_final or "")[:80],
            fila_id=fila_id,
            codigo_procedimento=proc[:20],
            codigo_especialidade=cbo[:10],
            nome_especialidade=nome_esp[:120],
            prioridade=ped.get("prioridade") or "rotina",
            status="aguardando",
            data_pedido=dt,
            destino=unidade_nome[:120],
            unidade_saude_id=getattr(uni, "id", None),
            unidade_nome=(getattr(uni, "nome", None) or unidade_nome)[:150],
            unidade_cnes=(getattr(uni, "cnes", "") or "")[:20],
            observacoes=obs[:500],
            criado_por="Reconciliação Vivver",
            codigo_curto=numero,
            numero_pedido=numero,
            public_token=secrets.token_urlsafe(24),
        )
        db.add(novo)
        criados.append(novo)
        todos.append(novo)
        ids_por_codigo.add(cod)
        for k in chaves_ped:
            chaves_existentes.add(k)
        stats["ausente_restaurado"] += 1

    return criados


def reconciliar(
    db: Session,
    mapa_cpf: dict,
    mapa_nome: dict,
    pedidos_vivver: list[dict] | None = None,
) -> dict:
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

    # 1) Número da solicitação de origem (Vivver), com especialidade na chave.
    ids_por_codigo = {
        (getattr(e, "codigo_solicitacao_origem", "") or "").strip()
        for e in todos
        if (getattr(e, "codigo_solicitacao_origem", "") or "").strip()
    }
    for e in todos:
        atual = (getattr(e, "codigo_solicitacao_origem", "") or "").strip()
        pac = pacs.get(e.paciente_id)
        cod_proc = _dig(e.codigo_procedimento or "")
        dt = e.data_pedido.isoformat() if e.data_pedido else ""
        cbo = _dig(e.codigo_especialidade or "")
        nome_esp = _norm(e.nome_especialidade or e.especialidade or "")
        achado = ""
        if pac and _dig(pac.cpf or "") and cod_proc and dt:
            achado = _buscar_origem(mapa_cpf, _dig(pac.cpf), cod_proc, dt, cbo, nome_esp)
        if not achado and pac and cod_proc and dt:
            achado = _buscar_origem(mapa_nome, _norm(pac.nome), cod_proc, dt, cbo, nome_esp)
        if atual:
            if achado and achado != atual:
                stats["origem_divergente_mantida"] += 1
            continue
        if achado:
            e.codigo_solicitacao_origem = achado[:30]
            ids_por_codigo.add(achado[:30])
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

    # 4) Saneamento de especialidade (= tipo_fila -> nome_especialidade) e
    # preenchimento do nome de especialidade vazio (legado/criação antiga).
    canonico_cbo = _canonico_cbo()
    for e in todos:
        if (
            (e.especialidade or "").strip()
            and _norm(e.especialidade) == _norm(e.tipo_fila)
            and (e.nome_especialidade or "").strip()
        ):
            e.especialidade = e.nome_especialidade.strip()[:80]
            stats["especialidade_saneada"] += 1
            db.add(e)
        if not (e.nome_especialidade or "").strip():
            cand_nome = (e.especialidade or "").strip()
            if not cand_nome or _norm(cand_nome) == _norm(e.tipo_fila):
                cand_nome = canonico_cbo.get(_dig(e.codigo_especialidade or ""), "")
            if cand_nome:
                e.nome_especialidade = cand_nome[:120]
                stats["nome_especialidade_preenchido"] += 1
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

    # 8) Restauração dos pedidos FIE ausentes (colisões da chave antiga de dedup).
    if pedidos_vivver:
        unidades = list(db.exec(select(UnidadeSaude)).all())
        unidades_por_norm = {
            _norm(u.nome): u for u in unidades if (getattr(u, "nome", "") or "").strip()
        }
        _restaurar_ausentes(
            db,
            pedidos_vivver,
            todos,
            pacs,
            tipo_por_norm,
            unidades_por_norm,
            usados_np,
            ids_por_codigo,
            stats,
        )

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
    ap.add_argument(
        "--fila-csv",
        default=None,
        help="Planilha normalizada filas_espera_saude_guape.csv para restaurar pedidos ausentes.",
    )
    args = ap.parse_args()

    mapa_cpf, mapa_nome, pedidos, info = carregar_vivver(args.vivver_dir, args.fila_csv)
    print(f"Modo: {'APPLY' if args.apply else 'DRY-RUN (nada será gravado)'}")
    print(
        f"Vivver: {info['arquivos_vivver']} arquivo(s), {info['linhas_fie_lidas']} linhas FIE lidas, "
        f"{info['pedidos_fila_lidos']} pedidos de fila carregados."
    )

    with Session(engine) as db:
        try:
            stats = reconciliar(db, mapa_cpf, mapa_nome, pedidos)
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
        "nome_especialidade_preenchido",
        "numero_pedido_regenerado",
        "teste_desativado",
        "duplicado_desativado",
        "ausente_restaurado",
        "ausente_equivalente_existente",
        "ausente_paciente_inelegivel",
        "ausente_sem_paciente",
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
