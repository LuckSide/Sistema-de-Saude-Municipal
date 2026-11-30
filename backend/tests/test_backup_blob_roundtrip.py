"""Garante que artefatos binários do banco sobrevivem ao backup/restauração."""

from datetime import datetime

from sqlmodel import Session, SQLModel, create_engine, select

from app.models.lab_fase6 import LabLoteArtefato, LabLoteLiberacao, Laboratorio
from app.services.backup_service import gerar_dump_dados, restaurar_dump_dados


def _engine():
    return create_engine("sqlite:///:memory:")


def test_artefato_binario_roundtrip_preserva_bytes():
    origem = _engine()
    SQLModel.metadata.create_all(origem)
    conteudo = b"\x00\x01PDF\xffconteudo-binario\x00"

    with Session(origem) as db:
        lab = Laboratorio(nome="Lab Binário", ativo=True)
        db.add(lab)
        db.commit()
        db.refresh(lab)
        lote = LabLoteLiberacao(
            codigo_lote="LOTE-BIN-001",
            competencia=datetime.now().strftime("%Y-%m"),
            laboratorio_id=lab.id,
            laboratorio_nome=lab.nome,
        )
        db.add(lote)
        db.commit()
        db.refresh(lote)
        db.add(
            LabLoteArtefato(
                lote_id=lote.id,
                tipo="comprovantes_zip",
                nome_arquivo="comprovantes.zip",
                mime_type="application/zip",
                tamanho_bytes=len(conteudo),
                sha256="abc",
                conteudo=conteudo,
            )
        )
        db.commit()
        dump = gerar_dump_dados(db)

    # O dump usa base64 (texto) para não corromper bytes no JSON.
    linha = dump["tabelas"]["lab_lote_artefatos"][0]
    assert isinstance(linha["conteudo"], str)

    destino = _engine()
    SQLModel.metadata.create_all(destino)
    with Session(destino) as db:
        restaurar_dump_dados(db, dump, autor_id=0)
        restaurado = db.exec(select(LabLoteArtefato)).one()
        assert bytes(restaurado.conteudo) == conteudo
