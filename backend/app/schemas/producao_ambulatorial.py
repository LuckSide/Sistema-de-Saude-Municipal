from datetime import date, datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator


class ProducaoAmbulatorialBase(BaseModel):
    unidade_saude_id: int | None = Field(default=None, description="ID da Unidade de Saúde")
    medico_id: int | None = Field(default=None, description="ID do Profissional/Médico executante")
    equipe_id: int | None = Field(default=None, description="ID da Equipe de Saúde (INE opcional)")
    procedimento_id: int | None = Field(default=None, description="ID do Procedimento no SIGTAP")
    procedimento_codigo: str = Field(..., max_length=10, description="Código de 10 dígitos do SIGTAP")
    procedimento_nome: str | None = Field(default=None, max_length=250, description="Nome do Procedimento")
    cbo_codigo: str | None = Field(default=None, max_length=10, description="CBO do profissional executante")
    competencia: str | None = Field(default=None, max_length=6, description="Competência no formato AAAAMM")
    data_atendimento: date = Field(..., description="Data da realização do atendimento")
    instrumento_registro: str = Field(default="BPA-C", max_length=10, description="BPA-C ou BPA-I")
    quantidade: int = Field(default=1, ge=1, description="Quantidade realizada")
    valor_unitario: float | None = Field(default=None, ge=0.0, description="Valor unitário em R$")
    valor_total: float | None = Field(default=None, ge=0.0, description="Valor total em R$")

    # Campos específicos para BPA-I / BPA-C detalhado
    paciente_id: int | None = Field(default=None, description="ID do Paciente")
    paciente_nome: str = Field(default="", max_length=150, description="Nome do Paciente")
    paciente_cpf: str = Field(default="", max_length=14, description="CPF do Paciente (11 dígitos)")
    paciente_cns: str = Field(default="", max_length=15, description="CNS do Paciente (15 dígitos)")
    paciente_sexo: str = Field(default="", max_length=1, description="Sexo do Paciente (M/F)")
    paciente_data_nascimento: date | None = Field(default=None, description="Data de nascimento do paciente")
    paciente_municipio_ibge: str = Field(default="312810", max_length=10, description="IBGE do município do paciente")
    paciente_raca_cor: str = Field(default="99", max_length=2, description="Raça/Cor (01..05, 99)")
    paciente_etnia: str = Field(default="", max_length=4, description="Etnia indígena (se raça 05)")
    paciente_nacionalidade: str = Field(default="010", max_length=3, description="Nacionalidade (010 Brasil)")
    carater_atendimento: str = Field(default="01", max_length=2, description="Caráter atendimento (01 Eletivo, 02 Urgência)")
    paciente_cep: str = Field(default="", max_length=10, description="CEP do paciente")
    paciente_logradouro: str = Field(default="", max_length=100, description="Endereço do paciente")
    paciente_numero: str = Field(default="", max_length=10, description="Número endereço")
    paciente_complemento: str = Field(default="", max_length=30, description="Complemento")
    paciente_bairro: str = Field(default="", max_length=60, description="Bairro")
    paciente_telefone: str = Field(default="", max_length=20, description="Telefone")
    paciente_situacao_rua: str = Field(default="N", max_length=1, description="Situação de rua (S/N)")
    paciente_sem_cpf: str = Field(default="N", max_length=1, description="Paciente sem CPF (S/N)")
    idade_paciente_informada: int | None = Field(default=None, ge=0, le=130, description="Idade informada no BPA-C quando exigido")
    cid10: str = Field(default="", max_length=10, description="CID-10 diagnóstico")
    numero_autorizacao: str = Field(default="", max_length=20, description="Número de autorização se houver")
    servico_codigo: str = Field(default="", max_length=10, description="Código do Serviço no CNES")
    classificacao_codigo: str = Field(default="", max_length=10, description="Código da Classificação no CNES")

    origem: str = Field(default="DIGITACAO_PROFISSIONAL", max_length=50)
    status: str = Field(default="VALIDADO", max_length=20)


class ProducaoAmbulatorialCreate(ProducaoAmbulatorialBase):
    pass


class ProducaoLotePaciente(BaseModel):
    """Identificação de um paciente dentro de um lançamento em lote (BPA-I)."""

    paciente_id: int | None = None
    paciente_nome: str = Field(..., min_length=1, max_length=150)
    paciente_cpf: str = Field(default="", max_length=14)
    paciente_cns: str = Field(default="", max_length=15)
    paciente_sexo: str = Field(default="", max_length=1)
    paciente_data_nascimento: date | None = None
    paciente_municipio_ibge: str = Field(default="312810", max_length=10)
    paciente_raca_cor: str = Field(default="99", max_length=2)
    paciente_etnia: str = Field(default="", max_length=4)
    paciente_nacionalidade: str = Field(default="010", max_length=3)
    carater_atendimento: str = Field(default="01", max_length=2)
    paciente_cep: str = Field(default="", max_length=10)
    paciente_logradouro: str = Field(default="", max_length=100)
    paciente_numero: str = Field(default="", max_length=10)
    paciente_complemento: str = Field(default="", max_length=30)
    paciente_bairro: str = Field(default="", max_length=60)
    paciente_telefone: str = Field(default="", max_length=20)
    paciente_situacao_rua: str = Field(default="N", max_length=1)
    paciente_sem_cpf: str = Field(default="N", max_length=1)


class ProducaoAmbulatorialLoteCreate(ProducaoAmbulatorialBase):
    """Mesmo procedimento para vários pacientes, em uma única transação.

    A lista é validada e gravada de forma atômica: se um paciente falhar,
    nenhum lançamento do lote é persistido. Exclusivo de BPA-I, pois o
    BPA-C consolidado não identifica pacientes individualmente.
    """

    pacientes: list[ProducaoLotePaciente] = Field(min_length=1, max_length=200)
    datas_atendimento: list[date] | None = Field(
        default=None,
        description=(
            "Dias em que os atendimentos foram realizados, um por atendimento. "
            "Quando informado, deve ter exatamente `quantidade` datas distintas; "
            "cada paciente recebe um lançamento de quantidade 1 em cada dia."
        ),
    )

    @field_validator("datas_atendimento")
    @classmethod
    def _datas_distintas(cls, valor: list[date] | None) -> list[date] | None:
        if valor and len(set(valor)) != len(valor):
            raise ValueError("Os dias do calendário não podem se repetir.")
        return valor


class ProducaoGrupoPacienteOut(BaseModel):
    """Paciente exibido dentro de um grupo de produção coletiva."""

    paciente_id: int
    nome: str
    cpf: str = ""
    cns: str = ""
    nascimento: date | None = None
    sexo: str = ""
    idade: int | None = None


class ProducaoGrupoCreate(BaseModel):
    """Criação de um grupo de pacientes para lançamento BPA-C coletivo."""

    nome: str = Field(..., min_length=1, max_length=120)
    descricao: str = Field(default="", max_length=250)
    paciente_ids: list[int] = []


class ProducaoGrupoUpdate(BaseModel):
    nome: str | None = Field(default=None, min_length=1, max_length=120)
    descricao: str | None = Field(default=None, max_length=250)
    paciente_ids: list[int] | None = None
    ativo: bool | None = None


class ProducaoGrupoOut(BaseModel):
    id: int
    nome: str
    descricao: str = ""
    ativo: bool = True
    total_pacientes: int = 0
    pacientes: list[ProducaoGrupoPacienteOut] = []


class ProducaoGrupoLancamentoIn(ProducaoAmbulatorialCreate):
    """Lançamento de um procedimento BPA-C para todos os membros de um grupo."""

    grupo_id: int


class ProducaoAmbulatorialUpdate(BaseModel):
    unidade_saude_id: int | None = None
    medico_id: int | None = None
    equipe_id: int | None = None
    procedimento_id: int | None = None
    procedimento_codigo: str | None = None
    procedimento_nome: str | None = None
    cbo_codigo: str | None = None
    competencia: str | None = None
    data_atendimento: date | None = None
    instrumento_registro: str | None = None
    quantidade: int | None = Field(default=None, ge=1)
    valor_unitario: float | None = None
    valor_total: float | None = None
    paciente_id: int | None = None
    paciente_nome: str | None = None
    paciente_cpf: str | None = None
    paciente_cns: str | None = None
    paciente_sexo: str | None = None
    paciente_data_nascimento: date | None = None
    paciente_municipio_ibge: str | None = None
    paciente_raca_cor: str | None = None
    paciente_etnia: str | None = None
    paciente_nacionalidade: str | None = None
    carater_atendimento: str | None = None
    paciente_cep: str | None = None
    paciente_logradouro: str | None = None
    paciente_numero: str | None = None
    paciente_complemento: str | None = None
    paciente_bairro: str | None = None
    paciente_telefone: str | None = None
    paciente_situacao_rua: str | None = None
    paciente_sem_cpf: str | None = None
    idade_paciente_informada: int | None = None
    cid10: str | None = None
    numero_autorizacao: str | None = None
    servico_codigo: str | None = None
    classificacao_codigo: str | None = None
    origem: str | None = None
    status: str | None = None


class ProducaoAmbulatorialOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    unidade_saude_id: int
    unidade_saude_nome: str | None = None
    medico_id: int
    medico_nome: str | None = None
    equipe_id: int | None = None
    equipe_nome: str | None = None
    equipe_ine: str | None = None
    procedimento_id: int
    procedimento_codigo: str
    procedimento_nome: str
    cbo_codigo: str
    competencia: str
    data_atendimento: date
    instrumento_registro: str
    quantidade: int
    valor_unitario: float
    valor_total: float
    paciente_id: int | None = None
    paciente_nome: str = ""
    paciente_cpf: str = ""
    paciente_cns: str = ""
    paciente_sexo: str = ""
    paciente_data_nascimento: date | None = None
    paciente_idade: int | None = None
    paciente_municipio_ibge: str = "312810"
    paciente_raca_cor: str = "99"
    paciente_etnia: str = ""
    paciente_nacionalidade: str = "010"
    carater_atendimento: str = "01"
    paciente_cep: str = ""
    paciente_logradouro: str = ""
    paciente_numero: str = ""
    paciente_complemento: str = ""
    paciente_bairro: str = ""
    paciente_telefone: str = ""
    paciente_situacao_rua: str = "N"
    paciente_sem_cpf: str = "N"
    idade_paciente_informada: int | None = None
    cid10: str = ""
    numero_autorizacao: str = ""
    servico_codigo: str = ""
    classificacao_codigo: str = ""
    origem: str = "DIGITACAO_PROFISSIONAL"
    status: str = "VALIDADO"
    usuario_id: int | None = None
    usuario_nome: str | None = None
    criado_em: datetime
    atualizado_em: datetime


class ResumoTopProcedimento(BaseModel):
    procedimento_codigo: str
    procedimento_nome: str
    instrumento: str
    quantidade: int
    valor_total: float


class ResumoCompetenciaOut(BaseModel):
    competencia: str
    total_procedimentos: int
    total_lancamentos: int
    valor_total: float
    total_bpac: int
    valor_bpac: float
    total_bpai: int
    valor_bpai: float
    total_profissionais: int
    total_unidades: int
    top_procedimentos: list[ResumoTopProcedimento] = []


class ProcedimentoSigtapItem(BaseModel):
    id: int
    codigo: str
    descricao: str
    complexidade: str
    instrumento: str
    instrumentos_permitidos: str = ""
    sexo: str
    idade_min: int
    idade_max: int
    qtd_maxima: int
    pontos: int
    valor_sa: float
    valor_sp: float
    valor_total: float
    exige_cpf: bool = False
    exige_cns: bool = False
    exige_cid: bool = False
    exige_idade_bpa: bool = False
    exige_cbo: bool = True
    exige_servico: bool = False
    servicos_permitidos: list[dict[str, str]] = []


class ProducaoComprovanteItem(BaseModel):
    """Item do comprovante formal de produção de um profissional.

    Espelha exatamente o contrato consumido pelo frontend
    (``ProducaoComprovanteItem`` em ``frontend/src/services/api.ts``).
    """

    sequencial: int
    producao_id: int
    data_atendimento: date
    hora_atendimento: str = ""
    procedimento_codigo: str
    procedimento_nome: str
    instrumento_registro: str
    paciente_nome: str = ""
    paciente_cns: str = ""
    paciente_cpf: str = ""
    paciente_data_nascimento: date | None = None
    paciente_idade: int | None = None
    paciente_sexo: str = ""
    paciente_municipio_ibge: str = ""
    cid10: str = ""
    carater_atendimento: str = ""
    quantidade: int = 0
    valor_unitario: float = 0.0
    valor_total: float = 0.0
    status: str = ""
    cbo_codigo: str = ""
    unidade_nome: str = ""
    unidade_cnes: str = ""
    equipe_ine: str = ""


class ProducaoComprovanteResumo(BaseModel):
    """Totalização por procedimento + instrumento de registro."""

    procedimento_codigo: str
    procedimento_nome: str
    instrumento_registro: str
    lancamentos: int = 0
    quantidade: int = 0


class ProducaoComprovanteProfissional(BaseModel):
    """Payload completo do comprovante formal de produção ambulatorial."""

    # Identificação institucional
    municipio: str
    uf: str
    secretaria: str
    brasao_url: str = ""

    # Profissional executante
    medico_id: int
    profissional_nome: str
    profissional_cns: str = ""
    profissional_cbo: str = ""
    profissional_cbo_descricao: str = ""
    profissional_especialidade: str = ""
    conselho_tipo: str = ""
    conselho_numero: str = ""
    conselho_uf: str = ""

    # Estabelecimento / equipe
    unidade_nome: str = ""
    unidade_cnes: str = ""
    equipe_nome: str = ""
    equipe_ine: str = ""

    # Período
    competencia: str
    data_inicio: date
    data_fim: date
    data_referencia: date | None = None
    tipo_periodo: str
    periodo_label: str

    # Emissão e verificação
    emitido_em: datetime
    emitido_por: str
    codigo_verificador: str
    hash_verificador: str

    # Conteúdo
    itens: list[ProducaoComprovanteItem] = []
    resumo_procedimentos: list[ProducaoComprovanteResumo] = []
    total_lancamentos: int = 0
    total_procedimentos: int = 0
    total_valor: float = 0.0
    observacoes: str = ""
