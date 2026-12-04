"""Testes da consulta read-only de composição familiar no e-SUS PEC."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import app.services.pec_familia as pf


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def first(self):
        return self._rows[0] if self._rows else None

    def mappings(self):
        return self

    def all(self):
        return self._rows


class _FakeConn:
    def __init__(self, handler):
        self._handler = handler
        self.closed = False

    def execute(self, stmt, params=None):
        return _FakeResult(self._handler(str(stmt), params or {}))

    def close(self):
        self.closed = True


def _paciente(**kwargs):
    base = dict(co_seq_cidadao_pec=9001, cpf="", cns="")
    base.update(kwargs)
    return SimpleNamespace(**base)


def _preparar(monkeypatch, meta, handler):
    conn = _FakeConn(handler)
    monkeypatch.setattr(pf, "_tabelas_colunas", lambda _conn: meta)
    import app.services.pec as pec

    monkeypatch.setattr(pec, "_pg", lambda: (conn, "dsn-fake"))
    monkeypatch.setattr(pf, "_correlacionar_cadastros_locais", lambda _membros: None)
    return conn


def test_familia_via_nucleo_familiar_com_parentesco(monkeypatch):
    meta = {
        "tb_cidadao": {
            "co_seq_cidadao",
            "no_cidadao",
            "nu_cpf",
            "nu_cns",
            "dt_nascimento",
            "no_sexo",
            "no_mae",
        },
        "tb_cidadao_nucleo_familiar": {
            "co_seq_cidadao_nucleo_familiar",
            "co_cidadao",
            "co_familia",
            "co_grau_parentesco",
            "st_responsavel",
            "dt_ultima_atualizacao",
        },
        "tb_grau_parentesco": {"co_grau_parentesco", "no_grau_parentesco"},
        "tb_familia": {
            "co_seq_familia",
            "nu_ine",
            "qt_membro",
            "nu_cpf_cns_responsavel",
            "st_domicilio_ativo",
        },
    }

    def handler(sql: str, params: dict):
        if "SELECT c.co_seq_cidadao FROM tb_cidadao c WHERE" in sql:
            return [(9001,)]
        if "SELECT co_familia FROM tb_cidadao_nucleo_familiar" in sql:
            return [(77,)]
        if "FROM tb_cidadao_nucleo_familiar cnf" in sql:
            return [
                {
                    "co_seq_cidadao": 9001,
                    "nome": "MARIA SILVA",
                    "nome_social": "",
                    "cpf": "111",
                    "cns": "222",
                    "nascimento": date(1980, 1, 1),
                    "sexo": "F",
                    "nome_mae": "ANA SILVA",
                    "parentesco": "Responsável pelo domicílio",
                    "responsavel": "true",
                },
                {
                    "co_seq_cidadao": 9002,
                    "nome": "JOSE SILVA",
                    "nome_social": "",
                    "cpf": "",
                    "cns": "333",
                    "nascimento": date(2010, 5, 5),
                    "sexo": "M",
                    "nome_mae": "MARIA SILVA",
                    "parentesco": "Filho",
                    "responsavel": "false",
                },
            ]
        if "FROM tb_familia WHERE" in sql:
            return [
                {
                    "ine": "0001234567",
                    "qtd_membros": 2,
                    "responsavel_cpf_cns": "222",
                    "domicilio_ativo": True,
                }
            ]
        return []

    _preparar(monkeypatch, meta, handler)
    out = pf.buscar_familia_pec(_paciente())

    assert out["disponivel"] is True
    assert out["familia_id"] == 77
    assert len(out["integrantes"]) == 2
    assert out["integrantes"][0]["parentesco"] == "Responsável pelo domicílio"
    assert out["integrantes"][0]["responsavel"] == "true"
    assert out["integrantes"][0]["nascimento"] == "1980-01-01"
    assert out["familia"]["ine"] == "0001234567"
    assert out["familia"]["qtd_membros"] == 2


def test_sem_permissao_nas_tabelas_de_familia(monkeypatch):
    meta = {
        "tb_cidadao": {"co_seq_cidadao", "no_cidadao", "nu_cpf", "nu_cns"},
    }

    def handler(sql: str, params: dict):
        if "FROM tb_cidadao c WHERE" in sql:
            return [(9001,)]
        return []

    _preparar(monkeypatch, meta, handler)
    out = pf.buscar_familia_pec(_paciente())

    assert out["disponivel"] is False
    assert "GRANT SELECT" in out["motivo"]


def test_familia_fallback_parentesco_quando_dimensao_vazia(monkeypatch):
    meta = {
        "tb_cidadao": {
            "co_seq_cidadao",
            "no_cidadao",
            "nu_cpf",
            "nu_cns",
            "dt_nascimento",
            "no_sexo",
            "no_mae",
        },
        "tb_cidadao_nucleo_familiar": {
            "co_seq_cidadao_nucleo_familiar",
            "co_cidadao",
            "co_familia",
            "co_grau_parentesco",
            "st_responsavel",
            "dt_ultima_atualizacao",
        },
    }

    def handler(sql: str, params: dict):
        if "FROM tb_cidadao c WHERE" in sql:
            return [(9001,)]
        if "SELECT co_familia FROM tb_cidadao_nucleo_familiar" in sql:
            return [(99,)]
        if "FROM tb_cidadao_nucleo_familiar cnf" in sql:
            return [
                {
                    "co_seq_cidadao": 9001,
                    "nome": "MARIA SILVA",
                    "nome_social": "",
                    "cpf": "",
                    "cns": "222",
                    "nascimento": date(1980, 1, 1),
                    "sexo": "F",
                    "nome_mae": "ANA SILVA",
                    "parentesco": "",
                    "grau_codigo": None,
                    "responsavel": "1",
                },
                {
                    "co_seq_cidadao": 9002,
                    "nome": "JOSE SILVA",
                    "nome_social": "",
                    "cpf": "",
                    "cns": "333",
                    "nascimento": date(2010, 5, 5),
                    "sexo": "M",
                    "nome_mae": "MARIA SILVA",
                    "parentesco": "",
                    "grau_codigo": 138,
                    "responsavel": "0",
                },
            ]
        return []

    _preparar(monkeypatch, meta, handler)
    out = pf.buscar_familia_pec(_paciente())

    assert out["disponivel"] is True
    assert out["integrantes"][0]["parentesco"] == "Responsável familiar"
    assert out["integrantes"][1]["parentesco"] == "Filho(a)"


def test_familia_via_tabela_legada_familia_cidadao(monkeypatch):
    meta = {
        "tb_cidadao": {
            "co_seq_cidadao",
            "no_cidadao",
            "nu_cpf",
            "nu_cns",
            "dt_nascimento",
            "no_sexo",
            "no_mae",
        },
        "tb_familia_cidadao": {
            "co_familia",
            "co_cidadao",
            "ds_parentesco",
            "st_responsavel",
        },
    }

    def handler(sql: str, params: dict):
        if "FROM tb_cidadao c WHERE" in sql:
            return [(9001,)]
        if "SELECT co_familia FROM tb_familia_cidadao" in sql:
            return [(55,)]
        if "FROM tb_familia_cidadao fc" in sql:
            return [
                {
                    "co_seq_cidadao": 9001,
                    "nome": "MARIA SILVA",
                    "nome_social": "",
                    "cpf": "",
                    "cns": "222",
                    "nascimento": date(1980, 1, 1),
                    "sexo": "F",
                    "nome_mae": "ANA SILVA",
                    "parentesco": "Responsável",
                    "responsavel": "1",
                }
            ]
        return []

    _preparar(monkeypatch, meta, handler)
    out = pf.buscar_familia_pec(_paciente())

    assert out["disponivel"] is True
    assert out["familia_id"] == 55
    assert out["integrantes"][0]["parentesco"] == "Responsável"
