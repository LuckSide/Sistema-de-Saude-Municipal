from datetime import date

from pydantic import BaseModel, Field, field_validator


_COMPLEXIDADE_MAP = {
    "NA": "NA",
    "AB": "AB",
    "MC": "MC",
    "AC": "AC",
    "NAO SE APLICA": "NA",
    "NÃO SE APLICA": "NA",
    "ATENCAO BASICA": "AB",
    "ATENÇÃO BÁSICA": "AB",
    "MEDIA COMPLEXIDADE": "MC",
    "MÉDIA COMPLEXIDADE": "MC",
    "ALTA COMPLEXIDADE": "AC",
}


def normalizar_complexidade_sigtap(valor: str | None, default: str = "") -> str:
    raw = (valor or "").strip()
    if not raw:
        return default
    return _COMPLEXIDADE_MAP.get(raw.upper(), raw.upper())


# ---------- SIGTAP ----------
class SigtapBase(BaseModel):
    codigo: str = Field(default="", max_length=20)
    descricao: str = Field(default="", max_length=1000)
    complexidade: str = Field(default="")
    instrumento: str = Field(default="BPA-C")
    valor_sa: float = Field(default=0.0, ge=0)
    valor_sp: float = Field(default=0.0, ge=0)
    valor_sh: float = Field(default=0.0, ge=0)
    valor_combinado: float = Field(default=0.0, ge=0)
    tipos_fila_permitidos: str = Field(default="")
    sexo: str = Field(default="")
    sem_codigo_especifico: bool = Field(default=False)
    codigo_faturamento_sigtap: str = Field(default="", max_length=20)
    # Mapeamento para o REL/RNDS (IG REL v1.0.0): Observation.code aceita
    # apenas LOINC (BRNomeExameLOINC) ou GAL (BRNomeExameGAL).
    loinc_codigo: str = Field(default="", max_length=20)
    gal_codigo: str = Field(default="", max_length=40)


class SigtapIn(SigtapBase):
    descricao: str = Field(min_length=2, max_length=1000)
    complexidade: str = Field(default="MC", pattern="^(NA|AB|MC|AC)$")
    instrumento: str = Field(default="BPA-C", pattern="^(BPA-C|BPA-I|BPA-F|AIH|APAC|RAAS)$")

    @field_validator("complexidade", mode="before")
    @classmethod
    def _normalizar_complexidade(cls, v: object) -> str:
        return normalizar_complexidade_sigtap(None if v is None else str(v), default="MC")


class SigtapOut(SigtapBase):
    id: int
    sexo: str = ""
    idade_min: int = 0
    idade_max: int = 0
    qtd_maxima: int = 0
    pontos: int = 0
    valor_sa: float = 0
    valor_sp: float = 0
    valor_sh: float = 0
    competencia: str = ""
    grupo_codigo: str = ""
    grupo_nome: str = ""
    subgrupo_codigo: str = ""
    subgrupo_nome: str = ""
    forma_organizacao_codigo: str = ""
    forma_organizacao_nome: str = ""
    origem_manual: bool = False
    sem_codigo_especifico: bool = False
    codigo_faturamento_sigtap: str = ""
    loinc_codigo: str = ""
    gal_codigo: str = ""


class SigtapVersaoOut(BaseModel):
    id: int
    competencia: str = ""
    origem: str = ""
    arquivo: str = ""
    total_proc: int = 0
    inseridos: int = 0
    atualizados: int = 0
    cbo_total: int = 0
    cid_total: int = 0
    ignorados: int = 0
    usuario: str = ""
    criado_em: str = ""


class SigtapImportOut(BaseModel):
    simulacao: bool = True
    arquivo: str = ""
    competencia: str = ""
    processados: int = 0
    inseridos: int = 0
    atualizados: int = 0
    ignorados: int = 0
    cbo_total: int = 0
    cid_total: int = 0
    erros: list[dict] = []


# ---------- Solicitações ----------
class SolicitacaoIn(BaseModel):
    paciente_id: int
    sigtap_id: int
    data_solicitacao: date
    laboratorio: str = Field(default="", max_length=120)
    status: str = Field(
        default="Solicitado",
        pattern="^(Solicitado|Agendado|Realizado|Cancelado)$",
    )
    faturado: bool = False
    competencia: str = Field(default="", max_length=7, pattern=r"^(\d{4}-(0[1-9]|1[0-2]))?$")
    observacoes: str = Field(default="", max_length=500)


class SolicitacaoOut(SolicitacaoIn):
    id: int
    paciente_nome: str = ""
    procedimento_codigo: str = ""
    procedimento_descricao: str = ""


# ---------- Faturamento BPA ----------
class FaturarIn(BaseModel):
    ids: list[int] = Field(min_length=1)


class LoteItemOut(BaseModel):
    codigo: str
    descricao: str = ""
    instrumento: str = ""
    qtd: int


class LoteOut(BaseModel):
    competencia: str
    total: int
    itens: list[LoteItemOut] = []


class ResumoLabOut(BaseModel):
    competencia: str
    solicitados: int
    agendados: int
    realizados: int
    cancelados: int
    prontos_faturar: int
    faturados: int
