"""Testes dos tipos de marcação direta, tetos mensais, tickets e RBAC."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlmodel import Session, SQLModel, create_engine, select

from app.api.v1 import cadastros_saude, lab_fase6
from app.models.cadastros_saude import Medico, UnidadeSaude
from app.models.lab_exames import SigtapProcedimento
from app.models.lab_fase6 import (
    ItemSolic,
    Laboratorio,
    LabTipoMarcacaoDireta,
    LabTipoMarcacaoLaboratorio,
    SolicitacaoMestre,
    VagaLab,
)
from app.models.suporte import TicketSuporte
from app.models.settings import SystemSettings  # noqa: F401 — cria a tabela no metadata
from app.models.tfd import Paciente
from app.models.user import User
from app.schemas.cadastros_saude import UnidadeIn
from app.services.lab_fase6 import criar_solicitacao_mestre, editar_pedido_exames
from app.services.marcacao_direta_service import (
    MENSAGEM_LIMITE_ATINGIDO,
    competencia_de,
    competencias_disponiveis,
    consumo_tipo,
    contexto_usuario,
    criar_tipo,
    definir_limite_competencia,
    laboratorios_permitidos_ids,
    limite_tipo_efetivo,
    reprocessar_pedidos_importados,
    validar_acesso_tipo_usuario,
)
from app.schemas.lab_fase6 import LabTipoMarcacaoDiretaIn
from app.services.users import validar_trava_psf_usuario


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _cenario(db: Session, *, valor: float = 100.0):
    lab = Laboratorio(nome="Lab Verba", ativo=True)
    lab2 = Laboratorio(nome="Lab Bloqueado", ativo=True)
    db.add_all([lab, lab2])
    proc = SigtapProcedimento(
        codigo="0301010072",
        descricao="CONSULTA TESTE VERBA",
        instrumento="BPA-C",
        valor_sa=valor,
        exige_cbo=False,
    )
    db.add(proc)
    pac = Paciente(nome="Paciente Verba", cpf="", cns="")
    db.add(pac)
    db.commit()
    for obj in (lab, lab2, proc, pac):
        db.refresh(obj)
    return lab, lab2, proc, pac


def _vaga(db: Session, lab_id: int, dia: date, total: int = 10):
    vaga = VagaLab(
        laboratorio_id=lab_id,
        data=dia,
        vagas_totais=total,
        vagas_ocupadas=0,
        vagas_diretas_totais=total,
        vagas_fila_totais=0,
    )
    db.add(vaga)
    db.commit()
    db.refresh(vaga)
    return vaga


def _tipo(db: Session, *, limite: str | None = "150.00", codigo: str = "SECRETARIA"):
    return criar_tipo(
        db,
        LabTipoMarcacaoDiretaIn(
            nome=f"Tipo {codigo}",
            codigo=codigo,
            limite_padrao_mensal=Decimal(limite) if limite is not None else None,
        ),
    )


def _limite_lab(db: Session, tipo_id: int, lab_id: int, limite: str | None):
    cfg = db.exec(
        select(LabTipoMarcacaoLaboratorio).where(
            LabTipoMarcacaoLaboratorio.tipo_marcacao_id == tipo_id,
            LabTipoMarcacaoLaboratorio.laboratorio_id == lab_id,
        )
    ).first()
    if cfg is None:
        cfg = LabTipoMarcacaoLaboratorio(
            tipo_marcacao_id=tipo_id,
            laboratorio_id=lab_id,
            permitido=True,
        )
    cfg.limite_mensal_padrao = Decimal(limite) if limite is not None else None
    db.add(cfg)
    db.commit()
    return cfg


def test_limite_por_laboratorio_bloqueia_e_gera_um_unico_ticket(db: Session):
    lab, _lab2, proc, pac = _cenario(db)
    tipo = _tipo(db, limite=None)
    _limite_lab(db, tipo.id, lab.id, "150.00")
    dia = date.today() + timedelta(days=12)
    _vaga(db, lab.id, dia)

    # 1º lançamento: R$ 100 dentro do teto do laboratório.
    m1 = criar_solicitacao_mestre(
        db,
        paciente_id=pac.id,
        data_agendada=dia,
        laboratorio_id=lab.id,
        itens={proc.id: 1},
        tipo_marcacao_direta_id=tipo.id,
    )
    assert m1.tipo_marcacao_direta_id == tipo.id
    assert db.exec(select(TicketSuporte)).all() == []

    # 2º lançamento: ultrapassa R$ 150 do laboratório -> bloqueio + ticket.
    with pytest.raises(HTTPException) as exc:
        criar_solicitacao_mestre(
            db,
            paciente_id=pac.id,
            data_agendada=dia,
            laboratorio_id=lab.id,
            itens={proc.id: 1},
            tipo_marcacao_direta_id=tipo.id,
        )
    assert exc.value.status_code == 409
    assert "Secretaria de Saúde" in exc.value.detail
    assert "atingido" in exc.value.detail

    tickets = db.exec(select(TicketSuporte)).all()
    assert len(tickets) == 1
    assert tickets[0].tipo == "alerta_limite_marcacao"
    assert f"tipo={tipo.id}" in tickets[0].pagina_url
    assert "150.00" in tickets[0].descricao

    # Nova tentativa bloqueada não duplica o ticket (idempotência por competência).
    with pytest.raises(HTTPException):
        criar_solicitacao_mestre(
            db,
            paciente_id=pac.id,
            data_agendada=dia,
            laboratorio_id=lab.id,
            itens={proc.id: 1},
            tipo_marcacao_direta_id=tipo.id,
        )
    assert len(db.exec(select(TicketSuporte)).all()) == 1
    # Somente o pedido válido foi persistido.
    assert len(db.exec(select(SolicitacaoMestre)).all()) == 1


def test_limite_atingido_oculta_valores_para_comum_e_mostra_para_admin(db: Session):
    """Comum: só o aviso genérico. Admin: mensagem e contexto com valores."""
    lab, _lab2, proc, pac = _cenario(db)
    tipo = _tipo(db, limite=None)
    _limite_lab(db, tipo.id, lab.id, "100.00")
    dia = date.today() + timedelta(days=14)
    _vaga(db, lab.id, dia)
    comp = competencia_de(dia)

    # Esgota o teto do laboratório (R$ 100 consumidos de R$ 100).
    criar_solicitacao_mestre(
        db,
        paciente_id=pac.id,
        data_agendada=dia,
        laboratorio_id=lab.id,
        itens={proc.id: 1},
        tipo_marcacao_direta_id=tipo.id,
    )

    # Mensagem 409: comum não vê limite/consumido/valor do lançamento.
    with pytest.raises(HTTPException) as exc_comum:
        criar_solicitacao_mestre(
            db,
            paciente_id=pac.id,
            data_agendada=dia,
            laboratorio_id=lab.id,
            itens={proc.id: 1},
            tipo_marcacao_direta_id=tipo.id,
        )
    assert exc_comum.value.status_code == 409
    assert exc_comum.value.detail == MENSAGEM_LIMITE_ATINGIDO
    assert "R$" not in exc_comum.value.detail

    # Admin vê o detalhamento completo na mesma situação.
    with pytest.raises(HTTPException) as exc_admin:
        criar_solicitacao_mestre(
            db,
            paciente_id=pac.id,
            data_agendada=dia,
            laboratorio_id=lab.id,
            itens={proc.id: 1},
            tipo_marcacao_direta_id=tipo.id,
            usuario_admin=True,
        )
    assert "Limite: R$ 100.00" in exc_admin.value.detail
    assert "Consumido: R$ 100.00" in exc_admin.value.detail
    assert "Lançamento solicitado: R$ 100.00" in exc_admin.value.detail

    # Contexto da marcação: comum recebe o bloqueio sem nenhum valor do teto.
    comum = User(username="op_comum_limite", password_hash="x", is_superuser=False)
    admin = User(username="admin_limite", password_hash="x", is_superuser=True)
    db.add_all([comum, admin])
    db.commit()

    ctx_comum = contexto_usuario(db, comum, comp)
    (tipo_comum,) = [t for t in ctx_comum["tipos"] if int(t["id"]) == int(tipo.id)]
    assert tipo_comum["bloqueado"] is True
    assert tipo_comum["limite_efetivo"] is None
    assert tipo_comum["valor_consumido"] is None
    assert tipo_comum["saldo_disponivel"] is None
    assert tipo_comum["limites"] == []
    (lab_comum,) = [
        s for s in tipo_comum["laboratorios"] if int(s["laboratorio_id"]) == int(lab.id)
    ]
    assert lab_comum["bloqueado"] is True
    assert lab_comum["limite_efetivo"] is None
    assert lab_comum["valor_consumido"] is None
    assert lab_comum["saldo_disponivel"] is None
    assert lab_comum["limite_mensal_padrao"] is None

    # Admin mantém limite/consumido/saldo no contexto.
    ctx_admin = contexto_usuario(db, admin, comp)
    (tipo_admin,) = [t for t in ctx_admin["tipos"] if int(t["id"]) == int(tipo.id)]
    assert tipo_admin["bloqueado"] is True
    assert Decimal(str(tipo_admin["limite_efetivo"])) == Decimal("100.00")
    assert Decimal(str(tipo_admin["valor_consumido"])) == Decimal("100.00")
    (lab_admin,) = [
        s for s in tipo_admin["laboratorios"] if int(s["laboratorio_id"]) == int(lab.id)
    ]
    assert Decimal(str(lab_admin["limite_mensal_padrao"])) == Decimal("100.00")


def test_lancamento_que_esgota_o_teto_do_lab_gera_ticket_na_hora(db: Session):
    lab, _lab2, proc, pac = _cenario(db)
    tipo = _tipo(db, limite=None)
    _limite_lab(db, tipo.id, lab.id, "100.00")
    dia = date.today() + timedelta(days=13)
    _vaga(db, lab.id, dia)

    criar_solicitacao_mestre(
        db,
        paciente_id=pac.id,
        data_agendada=dia,
        laboratorio_id=lab.id,
        itens={proc.id: 1},
        tipo_marcacao_direta_id=tipo.id,
    )

    tickets = db.exec(select(TicketSuporte)).all()
    assert len(tickets) == 1
    assert tickets[0].tipo == "alerta_limite_marcacao"
    assert "Valor consumido: R$ 100.00" in tickets[0].descricao


def test_tetos_legados_do_tipo_nao_bloqueiam_lancamento_com_saldo_no_lab(db: Session):
    """Limites antigos do tipo (padrão e ajuste mensal) são ignorados.

    O orçamento é exclusivamente por laboratório; o teto legado do tipo não
    pode bloquear um lançamento enquanto o prestador escolhido tem saldo.
    """
    lab, _lab2, proc, pac = _cenario(db)
    tipo = _tipo(db, limite="150.00")
    _limite_lab(db, tipo.id, lab.id, "400.00")
    dia = date.today() + timedelta(days=15)
    _vaga(db, lab.id, dia, total=10)
    comp = competencia_de(dia)

    for _ in range(2):
        criar_solicitacao_mestre(
            db,
            paciente_id=pac.id,
            data_agendada=dia,
            laboratorio_id=lab.id,
            itens={proc.id: 1},
            tipo_marcacao_direta_id=tipo.id,
        )
    definir_limite_competencia(db, tipo.id, comp, Decimal("120.00"))
    criar_solicitacao_mestre(
        db,
        paciente_id=pac.id,
        data_agendada=dia,
        laboratorio_id=lab.id,
        itens={proc.id: 1},
        tipo_marcacao_direta_id=tipo.id,
    )
    assert len(db.exec(select(SolicitacaoMestre)).all()) == 3
    assert consumo_tipo(db, tipo.id, comp) == Decimal("300.00")
    assert db.exec(select(TicketSuporte)).all() == []

    item = lab_fase6.painel_tipos_marcacao_direta(
        competencia=comp, db=db, _=None
    ).tipos[0]
    assert item.bloqueado is False
    assert Decimal(str(item.limite_efetivo)) == Decimal("400.00")
    assert Decimal(str(item.valor_consumido)) == Decimal("300.00")
    assert Decimal(str(item.saldo_disponivel)) == Decimal("100.00")


def test_consumo_de_laboratorio_nao_permitido_nao_bloqueia_tipo(db: Session):
    """Consumo histórico de laboratório fora da matriz não esgota o tipo."""
    lab, lab2, proc, pac = _cenario(db)
    tipo = _tipo(db, limite="150.00")
    _limite_lab(db, tipo.id, lab.id, "300.00")
    db.add(
        LabTipoMarcacaoLaboratorio(
            tipo_marcacao_id=tipo.id, laboratorio_id=lab2.id, permitido=False
        )
    )
    db.commit()
    dia = date.today() + timedelta(days=17)
    _vaga(db, lab.id, dia, total=10)
    comp = competencia_de(dia)

    antigo = SolicitacaoMestre(
        paciente_id=pac.id,
        data_agendada=dia,
        laboratorio_id=lab2.id,
        status="agendado",
        tipo_marcacao_direta_id=tipo.id,
    )
    db.add(antigo)
    db.flush()
    db.add(
        ItemSolic(
            solicitacao_id=antigo.id,
            sigtap_id=proc.id,
            quantidade=5,
            valor_unitario_aplicado=100.0,
        )
    )
    db.commit()

    criar_solicitacao_mestre(
        db,
        paciente_id=pac.id,
        data_agendada=dia,
        laboratorio_id=lab.id,
        itens={proc.id: 1},
        tipo_marcacao_direta_id=tipo.id,
    )
    painel = lab_fase6.painel_tipos_marcacao_direta(
        competencia=comp, db=db, _=None
    )
    item = painel.tipos[0]
    assert item.bloqueado is False
    assert Decimal(str(item.valor_consumido)) == Decimal("100.00")
    assert Decimal(str(item.saldo_disponivel)) == Decimal("200.00")
    assert Decimal(str(painel.total_consumido)) == Decimal("100.00")


def test_limites_de_laboratorios_diferentes_sao_independentes(db: Session):
    lab, lab2, proc, pac = _cenario(db)
    tipo = _tipo(db, limite=None)
    _limite_lab(db, tipo.id, lab.id, "100.00")
    _limite_lab(db, tipo.id, lab2.id, "100.00")
    dia = date.today() + timedelta(days=16)
    _vaga(db, lab.id, dia)
    _vaga(db, lab2.id, dia)

    # Esgota o laboratório 1.
    criar_solicitacao_mestre(
        db, paciente_id=pac.id, data_agendada=dia, laboratorio_id=lab.id,
        itens={proc.id: 1}, tipo_marcacao_direta_id=tipo.id,
    )
    with pytest.raises(HTTPException):
        criar_solicitacao_mestre(
            db, paciente_id=pac.id, data_agendada=dia, laboratorio_id=lab.id,
            itens={proc.id: 1}, tipo_marcacao_direta_id=tipo.id,
        )

    # O laboratório 2 continua com o saldo próprio intacto.
    criar_solicitacao_mestre(
        db, paciente_id=pac.id, data_agendada=dia, laboratorio_id=lab2.id,
        itens={proc.id: 1}, tipo_marcacao_direta_id=tipo.id,
    )


def test_edicao_que_estoura_o_teto_do_lab_nao_altera_o_pedido(db: Session):
    lab, _lab2, proc, pac = _cenario(db)
    tipo = _tipo(db, limite=None)
    _limite_lab(db, tipo.id, lab.id, "150.00")
    dia = date.today() + timedelta(days=14)
    _vaga(db, lab.id, dia)
    m = criar_solicitacao_mestre(
        db,
        paciente_id=pac.id,
        data_agendada=dia,
        laboratorio_id=lab.id,
        itens={proc.id: 1},
        tipo_marcacao_direta_id=tipo.id,
        justificativa="Investigação inicial",
    )

    with pytest.raises(HTTPException) as exc:
        editar_pedido_exames(
            db,
            solicitacao_id=m.id,
            itens_novos={proc.id: 2},
            medico_id=None,
            unidade_id=None,
            justificativa="Aumento de dose",
            usuario_nome="Teste",
        )
    assert exc.value.status_code == 409

    db.expire_all()
    atual = db.get(SolicitacaoMestre, m.id)
    assert atual is not None
    assert atual.justificativa == "Investigação inicial"
    itens = db.exec(select(ItemSolic).where(ItemSolic.solicitacao_id == m.id)).all()
    assert [(i.sigtap_id, i.quantidade) for i in itens] == [(proc.id, 1)]


def test_limite_padrao_vale_para_todos_os_meses_e_ajuste_e_pontual(db: Session):
    tipo = _tipo(db, limite="500.00")
    comp_atual = date.today().strftime("%Y-%m")
    proximo = (date.today().replace(day=1) + timedelta(days=32)).strftime("%Y-%m")

    # Sem registro mensal: o padrão recorrente é aplicado em qualquer competência.
    assert limite_tipo_efetivo(db, tipo, comp_atual) == Decimal("500.00")
    assert limite_tipo_efetivo(db, tipo, proximo) == Decimal("500.00")

    # Ajuste pontual em um mês não altera o padrão do mês seguinte.
    definir_limite_competencia(db, tipo.id, comp_atual, Decimal("120.00"))
    assert limite_tipo_efetivo(db, tipo, comp_atual) == Decimal("120.00")
    assert limite_tipo_efetivo(db, tipo, proximo) == Decimal("500.00")

    # Remover o ajuste volta ao padrão.
    definir_limite_competencia(db, tipo.id, comp_atual, None)
    assert limite_tipo_efetivo(db, tipo, comp_atual) == Decimal("500.00")


def test_restricao_de_laboratorio_por_tipo_marcacao(db: Session):
    lab, lab2, proc, pac = _cenario(db)
    tipo = _tipo(db, limite="5000.00")
    db.add(
        LabTipoMarcacaoLaboratorio(
            tipo_marcacao_id=tipo.id,
            laboratorio_id=lab.id,
            permitido=True,
        )
    )
    db.commit()

    assert laboratorios_permitidos_ids(db, tipo.id) == [lab.id]

    dia = date.today() + timedelta(days=15)
    _vaga(db, lab.id, dia)
    _vaga(db, lab2.id, dia)

    with pytest.raises(HTTPException) as exc:
        criar_solicitacao_mestre(
            db,
            paciente_id=pac.id,
            data_agendada=dia,
            laboratorio_id=lab2.id,
            itens={proc.id: 1},
            tipo_marcacao_direta_id=tipo.id,
        )
    assert exc.value.status_code == 400
    assert "não está autorizado" in exc.value.detail

    # Laboratório permitido prossegue normalmente.
    m = criar_solicitacao_mestre(
        db,
        paciente_id=pac.id,
        data_agendada=dia,
        laboratorio_id=lab.id,
        itens={proc.id: 1},
        tipo_marcacao_direta_id=tipo.id,
    )
    assert m.status == "agendado"


def test_usuario_restrito_so_lanca_tipo_da_sua_unidade(db: Session):
    unidade = UnidadeSaude(nome="CAPS Municipal", ativo=True)
    outra = UnidadeSaude(nome="Secretaria", ativo=True)
    db.add_all([unidade, outra])
    db.commit()
    db.refresh(unidade)
    db.refresh(outra)

    tipo_unidade = criar_tipo(
        db,
        LabTipoMarcacaoDiretaIn(
            nome="CAPS", codigo="CAPS", unidade_saude_id=unidade.id
        ),
    )
    tipo_outro = criar_tipo(
        db,
        LabTipoMarcacaoDiretaIn(
            nome="Secretaria", codigo="SEC", unidade_saude_id=outra.id
        ),
    )
    ator = User(
        username="caps",
        password_hash="x",
        unidade_saude_id=unidade.id,
        restringir_psf_unidade_medico=True,
    )

    validar_acesso_tipo_usuario(db, ator, tipo_unidade.id)
    with pytest.raises(HTTPException) as exc:
        validar_acesso_tipo_usuario(db, ator, tipo_outro.id)
    assert exc.value.status_code == 403

    # Superusuário não é restringido pelo vínculo de unidade.
    admin = User(username="admin", password_hash="x", is_superuser=True)
    validar_acesso_tipo_usuario(db, admin, tipo_outro.id)

    # Unidade sem tipo vinculado e com verbas configuradas: bloqueia até ajuste.
    sem_vinculo = UnidadeSaude(nome="UBS Sem Verba", ativo=True)
    db.add(sem_vinculo)
    db.commit()
    db.refresh(sem_vinculo)
    ator_sem = User(
        username="sem",
        password_hash="x",
        unidade_saude_id=sem_vinculo.id,
        restringir_psf_unidade_medico=True,
    )
    with pytest.raises(HTTPException) as exc:
        validar_acesso_tipo_usuario(db, ator_sem, tipo_unidade.id)
    assert exc.value.status_code == 403
    assert "configurar a verba" in exc.value.detail


def test_unidade_com_multiplos_medicos_e_trava_psf(db: Session):
    m1 = Medico(nome="Dra. Um", ativo=True)
    m2 = Medico(nome="Dr. Dois", ativo=True)
    m3 = Medico(nome="Dr. Fora", ativo=True)
    db.add_all([m1, m2, m3])
    db.commit()
    for m in (m1, m2, m3):
        db.refresh(m)

    unidade = cadastros_saude.criar_unidade(
        UnidadeIn(
            nome="UBS Multiprofissional",
            medico_id=m1.id,
            medicos_ids=[m1.id, m2.id],
        ),
        db=db,
        _ator=None,
    )
    assert set(unidade.medicos_ids) == {m1.id, m2.id}

    lista = cadastros_saude.listar_unidades(
        q="", somente_ativas=True, db=db, _ator=None
    )
    alvo = next(u for u in lista if u.id == unidade.id)
    assert set(alvo.medicos_ids) == {m1.id, m2.id}

    filtrados = cadastros_saude.listar_medicos(
        q="",
        somente_ativos=True,
        unidade_saude_id=unidade.id,
        request=None,
        db=db,
        _ator=None,
    )
    assert {m.id for m in filtrados} == {m1.id, m2.id}
    assert m3.id not in {m.id for m in filtrados}

    ator = User(
        username="psf",
        password_hash="x",
        unidade_saude_id=unidade.id,
        restringir_psf_unidade_medico=True,
    )
    # PSF-only trava apenas a unidade: qualquer médico é aceito, inclusive fora dela.
    for medico in (m1, m2, m3):
        uid, mid, _ = validar_trava_psf_usuario(db, ator, unidade.id, medico.id, "")
        assert uid == unidade.id
        assert mid == medico.id

    # Unidade diferente da do usuário continua bloqueada.
    with pytest.raises(HTTPException):
        validar_trava_psf_usuario(db, ator, unidade.id + 999, m1.id, "")


def test_painel_de_tipos_serializa_limites_por_laboratorio(db: Session):
    lab, _lab2, proc, pac = _cenario(db)
    tipo = _tipo(db, limite=None)
    _limite_lab(db, tipo.id, lab.id, "250.00")
    comp = date.today().strftime("%Y-%m")
    painel = lab_fase6.painel_tipos_marcacao_direta(
        competencia=comp, db=db, _=None
    )
    assert painel.competencia == comp
    assert len(painel.tipos) == 1
    item = painel.tipos[0]
    assert item.id == tipo.id
    # O tipo não tem teto próprio: a soma é apenas a dos laboratórios.
    assert Decimal(str(item.limite_efetivo)) == Decimal("250.00")
    assert Decimal(str(painel.total_limite)) == Decimal("250.00")

    lab_cfg = next(
        l for l in item.laboratorios if l.laboratorio_id == lab.id
    )
    assert lab_cfg.permitido is True
    assert Decimal(str(lab_cfg.limite_efetivo)) == Decimal("250.00")
    assert Decimal(str(lab_cfg.valor_consumido)) == Decimal("0.00")
    assert Decimal(str(lab_cfg.saldo_disponivel)) == Decimal("250.00")
    assert lab_cfg.bloqueado is False


def test_painel_mostra_consumo_e_saldo_por_laboratorio(db: Session):
    lab, lab2, proc, pac = _cenario(db)
    tipo = _tipo(db, limite=None)
    _limite_lab(db, tipo.id, lab.id, "300.00")
    _limite_lab(db, tipo.id, lab2.id, "200.00")
    hoje = date.today()
    # Mantém a data dentro da competência corrente (inclusive no fim do mês).
    dia = hoje if hoje.day > 20 else hoje.replace(day=20)
    _vaga(db, lab.id, dia)
    _vaga(db, lab2.id, dia)

    criar_solicitacao_mestre(
        db, paciente_id=pac.id, data_agendada=dia, laboratorio_id=lab.id,
        itens={proc.id: 1}, tipo_marcacao_direta_id=tipo.id,
    )

    comp = date.today().strftime("%Y-%m")
    painel = lab_fase6.painel_tipos_marcacao_direta(
        competencia=comp, db=db, _=None
    )
    item = painel.tipos[0]
    assert Decimal(str(item.limite_efetivo)) == Decimal("500.00")
    assert Decimal(str(painel.total_limite)) == Decimal("500.00")
    assert Decimal(str(painel.total_consumido)) == Decimal("100.00")
    assert Decimal(str(painel.total_saldo)) == Decimal("400.00")

    por_lab = {l.laboratorio_id: l for l in item.laboratorios}
    assert Decimal(str(por_lab[lab.id].valor_consumido)) == Decimal("100.00")
    assert Decimal(str(por_lab[lab.id].saldo_disponivel)) == Decimal("200.00")
    assert por_lab[lab.id].bloqueado is False
    assert Decimal(str(por_lab[lab2.id].valor_consumido)) == Decimal("0.00")
    assert Decimal(str(por_lab[lab2.id].saldo_disponivel)) == Decimal("200.00")


def test_competencia_de_data():
    assert competencia_de(date(2026, 3, 15)) == "2026-03"


def _pedido_importado(db: Session, *, lab, proc, pac, unidade, dia):
    pedido = SolicitacaoMestre(
        codigo_solicitacao="IMP-001",
        paciente_id=pac.id,
        data_agendada=dia,
        laboratorio_id=lab.id,
        status="agendado",
        unidade_saude_id=unidade.id,
    )
    db.add(pedido)
    db.flush()
    db.add(
        ItemSolic(
            solicitacao_id=pedido.id,
            sigtap_id=proc.id,
            quantidade=1,
            valor_unitario_aplicado=0.0,
            origem_preco="sigtap_padrao",
        )
    )
    db.commit()
    db.refresh(pedido)
    return pedido


def test_consumo_conta_pedido_importado_sem_tipo_pela_unidade(db: Session):
    lab, _lab2, proc, pac = _cenario(db, valor=100.0)
    unidade = UnidadeSaude(nome="UBS Verba Importada", ativo=True)
    db.add(unidade)
    db.commit()
    db.refresh(unidade)
    tipo = criar_tipo(
        db,
        LabTipoMarcacaoDiretaIn(
            nome="Verba Importada",
            codigo="IMPORTADA",
            unidade_saude_id=unidade.id,
            limite_padrao_mensal=Decimal("500.00"),
        ),
    )
    dia = date.today() + timedelta(days=20)
    _pedido_importado(db, lab=lab, proc=proc, pac=pac, unidade=unidade, dia=dia)

    # Sem tipo explícito, o pedido direto da unidade conta no teto e o valor
    # zerado é recuperado da tabela SIGTAP.
    assert consumo_tipo(db, tipo.id, competencia_de(dia)) == Decimal("100.00")


def test_reprocessar_atribui_tipo_e_preco_retroativamente(db: Session):
    lab, _lab2, proc, pac = _cenario(db, valor=100.0)
    unidade = UnidadeSaude(nome="UBS Retro", ativo=True)
    db.add(unidade)
    db.commit()
    db.refresh(unidade)
    tipo = criar_tipo(
        db,
        LabTipoMarcacaoDiretaIn(
            nome="Verba Retro",
            codigo="RETRO",
            unidade_saude_id=unidade.id,
            limite_padrao_mensal=Decimal("500.00"),
        ),
    )
    dia = date.today() + timedelta(days=21)
    pedido = _pedido_importado(db, lab=lab, proc=proc, pac=pac, unidade=unidade, dia=dia)

    res = reprocessar_pedidos_importados(db, competencia=competencia_de(dia))
    assert res["pedidos_analisados"] == 1
    assert res["tipos_atribuidos"] == 1
    assert res["itens_reprecificados"] == 1
    assert Decimal(str(res["valor_total_recalculado"])) == Decimal("100.00")

    db.expire_all()
    atual = db.get(SolicitacaoMestre, pedido.id)
    assert atual.tipo_marcacao_direta_id == tipo.id
    item = db.exec(select(ItemSolic).where(ItemSolic.solicitacao_id == pedido.id)).one()
    assert Decimal(str(item.valor_unitario_aplicado)) == Decimal("100.00")

    # Idempotente: uma segunda execução não duplica nem altera valores.
    res2 = reprocessar_pedidos_importados(db, competencia=competencia_de(dia))
    assert res2["tipos_atribuidos"] == 0
    assert res2["itens_reprecificados"] == 0


def test_listar_medicos_filtra_somente_acs(db: Session):
    acs = Medico(
        nome="Maria ACS",
        cbo_codigo="515105",
        cbo_descricao="Agente comunitário de saúde",
        ativo=True,
    )
    medico = Medico(nome="Dr. Clínico", cbo_codigo="225125", ativo=True)
    ace = Medico(
        nome="João ACE",
        cbo_codigo="515140",
        cbo_descricao="Agente de Combate às Endemias",
        ativo=True,
    )
    db.add_all([acs, medico, ace])
    db.commit()

    lista = cadastros_saude.listar_medicos(
        q="",
        somente_ativos=True,
        tipo="acs",
        request=None,
        db=db,
        _ator=None,
    )
    assert [m.id for m in lista] == [acs.id]


def test_competencias_disponiveis_inclui_mes_com_movimento(db: Session):
    comp = date.today().strftime("%Y-%m")
    painel = lab_fase6.competencias_tipos_marcacao_direta(db=db, _=None)
    assert comp in painel["competencias"]
    assert comp in competencias_disponiveis(db)


def test_competencias_disponiveis_le_movimento_e_limites_reais(db: Session):
    """Regressão: loops de coluna única recebem escalares, não tuplas."""
    lab, _lab2, proc, pac = _cenario(db)
    tipo = _tipo(db)

    dia = date(2026, 10, 15)
    db.add(
        SolicitacaoMestre(
            paciente_id=pac.id,
            data_agendada=dia,
            laboratorio_id=lab.id,
        )
    )
    db.commit()
    definir_limite_competencia(db, tipo.id, "2026-09", Decimal("80.00"))

    comps = competencias_disponiveis(db)
    assert "2026-10" in comps
    assert "2026-09" in comps
