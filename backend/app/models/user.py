from datetime import datetime

from sqlalchemy import Column, DateTime, Text, UniqueConstraint
from sqlmodel import Field, SQLModel


class User(SQLModel, table=True):
    __tablename__ = "usuarios"

    id: int | None = Field(default=None, primary_key=True)
    username: str = Field(index=True, unique=True, max_length=50)
    password_hash: str = Field(max_length=255)
    nome: str = Field(default="", max_length=120)
    area: str = Field(default="painel", max_length=20)  # painel | ferramentas
    telas: str = Field(default="", sa_column=Column(Text, nullable=False, default=""))  # csv: dashboard,tfd,aps
    acoes: str = Field(default="{}", sa_column=Column(Text, nullable=False, default="{}"))  # json {tela:[ver,criar,editar,excluir]}; ausente = tudo
    medico_id: int | None = Field(default=None, index=True)  # vínculo conta <-> cadastro de médico (perfil Médico)
    unidade_saude_id: int | None = Field(default=None, index=True)  # vínculo conta <-> unidade de saúde / PSF
    restringir_psf_unidade_medico: bool = Field(default=False)  # trava lançamentos somente para unidade_saude_id (Unidade/PSF)
    restringir_medicos_especificos: bool = Field(default=False)  # trava lançamentos somente para os médicos de UsuarioMedico
    restringir_cbos: bool = Field(default=False)  # trava lançamentos para médicos com CBO fora de UsuarioCboBloqueado
    restringir_tipos_marcacao_direta: bool = Field(default=False)  # trava marcação direta somente para os tipos de UsuarioTipoMarcacaoDireta
    restringir_tipos_fila_tfd: bool = Field(default=False)  # trava filas TFD/procedimentos somente para os tipos de UsuarioTipoFila
    restringir_tipos_fila_lab: bool = Field(default=False)  # trava filas de exames de sangue/lab somente para os tipos de UsuarioTipoFila
    laboratorio_id: int | None = Field(default=None, index=True)  # vínculo conta <-> laboratório conveniado
    paciente_id: int | None = Field(default=None, index=True)  # vínculo conta <-> cadastro de pessoa/paciente do município
    permite_retroativo: bool = Field(default=True)  # trava de lançamentos retroativos (data < hoje)
    gerenciar_lancamentos_terceiros: bool = Field(default=False)  # permite editar/excluir lançamentos de outros usuários/unidades
    is_superuser: bool = Field(default=False)
    is_active: bool = Field(default=True)
    must_change_password: bool = Field(default=True)
    token_version: int = Field(default=1)
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False)),
    )


class UsuarioMedico(SQLModel, table=True):
    """Vínculo N:N entre contas de usuário e médicos autorizados para lançamento."""

    __tablename__ = "usuarios_medicos"
    __table_args__ = (
        UniqueConstraint("usuario_id", "medico_id", name="uq_usuario_medico"),
    )

    id: int | None = Field(default=None, primary_key=True)
    usuario_id: int = Field(foreign_key="usuarios.id", index=True)
    medico_id: int = Field(foreign_key="medicos.id", index=True)


class UsuarioCboBloqueado(SQLModel, table=True):
    """Vínculo N:N entre contas de usuário e CBOs bloqueados para lançamento."""

    __tablename__ = "usuarios_cbos_bloqueados"
    __table_args__ = (
        UniqueConstraint("usuario_id", "cbo_codigo", name="uq_usuario_cbo_bloqueado"),
    )

    id: int | None = Field(default=None, primary_key=True)
    usuario_id: int = Field(foreign_key="usuarios.id", index=True)
    cbo_codigo: str = Field(max_length=10, index=True)


class UsuarioUnidade(SQLModel, table=True):
    """Vínculo N:N entre contas de usuário e unidades/PSFs autorizados para lançamento."""

    __tablename__ = "usuarios_unidades"
    __table_args__ = (
        UniqueConstraint("usuario_id", "unidade_saude_id", name="uq_usuario_unidade"),
    )

    id: int | None = Field(default=None, primary_key=True)
    usuario_id: int = Field(foreign_key="usuarios.id", index=True)
    unidade_saude_id: int = Field(foreign_key="unidades_saude.id", index=True)


class UsuarioTipoMarcacaoDireta(SQLModel, table=True):
    """Vínculo N:N entre contas de usuário e tipos de marcação direta autorizados."""

    __tablename__ = "usuarios_tipos_marcacao_direta"
    __table_args__ = (
        UniqueConstraint(
            "usuario_id",
            "tipo_marcacao_id",
            name="uq_usuario_tipo_marcacao_direta",
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    usuario_id: int = Field(foreign_key="usuarios.id", index=True)
    tipo_marcacao_id: int = Field(
        foreign_key="lab_tipos_marcacao_direta.id", index=True
    )


class UsuarioTipoFila(SQLModel, table=True):
    """Vínculo N:N entre contas de usuário e tipos de fila (TFD e Lab) autorizados."""

    __tablename__ = "usuarios_tipos_fila"
    __table_args__ = (
        UniqueConstraint(
            "usuario_id",
            "tipo_fila_id",
            name="uq_usuario_tipo_fila",
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    usuario_id: int = Field(foreign_key="usuarios.id", index=True)
    tipo_fila_id: int = Field(foreign_key="tfd_tipos_fila.id", index=True)


class PerfilUsuarioTemplate(SQLModel, table=True):
    """Perfil/tag customizável de permissões e travas operacionais (sem dados pessoais)."""

    __tablename__ = "perfis_usuario_template"

    id: int | None = Field(default=None, primary_key=True)
    nome: str = Field(index=True, unique=True, max_length=80)
    descricao: str = Field(default="", max_length=255)
    cor: str = Field(default="teal", max_length=32)
    ativo: bool = Field(default=True)
    padrao_sistema: bool = Field(default=False)
    permissoes_json: str = Field(
        default="{}",
        sa_column=Column(Text, nullable=False, default="{}"),
    )
    criado_por_id: int | None = Field(
        default=None, foreign_key="usuarios.id", index=True
    )
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False)),
    )
    updated_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False)),
    )
