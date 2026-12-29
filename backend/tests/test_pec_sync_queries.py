"""Testes de compatibilidade de queries e-SUS PEC 3/4 vs PEC 5+ em pec_sync.py."""

import os

os.environ["DATABASE_URL"] = "sqlite:///:memory:"

from app.services.pec_sync import (
    _construir_query_enderecos_pec,
    _construir_query_pec,
    _resolver_acs_linha,
    _resolver_tabela_vinculados_pec,
)


COLS_VINCULADOS_COMPLETO = {
    "co_cidadao",
    "ds_logradouro_domicilio",
    "ds_logradouro_tb_cidadao",
    "nu_numero_domicilio",
    "nu_numero_tb_cidadao",
    "ds_complemento_domicilio",
    "ds_complemento_tb_cidadao",
    "no_bairro_domicilio",
    "no_bairro_tb_cidadao",
    "ds_cep_domicilio",
    "ds_cep_tb_cidadao",
    "no_municipio_domicilio",
    "no_municipio_tb_cidadao",
    "nu_micro_area_domicilio",
    "nu_micro_area_tb_cidadao",
    "nu_cnes_vinc_equipe",
    "nu_ine_vinc_equipe",
    "no_equipe_vinc_equipe",
    "st_mudanca_territorio",
}

COLS_BASE_PEC = {
    "tb_cidadao": {
        "co_seq_cidadao",
        "no_cidadao",
        "nu_cpf",
        "nu_cns",
        "dt_nascimento",
        "st_faleceu",
        "st_ativo",
    },
    "tb_fat_cidadao_pec": {
        "co_seq_fat_cidadao_pec",
        "co_cidadao",
        "co_dim_unidade_saude_vinc",
        "co_dim_equipe_vinc",
        "st_mudou_se",
    },
    "tb_dim_unidade_saude": {"co_seq_dim_unidade_saude", "nu_cnes", "no_unidade_saude"},
    "tb_dim_equipe": {"co_seq_dim_equipe", "nu_ine", "no_equipe"},
}

COLS_VINCULO_VIGENTE = {
    "co_seq_cidadao_vinculacao_eqp",
    "co_cidadao",
    "nu_ine",
    "nu_cnes",
    "st_saida_cadastro_obito",
    "st_saida_cadastro_territorio",
    "dt_atualizacao_cadastro",
}

COLS_NUCLEO_FAMILIAR = {
    "co_seq_cidadao_nucleo_familiar",
    "co_cidadao",
    "co_familia",
    "nu_ine",
    "nu_cns_profissional",
    "nu_cbo2002",
    "dt_ultima_atualizacao",
    "st_ativo",
    "st_mudou_se",
}

COLS_FAMILIA = {"co_seq_familia", "nu_ine", "nu_cnes", "dt_atualizacao_fcd", "st_domicilio_ativo"}


def test_pec5_usa_tb_ods_cidadaos_vinculados():
    cols = {**COLS_BASE_PEC, "tb_ods_cidadaos_vinculados": COLS_VINCULADOS_COMPLETO}
    tabela, v_cols = _resolver_tabela_vinculados_pec(cols)
    assert tabela == "tb_ods_cidadaos_vinculados"
    assert "nu_cnes_vinc_equipe" in v_cols

    sql_main = _construir_query_pec(cols)
    assert "LEFT JOIN tb_ods_cidadaos_vinculados v ON v.co_cidadao = c.co_seq_cidadao" in sql_main
    assert "tb_acomp_cidadaos_vinculados" not in sql_main
    assert "v.nu_cnes_vinc_equipe" in sql_main
    assert "v.ds_logradouro_domicilio" in sql_main

    sql_end = _construir_query_enderecos_pec(cols)
    assert "LEFT JOIN tb_ods_cidadaos_vinculados v ON v.co_cidadao = c.co_seq_cidadao" in sql_end
    assert "tb_acomp_cidadaos_vinculados" not in sql_end


def test_pec4_legado_usa_tb_acomp_cidadaos_vinculados():
    cols = {**COLS_BASE_PEC, "tb_acomp_cidadaos_vinculados": COLS_VINCULADOS_COMPLETO}
    tabela, _ = _resolver_tabela_vinculados_pec(cols)
    assert tabela == "tb_acomp_cidadaos_vinculados"

    sql_main = _construir_query_pec(cols)
    assert "LEFT JOIN tb_acomp_cidadaos_vinculados v ON v.co_cidadao = c.co_seq_cidadao" in sql_main
    assert "tb_ods_cidadaos_vinculados" not in sql_main

    sql_end = _construir_query_enderecos_pec(cols)
    assert "LEFT JOIN tb_acomp_cidadaos_vinculados v ON v.co_cidadao = c.co_seq_cidadao" in sql_end


def test_fallback_sem_tabela_vinculados_nao_quebra():
    cols = {**COLS_BASE_PEC}
    tabela, v_cols = _resolver_tabela_vinculados_pec(cols)
    assert tabela is None
    assert v_cols == set()

    sql_main = _construir_query_pec(cols)
    assert "tb_ods_cidadaos_vinculados" not in sql_main
    assert "tb_acomp_cidadaos_vinculados" not in sql_main
    assert "v." not in sql_main
    assert "0 AS tem_vinculo_v" in sql_main

    sql_end = _construir_query_enderecos_pec(cols)
    assert "tb_ods_cidadaos_vinculados" not in sql_end
    assert "tb_acomp_cidadaos_vinculados" not in sql_end
    assert "v." not in sql_end


def test_colunas_parciais_em_tb_ods_cidadaos_vinculados():
    cols = {
        **COLS_BASE_PEC,
        "tb_ods_cidadaos_vinculados": {"co_cidadao", "ds_logradouro_domicilio", "nu_cnes_vinc_equipe"},
    }
    sql_main = _construir_query_pec(cols)
    assert "v.ds_logradouro_domicilio" in sql_main
    assert "v.nu_cnes_vinc_equipe" in sql_main
    # Colunas ausentes não devem ser referenciadas na query
    assert "v.ds_logradouro_tb_cidadao" not in sql_main
    assert "v.no_bairro_domicilio" not in sql_main
    assert "v.st_mudanca_territorio" not in sql_main


def test_geradores_aleatorios_nao_sao_procedurais():
    from datetime import date
    import re
    from app.services.geradores import (
        gerar_exame_curto_aleatorio,
        gerar_numero_pedido_aleatorio,
        gerar_prontuario_aleatorio,
        gerar_protocolo_lab_aleatorio,
    )

    pronts = [gerar_prontuario_aleatorio(None, pac_id=i) for i in range(1, 21)]
    assert all(re.match(r"^PR-\d{6}$", p) for p in pronts)
    # Nunca procedural a partir do ID
    assert "PR-00001" not in pronts
    assert "PR-000001" not in pronts
    assert "1" not in pronts
    # Não sequencial (diferenças não são todas +1)
    nums_pr = [int(p.split("-")[1]) for p in pronts]
    assert len(set(nums_pr)) >= 18
    assert not all(nums_pr[i + 1] - nums_pr[i] == 1 for i in range(len(nums_pr) - 1))

    curtos = [gerar_exame_curto_aleatorio(None, exame_id=i) for i in range(1, 21)]
    assert all(re.match(r"^SL-\d{6}$", c) for c in curtos)
    assert "SL-000001" not in curtos
    nums_sl = [int(c.split("-")[1]) for c in curtos]
    assert len(set(nums_sl)) >= 18

    pedidos = [gerar_numero_pedido_aleatorio(None) for _ in range(20)]
    assert all(re.match(r"^SL-\d{6}$", p) for p in pedidos)
    assert len(set(pedidos)) >= 18

    prots = [gerar_protocolo_lab_aleatorio(date(2026, 11, 20), mestre_id=i) for i in range(1, 21)]
    assert all(re.match(r"^SL-\d{6}$", p) for p in prots)
    assert "SL-000001" not in prots
    assert len(set(prots)) >= 18


def test_reset_pacientes_pec_modo_seguro_e_total():
    import bcrypt
    from datetime import date
    import pytest
    from fastapi import HTTPException
    from sqlalchemy.pool import StaticPool
    from sqlmodel import Session, SQLModel, create_engine, select

    if not hasattr(bcrypt, "__about__"):
        bcrypt.__about__ = type("About", (), {"__version__": getattr(bcrypt, "__version__", "4.0.0")})()

    from app.core.security import hash_password
    from app.models.audit import AuditLog
    from app.models.lab_fase6 import FilaPsf, Laboratorio, SolicitacaoMestre, VagaLab
    from app.models.tfd import ExameFila, Paciente
    from app.models.user import User
    from app.services.pec_sync import (
        obter_preview_reset_pacientes_pec,
        resetar_e_ressincronizar_pacientes_pec,
    )

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    with Session(engine) as db:
        admin = User(
            username="admin_reset_pec",
            password_hash=hash_password("senha_forte_123"),
            is_superuser=True,
            must_change_password=False,
        )
        db.add(admin)

        p1 = Paciente(nome="PACIENTE SEM VINCULO", cpf="11122233344", co_seq_cidadao_pec=101)
        p2 = Paciente(nome="PACIENTE COM FILA", cpf="55566677788", co_seq_cidadao_pec=102)
        db.add_all([p1, p2])
        db.flush()

        lab = Laboratorio(nome="Lab Teste", ativo=True)
        db.add(lab)
        db.flush()
        vaga = VagaLab(laboratorio_id=lab.id, data=date(2026, 11, 20), vagas_totais=10, vagas_ocupadas=1)
        db.add(vaga)

        fp = FilaPsf(
            codigo_solicitacao="SL-2611-482917",
            paciente_id=p2.id,
            especialidade="ROTINA",
            data_solicitacao=date(2026, 11, 10),
        )
        db.add(fp)
        db.flush()
        sm = SolicitacaoMestre(
            codigo_solicitacao="SL-2611-482917",
            paciente_id=p2.id,
            data_agendada=date(2026, 11, 20),
            laboratorio_id=lab.id,
            origem_fila_id=fp.id,
        )
        db.add(sm)
        db.add(ExameFila(paciente_id=p2.id, exame="CARDIO", data_pedido=date(2026, 11, 10)))
        db.commit()

        prev = obter_preview_reset_pacientes_pec(db)
        assert prev["total_pacientes"] == 2
        assert prev["pacientes_sem_vinculo"] == 1
        assert prev["pacientes_com_vinculo"] == 1
        assert "lab_fila_psf" in prev["tabelas_vinculadas"]

        # Senha errada -> 403
        with pytest.raises(HTTPException) as exc:
            resetar_e_ressincronizar_pacientes_pec(
                db,
                limpar_vinculos_operacionais=False,
                disparar_sync=False,
                admin=admin,
                senha="errada",
                confirmacao_explicita=True,
            )
        assert exc.value.status_code == 403

        # Modo seguro: remove p1, preserva p2
        r_seg = resetar_e_ressincronizar_pacientes_pec(
            db,
            limpar_vinculos_operacionais=False,
            disparar_sync=False,
            admin=admin,
            senha="senha_forte_123",
            confirmacao_explicita=True,
        )
        assert r_seg["ok"] is True
        assert r_seg["pacientes_removidos"] == 1
        assert r_seg["pacientes_preservados"] == 1
        assert len(db.exec(select(Paciente)).all()) == 1

        # Modo total: limpa vínculos operacionais, zera vagas e remove p2 também
        r_tot = resetar_e_ressincronizar_pacientes_pec(
            db,
            limpar_vinculos_operacionais=True,
            disparar_sync=False,
            admin=admin,
            senha="senha_forte_123",
            confirmacao_explicita=True,
        )
        assert r_tot["ok"] is True
        assert r_tot["pacientes_removidos"] == 1
        assert len(db.exec(select(Paciente)).all()) == 0
        assert len(db.exec(select(FilaPsf)).all()) == 0
        assert len(db.exec(select(SolicitacaoMestre)).all()) == 0
        assert len(db.exec(select(ExameFila)).all()) == 0
        db.refresh(vaga)
        assert vaga.vagas_ocupadas == 0
        logs = db.exec(select(AuditLog).where(AuditLog.action == "DATA_PEC_RESET_RESYNC")).all()
        assert len(logs) == 2


def test_paciente_mae_pai_e_pec_no_pai():
    """Garante que PacienteIn/Out suportam nascimento, nome_mae e nome_pai e PEC adapta query."""
    from datetime import date
    from app.schemas.tfd import PacienteIn, PacienteOut
    from app.models.tfd import Paciente

    p_in = PacienteIn(
        nome="JOAO DA SILVA",
        nascimento=date(1990, 5, 10),
        nome_mae="MARIA DA SILVA",
        nome_pai="JOSE DA SILVA",
    )
    pac = Paciente(**p_in.model_dump())
    pac.id = 1
    out = PacienteOut.model_validate(pac, from_attributes=True)
    assert out.nascimento == date(1990, 5, 10)
    assert out.nome_mae == "MARIA DA SILVA"
    assert out.nome_pai == "JOSE DA SILVA"

    cols_com_pai = {
        **COLS_BASE_PEC,
        "tb_cidadao": {*COLS_BASE_PEC["tb_cidadao"], "no_pai"},
    }
    sql_com = _construir_query_pec(cols_com_pai)
    sql_sem = _construir_query_pec(COLS_BASE_PEC)
    assert "c.no_pai" in sql_com
    assert "'' AS no_pai" in sql_sem


# ---------------------------------------------------------------------------
# Regressão: divergência de unidade/eSF/ACS (mudança de território no PEC)
# Caso real: paciente que saiu do PSF Cidade Nova para o PSF Recanto do Lago,
# mas o snapshot do DW (tb_ods_cidadaos_vinculados) ainda aponta a equipe antiga
# e a última visita domiciliar (2021) apontava o ACS antigo.
# ---------------------------------------------------------------------------

def _cols_com_vinculo_vigente() -> dict:
    return {
        **COLS_BASE_PEC,
        "tb_cidadao": {*COLS_BASE_PEC["tb_cidadao"], "nu_micro_area"},
        "tb_cidadao_vinculacao_equipe": set(COLS_VINCULO_VIGENTE),
        "tb_cidadao_nucleo_familiar": set(COLS_NUCLEO_FAMILIAR),
        "tb_familia": set(COLS_FAMILIA),
        "tb_ods_cidadaos_vinculados": set(COLS_VINCULADOS_COMPLETO),
        "tb_dim_profissional": {"co_seq_dim_profissional", "nu_cns", "no_profissional"},
        "tb_dim_cbo": {"co_seq_dim_cbo", "nu_cbo"},
        "tb_fat_visita_domiciliar": {
            "co_seq_fat_visita_domiciliar",
            "co_fat_cidadao_pec",
            "co_dim_profissional",
            "co_dim_equipe",
            "co_dim_cbo",
            "nu_micro_area",
            "co_dim_tempo",
        },
    }


def test_vinculo_vigente_tem_prioridade_sobre_snapshot_do_dw():
    sql = _construir_query_pec(_cols_com_vinculo_vigente())

    # Cadastro individual vigente entra como fonte primária de equipe/unidade
    assert "LEFT JOIN LATERAL (SELECT ve.nu_ine, ve.nu_cnes, " in sql
    assert "FROM tb_cidadao_vinculacao_equipe ve" in sql
    assert "COALESCE(ve.st_saida_cadastro_obito, 0) = 0" in sql
    assert "COALESCE(ve.st_saida_cadastro_territorio, 0) = 0" in sql

    # Ordem do COALESCE: ve -> família -> snapshot (ODS/fat)
    assert "COALESCE(NULLIF(TRIM(ve.nu_ine), ''), NULLIF(TRIM(fam.nu_ine), ''), COALESCE(NULLIF(TRIM(v.nu_ine_vinc_equipe::text)" in sql
    assert "COALESCE(NULLIF(TRIM(ve.nu_cnes), ''), NULLIF(TRIM(fam.nu_cnes), ''), COALESCE(NULLIF(TRIM(v.nu_cnes_vinc_equipe::text)" in sql

    # Microárea do cadastro individual vem antes da microárea do domicílio congelado
    assert sql.index("NULLIF(TRIM(c.nu_micro_area::text), '')") < sql.index("v.nu_micro_area_domicilio")


def test_familia_e_fallback_quando_cadastro_individual_nao_tem_ine():
    cols = {
        **COLS_BASE_PEC,
        "tb_cidadao": {*COLS_BASE_PEC["tb_cidadao"], "nu_micro_area"},
        "tb_cidadao_nucleo_familiar": set(COLS_NUCLEO_FAMILIAR),
        "tb_familia": set(COLS_FAMILIA),
    }
    sql = _construir_query_pec(cols)
    assert "JOIN tb_familia tf ON tf.co_seq_familia = cnf_fam.co_familia" in sql
    assert "COALESCE(NULLIF(TRIM(fam.nu_ine), '')," in sql
    assert "tb_cidadao_vinculacao_equipe" not in sql


def test_acs_do_nucleo_familiar_aceita_cbo_322255():
    """Municípios codificam o ACS como 322255 (Técnico em ACS) no PEC 5."""
    sql = _construir_query_pec(_cols_com_vinculo_vigente())
    assert "LIKE '5151%'" in sql
    assert "= '322255'" in sql
    # Prefere o núcleo familiar da equipe vigente
    assert "CASE WHEN NULLIF(TRIM(cnf_sub.nu_ine::text), '') = COALESCE(NULLIF(TRIM(ve.nu_ine), ''), NULLIF(TRIM(fam.nu_ine), '')) THEN 0 ELSE 1 END" in sql
    assert "nu_ine_acs" in sql


def test_visita_domiciliar_nao_herda_acs_de_outra_equipe():
    sql = _construir_query_pec(_cols_com_vinculo_vigente())
    assert "JOIN tb_dim_equipe fat_vd_eq ON fat_vd_eq.co_seq_dim_equipe = fat_vd_sub.co_dim_equipe" in sql
    assert "NULLIF(TRIM(fat_vd_eq.nu_ine::text), '') = COALESCE(NULLIF(TRIM(ve.nu_ine), ''), NULLIF(TRIM(fam.nu_ine), ''))" in sql


def test_acs_do_nucleo_familiar_aceita_cbo_vazio_e_prefere_acs():
    """CBO vazio não pode descartar o ACS da família.

    Muitas bases gravam o vínculo do ACS no núcleo familiar sem o CBO. A query
    aceita a linha e ordena: CBO de ACS (0) > CBO vazio (1) > outro (2).
    """
    sql = _construir_query_pec(_cols_com_vinculo_vigente())

    assert "(NULLIF(TRIM(cnf_sub.nu_cbo2002::text), '') IS NULL" in sql
    assert "WHEN NULLIF(TRIM(cnf_sub.nu_cbo2002::text), '') IS NULL THEN 1" in sql
    assert "cnf_sub.st_mudou_se" in sql


def test_mapa_acs_por_visitas_usa_o_acs_dominante_da_microarea():
    """O mapa não pode trocar a microárea inteira pela última visita."""
    from app.services.pec_sync import _carregar_mapa_acs_visitas_pec

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def mappings(self):
            return self._rows

    class _Conn:
        def __init__(self, rows):
            self.rows = rows
            self.sqls = []

        def execute(self, stmt):
            self.sqls.append(str(stmt))
            return _Result(self.rows)

    cols = {
        "tb_fat_visita_domiciliar": {
            "co_dim_equipe",
            "co_dim_profissional",
            "co_dim_cbo",
            "nu_micro_area",
            "co_dim_tempo",
            "co_seq_fat_visita_domiciliar",
        },
        "tb_dim_equipe": {"co_seq_dim_equipe", "nu_ine"},
        "tb_dim_profissional": {"co_seq_dim_profissional", "no_profissional"},
        "tb_dim_cbo": {"co_seq_dim_cbo", "nu_cbo"},
    }
    rows = [
        {
            "nu_ine": "0000245410",
            "microarea": "25",
            "no_acs": "Jeice Soares Silveira",
            "visitas": 12904,
        },
        {
            "nu_ine": "0000245410",
            "microarea": "25",
            "no_acs": "Karine Daniane Antunes Silva",
            "visitas": 3734,
        },
    ]
    conn = _Conn(rows)
    mapa = _carregar_mapa_acs_visitas_pec(conn, cols)

    assert mapa[("0000245410", "25")] == "Jeice Soares Silveira"
    assert "NOT IN ('-', '--')" in conn.sqls[0]


def test_query_pec_prefere_municipio_do_cadastro_individual_sobre_domicilio():
    """Município do cadastro individual vigente vem antes do domicílio do DW.

    O domicílio costuma continuar no município da família (ex.: Guapé) mesmo
    quando o cidadão já se mudou; sem essa ordem, a mudança não é detectada.
    """
    cols = {
        **COLS_BASE_PEC,
        "tb_ods_cidadaos_vinculados": set(COLS_VINCULADOS_COMPLETO),
    }
    sql = _construir_query_pec(cols)

    assert sql.index("no_municipio_tb_cidadao::text") < sql.index(
        "no_municipio_domicilio::text"
    )


def test_query_pec_usa_ficha_como_fallback_para_fora_area():
    cols = {
        **COLS_BASE_PEC,
        "tb_cds_cad_individual": {
            "co_cidadao",
            "st_fora_area",
            "st_ficha_inativa",
        },
    }
    sql = _construir_query_pec(cols)

    assert "fci.st_fora_area::text" in sql
    assert "AS st_fora_area_pec" in sql


def test_resolver_acs_linha_prefere_mapa_quando_nucleo_e_de_outra_equipe():
    mapa = {("0000245453", "15"): "Suellen Aparecida Dutra Florencio"}

    # Núcleo familiar de outra equipe (Josiane / Cidade Nova) -> mapa vence
    row = {"no_acs_pec": "Josiane Cristina Souza Moreira de Oliveira", "nu_ine_acs": "0000245437"}
    assert _resolver_acs_linha(row, "0000245453", "15", mapa) == "Suellen Aparecida Dutra Florencio"

    # Núcleo familiar coerente com a equipe vigente -> mantém
    row = {"no_acs_pec": "Suellen Aparecida Dutra Florencio", "nu_ine_acs": "0000245453"}
    assert _resolver_acs_linha(row, "0000245453", "15", mapa) == "Suellen Aparecida Dutra Florencio"

    # Sem ACS no núcleo -> mapa preenche
    assert _resolver_acs_linha({}, "0000245453", "15", mapa) == "Suellen Aparecida Dutra Florencio"

    # Sem nada no mapa -> mantém o que veio do núcleo
    assert _resolver_acs_linha({"no_acs_pec": "Fulano"}, "0000245453", "99", mapa) == "Fulano"
