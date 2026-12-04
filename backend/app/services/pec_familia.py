"""Consulta read-only da composição familiar no e-SUS PEC.

A consulta é tolerante a versões distintas do PEC (3/4, 5+ e DW do novo
cofinanciamento): inspeciona as tabelas/colunas realmente acessíveis ao usuário
readonly e monta o vínculo familiar mais adequado.

Ordem de prioridade para o vínculo:
1. ``tb_cidadao_nucleo_familiar`` (PEC 5+/DW): ``co_cidadao`` -> ``co_familia``,
   com grau de parentesco em ``tb_grau_parentesco``.
2. ``tb_familia_cidadao`` (bases legadas): ``co_cidadao`` -> ``co_familia``.
3. Coluna direta ``co_familia``/``co_seq_familia`` em ``tb_cidadao``.

Nunca escreve no banco do PEC e nunca altera o cadastro local.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from app.models.tfd import Paciente

# Tabelas de família que podem existir em versões diferentes do PEC.
_TABELAS_FAMILIA = (
    "tb_cidadao_nucleo_familiar",
    "tb_familia_cidadao",
    "tb_familia",
    "tb_grau_parentesco",
)

# Códigos oficiais do LEDI APS (Relação de parentesco com o responsável familiar).
# Usados como fallback quando a dimensão tb_grau_parentesco está vazia na base.
_PARENTESCO_LEDI: dict[int, str] = {
    137: "Cônjuge / Companheiro(a)",
    138: "Filho(a)",
    139: "Enteado(a)",
    140: "Neto(a) / Bisneto(a)",
    141: "Pai / Mãe",
    142: "Sogro(a)",
    143: "Irmão / Irmã",
    144: "Genro / Nora",
    145: "Outro parente",
    146: "Não parente",
}


def _rotulo_parentesco(codigo: Any, responsavel: Any = None) -> str:
    """Converte o código de parentesco em rótulo legível (fallback local)."""
    try:
        cod = int(codigo)
    except (TypeError, ValueError):
        cod = None
    if cod is not None and cod in _PARENTESCO_LEDI:
        return _PARENTESCO_LEDI[cod]
    if cod is not None:
        return f"Código {cod}"
    if str(responsavel or "").strip().lower() in ("1", "true", "t", "s", "sim"):
        return "Responsável familiar"
    return ""


def _tabelas_colunas(conn) -> dict[str, set[str]]:
    """Mapeia tabelas x colunas visíveis para o usuário readonly.

    Consulta apenas as tabelas usadas pela composição familiar. O
    ``information_schema`` só mostra tabelas com privilégio de leitura, por
    isso a ausência de uma tabela aqui também indica falta de GRANT SELECT.
    """
    mapa: dict[str, set[str]] = {}
    try:
        rows = conn.execute(
            text(
                """
                SELECT table_name, column_name
                FROM information_schema.columns
                WHERE table_schema IN ('public', current_schema())
                  AND table_name IN (
                      'tb_cidadao',
                      'tb_cidadao_nucleo_familiar',
                      'tb_familia_cidadao',
                      'tb_familia',
                      'tb_grau_parentesco'
                  )
                """
            )
        ).all()
        for tname, cname in rows:
            mapa.setdefault(str(tname), set()).add(str(cname))
    except Exception:
        pass
    return mapa


def _primeira_coluna(colunas: set[str], candidatos: tuple[str, ...]) -> str | None:
    for c in candidatos:
        if c in colunas:
            return c
    return None


def _base_resposta(motivo: str, disponivel: bool = False) -> dict[str, Any]:
    return {
        "disponivel": disponivel,
        "fonte": "e-SUS PEC",
        "motivo": motivo,
        "familia_id": None,
        "familia": None,
        "integrantes": [],
    }


def _resolver_familia_id(
    conn,
    meta: dict[str, set[str]],
    co_cidadao: int,
) -> tuple[int | None, str]:
    """Descobre o ``co_familia`` do cidadão e qual estratégia funcionou."""
    cnf_cols = meta.get("tb_cidadao_nucleo_familiar", set())
    if "co_cidadao" in cnf_cols and "co_familia" in cnf_cols:
        ordem = []
        if "dt_ultima_atualizacao" in cnf_cols:
            ordem.append("dt_ultima_atualizacao DESC NULLS LAST")
        if "co_seq_cidadao_nucleo_familiar" in cnf_cols:
            ordem.append("co_seq_cidadao_nucleo_familiar DESC")
        sql = (
            "SELECT co_familia FROM tb_cidadao_nucleo_familiar "
            "WHERE co_cidadao = :cid AND co_familia IS NOT NULL "
            f"ORDER BY {', '.join(ordem) or '1'} LIMIT 1"
        )
        row = conn.execute(text(sql), {"cid": co_cidadao}).first()
        if row and row[0] is not None:
            return int(row[0]), "nucleo_familiar"

    fc_cols = meta.get("tb_familia_cidadao", set())
    col_fam_fc = _primeira_coluna(
        fc_cols, ("co_familia", "co_seq_familia", "co_familia_cidadao")
    )
    col_cid_fc = _primeira_coluna(fc_cols, ("co_cidadao", "co_seq_cidadao"))
    if col_fam_fc and col_cid_fc:
        row = conn.execute(
            text(
                f"SELECT {col_fam_fc} FROM tb_familia_cidadao "
                f"WHERE {col_cid_fc} = :cid AND {col_fam_fc} IS NOT NULL "
                "ORDER BY 1 DESC LIMIT 1"
            ),
            {"cid": co_cidadao},
        ).first()
        if row and row[0] is not None:
            return int(row[0]), "familia_cidadao"

    cols_c = meta.get("tb_cidadao", set())
    col_fam_c = _primeira_coluna(
        cols_c, ("co_familia", "co_seq_familia", "nu_familia")
    )
    if col_fam_c:
        row = conn.execute(
            text(
                f"SELECT {col_fam_c} FROM tb_cidadao "
                f"WHERE co_seq_cidadao = :cid AND {col_fam_c} IS NOT NULL LIMIT 1"
            ),
            {"cid": co_cidadao},
        ).first()
        if row and row[0] is not None:
            return int(row[0]), "cidadao"

    return None, ""


def _seletores_cidadao(cols_c: set[str]) -> dict[str, str]:
    return {
        "nome": "c.no_cidadao" if "no_cidadao" in cols_c else "''",
        "social": "c.no_social" if "no_social" in cols_c else "''",
        "cpf": "c.nu_cpf::text" if "nu_cpf" in cols_c else "''",
        "cns": "c.nu_cns::text" if "nu_cns" in cols_c else "''",
        "nasc": "c.dt_nascimento" if "dt_nascimento" in cols_c else "NULL",
        "sexo": "c.no_sexo" if "no_sexo" in cols_c else "''",
        "mae": "c.no_mae" if "no_mae" in cols_c else "''",
    }


def _buscar_integrantes_nucleo_familiar(
    conn,
    meta: dict[str, set[str]],
    familia_id: int,
) -> list[dict[str, Any]]:
    cols_c = meta.get("tb_cidadao", set())
    cnf_cols = meta.get("tb_cidadao_nucleo_familiar", set())
    gp_cols = meta.get("tb_grau_parentesco", set())
    sel = _seletores_cidadao(cols_c)

    join_gp = ""
    sel_parentesco = "''"
    if "co_grau_parentesco" in cnf_cols and "co_grau_parentesco" in gp_cols:
        join_gp = (
            "LEFT JOIN tb_grau_parentesco gp "
            "ON gp.co_grau_parentesco = cnf.co_grau_parentesco"
        )
        if "no_grau_parentesco" in gp_cols:
            sel_parentesco = "gp.no_grau_parentesco"

    sel_responsavel = (
        "cnf.st_responsavel::text" if "st_responsavel" in cnf_cols else "NULL"
    )
    sel_grau = (
        "cnf.co_grau_parentesco" if "co_grau_parentesco" in cnf_cols else "NULL"
    )

    ordem = ["c.co_seq_cidadao"]
    if "co_seq_cidadao_nucleo_familiar" in cnf_cols:
        ordem.append("cnf.co_seq_cidadao_nucleo_familiar DESC")

    sql = f"""
        SELECT DISTINCT ON (c.co_seq_cidadao)
            c.co_seq_cidadao, {sel['nome']} AS nome, {sel['social']} AS nome_social,
            {sel['cpf']} AS cpf, {sel['cns']} AS cns, {sel['nasc']} AS nascimento,
            {sel['sexo']} AS sexo, {sel['mae']} AS nome_mae,
            {sel_parentesco} AS parentesco, {sel_grau} AS grau_codigo,
            {sel_responsavel} AS responsavel
        FROM tb_cidadao_nucleo_familiar cnf
        JOIN tb_cidadao c ON c.co_seq_cidadao = cnf.co_cidadao
        {join_gp}
        WHERE cnf.co_familia = :fam
        ORDER BY {', '.join(ordem)}
    """
    return list(conn.execute(text(sql), {"fam": familia_id}).mappings().all())


def _buscar_integrantes_familia_cidadao(
    conn,
    meta: dict[str, set[str]],
    familia_id: int,
) -> list[dict[str, Any]]:
    cols_c = meta.get("tb_cidadao", set())
    cols_fc = meta.get("tb_familia_cidadao", set())
    sel = _seletores_cidadao(cols_c)

    col_fam_fc = _primeira_coluna(
        cols_fc, ("co_familia", "co_seq_familia", "co_familia_cidadao")
    )
    col_cid_fc = _primeira_coluna(cols_fc, ("co_cidadao", "co_seq_cidadao"))
    if not (col_fam_fc and col_cid_fc):
        return []

    sel_parentesco = "fc.ds_parentesco" if "ds_parentesco" in cols_fc else "''"
    if "st_responsavel" in cols_fc:
        sel_responsavel = "fc.st_responsavel::text"
    elif "st_responsavel_familia" in cols_fc:
        sel_responsavel = "fc.st_responsavel_familia::text"
    else:
        sel_responsavel = "NULL"

    sql = f"""
        SELECT DISTINCT ON (c.co_seq_cidadao)
            c.co_seq_cidadao, {sel['nome']} AS nome, {sel['social']} AS nome_social,
            {sel['cpf']} AS cpf, {sel['cns']} AS cns, {sel['nasc']} AS nascimento,
            {sel['sexo']} AS sexo, {sel['mae']} AS nome_mae,
            {sel_parentesco} AS parentesco, NULL AS grau_codigo,
            {sel_responsavel} AS responsavel
        FROM tb_familia_cidadao fc
        JOIN tb_cidadao c ON c.co_seq_cidadao = fc.{col_cid_fc}
        WHERE fc.{col_fam_fc} = :fam
        ORDER BY c.co_seq_cidadao DESC
    """
    return list(conn.execute(text(sql), {"fam": familia_id}).mappings().all())


def _buscar_integrantes_coluna_cidadao(
    conn,
    meta: dict[str, set[str]],
    familia_id: int,
) -> list[dict[str, Any]]:
    cols_c = meta.get("tb_cidadao", set())
    sel = _seletores_cidadao(cols_c)
    col_fam_c = _primeira_coluna(
        cols_c, ("co_familia", "co_seq_familia", "nu_familia")
    )
    if not col_fam_c:
        return []

    sql = f"""
        SELECT c.co_seq_cidadao, {sel['nome']} AS nome, {sel['social']} AS nome_social,
               {sel['cpf']} AS cpf, {sel['cns']} AS cns, {sel['nasc']} AS nascimento,
               {sel['sexo']} AS sexo, {sel['mae']} AS nome_mae,
               '' AS parentesco, NULL AS grau_codigo, NULL AS responsavel
        FROM tb_cidadao c
        WHERE c.{col_fam_c} = :fam
        ORDER BY c.co_seq_cidadao DESC
    """
    return list(conn.execute(text(sql), {"fam": familia_id}).mappings().all())


def _buscar_cabecalho_familia(
    conn,
    meta: dict[str, set[str]],
    familia_id: int,
) -> dict[str, Any] | None:
    cols_f = meta.get("tb_familia", set())
    if "co_seq_familia" not in cols_f:
        return None

    campos = [
        ("nu_ine", "ine"),
        ("qt_membro", "qtd_membros"),
        ("nu_cpf_cns_responsavel", "responsavel_cpf_cns"),
        ("nu_prontuario_familiar", "prontuario_familiar"),
        ("st_domicilio_ativo", "domicilio_ativo"),
    ]
    select = ", ".join(
        f"{col} AS {alias}" for col, alias in campos if col in cols_f
    )
    if not select:
        return None
    row = conn.execute(
        text(f"SELECT {select} FROM tb_familia WHERE co_seq_familia = :fam LIMIT 1"),
        {"fam": familia_id},
    ).mappings().first()
    return dict(row) if row else None


def _normalizar_membros(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    membros = []
    for r in rows:
        responsavel = str(r.get("responsavel") or "").strip()
        parentesco = (r.get("parentesco") or "").strip()
        if not parentesco:
            parentesco = _rotulo_parentesco(r.get("grau_codigo"), responsavel)
        membros.append(
            {
                "co_seq_cidadao": int(r.get("co_seq_cidadao") or 0),
                "nome": (r.get("nome") or "").strip(),
                "nome_social": (r.get("nome_social") or "").strip(),
                "cpf": (r.get("cpf") or "").strip(),
                "cns": (r.get("cns") or "").strip(),
                "nascimento": (
                    r.get("nascimento").isoformat()
                    if r.get("nascimento") is not None
                    and hasattr(r.get("nascimento"), "isoformat")
                    else (str(r.get("nascimento") or ""))
                ),
                "sexo": (r.get("sexo") or "").strip(),
                "nome_mae": (r.get("nome_mae") or "").strip(),
                "parentesco": parentesco,
                "responsavel": responsavel,
                "paciente_local_id": None,
            }
        )
    return membros


def _correlacionar_cadastros_locais(membros: list[dict[str, Any]]) -> None:
    """Preenche ``paciente_local_id`` por CNS/CPF para permitir navegação local."""
    if not membros:
        return

    from sqlmodel import Session, select

    from app.db.session import engine
    from app.models.tfd import Paciente as PacienteLocal

    with Session(engine) as s:
        locais = list(s.exec(select(PacienteLocal)).all())

    por_cns = {
        "".join(ch for ch in (p.cns or "") if ch.isdigit()): p
        for p in locais
        if p.cns
    }
    por_cpf = {
        "".join(ch for ch in (p.cpf or "") if ch.isdigit()): p
        for p in locais
        if p.cpf
    }
    for m in membros:
        cns_d = "".join(ch for ch in (m["cns"] or "") if ch.isdigit())
        cpf_d = "".join(ch for ch in (m["cpf"] or "") if ch.isdigit())
        local = por_cns.get(cns_d) or por_cpf.get(cpf_d)
        if local:
            m["paciente_local_id"] = local.id


def buscar_familia_pec(paciente: Paciente) -> dict[str, Any]:
    """Retorna a composição familiar do paciente a partir do e-SUS PEC."""
    from app.services.pec import _pg

    conn = None
    try:
        conn, _dsn = _pg()
        if conn is None:
            return _base_resposta(
                "Integração com o e-SUS PEC não está configurada ou indisponível."
            )

        meta = _tabelas_colunas(conn)
        cols_c = meta.get("tb_cidadao", set())
        if not cols_c:
            return _base_resposta(
                "Tabela de cidadãos do e-SUS PEC não encontrada ou sem permissão de leitura."
            )

        # Localiza o cidadão no PEC por co_seq, CPF ou CNS.
        where = []
        params: dict[str, Any] = {}
        if paciente.co_seq_cidadao_pec:
            where.append("c.co_seq_cidadao = :co_seq")
            params["co_seq"] = int(paciente.co_seq_cidadao_pec)
        cpf = "".join(ch for ch in (paciente.cpf or "") if ch.isdigit())
        cns = "".join(ch for ch in (paciente.cns or "") if ch.isdigit())
        if cpf and "nu_cpf" in cols_c:
            where.append(
                "REGEXP_REPLACE(COALESCE(c.nu_cpf::text,''), '[^0-9]', '', 'g') = :cpf"
            )
            params["cpf"] = cpf
        if cns and "nu_cns" in cols_c:
            where.append(
                "REGEXP_REPLACE(COALESCE(c.nu_cns::text,''), '[^0-9]', '', 'g') = :cns"
            )
            params["cns"] = cns
        if not where:
            return _base_resposta(
                "Paciente sem CNS/CPF ou vínculo co_seq_cidadao_pec para consulta no PEC."
            )

        row = conn.execute(
            text(
                "SELECT c.co_seq_cidadao FROM tb_cidadao c WHERE "
                + " OR ".join(f"({w})" for w in where)
                + " ORDER BY c.co_seq_cidadao DESC LIMIT 1"
            ),
            params,
        ).first()
        if not row:
            return _base_resposta("Cidadão não localizado no e-SUS PEC.")
        co_cidadao = int(row[0])

        tem_tabela_familia = any(t in meta for t in _TABELAS_FAMILIA)
        familia_id, estrategia = _resolver_familia_id(conn, meta, co_cidadao)

        if familia_id is None:
            if not tem_tabela_familia:
                return _base_resposta(
                    "As tabelas de família do e-SUS PEC não estão acessíveis ao usuário "
                    "de leitura (falta de GRANT SELECT em tb_cidadao_nucleo_familiar/tb_familia)."
                )
            return _base_resposta(
                "Paciente sem família/domicílio vinculado no e-SUS PEC."
            )

        if estrategia == "nucleo_familiar":
            rows = _buscar_integrantes_nucleo_familiar(conn, meta, familia_id)
        elif estrategia == "familia_cidadao":
            rows = _buscar_integrantes_familia_cidadao(conn, meta, familia_id)
        else:
            rows = _buscar_integrantes_coluna_cidadao(conn, meta, familia_id)

        membros = _normalizar_membros(rows)
        _correlacionar_cadastros_locais(membros)

        return {
            "disponivel": True,
            "fonte": "e-SUS PEC",
            "motivo": "",
            "familia_id": familia_id,
            "familia": _buscar_cabecalho_familia(conn, meta, familia_id),
            "integrantes": membros,
        }
    except Exception as exc:  # noqa: BLE001
        return _base_resposta(f"Não foi possível consultar a família no PEC: {exc}")
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
