from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator

from app.services.validacoes import (
    valida_cnh,
    valida_cnh_validade,
    valida_cns,
    valida_cpf,
    valida_telefone,
)


# ---------- Pacientes ----------
class PacienteBase(BaseModel):
    codigo_prontuario: str = ""
    eh_teste: bool = False
    nome: str = Field(default="", max_length=150)
    nome_social: str = Field(default="", max_length=150)
    cpf: str = Field(default="")
    cns: str = Field(default="")
    nascimento: date | None = None
    sexo: str = Field(default="", max_length=20)
    nome_mae: str = Field(default="", max_length=150)
    nome_pai: str = Field(default="", max_length=150)
    telefone: str = Field(default="")
    endereco: str = Field(default="")
    endereco_numero: str = Field(default="")
    complemento: str = Field(default="")
    bairro: str = Field(default="")
    municipio: str = Field(default="Guapé", max_length=100)
    cep: str = Field(default="")
    ponto_referencia: str = Field(default="", max_length=150)
    unidade_saude_id: int | None = None
    unidade_cnes: str = Field(default="", max_length=20)
    unidade_nome: str = Field(default="", max_length=150)
    equipe_esf: str = Field(default="")
    equipe_ine: str = Field(default="", max_length=20)
    microarea: str = Field(default="", max_length=20)
    acs_nome: str = Field(default="")
    observacoes: str = Field(default="")


class PacienteIn(PacienteBase):
    nome: str = Field(min_length=2, max_length=150)
    # Vínculos adicionais N:N (a unidade principal continua em unidade_saude_id).
    unidades_vinculadas: list[int] | None = None
    cpf: str = Field(default="", max_length=14)
    cns: str = Field(default="", max_length=20)
    telefone: str = Field(default="", max_length=50)
    endereco: str = Field(default="", max_length=255)
    endereco_numero: str = Field(default="", max_length=20)
    complemento: str = Field(default="", max_length=100)
    bairro: str = Field(default="", max_length=100)
    cep: str = Field(default="", max_length=10)
    equipe_esf: str = Field(default="", max_length=80)
    acs_nome: str = Field(default="", max_length=150)
    observacoes: str = Field(default="", max_length=500)

    @field_validator("cpf")
    @classmethod
    def _cpf_valido(cls, v: str) -> str:
        s = (v or "").strip()
        if not s:
            return ""
        ok, msg = valida_cpf(s)
        if not ok:
            raise ValueError(msg)
        return s

    @field_validator("cns")
    @classmethod
    def _cns_valido(cls, v: str) -> str:
        s = (v or "").strip()
        if not s:
            return ""
        ok, msg = valida_cns(s)
        if not ok:
            raise ValueError(msg)
        return s

    @field_validator("telefone")
    @classmethod
    def _telefone_valido(cls, v: str) -> str:
        s = (v or "").strip()
        if not s:
            return ""
        ok, msg = valida_telefone(s)
        if not ok:
            raise ValueError(msg)
        return s


class PacienteOut(PacienteBase):
    id: int
    situacao_cadastral: str = "ativo"
    data_obito: date | None = None
    motivo_situacao: str = ""
    situacao_atualizada_em: datetime | None = None
    sincronizado_em: datetime | None = None
    fila_aguardando_qtd: int = 0
    fila_agendado_qtd: int = 0
    fila_total_qtd: int = 0


class PacienteHistoricoOut(BaseModel):
    """Registro histórico do prontuário do paciente (baixas por óbito, mudança de município, remoções)."""

    id: int | None = None
    tipo_evento: str = ""
    motivo: str = ""
    descricao: str = ""
    origem: str = ""
    exames_baixados_qtd: int = 0
    exames_baixados_ids: str = ""
    registrado_por: str = ""
    registrado_em: datetime | None = None


class DemandaItemOut(BaseModel):
    """Item da demanda reprimida do paciente (fila ativa por especialidade e fila geral)."""

    id: int
    exame: str = ""
    especialidade: str = ""
    nome_especialidade: str = ""
    tipo_fila: str = ""
    prioridade: str = ""
    classificacao_risco: str = ""
    data_pedido: date | None = None
    data_inclusao: str = ""
    posicao_especialidade: int | None = None
    total_fila_especialidade: int | None = None
    posicao_fila_geral: int | None = None
    total_fila_geral: int | None = None
    codigo_solicitacao_origem: str = ""
    status: str = ""
    status_rotulo: str = ""
    data_agendada: date | None = None
    hora_agendada: str = ""
    medico_nome: str = ""
    unidade_nome: str = ""
    resultado: str = ""
    realizado_em: date | None = None
    # Laudo oficial em PDF disponível no laboratório (botão de download).
    tem_laudo: bool = False
    # Cancelamento/remoção: preservado para exibir o motivo na demanda reprimida
    motivo_cancelamento: str = ""
    cancelado_em: datetime | None = None
    cancelado_por: str = ""
    # Rota da tela que abre este registro (TFD ou laboratório). Evita que um
    # pedido de sangue abra a fila do TFD com um id que pertence ao laboratório.
    link_destino: str = ""


class PacientePerfilOut(BaseModel):
    """Perfil do paciente: dados pessoais + territorialização APS + demanda cronológica."""

    paciente: PacienteOut
    unidade_saude_nome: str = ""
    unidades_vinculadas: list[dict] = []
    demanda: list[DemandaItemOut] = []
    historico: list[PacienteHistoricoOut] = []


# ---------- Veículos ----------
class VeiculoIn(BaseModel):
    placa: str = Field(min_length=7, max_length=10)
    modelo: str = Field(default="", max_length=80)
    capacidade: int = Field(default=4, ge=1, le=60)
    tipo: str = Field(default="carro", pattern="^(carro|van|micro|amb)$")
    status: str = Field(default="disponivel", pattern="^(disponivel|manutencao)$")
    ativo: bool = True
    manutencao_motivo: str = ""
    manutencao_data_entrada: date | None = None
    manutencao_previsao_retorno: date | None = None
    manutencao_indefinida: bool = False


class VeiculoOut(VeiculoIn):
    id: int


class VeiculoManutencaoIn(BaseModel):
    em_manutencao: bool = True
    motivo: str = ""
    data_entrada: date | None = None
    previsao_retorno: date | None = None
    indefinida: bool = False


# ---------- Destinos ----------
class DestinoIn(BaseModel):
    nome_destino: str = Field(min_length=2, max_length=120)
    hospital_referencia: str = Field(default="", max_length=150)
    procedimento_sigtap: str = Field(default="", max_length=20)
    codigo_desloc_pac: str = Field(default="", max_length=20)
    qtd_desloc_pac: int = Field(default=0, ge=0)
    codigo_desloc_acomp: str = Field(default="", max_length=20)
    qtd_desloc_acomp: int = Field(default=0, ge=0)
    ativo: bool = True


class DestinoOut(DestinoIn):
    id: int


# ---------- Motoristas ----------
class MotoristaBase(BaseModel):
    model_config = {"from_attributes": True}

    nome: str = Field(min_length=2, max_length=120)
    cpf: str = Field(default="", max_length=14)
    cnh_numero: str = Field(default="", max_length=20)
    cnh_categoria: str = Field(default="", max_length=5)
    cnh_validade: date | None = None
    toxicologico_validade: date | None = None
    telefone: str = Field(default="", max_length=20)
    ativo: bool = True


class MotoristaIn(MotoristaBase):
    cnh_categoria: str = Field(default="", max_length=5, pattern="^([A-E]{1,2})?$")

    @field_validator("cpf")
    @classmethod
    def _cpf_valido(cls, v: str) -> str:
        s = (v or "").strip()
        if not s:
            return ""
        ok, msg = valida_cpf(s)
        if not ok:
            raise ValueError(msg)
        return s

    @field_validator("cnh_numero")
    @classmethod
    def _cnh_valida(cls, v: str) -> str:
        s = (v or "").strip()
        if not s:
            return ""
        ok, msg = valida_cnh(s)
        if not ok:
            raise ValueError(msg)
        return s

    @field_validator("cnh_validade")
    @classmethod
    def _validade_ok(cls, v: date | None) -> date | None:
        if v is None:
            return None
        ok, msg = valida_cnh_validade(v)
        if not ok:
            raise ValueError(msg)
        return v

    @field_validator("telefone")
    @classmethod
    def _tel_valido(cls, v: str) -> str:
        s = (v or "").strip()
        if not s:
            return ""
        ok, msg = valida_telefone(s)
        if not ok:
            raise ValueError(msg)
        return s


class MotoristaOut(MotoristaBase):
    id: int


# ---------- Viagens ----------
class ViagemIn(BaseModel):
    destino: str = Field(min_length=2, max_length=120)
    unidade: str = Field(default="", max_length=150)
    data_viagem: date
    hora_saida: str = Field(default="", max_length=5)
    veiculo_id: int | None = None
    motorista: str = Field(default="", max_length=120)
    motorista_id: int | None = None
    departamento: str = Field(default="", max_length=120)
    data_retorno: date | None = None
    hora_retorno: str = Field(default="", max_length=5)
    km_inicial: int = Field(default=0, ge=0)
    km_final: int = Field(default=0, ge=0)
    adiantamento: float = Field(default=0, ge=0)
    status: str = Field(
        default="agendada",
        pattern="^(agendada|andamento|concluida|cancelada)$",
    )
    finalidade: str = Field(default="consulta", max_length=30)
    ponto_saida: str = Field(default="Prefeitura Municipal de Guapé", max_length=150)
    observacoes: str = Field(default="", max_length=500)
    viagem_dobrada: bool = False
    # Confirmação explícita de sobreposição de agenda (viagem dobrada).
    # Sem ela, motorista/veículo já alocado no mesmo horário retorna 409.
    confirmar_sobreposicao: bool = False


class ViagemOut(ViagemIn):
    id: int
    passageiros: int = 0
    veiculo_placa: str = ""
    veiculo_modelo: str = ""


class ViagemPacienteIn(BaseModel):
    paciente_id: int
    acompanhante: str = Field(default="", max_length=150)
    acompanhante_id: int | None = None
    acompanhante_cpf: str = Field(default="", max_length=14)
    presente: bool = True
    viagem_fila_id: int | None = None
    tratamento: str = Field(default="", max_length=150)
    unidade: str = Field(default="", max_length=150)
    hora_consulta: str = Field(default="", max_length=5)
    observacoes: str = Field(default="", max_length=500)
    status_confirmacao: str = Field(default="pendente", max_length=30)


class ViagemPacienteOut(ViagemPacienteIn):
    id: int
    viagem_id: int
    paciente_nome: str = ""
    paciente_telefone: str = ""
    observacoes: str = ""
    prioridade: str = ""
    status_confirmacao: str = "pendente"
    confirmado_em: datetime | None = None
    token_confirmacao: str = ""
    lembrete_enviado: bool = False
    lembrete_enviado_em: datetime | None = None
    link_confirmacao: str = ""


class ViagemConfirmacaoPublicaOut(BaseModel):
    token: str
    paciente_nome: str
    paciente_iniciais: str
    data_viagem: str
    hora_saida: str
    ponto_saida: str
    destino: str
    unidade: str
    veiculo: str
    modelo_veiculo: str
    placa_veiculo: str
    motorista: str
    tratamento: str
    acompanhante: str
    status_confirmacao: str
    confirmado_em: datetime | None = None
    observacoes: str = ""


class ViagemConfirmarIn(BaseModel):
    acao: str = Field(pattern="^(confirmar|desistir|cancelar)$")
    motivo: str = Field(default="", max_length=500)


class ViagemStatusConfirmacaoIn(BaseModel):
    status_confirmacao: str = Field(pattern="^(pendente|confirmado|desistiu|nao_compareceu)$")
    observacoes: str = Field(default="", max_length=500)


# ---------- Viagens recorrentes (modelos reutilizáveis) ----------
class ViagemRecorrentePacienteIn(BaseModel):
    paciente_id: int
    tratamento: str = Field(default="", max_length=150)
    unidade: str = Field(default="", max_length=150)
    hora_consulta: str = Field(default="", max_length=5)
    observacoes: str = Field(default="", max_length=500)
    acompanhante: bool = False
    acompanhante_id: int | None = None
    acompanhante_nome: str = Field(default="", max_length=150)
    acompanhante_cpf: str = Field(default="", max_length=14)


class ViagemRecorrenteIn(BaseModel):
    nome: str = Field(min_length=2, max_length=120)
    destino: str = Field(min_length=2, max_length=120)
    unidade: str = Field(default="", max_length=150)
    hora_saida: str = Field(default="05:00", max_length=5)
    hora_retorno: str = Field(default="", max_length=5)
    veiculo_id: int | None = None
    motorista: str = Field(default="", max_length=120)
    motorista_id: int | None = None
    departamento: str = Field(default="", max_length=120)
    finalidade: str = Field(default="consulta", max_length=30)
    ponto_saida: str = Field(default="Prefeitura Municipal de Guapé", max_length=150)
    observacoes: str = Field(default="", max_length=500)
    ativo: bool = True
    pacientes: list[ViagemRecorrentePacienteIn] = Field(default_factory=list)


class ViagemRecorrentePacienteOut(ViagemRecorrentePacienteIn):
    id: int
    paciente_nome: str = ""
    paciente_cpf: str = ""
    paciente_cns: str = ""
    paciente_prontuario: str = ""


class ViagemRecorrenteOut(BaseModel):
    id: int
    nome: str
    destino: str
    unidade: str = ""
    hora_saida: str = "05:00"
    hora_retorno: str = ""
    veiculo_id: int | None = None
    veiculo_placa: str = ""
    veiculo_modelo: str = ""
    motorista: str = ""
    motorista_id: int | None = None
    departamento: str = ""
    finalidade: str = "consulta"
    ponto_saida: str = ""
    observacoes: str = ""
    ativo: bool = True
    pacientes: list[ViagemRecorrentePacienteOut] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ViagemRecorrenteGerarIn(BaseModel):
    data_viagem: date
    hora_saida: str | None = Field(default=None, max_length=5)
    hora_retorno: str | None = Field(default=None, max_length=5)
    observacoes: str = Field(default="", max_length=500)


# ---------- Fila de espera para viagem ----------
class ViagemFilaIn(BaseModel):
    paciente_id: int
    destino: str = Field(min_length=2, max_length=120)
    unidade: str = Field(default="", max_length=150)
    tratamento: str = Field(default="", max_length=150)
    data_consulta: date | None = None
    hora_consulta: str = Field(default="", max_length=5)
    acompanhante: bool = False
    acompanhante_id: int | None = None
    acompanhante_nome: str = Field(default="", max_length=150)
    acompanhante_cpf: str = Field(default="", max_length=14)
    prioridade: str = Field(default="rotina", pattern="^(rotina|urgente)$")
    status: str = Field(
        default="aguardando",
        pattern="^(aguardando|alocado|cancelado)$",
    )
    exame_fila_id: int | None = None
    observacoes: str = Field(default="", max_length=500)


class ViagemFilaOut(ViagemFilaIn):
    id: int
    paciente_nome: str = ""
    paciente_cpf: str = ""
    paciente_nascimento: date | None = None
    motivo_cancelamento: str = ""


class ViagemFilaLoteIn(BaseModel):
    """Edição em lote da fila de viagens: só campos enviados são aplicados."""

    ids: list[int] = Field(min_length=1, max_length=200)
    destino: str | None = Field(default=None, min_length=2, max_length=120)
    unidade: str | None = Field(default=None, max_length=150)
    data_consulta: date | None = None
    status: str | None = Field(default=None, pattern="^(aguardando|alocado|cancelado)$")
    prioridade: str | None = Field(default=None, pattern="^(rotina|urgente)$")
    tratamento: str | None = Field(default=None, max_length=150)
    observacoes: str | None = Field(default=None, max_length=500)


# ---------- Fila de exames / procedimentos ----------
class ExameBase(BaseModel):
    paciente_id: int
    exame: str = Field(default="", max_length=1000)
    especialidade: str = Field(default="", max_length=80)
    tipo_fila: str = Field(default="ELETIVO", max_length=80)
    fila_id: int | None = None
    codigo_procedimento: str = Field(default="", max_length=20)
    codigo_especialidade: str = Field(default="", max_length=10)
    nome_especialidade: str = Field(default="", max_length=120)
    cid_codigo: str = Field(default="", max_length=10)
    cid_descricao: str = Field(default="", max_length=255)
    prioridade: str = Field(default="rotina", max_length=20)
    justificativa_prioridade: str = Field(default="", max_length=500)
    status: str = Field(default="aguardando", max_length=20)
    data_pedido: date
    data_agendada: date | None = None
    hora_agendada: str = Field(default="", max_length=5)
    medico_id: int | None = None
    medico_nome: str = Field(default="", max_length=150)
    unidade_saude_id: int | None = None
    destino: str = Field(default="", max_length=120)
    observacoes: str = Field(default="", max_length=500)
    instrucoes_transporte: str = Field(default="", max_length=500)
    justificativa: str = Field(default="", max_length=500)
    resultado: str = Field(default="", max_length=2000)
    criado_por: str = Field(default="", max_length=120)
    codigo_curto: str = Field(default="", max_length=30)  # espelho do numero_pedido (legado)
    numero_pedido: str = Field(default="", max_length=30)  # identificador canônico do pedido
    codigo_solicitacao_origem: str = Field(default="", max_length=30)  # nº da solicitação no Vivver (importados)


class ExameIn(ExameBase):
    exame: str = Field(min_length=2, max_length=1000)
    # Compatibilidade com payloads antigos: especialidade pode ser preenchida
    # pelo tipo de fila/catálogo, portanto não é obrigatória no corpo.
    especialidade: str = Field(default="", max_length=120, description="Especialidade requisitante")
    prioridade: str = Field(default="rotina", pattern="^(rotina|urgente)$")
    status: str = Field(
        default="aguardando",
        pattern="^(aguardando|agendado|recepcionado|realizado|faltou|cancelado|desistiu)$",
    )

    @field_validator("justificativa")
    @classmethod
    def _valida_justificativa(cls, v: str) -> str:
        s = (v or "").strip()
        if len(s) < 12:
            raise ValueError("Justificativa clínica obrigatória (mínimo 12 caracteres).")
        return s


class ExameUpdateIn(ExameIn):
    """Atualização de pedido com motivo opcional de cancelamento (aditivo)."""

    motivo_cancelamento: str = Field(default="", max_length=500)


class ExameLoteIn(BaseModel):
    """Atualização em lote: só campos enviados são aplicados."""

    # A tela fraciona em lotes de 200; a API aceita até 2000 por chamada.
    ids: list[int] = Field(min_length=1, max_length=2000)
    status: str = Field(default="", pattern="^(|aguardando|agendado|recepcionado|realizado|faltou|cancelado|desistiu)$")
    motivo_cancelamento: str = Field(default="", max_length=500)
    data_agendada: date | None = None
    hora_agendada: str = Field(default="", max_length=5)
    medico_id: int | None = None
    medico_nome: str = Field(default="", max_length=150)
    unidade_saude_id: int | None = None
    # Modificação em conjunto dos dados comuns do pedido (fila, procedimento,
    # especialidade). Vazio/None = mantém o valor atual de cada pedido.
    tipo_fila: str = Field(default="", max_length=80)
    fila_id: int | None = None
    exame: str = Field(default="", max_length=1000)
    codigo_procedimento: str = Field(default="", max_length=20)
    codigo_especialidade: str = Field(default="", max_length=10)
    nome_especialidade: str = Field(default="", max_length=120)
    especialidade: str = Field(default="", max_length=120)
    limpar_data_agendada: bool = False
    destino: str = Field(default="", max_length=120)
    prioridade: str = Field(default="", pattern="^(|rotina|urgente)$")
    justificativa_prioridade: str = Field(default="", max_length=500)
    observacoes: str = Field(default="", max_length=500)
    enviar_whatsapp: bool = True
    instrucoes_transporte: str = Field(default="", max_length=500)


class ExameLoteOut(BaseModel):
    atualizados: int
    nao_encontrados: list[int] = []
    # Pedidos existentes pulados por falta de permissão do ator na fila de
    # origem (o restante do lote é processado normalmente).
    nao_autorizados: list[int] = []


class ExameOut(ExameBase):
    id: int
    paciente_nome: str = ""
    paciente_cpf: str = ""
    public_token: str = ""
    # Situação do registro: cancelados ficam ativo=False (soft delete), mas
    # continuam consultáveis para auditoria/reativação.
    ativo: bool = True
    motivo_cancelamento: str = ""
    cancelado_em: datetime | None = None
    cancelado_por: str = ""
    posicao: int | None = None
    total_fila: int | None = None
    grupo_fila: str = ""
    # Duplo cálculo de posições independentes
    posicao_tipo: int | None = None
    total_tipo: int | None = None
    grupo_tipo: str = ""
    posicao_especialidade: int | None = None
    total_especialidade: int | None = None
    grupo_especialidade: str = ""
    # Dados cadastrais e endereço do paciente
    paciente_endereco: str = ""
    paciente_numero: str = ""
    paciente_complemento: str = ""
    paciente_bairro: str = ""
    paciente_municipio: str = ""
    paciente_telefone: str = ""
    paciente_cns: str = ""
    paciente_acs: str = ""
    paciente_nascimento: date | None = None
    # Snapshot do agendamento (resolvido no momento da marcação)
    medico_nome: str = ""
    medico_cpf: str = ""
    medico_cbo_codigo: str = ""
    medico_cbo_descricao: str = ""
    unidade_nome: str = ""
    unidade_cnes: str = ""
    unidade_endereco: str = ""
    unidade_numero: str = ""
    unidade_bairro: str = ""
    unidade_municipio: str = ""
    unidade_cep: str = ""
    # Recepção (check-in): expostos p/ habilitar "Estornar Recepção" no front
    # mesmo após o desfecho (faltou/realizado), quando o status já saiu de "recepcionado".
    recepcionado_em: datetime | None = None
    recepcionado_por: str = ""
    status_anterior: str = ""
    # Pedido físico (papel) já recebido na sala do TFD — controle local PSF x TFD.
    pedido_fisico_recebido_em: datetime | None = None
    pedido_fisico_recebido_por: str = ""
    # Alerta de situação cadastral do paciente (óbito, mudança, inativo)
    criado_por_nome: str = ""
    agendado_por_nome: str = ""
    paciente_situacao_cadastral: str = "ativo"
    paciente_motivo_situacao: str = ""
    paciente_obito_ou_mudanca: bool = False
    alerta_situacao: str = ""
    # Exames complementares obrigatórios vinculados (antes do agendamento)
    obrigatorios_total: int = 0
    obrigatorios_pendentes: int = 0
    obrigatorios_pendentes_nomes: list[str] = []
    pode_agendar: bool = True


class ExameObrigatorioVincularIn(BaseModel):
    exame_obrigatorio_id: int
    observacao: str = Field(default="", max_length=500)


class ExameObrigatorioStatusIn(BaseModel):
    status: str = Field(pattern="^(pendente|realizado|ignorado)$")
    observacao: str | None = Field(default=None, max_length=500)


class ExameObrigatorioItemOut(BaseModel):
    id: int
    exame_principal_id: int
    exame_obrigatorio_id: int
    paciente_id: int
    status_item: str  # marcação manual: pendente|realizado|ignorado
    status_efetivo: str  # efetivo (considera pedido realizado): pendente|realizado|ignorado
    observacao: str = ""
    criado_por: str = ""
    atualizado_por: str = ""
    atualizado_em: datetime | None = None
    # Snapshot do pedido complementar
    exame: str = ""
    numero_pedido: str = ""
    tipo_fila: str = ""
    especialidade: str = ""
    codigo_procedimento: str = ""
    status_pedido: str = ""
    data_pedido: date | None = None
    data_agendada: date | None = None
    resultado: str = ""


class CandidatoObrigatorioOut(BaseModel):
    id: int
    exame: str = ""
    numero_pedido: str = ""
    tipo_fila: str = ""
    especialidade: str = ""
    codigo_procedimento: str = ""
    status: str = ""
    data_pedido: date | None = None
    data_agendada: date | None = None
    ja_adicionado: bool = False
    obrigatorio_item_id: int | None = None


class ExamesObrigatoriosOut(BaseModel):
    exame_principal_id: int
    paciente_id: int
    obrigatorios_total: int = 0
    obrigatorios_pendentes: int = 0
    obrigatorios_realizados: int = 0
    obrigatorios_ignorados: int = 0
    pode_agendar: bool = True
    itens: list[ExameObrigatorioItemOut] = []
    candidatos: list[CandidatoObrigatorioOut] = []


class PedidoInelegivelItem(BaseModel):
    id: int
    codigo_curto: str = ""
    exame: str = ""
    tipo_fila: str = ""
    especialidade: str = ""
    paciente_id: int
    paciente_nome: str = ""
    paciente_cpf: str = ""
    data_pedido: date | None = None
    situacao_cadastral: str = ""
    motivo_situacao: str = ""
    status: str = ""


class AnalisePedidosInelegiveisOut(BaseModel):
    total_pedidos: int = 0
    pedidos_obito: int = 0
    pedidos_mudanca: int = 0
    pedidos_inativo: int = 0
    pedidos: list[PedidoInelegivelItem] = []


class BaixaPedidosInelegiveisIn(BaseModel):
    ids: list[int] | None = None
    motivo: str | None = None


class ExameLoteCriarItemIn(BaseModel):
    paciente_id: int
    paciente_nome: str | None = None
    justificativa: str | None = None
    cid_codigo: str | None = None
    cid_descricao: str | None = None
    observacoes: str | None = None
    numero_pedido: str | None = None
    tipo_fila: str | None = None
    exame: str | None = None
    codigo_procedimento: str | None = None
    especialidade: str | None = None
    codigo_especialidade: str | None = None
    unidade_saude_id: int | None = None
    medico_id: int | None = None
    prioridade: str | None = None
    data_pedido: date | None = None
    data_agendada: date | None = None
    hora_agendada: str | None = None


class ExameLoteCriarIn(BaseModel):
    tipo_fila: str = Field(min_length=1, max_length=80)
    exame: str = Field(min_length=2, max_length=1000)
    codigo_procedimento: str = Field(default="", max_length=20)
    especialidade: str = Field(default="", max_length=80)
    codigo_especialidade: str = Field(default="", max_length=10)
    unidade_saude_id: int | None = None
    medico_id: int | None = None
    prioridade: str = Field(default="rotina", pattern="^(rotina|urgente)$")
    data_pedido: date | None = None
    justificativa_padrao: str = Field(default="", max_length=500)
    cid_codigo_padrao: str = Field(default="", max_length=10)
    cid_descricao_padrao: str = Field(default="", max_length=255)
    observacoes_padrao: str = Field(default="", max_length=500)
    agendamento_direto: bool = False
    data_agendada: date | None = None
    hora_agendada: str = Field(default="08:00", max_length=5)
    itens: list[ExameLoteCriarItemIn] = Field(min_length=1, max_length=200)


class ExameLoteCriarOut(BaseModel):
    total_criados: int
    agendados: int
    na_fila: int
    itens: list[ExameOut]


class PrioridadeIn(BaseModel):
    """Alteração de prioridade pelo médico envolvido (justificativa obrigatória)."""

    prioridade: str = Field(pattern="^(rotina|urgente)$")
    justificativa: str = Field(min_length=1, max_length=500)


class ExamePublicoOut(BaseModel):
    """Visão pública LGPD: sem CPF/CNS/nascimento/telefone/observações/total.

    O QR abre só posição individual; total da fila não sai no payload.
    """

    exame: str = ""
    especialidade: str = ""
    status: str = ""
    prioridade: str = ""
    data_pedido: date | None = None
    data_agendada: date | None = None
    destino: str = ""
    posicao: int | None = None
    total_fila: int | None = None
    grupo_fila: str = ""
    paciente_iniciais: str = ""
    origem_modulo: str = "solicitacao"
    protocolo: str = ""
    hora_agendada: str = ""
    unidade_solicitante: str = ""
    laboratorio_nome: str = ""
    itens: list[str] = Field(default_factory=list)
    justificativa: str = ""
    resultado_disponivel: bool = False


# ---------- Catálogo dinâmico e-SUS ----------
class TipoFilaIn(BaseModel):
    codigo: str = Field(default="", max_length=10)
    nome: str = Field(min_length=2, max_length=80)
    tipo_fila: str = Field(default="REGULACAO_GERAL", max_length=40)
    ativo: bool = True
    cbos_permitidos: str = Field(default="", max_length=2000)
    exigir_cbo_estrito: bool = False
    prefixos_sigtap: str = Field(default="", max_length=500)
    excluir_prefixos_sigtap: str = Field(default="", max_length=500)
    especialidade_padrao: str = Field(default="", max_length=120)
    cbo_padrao: str = Field(default="", max_length=10)
    sinonimos: str = Field(default="", max_length=1000)
    descricao_regras: str = Field(default="", max_length=1000)
    procedimentos_vinculados: str = Field(default="", max_length=4000)
    medicos_permitidos: str = Field(default="", max_length=2000)
    unidades_permitidas: str = Field(default="", max_length=2000)
    # Capacidade diária sugerida para filas de exame de sangue (aditivo).
    vagas_padrao_dia: int | None = Field(default=None, ge=0, le=1000)


class TipoFilaOut(TipoFilaIn):
    id: int
    cbos_detalhes: list[dict] = []
    procedimentos_detalhes: list[dict] = []


class UnificarTiposFilaIn(BaseModel):
    destino_id: int
    origem_ids: list[int] = Field(min_length=1)


class UnificarTiposFilaOut(BaseModel):
    ok: bool = True
    destino_id: int
    destino_nome: str
    origem_ids: list[int]
    tipos_removidos: int
    registros_tfd: int
    registros_lab: int
    procedimentos_atualizados: int
    mensagem: str


class UnificarProcedimentosIn(BaseModel):
    destino_id: int
    origem_ids: list[int] = Field(min_length=1)


class UnificarProcedimentosOut(BaseModel):
    ok: bool = True
    destino_id: int
    destino_nome: str
    origem_ids: list[int]
    procedimentos_removidos: int
    registros_fila_atualizados: int
    mensagem: str


class ProcedimentoRealizadoResumoOut(BaseModel):
    procedimento: str
    codigo: str = ""
    pessoas: int
    total_procedimentos: int
    bilateral: bool = False
    observacoes: str = ""


class ProcedimentosRealizadosDiaOut(BaseModel):
    dia: str
    incluir_recepcionados: bool = True
    total_pessoas: int
    total_procedimentos: int
    total_atendimentos: int
    procedimentos: list[ProcedimentoRealizadoResumoOut] = []


class ProcedimentoIn(BaseModel):
    codigo: str = Field(default="", max_length=20)
    nome: str = Field(min_length=2, max_length=1000)
    tipo_fila: str = Field(default="", max_length=80)
    codigo_especialidade: str = Field(default="", max_length=10)
    nome_especialidade: str = Field(default="", max_length=120)
    codigo_curto: str = Field(default="", max_length=12)
    sem_codigo_especifico: bool = False
    codigo_faturamento_sigtap: str = Field(default="", max_length=20)
    ativo: bool = True


class ProcedimentoOut(ProcedimentoIn):
    id: int


class EspecialidadeIn(BaseModel):
    codigo_cbo: str = Field(default="", max_length=10)
    nome: str = Field(min_length=2, max_length=120)
    ativo: bool = True
    # True: profissional com fila própria mesmo compartilhando o CBO
    # (ex.: Neuropediatra, CBO 225124, separado de Pediatra).
    tipo_profissional_distinto: bool = False


class EspecialidadeOut(EspecialidadeIn):
    id: int


class OpcaoFiltro(BaseModel):
    value: str
    label: str
    total: int = 0


class FiltrosOpcoesOut(BaseModel):
    tipos: list[OpcaoFiltro] = []
    procedimentos: list[OpcaoFiltro] = []
    especialidades: list[OpcaoFiltro] = []
    cbos: list[OpcaoFiltro] = []


# ---------- Faturamento ----------
class FaturaIn(BaseModel):
    viagem_id: int | None = None
    paciente_id: int
    procedimento: str = Field(min_length=2, max_length=1000)
    codigo_sigtap: str = Field(default="", max_length=20)
    competencia: str = Field(min_length=7, max_length=7, pattern=r"^\d{4}-\d{2}$")
    quantidade: int = Field(default=1, ge=1)
    valor: float = Field(default=0, ge=0)
    tipo: str = Field(default="BPA", pattern="^(BPA|APAC)$")
    status: str = Field(default="pendente", pattern="^(pendente|aprovado|rejeitado)$")
    observacoes: str = Field(default="", max_length=500)


class FaturaOut(FaturaIn):
    id: int
    paciente_nome: str = ""
    total: float = 0


class ResumoOut(BaseModel):
    viagens_mes: int
    passageiros_mes: int
    exames_aguardando: int
    exames_urgentes: int
    valor_competencia: float
    ocupacao_media: float


class ValidarCboIn(BaseModel):
    codigo_procedimento: str
    medico_id: int | None = None
    medico_nome: str | None = None
    cbo: str | None = None
    tipo_fila: str | None = None


class CboAutorizadoItem(BaseModel):
    cbo: str
    descricao: str = ""


class ValidarCboOut(BaseModel):
    codigo_procedimento: str
    nome_procedimento: str = ""
    hierarquia: dict = {}
    exige_cbo_estrito: bool = False
    cbo_profissional: str = ""
    compativel: bool = True
    # Análise do CBO executante é informativa: nunca bloqueia a requisição médica.
    bloqueia_lancamento: bool = False
    motivo: str = ""
    alerta: str | None = None
    permite_responsavel_tecnico: bool = True
    cbos_autorizados: list[CboAutorizadoItem] = []


class PedidoDuplicadoTfdOut(BaseModel):
    id: int
    codigo_curto: str
    numero_pedido: str = ""
    data_pedido: str
    exame: str
    codigo_procedimento: str = ""
    especialidade: str = ""
    codigo_especialidade: str = ""
    nome_especialidade: str = ""
    tipo_fila: str = ""
    status: str
    status_rotulo: str
    prioridade: str = "rotina"
    profissional: str = ""
    unidade: str = ""
    data_agendada: str | None = None
    hora_agendada: str | None = None
    destino: str | None = None
    link_visualizacao: str


class VerificarDuplicidadeTfdOut(BaseModel):
    duplicado: bool
    pedido: PedidoDuplicadoTfdOut | None = None


# ---------- Importação de Viagens do Word (.docx) ----------
class PassageiroImportWord(BaseModel):
    nome: str
    prontuario: str = ""
    nascimento: str = ""
    tratamento: str = ""
    unidade: str = ""
    hora_consulta: str = ""
    cidade: str = ""
    is_acompanhante: bool = False
    paciente_id: int | None = None
    cadastrado: bool = False


class ViagemImportWord(BaseModel):
    destino: str = ""
    veiculo: str = ""
    placa: str = ""
    veiculo_id: int | None = None
    motorista: str = ""
    motorista_id: int | None = None
    departamento: str = ""
    data_viagem: str = ""
    hora_saida: str = ""
    data_retorno: str | None = None
    hora_retorno: str = ""
    km_inicial: int = 0
    km_final: int = 0
    adiantamento: float = 0.0
    observacoes: str = ""
    passageiros: list[PassageiroImportWord] = []
    avisos: list[str] = []
    viagem_existente_id: int | None = None


class ImportarViagensWordPreviewOut(BaseModel):
    nome_arquivo: str
    total_viagens: int
    total_passageiros: int
    viagens: list[ViagemImportWord]


class ImportarViagensWordConfirmIn(BaseModel):
    viagens: list[ViagemImportWord]


class ImportarViagensWordConfirmOut(BaseModel):
    sucesso: bool
    mensagem: str
    viagens_criadas: int
    passageiros_vinculados: int
    pacientes_cadastrados: int
    detalhes: list[dict] = []



