from datetime import datetime
from typing import Any
from pydantic import BaseModel, Field


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    must_change_password: bool = False
    versao: str = "1.0.0"
    tem_atualizacao: bool = False
    update_enabled: bool = True


class LoginIn(BaseModel):
    username: str
    password: str


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(default="", max_length=100)
    gerar_temporaria: bool = True
    nome: str = Field(default="", max_length=120)
    area: str = Field(default="painel", pattern="^(painel|ferramentas)$")
    telas: list[str] = Field(default_factory=list)
    acoes: dict[str, list[str]] = Field(default_factory=dict)
    medico_id: int | None = None
    unidade_saude_id: int | None = None
    restringir_psf_unidade_medico: bool = False
    unidades_autorizadas_ids: list[int] = Field(default_factory=list)
    restringir_medicos_especificos: bool = False
    medicos_especificos_ids: list[int] = Field(default_factory=list)
    restringir_cbos: bool = False
    cbos_bloqueados: list[str] = Field(default_factory=list)
    restringir_tipos_marcacao_direta: bool = False
    tipos_marcacao_direta_ids: list[int] = Field(default_factory=list)
    restringir_tipos_fila_tfd: bool = False
    tipos_fila_tfd_ids: list[int] = Field(default_factory=list)
    restringir_tipos_fila_lab: bool = False
    tipos_fila_lab_ids: list[int] = Field(default_factory=list)
    laboratorio_id: int | None = None
    paciente_id: int | None = None
    permite_retroativo: bool = True
    gerenciar_lancamentos_terceiros: bool = False
    is_superuser: bool = False
    is_active: bool = True


class UserUpdate(BaseModel):
    username: str | None = None
    nome: str | None = None
    area: str | None = Field(default=None, pattern="^(painel|ferramentas)$")
    telas: list[str] | None = None
    acoes: dict[str, list[str]] | None = None
    medico_id: int | None = None
    unidade_saude_id: int | None = None
    restringir_psf_unidade_medico: bool | None = None
    unidades_autorizadas_ids: list[int] | None = None
    restringir_medicos_especificos: bool | None = None
    medicos_especificos_ids: list[int] | None = None
    restringir_cbos: bool | None = None
    cbos_bloqueados: list[str] | None = None
    restringir_tipos_marcacao_direta: bool | None = None
    tipos_marcacao_direta_ids: list[int] | None = None
    restringir_tipos_fila_tfd: bool | None = None
    tipos_fila_tfd_ids: list[int] | None = None
    restringir_tipos_fila_lab: bool | None = None
    tipos_fila_lab_ids: list[int] | None = None
    laboratorio_id: int | None = None
    paciente_id: int | None = None
    permite_retroativo: bool | None = None
    gerenciar_lancamentos_terceiros: bool | None = None
    is_superuser: bool | None = None
    is_active: bool | None = None


class ResetSenhaOut(BaseModel):
    ok: bool = True
    senha_temporaria: str
    detail: str = "Senha temporária gerada. Usuário deve trocar no próximo login."


class UserOut(BaseModel):
    id: int
    username: str
    nome: str
    area: str
    telas: list[str]
    acoes: dict[str, list[str]] = {}
    medico_id: int | None = None
    unidade_saude_id: int | None = None
    unidade_saude_nome: str | None = None
    unidade_saude_medico_id: int | None = None
    unidade_saude_medico_nome: str | None = None
    restringir_psf_unidade_medico: bool = False
    unidades_autorizadas_ids: list[int] = Field(default_factory=list)
    unidades_autorizadas_nomes: list[str] = Field(default_factory=list)
    restringir_medicos_especificos: bool = False
    medicos_especificos_ids: list[int] = Field(default_factory=list)
    medicos_especificos_nomes: list[str] = Field(default_factory=list)
    restringir_cbos: bool = False
    cbos_bloqueados: list[str] = Field(default_factory=list)
    restringir_tipos_marcacao_direta: bool = False
    tipos_marcacao_direta_ids: list[int] = Field(default_factory=list)
    tipos_marcacao_direta_nomes: list[str] = Field(default_factory=list)
    restringir_tipos_fila_tfd: bool = False
    tipos_fila_tfd_ids: list[int] = Field(default_factory=list)
    tipos_fila_tfd_nomes: list[str] = Field(default_factory=list)
    restringir_tipos_fila_lab: bool = False
    tipos_fila_lab_ids: list[int] = Field(default_factory=list)
    tipos_fila_lab_nomes: list[str] = Field(default_factory=list)
    tipos_fila_lancamento_bloqueados_ids: list[int] = Field(default_factory=list)
    tipos_fila_lancamento_bloqueados_nomes: list[str] = Field(default_factory=list)
    laboratorio_id: int | None = None
    laboratorio_nome: str | None = None
    paciente_id: int | None = None
    paciente_nome: str | None = None
    paciente_cpf: str | None = None
    paciente_cns: str | None = None
    paciente_telefone: str | None = None
    paciente_nascimento: str | None = None
    permite_retroativo: bool = True
    gerenciar_lancamentos_terceiros: bool = False
    is_superuser: bool
    is_active: bool
    must_change_password: bool = False


class UsuarioConfigBaseOut(BaseModel):
    """Configuração operacional e permissões extraídas de um usuário (sem dados pessoais)."""

    area: str = Field(default="painel", pattern="^(painel|ferramentas)$")
    telas: list[str] = Field(default_factory=list)
    acoes: dict[str, list[str]] = Field(default_factory=dict)
    permite_retroativo: bool = True
    gerenciar_lancamentos_terceiros: bool = False
    restringir_psf_unidade_medico: bool = False
    unidades_autorizadas_ids: list[int] = Field(default_factory=list)
    unidades_autorizadas_nomes: list[str] = Field(default_factory=list)
    restringir_medicos_especificos: bool = False
    medicos_autorizados_ids: list[int] = Field(default_factory=list)
    restringir_cbos: bool = False
    cbos_bloqueados: list[str] = Field(default_factory=list)
    restringir_tipos_marcacao_direta: bool = False
    tipos_marcacao_direta_ids: list[int] = Field(default_factory=list)
    restringir_tipos_fila_tfd: bool = False
    tipos_fila_tfd_ids: list[int] = Field(default_factory=list)
    restringir_tipos_fila_lab: bool = False
    tipos_fila_lab_ids: list[int] = Field(default_factory=list)


class PerfilTemplateCreate(BaseModel):
    nome: str = Field(min_length=2, max_length=80)
    descricao: str = Field(default="", max_length=255)
    cor: str = Field(default="teal", max_length=32)
    ativo: bool = True
    base_user_id: int | None = None
    area: str | None = Field(default=None, pattern="^(painel|ferramentas)$")
    telas: list[str] | None = None
    acoes: dict[str, list[str]] | None = None
    permite_retroativo: bool | None = None
    gerenciar_lancamentos_terceiros: bool | None = None
    restringir_psf_unidade_medico: bool | None = None
    restringir_medicos_especificos: bool | None = None
    medicos_autorizados_ids: list[int] | None = None
    restringir_cbos: bool | None = None
    cbos_bloqueados: list[str] | None = None
    restringir_tipos_marcacao_direta: bool | None = None
    tipos_marcacao_direta_ids: list[int] | None = None
    restringir_tipos_fila_tfd: bool | None = None
    tipos_fila_tfd_ids: list[int] | None = None
    restringir_tipos_fila_lab: bool | None = None
    tipos_fila_lab_ids: list[int] | None = None


class PerfilTemplateUpdate(BaseModel):
    nome: str | None = Field(default=None, min_length=2, max_length=80)
    descricao: str | None = Field(default=None, max_length=255)
    cor: str | None = Field(default=None, max_length=32)
    ativo: bool | None = None
    area: str | None = Field(default=None, pattern="^(painel|ferramentas)$")
    telas: list[str] | None = None
    acoes: dict[str, list[str]] | None = None
    permite_retroativo: bool | None = None
    gerenciar_lancamentos_terceiros: bool | None = None
    restringir_psf_unidade_medico: bool | None = None
    restringir_medicos_especificos: bool | None = None
    medicos_autorizados_ids: list[int] | None = None
    restringir_cbos: bool | None = None
    cbos_bloqueados: list[str] | None = None
    restringir_tipos_marcacao_direta: bool | None = None
    tipos_marcacao_direta_ids: list[int] | None = None
    restringir_tipos_fila_tfd: bool | None = None
    tipos_fila_tfd_ids: list[int] | None = None
    restringir_tipos_fila_lab: bool | None = None
    tipos_fila_lab_ids: list[int] | None = None


class PerfilTemplateOut(UsuarioConfigBaseOut):
    id: int
    nome: str
    descricao: str
    cor: str
    ativo: bool
    padrao_sistema: bool
    criado_por_id: int | None = None
    created_at: datetime
    updated_at: datetime


class PerfilAtivoToggleIn(BaseModel):
    ativo: bool | None = None


# ---------- Dashboard customizável ----------
class DashboardItem(BaseModel):
    model_config = {"extra": "forbid"}

    id: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    tipo: str = Field(pattern="^(atalho|widget)$")
    ref: str = Field(min_length=1, max_length=40)
    config: dict[str, Any] = Field(default_factory=dict)


class DashboardIn(BaseModel):
    model_config = {"extra": "forbid"}

    items: list[DashboardItem] = Field(default_factory=list, max_length=60)


class DashboardOut(BaseModel):
    items: list[DashboardItem] = []


class QuadroFiltrosIn(BaseModel):
    data: str = Field(default="", max_length=10)
    destino: str = Field(default="", max_length=120)
    psf: str = Field(default="", max_length=150)
    agrupamento: str = Field(default="destino", max_length=10, pattern="^(destino|data)$")


class QuadroFiltrosOut(BaseModel):
    data: str = ""
    destino: str = ""
    psf: str = ""
    agrupamento: str = "destino"


class TrocarSenhaIn(BaseModel):
    senha_atual: str = Field(min_length=1, max_length=100)
    nova_senha: str = Field(min_length=6, max_length=100)


class PrimeiraTrocaIn(BaseModel):
    senha_atual: str = Field(default="", max_length=100)
    nova_senha: str = Field(min_length=6, max_length=100)
    confirmar_senha: str = Field(min_length=6, max_length=100)
