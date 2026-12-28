"""Data "de hoje" no fuso do município.

Os contêineres de produção rodam em UTC. Para a rotina da Secretaria (e para
o encerramento automático das vagas de laboratório), o dia só vira à
meia-noite de Brasília, não às 21h do horário local. Centralizar a conversão
evita divergência entre backend e a data exibida no navegador.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

try:  # pragma: no cover - depende do tzdata da imagem
    from zoneinfo import ZoneInfo

    FUSO_MUNICIPAL = ZoneInfo("America/Sao_Paulo")
except Exception:  # pragma: no cover - fallback sem tzdata
    FUSO_MUNICIPAL = timezone(timedelta(hours=-3))


def agora_local() -> datetime:
    """Data/hora atual no fuso do município."""
    return datetime.now(FUSO_MUNICIPAL)


def agora_local_naive() -> datetime:
    """Horário local sem tzinfo, como as colunas timestamp do banco.

    Os contêineres rodam em UTC: usar ``datetime.now()``/``utcnow()`` gravava
    UTC e a tela (que interpreta o valor sem fuso como horário local) exibia
    3 horas adiantado.
    """
    return agora_local().replace(tzinfo=None)


def hoje_local() -> date:
    """Data atual no fuso do município (Brasília)."""
    return agora_local().date()
