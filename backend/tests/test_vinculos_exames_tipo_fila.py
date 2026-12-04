"""Vínculo explícito de exames a um tipo de serviço (fila).

Cobre o seletor "Exames liberados neste serviço" da tela de Organização de
Tipos de Serviço: exames locais sem código SIGTAP (99...) vinculados a uma
fila devem aparecer no catálogo e ser aceitos no lançamento, mesmo fora dos
prefixos SIGTAP configurados.
"""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.lab_exames import SigtapProcedimento
from app.models.tfd import ProcedimentoCatalogo, TipoFila
from app.models.user import User
from app.services.marcacao_direta_service import validar_codigo_exame_autorizado_fila_tfd


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(
            User(
                id=1,
                username="admin_filas",
                nome="Admin Filas",
                password_hash="x",
                telas="tfd,tfd_exames,cfg_filas,tfd_catalogo",
                acoes="{}",
                is_superuser=True,
                ativo=True,
            )
        )
        db.add(
            TipoFila(
                id=10,
                codigo="GASTRO",
                nome="GASTROENTEROLOGIA",
                tipo_fila="REGULACAO_GERAL",
                ativo=True,
                prefixos_sigtap="0209",
                excluir_prefixos_sigtap="0202",
            )
        )
        db.add(
            SigtapProcedimento(
                id=1,
                codigo="9900000001",
                descricao="ENDOSCOPIA DIGESTIVA ALTA",
                sem_codigo_especifico=True,
                grupo_codigo="99",
                subgrupo_codigo="9999",
                competencia="2026-01",
            )
        )
        db.add(
            SigtapProcedimento(
                id=2,
                codigo="0209010029",
                descricao="ENDOSCOPIA DIGESTIVA ALTA DIAGNOSTICA",
                grupo_codigo="02",
                subgrupo_codigo="0209",
                competencia="2026-01",
            )
        )
        db.add(
            SigtapProcedimento(
                id=3,
                codigo="0202020380",
                descricao="HEMOGRAMA COMPLETO",
                grupo_codigo="02",
                subgrupo_codigo="0202",
                competencia="2026-01",
            )
        )
        db.commit()
        yield db


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


def _client(db: Session) -> TestClient:
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user_senha_ok] = lambda: db.get(User, 1)
    return TestClient(app)


def _payload_tipo(**extra) -> dict:
    base = {
        "codigo": "GASTRO",
        "nome": "GASTROENTEROLOGIA",
        "tipo_fila": "REGULACAO_GERAL",
        "ativo": True,
        "prefixos_sigtap": "0209",
        "excluir_prefixos_sigtap": "0202",
    }
    base.update(extra)
    return base


def test_vinculo_persiste_e_retorna_detalhes(session: Session):
    client = _client(session)

    salvo = client.put(
        "/api/tfd/tipos/10",
        json=_payload_tipo(procedimentos_vinculados='["9900000001"]'),
    )
    assert salvo.status_code == 200, salvo.text
    dados = salvo.json()
    assert dados["procedimentos_vinculados"] == '["9900000001"]'
    assert dados["procedimentos_detalhes"] == [
        {
            "codigo": "9900000001",
            "nome": "ENDOSCOPIA DIGESTIVA ALTA",
            "sem_codigo_especifico": True,
            "codigo_faturamento_sigtap": "",
        }
    ]

    session.expire_all()
    tipo = session.get(TipoFila, 10)
    assert tipo.procedimentos_vinculados == '["9900000001"]'


def test_atualizacao_parcial_preserva_vinculos_e_regras(session: Session):
    client = _client(session)
    client.put(
        "/api/tfd/tipos/10",
        json=_payload_tipo(
            cbos_permitidos='["225120"]',
            procedimentos_vinculados='["9900000001"]',
            prefixos_sigtap="0209",
        ),
    )

    # Simula a tela de catálogo, que envia apenas nome/código/ativo.
    resp = client.put(
        "/api/tfd/tipos/10",
        json={"codigo": "GASTRO", "nome": "GASTROENTEROLOGIA", "ativo": True},
    )
    assert resp.status_code == 200, resp.text
    dados = resp.json()
    assert dados["procedimentos_vinculados"] == '["9900000001"]'
    assert dados["cbos_permitidos"] == '["225120"]'
    assert dados["prefixos_sigtap"] == "0209"

    session.expire_all()
    tipo = session.get(TipoFila, 10)
    assert tipo.procedimentos_vinculados == '["9900000001"]'
    assert tipo.cbos_permitidos == '["225120"]'


def test_catalogo_da_fila_inclui_exame_local_sem_sigtap(session: Session):
    client = _client(session)
    client.put(
        "/api/tfd/tipos/10",
        json=_payload_tipo(
            procedimentos_vinculados='["9900000001"]',
        ),
    )

    catalogo = client.get(
        "/api/tfd/exames/catalogo", params={"tipo_fila": "GASTROENTEROLOGIA"}
    )
    assert catalogo.status_code == 200, catalogo.text
    codigos = {item["codigo_procedimento"] for item in catalogo.json()}
    assert "9900000001" in codigos
    # O exame de sangue continua excluído pelo prefixo 0202.
    assert "0202020380" not in codigos

    busca = client.get(
        "/api/tfd/exames/catalogo",
        params={"tipo_fila": "GASTROENTEROLOGIA", "q": "endoscopia"},
    )
    assert busca.status_code == 200, busca.text
    assert "9900000001" in {item["codigo_procedimento"] for item in busca.json()}


def test_validacao_aceita_exame_vinculado_e_bloqueia_nao_vinculado(session: Session):
    client = _client(session)
    client.put(
        "/api/tfd/tipos/10",
        json=_payload_tipo(procedimentos_vinculados='["9900000001"]'),
    )

    # Vinculado: liberado mesmo sem prefixo SIGTAP correspondente.
    validar_codigo_exame_autorizado_fila_tfd(
        session,
        codigo_procedimento="9900000001",
        tipo_fila_nome="GASTROENTEROLOGIA",
    )

    # Não vinculado e fora dos prefixos: bloqueado com a mensagem da fila.
    with pytest.raises(Exception) as exc:
        validar_codigo_exame_autorizado_fila_tfd(
            session,
            codigo_procedimento="0204030101",
            tipo_fila_nome="GASTROENTEROLOGIA",
        )
    assert "não está autorizado" in str(exc.value)


def test_validacao_aceita_codigo_local_do_catalogo_da_fila(session: Session):
    """Hotfix: código local exibido no catálogo da fila pode ser lançado.

    Não é preciso preencher ``procedimentos_vinculados`` em todas as filas.
    O código oficial de faturamento continua sendo exigido apenas no BPA.
    """
    session.add(
        ProcedimentoCatalogo(
            codigo="9900000002",
            nome="EXAME LOCAL DA GASTRO",
            tipo_fila="GASTROENTEROLOGIA",
            ativo=True,
        )
    )
    session.add(
        ProcedimentoCatalogo(
            codigo="9900000003",
            nome="EXAME LOCAL DE OUTRA FILA",
            tipo_fila="CARDIOLOGIA",
            ativo=True,
        )
    )
    session.commit()

    # Pelo nome da fila.
    validar_codigo_exame_autorizado_fila_tfd(
        session,
        codigo_procedimento="9900000002",
        tipo_fila_nome="GASTROENTEROLOGIA",
    )

    # Pelo id da fila (caminho preferencial quando o frontend envia fila_id).
    validar_codigo_exame_autorizado_fila_tfd(
        session,
        codigo_procedimento="9900000002",
        tipo_fila_nome=None,
        fila_id=10,
    )

    # Código local de outra fila continua bloqueado.
    with pytest.raises(Exception) as exc:
        validar_codigo_exame_autorizado_fila_tfd(
            session,
            codigo_procedimento="9900000003",
            tipo_fila_nome="GASTROENTEROLOGIA",
        )
    assert "não está autorizado" in str(exc.value)


def test_criacao_de_exame_local_sem_codigo_gera_identificador(session: Session):
    client = _client(session)
    resp = client.post(
        "/api/lab/sigtap",
        json={"codigo": "", "descricao": "COLONOSCOPIA", "sem_codigo_especifico": True},
    )
    assert resp.status_code == 201, resp.text
    dados = resp.json()
    assert dados["codigo"].startswith("99")
    assert dados["sem_codigo_especifico"] is True
