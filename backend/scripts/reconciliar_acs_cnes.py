"""Reconcilia o ACS dos pacientes com o vínculo profissional x equipe do CNES.

Uso (idempotente):
    python backend/scripts/reconciliar_acs_cnes.py

O script apenas atualiza ``tfd_pacientes.acs_nome`` quando o ACS atual não
pertence à unidade/equipe do paciente no CNES. Não altera nenhum outro campo.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlmodel import Session

from app.db.session import engine, init_db
from app.services.acs_cnes_service import reconciliar_acs_pacientes_cnes


def main() -> None:
    init_db()
    with Session(engine) as db:
        alterados = reconciliar_acs_pacientes_cnes(db)
        db.commit()
    print(f"ACS reconciliados pelo CNES: {alterados} paciente(s).")


if __name__ == "__main__":
    main()
