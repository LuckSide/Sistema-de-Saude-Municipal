"""Testes de regressão para:
1. Bloqueio estrito de exames não autorizados para o tipo de lançamento (Marcação Direta / Fila PSF / Edição).
2. Restrição da listagem de unidades (/unidades-saude) quando o usuário está travado para um PSF.
"""

from datetime import date, timedelta
from decimal import Decimal
import json

import pytest
from fastapi import HTTPException
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.api.v1.cadastros_saude import listar_unidades
from app.api.v1.lab import listar_sigtap
from app.api.v1.lab_fase6 import atualizar_fila, criar_fila
from app.models.cadastros_saude import UnidadeSaude
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import Laboratorio, VagaLab
from app.models.settings import SystemSettings
from app.models.tfd import Paciente, TipoFila
from app.models.user import User
from app.schemas import UserCreate, UserUpdate
from app.schemas.lab_fase6 import FilaPsfIn, FilaPsfUpdateIn, LabTipoMarcacaoDiretaIn
from app.services.lab_fase6 import criar_solicitacao_mestre, editar_pedido_exames
from app.services.marcacao_direta_service import criar_tipo, validar_codigo_exame_autorizado_fila_tfd
from app.services.users import create_user, to_out, update_user, validar_trava_psf_usuario


@pytest.fixture(name="db")
def db_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _setup_cenario_b12(db: Session):
    u1 = UnidadeSaude(nome="PSF Central", cnes="1111111", ativo=True)
    u2 = UnidadeSaude(nome="PSF Rural", cnes="2222222", ativo=True)
    db.add_all([u1, u2])
    db.commit()
    db.refresh(u1)
    db.refresh(u2)

    lab = Laboratorio(nome="Lab Teste", ativo=True)
    db.add(lab)
    db.commit()
    db.refresh(lab)

    amanha = date.today() + timedelta(days=1)
    vaga = VagaLab(
        laboratorio_id=lab.id,
        data=amanha,
        vagas_totais=20,
        vagas_ocupadas=0,
        vagas_diretas_limite=20,
        vagas_diretas_ocupadas=0,
    )
    db.add(vaga)

    pac = Paciente(nome="Paciente Teste B12", cpf="12345678901", ativo=True)
    db.add(pac)

    proc_hemo = SigtapProcedimento(
        codigo="0202020380",
        descricao="HEMOGRAMA COMPLETO",
        valor_sa=5.0,
    )
    proc_b12 = SigtapProcedimento(
        codigo="0202010600",
        descricao="DOSAGEM DE VITAMINA B12",
        valor_sa=15.0,
    )
    db.add_all([proc_hemo, proc_b12])
    db.commit()
    db.refresh(pac)
    db.refresh(proc_hemo)
    db.refresh(proc_b12)

    tipo_sec = criar_tipo(
        db,
        LabTipoMarcacaoDiretaIn(
            nome="Secretaria",
            codigo="SECRETARIA",
            limite_padrao_mensal=Decimal("1000.00"),
        ),
    )
    tipo_vazio = criar_tipo(
        db,
        LabTipoMarcacaoDiretaIn(
            nome="Secretaria Vazia",
            codigo="SEC_VAZIA",
            limite_padrao_mensal=Decimal("1000.00"),
        ),
    )

    cfg = SystemSettings(
        id=1,
        exames_habilitados_sigtap="0202020380,0202010600",
        exames_por_tipo_fila_json=json.dumps(
            {
                "Secretaria": ["0202020380"],
                "Secretaria Vazia": [],
                "Rotina Lab": ["0202020380"],
            }
        ),
    )
    db.add(cfg)
    db.commit()

    return {
        "u1": u1,
        "u2": u2,
        "lab": lab,
        "amanha": amanha,
        "pac": pac,
        "proc_hemo": proc_hemo,
        "proc_b12": proc_b12,
        "tipo_sec": tipo_sec,
        "tipo_vazio": tipo_vazio,
    }


def test_b12_nao_autorizado_na_secretaria_bloqueado_na_busca_criacao_edicao_e_fila(db: Session):
    c = _setup_cenario_b12(db)

    # 1. Busca SIGTAP filtrada pelo tipo Secretaria não deve retornar B12
    res_sec = listar_sigtap(
        q="B12",
        apenas_laboratoriais=True,
        tipo_marcacao_direta_id=c["tipo_sec"].id,
        db=db,
    )
    assert res_sec["total"] == 0
    assert res_sec["data"] == []

    # Busca de Hemograma no tipo Secretaria deve retornar normalmente
    res_hemo = listar_sigtap(
        q="HEMOGRAMA",
        apenas_laboratoriais=True,
        tipo_marcacao_direta_id=c["tipo_sec"].id,
        db=db,
    )
    assert res_hemo["total"] == 1
    assert res_hemo["data"][0].codigo == "0202020380"

    # Tipo configurado com lista vazia [] deve retornar 0 exames (não cair no fallback 0202%)
    res_vazio = listar_sigtap(
        q="",
        apenas_laboratoriais=True,
        tipo_marcacao_direta_id=c["tipo_vazio"].id,
        db=db,
    )
    assert res_vazio["total"] == 0
    assert res_vazio["data"] == []

    # 2. Tentativa direta de criar solicitação com B12 na Secretaria deve ser bloqueada (422)
    with pytest.raises(HTTPException) as exc:
        criar_solicitacao_mestre(
            db,
            paciente_id=c["pac"].id,
            data_agendada=c["amanha"],
            hora_agendada="07:00",
            laboratorio_id=c["lab"].id,
            sigtap_ids=[c["proc_b12"].id],
            agendado_por="sec_user",
            tipo_marcacao_direta_id=c["tipo_sec"].id,
        )
    assert exc.value.status_code == 422
    assert "não autorizado" in str(exc.value.detail).lower()

    # 3. Criação com Hemograma (autorizado) funciona, mas edição tentando incluir B12 falha (422)
    mestre = criar_solicitacao_mestre(
        db,
        paciente_id=c["pac"].id,
        data_agendada=c["amanha"],
        hora_agendada="07:00",
        laboratorio_id=c["lab"].id,
        sigtap_ids=[c["proc_hemo"].id],
        agendado_por="sec_user",
        tipo_marcacao_direta_id=c["tipo_sec"].id,
    )
    assert mestre.id is not None

    with pytest.raises(HTTPException) as exc_ed:
        editar_pedido_exames(
            db,
            solicitacao_id=mestre.id,
            itens_novos={c["proc_hemo"].id: 1, c["proc_b12"].id: 1},
            usuario_nome="sec_user",
        )
    assert exc_ed.value.status_code == 422
    assert "não autorizado" in str(exc_ed.value.detail).lower()

    # 4. Fila PSF com restrição configurada também bloqueia B12
    tf = TipoFila(nome="Rotina Lab", codigo="ROTINA_LAB", tipo_fila="EXAME_LABORATORIAL", ativo=True)
    db.add(tf)
    db.commit()
    db.refresh(tf)

    admin = User(username="admin", password_hash="x", nome="Admin", is_superuser=True)
    db.add(admin)
    db.commit()

    with pytest.raises(HTTPException) as exc_fila:
        criar_fila(
            FilaPsfIn(
                paciente_id=c["pac"].id,
                fila_id=tf.id,
                tipo_fila="Rotina Lab",
                especialidade="Rotina Lab",
                unidade_psf="PSF Central",
                unidade_saude_id=c["u1"].id,
                medico_solicitante="Profissional Teste",
                sigtap_ids=[c["proc_b12"].id],
            ),
            db=db,
            user=admin,
        )
    assert exc_fila.value.status_code == 422
    assert "não autorizado" in str(exc_fila.value.detail).lower()

    # Busca na fila Rotina Lab também não deve retornar B12
    res_rotina = listar_sigtap(
        q="B12",
        apenas_laboratoriais=True,
        tipo_fila="Rotina Lab",
        db=db,
    )
    assert res_rotina["total"] == 0

    # Criação com Hemograma na fila Rotina Lab funciona, mas edição tentando incluir B12 falha (422)
    fila_ok = criar_fila(
        FilaPsfIn(
            paciente_id=c["pac"].id,
            fila_id=tf.id,
            tipo_fila="Rotina Lab",
            especialidade="Rotina Lab",
            unidade_psf="PSF Central",
            unidade_saude_id=c["u1"].id,
            medico_solicitante="Profissional Teste",
            sigtap_ids=[c["proc_hemo"].id],
        ),
        db=db,
        user=admin,
    )
    with pytest.raises(HTTPException) as exc_fila_upd:
        atualizar_fila(
            fila_ok.id,
            FilaPsfUpdateIn(sigtap_ids=[c["proc_hemo"].id, c["proc_b12"].id]),
            db=db,
            ator=admin,
        )
    assert exc_fila_upd.value.status_code == 422
    assert "não autorizado" in str(exc_fila_upd.value.detail).lower()

    # Trava no fluxo TFD para código 0202% não autorizado na fila
    with pytest.raises(HTTPException) as exc_tfd:
        validar_codigo_exame_autorizado_fila_tfd(
            db,
            codigo_procedimento="0202010600",
            tipo_fila_nome="Rotina Lab",
        )
    assert exc_tfd.value.status_code == 422


def test_usuario_travado_psf_lista_apenas_sua_unidade(db: Session):
    u1 = UnidadeSaude(nome="PSF Central", cnes="1111111", ativo=True)
    u2 = UnidadeSaude(nome="PSF Rural", cnes="2222222", ativo=True)
    u3 = UnidadeSaude(nome="PSF Aparecida", cnes="3333333", ativo=True)
    db.add_all([u1, u2, u3])
    db.commit()
    db.refresh(u1)
    db.refresh(u2)
    db.refresh(u3)

    nadieska = User(
        username="nadieska",
        password_hash="x",
        nome="Nadieska",
        is_superuser=False,
        unidade_saude_id=u2.id,
        restringir_psf_unidade_medico=True,
    )
    admin = User(
        username="admin",
        password_hash="x",
        nome="Admin",
        is_superuser=True,
    )
    db.add_all([nadieska, admin])
    db.commit()

    # Usuário travado no PSF Rural deve enxergar APENAS o PSF Rural
    unidades_nadieska = listar_unidades(q="", somente_ativas=True, db=db, _ator=nadieska)
    assert len(unidades_nadieska) == 1
    assert unidades_nadieska[0].id == u2.id
    assert unidades_nadieska[0].nome == "PSF Rural"

    # Admin enxerga todas as 3 unidades
    unidades_admin = listar_unidades(q="", somente_ativas=True, db=db, _ator=admin)
    assert len(unidades_admin) == 3


def test_usuario_travado_para_multiplos_psf_autorizados(db: Session):
    u1 = UnidadeSaude(nome="PSF Central", cnes="1111111", ativo=True)
    u2 = UnidadeSaude(nome="PSF Rural", cnes="2222222", ativo=True)
    u3 = UnidadeSaude(nome="PSF Aparecida", cnes="3333333", ativo=True)
    db.add_all([u1, u2, u3])
    db.commit()
    db.refresh(u1)
    db.refresh(u2)
    db.refresh(u3)

    # Cria usuário travado apenas para u1 e u3 (u2 fica bloqueada)
    user, _ = create_user(
        db,
        UserCreate(
            username="multi_psf",
            nome="Operador Multi PSF",
            telas=["tfd_exames", "lab_fila"],
            restringir_psf_unidade_medico=True,
            unidades_autorizadas_ids=[u1.id, u3.id],
        ),
    )
    out = to_out(user, db)
    assert out["restringir_psf_unidade_medico"] is True
    assert sorted(out["unidades_autorizadas_ids"]) == sorted([u1.id, u3.id])

    # Listagem de unidades retorna apenas u1 e u3
    visiveis = listar_unidades(q="", somente_ativas=True, db=db, _ator=user)
    assert sorted([u.id for u in visiveis]) == sorted([u1.id, u3.id])

    # Lançamento por u1 ou u3 é permitido; por u2 é bloqueado com 403
    uid1, _, _ = validar_trava_psf_usuario(db, user, unidade_id_req=u1.id)
    uid3, _, _ = validar_trava_psf_usuario(db, user, unidade_id_req=u3.id)
    assert uid1 == u1.id
    assert uid3 == u3.id

    with pytest.raises(HTTPException) as exc:
        validar_trava_psf_usuario(db, user, unidade_id_req=u2.id)
    assert exc.value.status_code == 403

    # Atualizando para apenas u2
    user_upd = update_user(
        db,
        user,
        UserUpdate(unidades_autorizadas_ids=[u2.id]),
    )
    visiveis_upd = listar_unidades(q="", somente_ativas=True, db=db, _ator=user_upd)
    assert [u.id for u in visiveis_upd] == [u2.id]
