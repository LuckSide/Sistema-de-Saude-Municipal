"""Limpeza segura de procedimentos inativos duplicados e sem referências."""

from datetime import date
from pathlib import Path
import sys

from sqlmodel import Session, SQLModel, create_engine, select

from app.models.tfd import ExameFila, Paciente, ProcedimentoCatalogo, TipoFila

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_ROOT / "scripts"))
from limpar_procedimentos_duplicados import executar_limpeza


def _session():
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def test_apaga_apenas_duplicado_inativo_sem_referencia():
    with _session() as db:
        db.add_all(
            [
                Paciente(id=1, nome="Paciente", ativo=True),
                TipoFila(id=1, nome="EXAMES CARDIOLOGICOS", ativo=True),
                ProcedimentoCatalogo(
                    id=1,
                    codigo="9999999988",
                    nome="ECOCARDIOGRAMA TRANSTORACICO",
                    tipo_fila="EXAMES CARDIOLOGICOS",
                    ativo=True,
                ),
                # Duplicado inativo, sem nome/código referenciado: pode apagar.
                ProcedimentoCatalogo(
                    id=2,
                    codigo="9999999988",
                    nome="9999999988 - ECOCARDIOGRAMA TRANSTORACICO",
                    tipo_fila="EXAMES CARDIOLOGICOS",
                    ativo=False,
                ),
                # Duplicado inativo, mas código usado na fila: manter.
                ProcedimentoCatalogo(
                    id=3,
                    codigo="1111111111",
                    nome="1111111111 - ECOCARDIOGRAMA C/ DOPPLER",
                    tipo_fila="EXAMES CARDIOLOGICOS",
                    ativo=False,
                ),
                ProcedimentoCatalogo(
                    id=4,
                    codigo="1111111111",
                    nome="ECOCARDIOGRAMA C/ DOPPLER",
                    tipo_fila="EXAMES CARDIOLOGICOS",
                    ativo=True,
                ),
                ExameFila(
                    id=1,
                    paciente_id=1,
                    exame="1111111111 - ECOCARDIOGRAMA C/ DOPPLER",
                    codigo_procedimento="1111111111",
                    tipo_fila="EXAMES CARDIOLOGICOS",
                    status="aguardando",
                    ativo=True,
                    data_pedido=date(2026, 12, 20),
                ),
                # Duplicado inativo sem ativo equivalente: manter.
                ProcedimentoCatalogo(
                    id=5,
                    codigo="2222222222",
                    nome="2222222222 - PROCEDIMENTO ÓRFÃO",
                    tipo_fila="EXAMES CARDIOLOGICOS",
                    ativo=False,
                ),
                # Duplicado inativo citado nas regras do tipo de fila: manter.
                ProcedimentoCatalogo(
                    id=6,
                    codigo="3333333333",
                    nome="3333333333 - EXAME LIBERADO",
                    tipo_fila="EXAMES CARDIOLOGICOS",
                    ativo=False,
                ),
                ProcedimentoCatalogo(
                    id=7,
                    codigo="3333333333",
                    nome="EXAME LIBERADO",
                    tipo_fila="EXAMES CARDIOLOGICOS",
                    ativo=True,
                ),
            ]
        )
        db.get(TipoFila, 1).procedimentos_vinculados = "3333333333"
        db.commit()

        simulacao = executar_limpeza(db, aplicar=False)
        assert [p.id for p in simulacao["elegiveis"]] == [2]
        assert db.get(ProcedimentoCatalogo, 2) is not None

        resultado = executar_limpeza(db, aplicar=True)
        assert resultado["ids_apagados"] == [2]
        db.expire_all()
        assert db.get(ProcedimentoCatalogo, 2) is None
        assert db.get(ProcedimentoCatalogo, 1) is not None
        assert db.get(ProcedimentoCatalogo, 3) is not None
        assert db.get(ProcedimentoCatalogo, 5) is not None
        assert db.get(ProcedimentoCatalogo, 6) is not None
        ids_restantes = {p.id for p in db.exec(select(ProcedimentoCatalogo)).all()}
        assert ids_restantes == {1, 3, 4, 5, 6, 7}
