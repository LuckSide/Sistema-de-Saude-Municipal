"""Uso do vínculo profissional x equipe do CNES para corrigir o ACS do paciente."""

from sqlmodel import Session, SQLModel, create_engine, select

from app.models.cadastros_saude import (
    EquipeProfissional,
    EquipeSaude,
    Medico,
    UnidadeSaude,
)
from app.models.tfd import Paciente
from app.services.acs_cnes_service import (
    carregar_mapa_acs_cnes,
    normalizar_nome_acs,
    reconciliar_acs_pacientes_cnes,
    resolver_acs_cnes,
)


def _db():
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _seed(db: Session) -> dict:
    cidade_nova = UnidadeSaude(nome="ESF Cidade Nova", cnes="1111111", ativo=True)
    central = UnidadeSaude(nome="ESF Central", cnes="2222222", ativo=True)
    db.add_all([cidade_nova, central])
    db.flush()

    eq_cidade_nova = EquipeSaude(
        unidade_saude_id=cidade_nova.id,
        ine="0001111111",
        nome_equipe="ESF Cidade Nova",
        ativo=True,
    )
    eq_central = EquipeSaude(
        unidade_saude_id=central.id,
        ine="0002222222",
        nome_equipe="ESF Central",
        ativo=True,
    )
    db.add_all([eq_cidade_nova, eq_central])
    db.flush()

    ana = Medico(
        nome="ANA COSTA",
        cbo_codigo="515105",
        cbo_descricao="Agente Comunitário de Saúde",
        unidades_ids=str(cidade_nova.id),
        ativo=True,
    )
    luciene = Medico(
        nome="LUCIENE DA SILVA",
        cbo_codigo="515105",
        cbo_descricao="Agente Comunitário de Saúde",
        unidades_ids=str(central.id),
        ativo=True,
    )
    ace = Medico(
        nome="JOSE CONTROLE",
        cbo_codigo="515140",
        cbo_descricao="Agente de Combate a Endemias",
        unidades_ids=str(cidade_nova.id),
        ativo=True,
    )
    db.add_all([ana, luciene, ace])
    db.flush()

    db.add_all(
        [
            EquipeProfissional(
                equipe_id=eq_cidade_nova.id,
                medico_id=ana.id,
                funcao="AGENTE COMUNITARIO DE SAUDE",
            ),
            EquipeProfissional(
                equipe_id=eq_central.id,
                medico_id=luciene.id,
                funcao="AGENTE COMUNITARIO DE SAUDE",
            ),
            EquipeProfissional(
                equipe_id=eq_cidade_nova.id,
                medico_id=ace.id,
                funcao="AGENTE DE COMBATE A ENDEMIAS",
            ),
        ]
    )
    db.commit()
    return {
        "cidade_nova": cidade_nova,
        "central": central,
        "eq_cidade_nova": eq_cidade_nova,
        "eq_central": eq_central,
        "ana": ana,
        "luciene": luciene,
        "ace": ace,
    }


def test_mapa_acs_por_equipe_e_unidade():
    with _db() as db:
        dados = _seed(db)
        mapa = carregar_mapa_acs_cnes(db)

        assert mapa.por_ine["0001111111"] == ["ANA COSTA"]
        assert mapa.por_ine["0002222222"] == ["LUCIENE DA SILVA"]
        assert "JOSE CONTROLE" not in mapa.por_ine.get("0001111111", [])
        assert mapa.por_unidade[dados["cidade_nova"].id] == ["ANA COSTA"]


def test_reconcilia_paciente_com_acs_de_outra_equipe():
    with _db() as db:
        dados = _seed(db)
        paciente = Paciente(
            nome="MARIA DE FATIMA",
            equipe_ine="0001111111",
            unidade_saude_id=dados["cidade_nova"].id,
            acs_nome="LUCIENE DA SILVA",
        )
        db.add(paciente)
        db.commit()

        alterados = reconciliar_acs_pacientes_cnes(db)
        db.commit()
        db.refresh(paciente)

        assert alterados == 1
        assert paciente.acs_nome == "ANA COSTA"


def test_preserva_acs_que_pertence_a_equipe():
    with _db() as db:
        dados = _seed(db)
        paciente = Paciente(
            nome="JOAO SOUZA",
            equipe_ine="0001111111",
            unidade_saude_id=dados["cidade_nova"].id,
            acs_nome="ANA COSTA",
        )
        db.add(paciente)
        db.commit()

        alterados = reconciliar_acs_pacientes_cnes(db)
        db.commit()
        db.refresh(paciente)

        assert alterados == 0
        assert paciente.acs_nome == "ANA COSTA"


def test_paciente_de_outra_equipe_mantem_seu_acs():
    with _db() as db:
        dados = _seed(db)
        paciente = Paciente(
            nome="PEDRO ALVES",
            equipe_ine="0002222222",
            unidade_saude_id=dados["central"].id,
            acs_nome="LUCIENE DA SILVA",
        )
        db.add(paciente)
        db.commit()

        alterados = reconciliar_acs_pacientes_cnes(db)
        db.commit()
        db.refresh(paciente)

        assert alterados == 0
        assert paciente.acs_nome == "LUCIENE DA SILVA"


def test_unidade_do_paciente_tem_prioridade_sobre_ine_desatualizado():
    """Se o INE do PEC estiver velho, o ACS não pode ser de outro PSF."""
    with _db() as db:
        dados = _seed(db)
        paciente = Paciente(
            nome="MARIA DE FATIMA",
            # INE desatualizado apontando para a equipe Central, mas a unidade
            # atual do paciente é Cidade Nova.
            equipe_ine="0002222222",
            unidade_saude_id=dados["cidade_nova"].id,
            acs_nome="LUCIENE DA SILVA",
        )
        db.add(paciente)
        db.commit()

        alterados = reconciliar_acs_pacientes_cnes(db)
        db.commit()
        db.refresh(paciente)

        assert alterados == 1
        assert paciente.acs_nome == "ANA COSTA"


def test_resolver_por_ine_aceita_ine_sem_zeros_a_esquerda():
    with _db() as db:
        _seed(db)
        mapa = carregar_mapa_acs_cnes(db)

        assert (
            resolver_acs_cnes(
                mapa,
                ine="1111111",
                unidade_id=None,
                acs_atual="LUCIENE DA SILVA",
            )
            == "ANA COSTA"
        )


def test_sem_cnes_mantem_comportamento_anterior():
    with _db() as db:
        mapa = carregar_mapa_acs_cnes(db)
        assert mapa.vazio is True
        assert (
            resolver_acs_cnes(
                mapa,
                ine="0001111111",
                unidade_id=1,
                acs_atual="LUCIENE DA SILVA",
            )
            is None
        )


def test_normalizacao_de_nome_acs():
    assert normalizar_nome_acs("  João   da Silva ") == "JOAO DA SILVA"
    assert normalizar_nome_acs("ANA-C0STA") == "ANA C0STA"


def test_resolver_acs_do_pec_usa_equipe_do_cnes():
    from app.services.pec_sync import _resolver_acs_linha

    with _db() as db:
        dados = _seed(db)
        mapa = carregar_mapa_acs_cnes(db)
        row_map = {"no_acs_pec": "LUCIENE DA SILVA", "nu_ine_acs": "0002222222"}

        nome = _resolver_acs_linha(
            row_map,
            "0001111111",
            "01",
            {},
            mapa_acs_cnes=mapa,
            unidade_id=dados["cidade_nova"].id,
        )
        assert nome == "ANA COSTA"


def test_sincronizacao_cnes_reconcilia_acs_do_paciente():
    """A sincronização do CNES corrige o ACS de pacientes já cadastrados."""
    from app.models.integracoes import IntegrationSettings
    from app.models.settings import SystemSettings
    from app.services.cnes_sync_service import executar_upsert_cnes

    with _db() as db:
        db.add(SystemSettings(id=1, cidade="Guapé", uf="MG", codigo_ibge="312810"))
        db.add(IntegrationSettings(id=1))
        cidade_nova = UnidadeSaude(nome="ESF Cidade Nova", cnes="1111111", ativo=True)
        central = UnidadeSaude(nome="ESF Central", cnes="2222222", ativo=True)
        db.add_all([cidade_nova, central])
        db.flush()
        ana = Medico(
            nome="ANA COSTA",
            cbo_codigo="515105",
            cbo_descricao="Agente Comunitário de Saúde",
            ativo=True,
        )
        luciene = Medico(
            nome="LUCIENE DA SILVA",
            cbo_codigo="515105",
            cbo_descricao="Agente Comunitário de Saúde",
            ativo=True,
        )
        db.add_all([ana, luciene])
        paciente = Paciente(
            nome="MARIA DE FATIMA",
            equipe_ine="0001111111",
            unidade_saude_id=cidade_nova.id,
            acs_nome="LUCIENE DA SILVA",
        )
        db.add(paciente)
        db.commit()

        payload = {
            "unidades": [
                {"cnes": "1111111", "nome": "ESF CIDADE NOVA", "ativo": True},
                {"cnes": "2222222", "nome": "ESF CENTRAL", "ativo": True},
            ],
            "profissionais": [],
            "equipes": [
                {
                    "ine": "0001111111",
                    "nome_equipe": "ESF Cidade Nova",
                    "cnes_unidade": "1111111",
                    "profissionais": [
                        {
                            "nome": "ANA COSTA",
                            "funcao": "AGENTE COMUNITARIO DE SAUDE",
                        }
                    ],
                },
                {
                    "ine": "0002222222",
                    "nome_equipe": "ESF Central",
                    "cnes_unidade": "2222222",
                    "profissionais": [
                        {
                            "nome": "LUCIENE DA SILVA",
                            "funcao": "AGENTE COMUNITARIO DE SAUDE",
                        }
                    ],
                },
            ],
        }

        resumo = executar_upsert_cnes(db, payload, origem="teste")
        db.refresh(paciente)

        assert resumo["acs_reconciliados"] == 1
        assert paciente.acs_nome == "ANA COSTA"


def test_sem_candidato_unico_nao_sorteia_o_primeiro_acs():
    """Unidade com vários ACS e nenhum do PEC válido: preserva (devolve "").

    Antes, o resolver devolvia o primeiro ACS em ordem alfabética, o que
    colocava o mesmo agente em milhares de pacientes.
    """
    with _db() as db:
        unidade = UnidadeSaude(nome="ESF Vários ACS", cnes="3333333", ativo=True)
        db.add(unidade)
        db.flush()
        equipe = EquipeSaude(
            unidade_saude_id=unidade.id,
            ine="0003333333",
            nome_equipe="ESF Vários ACS",
            ativo=True,
        )
        db.add(equipe)
        db.flush()
        for nome in ("ANA COSTA", "BRUNA LIMA", "CARLA DIAS"):
            med = Medico(
                nome=nome,
                cbo_codigo="515105",
                cbo_descricao="Agente Comunitário de Saúde",
                unidades_ids=str(unidade.id),
                ativo=True,
            )
            db.add(med)
            db.flush()
            db.add(
                EquipeProfissional(
                    equipe_id=equipe.id,
                    medico_id=med.id,
                    funcao="AGENTE COMUNITARIO DE SAUDE",
                )
            )
        db.commit()

        mapa = carregar_mapa_acs_cnes(db)
        assert len(mapa.por_unidade[unidade.id]) == 3

        # ACS de outra equipe/unidade e sem microárea: não há como escolher.
        assert (
            resolver_acs_cnes(
                mapa,
                ine="0003333333",
                unidade_id=unidade.id,
                acs_atual="LUCIENE DA SILVA",
            )
            == ""
        )

        # O ACS informado e válido continua preservado.
        assert (
            resolver_acs_cnes(
                mapa,
                ine="0003333333",
                unidade_id=unidade.id,
                acs_atual="BRUNA LIMA",
            )
            == "BRUNA LIMA"
        )


def test_mapa_acs_inclui_profissional_inativo_do_cnes():
    """``medicos.ativo`` pode estar defasado; o vínculo com a equipe ainda vale."""
    with _db() as db:
        dados = _seed(db)
        dados["ana"].ativo = False
        db.add(dados["ana"])
        db.commit()

        mapa = carregar_mapa_acs_cnes(db)
        assert "ANA COSTA" in mapa.por_ine["0001111111"]
        assert "ANA COSTA" in mapa.por_unidade[dados["cidade_nova"].id]


def test_resolver_acs_linha_usa_microarea_mesmo_fora_do_cnes():
    """O mapa da microárea vem das visitas da equipe e não depende do CNES.

    Caso real: ACS ativa no PEC (milhares de visitas) mas sem vínculo no CNES
    local. O CNES não pode rejeitar a microárea e deixar o paciente com o ACS
    errado.
    """
    from app.services.acs_cnes_service import MapaAcsCnes
    from app.services.pec_sync import _resolver_acs_linha

    mapa_cnes = MapaAcsCnes(
        por_ine={"0000245410": ["ANA COSTA", "BRUNA LIMA"]},
        por_unidade={106: ["ANA COSTA", "BRUNA LIMA"]},
    )
    mapa_micro = {("0000245410", "25"): "JEICE SOARES SILVEIRA"}

    nome = _resolver_acs_linha(
        {},
        "0000245410",
        "25",
        mapa_micro,
        mapa_acs_cnes=mapa_cnes,
        unidade_id=106,
    )
    assert nome == "JEICE SOARES SILVEIRA"


def test_resolver_acs_linha_usa_ine_e_microarea_gravados_no_paciente():
    """PEC sem INE/microárea não pode perder o vínculo já gravado no paciente."""
    from app.services.pec_sync import _resolver_acs_linha

    mapa = {("0000245453", "15"): "Suellen Aparecida Dutra Florencio"}

    # PEC veio vazio; usa o INE/microárea já gravados.
    assert (
        _resolver_acs_linha(
            {},
            "",
            "",
            mapa,
            ine_atual="0000245453",
            micro_atual="15",
        )
        == "Suellen Aparecida Dutra Florencio"
    )

    # Sem INE nenhum, mas com unidade + microárea.
    assert (
        _resolver_acs_linha(
            {},
            "",
            "15",
            {},
            unidade_id=102,
            mapa_acs_unidade_micro={(102, "15"): "Suellen Aparecida Dutra Florencio"},
        )
        == "Suellen Aparecida Dutra Florencio"
    )
