"""Configuração e execuções da compressão interna de documentos."""

from datetime import datetime

from sqlalchemy import Column, DateTime, Text
from sqlmodel import Field, SQLModel

RITMOS_COMPRESSAO = {
    "ECONOMICO": "Econômico",
    "EQUILIBRADO": "Equilibrado",
    "RAPIDO": "Rápido",
}

STATUS_RUN_ATIVOS = ("SOLICITADO", "EM_ANDAMENTO", "PAUSADA")
STATUS_RUN_TERMINAIS = ("CONCLUIDA", "PARCIAL", "CANCELADA", "ERRO")


class DocumentCompressionSettings(SQLModel, table=True):
    """Configuração única (id=1) da rotina de compressão de documentos."""

    __tablename__ = "document_compression_settings"

    id: int | None = Field(default=None, primary_key=True)
    habilitado: bool = Field(default=True)
    hora_inicio: str = Field(default="01:00", max_length=5)
    hora_fim: str = Field(default="05:00", max_length=5)
    ritmo: str = Field(default="EQUILIBRADO", max_length=20)
    limite_minutos: int = Field(default=90)
    atualizado_em: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False), default=None)
    )
    atualizado_por_nome: str = Field(default="", max_length=120)


class DocumentCompressionRun(SQLModel, table=True):
    """Uma execução (manual ou agendada) da compressão, com progresso persistido."""

    __tablename__ = "document_compression_runs"

    id: int | None = Field(default=None, primary_key=True)
    origem: str = Field(default="MANUAL", max_length=20)
    status: str = Field(default="SOLICITADO", max_length=20, index=True)
    # 1 enquanto ativa; NULL depois de encerrada. O UNIQUE garante que só
    # exista uma execução ativa por vez, mesmo com múltiplos processos.
    ativa_marker: int | None = Field(default=1, unique=True)

    total_arquivos: int = Field(default=0)
    processados: int = Field(default=0)
    comprimidos: int = Field(default=0)
    sem_ganho: int = Field(default=0)
    ignorados: int = Field(default=0)
    erros: int = Field(default=0)
    bytes_antes: int = Field(default=0)
    bytes_depois: int = Field(default=0)
    media_ms: float = Field(default=0.0)

    arquivo_atual: str = Field(default="", max_length=255)
    janela_ref: str = Field(default="", max_length=10)
    ritmo: str = Field(default="EQUILIBRADO", max_length=20)
    limite_minutos: int = Field(default=90)

    pausa_solicitada: bool = Field(default=False)
    cancelamento_solicitado: bool = Field(default=False)
    motivo_pausa: str = Field(default="", max_length=255)
    mensagem_erro: str = Field(default="", max_length=1000)

    solicitado_por_id: int | None = Field(default=None)
    solicitado_por_nome: str = Field(default="", max_length=120)

    criado_em: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False), index=True),
    )
    iniciado_em: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False), default=None)
    )
    finalizado_em: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False), default=None)
    )
    ultima_atualizacao: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False), default=None)
    )
