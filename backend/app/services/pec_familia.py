"""Consulta read-only da composição familiar no e-SUS PEC.

A consulta é tolerante a versões distintas do PEC (4 e 5+): inspeciona as
tabelas/colunas disponíveis e monta o vínculo familiar mais adequado
(tb_familia_cidadao ou coluna co_familia em tb_cidadao). Nunca escreve no
banco do PEC e nunca altera o cadastro local.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import inspect, text

from app.models.tfd import Paciente


def _tabelas_colunas(conn) -> dict[str, set[str]]:
    insp = inspect(conn)
    out: dict[str, set[str]] = {}
    for nome in insp.get_table_names():
        try:
            out[nome] = {c["name"] for c in insp.get_columns(nome)}
        except Exception:
            out[nome] = set()
    return out


def _primeira_coluna(colunas: set[str], candidatos: tuple[str, ...]) -> str | None:
    for c in candidatos:
        if c in colunas:
            return c
    return None


def buscar_familia_pec(paciente: Paciente) -> dict[str, Any]:
    """Retorna a composição familiar do paciente a partir do e-SUS PEC."""
    from app.services.pec import _pg

    conn = None
    try:
        conn, _dsn = _pg()
        if conn is None:
            return {
                "disponivel": False,
                "fonte": "e-SUS PEC",
                "motivo": "Integração com o e-SUS PEC não está configurada ou indisponível.",
                "familia_id": None,
                "integrantes": [],
            }

        meta = _tabelas_colunas(conn)
        cols_c = meta.get("tb_cidadao", set())
        if not cols_c:
            return {
                "disponivel": False,
                "fonte": "e-SUS PEC",
                "motivo": "Tabela de cidadãos do e-SUS PEC não encontrada.",
                "familia_id": None,
                "integrantes": [],
            }

        # Localiza o cidadão no PEC por co_seq, CPF ou CNS.
        where = []
        params: dict[str, Any] = {}
        if paciente.co_seq_cidadao_pec:
            where.append("c.co_seq_cidadao = :co_seq")
            params["co_seq"] = int(paciente.co_seq_cidadao_pec)
        cpf = "".join(ch for ch in (paciente.cpf or "") if ch.isdigit())
        cns = "".join(ch for ch in (paciente.cns or "") if ch.isdigit())
        if cpf and "nu_cpf" in cols_c:
            where.append("REGEXP_REPLACE(COALESCE(c.nu_cpf::text,''), '[^0-9]', '', 'g') = :cpf")
            params["cpf"] = cpf
        if cns and "nu_cns" in cols_c:
            where.append("REGEXP_REPLACE(COALESCE(c.nu_cns::text,''), '[^0-9]', '', 'g') = :cns")
            params["cns"] = cns
        if not where:
            return {
                "disponivel": False,
                "fonte": "e-SUS PEC",
                "motivo": "Paciente sem CNS/CPF ou vínculo co_seq_cidadao_pec para consulta no PEC.",
                "familia_id": None,
                "integrantes": [],
            }

        row = conn.execute(
            text(
                "SELECT c.co_seq_cidadao FROM tb_cidadao c WHERE "
                + " OR ".join(f"({w})" for w in where)
                + " ORDER BY c.co_seq_cidadao DESC LIMIT 1"
            ),
            params,
        ).first()
        if not row:
            return {
                "disponivel": False,
                "fonte": "e-SUS PEC",
                "motivo": "Cidadão não localizado no e-SUS PEC.",
                "familia_id": None,
                "integrantes": [],
            }
        co_cidadao = int(row[0])

        # Descobre o vínculo familiar: tabela associativa ou coluna direta.
        familia_id: int | None = None
        cols_fc = meta.get("tb_familia_cidadao", set())
        col_fam_fc = _primeira_coluna(
            cols_fc, ("co_familia", "co_seq_familia", "co_familia_cidadao")
        )
        col_cid_fc = _primeira_coluna(
            cols_fc, ("co_cidadao", "co_seq_cidadao")
        )
        if cols_fc and col_fam_fc and col_cid_fc:
            frow = conn.execute(
                text(
                    f"SELECT {col_fam_fc} FROM tb_familia_cidadao "
                    f"WHERE {col_cid_fc} = :cid ORDER BY 1 DESC LIMIT 1"
                ),
                {"cid": co_cidadao},
            ).first()
            if frow and frow[0] is not None:
                familia_id = int(frow[0])
        else:
            col_fam_c = _primeira_coluna(
                cols_c, ("co_familia", "co_seq_familia")
            )
            if col_fam_c:
                frow = conn.execute(
                    text(
                        f"SELECT {col_fam_c} FROM tb_cidadao "
                        "WHERE co_seq_cidadao = :cid LIMIT 1"
                    ),
                    {"cid": co_cidadao},
                ).first()
                if frow and frow[0] is not None:
                    familia_id = int(frow[0])

        if familia_id is None:
            return {
                "disponivel": False,
                "fonte": "e-SUS PEC",
                "motivo": "Paciente sem família/domicílio vinculado no e-SUS PEC.",
                "familia_id": None,
                "integrantes": [],
            }

        # Monta a consulta dos integrantes conforme colunas existentes.
        sel_nome = "c.no_cidadao" if "no_cidadao" in cols_c else "''"
        sel_social = "c.no_social" if "no_social" in cols_c else "''"
        sel_cpf = "c.nu_cpf::text" if "nu_cpf" in cols_c else "''"
        sel_cns = "c.nu_cns::text" if "nu_cns" in cols_c else "''"
        sel_nasc = "c.dt_nascimento" if "dt_nascimento" in cols_c else "NULL"
        sel_sexo = "c.no_sexo" if "no_sexo" in cols_c else "''"
        sel_mae = "c.no_mae" if "no_mae" in cols_c else "''"
        sel_parentesco = (
            f"fc.ds_parentesco" if "ds_parentesco" in cols_fc else "''"
        )
        sel_responsavel = (
            "fc.st_responsavel"
            if "st_responsavel" in cols_fc
            else ("fc.st_responsavel_familia" if "st_responsavel_familia" in cols_fc else "NULL")
        )

        if cols_fc and col_fam_fc and col_cid_fc:
            sql = f"""
                SELECT DISTINCT ON (c.co_seq_cidadao)
                    c.co_seq_cidadao, {sel_nome} AS nome, {sel_social} AS nome_social,
                    {sel_cpf} AS cpf, {sel_cns} AS cns, {sel_nasc} AS nascimento,
                    {sel_sexo} AS sexo, {sel_mae} AS nome_mae,
                    {sel_parentesco} AS parentesco, {sel_responsavel} AS responsavel
                FROM tb_familia_cidadao fc
                JOIN tb_cidadao c ON c.co_seq_cidadao = fc.{col_cid_fc}
                WHERE fc.{col_fam_fc} = :fam
                ORDER BY c.co_seq_cidadao DESC
            """
            params_fam = {"fam": familia_id}
        else:
            col_fam_c = _primeira_coluna(cols_c, ("co_familia", "co_seq_familia"))
            sql = f"""
                SELECT c.co_seq_cidadao, {sel_nome} AS nome, {sel_social} AS nome_social,
                       {sel_cpf} AS cpf, {sel_cns} AS cns, {sel_nasc} AS nascimento,
                       {sel_sexo} AS sexo, {sel_mae} AS nome_mae,
                       '' AS parentesco, NULL AS responsavel
                FROM tb_cidadao c
                WHERE c.{col_fam_c} = :fam
                ORDER BY c.co_seq_cidadao DESC
            """
            params_fam = {"fam": familia_id}

        membros = []
        for r in conn.execute(text(sql), params_fam).mappings().all():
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
                    "parentesco": (r.get("parentesco") or "").strip(),
                    "responsavel": str(r.get("responsavel") or "").strip(),
                    "paciente_local_id": None,
                }
            )

        # Correlaciona membros com cadastros locais por CNS/CPF para permitir navegação.
        if membros:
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

        return {
            "disponivel": True,
            "fonte": "e-SUS PEC",
            "motivo": "",
            "familia_id": familia_id,
            "integrantes": membros,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "disponivel": False,
            "fonte": "e-SUS PEC",
            "motivo": f"Não foi possível consultar a família no PEC: {exc}",
            "familia_id": None,
            "integrantes": [],
        }
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
