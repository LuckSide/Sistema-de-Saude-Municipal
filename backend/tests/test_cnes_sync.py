"""Testes automatizados da sincronização e importação do CNES (DEMAS, ZIP, XML e BCK).

Cobre:
- Idempotência e ausência de duplicidade em Unidades, Profissionais, Serviços e Equipes (INE)
- Match prioritário por CNES / CNS / CPF / Conselho+UF e secundário por nome normalizado
- Preservação de CNS/CPF válidos locais diante de campos vazios/mascarados (LGPD)
- Importação via ZIP (CSVs DATASUS filtrados por IBGE), XML (SCNES) e dry_run
- Tratamento seguro (HTTP 422, sem 500) para backup binário Firebird (.bck) e suporte a .bck GZIP/ZIP
- Proteção RBAC restringindo sincronização/importação a administradores
"""

from __future__ import annotations

import gzip
import io
import zipfile

from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.deps import get_current_user_senha_ok, get_db
from app.main import app
from app.models.cadastros_saude import (
    EquipeProfissional,
    EquipeSaude,
    Medico,
    UnidadeMedico,
    UnidadeSaude,
    UnidadeServicoEspecializado,
)
from app.models.settings import SystemSettings
from app.models.user import User
from app.services import cnes_parser_connector
from app.services.cnes_sync_service import executar_upsert_cnes


def _gerar_cns_valido(prefixo11: str) -> str:
    """Gera um CNS definitivo válido (início 1 ou 2) pelo algoritmo módulo 11."""
    soma = sum(int(prefixo11[i]) * (15 - i) for i in range(11))
    resto = soma % 11
    dv = 11 - resto
    if dv == 11:
        dv = 0
    if dv == 10:
        soma += 2
        dv = 11 - (soma % 11)
        if dv == 11:
            dv = 0
        return f"{prefixo11}001{dv}"
    return f"{prefixo11}000{dv}"


def _criar_db_memoria():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    return engine


def _seed_usuarios_e_settings(db: Session, codigo_ibge: str = "312810") -> tuple[User, User, User]:
    admin = User(
        id=1,
        username="admin_cnes",
        password_hash="x",
        nome="Admin CNES",
        is_superuser=True,
        is_active=True,
        must_change_password=False,
        telas="usuarios,integracoes,cfg_geral",
        acoes="{}",
    )
    operador = User(
        id=2,
        username="operador_tfd",
        password_hash="x",
        nome="Operador Comum",
        is_superuser=False,
        is_active=True,
        must_change_password=False,
        # Mesmo possuindo "integracoes", cfg_geral é EXCLUSIVA e não é herdada
        telas="tfd,integracoes",
        acoes='{"tfd":["ver","criar","editar"],"integracoes":["ver","editar"]}',
    )
    leitor_cfg = User(
        id=3,
        username="leitor_cfg_geral",
        password_hash="x",
        nome="Leitor Config",
        is_superuser=False,
        is_active=True,
        must_change_password=False,
        telas="cfg_geral",
        acoes='{"cfg_geral":["ver"]}',
    )
    settings_row = SystemSettings(
        id=1,
        cidade="Guapé",
        uf="MG",
        codigo_ibge=codigo_ibge,
    )
    db.add(admin)
    db.add(operador)
    db.add(leitor_cfg)
    db.add(settings_row)
    db.commit()
    return admin, operador, leitor_cfg


def test_upsert_cnes_idempotencia_e_match_sem_duplicidade():
    engine = _criar_db_memoria()
    cns_dr_joao = _gerar_cns_valido("10020030040")
    cns_enf_maria = _gerar_cns_valido("20030040050")
    cns_rt = _gerar_cns_valido("11122233344")

    with Session(engine) as db:
        _seed_usuarios_e_settings(db)

        # Unidade 1: já possui CNES (deve casar por CNES e manter o ID original)
        u1 = UnidadeSaude(
            nome="UBS Central Guapé",
            cnes="2146479",
            tipo_estabelecimento="02",
            codigo_ibge="312810",
            ativo=True,
        )
        # Unidade 2: ainda sem CNES preenchido (deve casar por nome normalizado e enriquecer CNES)
        u2 = UnidadeSaude(
            nome="PSF   Bela   Vista  ",
            cnes="",
            tipo_estabelecimento="",
            codigo_ibge="",
            ativo=True,
        )
        db.add(u1)
        db.add(u2)
        db.flush()

        # Profissional 1: já cadastrado sem CNS, mas com CRM e CPF (deve casar por CPF/CRM)
        m1 = Medico(
            nome="Dr. João Pedro",
            cpf="11144477735",
            cns="",
            crm="CRM/MG 123456",
            conselho_tipo="CRM",
            conselho_uf="MG",
            cbo_codigo="225125",
            chs_total=20,
            ativo=True,
        )
        # Profissional 2: cadastrado só pelo nome sem acento/espaços diferentes
        m2 = Medico(
            nome="Maria José Oliveira",
            cpf="",
            cns="",
            crm="",
            cbo_codigo="",
            chs_total=0,
            ativo=True,
        )
        db.add(m1)
        db.add(m2)
        db.flush()

        # Vínculo de usuário existente ao profissional m1 (nunca pode quebrar)
        u_med = User(
            username="joao.medico",
            password_hash="x",
            nome="Dr. João Pedro",
            medico_id=m1.id,
            is_active=True,
            must_change_password=False,
        )
        db.add(u_med)
        db.commit()

        u1_id, u2_id, m1_id, m2_id = u1.id, u2.id, m1.id, m2.id

        payload = {
            "unidades": [
                {
                    "cnes": "2146479",
                    "nome": "UBS CENTRAL GUAPE",
                    "tipo_estabelecimento": "02",
                    "codigo_ibge": "312810",
                    "responsavel_tecnico_nome": "Dr. João Pedro",
                    "responsavel_tecnico_cns": cns_rt,
                    "endereco": "Praça Central",
                    "numero": "10",
                    "telefone": "(35) 3856-1000",
                    "ativo": True,
                },
                {
                    "cnes": "2147092",
                    "nome": "PSF BELA VISTA",
                    "tipo_estabelecimento": "02",
                    "codigo_ibge": "312810",
                    "endereco": "Rua das Flores",
                    "ativo": True,
                },
            ],
            "profissionais": [
                {
                    "cns": cns_dr_joao,
                    "cpf": "11144477735",
                    "nome": "DR JOAO PEDRO",
                    "crm": "123456",
                    "conselho_tipo": "CRM",
                    "conselho_uf": "MG",
                    "cbo_codigo": "225142",
                    "cbo_descricao": "Médico da Estratégia de Saúde da Família",
                    "vinculo": "ESTATUTARIO",
                    "chs_total": 40,
                    "chs_ambulatorial": 40,
                    "cnes_unidade": "2146479",
                },
                {
                    "cns": cns_enf_maria,
                    "nome": "MARIA JOSE OLIVEIRA",
                    "crm": "654321",
                    "conselho_tipo": "COREN",
                    "conselho_uf": "MG",
                    "cbo_codigo": "223565",
                    "cbo_descricao": "Enfermeiro da Estratégia de Saúde da Família",
                    "chs_total": 40,
                    "cnes_unidade": "2147092",
                },
            ],
            "servicos": [
                {
                    "cnes_unidade": "2146479",
                    "servico_codigo": "106",
                    "servico_descricao": "Atenção à Saúde Bucal",
                    "classificacao_codigo": "001",
                    "classificacao_descricao": "Atendimento Básico",
                    "caracteristica": "PROPRIO",
                }
            ],
            "equipes": [
                {
                    "ine": "0001234567",
                    "cnes_unidade": "2147092",
                    "nome_equipe": "ESF BELA VISTA",
                    "tipo_equipe": "70 - eSF",
                    "area": "001",
                    "profissionais": [
                        {"cns": cns_enf_maria, "nome": "MARIA JOSE OLIVEIRA", "funcao": "ENFERMEIRO", "chs": 40}
                    ],
                }
            ],
        }

        res1 = executar_upsert_cnes(db, payload, origem="arquivo_xml", codigo_ibge="312810")
        assert res1["unidades_criadas"] == 0
        assert res1["unidades_atualizadas"] == 2
        assert res1["profissionais_criados"] == 0
        assert res1["profissionais_atualizados"] == 2
        assert res1["servicos_sincronizados"] == 1
        assert res1["equipes_ine_sincronizadas"] == 1

        # Verifica enriquecimento e preservação dos IDs e vínculos
        assert len(db.exec(select(UnidadeSaude)).all()) == 2
        assert len(db.exec(select(Medico)).all()) == 2
        u2_db = db.get(UnidadeSaude, u2_id)
        assert u2_db is not None
        assert u2_db.cnes == "2147092"
        assert u2_db.endereco == "Rua das Flores"

        m1_db = db.get(Medico, m1_id)
        m2_db = db.get(Medico, m2_id)
        assert m1_db is not None and m1_db.cns == cns_dr_joao
        assert m1_db.chs_total == 40
        assert m2_db is not None and m2_db.cns == cns_enf_maria
        assert str(u1_id) in (m1_db.unidades_ids or "")
        assert str(u2_id) in (m2_db.unidades_ids or "")
        assert db.exec(select(User).where(User.username == "joao.medico")).first().medico_id == m1_id

        # Segunda execução com os mesmos dados deve ser 100% idempotente
        res2 = executar_upsert_cnes(db, payload, origem="arquivo_xml", codigo_ibge="312810")
        assert res2["unidades_criadas"] == 0
        assert res2["unidades_atualizadas"] == 0
        assert res2["profissionais_criados"] == 0
        assert res2["profissionais_atualizados"] == 0
        assert res2["servicos_sincronizados"] == 1
        assert res2["equipes_ine_sincronizadas"] == 1

        assert len(db.exec(select(UnidadeSaude)).all()) == 2
        assert len(db.exec(select(Medico)).all()) == 2
        assert len(db.exec(select(UnidadeMedico)).all()) == 2
        assert len(db.exec(select(UnidadeServicoEspecializado)).all()) == 1
        assert len(db.exec(select(EquipeSaude)).all()) == 1
        assert len(db.exec(select(EquipeProfissional)).all()) == 1


def test_preservacao_cns_cpf_locais_quando_api_demas_mascarada(monkeypatch):
    engine = _criar_db_memoria()
    cns_local = _gerar_cns_valido("10020030040")
    cns_rt_local = _gerar_cns_valido("20030040050")
    cpf_local = "11144477735"

    with Session(engine) as db:
        _seed_usuarios_e_settings(db)
        uni = UnidadeSaude(
            nome="Policlínica Municipal",
            cnes="2146479",
            tipo_estabelecimento="04",
            codigo_ibge="312810",
            responsavel_tecnico_cns=cns_rt_local,
            ativo=True,
        )
        med = Medico(
            nome="Dr. Carlos Eduardo",
            cpf=cpf_local,
            cns=cns_local,
            crm="CRM/MG 998877",
            conselho_tipo="CRM",
            conselho_uf="MG",
            cbo_codigo="225120",
            chs_total=20,
            ativo=True,
        )
        db.add(uni)
        db.add(med)
        db.commit()

        def fake_http_get(url: str, params: dict, timeout: float):
            if "estabelecimentos" in url:
                return {
                    "estabelecimentos": [
                        {
                            "codigo_cnes": "2146479",
                            "nome_fantasia": "Policlínica Municipal",
                            # Omissão de codigo_tipo_unidade não deve sobrescrever '04'
                            "codigo_municipio": "312810",
                            "responsavel_tecnico_cns": "***",
                            "numero_telefone_estabelecimento": "(35) 3856-2222",
                        }
                    ]
                }
            if "profissionais" in url:
                return {
                    "profissionais": [
                        {
                            "codigo_cnes": "2146479",
                            "nome_profissional": "DR CARLOS EDUARDO",
                            "cns_profissional": "100*********040",
                            "cpf_profissional": "111.***.***-35",
                            "sigla_conselho": "CRM",
                            "uf_conselho": "MG",
                            "numero_registro_conselho": "998877",
                            "codigo_cbo": "225120",
                            "descricao_cbo": "Médico Cardiologista",
                            "carga_horaria_ambulatorial": 20,
                        }
                    ]
                }
            return {"servicos_especializados": []}

        monkeypatch.setattr(cnes_parser_connector, "_http_get_json", fake_http_get)

        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user_senha_ok] = lambda: db.get(User, 1)
        try:
            client = TestClient(app)
            resp = client.post("/api/settings/cnes/sincronizar")
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["origem"] == "api_demas"
            assert body["unidades_criadas"] == 0
            assert body["profissionais_criados"] == 0

            db.expire_all()
            uni_db = db.exec(select(UnidadeSaude).where(UnidadeSaude.cnes == "2146479")).first()
            med_db = db.exec(select(Medico).where(Medico.nome == "Dr. Carlos Eduardo")).first()
            assert uni_db is not None
            assert uni_db.responsavel_tecnico_cns == cns_rt_local
            assert uni_db.tipo_estabelecimento == "04"
            assert uni_db.telefone == "(35) 3856-2222"

            assert med_db is not None
            assert med_db.cns == cns_local
            assert med_db.cpf == cpf_local
        finally:
            app.dependency_overrides.clear()


def test_importacao_zip_xml_dry_run_e_bck_firebird_422():
    engine = _criar_db_memoria()
    cns_xml = _gerar_cns_valido("10020030040")
    cns_zip = _gerar_cns_valido("20030040050")

    with Session(engine) as db:
        _seed_usuarios_e_settings(db, codigo_ibge="312810")
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user_senha_ok] = lambda: db.get(User, 1)
        try:
            client = TestClient(app)

            # 1) XML SCNES em modo dry_run=true não grava no banco
            xml_bytes = f"""<?xml version="1.0" encoding="UTF-8"?>
<SCNES>
  <ESTABELECIMENTOS>
    <ESTABELECIMENTO>
      <CO_CNES>2146479</CO_CNES>
      <NO_FANTASIA>UBS XML TESTE</NO_FANTASIA>
      <TP_UNIDADE>02</TP_UNIDADE>
      <CO_MUNICIPIO_GESTOR>312810</CO_MUNICIPIO_GESTOR>
      <PROFISSIONAIS>
        <PROFISSIONAL>
          <CO_CNS_PROF>{cns_xml}</CO_CNS_PROF>
          <NO_PROFISSIONAL>Dra. Beatriz XML</NO_PROFISSIONAL>
          <CO_CBO>225125</CO_CBO>
        </PROFISSIONAL>
      </PROFISSIONAIS>
    </ESTABELECIMENTO>
  </ESTABELECIMENTOS>
</SCNES>""".encode("utf-8")

            res_dry = client.post(
                "/api/settings/cnes/importar?dry_run=true",
                files={"file": ("scnes_guape.xml", xml_bytes, "application/xml")},
            )
            assert res_dry.status_code == 200, res_dry.text
            assert res_dry.json()["dry_run"] is True
            assert res_dry.json()["unidades_criadas"] == 1
            assert res_dry.json()["profissionais_criados"] == 1
            assert len(db.exec(select(UnidadeSaude)).all()) == 0

            # 2) Importação real do mesmo XML grava 1 unidade e 1 profissional
            res_xml = client.post(
                "/api/settings/cnes/importar",
                files={"file": ("scnes_guape.xml", xml_bytes, "application/xml")},
            )
            assert res_xml.status_code == 200, res_xml.text
            assert res_xml.json()["dry_run"] is False
            assert res_xml.json()["unidades_criadas"] == 1
            assert res_xml.json()["profissionais_criados"] == 1
            assert len(db.exec(select(UnidadeSaude)).all()) == 1

            # 3) ZIP oficial DATASUS filtrando apenas IBGE 312810 (ignorando outro município 310620)
            zip_buf = io.BytesIO()
            with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(
                    "tbEstabelecimento202611.csv",
                    (
                        "CO_UNIDADE;CO_CNES;NO_FANTASIA;TP_UNIDADE;CO_MUNICIPIO_GESTOR\n"
                        "3128102147092;2147092;UBS ZIP GUAPE;02;312810\n"
                        "3106209999999;9999999;UBS OUTRO MUNICIPIO;02;310620\n"
                    ),
                )
                zf.writestr(
                    "tbDadosProfissionalSus202611.csv",
                    (
                        "CO_PROFISSIONAL_SUS;CO_CNS;NO_PROFISSIONAL\n"
                        f"P1;{cns_zip};Dr. Lucas ZIP\n"
                        "P2;100200300400001;Profissional Outro Municipio\n"
                    ),
                )
                zf.writestr(
                    "tbCargaHorariaSus202611.csv",
                    (
                        "CO_UNIDADE;CO_PROFISSIONAL_SUS;CO_CBO;QT_CARGA_HORARIA_AMBULATORIAL\n"
                        "3128102147092;P1;225142;40\n"
                        "3106209999999;P2;225142;40\n"
                    ),
                )
                zf.writestr(
                    "rlEstabServClass202611.csv",
                    (
                        "CO_UNIDADE;CO_SERVICO;CO_CLASSIFICACAO\n"
                        "3128102147092;112;001\n"
                        "3106209999999;112;001\n"
                    ),
                )
                zf.writestr(
                    "tbEquipe202611.csv",
                    (
                        "CO_UNIDADE;CO_INE;NO_REFERENCIA;TP_EQUIPE\n"
                        "3128102147092;0009876543;ESF ZIP GUAPE;70\n"
                    ),
                )

            res_zip = client.post(
                "/api/settings/cnes/importar",
                files={"file": ("BASE_DE_DADOS_CNES_202611.zip", zip_buf.getvalue(), "application/zip")},
            )
            assert res_zip.status_code == 200, res_zip.text
            zip_json = res_zip.json()
            assert zip_json["origem"] == "arquivo_zip"
            assert zip_json["unidades_criadas"] == 1
            assert zip_json["profissionais_criados"] == 1
            assert zip_json["servicos_sincronizados"] == 1
            assert zip_json["equipes_ine_sincronizadas"] == 1
            assert db.exec(select(UnidadeSaude).where(UnidadeSaude.cnes == "9999999")).first() is None
            assert db.exec(select(Medico).where(Medico.nome == "Profissional Outro Municipio")).first() is None

            # 4) .bck que na verdade é um GZIP contendo XML válido deve processar normalmente
            bck_gz = gzip.compress(xml_bytes)
            res_bck_gz = client.post(
                "/api/settings/cnes/importar",
                files={"file": ("export_scnes.bck", bck_gz, "application/octet-stream")},
            )
            assert res_bck_gz.status_code == 200, res_bck_gz.text
            assert res_bck_gz.json()["origem"] == "arquivo_bck"
            assert res_bck_gz.json()["unidades_criadas"] == 0

            # 5) .bck binário Firebird (gbak) retorna HTTP 422 claro em pt-BR (sem HTTP 500)
            firebird_bytes = b"gbak\x00\x01\x02\x03FIREBIRD_BACKUP_BINARY_DATA"
            res_bck_fb = client.post(
                "/api/settings/cnes/importar",
                files={"file": ("scnes_backup.bck", firebird_bytes, "application/octet-stream")},
            )
            assert res_bck_fb.status_code == 422, res_bck_fb.text
            detail = res_bck_fb.json()["detail"]
            assert "Firebird" in detail
            assert "XML" in detail
        finally:
            app.dependency_overrides.clear()


def test_rbac_apenas_administradores_sincronizam_e_importam_cnes(monkeypatch):
    engine = _criar_db_memoria()
    with Session(engine) as db:
        admin, operador, leitor_cfg = _seed_usuarios_e_settings(db)
        xml_bytes = b"<SCNES><ESTABELECIMENTOS><ESTABELECIMENTO><CO_CNES>2146479</CO_CNES><NO_FANTASIA>UBS TESTE</NO_FANTASIA></ESTABELECIMENTO></ESTABELECIMENTOS></SCNES>"

        monkeypatch.setattr(
            cnes_parser_connector,
            "_http_get_json",
            lambda url, params, timeout: {"estabelecimentos": []} if "estabelecimentos" in url else [],
        )

        app.dependency_overrides[get_db] = lambda: db
        try:
            client = TestClient(app)

            # 1) Operador comum (sem cfg_geral) recebe 403 em todas as rotas CNES
            app.dependency_overrides[get_current_user_senha_ok] = lambda: operador
            assert client.get("/api/settings/cnes/status").status_code == 403
            assert client.post("/api/settings/cnes/sincronizar").status_code == 403
            assert (
                client.post(
                    "/api/settings/cnes/importar",
                    files={"file": ("scnes.xml", xml_bytes, "application/xml")},
                ).status_code
                == 403
            )

            # 2) Usuário com cfg_geral apenas leitura pode consultar status, mas não sincronizar/importar
            app.dependency_overrides[get_current_user_senha_ok] = lambda: leitor_cfg
            assert client.get("/api/settings/cnes/status").status_code == 200
            assert client.post("/api/settings/cnes/sincronizar").status_code == 403
            assert (
                client.post(
                    "/api/settings/cnes/importar",
                    files={"file": ("scnes.xml", xml_bytes, "application/xml")},
                ).status_code
                == 403
            )

            # 3) Administrador (superuser) executa sincronização, importação e consulta status
            app.dependency_overrides[get_current_user_senha_ok] = lambda: admin
            res_sync = client.post("/api/settings/cnes/sincronizar")
            assert res_sync.status_code == 200
            res_status = client.get("/api/settings/cnes/status")
            assert res_status.status_code == 200
            st = res_status.json()
            assert st["ultimo_status"] == "SUCESSO"
            assert st["origem"] == "api_demas"
            assert st["codigo_ibge"] == "312810"
        finally:
            app.dependency_overrides.clear()


def test_demas_servicos_especializados_paginacao_offset_e_xml_serv_espec(monkeypatch):
    """Garante captura de serviços especializados na API DEMAS (1 item/offset + co_ibge + nu_comp) e no XML."""
    engine = _criar_db_memoria()
    with Session(engine) as db:
        _seed_usuarios_e_settings(db, codigo_ibge="312810")

        servicos_demas = [
            {
                "nu_comp": 202607,
                "co_ibge": 312810,
                "co_cnes": "0435058",
                "co_servico": "145",
                "ds_servico": "145 - SERVICO DE DIAGNOSTICO DE LABORATORIO CLINICO",
                "co_classificacao": "001",
                "ds_classificacao": "001 - EXAMES BIOQUIMICOS",
                "tp_servico": "TERCEIRIZADO",
                "tp_caracteristica": "2",
            },
            {
                "nu_comp": 202607,
                "co_ibge": 312810,
                "co_cnes": "2146479",
                "co_servico": "106",
                "ds_servico": "106 - SERVICO DE ATENCAO A SAUDE BUCAL",
                "co_classificacao": "001",
                "ds_classificacao": "001 - ATENDIMENTO BASICO",
                "tp_servico": "PROPRIO",
                "tp_caracteristica": "1",
            },
            # Registro de outro município não deve entrar mesmo se retornado pela API
            {
                "nu_comp": 202607,
                "co_ibge": 420900,
                "co_cnes": "9999999",
                "co_servico": "116",
                "ds_servico": "116 - CARDIOLOGIA",
                "co_classificacao": "005",
                "ds_classificacao": "005 - HEMODINAMICA",
                "tp_servico": "PROPRIO",
            },
        ]

        def fake_http_get(url: str, params: dict, timeout: float):
            off = int(params.get("offset") or 0)
            if "/cnes/estabelecimentos" in url:
                return {
                    "estabelecimentos": [
                        {
                            "codigo_cnes": 435058,
                            "nome_fantasia": "PRO ANALISES LABORATORIO",
                            "codigo_tipo_unidade": 39,
                            "codigo_municipio": 312810,
                        },
                        {
                            "codigo_cnes": 2146479,
                            "nome_fantasia": "SANTA CASA DE GUAPE",
                            "codigo_tipo_unidade": 5,
                            "codigo_municipio": 312810,
                        },
                    ]
                }
            if "/assistencia-a-saude/cnes-estabelecimentos" in url:
                return {"cnes_estabelecimentos": []}
            if "/assistencia-a-saude/cnes-servicos-especializados" in url:
                assert str(params.get("co_ibge")) == "312810"
                # Simula API DEMAS real retornando apenas 1 registro por offset
                if off < len(servicos_demas):
                    return {"cnes_servicos_especializados": [servicos_demas[off]]}
                return {"cnes_servicos_especializados": []}
            if "/assistencia-a-saude/cnes-profissionais" in url:
                if off == 0:
                    return {
                        "cnes_profissionais": [
                            {
                                "nu_comp": 202607,
                                "co_ibge": 312810,
                                "co_cnes": "2146479",
                                "no_profissional": "DRA CLARA DEMAS",
                                "ds_cbo": "225120 - MEDICO CARDIOLOGISTA",
                                "nu_carga_horaria_ambul": 20,
                                "nu_carga_hor_hosp_sus": 10,
                                "nu_carga_horaria_total": 30,
                                "co_ine": "0000245410",
                                "tp_equipe": "70 - ESF",
                                "no_area_equipe": "PSF TESTE",
                                "co_area_equipe": "001",
                            }
                        ]
                    }
                return {"cnes_profissionais": []}
            return {}

        monkeypatch.setattr(cnes_parser_connector, "_http_get_json", fake_http_get)

        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user_senha_ok] = lambda: db.get(User, 1)
        try:
            client = TestClient(app)
            res_sync = client.post("/api/settings/cnes/sincronizar")
            assert res_sync.status_code == 200, res_sync.text
            body = res_sync.json()
            assert body["unidades_criadas"] == 2
            assert body["servicos_sincronizados"] == 2
            assert body["equipes_ine_sincronizadas"] == 1
            assert body["profissionais_criados"] == 1

            srvs = list(db.exec(select(UnidadeServicoEspecializado)).all())
            assert len(srvs) == 2
            por_cod = {s.servico_codigo: s for s in srvs}
            assert por_cod["145"].servico_descricao == "SERVICO DE DIAGNOSTICO DE LABORATORIO CLINICO"
            assert por_cod["145"].classificacao_descricao == "EXAMES BIOQUIMICOS"
            assert por_cod["145"].caracteristica == "TERCEIRIZADO"
            assert por_cod["106"].caracteristica == "PROPRIO"

            med = db.exec(select(Medico).where(Medico.nome == "DRA CLARA DEMAS")).first()
            assert med is not None
            assert med.cbo_codigo == "225120"
            assert med.cbo_descricao == "MEDICO CARDIOLOGISTA"
            assert med.chs_total == 30

            eq = db.exec(select(EquipeSaude).where(EquipeSaude.ine == "0000245410")).first()
            assert eq is not None
            assert eq.nome_equipe == "PSF TESTE"

            # Também valida importação XML usando tag <SERV_ESPEC><SERVICO>...</SERVICO></SERV_ESPEC>
            xml_serv = b"""<?xml version="1.0" encoding="UTF-8"?>
<SCNES>
  <ESTABELECIMENTO>
    <CO_CNES>2146479</CO_CNES>
    <NO_FANTASIA>SANTA CASA DE GUAPE</NO_FANTASIA>
    <SERV_ESPEC>
      <SERVICO>
        <CO_SERVICO>135</CO_SERVICO>
        <DS_SERVICO>SERVICO DE REABILITACAO</DS_SERVICO>
        <CO_CLASSIFICACAO>001</CO_CLASSIFICACAO>
        <DS_CLASSIFICACAO>FISIOTERAPIA</DS_CLASSIFICACAO>
      </SERVICO>
    </SERV_ESPEC>
  </ESTABELECIMENTO>
</SCNES>"""
            res_xml = client.post(
                "/api/settings/cnes/importar",
                files={"file": ("servicos_scnes.xml", xml_serv, "application/xml")},
            )
            assert res_xml.status_code == 200, res_xml.text
            assert res_xml.json()["servicos_sincronizados"] == 1
            assert db.exec(
                select(UnidadeServicoEspecializado).where(
                    UnidadeServicoEspecializado.servico_codigo == "135"
                )
            ).first() is not None
        finally:
            app.dependency_overrides.clear()


def _montar_bck_scnes_cn_sintetico(tabelas: dict[str, bytes]) -> bytes:
    """Empacota tabelas DATAPACKET XML no formato binário SCNES (*CN + chunks zlib)."""
    import struct
    import zlib

    msg = b"Backup sintetico SCNES Teste"
    out = bytearray()
    out += struct.pack("<I", len(msg))
    out += msg
    out += b"*CN"
    out += struct.pack("<II", 0, len(tabelas))
    for nome, xml_bytes in tabelas.items():
        nome_b = nome.encode("latin-1")
        out += struct.pack("<I", len(nome_b))
        out += nome_b
        out += b"\x00" * 8
        comp = zlib.compress(xml_bytes)
        out += struct.pack("<I", len(comp))
        out += comp
        out += struct.pack("<I", 0)
    return bytes(out)


def test_importacao_bck_scnes_nativo_cn_com_datapacket():
    """Backup .bck nativo SCNES (*CN) importa unidade, RT, CNS/CPF, serviços e equipes sem duplicar."""
    engine = _criar_db_memoria()
    with Session(engine) as db:
        admin, _, _ = _seed_usuarios_e_settings(db, codigo_ibge="312810")
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user_senha_ok] = lambda: admin
        client = TestClient(app)
        try:
            cns_rt = _gerar_cns_valido("70100280686")
            cns_prof2 = _gerar_cns_valido("70200380686")

            lfces004 = f"""<?xml version="1.0" encoding="ISO-8859-1"?>
<DATAPACKET Version="2.0"><ROWDATA>
  <ROW UNIDADE_ID="3128102172909" CNES="2172909" NOME_FANTA="CENTRO DIAG WELLINGTON A VILELA"
       TP_UNID_ID="39" CODMUNGEST="312810" CPFDIRETORCLINICO="52998224725" REGDIRETORCLINICO="4500"
       LOGRADOURO="AV BRASIL" NUMERO="100" BAIRRO="CENTRO" COD_CEP="37177000" STATUS="1" />
  <ROW UNIDADE_ID="9999990000001" CNES="9999991" NOME_FANTA="OUTRO MUNICIPIO"
       TP_UNID_ID="02" CODMUNGEST="310000" STATUS="1" />
</ROWDATA></DATAPACKET>""".encode("latin-1")

            lfces018 = f"""<?xml version="1.0" encoding="ISO-8859-1"?>
<DATAPACKET Version="2.0"><ROWDATA>
  <ROW PROF_ID="P01" NOME_PROF="LAYSA AMARAL CASTRO" CPF_PROF="52998224725" COD_CNS="{cns_rt}" STATUS="1" />
  <ROW PROF_ID="P02" NOME_PROF="TACIANE ALVES SILVA" CPF_PROF="11144477735" COD_CNS="{cns_prof2}" STATUS="1" />
</ROWDATA></DATAPACKET>""".encode("latin-1")

            lfces021 = b"""<?xml version="1.0" encoding="ISO-8859-1"?>
<DATAPACKET Version="2.0"><ROWDATA>
  <ROW UNIDADE_ID="3128102172909" PROF_ID="P01" COD_CBO="221205" CG_HORAAMB="40" CGHORAHOSP="0" CGHORAOUTR="0" CONSELHOID="15" N_REGISTRO="4500" SG_UF_CRM="MG" STATUS="1" />
  <ROW UNIDADE_ID="3128102172909" PROF_ID="P02" COD_CBO="223605" CG_HORAAMB="30" CGHORAHOSP="0" CGHORAOUTR="0" CONSELHOID="70" N_REGISTRO="98765" SG_UF_CRM="MG" STATUS="1" />
</ROWDATA></DATAPACKET>"""

            lfces032 = b"""<?xml version="1.0" encoding="ISO-8859-1"?>
<DATAPACKET Version="2.0"><ROWDATA>
  <ROW UNIDADE_ID="3128102172909" CODSERVICO="126" COD_CLASS="004" COD_CARACT="1" STATUS="1" />
  <ROW UNIDADE_ID="3128102172909" CODSERVICO="145" COD_CLASS="001" COD_CARACT="2" CNPJCPF="7644892" STATUS="1" />
</ROWDATA></DATAPACKET>"""

            lfces037 = b"""<?xml version="1.0" encoding="ISO-8859-1"?>
<DATAPACKET Version="2.0"><ROWDATA>
  <ROW UNIDADE_ID="3128102172909" COD_MUN="312810" COD_AREA="0001" SEQ_EQUIPE="77" CO_EQUIPE="0002588781" TP_EQUIPE="70" NM_REFERENCIA="PSF NASCENTE DAS AGUAS" />
</ROWDATA></DATAPACKET>"""

            lfces038 = b"""<?xml version="1.0" encoding="ISO-8859-1"?>
<DATAPACKET Version="2.0"><ROWDATA>
  <ROW SEQ_EQUIPE="77" PROF_ID="P02" COD_CBO="223605" />
</ROWDATA></DATAPACKET>"""

            bck_bytes = _montar_bck_scnes_cn_sintetico(
                {
                    "lfces004.xml": lfces004,
                    "lfces018.xml": lfces018,
                    "lfces021.xml": lfces021,
                    "lfces032.xml": lfces032,
                    "lfces037.xml": lfces037,
                    "lfces038.xml": lfces038,
                }
            )

            res1 = client.post(
                "/api/settings/cnes/importar",
                files={"file": ("CNES312810.bck", bck_bytes, "application/octet-stream")},
            )
            assert res1.status_code == 200, res1.text
            d1 = res1.json()
            assert d1["origem"] == "arquivo_bck"
            assert d1["unidades_criadas"] == 1
            assert d1["profissionais_criados"] == 2
            assert d1["servicos_sincronizados"] == 2
            assert d1["equipes_ine_sincronizadas"] == 1

            unidade = db.exec(
                select(UnidadeSaude).where(UnidadeSaude.cnes == "2172909")
            ).first()
            assert unidade is not None
            assert unidade.responsavel_tecnico_nome == "LAYSA AMARAL CASTRO"
            assert unidade.responsavel_tecnico_cns == cns_rt
            assert unidade.responsavel_tecnico_conselho == "CRBM/MG 4500"

            prof1 = db.exec(select(Medico).where(Medico.cns == cns_rt)).first()
            assert prof1 is not None
            assert prof1.cpf == "52998224725"

            serv_terc = db.exec(
                select(UnidadeServicoEspecializado).where(
                    UnidadeServicoEspecializado.unidade_saude_id == unidade.id,
                    UnidadeServicoEspecializado.servico_codigo == "145",
                    UnidadeServicoEspecializado.classificacao_codigo == "001",
                )
            ).first()
            assert serv_terc is not None
            assert serv_terc.caracteristica == "TERCEIRIZADO"
            assert serv_terc.cnes_terceiro == "7644892"

            eq = db.exec(select(EquipeSaude).where(EquipeSaude.ine == "0002588781")).first()
            assert eq is not None
            assert eq.nome_equipe == "PSF NASCENTE DAS AGUAS"
            assert len(db.exec(select(EquipeProfissional).where(EquipeProfissional.equipe_id == eq.id)).all()) == 1

            # Segunda execução do mesmo .bck é idempotente
            res2 = client.post(
                "/api/settings/cnes/importar",
                files={"file": ("CNES312810.bck", bck_bytes, "application/octet-stream")},
            )
            assert res2.status_code == 200, res2.text
            d2 = res2.json()
            assert d2["unidades_criadas"] == 0
            assert d2["unidades_atualizadas"] == 0
            assert d2["profissionais_criados"] == 0
            assert d2["profissionais_atualizados"] == 0
        finally:
            app.dependency_overrides.clear()
