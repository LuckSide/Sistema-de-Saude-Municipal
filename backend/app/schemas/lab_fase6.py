from datetime import date, datetime
from decimal import Decimal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator


# ---------- Laboratórios ----------
class LaboratorioIn(BaseModel):
    nome: str = Field(min_length=2, max_length=120)
    ativo: bool = True
    responsavel_tecnico: str = Field(default="", max_length=120)
    horario_funcionamento: str = Field(default="", max_length=120)
    # Dias de atendimento: "0,1,2,3,4" (0=segunda ... 6=domingo). Vazio = seg-sex.
    dias_funcionamento_semana: str = Field(default="0,1,2,3,4", max_length=30)
    cnpj: str = Field(default="", max_length=18)
    cnes: str = Field(default="", max_length=10)
    telefone: str = Field(default="", max_length=25)
    endereco: str = Field(default="", max_length=200)
    # Responsável técnico para o REL/RNDS (perfil BRLotacaoProfissional-1.0)
    responsavel_tecnico_cns: str = Field(default="", max_length=15)
    responsavel_tecnico_conselho_tipo: str = Field(default="", max_length=10)
    responsavel_tecnico_conselho_uf: str = Field(default="", max_length=2)
    responsavel_tecnico_conselho_numero: str = Field(default="", max_length=30)
    criar_usuario_acesso: bool = True


class LaboratorioOut(LaboratorioIn):
    id: int
    usuario_criado: str | None = None
    senha_temporaria: str | None = None
    usuario_acesso: str | None = None
    usuario_ativo: bool = False


# ---------- Tipos de Marcação Direta ----------
class LabTipoMarcacaoLaboratorioIn(BaseModel):
    laboratorio_id: int
    permitido: bool = True
    limite_mensal_padrao: Decimal | None = Field(
        default=None, ge=0, max_digits=12, decimal_places=2
    )


class LabTipoMarcacaoLaboratorioOut(LabTipoMarcacaoLaboratorioIn):
    id: int
    laboratorio_nome: str = ""
    # Calculados para a competência consultada (controle por prestador).
    # ``None`` quando o limite foi atingido e o usuário não é admin (valores ocultos).
    limite_efetivo: Decimal | None = None
    valor_consumido: Decimal | None = Decimal("0.00")
    saldo_disponivel: Decimal | None = None
    bloqueado: bool = False


class LabTipoMarcacaoLimiteIn(BaseModel):
    competencia: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    laboratorio_id: int | None = None
    limite_mensal: Decimal = Field(ge=0, max_digits=12, decimal_places=2)


class LabTipoMarcacaoLimiteOut(LabTipoMarcacaoLimiteIn):
    id: int
    atualizado_por: str = ""
    updated_at: datetime | None = None


class LabTipoMarcacaoDiretaIn(BaseModel):
    nome: str = Field(min_length=2, max_length=120)
    codigo: str = Field(min_length=2, max_length=40)
    unidade_saude_id: int | None = None
    limite_padrao_mensal: Decimal | None = Field(
        default=None, ge=0, max_digits=12, decimal_places=2
    )
    observacoes: str = Field(default="", max_length=500)
    ativo: bool = True

    @field_validator("codigo")
    @classmethod
    def _codigo_normalizado(cls, v: str) -> str:
        s = (v or "").strip().upper()
        return s.replace(" ", "_")


class LabTipoMarcacaoDiretaOut(LabTipoMarcacaoDiretaIn):
    id: int
    unidade_saude_nome: str = ""
    laboratorios: list[LabTipoMarcacaoLaboratorioOut] = Field(default_factory=list)
    limites: list[LabTipoMarcacaoLimiteOut] = Field(default_factory=list)
    # Calculados para a competência consultada.
    competencia: str = ""
    # Soma informativa dos limites por laboratório (não é um teto geral).
    # ``None`` quando o limite foi atingido e o usuário não é admin (valores ocultos).
    limite_efetivo: Decimal | None = None
    valor_consumido: Decimal | None = Decimal("0.00")
    saldo_disponivel: Decimal | None = None
    laboratorios_permitidos_ids: list[int] = Field(default_factory=list)
    bloqueado: bool = False


class LabTipoMarcacaoContextoOut(BaseModel):
    competencia: str
    tipos: list[LabTipoMarcacaoDiretaOut] = Field(default_factory=list)
    unidade_saude_id: int | None = None
    restrito_unidade: bool = False
    restrito_tipos: bool = False
    laboratorios_permitidos_ids: list[int] = Field(default_factory=list)


class LabTipoMarcacaoPainelOut(BaseModel):
    competencia: str
    tipos: list[LabTipoMarcacaoDiretaOut] = Field(default_factory=list)
    total_limite: Decimal = Decimal("0.00")
    total_consumido: Decimal = Decimal("0.00")
    total_saldo: Decimal = Decimal("0.00")
    alertas_abertos: int = 0


# ---------- Vagas ----------
class VagaIn(BaseModel):
    laboratorio_id: int
    data: date
    vagas_totais: int = Field(ge=0, le=1000)
    tipo_servico: str = Field(default="rotina", max_length=50)
    # Quando informados, prevalecem sobre vagas_totais e separam as cotas.
    vagas_diretas_totais: int | None = Field(default=None, ge=0, le=1000)
    vagas_fila_totais: int | None = Field(default=None, ge=0, le=1000)
    # Tipo de marcação direta/verba ao qual a cota do dia pertence.
    tipo_marcacao_direta_id: int | None = None


class VagaDiretaTipoOut(BaseModel):
    """Cota de marcação direta de um tipo específico no dia."""

    tipo_marcacao_direta_id: int | None = None
    tipo_marcacao_nome: str = ""
    vagas_totais: int = 0
    vagas_ocupadas: int = 0
    vagas_livres: int = 0


class VagaOut(VagaIn):
    id: int
    vagas_ocupadas: int
    vagas_livres: int = 0
    vagas_diretas_ocupadas: int = 0
    vagas_fila_ocupadas: int = 0
    laboratorio_nome: str = ""
    tipo_marcacao_nome: str = ""
    # Detalhamento por tipo de marcação direta (cada tipo, sua própria cota).
    vagas_diretas_por_tipo: list[VagaDiretaTipoOut] = Field(default_factory=list)
    # Dia passado: cota encerrada, sem vagas livres para novas marcações.
    encerrada: bool = False


class VagaLoteMesIn(BaseModel):
    laboratorio_id: int
    ano: int = Field(ge=2000, le=2100)
    mes: int = Field(ge=1, le=12)
    vagas_diarias: int = Field(ge=0, le=1000)
    ignorar_fins_semana: bool = True
    bloquear_feriados: bool = True
    tipo_servico: str = Field(default="rotina", max_length=50)
    # Opcionais: separam a cota diária em agendamento direto x fila de rotina.
    vagas_diretas_diarias: int | None = Field(default=None, ge=0, le=1000)
    vagas_fila_diarias: int | None = Field(default=None, ge=0, le=1000)
    tipo_marcacao_direta_id: int | None = None


class VagaLoteMesLaboratorioIn(BaseModel):
    laboratorio_id: int
    vagas_diarias: int = Field(ge=0, le=1000)
    vagas_diretas_diarias: int | None = Field(default=None, ge=0, le=1000)


class VagaLoteMesMultiIn(BaseModel):
    """Liberação mensal para um ou mais laboratórios em uma única transação."""

    ano: int = Field(ge=2000, le=2100)
    mes: int = Field(ge=1, le=12)
    laboratorios: list[VagaLoteMesLaboratorioIn] = Field(min_length=1, max_length=100)
    ignorar_fins_semana: bool = True
    bloquear_feriados: bool = True
    tipo_servico: str = Field(default="rotina", max_length=50)
    tipo_marcacao_direta_id: int | None = None


class VagaLoteMesOut(BaseModel):
    laboratorio_id: int
    laboratorio_nome: str = ""
    mes_ref: str = ""
    dias_alvo: int = 0
    criadas: int = 0
    atualizadas: int = 0
    ignoradas_fim_semana: int = 0
    ignoradas_feriados: int = 0
    mantidas_conflito: int = 0
    ignoradas_passado: int = 0
    # Dias com agendamentos de outro tipo, cuja etiqueta de tipo foi preservada.
    mantidas_tipo: int = 0


class VagaLoteMesMultiOut(BaseModel):
    mes_ref: str = ""
    laboratorios: list[VagaLoteMesOut] = Field(default_factory=list)
    total_criadas: int = 0
    total_atualizadas: int = 0
    total_ignoradas_fim_semana: int = 0
    total_ignoradas_feriados: int = 0
    total_mantidas_conflito: int = 0
    total_ignoradas_passado: int = 0
    total_mantidas_tipo: int = 0


# ---------- Vagas por tipo de fila de exame de sangue ----------
class LabVagaFilaLiberarDiaIn(BaseModel):
    data: date
    vagas: int = Field(ge=0, le=1000)


class LabVagaFilaLiberarIn(BaseModel):
    laboratorio_id: int
    tipo_fila_id: int
    dias: list[LabVagaFilaLiberarDiaIn] = Field(min_length=1, max_length=62)
    # True soma ao total já liberado; False define o novo total do dia.
    complementar: bool = False
    observacoes: str = Field(default="", max_length=500)


class LabVagaFilaLiberarDiaOut(BaseModel):
    data: date
    vagas_totais: int = 0
    vagas_ocupadas: int = 0
    vagas_disponiveis: int = 0
    criado: bool = False
    atualizado: bool = False
    ignorado: bool = False
    motivo: str = ""


class LabVagaFilaLiberarOut(BaseModel):
    laboratorio_id: int
    laboratorio_nome: str = ""
    tipo_fila_id: int
    tipo_fila_nome: str = ""
    dias: list[LabVagaFilaLiberarDiaOut] = Field(default_factory=list)
    total_liberadas: int = 0
    total_atualizadas: int = 0
    total_ignoradas: int = 0


class LabCalendarioDiaOut(BaseModel):
    data: date
    dia_semana: str = ""
    dia_semana_num: int = 0
    fim_semana: bool = False
    feriado: bool = False
    feriado_bloqueante: bool = False
    feriado_descricao: str = ""
    feriado_id: int | None = None
    laboratorio_funciona: bool = True
    passado: bool = False
    valido: bool = False
    motivo_bloqueio: str = ""
    vagas_totais: int = 0
    vagas_ocupadas: int = 0
    vagas_disponiveis: int = 0
    vagas_padrao_dia: int | None = None
    vaga_fila_id: int | None = None
    tem_agendamentos: bool = False
    agendados: int = 0


class LabCalendarioFilaOut(BaseModel):
    mes: str
    laboratorio_id: int | None = None
    laboratorio_nome: str = ""
    tipo_fila_id: int | None = None
    tipo_fila_nome: str = ""
    vagas_padrao_dia: int | None = None
    dias: list[LabCalendarioDiaOut] = Field(default_factory=list)
    total_liberadas: int = 0
    total_ocupadas: int = 0
    total_disponiveis: int = 0


class LabOrcamentoFilaIn(BaseModel):
    competencia: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    tipo_fila_id: int
    teto_mensal: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    observacoes: str = Field(default="", max_length=500)


class LabOrcamentoFilaOut(BaseModel):
    id: int
    competencia: str
    tipo_fila_id: int
    tipo_fila_nome: str = ""
    teto_mensal: Decimal = Decimal("0.00")
    valor_consumido: Decimal = Decimal("0.00")
    saldo_disponivel: Decimal = Decimal("0.00")
    percentual_consumido: float = 0.0
    observacoes: str = ""
    atualizado_por: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None
    # False = ainda não há teto próprio; a tela deve sinalizar o fallback legado.
    configurado: bool = True


# ---------- Feriados e Bloqueios ----------
class LabFeriadoBloqueioIn(BaseModel):
    data: date
    descricao: str = Field(default="", max_length=150)
    bloquear_agendamento: bool = True
    laboratorio_id: int | None = None


class LabFeriadoBloqueioOut(LabFeriadoBloqueioIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
    laboratorio_nome: str = ""
    created_at: datetime | None = None
    vagas_livres_removidas: int = 0
    vagas_preservadas_com_agendamento: int = 0


class FeriadosNacionaisIn(BaseModel):
    ano: int = Field(ge=2000, le=2100)


class FeriadosNacionaisOut(BaseModel):
    ano: int
    criados: int = 0
    existentes: int = 0
    total: int = 0


# ---------- Fila PSF ----------
class FilaPsfIn(BaseModel):
    paciente_id: int
    # Especialidade deixou de ser exigida no lançamento da fila: a categorização
    # usa o TipoFila/fila selecionada. Mantido na saída p/ compatibilidade.
    especialidade: str = Field(
        default="",
        max_length=120,
        description="Especialidade requisitante",
    )
    unidade_psf: str = Field(min_length=1, max_length=120)
    # O lançamento da fila não exige vínculo de médico; o campo é opcional.
    medico_solicitante: str = Field(default="", max_length=120)
    medico_cbo_codigo: str = Field(default="", max_length=10)
    medico_cbo_descricao: str = Field(default="", max_length=120)
    data_solicitacao: date | None = None
    data_pedido: date | None = Field(default_factory=date.today, description="Data do pedido oficial na fila")
    prioridade: str = Field(default="rotina", pattern="^(urgente|alta|rotina)$")
    justificativa: str = Field(default="", max_length=500)
    observacoes: str = Field(default="", max_length=500)
    sigtap_ids: list[int] = Field(default_factory=list)
    fila_id: int | None = None
    tipo_fila: str = ""
    unidade_saude_id: int | None = None
    medico_id: int | None = None
    data_agendada: date | None = None
    hora_agendada: str = ""

    @field_validator("justificativa")
    @classmethod
    def _valida_justificativa(cls, v: str) -> str:
        s = (v or "").strip()
        if s and len(s) < 12:
            raise ValueError("A justificativa clínica deve ter pelo menos 12 caracteres.")
        return s


class FilaPsfOut(FilaPsfIn):
    id: int
    codigo_solicitacao: str = ""
    numero_pedido: str = ""
    medico_cbo_codigo: str = ""
    medico_cbo_descricao: str = ""
    especialidade: str = ""
    status: str = "na_fila"
    prioridade: str = "rotina"
    motivo_cancelamento: str = ""
    paciente_nome: str = ""
    paciente_cpf: str = ""
    paciente_cns: str = ""
    paciente_prontuario: str = ""
    paciente_telefone: str = ""
    paciente_endereco: str = ""
    paciente_numero: str = ""
    paciente_bairro: str = ""
    paciente_municipio: str = ""
    exames_nomes: list[str] = Field(default_factory=list)
    exames_codigos: list[str] = Field(default_factory=list)
    exames_quantidades: list[int] = Field(default_factory=list)
    lote_id: int | None = None
    criado_por: str = ""
    criado_por_nome: str = ""
    paciente_situacao_cadastral: str = "ativo"
    paciente_motivo_situacao: str = ""
    paciente_obito_ou_mudanca: bool = False
    alerta_situacao: str = ""
    posicao_fila: int | None = None
    total_fila: int | None = None
    grupo_fila: str = ""


class FilaPsfInelegivelItem(BaseModel):
    id: int
    codigo_solicitacao: str = ""
    especialidade: str = ""
    tipo_fila: str = ""
    unidade_psf: str = ""
    paciente_id: int
    paciente_nome: str = ""
    paciente_cpf: str = ""
    data_solicitacao: date | None = None
    data_pedido: date | None = None
    situacao_cadastral: str = ""
    motivo_situacao: str = ""
    status: str = ""
    exames_nomes: list[str] = Field(default_factory=list)


class AnaliseFilaPsfInelegiveisOut(BaseModel):
    total_pedidos: int = 0
    pedidos_obito: int = 0
    pedidos_mudanca: int = 0
    pedidos_inativo: int = 0
    pedidos: list[FilaPsfInelegivelItem] = []


class BaixaFilaPsfInelegiveisIn(BaseModel):
    ids: list[int] | None = None
    motivo: str | None = None


class FilaPsfStatusIn(BaseModel):
    status: str = Field(pattern="^(na_fila|agendado|cancelado)$")
    motivo: str = Field(default="", max_length=500)


class FilaPsfUpdateIn(BaseModel):
    especialidade: str | None = None
    unidade_psf: str | None = None
    medico_solicitante: str | None = None
    medico_id: int | None = None
    medico_cbo_codigo: str | None = Field(default=None, max_length=10)
    medico_cbo_descricao: str | None = Field(default=None, max_length=120)
    data_solicitacao: date | None = None
    data_pedido: date | None = None
    prioridade: str | None = Field(default=None, pattern="^(urgente|alta|rotina)$")
    justificativa: str | None = None
    observacoes: str | None = None
    sigtap_ids: list[int] | None = None
    fila_id: int | None = None
    tipo_fila: str | None = None
    unidade_saude_id: int | None = None

    @field_validator("justificativa")
    @classmethod
    def _valida_justificativa(cls, v: str | None) -> str | None:
        if v is None:
            return None
        s = v.strip()
        if s and len(s) < 12:
            raise ValueError("A justificativa clínica deve ter pelo menos 12 caracteres.")
        return s


class FilaPsfAgendarLoteIn(BaseModel):
    fila_ids: list[int] = Field(min_length=1)
    laboratorio_id: int
    data_agendada: date
    hora_agendada: str = Field(default="07:00", max_length=10)
    sigtap_ids: list[int] = Field(default_factory=list)
    fila_id: int | None = None
    tipo_fila: str = ""
    unidade_saude_id: int | None = None
    medico_id: int | None = None
    data_agendada: date | None = None
    hora_agendada: str = ""
    enviar_whatsapp: bool = True
    instrucoes_transporte: str = ""


# ---------- Solicitação mestre + itens ----------
class SolicItemIn(BaseModel):
    sigtap_id: int
    quantidade: int = Field(default=1, ge=1, le=99)


class SolicMestreIn(BaseModel):
    paciente_id: int
    data_agendada: date
    laboratorio_id: int
    hora_agendada: str = Field(default="07:00", max_length=10)
    # Legado: lista simples (compat). Novo: lista com quantidade.
    sigtap_ids: list[int] | None = Field(default=None, min_length=1)
    itens: list[SolicItemIn] | None = None
    origem_fila_id: int | None = None
    medico_id: int | None = None
    medico_solicitante: str = Field(default="", max_length=150)
    medico_cbo_codigo: str = Field(default="", max_length=10)
    medico_cbo_descricao: str = Field(default="", max_length=120)
    unidade_saude_id: int | None = None
    unidade_psf: str = Field(default="", max_length=150)
    justificativa: str = Field(default="", max_length=500)
    tipo_marcacao_direta_id: int | None = None

    @field_validator("justificativa")
    @classmethod
    def _valida_justificativa(cls, v: str) -> str:
        s = (v or "").strip()
        if not s or len(s) < 12:
            raise ValueError("A justificativa clínica é obrigatória e deve ter pelo menos 12 caracteres.")
        return s

    def itens_normalizados(self) -> dict[int, int]:
        """Une sigtap_ids (qtd=1) + itens, somando quantidades por sigtap_id.

        Política: múltiplas linhas do mesmo sigtap são somadas em linha
        única (ex.: 2 linhas qtd 1+2 viram 1 linha qtd 3, máx 99).
        """
        total: dict[int, int] = {}
        for sid in self.sigtap_ids or []:
            total[sid] = total.get(sid, 0) + 1
        for it in self.itens or []:
            total[it.sigtap_id] = total.get(it.sigtap_id, 0) + it.quantidade
        if not total:
            raise ValueError("Informe itens ou sigtap_ids com ao menos 1 exame")
        for sid, qtd in total.items():
            if qtd < 1 or qtd > 99:
                raise ValueError(f"Quantidade inválida p/ sigtap {sid}: {qtd} (1..99)")
        return total


class SolicMestreEditarIn(BaseModel):
    itens: list[SolicItemIn]
    medico_id: int | None = None
    medico_solicitante: str = Field(default="", max_length=150)
    unidade_saude_id: int | None = None
    unidade_psf: str = Field(default="", max_length=150)
    justificativa: str = Field(default="", max_length=500)
    hora_agendada: str = Field(default="07:00", max_length=10)

    def itens_normalizados(self) -> dict[int, int]:
        total: dict[int, int] = {}
        for it in self.itens or []:
            total[it.sigtap_id] = total.get(it.sigtap_id, 0) + it.quantidade
        if not total:
            raise ValueError("Informe ao menos 1 procedimento/exame para o pedido.")
        for sid, qtd in total.items():
            if qtd < 1 or qtd > 99:
                raise ValueError(f"Quantidade inválida p/ sigtap {sid}: {qtd} (1..99)")
        return total


class SolicItemRemoverIn(BaseModel):
    justificativa: str = Field(min_length=5, max_length=500)


class SolicMestreCancelarIn(BaseModel):
    motivo: str = Field(min_length=3, max_length=255)
    tipo_motivo: str = Field(default="falta", pattern="^(falta|erro_digitacao|desistencia|outro)$")


class ItemOut(BaseModel):
    id: int
    solicitacao_id: int
    sigtap_id: int
    quantidade: int = 1
    status_auditoria: str = "pendente_conferencia"
    observacao: str = ""
    procedimento_codigo: str = ""
    procedimento_descricao: str = ""
    preparo_especifico: str = ""
    # Mapeamento oficial do procedimento para o REL (RNDS)
    loinc_codigo: str = ""
    gal_codigo: str = ""
    # Resultado estruturado do item para o REL/RNDS (IG REL v1.0.0)
    resultado_tipo: str = ""
    resultado_quantidade: float | None = None
    resultado_unidade: str = ""
    resultado_qualitativo_sistema: str = (
        "http://www.saude.gov.br/fhir/r4/CodeSystem/BRResultadoQualitativoExame"
    )
    resultado_qualitativo_codigo: str = ""
    interpretacao_sistema: str = (
        "http://www.saude.gov.br/fhir/r4/CodeSystem/BRResultadoQualitativoExame"
    )
    interpretacao_codigo: str = ""
    metodo_analise: str = ""
    faixa_referencia: str = ""
    tipo_amostra_sistema: str = (
        "http://www.saude.gov.br/fhir/r4/CodeSystem/BRTipoAmostraGAL"
    )
    tipo_amostra_codigo: str = ""
    patogeno_codigo: str = ""


class SolicMestreOut(BaseModel):
    id: int
    codigo_solicitacao: str = ""
    numero_pedido: str = ""
    paciente_id: int
    paciente_nome: str = ""
    paciente_cpf: str = ""
    paciente_cns: str = ""
    paciente_prontuario: str = ""
    paciente_nascimento: str = ""
    paciente_telefone: str = ""
    data_agendada: date
    hora_agendada: str = "07:00"
    laboratorio_id: int
    laboratorio_nome: str = ""
    status: str = "agendado"
    agendado_por: str = ""
    agendado_por_nome: str = ""
    criado_por_nome: str = ""
    origem_fila_id: int | None = None
    status_auditoria: str = "pendente_conferencia"
    observacao_laboratorio: str = ""
    motivo_cancelamento: str = ""
    medico_id: int | None = None
    medico_solicitante: str = ""
    medico_cbo_codigo: str = ""
    medico_cbo_descricao: str = ""
    unidade_saude_id: int | None = None
    unidade_psf: str = ""
    justificativa: str = ""
    tipo_marcacao_direta_id: int | None = None
    tipo_marcacao_nome: str = ""
    valor_total: float = 0.0
    coletado_em: datetime | None = None
    coletado_por: str = ""
    laudo_arquivo_id: int | None = None
    tem_laudo: bool = False
    cid_suspeita_codigo: str = ""
    cid_suspeita_descricao: str = ""
    resultado_em: datetime | None = None
    preparo_instrucoes: list[str] = []
    itens: list[ItemOut] = []
    # Histórico de alterações aplicadas pelo laboratório (antes/depois + motivo)
    alteracoes_laboratorio: list[dict] = []


# ---------- REL / RNDS (dados estruturados do Resultado de Exame Laboratorial) ----------
class LabRelItemIn(BaseModel):
    item_id: int = Field(ge=1)
    resultado_tipo: str = Field(default="", max_length=20)
    resultado_quantidade: float | None = None
    resultado_unidade: str = Field(default="", max_length=50)
    resultado_qualitativo_sistema: str = Field(
        default="http://www.saude.gov.br/fhir/r4/CodeSystem/BRResultadoQualitativoExame",
        max_length=200,
    )
    resultado_qualitativo_codigo: str = Field(default="", max_length=20)
    interpretacao_sistema: str = Field(
        default="http://www.saude.gov.br/fhir/r4/CodeSystem/BRResultadoQualitativoExame",
        max_length=200,
    )
    interpretacao_codigo: str = Field(default="", max_length=20)
    metodo_analise: str = Field(default="", max_length=500)
    faixa_referencia: str = Field(default="", max_length=500)
    tipo_amostra_sistema: str = Field(
        default="http://www.saude.gov.br/fhir/r4/CodeSystem/BRTipoAmostraGAL",
        max_length=200,
    )
    tipo_amostra_codigo: str = Field(default="", max_length=40)
    patogeno_codigo: str = Field(default="", max_length=20)
    observacao: str = Field(default="", max_length=500)


class LabRelIn(BaseModel):
    cid_suspeita_codigo: str = Field(default="", max_length=10)
    resultado_em: datetime | None = None
    itens: list[LabRelItemIn] = Field(default_factory=list)


class LabRelItemOut(LabRelItemIn):
    procedimento_codigo: str = ""
    procedimento_descricao: str = ""
    loinc_codigo: str = ""
    gal_codigo: str = ""


class LabRelOut(BaseModel):
    solicitacao_id: int
    codigo_solicitacao: str = ""
    paciente_nome: str = ""
    laboratorio_nome: str = ""
    status: str = ""
    cid_suspeita_codigo: str = ""
    cid_suspeita_descricao: str = ""
    resultado_em: datetime | None = None
    itens: list[LabRelItemOut] = []
    pendencias: list[str] = []


# ---------- Comprovante de Agendamento ----------
class ComprovanteExameOut(BaseModel):
    id: int
    protocolo: str
    paciente_id: int
    paciente_nome: str
    paciente_cpf: str
    paciente_cns: str
    paciente_prontuario: str
    paciente_nascimento: str
    data_agendada: str
    hora_agendada: str
    laboratorio_id: int
    laboratorio_nome: str
    unidade_psf: str
    medico_solicitante: str
    justificativa: str
    status: str
    status_auditoria: str
    itens: list[ItemOut]
    jejum_horas: str
    preparo_instrucoes: list[str]
    orientacoes_gerais: list[str]
    emitido_em: str
    agendado_por: str
    qr_code_url: str | None = None
    codigo_curto: str | None = None
    numero_pedido: str | None = None
    codigo_solicitacao: str | None = None
    tipo_comprovante: str = "agendamento"
    data_pedido: str = ""
    data_solicitacao: str = ""
    fila_nome: str = ""
    prioridade: str = ""
    exige_preparo: bool = True
    transporte: dict | None = None
    instrucoes_transporte: str = ""
    origem_modulo: str = "laboratorio"
    especialidade: str = ""
    tipo_fila: str = ""
    destino: str = ""
    motivo_cancelamento: str = ""
    public_token: str = ""
    acompanhar_path: str = ""


# ---------- Pedidos de Ajuste / Laboratório ----------
class PedidoAjusteIn(BaseModel):
    tipo_ajuste: str = Field(default="modificacao_exames", max_length=50)
    justificativa: str = Field(min_length=5, max_length=1000)
    itens_propostos: list[dict] = Field(default_factory=list)


class RespostaAjusteIn(BaseModel):
    aprovado: bool
    resposta: str = Field(default="", max_length=1000)
    # Lista final de exames editada pela Secretaria. Quando informada, substitui
    # o "depois" proposto pelo laboratório e passa a ser a alteração aplicada.
    itens_finais: list[dict] | None = None


class PedidoAjusteOut(BaseModel):
    id: int
    solicitacao_id: int
    laboratorio_id: int
    laboratorio_nome: str = ""
    paciente_nome: str = ""
    tipo_ajuste: str
    justificativa: str
    itens_propostos: list[dict] = []
    # Fotografia do pedido antes e depois das alterações pedidas pelo laboratório.
    itens_atuais: list[dict] = []
    itens_finais: list[dict] = []
    status: str
    solicitado_por: str
    resposta_secretaria: str
    analisado_por: str
    created_at: datetime
    analisado_em: datetime | None = None


# ---------- Faturamento BPA Consolidado ----------
class BpaConsolidadoItemOut(BaseModel):
    codigo: str
    descricao: str
    instrumento: str = "BPA-C"
    quantidade: int
    valor_unitario: float = 0.0
    valor_total: float = 0.0
    total_pacientes: int


class BpaResumoOut(BaseModel):
    competencia: str
    total_procedimentos: int
    total_exames: int
    total_pacientes: int
    valor_total: float
    itens: list[BpaConsolidadoItemOut]


# ---------- Auditoria ----------
class AuditoriaItemIn(BaseModel):
    item_id: int
    status: str = Field(
        pattern="^(pendente_conferencia|aprovado|divergente|aguardando_autorizacao_sec)$"
    )
    obs: str = Field(default="", max_length=500)


class AuditoriaIn(BaseModel):
    status_auditoria: str = Field(
        pattern="^(pendente_conferencia|aprovado|divergente|aguardando_autorizacao_sec)$"
    )
    observacao: str = Field(default="", max_length=500)
    itens: list[AuditoriaItemIn] = []


# ---------- Verificação de Duplicidade de Exames de Sangue ----------
class PedidoDuplicadoLabOut(BaseModel):
    id: int
    tipo: str  # "agendamento" ou "fila_psf" ou "solicitacao"
    data: str
    hora: str = ""
    status: str
    status_rotulo: str
    procedimento: str
    codigo_procedimento: str = ""
    sigtap_id: int | None = None
    profissional: str = ""
    unidade: str = ""
    laboratorio: str = ""
    link_visualizacao: str


class VerificarDuplicidadeLabOut(BaseModel):
    duplicado: bool
    pedido: PedidoDuplicadoLabOut | None = None


# ---------- Orçamento e Lotes de Liberação ----------
class LabOrcamentoIn(BaseModel):
    competencia: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    teto_mensal: float = Field(ge=0.0)
    observacoes: str = Field(default="", max_length=500)


class LabOrcamentoOut(BaseModel):
    id: int
    competencia: str
    teto_mensal: float
    valor_consumido: float
    saldo_disponivel: float
    percentual_consumido: float = 0.0
    observacoes: str = ""
    atualizado_por: str = ""
    created_at: datetime
    updated_at: datetime
    lotes_count: int = 0


class LabFilaLiberacaoOut(BaseModel):
    """Tipo de fila de exames de sangue que o usuário pode liberar."""

    fila_id: int
    nome: str
    codigo: str = ""
    pendentes: int = 0
    # Laboratórios autorizados para este tipo de fila (matriz de marcação
    # direta quando existir; caso contrário, todos os laboratórios ativos).
    laboratorio_ids: list[int] = []
    laboratorio_nomes: list[str] = []


class LabLotePreviaIn(BaseModel):
    competencia: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    # Compatibilidade: aceita um laboratório (formato antigo) ou vários.
    laboratorio_id: int | None = None
    laboratorio_ids: list[int] = Field(default_factory=list)
    # Tipo de fila de exames de sangue selecionado na liberação.
    fila_id: int | None = None
    tipo_fila: str | None = None
    valor_limite: float = Field(gt=0.0)
    datas_agendamento: list[date] = Field(min_length=1)
    hora_padrao: str = Field(default="07:00", max_length=10)
    unidade_psf: str | None = None
    medico_id: int | None = None


class LabLoteAlocacaoIn(BaseModel):
    """Alocação aprovada na prévia: qual paciente vai para qual laboratório/dia."""

    fila_id: int
    laboratorio_id: int
    data_agendada: date


class LabLotePreviaProcedimento(BaseModel):
    sigtap_id: int
    codigo: str
    descricao: str
    valor_unitario: float
    origem_preco: str = "sigtap_padrao"
    quantidade: int = 1
    valor_total: float
    # Contrato efetivamente usado na resolução do preço (persistido no item).
    contrato_id: int | None = None


class LabLotePreviaItemOut(BaseModel):
    fila_id: int
    paciente_id: int
    paciente_nome: str
    paciente_cpf: str
    paciente_prontuario: str
    data_solicitacao: date
    prioridade: str
    unidade_psf: str
    acs_nome: str = ""
    medico_solicitante: str = ""
    justificativa: str = ""
    laboratorio_id: int | None = None
    laboratorio_nome: str = ""
    data_agendada_sugerida: date | None = None
    procedimentos: list[LabLotePreviaProcedimento] = []
    valor_total: float


class LabLoteDiaDistribuicaoOut(BaseModel):
    data: date
    laboratorio_id: int | None = None
    laboratorio_nome: str = ""
    pacientes_alocados: int
    valor_dia: float
    vagas_totais: int
    vagas_ocupadas: int
    vagas_livres: int
    vagas_restantes_apos: int
    deficit: int
    status: str  # "ok" | "deficit" | "sem_vaga_cadastrada"


class LabLoteLaboratorioResumoOut(BaseModel):
    laboratorio_id: int
    laboratorio_nome: str
    pacientes: int = 0
    exames: int = 0
    valor: float = 0.0
    datas: list[date] = []
    contrato_numero: str = ""
    contrato_saldo: float | None = None
    contrato_teto_mensal: float | None = None


class LabLotePreviaOut(BaseModel):
    competencia: str
    fila_id: int | None = None
    fila_nome: str = ""
    laboratorio_id: int
    laboratorio_nome: str
    laboratorios: list[LabLoteLaboratorioResumoOut] = []
    valor_solicitado: float
    valor_consumido_estimado: float
    saldo_orcamento_atual: float
    saldo_orcamento_apos: float
    total_pacientes_contemplados: int
    total_exames_contemplados: int
    pacientes: list[LabLotePreviaItemOut]
    distribuicao_dias: list[LabLoteDiaDistribuicaoOut]
    tem_deficit_vagas: bool
    deficit_total_vagas: int
    bloqueado: bool
    motivos_bloqueio: list[str] = []
    dias_ignorados_sem_vaga: list[str] = []
    motivo_dias_ignorados: str = ""
    sugestao_acao: str = ""


class LabLoteConsolidarIn(BaseModel):
    competencia: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    laboratorio_id: int | None = None
    laboratorio_ids: list[int] = Field(default_factory=list)
    # Tipo de fila de exames de sangue selecionado na liberação.
    fila_id: int | None = None
    tipo_fila: str | None = None
    valor_solicitado: float = Field(gt=0.0)
    datas_agendamento: list[date] = Field(min_length=1)
    hora_padrao: str = Field(default="07:00", max_length=10)
    fila_ids_confirmados: list[int] | None = None
    # Alocação exata aprovada na prévia (paciente, laboratório e dia).
    alocacoes_confirmadas: list[LabLoteAlocacaoIn] | None = None
    observacoes: str = Field(default="", max_length=500)
    medico_id: int | None = None


class LabLoteItemOut(BaseModel):
    id: int
    lote_id: int
    fila_psf_id: int
    solicitacao_mestre_id: int
    paciente_id: int
    paciente_nome: str
    paciente_cpf: str
    paciente_prontuario: str
    data_agendada: date
    ordem_selecao: int
    prioridade_fila: str
    valor_consumido: float
    exames: list[dict] = []


class LabLoteOut(BaseModel):
    id: int
    codigo_lote: str
    orcamento_id: int | None
    competencia: str
    fila_id: int | None = None
    tipo_fila: str = ""
    laboratorio_id: int
    laboratorio_nome: str
    valor_solicitado: float
    valor_consumido: float
    qtd_pacientes: int
    qtd_exames: int
    datas_alocacao: list[dict] = []
    status: str
    observacoes: str
    arquivo_comprovantes_nome: str = ""
    arquivo_excel_nome: str = ""
    tem_comprovantes: bool = False
    tem_excel: bool = False
    criado_por: str
    created_at: datetime
    itens: list[LabLoteItemOut] = []
    # Preenchido quando uma única liberação gera lotes em mais de um laboratório.
    lotes: list["LabLoteOut"] = []


# ==============================================================================
# SUBAGENTE 3: CONTRATOS, FATURAMENTO E FPO / SIA
# ==============================================================================

class LabContratoIn(BaseModel):
    laboratorio_id: int
    numero_contrato: str = Field(min_length=2, max_length=50)
    processo_licitatorio: str = Field(default="", max_length=50)
    objeto: str = Field(default="", max_length=500)
    data_inicio: date
    data_fim: date
    valor_total_contrato: float = Field(ge=0.0)
    valor_mensal_teto: float = Field(ge=0.0)
    # "anual": divide valor_total_contrato por 12; "mensal": usa o valor informado.
    base_limite_mensal: str = Field(default="mensal", max_length=10)
    cota_exames_mensal: int = Field(default=0, ge=0)
    status: str = Field(default="ativo", max_length=20)
    gestor_contrato: str = Field(default="", max_length=120)
    observacoes: str = Field(default="", max_length=500)


class LabContratoUpdateIn(BaseModel):
    numero_contrato: str | None = None
    processo_licitatorio: str | None = None
    objeto: str | None = None
    data_inicio: date | None = None
    data_fim: date | None = None
    valor_total_contrato: float | None = None
    valor_mensal_teto: float | None = None
    base_limite_mensal: str | None = None
    cota_exames_mensal: int | None = None
    status: str | None = None
    gestor_contrato: str | None = None
    observacoes: str | None = None


class LabContratoOut(BaseModel):
    id: int
    laboratorio_id: int
    laboratorio_nome: str = ""
    numero_contrato: str
    processo_licitatorio: str
    objeto: str
    data_inicio: date
    data_fim: date
    valor_total_contrato: float
    valor_mensal_teto: float
    base_limite_mensal: str = "mensal"
    valor_total_gasto: float
    cota_exames_mensal: int
    status: str
    gestor_contrato: str
    observacoes: str
    created_at: datetime
    updated_at: datetime
    # Métricas computadas em tempo real
    saldo_total_contrato: float = 0.0
    valor_gasto_mes_atual: float = 0.0
    saldo_mes_atual: float = 0.0
    percentual_consumido_total: float = 0.0
    percentual_consumido_mes: float = 0.0
    # Execução da verba anual (ano corrente) e alertas do teto mensal.
    valor_gasto_ano_atual: float = 0.0
    saldo_ano_atual: float = 0.0
    percentual_consumido_ano: float = 0.0
    limite_mensal_atingido: bool = False
    limite_mensal_alerta: bool = False
    precos_customizados_count: int = 0


class LabContratosPainelOut(BaseModel):
    contratos: list[LabContratoOut] = []
    valor_total_todos_contratos: float = 0.0
    valor_total_gasto_global: float = 0.0
    valor_gasto_mes_corrente_global: float = 0.0
    saldo_total_global: float = 0.0
    total_contratos_ativos: int = 0


class LabContratoPrecoCustomizadoIn(BaseModel):
    sigtap_id: int
    valor_customizado: float = Field(gt=0.0)
    vigencia_inicio: date
    vigencia_fim: date | None = None
    justificativa: str = Field(default="", max_length=255)
    ativo: bool = True


class LabContratoPrecoCustomizadoOut(BaseModel):
    id: int
    contrato_id: int
    sigtap_id: int
    codigo_sigtap: str
    descricao_procedimento: str = ""
    valor_sigtap_padrao: float = 0.0
    valor_customizado: float
    vigencia_inicio: date
    vigencia_fim: date | None = None
    ativo: bool
    justificativa: str
    created_at: datetime


class LabFaturamentoItemRelatorioOut(BaseModel):
    sigtap_id: int
    codigo_procedimento: str
    descricao_procedimento: str
    quantidade_executada: int
    quantidade: int = 0
    valor_unitario: float
    valor_total: float
    # Dois valores oficiais para conferência
    valor_unitario_sigtap: float = 0.0
    valor_total_sigtap: float = 0.0
    valor_unitario_contrato: float = 0.0
    valor_total_contrato: float = 0.0
    origem_preco: str  # sigtap_padrao | contrato_custom


class LabFaturamentoRelatorioPrestadorOut(BaseModel):
    laboratorio_id: int
    laboratorio_nome: str
    cnes_laboratorio: str = ""
    responsavel_tecnico: str = ""
    horario_funcionamento: str = ""
    contrato_id: int | None
    numero_contrato: str
    competencia: str
    visao: str = "concluidos"  # "concluidos" | "projetado"
    qtd_solicitacoes: int
    qtd_exames_total: int
    total_solicitacoes: int = 0
    total_exames: int = 0
    valor_total_bruto: float
    valor_glosas: float
    valor_total_liquido: float
    valor_total: float = 0.0
    valor_glosado: float = 0.0
    valor_aprovado: float = 0.0
    # Totais consolidados dos 2 valores (SUS e Contrato)
    valor_total_contrato: float = 0.0
    valor_total_sigtap: float = 0.0
    # Comparativo: Concluído (Oficial com Laudo) vs Projetado (Total Agendado)
    qtd_exames_concluidos: int = 0
    valor_concluido_contrato: float = 0.0
    valor_concluido_sigtap: float = 0.0
    qtd_exames_projetados: int = 0
    valor_projetado_contrato: float = 0.0
    valor_projetado_sigtap: float = 0.0
    qtd_exames_pendentes: int = 0
    valor_pendente_contrato: float = 0.0
    status_fechamento: str  # em_apuracao | aguardando_aprovacao | aprovado_secretaria | fechado
    liberado_visualizacao_lab: bool
    congelado_em: datetime | None = None
    qtd_solicitacoes_pos_congelamento: int = 0
    qtd_exames_pos_congelamento: int = 0
    valor_pos_congelamento: float = 0.0
    aprovado_por: str
    aprovado_em: datetime | None
    parecer_secretaria: str
    itens_agrupados: list[LabFaturamentoItemRelatorioOut] = []
    itens: list[LabFaturamentoItemRelatorioOut] = []


class LabAprovarFaturamentoIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    laboratorio_id: int
    competencia: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    # A tela envia `liberado_visualizacao_lab`/`parecer_secretaria`; o backend
    # aceita os dois nomes para o toggle e o parecer não serem ignorados.
    liberar_visualizacao_lab: bool = Field(
        default=True,
        validation_alias=AliasChoices("liberar_visualizacao_lab", "liberado_visualizacao_lab"),
    )
    parecer: str = Field(
        default="",
        max_length=1000,
        validation_alias=AliasChoices("parecer", "parecer_secretaria"),
    )


class LabFPOCompetenciaIn(BaseModel):
    laboratorio_id: int
    competencia: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    numero_fpo: str = Field(default="", max_length=50)
    cnes_prestador: str = Field(default="", max_length=20)
    teto_fisico_programado: int = Field(default=0, ge=0)
    teto_financeiro_programado: float = Field(default=0.0, ge=0.0)


class LabFPOItemIn(BaseModel):
    sigtap_id: int
    quantidade_orcada: int = Field(ge=0)
    valor_orcado: float = Field(ge=0.0)


class LabFPOItemOut(BaseModel):
    id: int
    fpo_id: int
    sigtap_id: int
    codigo_procedimento: str
    descricao_procedimento: str
    quantidade_orcada: int
    valor_orcado: float
    quantidade_aprovada: int
    valor_aprovado: float


class LabFPOCompetenciaOut(BaseModel):
    id: int
    laboratorio_id: int
    laboratorio_nome: str = ""
    contrato_id: int | None
    competencia: str
    cnes_prestador: str
    numero_fpo: str
    teto_fisico_programado: int
    teto_financeiro_programado: float
    total_fisico_executado: int
    total_financeiro_executado: float
    saldo_fisico: int = 0
    saldo_financeiro: float = 0.0
    status: str
    exportado_em: datetime | None
    criado_por: str
    created_at: datetime
    itens: list[LabFPOItemOut] = []


# ---------- Manejo de Agendamentos (Transferência / Status) ----------
class SolicMestreTransferirIn(BaseModel):
    nova_data: date
    novo_laboratorio_id: int | None = None
    motivo: str = Field(default="", max_length=255)


class SolicMestreStatusIn(BaseModel):
    status: str = Field(pattern="^(agendado|desativado|cancelado|realizado)$")
    motivo: str = Field(default="", max_length=255)
    observacao: str = Field(default="", max_length=500)


# ---------- BI / Custos de Exames por Paciente ----------
class PacienteGastoItemOut(BaseModel):
    solicitacao_id: int
    data_agendada: date
    laboratorio_nome: str
    procedimento_codigo: str
    procedimento_descricao: str
    valor_unitario: float
    origem_preco: str


class PacienteGastosResumoOut(BaseModel):
    paciente_id: int
    paciente_nome: str
    paciente_cpf: str
    paciente_cns: str
    total_gasto: float
    qtd_exames: int
    itens: list[PacienteGastoItemOut] = Field(default_factory=list)


class PacienteGastosGeraisItemOut(BaseModel):
    paciente_id: int
    paciente_nome: str
    paciente_cpf: str
    paciente_cns: str = ""
    total_gasto: float
    qtd_exames: int
    ultimo_exame_data: date | None = None


class PacienteGastoDiaOut(BaseModel):
    """Total investido em exames laboratoriais em um dia (laudos chegam por dia)."""

    data: date
    qtd_exames: int
    qtd_pacientes: int
    total_gasto: float


# ==============================================================================
# SCHEMAS: CONFERÊNCIA AUTOMATIZADA DE LAUDOS VIA PDF (SUBAGENTE 2)
# ==============================================================================

class LabExameItemMatch(BaseModel):
    codigo: str = ""
    descricao: str = ""
    encontrado: bool = False
    termo_identificado: str | None = None


class LabConferenciaResultadoOut(BaseModel):
    solicitacao_id: int
    arquivo_id: int
    nome_arquivo: str
    match_paciente_ok: bool
    paciente_criterio_match: str
    dados_paciente_encontrados: dict = Field(default_factory=dict)
    status_conferencia: str  # "aprovado_automatico" | "inconsistente"
    exames_solicitados: list[LabExameItemMatch] = Field(default_factory=list)
    exames_encontrados: list[str] = Field(default_factory=list)
    exames_faltantes: list[str] = Field(default_factory=list)
    exames_adicionais: list[str] = Field(default_factory=list)
    requer_justificativa: bool
    novo_status_solicitacao: str
    mensagem: str
    total_arquivos: int = 1
    total_paginas: int = 0


class LabJustificativaIn(BaseModel):
    motivo_inconsistencia: str = Field(min_length=2, max_length=60)
    justificativa: str = Field(min_length=8, max_length=2000)


class LabDecisaoSecretariaIn(BaseModel):
    acao: str = Field(pattern="^(aprovar|rejeitar|solicitar_reenvio)$")
    parecer: str = Field(default="", max_length=2000)


class LabAuditoriaExameOut(BaseModel):
    id: int | None = None
    sigtap_id: int
    codigo: str = ""
    descricao: str = ""
    quantidade: int = 1
    status_auditoria: str = ""
    valor_unitario_aplicado: float = 0.0


class LabAuditoriaAlterarExamesIn(BaseModel):
    itens: list[dict] = Field(default_factory=list)
    justificativa: str = Field(default="", max_length=1000)


class LabAuditoriaAlterarPacienteIn(BaseModel):
    paciente_id: int
    justificativa: str = Field(default="", max_length=1000)


class LabAuditoriaItemOut(BaseModel):
    solicitacao_id: int
    codigo_solicitacao: str = ""
    paciente_id: int
    paciente_nome: str
    paciente_cpf: str = ""
    paciente_cns: str = ""
    paciente_prontuario: str = ""
    laboratorio_id: int
    laboratorio_nome: str = ""
    data_agendada: date
    status: str
    arquivo_id: int | None = None
    nome_arquivo: str | None = None
    arquivo_disponivel: bool = True
    conferencia_id: int | None = None
    match_paciente_ok: bool = False
    paciente_criterio_match: str = ""
    exames_faltantes: list[str] = Field(default_factory=list)
    exames_adicionais: list[str] = Field(default_factory=list)
    exames_encontrados: list[str] = Field(default_factory=list)
    justificativa_laboratorio: str | None = None
    motivo_inconsistencia: str | None = None
    justificado_por: str | None = None
    justificado_em: datetime | None = None
    parecer_secretaria: str | None = None
    unidade_psf: str | None = None
    itens: list[LabAuditoriaExameOut] = Field(default_factory=list)






# Resolve a auto-referência de LabLoteOut (grupo de lotes por laboratório).
LabLoteOut.model_rebuild()
