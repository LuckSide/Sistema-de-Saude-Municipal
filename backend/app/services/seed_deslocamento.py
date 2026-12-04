"""Seed/backfill dos procedimentos de deslocamento SIGTAP (paciente + acompanhante).

Cada destino possui uma quantidade de frações de 50 km. A partir da correção
de faturamento BPA, os destinos passam a apontar para os códigos oficiais da
Tabela Unificada SIGTAP:

- 0803010125 — deslocamento de paciente por transporte terrestre (50 km)
- 0803010109 — deslocamento de acompanhante por transporte terrestre (50 km)

Os códigos legados ``99999...`` permanecem cadastrados apenas como de-para
histórico (``codigo_faturamento_sigtap``), nunca como código oficial de BPA.
"""

from sqlmodel import select

# (destino, cod_pac_legado, qtd_pac, cod_acomp_legado, qtd_acomp)
DESLOCAMENTOS = [
    ("ALFENAS", "9999900100", 6, "9999900101", 6),
    ("PASSOS", "9999900102", 6, "9999900103", 6),
    ("POÇOS DE CALDAS", "9999900104", 10, "9999900105", 10),
    ("SÃO SEBASTIÃO DO PARAÍSO", "9999900106", 8, "9999900107", 8),
    ("BELO HORIZONTE", "9999900108", 12, "9999900109", 12),
    ("BAURU", "9999900110", 20, "9999900111", 20),
    ("SÃO PAULO", "9999900112", 18, "9999900113", 18),
    ("RIBEIRÃO PRETO", "9999900114", 13, "9999900115", 13),
    ("PIUMHI", "9999900116", 2, "9999900117", 2),
    ("VARGINHA", "9999900118", 6, "9999900119", 6),
    ("CAMPINAS", "9999900120", 17, "9999900121", 17),
    ("PIMENTA", "9999900122", 1, "9999900123", 1),
    ("TRÊS PONTAS", "9999900124", 2, "9999900126", 2),
    ("SOROCABA", "9999900127", 9, "9999900128", 9),
    ("ILICÍNEA", "9999900129", 1, "9999900130", 1),
    ("CAMPO BELO", "9999900131", 2, "9999900132", 2),
    ("NEPOMUCENO", "9999900133", 2, "9999900134", 2),
    ("CÁSSIA", "9999900135", 3, "9999900136", 3),
    ("CARMO DO RIO CLARO", "9999900137", 1, "9999900138", 1),
    ("POÇO FUNDO", "9999900139", 4, "9999900140", 4),
    ("MUZAMBINHO", "9999900141", 4, "9999900142", 4),
    ("CONCEIÇÃO DA APARECIDA", "9999900143", 2, "9999900144", 2),
    ("UBERLÂNDIA", "9999900145", 8, "9999900146", 8),
    ("SERRANA", "9999900152", 6, "9999900153", 6),
    ("LAVRAS", "9999900224", 4, "9999900225", 4),
    ("DIVINÓPOLIS", "9999900241", 7, "9999900242", 7),
    ("AREADO", "9999900243", 5, "9999900244", 5),
    ("CABO VERDE", "9999900023", 8, "9999900024", 8),
    ("DORESÓPOLIS", "9999900025", 4, "9999900026", 4),
    ("PARAGUAÇU", "9999900027", 7, "9999900028", 7),
    ("BARRETOS", "9999900029", 15, "9999900030", 15),
]

COD_PACIENTE_OFICIAL = "0803010125"
COD_ACOMPANHANTE_OFICIAL = "0803010109"
VALOR_UNITARIO_OFICIAL = 4.95

PROCEDIMENTOS_OFICIAIS = (
    (
        COD_PACIENTE_OFICIAL,
        "UNIDADE DE REMUNERACAO PARA DESLOCAMENTO DE PACIENTE POR TRANSPORTE TERRESTRE (50 KM)",
    ),
    (
        COD_ACOMPANHANTE_OFICIAL,
        "UNIDADE DE REMUNERACAO PARA DESLOCAMENTO DE ACOMPANHANTE POR TRANSPORTE TERRESTRE (50 KM)",
    ),
)


def garantir_procedimentos_oficiais(db) -> int:
    """Garante os dois códigos oficiais de deslocamento na tabela SIGTAP.

    Idempotente. Retorna quantos registros foram criados (0 se já existiam).
    """
    from app.models.lab_exames import SigtapProcedimento

    criados = 0
    for cod_oficial, desc in PROCEDIMENTOS_OFICIAIS:
        sp = db.exec(
            select(SigtapProcedimento).where(SigtapProcedimento.codigo == cod_oficial)
        ).first()
        if sp:
            # Não sobrescreve descrição oficial importada do DATASUS se já houver;
            # apenas garante o instrumento BPA-I e o valor unitário mínimo.
            sp.instrumento = "BPA-I"
            if not sp.valor_sa:
                sp.valor_sa = VALOR_UNITARIO_OFICIAL
            db.add(sp)
        else:
            db.add(
                SigtapProcedimento(
                    codigo=cod_oficial,
                    descricao=desc,
                    complexidade="MC",
                    instrumento="BPA-I",
                    valor_sa=VALOR_UNITARIO_OFICIAL,
                    qtd_maxima=99,
                )
            )
            criados += 1
    return criados


def _precisa_corrigir(codigo: str | None) -> bool:
    """Código vazio/legado que não pode ir ao BPA."""
    valor = (codigo or "").strip()
    return not valor or valor.startswith("99999")


def backfill_destinos_bpa(db) -> int:
    """Atualiza destinos existentes para faturamento BPA, de forma idempotente.

    Regras de segurança:
    - não apaga nem recria destinos;
    - não reativa destinos desativados manualmente;
    - preserva quantidades já configuradas (usa 1 apenas quando ausente/zero);
    - só substitui códigos vazios ou legados ``99999...`` por códigos oficiais.
    """
    from app.models.tfd import Destino

    alterados = 0
    for destino in db.exec(select(Destino)).all():
        mudou = False

        if _precisa_corrigir(destino.procedimento_sigtap):
            destino.procedimento_sigtap = COD_PACIENTE_OFICIAL
            mudou = True
        if _precisa_corrigir(destino.codigo_desloc_pac):
            destino.codigo_desloc_pac = COD_PACIENTE_OFICIAL
            mudou = True
        if _precisa_corrigir(destino.codigo_desloc_acomp):
            destino.codigo_desloc_acomp = COD_ACOMPANHANTE_OFICIAL
            mudou = True

        if not destino.qtd_desloc_pac or destino.qtd_desloc_pac <= 0:
            destino.qtd_desloc_pac = 1
            mudou = True
        if not destino.qtd_desloc_acomp or destino.qtd_desloc_acomp <= 0:
            destino.qtd_desloc_acomp = destino.qtd_desloc_pac or 1
            mudou = True

        if mudou:
            db.add(destino)
            alterados += 1
    return alterados


def backfill_faturamento_deslocamento(db) -> int:
    """Corrige lançamentos antigos de viagem que ficaram com código local e valor zero.

    A importação original gravou ``Faturamento`` com o código 99... e valor 0.
    Este backfill é idempotente e só mexe em linhas vinculadas a viagem cujo
    código é local/ausente (ou já é um dos dois códigos oficiais de
    deslocamento). Valores oficiais ajustados manualmente são preservados.
    """
    from app.models.tfd import Destino, Faturamento, Viagem, ViagemPaciente
    from app.services.tfd_deslocamento import (
        COD_DESLOC_ACOMPANHANTE,
        COD_DESLOC_PACIENTE,
        VALOR_UNITARIO_DESLOCAMENTO,
        descricao_deslocamento,
        viagem_paciente_eh_acompanhante,
    )

    def _chave_nome(valor: str | None) -> str:
        import unicodedata

        texto = unicodedata.normalize("NFKD", (valor or "").strip().upper())
        texto = "".join(c for c in texto if not unicodedata.combining(c))
        return " ".join(texto.split())

    destinos = {
        _chave_nome(d.nome_destino): d
        for d in db.exec(select(Destino)).all()
    }

    alterados = 0
    lancamentos = db.exec(
        select(Faturamento).where(Faturamento.viagem_id.is_not(None))
    ).all()
    for fat in lancamentos:
        viagem = db.get(Viagem, fat.viagem_id) if fat.viagem_id else None
        if viagem is None or (viagem.status or "").lower() not in ("concluida", "realizada"):
            continue

        vp = db.exec(
            select(ViagemPaciente).where(
                ViagemPaciente.viagem_id == viagem.id,
                ViagemPaciente.paciente_id == fat.paciente_id,
            )
        ).first()
        if vp is None:
            continue

        eh_acomp = viagem_paciente_eh_acompanhante(vp)
        cod_oficial = COD_DESLOC_ACOMPANHANTE if eh_acomp else COD_DESLOC_PACIENTE
        cod_atual = (fat.codigo_sigtap or "").strip()

        # Só corrige código legado/ausente ou os próprios códigos de deslocamento.
        if cod_atual and not cod_atual.startswith("99") and cod_atual not in (
            COD_DESLOC_PACIENTE,
            COD_DESLOC_ACOMPANHANTE,
        ):
            continue

        destino = destinos.get(_chave_nome(viagem.destino))
        qtd = 0
        if destino is not None:
            qtd = (
                destino.qtd_desloc_acomp if eh_acomp else destino.qtd_desloc_pac
            ) or 0
        if qtd <= 0:
            qtd = 1

        valor = VALOR_UNITARIO_DESLOCAMENTO
        if (
            cod_atual == cod_oficial
            and int(fat.quantidade or 0) == int(qtd)
            and float(fat.valor or 0) == valor
        ):
            continue

        # Evita colisão com a constraint única (viagem, paciente, código).
        existente = db.exec(
            select(Faturamento).where(
                Faturamento.viagem_id == viagem.id,
                Faturamento.paciente_id == fat.paciente_id,
                Faturamento.codigo_sigtap == cod_oficial,
                Faturamento.id != fat.id,
            )
        ).first()
        if existente is not None:
            continue

        fat.codigo_sigtap = cod_oficial
        fat.quantidade = qtd
        fat.valor = valor
        fat.procedimento = descricao_deslocamento(viagem.destino, eh_acomp)
        db.add(fat)
        alterados += 1

    return alterados


def seed_deslocamento(db) -> dict:
    """Upsert idempotente executado no boot (sob advisory lock do init_db).

    - Garante os procedimentos oficiais 0803010125/0803010109;
    - mantém os 62 códigos legados apenas como de-para histórico;
    - cria/atualiza os 31 destinos conhecidos com os códigos oficiais;
    - faz backfill dos demais destinos já existentes em produção;
    - corrige lançamentos antigos de viagem (código 99... e valor zero).
    """
    from app.models.lab_exames import SigtapProcedimento
    from app.models.tfd import Destino

    criados_oficiais = garantir_procedimentos_oficiais(db)

    # Índice tolerante a caixa/acentos/espaços para reconhecer destinos já
    # existentes em produção mesmo que tenham sido digitados de outra forma.
    def _chave_nome(valor: str | None) -> str:
        import unicodedata

        texto = unicodedata.normalize("NFKD", (valor or "").strip().upper())
        texto = "".join(c for c in texto if not unicodedata.combining(c))
        return " ".join(texto.split())

    destinos_por_chave = {
        _chave_nome(d.nome_destino): d
        for d in db.exec(select(Destino)).all()
    }

    proc_novos = proc_ok = dest_ok = 0
    # Códigos legados: permanecem no cadastro para rastreabilidade, mas com
    # de-para explícito para o código oficial que deve ir ao BPA/SIA.
    for destino, cod_p, qtd_p, cod_a, qtd_a in DESLOCAMENTOS:
        for cod, papel, qtd, cod_fat_oficial in (
            (cod_p, "PACIENTE", qtd_p, COD_PACIENTE_OFICIAL),
            (cod_a, "ACOMPANHANTE", qtd_a, COD_ACOMPANHANTE_OFICIAL),
        ):
            obj = db.exec(
                select(SigtapProcedimento).where(SigtapProcedimento.codigo == cod)
            ).first()
            dados = {
                "descricao": f"DESLOCAMENTO {papel} - {destino} ({qtd} X 50KM)",
                "complexidade": "MC",
                "instrumento": "BPA-I",
                "qtd_maxima": qtd,
                "valor_sa": VALOR_UNITARIO_OFICIAL,
                "codigo_faturamento_sigtap": cod_fat_oficial,
                "sem_codigo_especifico": True,
                "competencia": "",
            }
            if obj:
                for k, v in dados.items():
                    setattr(obj, k, v)
                db.add(obj)
            else:
                db.add(SigtapProcedimento(codigo=cod, **dados))
                proc_novos += 1
            proc_ok += 1

        d = destinos_por_chave.get(_chave_nome(destino))
        if d is None:
            d = db.exec(
                select(Destino).where(Destino.nome_destino == destino)
            ).first()
        vinc = {
            "procedimento_sigtap": COD_PACIENTE_OFICIAL,
            "codigo_desloc_pac": COD_PACIENTE_OFICIAL,
            "qtd_desloc_pac": qtd_p,
            "codigo_desloc_acomp": COD_ACOMPANHANTE_OFICIAL,
            "qtd_desloc_acomp": qtd_a,
        }
        if d:
            # Não mexemos em d.ativo: desativação manual deve ser respeitada.
            for k, v in vinc.items():
                setattr(d, k, v)
            db.add(d)
        else:
            novo_destino = Destino(nome_destino=destino, ativo=True, **vinc)
            db.add(novo_destino)
            destinos_por_chave[_chave_nome(destino)] = novo_destino
        dest_ok += 1

    destinos_backfill = backfill_destinos_bpa(db)
    faturamentos_backfill = backfill_faturamento_deslocamento(db)

    db.commit()
    return {
        "procedimentos": proc_ok,
        "procedimentos_novos": proc_novos,
        "procedimentos_oficiais_criados": criados_oficiais,
        "destinos": dest_ok,
        "destinos_backfill": destinos_backfill,
        "faturamentos_backfill": faturamentos_backfill,
    }
