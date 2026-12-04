"""Padrão único de identificadores ``SL-XXXXXX``.

Cobre:
1. o gerador de número de pedido não usa mais o formato com ano/mês;
2. a migração da fila TFD preserva o agrupamento de exames irmãos;
3. o código antigo fica em ``codigo_legado`` para leitura de comprovantes;
4. a migração é idempotente e não toca códigos já curtos.
"""

import re
from datetime import date

import pytest
from sqlmodel import Session, SQLModel, create_engine, select
from sqlalchemy.pool import StaticPool

from app.db.session import _migrar_codigos_tfd_para_curto
from app.models.tfd import ExameFila, Paciente
from app.services.geradores import gerar_numero_pedido_aleatorio

PADRAO_CURTO = re.compile(r"^SL-([0-9]{6}|[A-Z][0-9A-Z]{5})$")


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _migrar(session: Session) -> dict[str, int]:
    stats = _migrar_codigos_tfd_para_curto(session.connection(), force=True)
    session.commit()
    session.expire_all()
    return stats


def test_gerador_de_pedido_usa_padrao_curto():
    pedidos = [gerar_numero_pedido_aleatorio(None) for _ in range(20)]
    assert all(PADRAO_CURTO.match(p) for p in pedidos), pedidos
    assert all("-" not in p[3:] for p in pedidos)
    assert len(set(pedidos)) >= 18


def test_migracao_preserva_agrupamento_e_guarda_codigo_antigo(session: Session):
    pac = Paciente(nome="Paciente Padrão SL", ativo=True)
    session.add(pac)
    session.commit()
    session.refresh(pac)

    antigo_a = "SL-2611-165256"
    antigo_b = "SL-2611-777888"

    # Dois exames do MESMO pedido antigo (exames irmãos).
    for i in range(2):
        session.add(
            ExameFila(
                paciente_id=pac.id,
                exame=f"EXAME A {i}",
                numero_pedido=antigo_a,
                codigo_curto=antigo_a,
                data_pedido=date.today(),
            )
        )
    session.add(
        ExameFila(
            paciente_id=pac.id,
            exame="EXAME B",
            numero_pedido=antigo_b,
            codigo_curto=antigo_b,
            data_pedido=date.today(),
        )
    )
    # Já está no padrão: não pode ser alterado.
    session.add(
        ExameFila(
            paciente_id=pac.id,
            exame="EXAME JÁ CURTO",
            numero_pedido="SL-123456",
            codigo_curto="SL-123456",
            data_pedido=date.today(),
        )
    )
    session.commit()

    stats = _migrar(session)
    assert stats["codigos_migrados"] == 2
    assert stats["linhas_atualizadas"] == 3

    irmaos_a = session.exec(
        select(ExameFila).where(ExameFila.exame.like("EXAME A %"))
    ).all()
    assert len({e.numero_pedido for e in irmaos_a}) == 1
    novo_a = irmaos_a[0].numero_pedido
    assert PADRAO_CURTO.match(novo_a)
    assert all(e.numero_pedido == novo_a and e.codigo_curto == novo_a for e in irmaos_a)
    assert all(e.codigo_legado == antigo_a for e in irmaos_a)

    exame_b = session.exec(
        select(ExameFila).where(ExameFila.exame == "EXAME B")
    ).one()
    assert PADRAO_CURTO.match(exame_b.numero_pedido)
    assert exame_b.numero_pedido != novo_a
    assert exame_b.codigo_legado == antigo_b

    ja_curto = session.exec(
        select(ExameFila).where(ExameFila.exame == "EXAME JÁ CURTO")
    ).one()
    assert ja_curto.numero_pedido == "SL-123456"
    assert ja_curto.codigo_curto == "SL-123456"
    assert (ja_curto.codigo_legado or "") == ""

    # Idempotência: nada mais para migrar.
    stats2 = _migrar(session)
    assert stats2["codigos_migrados"] == 0
    assert stats2["linhas_atualizadas"] == 0


def test_usa_numerico_enquanto_houver_espaco():
    from app.services.geradores import _gerar_codigo_curto

    cod = _gerar_codigo_curto("SL-", lambda _c: True)
    assert re.match(r"^SL-[0-9]{6}$", cod), cod
    assert len(cod) == 9


def test_fallback_alfabetico_quando_numeros_esgotados():
    from app.services.geradores import _gerar_codigo_curto

    def disponivel(cod: str) -> bool:
        # Simula o espaço de 6 dígitos totalmente esgotado.
        if cod.split("-", 1)[1].isdigit():
            return False
        return True

    cod = _gerar_codigo_curto("SL-", disponivel)
    # Mantém 6 caracteres, mas agora com letras (ex.: SL-A7K2Q9).
    assert re.match(r"^SL-[A-Z][0-9A-Z]{5}$", cod), cod
    assert len(cod) == 9
