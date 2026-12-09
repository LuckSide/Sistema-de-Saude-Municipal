"""Exames locais de laboratório sem código SIGTAP no contrato local.

Cobre o caso do CA 15-3 / D-Dímero: são procedimentos manuais (código 99...)
que não existem na tabela SIGTAP, mas precisam continuar lançáveis nas filas
de exames de sangue e no faturamento pelo contrato local.
"""

import json

import pytest
from fastapi import HTTPException
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.api.v1.lab import listar_sigtap
from app.models.lab_exames import SigtapProcedimento
from app.models.settings import SystemSettings
from app.models.tfd import TipoFila
from app.services.marcacao_direta_service import (
    resolver_filtro_exames_tipo_lancamento,
    validar_exames_autorizados_tipo_lancamento,
)

COD_CA_153 = "9999900275"
COD_CA_199 = "9999900276"
COD_D_DIMERO = "9999999383"
COD_OUTRA_FILA = "9999900999"


@pytest.fixture(name="db")
def db_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(
            SystemSettings(
                id=1,
                exames_por_tipo_fila_json=json.dumps(
                    {
                        # Lista oficial da fila SEM o código local do CA 15-3.
                        "EX. LAB. SECRETARIA": ["0202010317", "0202010473"],
                        # Tipo de marcação direta SECRETARIA (lista oficial).
                        "SECRETARIA": ["0202010317"],
                    }
                ),
            )
        )
        session.add(
            TipoFila(
                nome="EX. LAB. SECRETARIA",
                codigo="29",
                tipo_fila="EXAME_LABORATORIAL",
                prefixos_sigtap="0202",
                ativo=True,
            )
        )
        session.add(
            TipoFila(
                nome="SECRETARIA",
                codigo="SECRETARIA",
                tipo_fila="MARCACAO_DIRETA",
                ativo=True,
            )
        )
        session.add_all(
            [
                SigtapProcedimento(
                    codigo="0202010317",
                    descricao="DOSAGEM DE CREATININA",
                    instrumento="BPA-I",
                    valor_sa=3.7,
                ),
                SigtapProcedimento(
                    codigo="0202010473",
                    descricao="HEMOGRAMA COMPLETO",
                    instrumento="BPA-I",
                    valor_sa=4.11,
                ),
                SigtapProcedimento(
                    codigo=COD_CA_153,
                    descricao="DOSAGEM DO ANTÍGENO CA 15-3",
                    instrumento="BPA-I",
                    grupo_codigo="02",
                    subgrupo_codigo="0202",
                    sem_codigo_especifico=True,
                    origem_manual=True,
                    tipos_fila_permitidos="EX. LAB. SECRETARIA",
                    valor_sa=18.91,
                ),
                SigtapProcedimento(
                    codigo=COD_D_DIMERO,
                    descricao="D-DÍMERO",
                    instrumento="BPA-C",
                    grupo_codigo="02",
                    subgrupo_codigo="0202",
                    sem_codigo_especifico=True,
                    origem_manual=True,
                    tipos_fila_permitidos="",
                    valor_sa=15.0,
                ),
                SigtapProcedimento(
                    # Exame local legado (sem flag sem_codigo_especifico).
                    codigo=COD_CA_199,
                    descricao="DOSAGEM DO ANTIGENO CA 19-9",
                    instrumento="BPA-I",
                    grupo_codigo="99",
                    subgrupo_codigo="9999",
                    tipos_fila_permitidos="",
                    valor_sa=18.91,
                ),
                SigtapProcedimento(
                    codigo=COD_OUTRA_FILA,
                    descricao="EXAME LOCAL DE OUTRA FILA",
                    instrumento="BPA-C",
                    grupo_codigo="02",
                    sem_codigo_especifico=True,
                    origem_manual=True,
                    tipos_fila_permitidos="EX. LAB. PSF ROTINA",
                    valor_sa=10.0,
                ),
                SigtapProcedimento(
                    codigo="9999900120",
                    descricao="DESLOCAMENTO PACIENTE - CAMPINAS (17 X 50KM)",
                    instrumento="BPA-I",
                    grupo_codigo="99",
                    subgrupo_codigo="9999",
                    sem_codigo_especifico=True,
                    origem_manual=True,
                    tipos_fila_permitidos="",
                    codigo_faturamento_sigtap="0803010125",
                ),
            ]
        )
        session.commit()
        yield session


def _proc(db: Session, codigo: str) -> SigtapProcedimento:
    proc = db.exec(
        select(SigtapProcedimento).where(SigtapProcedimento.codigo == codigo)
    ).one()
    return proc


def _listar(db: Session, **overrides):
    params = dict(
        q="",
        instrumento=None,
        apenas_laboratoriais=True,
        tipo_fila="",
        fila_id=None,
        tipo_servico_id=None,
        tipo_marcacao_direta_id=None,
        grupo_codigo="",
        subgrupo_codigo="",
        cbo="",
        page=1,
        limit=100000,
        db=db,
        _=None,
    )
    params.update(overrides)
    return listar_sigtap(**params)


def test_filtro_libera_exame_local_da_fila_mesmo_fora_da_lista_oficial(db: Session):
    filtro = resolver_filtro_exames_tipo_lancamento(
        db, tipo_fila_nome="EX. LAB. SECRETARIA"
    )

    assert filtro.tem_restricao is True
    # CA 15-3 não está na lista oficial, mas é local e pertence à fila.
    assert filtro.permite(COD_CA_153) is True
    # Exame local sem fila restrita também continua liberado.
    assert filtro.permite(COD_D_DIMERO) is True
    # Exame local legado (grupo 99, sem flag sem_codigo_especifico) também.
    assert filtro.permite(COD_CA_199) is True
    # Exame local de outra fila NÃO vaza para esta fila.
    assert filtro.permite(COD_OUTRA_FILA) is False
    # Deslocamento (grupo 99) não é exame de sangue e nunca entra na fila lab.
    assert filtro.permite("9999900120") is False
    # Códigos oficiais seguem a lista normalmente.
    assert filtro.permite("0202010317") is True


def test_validacao_de_lancamento_aceita_local_do_contrato(db: Session):
    ca = _proc(db, COD_CA_153)
    ca199 = _proc(db, COD_CA_199)
    outra_fila = _proc(db, COD_OUTRA_FILA)

    # Não deve levantar para exames locais pertencentes à fila/contrato.
    validar_exames_autorizados_tipo_lancamento(
        db, [ca.id], tipo_fila_nome="EX. LAB. SECRETARIA"
    )
    validar_exames_autorizados_tipo_lancamento(
        db, [ca199.id], tipo_fila_nome="EX. LAB. SECRETARIA"
    )

    with pytest.raises(HTTPException) as exc:
        validar_exames_autorizados_tipo_lancamento(
            db, [outra_fila.id], tipo_fila_nome="EX. LAB. SECRETARIA"
        )
    assert exc.value.status_code == 422


def test_listagem_da_fila_traz_exame_local_e_nao_traz_de_outra_fila(db: Session):
    pagina = _listar(
        db, tipo_fila="EX. LAB. SECRETARIA", fila_id=None
    )
    codigos = {p.codigo for p in pagina["data"]}

    assert "0202010317" in codigos
    assert COD_CA_153 in codigos
    assert COD_CA_199 in codigos
    assert COD_D_DIMERO in codigos
    assert COD_OUTRA_FILA not in codigos
    assert "9999900120" not in codigos


def test_busca_laboratorial_sem_fila_traz_exames_locais(db: Session):
    pagina = _listar(db, q="ca 15")

    codigos = {p.codigo for p in pagina["data"]}
    assert COD_CA_153 in codigos

    pagina_ddimero = _listar(db, q="d-dimero")
    assert COD_D_DIMERO in {p.codigo for p in pagina_ddimero["data"]}

    pagina_ca199 = _listar(db, q="ca 19")
    assert COD_CA_199 in {p.codigo for p in pagina_ca199["data"]}

    pagina_deslocamento = _listar(db, q="deslocamento")
    assert "9999900120" not in {p.codigo for p in pagina_deslocamento["data"]}


def test_tipo_marcacao_direta_secretaria_tambem_libera_local_da_secretaria(
    db: Session,
):
    filtro = resolver_filtro_exames_tipo_lancamento(
        db, tipo_marcacao_id=None, tipo_fila_nome="SECRETARIA"
    )

    assert filtro.origem == "lista"
    # O nome curto "SECRETARIA" casa com "EX. LAB. SECRETARIA" do exame local.
    assert filtro.permite(COD_CA_153) is True
