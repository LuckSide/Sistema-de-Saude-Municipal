"""Testes das viagens de carro, faturamento BPA de deslocamento, histórico de unidades e importação de procedimentos Vivver CSV."""

import io
from datetime import date
import pytest
from fastapi import UploadFile
from sqlmodel import Session, SQLModel, create_engine, select

from app.models.lab_exames import SigtapProcedimento
from app.models.tfd import (
    Destino,
    Faturamento,
    Paciente,
    ProcedimentoCatalogo,
    Viagem,
    ViagemFila,
    ViagemPaciente,
)
from app.models.user import User
from app.services.bpa_export_service import (
    obter_quantidade_deslocamento,
    obter_quantidades_deslocamento_pac_acomp,
)
from app.services.seed_deslocamento import (
    backfill_faturamento_deslocamento,
    seed_deslocamento,
)
from app.api.v1.tfd import (
    criar_destino,
    faturar_deslocamento,
    importar_procedimentos_vivver_csv,
    listar_historico_unidades,
)
from app.schemas.tfd import DestinoIn


@pytest.fixture
def db():
    test_engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(test_engine)
    with Session(test_engine) as session:
        yield session


def test_seed_deslocamento_e_codigos_oficiais_sigtap(db: Session):
    """Garante que seed_deslocamento configura os códigos oficiais do SUS (0803010125 e 0803010109) como BPA-I faturáveis."""
    res = seed_deslocamento(db)
    assert res["destinos"] >= 31

    # Checa códigos oficiais no SIGTAP
    p_user = db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == "0803010125")).first()
    p_acomp = db.exec(select(SigtapProcedimento).where(SigtapProcedimento.codigo == "0803010109")).first()
    assert p_user is not None
    assert p_user.instrumento == "BPA-I"
    assert p_user.valor_sa == 4.95
    assert p_acomp is not None
    assert p_acomp.instrumento == "BPA-I"
    assert p_acomp.valor_sa == 4.95

    # Checa destino Belo Horizonte e Passos
    d_bh = db.exec(select(Destino).where(Destino.nome_destino == "BELO HORIZONTE")).first()
    assert d_bh is not None
    assert d_bh.codigo_desloc_pac == "0803010125"
    assert d_bh.codigo_desloc_acomp == "0803010109"
    assert d_bh.procedimento_sigtap == "0803010125"
    assert d_bh.qtd_desloc_pac == 12

    d_passos = db.exec(select(Destino).where(Destino.nome_destino == "PASSOS")).first()
    assert d_passos is not None
    assert d_passos.qtd_desloc_pac == 6


def test_obter_quantidade_deslocamento_dinamico_do_banco(db: Session):
    """Garante que novos destinos cadastrados no banco têm suas frações de 50km respeitadas no BPA."""
    # Cria um novo destino no banco
    novo_dest = Destino(
        nome_destino="NOVA RESENDE",
        hospital_referencia="Hospital Municipal",
        procedimento_sigtap="0803010125",
        codigo_desloc_pac="0803010125",
        qtd_desloc_pac=4,
        codigo_desloc_acomp="0803010109",
        qtd_desloc_acomp=4,
        ativo=True,
    )
    db.add(novo_dest)
    db.commit()

    # Consulta com o banco
    q_pac, q_acomp = obter_quantidades_deslocamento_pac_acomp("NOVA RESENDE", db=db)
    assert q_pac == 4
    assert q_acomp == 4

    # Consulta sem banco (fallback estático para Passos)
    q_passos_pac, q_passos_acomp = obter_quantidades_deslocamento_pac_acomp("PASSOS")
    assert q_passos_pac == 6
    assert q_passos_acomp == 6


def test_faturar_deslocamento_gera_faturamento_oficial_sigtap(db: Session):
    """Garante que faturar_deslocamento gera faturamento 0803010125 para o paciente e 0803010109 para acompanhante."""
    seed_deslocamento(db)

    # Cria paciente e acompanhante
    pac = Paciente(nome="Maria da Silva", cpf="12345678901", cns="700000000000001")
    db.add(pac)
    db.commit()
    db.refresh(pac)

    # Cria viagem para Passos (6x 50km)
    v = Viagem(
        destino="PASSOS",
        data_viagem=date(2026, 11, 20),
        status="realizada",
    )
    db.add(v)
    db.commit()
    db.refresh(v)

    # Adiciona passageiro com acompanhante
    vp = ViagemPaciente(
        viagem_id=v.id,
        paciente_id=pac.id,
        acompanhante="José da Silva",
        unidade="Santa Casa de Passos",
    )
    db.add(vp)
    db.commit()

    ator = User(id=1, username="admin")
    res = faturar_deslocamento(vid=v.id, db=db, ator=ator)
    assert res["criados"] == 2
    assert res["ignorados"] == 0

    # Verifica os lançamentos de faturamento criados
    faturamentos = db.exec(select(Faturamento).where(Faturamento.viagem_id == v.id)).all()
    assert len(faturamentos) == 2

    fat_pac = next(f for f in faturamentos if f.codigo_sigtap == "0803010125")
    assert fat_pac.quantidade == 6
    assert float(fat_pac.valor) == 4.95
    assert "USUÁRIO" in fat_pac.observacoes
    assert fat_pac.procedimento

    fat_acomp = next(f for f in faturamentos if f.codigo_sigtap == "0803010109")
    assert fat_acomp.quantidade == 6
    assert float(fat_acomp.valor) == 4.95
    assert "ACOMPANHANTE" in fat_acomp.observacoes
    assert fat_acomp.procedimento


def test_listar_historico_unidades(db: Session):
    """Garante que listar_historico_unidades coleta, normaliza e prioriza as unidades."""
    db.add(ViagemFila(paciente_id=1, destino="PASSOS", unidade="Hospital Regional de Passos"))
    db.add(ViagemFila(paciente_id=2, destino="PASSOS", unidade="Hospital Regional de Passos"))
    db.add(ViagemFila(paciente_id=3, destino="ALFENAS", unidade="Alzira Velano"))
    # Mesma unidade com caixa/espaços diferentes: não pode duplicar na sugestão
    db.add(ViagemFila(paciente_id=4, destino="PASSOS", unidade="  hospital   regional de passos  "))
    db.add(Destino(nome_destino="BELO HORIZONTE", hospital_referencia="Hospital das Clínicas"))
    db.commit()

    ator = User(id=1, username="operador")
    # Busca geral
    historico = listar_historico_unidades(destino=None, db=db, user=ator)
    assert "Alzira Velano" in historico
    assert "Hospital das Clínicas" in historico
    assert any(h.lower() == "hospital regional de passos" for h in historico)
    assert sum(1 for h in historico if h.lower() == "hospital regional de passos") == 1

    # Busca filtrando por PASSOS (Hospital Regional de Passos deve vir na frente)
    hist_passos = listar_historico_unidades(destino="PASSOS", db=db, user=ator)
    assert hist_passos[0].lower() == "hospital regional de passos"


@pytest.mark.anyio
async def test_importar_procedimentos_vivver_csv_simulacao_e_execucao(db: Session):
    """Garante que a importação de CSV do Vivver ignora inativos, respeita a prioridade SIGTAP, não liga ao BPA e respeita substituir_existentes."""
    # Pré-cadastra um procedimento existente
    proc_existente = ProcedimentoCatalogo(
        codigo="0205020186",
        nome="ULTRASSONOGRAFIA DE ABDOMEN TOTAL",
        tipo_fila="EXAMES",
        ativo=True,
    )
    db.add(proc_existente)
    db.commit()

    csv_conteudo = (
        "id_vivver,codigo_procedimento,nome_procedimento,status_ativo,forma_organizacao_descricao,cbos_codigos\n"
        "1001,0205020186,ULTRASSONOGRAFIA DE ABDOMEN TOTAL,Sim,EXAMES DE IMAGEM,225320\n"
        "1002,0201010011,BIOPSIA DE PELE E PARTES MOLES,Sim,PEQUENAS CIRURGIAS,225215\n"
        "1003,0101010001,EDUCACAO EM SAUDE INATIVA,Não,ACOES EDUCATIVAS,223505\n"
        "1004,9999990005,PROCEDIMENTO MUNICIPAL NOVO,Sim,CONSULTAS,225125\n"
    ).encode("utf-8")

    # 1. Simulação sem substituir
    upload_sim = UploadFile(filename="vivver.csv", file=io.BytesIO(csv_conteudo))
    ator = User(id=1, username="admin")

    res_sim = await importar_procedimentos_vivver_csv(
        file=upload_sim,
        simular=True,
        substituir_existentes=False,
        db=db,
        ator=ator,
    )
    assert res_sim["sucesso"] is True
    assert res_sim["simulacao"] is True
    assert res_sim["total_linhas"] == 4
    assert res_sim["ativos"] == 3
    assert res_sim["inativos_ignorados"] == 1  # Linha 1003 inativa ignorada!
    assert res_sim["existentes"] == 1  # 0205020186 já existia
    assert res_sim["novos"] == 2  # 0201010011 e 9999990005
    assert res_sim["inseridos"] == 0  # Em simulação, não grava nada

    # 2. Execução Real sem substituir existentes
    upload_real = UploadFile(filename="vivver.csv", file=io.BytesIO(csv_conteudo))
    res_real = await importar_procedimentos_vivver_csv(
        file=upload_real,
        simular=False,
        substituir_existentes=False,
        db=db,
        ator=ator,
    )
    assert res_real["inseridos"] == 2
    assert res_real["atualizados"] == 0
    assert res_real["inativos_ignorados"] == 1

    # Verifica os registros gravados no banco
    p_novo = db.exec(select(ProcedimentoCatalogo).where(ProcedimentoCatalogo.codigo == "0201010011")).first()
    assert p_novo is not None
    assert p_novo.nome == "BIOPSIA DE PELE E PARTES MOLES"
    assert p_novo.codigo_faturamento_sigtap == ""  # Não ligado ao BPA conforme regra!
    assert p_novo.codigo_especialidade == "225215"  # CBO médico atribuído

    p_inativo = db.exec(select(ProcedimentoCatalogo).where(ProcedimentoCatalogo.codigo == "0101010001")).first()
    assert p_inativo is None  # Não foi importado!

    # 3. Execução Real com substituir_existentes=True
    upload_subst = UploadFile(filename="vivver.csv", file=io.BytesIO(csv_conteudo))
    res_subst = await importar_procedimentos_vivver_csv(
        file=upload_subst,
        simular=False,
        substituir_existentes=True,
        db=db,
        ator=ator,
    )
    # Os 3 procedimentos ativos do arquivo já estão no catálogo após a etapa 2.
    assert res_subst["atualizados"] == 3
    p_atualizado = db.exec(select(ProcedimentoCatalogo).where(ProcedimentoCatalogo.codigo == "0205020186")).first()
    assert p_atualizado is not None
    assert p_atualizado.tipo_fila == "EXAMES DE IMAGEM"


def test_backfill_destinos_existentes_preserva_inativo_e_corrige_bpa(db: Session):
    """Backfill idempotente: corrige destinos antigos sem recadastro e não reativa inativos."""
    db.add(
        Destino(
            nome_destino="CIDADE NOVA",
            hospital_referencia="Hospital da Cidade Nova",
            procedimento_sigtap="",
            codigo_desloc_pac="",
            qtd_desloc_pac=0,
            codigo_desloc_acomp="",
            qtd_desloc_acomp=0,
            ativo=True,
        )
    )
    db.add(
        Destino(
            nome_destino="DESTINO INATIVO",
            procedimento_sigtap="9999900999",
            codigo_desloc_pac="9999900999",
            qtd_desloc_pac=3,
            codigo_desloc_acomp="9999900998",
            qtd_desloc_acomp=3,
            ativo=False,
        )
    )
    db.commit()

    seed_deslocamento(db)

    nova = db.exec(select(Destino).where(Destino.nome_destino == "CIDADE NOVA")).first()
    assert nova is not None
    assert nova.procedimento_sigtap == "0803010125"
    assert nova.codigo_desloc_pac == "0803010125"
    assert nova.codigo_desloc_acomp == "0803010109"
    assert nova.qtd_desloc_pac == 1
    assert nova.qtd_desloc_acomp == 1

    inativa = db.exec(select(Destino).where(Destino.nome_destino == "DESTINO INATIVO")).first()
    assert inativa is not None
    assert inativa.ativo is False  # nunca reativa cadastro desativado manualmente
    assert inativa.codigo_desloc_pac == "0803010125"
    assert inativa.qtd_desloc_pac == 3  # quantidade existente preservada

    # Segunda execução é idempotente
    seed_deslocamento(db)
    assert db.exec(select(Destino).where(Destino.nome_destino == "CIDADE NOVA")).first().codigo_desloc_pac == "0803010125"


@pytest.mark.anyio
async def test_importar_csv_sem_status_e_protecao_sigtap(db: Session):
    """CSV oficial do Vivver (sem status) importa ativos e nunca sobrescreve código SIGTAP."""
    db.add(
        SigtapProcedimento(
            codigo="0301010072",
            descricao="CONSULTA MEDICA EM ATENCAO ESPECIALIZADA",
            instrumento="BPA-C",
        )
    )
    db.add(
        SigtapProcedimento(
            codigo="0301010064",
            descricao="CONSULTA MEDICA EM ATENCAO PRIMARIA",
            instrumento="BPA-C",
        )
    )
    db.add(
        ProcedimentoCatalogo(
            codigo="0301010072",
            nome="NOME OFICIAL MANTIDO",
            tipo_fila="CONSULTAS",
            ativo=True,
        )
    )
    db.commit()

    # Cabeçalho real da exportação Vivver: não existe coluna status_ativo.
    # O código 0301010064 é oficial e ainda não tem linha no catálogo: deve
    # entrar com a descrição do SIGTAP, não com o nome legado do arquivo.
    csv_oficial = (
        "servico_tipo_id,servico_tipo_nome,codprocedimento,nomprocedimento,valambulatorial\n"
        "22,AVALIAÇÃO CIRURGIA,0301010072,CONSULTA MEDICA EM ATENÇÃO ESPECIALIZADA,10.0\n"
        "22,AVALIAÇÃO CIRURGIA,0301010064,NOME LEGADO VIVVER INCORRETO,0.0\n"
        "22,AVALIAÇÃO CIRURGIA,9999990007,PROCEDIMENTO MUNICIPAL NOVO,0.0\n"
    ).encode("utf-8")

    ator = User(id=1, username="admin")
    res = await importar_procedimentos_vivver_csv(
        file=UploadFile(filename="procedimentos.csv", file=io.BytesIO(csv_oficial)),
        simular=False,
        substituir_existentes=True,
        db=db,
        ator=ator,
    )

    assert res["ativos"] == 3
    assert res["inativos_ignorados"] == 0
    assert res["protegidos_sigtap"] == 1
    assert res["inseridos"] == 2

    oficial = db.exec(
        select(ProcedimentoCatalogo).where(ProcedimentoCatalogo.codigo == "0301010072")
    ).first()
    assert oficial.nome == "NOME OFICIAL MANTIDO"  # não foi sobrescrito

    oficial_novo = db.exec(
        select(ProcedimentoCatalogo).where(ProcedimentoCatalogo.codigo == "0301010064")
    ).first()
    assert oficial_novo is not None
    assert oficial_novo.nome == "CONSULTA MEDICA EM ATENCAO PRIMARIA"
    assert "LEGADO" not in oficial_novo.nome

    novo = db.exec(
        select(ProcedimentoCatalogo).where(ProcedimentoCatalogo.codigo == "9999990007")
    ).first()
    assert novo is not None
    assert novo.codigo_faturamento_sigtap == ""  # desacoplado do BPA


def test_criar_destino_novo_ja_sai_vinculado_ao_bpa(db: Session):
    """Novo destino sem códigos informados recebe os códigos oficiais e quantidades mínimas."""
    destino = criar_destino(
        data=DestinoIn(nome_destino="NOVO HOSPITAL", hospital_referencia="Hospital Novo"),
        db=db,
        _=None,
    )
    assert destino.procedimento_sigtap == "0803010125"
    assert destino.codigo_desloc_pac == "0803010125"
    assert destino.codigo_desloc_acomp == "0803010109"
    assert destino.qtd_desloc_pac == 1
    assert destino.qtd_desloc_acomp == 1

def test_faturar_deslocamento_reconhece_acompanhante_em_linha_propria(db: Session):
    """Acompanhante importado como linha separada usa 0803010109, não 0803010125."""
    seed_deslocamento(db)

    paciente = Paciente(nome="Paciente TFD", cpf="12345678901", cns="700000000000001")
    acompanhante = Paciente(nome="Acompanhante TFD", cpf="98765432100", cns="700000000000002")
    db.add_all([paciente, acompanhante])
    db.commit()

    viagem = Viagem(
        destino="PASSOS",
        data_viagem=date(2026, 11, 20),
        status="concluida",
    )
    db.add(viagem)
    db.commit()

    db.add_all([
        ViagemPaciente(
            viagem_id=viagem.id,
            paciente_id=paciente.id,
            presente=True,
            tratamento="Consulta",
        ),
        ViagemPaciente(
            viagem_id=viagem.id,
            paciente_id=acompanhante.id,
            presente=True,
            tratamento="Acompanhante",
        ),
    ])
    db.commit()

    ator = User(id=1, username="admin")
    res = faturar_deslocamento(vid=viagem.id, db=db, ator=ator)
    assert res["criados"] == 2

    faturas = db.exec(select(Faturamento).where(Faturamento.viagem_id == viagem.id)).all()
    por_codigo = {f.codigo_sigtap: f for f in faturas}
    assert set(por_codigo) == {"0803010125", "0803010109"}
    assert float(por_codigo["0803010125"].valor) == 4.95
    assert float(por_codigo["0803010109"].valor) == 4.95
    assert por_codigo["0803010125"].quantidade == 6
    assert por_codigo["0803010109"].quantidade == 6


def test_backfill_faturamento_deslocamento_corrige_legado(db: Session):
    """Lançamento antigo com 99... e valor zero vira código oficial e R$ 4,95."""
    seed_deslocamento(db)

    paciente = Paciente(nome="Paciente Legado", cpf="12345678901", cns="700000000000001")
    db.add(paciente)
    db.commit()

    viagem = Viagem(
        destino="PASSOS",
        data_viagem=date(2026, 11, 20),
        status="concluida",
    )
    db.add(viagem)
    db.commit()
    db.add(ViagemPaciente(
        viagem_id=viagem.id,
        paciente_id=paciente.id,
        presente=True,
        tratamento="Consulta",
    ))
    db.add(Faturamento(
        viagem_id=viagem.id,
        paciente_id=paciente.id,
        procedimento="DESLOCAMENTO LEGADO",
        codigo_sigtap="9999900102",
        competencia="2026-11",
        quantidade=6,
        valor=0.0,
        tipo="BPA",
        status="pendente",
    ))
    db.commit()

    alterados = backfill_faturamento_deslocamento(db)
    db.commit()
    assert alterados == 1

    fat = db.exec(select(Faturamento).where(Faturamento.viagem_id == viagem.id)).first()
    assert fat.codigo_sigtap == "0803010125"
    assert float(fat.valor) == 4.95
    assert fat.quantidade == 6

    # Idempotente.
    assert backfill_faturamento_deslocamento(db) == 0
