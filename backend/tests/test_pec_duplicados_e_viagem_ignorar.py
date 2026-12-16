from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select
from sqlalchemy.pool import StaticPool

from app.core.deps import get_db
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models.lab_fase6 import FilaPsf, ItemSolic, Laboratorio, SolicitacaoMestre
from app.models.tfd import ExameFila, Paciente, TipoFila, ViagemFila
from app.models.user import User
from app.services.gerenciamento_dados import diagnosticar_laboratorio
from app.services.pec_sync import consolidar_pacientes_duplicados


@pytest.fixture
def mem_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def test_consolidar_pacientes_duplicados_cobre_nasc_1d_cns_e_pec_id(mem_db: Session):
    # 1. Mesmo CPF com 1 dia de diferenca na data de nascimento
    p1 = Paciente(
        nome="MARIA FERNANDA ASSIS DE OLIVEIRA",
        cpf="16805501601",
        cns="700004093522906",
        nascimento=date(2011, 1, 13),
        nome_mae="ANDREIA FATIMA DE ASSIS OLIVEIRA",
        co_seq_cidadao_pec=14052,
        codigo_prontuario="PR-100001",
    )
    p2 = Paciente(
        nome="MARIA FERNANDA ASSIS DE OLIVEIRA",
        cpf="16805501601",
        cns="700004093522906",
        nascimento=date(2011, 1, 14),
        nome_mae="ANDREIA FATIMA DE ASSIS OLIVEIRA",
        co_seq_cidadao_pec=37679,
        codigo_prontuario="PR-100002",
    )
    # 2. Mesmo CNS + Nome + Nascimento + Mae com CPFs divergentes
    p3 = Paciente(
        nome="EVALDO VITOR AMARAL",
        cpf="03364983658",
        cns="708904777352511",
        nascimento=date(1980, 5, 28),
        nome_mae="MARIA AMARAL",
        co_seq_cidadao_pec=1001,
        codigo_prontuario="PR-100003",
    )
    p4 = Paciente(
        nome="EVALDO VITOR AMARAL",
        cpf="08430184619",
        cns="708904777352511",
        nascimento=date(1980, 5, 28),
        nome_mae="MARIA AMARAL",
        co_seq_cidadao_pec=1002,
        codigo_prontuario="PR-100004",
    )
    # 3. Mesmo co_seq_cidadao_pec onde um nao tem CPF/CNS
    p5 = Paciente(
        nome="KLEBER OLIVEIRA SILVA",
        cpf="61050640802",
        cns="",
        nascimento=date(1990, 3, 10),
        nome_mae="ANA SILVA",
        co_seq_cidadao_pec=12755,
        codigo_prontuario="PR-100005",
    )
    p6 = Paciente(
        nome="KLEBER OLIVEIRA SILVA",
        cpf="",
        cns="",
        nascimento=date(1990, 3, 10),
        nome_mae="ANA SILVA",
        co_seq_cidadao_pec=12755,
        codigo_prontuario="PR-100006",
    )
    mem_db.add_all([p1, p2, p3, p4, p5, p6])
    mem_db.commit()

    res = consolidar_pacientes_duplicados(mem_db, remover_inelegiveis_sem_vinculo=False)
    restantes = list(mem_db.exec(select(Paciente)).all())
    assert res["duplicados_mesclados"] == 3
    assert len(restantes) == 3


def test_consolidar_cpf_e_cns_com_nascimento_deslocado_um_dia(mem_db: Session):
    """Unifica cadastro com CPF e cadastro só com CNS do mesmo cidadão.

    O PEC pode gerar dois cidadãos para a mesma pessoa, um com CPF/CNS
    definitivos e outro só com CNS provisório, com a data de nascimento
    deslocada em um dia. O nome completo e a mãe são idênticos.
    """
    p_cpf = Paciente(
        nome="ADOLFO SILVESTRE RIBEIRO",
        cpf="13741933643",
        cns="700009578630802",
        nascimento=date(1995, 1, 26),
        nome_mae="CELESTINA MARIA RIBEIRO",
        sexo="MASCULINO",
        co_seq_cidadao_pec=10821,
        codigo_prontuario="PR-500001",
    )
    p_cns = Paciente(
        nome="ADOLFO SILVESTRE RIBEIRO",
        cpf="",
        cns="898000407716949",
        nascimento=date(1995, 1, 27),
        nome_mae="CELESTINA MARIA RIBEIRO",
        sexo="MASCULINO",
        co_seq_cidadao_pec=4335,
        codigo_prontuario="PR-500002",
    )
    # Mesmo nome e mãe, mas outra pessoa: nascimento 5 dias distante não pode unir.
    p_outra = Paciente(
        nome="ADOLFO SILVESTRE RIBEIRO",
        cpf="",
        cns="898000407716950",
        nascimento=date(1995, 2, 2),
        nome_mae="CELESTINA MARIA RIBEIRO",
        sexo="MASCULINO",
        co_seq_cidadao_pec=9999,
        codigo_prontuario="PR-500003",
    )
    mem_db.add_all([p_cpf, p_cns, p_outra])
    mem_db.commit()

    res = consolidar_pacientes_duplicados(mem_db, remover_inelegiveis_sem_vinculo=False)
    restantes = list(mem_db.exec(select(Paciente).order_by(Paciente.id)).all())

    assert res["duplicados_mesclados"] == 1
    assert len(restantes) == 2
    master = next(p for p in restantes if p.cpf == "13741933643")
    assert master.cns == "700009578630802"
    assert master.nascimento == date(1995, 1, 26)
    assert any(p.cns == "898000407716950" for p in restantes)

    # Reexecutar não deve mesclar nada (idempotente).
    res2 = consolidar_pacientes_duplicados(mem_db, remover_inelegiveis_sem_vinculo=False)
    assert res2["duplicados_mesclados"] == 0


def test_consolidar_documentos_complementares_com_data_distante(mem_db: Session):
    """CPF em um cadastro e CNS no outro: mesma pessoa mesmo com data divergente."""
    p_cpf = Paciente(
        nome="ELLEN REGINA BERNARDES MIRAVETE MOURA",
        cpf="35620665895",
        cns="",
        nascimento=date(1983, 6, 6),
        nome_mae="MARTA BERNARDES MIRAVETE",
        sexo="FEMININO",
        co_seq_cidadao_pec=29003,
        codigo_prontuario="PR-500031",
    )
    p_cns = Paciente(
        nome="ELLEN REGINA BERNARDES MIRAVETE MOURA",
        cpf="",
        cns="706809700555425",
        nascimento=date(1983, 3, 6),
        nome_mae="MARTA BERNARDES MIRAVETE",
        sexo="FEMININO",
        co_seq_cidadao_pec=22104,
        codigo_prontuario="PR-500032",
    )
    mem_db.add_all([p_cpf, p_cns])
    mem_db.commit()

    res = consolidar_pacientes_duplicados(mem_db, remover_inelegiveis_sem_vinculo=False)
    restantes = list(mem_db.exec(select(Paciente)).all())

    assert res["duplicados_mesclados"] == 1
    assert len(restantes) == 1
    assert restantes[0].cpf == "35620665895"
    assert restantes[0].cns == "706809700555425"


def test_nao_unifica_homonimos_com_cpfs_diferentes(mem_db: Session):
    a = Paciente(
        nome="MARIA HELENA DE SOUZA",
        cpf="11122233344",
        cns="700000000000001",
        nascimento=date(1988, 4, 10),
        nome_mae="APARECIDA DE SOUZA",
        sexo="FEMININO",
        co_seq_cidadao_pec=7001,
        codigo_prontuario="PR-500011",
    )
    b = Paciente(
        nome="MARIA HELENA DE SOUZA",
        cpf="55566677788",
        cns="700000000000002",
        nascimento=date(1988, 4, 11),
        nome_mae="APARECIDA DE SOUZA",
        sexo="FEMININO",
        co_seq_cidadao_pec=7002,
        codigo_prontuario="PR-500012",
    )
    mem_db.add_all([a, b])
    mem_db.commit()

    res = consolidar_pacientes_duplicados(mem_db, remover_inelegiveis_sem_vinculo=False)

    assert res["duplicados_mesclados"] == 0
    assert len(list(mem_db.exec(select(Paciente)).all())) == 2


def test_encontrar_duplicado_por_nome_mae_e_nasc_um_dia(mem_db: Session):
    from app.services.pec_sync import encontrar_paciente_duplicado

    existente = Paciente(
        nome="ALINE APARECIDA DE LIMA",
        cpf="",
        cns="161071114260000",
        nascimento=date(1995, 11, 15),
        nome_mae="MARIA APARECIDA VILELA DE LIMA",
        sexo="FEMININO",
        codigo_prontuario="PR-500021",
    )
    mem_db.add(existente)
    mem_db.commit()
    mem_db.refresh(existente)

    encontrado = encontrar_paciente_duplicado(
        mem_db,
        nome="ALINE APARECIDA DE LIMA",
        cpf="14713115622",
        nascimento=date(1995, 11, 14),
        nome_mae="MARIA APARECIDA VILELA DE LIMA",
    )
    assert encontrado is not None
    assert encontrado.id == existente.id

    # Mãe diferente: não é a mesma pessoa.
    assert (
        encontrar_paciente_duplicado(
            mem_db,
            nome="ALINE APARECIDA DE LIMA",
            cpf="14713115622",
            nascimento=date(1995, 11, 14),
            nome_mae="OUTRA MAE COMPLETAMENTE DIFERENTE",
        )
        is None
    )


def test_diagnosticar_laboratorio_ignora_itens_de_solicitacao_cancelada_e_aceita_solicitacao_mestre_id(mem_db: Session):
    pac = Paciente(nome="PACIENTE LAB", cpf="11122233344", codigo_prontuario="PR-200001")
    lab = Laboratorio(nome="LAB CENTRAL", cnes="1234567", ativo=True)
    mem_db.add_all([pac, lab])
    mem_db.commit()
    mem_db.refresh(pac)
    mem_db.refresh(lab)

    fila_principal = FilaPsf(
        paciente_id=pac.id,
        status="agendado",
        data_solicitacao=date(2026, 11, 30),
        data_agendada=date(2026, 12, 2),
    )
    mem_db.add(fila_principal)
    mem_db.commit()
    mem_db.refresh(fila_principal)

    mestre_cancelada = SolicitacaoMestre(
        codigo_solicitacao="LAB-CANC-1",
        public_token="tok-canc-1",
        paciente_id=pac.id,
        data_agendada=date(2026, 12, 1),
        laboratorio_id=lab.id,
        status="cancelado",
    )
    mestre_ativa = SolicitacaoMestre(
        codigo_solicitacao="LAB-ATIV-1",
        public_token="tok-ativ-1",
        paciente_id=pac.id,
        data_agendada=date(2026, 12, 2),
        laboratorio_id=lab.id,
        origem_fila_id=fila_principal.id,
        status="agendado",
    )
    mem_db.add_all([mestre_cancelada, mestre_ativa])
    mem_db.commit()
    mem_db.refresh(mestre_cancelada)
    mem_db.refresh(mestre_ativa)

    item_cancelado = ItemSolic(solicitacao_id=mestre_cancelada.id, sigtap_id=1, quantidade=1)
    item_ativo = ItemSolic(solicitacao_id=mestre_ativa.id, sigtap_id=1, quantidade=1)
    fila_vinculada = FilaPsf(
        paciente_id=pac.id,
        status="agendado",
        data_solicitacao=date(2026, 11, 30),
        data_agendada=date(2026, 12, 2),
    )
    mem_db.add_all([item_cancelado, item_ativo, fila_vinculada])
    mem_db.commit()

    _, incs = diagnosticar_laboratorio(mem_db)
    tipos = {i["tipo"] for i in incs}
    assert "item_lab_orfao" not in tipos
    assert "fila_psf_agendada_sem_mestre" not in tipos


def test_ignorar_agendados_e_bloqueio_exclusao_tipo_fila(mem_db: Session):
    admin = User(
        username="admin_test",
        nome="Admin",
        password_hash=hash_password("123456"),
        is_superuser=True,
        area="painel",
        is_active=True,
        must_change_password=False,
    )
    pac = Paciente(nome="PACIENTE VIAGEM", cpf="99988877766", codigo_prontuario="PR-300001")
    tipo = TipoFila(nome="FILA TESTE", tipo_fila="EXAME_LABORATORIAL", ativo=True)
    mem_db.add_all([admin, pac, tipo])
    mem_db.commit()
    mem_db.refresh(admin)
    mem_db.refresh(pac)
    mem_db.refresh(tipo)

    ex = ExameFila(
        paciente_id=pac.id,
        exame="ULTRASSOM",
        status="agendado",
        data_pedido=date(2026, 12, 1),
        data_agendada=date(2026, 12, 10),
        fila_id=tipo.id,
        ativo=True,
    )
    mem_db.add(ex)
    mem_db.commit()
    mem_db.refresh(ex)

    from app.api.v1.auth import get_current_user

    def _override_db():
        yield mem_db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        client = TestClient(app)
        headers = {}

        # 1. Candidato aparece antes de ignorar
        r1 = client.get("/api/tfd/viagens-fila/candidatos-agendados", headers=headers)
        assert r1.status_code == 200
        assert any(c["exame_fila_id"] == ex.id for c in r1.json())

        # 2. Ignorar candidato
        r2 = client.post("/api/tfd/viagens-fila/ignorar-agendados", json={"ids": [ex.id]}, headers=headers)
        assert r2.status_code == 200
        assert r2.json()["ignorados"] == 1

        # 3. Nao aparece mais nos candidatos
        r3 = client.get("/api/tfd/viagens-fila/candidatos-agendados", headers=headers)
        assert r3.status_code == 200
        assert all(c["exame_fila_id"] != ex.id for c in r3.json())

        # 4. Excluir TipoFila em uso retorna 409
        r4 = client.delete(f"/api/tfd/tipos/{tipo.id}", headers=headers)
        assert r4.status_code == 409
    finally:
        app.dependency_overrides.clear()


def test_puxar_agendados_agrupa_varios_procedimentos_em_uma_pessoa(mem_db: Session):
    """Três exames do mesmo paciente/dia/destino geram uma única pessoa na fila."""
    admin = User(
        username="admin_puxar",
        nome="Admin Puxar",
        password_hash=hash_password("123456"),
        is_superuser=True,
        area="painel",
        is_active=True,
        must_change_password=False,
    )
    pac = Paciente(nome="IGOR EDUARDO SOARES DE OLIVEIRA", cpf="99988877766", codigo_prontuario="PR-400001")
    outro = Paciente(nome="OUTRA PESSOA", cpf="11122233344", codigo_prontuario="PR-400002")
    mem_db.add_all([admin, pac, outro])
    mem_db.commit()
    mem_db.refresh(admin)
    mem_db.refresh(pac)
    mem_db.refresh(outro)

    dia = date(2026, 11, 23)
    exames = [
        ExameFila(
            paciente_id=pac.id,
            exame="0301010072 - CONSULTA MEDICA EM ATENÇÃO ESPECIALIZADA",
            status="agendado",
            data_pedido=date(2026, 11, 1),
            data_agendada=dia,
            unidade_nome="ESF RECANTO DO LAGO",
            destino="ESF RECANTO DO LAGO",
        ),
        ExameFila(
            paciente_id=pac.id,
            exame="9999999214 - RX PERNA PERFIL (ESQUERDA)",
            status="agendado",
            data_pedido=date(2026, 11, 1),
            data_agendada=dia,
            unidade_nome="ESF RECANTO DO LAGO",
            destino="ESF RECANTO DO LAGO",
        ),
        ExameFila(
            paciente_id=pac.id,
            exame="9999999213 - RX PERNA AP (ESQUERDA)",
            status="agendado",
            data_pedido=date(2026, 11, 1),
            data_agendada=dia,
            unidade_nome="ESF RECANTO DO LAGO",
            destino="ESF RECANTO DO LAGO",
        ),
        ExameFila(
            paciente_id=outro.id,
            exame="0205020143 - ULTRASSONOGRAFIA OBSTETRICA",
            status="agendado",
            data_pedido=date(2026, 11, 1),
            data_agendada=dia,
            unidade_nome="UBS CENTRO",
            destino="UBS CENTRO",
        ),
        ExameFila(
            paciente_id=pac.id,
            exame="0202010473 - DOSAGEM DE GLICOSE",
            status="agendado",
            data_pedido=date(2026, 11, 2),
            data_agendada=date(2026, 12, 1),
            unidade_nome="ESF RECANTO DO LAGO",
            destino="ESF RECANTO DO LAGO",
        ),
    ]
    mem_db.add_all(exames)
    mem_db.commit()
    for ex in exames:
        mem_db.refresh(ex)

    from app.api.v1.auth import get_current_user

    def _override_db():
        yield mem_db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        client = TestClient(app)

        # Prévia: uma pessoa para os 3 procedimentos + uma pessoa no outro dia.
        r1 = client.get("/api/tfd/viagens-fila/candidatos-agendados")
        assert r1.status_code == 200, r1.text
        cands = r1.json()
        assert len(cands) == 3
        igor = next(c for c in cands if c["paciente_id"] == pac.id and c["data_agendada"] == "2026-11-23")
        assert len(igor["exame_fila_ids"]) == 3
        assert "CONSULTA MEDICA" in igor["exame"]
        assert "RX PERNA PERFIL" in igor["exame"]
        assert "RX PERNA AP" in igor["exame"]

        # Seleciona apenas UM dos procedimentos: ainda cria uma pessoa só.
        r2 = client.post(
            "/api/tfd/viagens-fila/puxar-agendados",
            json={"ids": [igor["exame_fila_id"]]},
            params={"data": "2026-11-23"},
        )
        assert r2.status_code == 200, r2.text
        assert r2.json()["criados"] == 1

        fila = mem_db.exec(select(ViagemFila).where(ViagemFila.paciente_id == pac.id)).all()
        assert len(fila) == 1
        assert fila[0].data_consulta == dia
        # O transporte leva todos os procedimentos do dia no tratamento.
        assert "CONSULTA MEDICA" in fila[0].tratamento
        assert "RX PERNA PERFIL" in fila[0].tratamento
        assert "RX PERNA AP" in fila[0].tratamento

        # O grupo do dia some da prévia (mesmo com exames sem vínculo direto).
        r3 = client.get("/api/tfd/viagens-fila/candidatos-agendados")
        assert r3.status_code == 200
        restantes = r3.json()
        assert all(c["data_agendada"] != "2026-11-23" or c["paciente_id"] != pac.id for c in restantes)
        assert any(c["paciente_id"] == pac.id and c["data_agendada"] == "2026-12-01" for c in restantes)

        # Puxar de novo não duplica a pessoa.
        r4 = client.post("/api/tfd/viagens-fila/puxar-agendados", json={}, params={"data": "2026-11-23"})
        assert r4.status_code == 200
        assert r4.json()["criados"] == 1  # apenas a outra pessoa (UBS CENTRO)
        assert len(mem_db.exec(select(ViagemFila).where(ViagemFila.paciente_id == pac.id)).all()) == 1
    finally:
        app.dependency_overrides.clear()


def test_ignorar_agendados_expande_o_grupo_do_paciente(mem_db: Session):
    admin = User(
        username="admin_ignorar_grupo",
        nome="Admin Ignorar",
        password_hash=hash_password("123456"),
        is_superuser=True,
        area="painel",
        is_active=True,
        must_change_password=False,
    )
    pac = Paciente(nome="PACIENTE GRUPO", cpf="55566677788", codigo_prontuario="PR-400003")
    mem_db.add_all([admin, pac])
    mem_db.commit()
    mem_db.refresh(admin)
    mem_db.refresh(pac)

    dia = date(2026, 11, 23)
    a = ExameFila(
        paciente_id=pac.id, exame="RX 1", status="agendado",
        data_pedido=date(2026, 11, 1), data_agendada=dia,
        unidade_nome="ESF A", destino="ESF A",
    )
    b = ExameFila(
        paciente_id=pac.id, exame="RX 2", status="agendado",
        data_pedido=date(2026, 11, 1), data_agendada=dia,
        unidade_nome="ESF A", destino="ESF A",
    )
    mem_db.add_all([a, b])
    mem_db.commit()
    mem_db.refresh(a)
    mem_db.refresh(b)

    from app.api.v1.auth import get_current_user

    def _override_db():
        yield mem_db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        client = TestClient(app)
        r = client.post("/api/tfd/viagens-fila/ignorar-agendados", json={"ids": [a.id]})
        assert r.status_code == 200, r.text
        assert r.json()["ignorados"] == 2
        for ex_id in (a.id, b.id):
            ex = mem_db.get(ExameFila, ex_id)
            assert ex.ignorar_fila_viagem is True
    finally:
        app.dependency_overrides.clear()


def test_consolidar_duplicados_cns_variacao_nome_e_nasc_e_nome_completo_sem_cpf(mem_db: Session):
    # 1. Mesmo CNS, variacao ortografica no nome e nascimento com >2 dias de diferenca (1 ano)
    a1 = Paciente(
        nome="WESCLEY DONIZETT FERNANDES",
        cpf="11111111111",
        cns="708403777697067",
        nascimento=date(1994, 11, 3),
        nome_mae="MARIA FERNANDES",
        co_seq_cidadao_pec=23645,
        codigo_prontuario="PR-300001",
        acs_nome="JOANA ACS",
    )
    a2 = Paciente(
        nome="WESCLEY DONIZETTI FERNANDES",
        cpf="",
        cns="708403777697067",
        nascimento=date(1993, 11, 2),
        nome_mae="MARIA FERNANDES",
        co_seq_cidadao_pec=8353,
        codigo_prontuario="PR-300002",
    )
    # 2. Mesmo CNS, sobrenomes invertidos e diferenca de 3 dias no nascimento
    b1 = Paciente(
        nome="JOAO MIGUEL DE MELO SOUZA",
        cpf="22222222222",
        cns="702401367107730",
        nascimento=date(2007, 11, 11),
        nome_mae="ANA SOUZA",
        co_seq_cidadao_pec=26269,
        codigo_prontuario="PR-300003",
    )
    b2 = Paciente(
        nome="JOAO MIGUEL DE SOUZA MELO",
        cpf="",
        cns="702401367107730",
        nascimento=date(2007, 11, 8),
        nome_mae="ANA SOUZA",
        co_seq_cidadao_pec=14699,
        codigo_prontuario="PR-300004",
    )
    # 3. Mesmo nome completo (3+ palavras) + nascimento identico, CNS provisorio vs definitivo, mae divergente, apenas 1 com CPF
    c1 = Paciente(
        nome="GISLENE MARIA ROCHA",
        cpf="33333333333",
        cns="701000000000001",
        nascimento=date(1972, 9, 21),
        nome_mae="APARECIDA SOARES ROCHA",
        co_seq_cidadao_pec=21417,
        codigo_prontuario="PR-300005",
    )
    c2 = Paciente(
        nome="GISLENE MARIA ROCHA",
        cpf="",
        cns="701000000000002",
        nascimento=date(1972, 9, 21),
        nome_mae="PEDRO SILVIO ROCHA",
        co_seq_cidadao_pec=11236,
        codigo_prontuario="PR-300006",
    )
    mem_db.add_all([a1, a2, b1, b2, c1, c2])
    mem_db.commit()

    res = consolidar_pacientes_duplicados(mem_db, remover_inelegiveis_sem_vinculo=False)
    restantes = list(mem_db.exec(select(Paciente)).all())
    assert res["duplicados_mesclados"] == 3
    assert len(restantes) == 3


def test_construir_query_pec_inclui_no_acs_pec():
    from app.services.pec_sync import _construir_query_pec

    cols_pec = {
        "tb_cidadao": {"co_seq_cidadao", "no_cidadao", "nu_cpf", "nu_cns", "dt_nascimento", "no_sexo", "no_mae", "ds_logradouro", "nu_numero", "ds_complemento", "no_bairro", "ds_cep", "ds_ponto_referencia", "nu_micro_area", "dt_atualizado", "st_ativo"},
        "tb_ods_cidadaos_vinculados": {"co_cidadao", "nu_ine_vinc_equipe", "no_equipe_vinc_equipe", "nu_micro_area_domicilio", "no_acs"},
        "tb_cds_cad_individual": {"co_seq_cds_cad_individual", "co_cidadao", "co_cds_prof", "st_versao_atual", "dt_cad_individual"},
        "tb_cds_prof": {"co_seq_cds_prof", "no_profissional"},
        "tb_fat_cidadao_pec": {"co_seq_fat_cidadao_pec", "co_cidadao", "co_dim_unidade_saude_vinc", "co_dim_equipe_vinc"},
        "tb_fat_cad_individual": {"co_seq_fat_cad_individual", "co_fat_cidadao_pec", "co_dim_profissional", "co_dim_cbo", "co_dim_tempo", "st_ficha_inativa"},
        "tb_dim_profissional": {"co_seq_dim_profissional", "no_profissional"},
        "tb_dim_cbo": {"co_seq_dim_cbo", "nu_cbo"},
    }
    sql = _construir_query_pec(cols_pec)
    assert "no_acs_pec" in sql
    assert "tb_cds_prof" in sql
    assert "tb_fat_cad_individual" in sql
    assert "5151%" in sql
    assert "322255" in sql

    cols_pec_cns = {
        "tb_cidadao": cols_pec["tb_cidadao"],
        "tb_cds_cad_individual": {"co_seq_cds_cad_individual", "co_cidadao", "co_cds_prof", "st_versao_atual", "dt_cad_individual"},
        "tb_cds_prof": {"co_seq_cds_prof", "nu_cns"},
        "tb_prof": {"co_seq_prof", "nu_cns", "no_profissional"},
        "tb_fat_cidadao_pec": cols_pec["tb_fat_cidadao_pec"],
        "tb_fat_cidadao_territorio": {"co_seq_fat_cidadao_territorio", "co_fat_cidadao_pec", "co_dim_profissional", "co_dim_cbo", "co_dim_tempo"},
        "tb_fat_visita_domiciliar": {"co_seq_fat_visita_domiciliar", "co_fat_cidadao_pec", "co_dim_profissional", "co_dim_cbo", "co_dim_tempo"},
        "tb_dim_profissional": cols_pec["tb_dim_profissional"],
        "tb_dim_cbo": cols_pec["tb_dim_cbo"],
    }
    sql2 = _construir_query_pec(cols_pec_cns)
    assert "pf_cds.nu_cns" in sql2
    assert "tb_fat_cidadao_territorio" in sql2
    assert "tb_fat_visita_domiciliar" in sql2

    # Mudança de território (PEC 5+): vínculo encerrado sem vínculo novo.
    cols_pec_terr = dict(cols_pec)
    cols_pec_terr["tb_cidadao_vinculacao_equipe"] = {
        "co_seq_cidadao_vinculacao_eqp",
        "co_cidadao",
        "nu_ine",
        "nu_cnes",
        "st_saida_cadastro_territorio",
        "dt_atualizacao_cadastro",
    }
    sql_terr = _construir_query_pec(cols_pec_terr)
    assert "st_saida_territorio_pec" in sql_terr
    assert "st_saida_cadastro_territorio" in sql_terr
    assert "NOT EXISTS" in sql_terr
    # Sem a coluna no PEC, a expressão vira vazio (não quebra a query).
    assert "'' AS st_saida_territorio_pec" in _construir_query_pec(cols_pec)

    cols_pec_cnf = {
        "tb_cidadao": cols_pec["tb_cidadao"],
        "tb_cidadao_nucleo_familiar": {"co_seq_cidadao_nucleo_familiar", "co_cidadao", "co_familia", "nu_cns_profissional", "nu_cbo2002", "st_responsavel"},
        "tb_prof": {"co_seq_prof", "nu_cns", "nu_cpf", "no_civil_profissional"},
    }
    sql3 = _construir_query_pec(cols_pec_cnf)
    assert "tb_cidadao_nucleo_familiar" in sql3
    assert "no_civil_profissional" in sql3
    assert "5151%" in sql3
    assert "322255" in sql3


def test_gerenciar_lancamentos_terceiros_tfd_editar_e_excluir(mem_db: Session):
    from app.core.deps import get_current_user
    from app.models.cadastros_saude import UnidadeSaude

    u1 = UnidadeSaude(nome="UBS A", cnes="1111111", ativo=True)
    u2 = UnidadeSaude(nome="UBS B", cnes="2222222", ativo=True)
    pac = Paciente(nome="PACIENTE TERCEIROS", cpf="55566677788", codigo_prontuario="PR-400001")
    mem_db.add_all([u1, u2, pac])
    mem_db.commit()
    mem_db.refresh(u1)
    mem_db.refresh(u2)
    mem_db.refresh(pac)

    ex = ExameFila(
        paciente_id=pac.id,
        exame="TOMOGRAFIA",
        tipo_fila="ELETIVO",
        status="aguardando",
        prioridade="rotina",
        especialidade="CLÍNICA MÉDICA",
        data_pedido=date(2026, 12, 2),
        unidade_saude_id=u2.id,
        criado_por="Outro Operador",
        ativo=True,
    )
    mem_db.add(ex)
    operador = User(
        username="op_tfd_terceiros",
        password_hash=hash_password("Teste123!"),
        nome="Operador TFD",
        telas="tfd_fila_lancamento",
        unidade_saude_id=u1.id,
        restringir_psf_unidade_medico=True,
        gerenciar_lancamentos_terceiros=False,
        is_superuser=False,
        is_active=True,
        must_change_password=False,
    )
    mem_db.add(operador)
    mem_db.commit()
    mem_db.refresh(ex)
    mem_db.refresh(operador)

    def _override_db():
        yield mem_db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: operador
    try:
        client = TestClient(app)

        # Sem a permissao: bloqueado para editar e excluir lancamento de outro usuario/unidade
        r_edit_403 = client.put(
            f"/api/tfd/exames/{ex.id}",
            json={
                "paciente_id": pac.id,
                "exame": "TOMOGRAFIA DE CRANIO",
                "especialidade": "CLÍNICA MÉDICA",
                "tipo_fila": "ELETIVO",
                "status": "aguardando",
                "prioridade": "rotina",
                "data_pedido": "2026-12-02",
            },
        )
        assert r_edit_403.status_code == 403

        r_del_403 = client.delete(f"/api/tfd/exames/{ex.id}?motivo=Teste")
        assert r_del_403.status_code == 403

        # Habilita gerenciar_lancamentos_terceiros: passa a editar e excluir livremente
        operador.gerenciar_lancamentos_terceiros = True
        mem_db.add(operador)
        mem_db.commit()

        r_edit_ok = client.put(
            f"/api/tfd/exames/{ex.id}",
            json={
                "paciente_id": pac.id,
                "exame": "TOMOGRAFIA DE CRANIO",
                "especialidade": "CLÍNICA MÉDICA",
                "tipo_fila": "ELETIVO",
                "status": "aguardando",
                "prioridade": "rotina",
                "data_pedido": "2026-12-02",
            },
        )
        assert r_edit_ok.status_code == 200
        assert r_edit_ok.json()["exame"] == "TOMOGRAFIA DE CRANIO"

        r_del_ok = client.delete(f"/api/tfd/exames/{ex.id}?motivo=Ajuste+TFD")
        assert r_del_ok.status_code == 204
    finally:
        app.dependency_overrides.clear()
