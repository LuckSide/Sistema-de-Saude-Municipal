from datetime import date, datetime
from sqlalchemy import Column, Date, DateTime, Text, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.models.user import User  # noqa: F401


class ProducaoAmbulatorial(SQLModel, table=True):
    __tablename__ = "producoes_ambulatoriais"

    id: int | None = Field(default=None, primary_key=True)
    unidade_saude_id: int = Field(foreign_key="unidades_saude.id", index=True)
    medico_id: int = Field(foreign_key="medicos.id", index=True)  # profissional executante
    equipe_id: int | None = Field(default=None, foreign_key="equipes_saude.id", index=True)  # INE opcional
    procedimento_id: int = Field(foreign_key="sigtap_procedimentos.id", index=True)
    procedimento_codigo: str = Field(max_length=10, index=True)  # 10 dígitos do SIGTAP
    procedimento_nome: str = Field(max_length=250)
    cbo_codigo: str = Field(max_length=10, index=True)  # CBO do profissional na hora do ato
    competencia: str = Field(max_length=6, index=True)  # formato AAAAMM
    data_atendimento: date = Field(sa_column=Column(Date, index=True, nullable=False))
    instrumento_registro: str = Field(default="BPA-C", max_length=10, index=True)  # 'BPA-C' | 'BPA-I'
    quantidade: int = Field(default=1)
    valor_unitario: float = Field(default=0.0)
    valor_total: float = Field(default=0.0)

    # Campos para BPA-I (Individualizado):
    paciente_id: int | None = Field(default=None, foreign_key="tfd_pacientes.id", index=True)
    paciente_nome: str = Field(default="", max_length=150)
    paciente_cpf: str = Field(default="", max_length=11)
    paciente_cns: str = Field(default="", max_length=15)
    paciente_sexo: str = Field(default="", max_length=1)  # M | F
    paciente_data_nascimento: date | None = Field(default=None, sa_column=Column(Date, nullable=True))
    paciente_municipio_ibge: str = Field(default="312810", max_length=10)
    paciente_raca_cor: str = Field(default="99", max_length=2)
    paciente_etnia: str = Field(default="", max_length=4)
    paciente_nacionalidade: str = Field(default="010", max_length=3)
    carater_atendimento: str = Field(default="01", max_length=2)
    paciente_cep: str = Field(default="", max_length=8)
    paciente_logradouro: str = Field(default="", max_length=100)
    paciente_numero: str = Field(default="", max_length=10)
    paciente_complemento: str = Field(default="", max_length=30)
    paciente_bairro: str = Field(default="", max_length=60)
    paciente_telefone: str = Field(default="", max_length=15)
    paciente_situacao_rua: str = Field(default="N", max_length=1)
    paciente_sem_cpf: str = Field(default="N", max_length=1)
    idade_paciente_informada: int | None = Field(default=None)
    cid10: str = Field(default="", max_length=10)
    numero_autorizacao: str = Field(default="", max_length=20)
    servico_codigo: str = Field(default="", max_length=10)
    classificacao_codigo: str = Field(default="", max_length=10)

    origem: str = Field(default="DIGITACAO_PROFISSIONAL", max_length=50)
    status: str = Field(default="VALIDADO", max_length=20)
    usuario_id: int | None = Field(default=None, foreign_key="usuarios.id")
    criado_em: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False), nullable=False),
    )
    atualizado_em: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False), nullable=False),
    )


class BpaRemessaExportada(SQLModel, table=True):
    """Registro de cada remessa oficial .OUT já gerada para o SIA-SUS.

    Guarda o corte (data/hora da geração) e os ids das fontes incluídas, para
    que a próxima remessa não repita itens já exportados: lançamentos
    posteriores ao corte saem somente na remessa seguinte.
    """

    __tablename__ = "bpa_remessas_exportadas"

    id: int | None = Field(default=None, primary_key=True)
    competencia: str = Field(max_length=6, index=True)  # AAAAMM
    cnes_exportado: str = Field(default="", max_length=10, index=True)
    unidade_saude_id: int | None = Field(default=None, index=True)
    gerado_em: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False), index=True, nullable=False),
    )
    corte_data: date | None = Field(default=None, sa_column=Column(Date, nullable=True))
    gerado_por: str = Field(default="", max_length=120)
    total_linhas: int = Field(default=0)
    total_folhas: int = Field(default=0)
    controle_verificador: int = Field(default=0)
    arquivo_nome: str = Field(default="", max_length=120)
    sha256_conteudo: str = Field(default="", max_length=64)
    itens_json: str = Field(default="[]", sa_column=Column(Text, default="[]"))


class ProducaoGrupo(SQLModel, table=True):
    """Grupo de pacientes reutilizável para lançamentos coletivos (BPA-C).

    O grupo guarda apenas a lista de participantes. Os dados de cada
    paciente são fotografados no momento do lançamento, para que a
    produção já gravada não mude se o cadastro do paciente for alterado.
    """

    __tablename__ = "producao_grupos"

    id: int | None = Field(default=None, primary_key=True)
    nome: str = Field(max_length=120, index=True)
    descricao: str = Field(default="", max_length=250)
    ativo: bool = Field(default=True, index=True)
    usuario_id: int | None = Field(default=None, foreign_key="usuarios.id")
    criado_em: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False), nullable=False),
    )
    atualizado_em: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False), nullable=False),
    )


class ProducaoGrupoPaciente(SQLModel, table=True):
    """Participante de um grupo de produção coletiva."""

    __tablename__ = "producao_grupo_pacientes"
    __table_args__ = (
        UniqueConstraint("grupo_id", "paciente_id", name="uq_producao_grupo_paciente"),
    )

    id: int | None = Field(default=None, primary_key=True)
    grupo_id: int = Field(foreign_key="producao_grupos.id", index=True)
    paciente_id: int = Field(foreign_key="tfd_pacientes.id", index=True)
    criado_em: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False), nullable=False),
    )
