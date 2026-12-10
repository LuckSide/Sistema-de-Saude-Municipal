"""Agenda de profissionais e recepção com faturamento BPA automático.

Modelo aditivo: não altera tabelas existentes. A agenda é um molde semanal
por profissional/unidade e cada marcação gera um registro em
``agendamentos_profissionais``. Na recepção, o registro de produção BPA é
criado uma única vez (idempotente por ``producao_id``).
"""

from datetime import date, datetime

from sqlalchemy import Column, Date, DateTime
from sqlmodel import Field, SQLModel


class AgendaProfissional(SQLModel, table=True):
    __tablename__ = "agendas_profissionais"

    id: int | None = Field(default=None, primary_key=True)
    medico_id: int = Field(foreign_key="medicos.id", index=True)
    unidade_saude_id: int = Field(foreign_key="unidades_saude.id", index=True)
    # 0=segunda ... 6=domingo (datetime.weekday())
    dia_semana: int = Field(default=0, index=True)
    hora_inicio: str = Field(default="08:00", max_length=5)
    hora_fim: str = Field(default="12:00", max_length=5)
    duracao_minutos: int = Field(default=30)
    # Quantidade de vagas/horários por dia. Quando nulo, usa ``duracao_minutos``
    # para derivar os horários (comportamento legado).
    vagas_por_dia: int | None = Field(default=None)
    procedimento_id: int | None = Field(
        default=None, foreign_key="sigtap_procedimentos.id", index=True
    )
    cbo_codigo: str = Field(default="", max_length=10)
    ativo: bool = Field(default=True, index=True)
    observacoes: str = Field(default="", max_length=500)
    criado_por: str = Field(default="", max_length=120)
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False)),
    )


class AgendamentoProfissional(SQLModel, table=True):
    __tablename__ = "agendamentos_profissionais"

    id: int | None = Field(default=None, primary_key=True)
    agenda_id: int | None = Field(
        default=None, foreign_key="agendas_profissionais.id", index=True
    )
    medico_id: int = Field(foreign_key="medicos.id", index=True)
    unidade_saude_id: int = Field(foreign_key="unidades_saude.id", index=True)
    paciente_id: int = Field(foreign_key="tfd_pacientes.id", index=True)
    procedimento_id: int = Field(foreign_key="sigtap_procedimentos.id", index=True)
    procedimento_codigo: str = Field(default="", max_length=10, index=True)
    cbo_codigo: str = Field(default="", max_length=10)
    data: date = Field(sa_column=Column(Date, index=True, nullable=False))
    hora: str = Field(max_length=5, index=True)
    # agendado | recepcionado | faltou | cancelado
    status: str = Field(default="agendado", max_length=20, index=True)
    producao_id: int | None = Field(
        default=None, foreign_key="producoes_ambulatoriais.id", index=True
    )
    cid10: str = Field(default="", max_length=10)
    servico_codigo: str = Field(default="", max_length=10)
    classificacao_codigo: str = Field(default="", max_length=10)
    observacoes: str = Field(default="", max_length=500)
    criado_por: str = Field(default="", max_length=120)
    recepcionado_em: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False))
    )
    recepcionado_por: str = Field(default="", max_length=120)
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False)),
    )
