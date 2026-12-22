from datetime import date, datetime

from sqlalchemy import BigInteger, Column, Date, DateTime, Numeric, Text, UniqueConstraint
from sqlmodel import Field, SQLModel

# Garante que a tabela de unidades esteja registrada no metadata mesmo quando
# este módulo é importado isoladamente (testes e scripts de manutenção).
from app.models.cadastros_saude import UnidadeSaude  # noqa: F401


class Paciente(SQLModel, table=True):
    __tablename__ = "tfd_pacientes"

    id: int | None = Field(default=None, primary_key=True)
    nome: str = Field(max_length=150, index=True)
    nome_social: str = Field(default="", max_length=150)
    cpf: str = Field(default="", max_length=14, index=True)
    cns: str = Field(default="", max_length=20, index=True)
    nascimento: date | None = Field(default=None, sa_column=Column(Date, index=True))
    sexo: str = Field(default="", max_length=20)
    nome_mae: str = Field(default="", max_length=150)
    nome_pai: str = Field(default="", max_length=150)
    telefone: str = Field(default="", max_length=50)
    endereco: str = Field(default="", max_length=255)
    endereco_numero: str = Field(default="", max_length=20)
    complemento: str = Field(default="", max_length=100)
    bairro: str = Field(default="", max_length=100)
    municipio: str = Field(default="Guapé", max_length=100, index=True)
    cep: str = Field(default="", max_length=10)
    ponto_referencia: str = Field(default="", max_length=150)
    unidade_saude_id: int | None = Field(default=None, index=True)
    unidade_cnes: str = Field(default="", max_length=20, index=True)
    unidade_nome: str = Field(default="", max_length=150)
    equipe_esf: str = Field(default="", max_length=80)
    equipe_ine: str = Field(default="", max_length=20, index=True)
    microarea: str = Field(default="", max_length=20)
    acs_nome: str = Field(default="", max_length=150)
    observacoes: str = Field(default="", max_length=500)
    co_seq_cidadao_pec: int | None = Field(default=None, sa_column=Column(BigInteger, index=True, nullable=True))
    codigo_prontuario: str = Field(default="", max_length=20, index=True)
    eh_teste: bool = Field(default=False, index=True)
    situacao_cadastral: str = Field(default="ativo", max_length=30, index=True)  # ativo | obito | mudanca_municipio | mudanca_territorio | inativo
    data_obito: date | None = Field(default=None, sa_column=Column(Date))
    motivo_situacao: str = Field(default="", max_length=255)
    situacao_atualizada_em: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=False)),
    )
    sincronizado_em: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=False)),
    )
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False)),
    )
    updated_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=False), default=None),
    )


class PacienteUnidade(SQLModel, table=True):
    """Vínculo N:N entre pacientes e unidades de saúde (mantém unidade principal em Paciente)."""

    __tablename__ = "tfd_paciente_unidades"
    __table_args__ = (
        UniqueConstraint("paciente_id", "unidade_saude_id", name="uq_tfd_paciente_unidade"),
    )

    id: int | None = Field(default=None, primary_key=True)
    paciente_id: int = Field(foreign_key="tfd_pacientes.id", index=True)
    unidade_saude_id: int = Field(foreign_key="unidades_saude.id", index=True)
    principal: bool = Field(default=False, index=True)
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False)),
    )


class Veiculo(SQLModel, table=True):
    __tablename__ = "tfd_veiculos"

    id: int | None = Field(default=None, primary_key=True)
    placa: str = Field(max_length=10, index=True, unique=True)
    modelo: str = Field(default="", max_length=80)
    capacidade: int = Field(default=4)
    tipo: str = Field(default="carro", max_length=20)  # carro | van | micro | amb
    status: str = Field(default="disponivel", max_length=20, index=True)  # disponivel|manutencao
    ativo: bool = Field(default=True, index=True)
    manutencao_motivo: str = Field(default="", sa_column=Column(Text, default=""))
    manutencao_data_entrada: date | None = Field(default=None, sa_column=Column(Date))
    manutencao_previsao_retorno: date | None = Field(default=None, sa_column=Column(Date))
    manutencao_indefinida: bool = Field(default=False)
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False)),
    )


class Destino(SQLModel, table=True):
    __tablename__ = "tfd_destinos"

    id: int | None = Field(default=None, primary_key=True)
    nome_destino: str = Field(max_length=120, index=True, unique=True)
    hospital_referencia: str = Field(default="", max_length=150)
    procedimento_sigtap: str = Field(default="", max_length=20)
    codigo_desloc_pac: str = Field(default="", max_length=20)
    qtd_desloc_pac: int = Field(default=0)
    codigo_desloc_acomp: str = Field(default="", max_length=20)
    qtd_desloc_acomp: int = Field(default=0)
    ativo: bool = Field(default=True, index=True)


class Motorista(SQLModel, table=True):
    """Cadastro de motoristas da frota (vínculo opcional por viagem)."""

    __tablename__ = "tfd_motoristas"

    id: int | None = Field(default=None, primary_key=True)
    nome: str = Field(max_length=120, index=True)
    cpf: str = Field(default="", max_length=14, index=True)
    cnh_numero: str = Field(default="", max_length=20)
    cnh_categoria: str = Field(default="", max_length=5)
    cnh_validade: date | None = Field(default=None, sa_column=Column(Date))
    toxicologico_validade: date | None = Field(default=None, sa_column=Column(Date))
    telefone: str = Field(default="", max_length=20)
    ativo: bool = Field(default=True, index=True)
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False)),
    )


class Viagem(SQLModel, table=True):
    __tablename__ = "tfd_viagens"

    id: int | None = Field(default=None, primary_key=True)
    destino: str = Field(max_length=120, index=True)
    unidade: str = Field(default="", max_length=150)  # hospital/clinica destino
    data_viagem: date = Field(sa_column=Column(Date, index=True))
    hora_saida: str = Field(default="", max_length=5)  # HH:MM
    veiculo_id: int | None = Field(default=None, foreign_key="tfd_veiculos.id", index=True)
    motorista: str = Field(default="", max_length=120)
    motorista_id: int | None = Field(default=None, foreign_key="tfd_motoristas.id", index=True)
    departamento: str = Field(default="", max_length=120)
    data_retorno: date | None = Field(default=None, sa_column=Column(Date))
    hora_retorno: str = Field(default="", max_length=5)
    km_inicial: int = Field(default=0)
    km_final: int = Field(default=0)
    adiantamento: float = Field(default=0)
    status: str = Field(
        default="agendada", max_length=20, index=True
    )  # agendada|andamento|concluida|cancelada
    finalidade: str = Field(default="consulta", max_length=30)  # consulta|exame|cirurgia|retorno
    ponto_saida: str = Field(
        default="Prefeitura Municipal de Guapé", max_length=150
    )
    observacoes: str = Field(default="", max_length=500)
    # Viagem dobrada: mesmo motorista/veículo sai de novo no mesmo dia após
    # retornar. A sobreposição foi confirmada pelo operador (não é engano).
    viagem_dobrada: bool = Field(default=False, index=True)
    criado_por: str = Field(default="", max_length=120)
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False)),
    )


class ViagemPaciente(SQLModel, table=True):
    __tablename__ = "tfd_viagem_pacientes"
    __table_args__ = (UniqueConstraint("viagem_id", "paciente_id", name="uq_tfd_viagem_paciente"),)

    id: int | None = Field(default=None, primary_key=True)
    viagem_id: int = Field(foreign_key="tfd_viagens.id", index=True)
    paciente_id: int = Field(foreign_key="tfd_pacientes.id", index=True)
    acompanhante: str = Field(default="", max_length=150)
    acompanhante_id: int | None = Field(default=None, foreign_key="tfd_pacientes.id", index=True)
    acompanhante_cpf: str = Field(default="", max_length=14)
    presente: bool = Field(default=True)
    viagem_fila_id: int | None = Field(default=None, index=True)
    tratamento: str = Field(default="", max_length=150)
    unidade: str = Field(default="", max_length=150)
    hora_consulta: str = Field(default="", max_length=5)
    observacoes: str = Field(default="", max_length=500)
    status_confirmacao: str = Field(
        default="pendente", max_length=30, index=True
    )  # pendente | confirmado | desistiu | nao_compareceu
    confirmado_em: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False))
    )
    token_confirmacao: str = Field(default="", max_length=64, index=True)
    lembrete_enviado: bool = Field(default=False, index=True)
    lembrete_enviado_em: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False))
    )


class ViagemFila(SQLModel, table=True):
    """Fila de espera de pacientes para viagem (transporte a outro município)."""

    __tablename__ = "tfd_viagem_fila"

    id: int | None = Field(default=None, primary_key=True)
    paciente_id: int = Field(foreign_key="tfd_pacientes.id", index=True)
    destino: str = Field(max_length=120, index=True)  # cidade de destino
    unidade: str = Field(default="", max_length=150)  # hospital/unidade de atendimento
    tratamento: str = Field(default="", max_length=150)  # exame/consulta/tratamento
    data_consulta: date | None = Field(default=None, sa_column=Column(Date, index=True))
    hora_consulta: str = Field(default="", max_length=5)
    acompanhante: bool = Field(default=False)
    acompanhante_id: int | None = Field(default=None, foreign_key="tfd_pacientes.id", index=True)
    acompanhante_nome: str = Field(default="", max_length=150)
    acompanhante_cpf: str = Field(default="", max_length=14)
    prioridade: str = Field(default="rotina", max_length=20)  # rotina|urgente
    status: str = Field(default="aguardando", max_length=20, index=True)  # aguardando|alocado|cancelado
    exame_fila_id: int | None = Field(default=None, index=True)
    observacoes: str = Field(default="", max_length=500)
    # Motivo formal do cancelamento/remoção da fila (aditivo).
    motivo_cancelamento: str = Field(default="", max_length=500)
    criado_por: str = Field(default="", max_length=120)
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False)),
    )
    viagem_fila_id: int | None = Field(default=None, index=True)


class ViagemRecorrente(SQLModel, table=True):
    """Modelo reutilizável de viagem (destino, horários, veículo/motorista e pacientes)."""

    __tablename__ = "tfd_viagens_recorrentes"

    id: int | None = Field(default=None, primary_key=True)
    nome: str = Field(max_length=120, index=True)
    destino: str = Field(max_length=120, index=True)
    unidade: str = Field(default="", max_length=150)
    hora_saida: str = Field(default="05:00", max_length=5)
    hora_retorno: str = Field(default="", max_length=5)
    veiculo_id: int | None = Field(default=None, foreign_key="tfd_veiculos.id", index=True)
    motorista: str = Field(default="", max_length=120)
    motorista_id: int | None = Field(default=None, foreign_key="tfd_motoristas.id", index=True)
    departamento: str = Field(default="", max_length=120)
    finalidade: str = Field(default="consulta", max_length=30)
    ponto_saida: str = Field(default="Prefeitura Municipal de Guapé", max_length=150)
    observacoes: str = Field(default="", max_length=500)
    ativo: bool = Field(default=True, index=True)
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False)),
    )
    updated_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False))
    )


class ViagemRecorrentePaciente(SQLModel, table=True):
    """Pacientes pré-definidos de um modelo de viagem recorrente."""

    __tablename__ = "tfd_viagem_recorrente_pacientes"
    __table_args__ = (
        UniqueConstraint(
            "recorrente_id", "paciente_id", name="uq_tfd_recorrente_paciente"
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    recorrente_id: int = Field(foreign_key="tfd_viagens_recorrentes.id", index=True)
    paciente_id: int = Field(foreign_key="tfd_pacientes.id", index=True)
    tratamento: str = Field(default="", max_length=150)
    unidade: str = Field(default="", max_length=150)
    hora_consulta: str = Field(default="", max_length=5)
    observacoes: str = Field(default="", max_length=500)
    acompanhante: bool = Field(default=False)
    acompanhante_id: int | None = Field(
        default=None, foreign_key="tfd_pacientes.id", index=True
    )
    acompanhante_nome: str = Field(default="", max_length=150)
    acompanhante_cpf: str = Field(default="", max_length=14)


class ExameFila(SQLModel, table=True):
    __tablename__ = "tfd_exames_fila"

    id: int | None = Field(default=None, primary_key=True)
    paciente_id: int = Field(foreign_key="tfd_pacientes.id", index=True)
    exame: str = Field(sa_column=Column(Text, nullable=False, index=True))
    especialidade: str = Field(default="", max_length=80)
    # Filtros avançados e-SUS (mapeados de fila_todos.csv):
    # - tipo_fila = servico_tipo_nome (ex: ULTRASSONOGRAFIA, CONSULTAS ESPECIALIZADAS)
    # - codigo_procedimento = codigo_procedimento (ex: 0205020186)
    # - codigo_especialidade = CBO (ex: 225320) + nome_especialidade
    tipo_fila: str = Field(default="", max_length=80, index=True)
    fila_id: int | None = Field(default=None, foreign_key="tfd_tipos_fila.id", index=True)
    codigo_procedimento: str = Field(default="", max_length=20, index=True)
    codigo_especialidade: str = Field(default="", max_length=10, index=True)
    nome_especialidade: str = Field(default="", max_length=120)
    cid_codigo: str = Field(default="", max_length=10, index=True)
    cid_descricao: str = Field(default="", max_length=255)
    prioridade: str = Field(default="rotina", max_length=20)  # rotina|urgente
    justificativa_prioridade: str = Field(default="", max_length=500)
    status: str = Field(
        default="aguardando", max_length=20, index=True
    )  # aguardando|agendado|recepcionado|realizado|faltou|cancelado
    data_pedido: date = Field(sa_column=Column(Date, index=True))
    data_agendada: date | None = Field(default=None, sa_column=Column(Date, index=True))
    hora_agendada: str = Field(default="", max_length=5)
    medico_id: int | None = Field(default=None, index=True)
    unidade_saude_id: int | None = Field(default=None, index=True)
    # Snapshot do agendamento (médico + unidade no momento da marcação)
    medico_nome: str = Field(default="", max_length=150)
    medico_cpf: str = Field(default="", max_length=14)
    medico_cbo_codigo: str = Field(default="", max_length=10)
    medico_cbo_descricao: str = Field(default="", max_length=120)
    unidade_nome: str = Field(default="", max_length=150)
    unidade_cnes: str = Field(default="", max_length=20)
    unidade_endereco: str = Field(default="", max_length=200)
    unidade_numero: str = Field(default="", max_length=20)
    unidade_bairro: str = Field(default="", max_length=100)
    unidade_municipio: str = Field(default="", max_length=100)
    unidade_cep: str = Field(default="", max_length=10)
    # Soft delete: remoção da fila preserva histórico + timeline
    ativo: bool = Field(default=True, index=True)
    ignorar_fila_viagem: bool = Field(default=False, index=True)
    motivo_remocao: str = Field(default="", max_length=500)
    removido_em: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=False)))
    removido_por: str = Field(default="", max_length=120)
    destino: str = Field(default="", max_length=120)
    observacoes: str = Field(default="", max_length=500)
    instrucoes_transporte: str = Field(default="", max_length=500)
    justificativa: str = Field(default="", max_length=500)  # justificativa clínica do pedido
    resultado: str = Field(default="", max_length=2000)  # resultado/laudo do exame realizado
    recepcionado_em: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=False)))
    recepcionado_por: str = Field(default="", max_length=120)
    # Controle local do TFD: pedido em papel já recebido na sala do TFD
    # (independe do status na fila; controla PSF x TFD dos físicos).
    pedido_fisico_recebido_em: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=False)))
    pedido_fisico_recebido_por: str = Field(default="", max_length=120)
    criado_por: str = Field(default="", max_length=120)
    status_anterior: str = Field(default="", max_length=20)  # p/ estornar recepção
    public_token: str = Field(default="", max_length=64, index=True)
    codigo_curto: str = Field(default="", max_length=30, index=True)  # espelho legado do numero_pedido
    numero_pedido: str = Field(default="", max_length=30, index=True)  # identificador canônico do pedido
    # Código no formato antigo (ex.: SL-2611-165256), preservado apenas para
    # leitura de comprovantes/QR já impressos depois da padronização em SL-XXXXXX.
    codigo_legado: str = Field(default="", max_length=60, index=True)
    # Número da solicitação no sistema anterior (Vivver/e-SUS), quando importado.
    # Preserva a referência antiga (ex.: 88186) p/ localização e conferência das listas.
    codigo_solicitacao_origem: str = Field(default="", max_length=30, index=True)
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False)),
    )


class ExameObrigatorio(SQLModel, table=True):
    """Exame/pedido complementar obrigatório antes do agendamento do pedido principal.

    Liga dois pedidos do mesmo paciente em ``tfd_exames_fila``: o principal
    (``exame_principal_id`` — ex.: a consulta) e o complementar
    (``exame_obrigatorio_id`` — ex.: o exame de imagem/lab necessário).
    ``status_item`` é a marcação manual (pendente|realizado|ignorado);
    quando o pedido complementar está ``realizado``, vale como concluído
    mesmo sem marcação manual (ver services/exames_obrigatorios.py).
    """

    __tablename__ = "tfd_exames_obrigatorios"
    __table_args__ = (
        UniqueConstraint(
            "exame_principal_id",
            "exame_obrigatorio_id",
            name="uq_tfd_exames_obrigatorios_par",
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    exame_principal_id: int = Field(foreign_key="tfd_exames_fila.id", index=True)
    exame_obrigatorio_id: int = Field(foreign_key="tfd_exames_fila.id", index=True)
    paciente_id: int = Field(foreign_key="tfd_pacientes.id", index=True)
    status_item: str = Field(default="pendente", max_length=20, index=True)  # pendente|realizado|ignorado
    observacao: str = Field(default="", max_length=500)
    criado_por: str = Field(default="", max_length=120)
    atualizado_por: str = Field(default="", max_length=120)
    criado_em: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False)),
    )
    atualizado_em: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=False)))


# ---------- Catálogo dinâmico e-SUS (Tipos / Procedimentos / Especialidades) ----------
class TipoFila(SQLModel, table=True):
    __tablename__ = "tfd_tipos_fila"

    id: int | None = Field(default=None, primary_key=True)
    codigo: str = Field(default="", max_length=10, index=True)  # servico_tipo_id ex: 31
    nome: str = Field(max_length=80, index=True, unique=True)  # servico_tipo_nome ex: ULTRASSONOGRAFIA
    tipo_fila: str = Field(default="REGULACAO_GERAL", max_length=40, index=True)  # REGULACAO_GERAL, EXAME_LABORATORIAL, ALTA_COMPLEXIDADE
    ativo: bool = Field(default=True, index=True)

    # Regras dinâmicas de vinculação e organização do serviço
    cbos_permitidos: str = Field(default="", max_length=2000)  # JSON list ou CSV de CBOs autorizados
    exigir_cbo_estrito: bool = Field(default=False)  # Restringe estritamente aos CBOs liberados
    prefixos_sigtap: str = Field(default="", max_length=500)  # Prefixos SIGTAP associados (ex: "021102, 020501")
    excluir_prefixos_sigtap: str = Field(default="", max_length=500)  # Prefixos SIGTAP a excluir (ex: "0202")
    especialidade_padrao: str = Field(default="", max_length=120)  # Nome da especialidade médica sugerida
    cbo_padrao: str = Field(default="", max_length=10)  # Código CBO sugerido
    sinonimos: str = Field(default="", max_length=1000)  # Apelidos de busca e atalhos
    descricao_regras: str = Field(default="", max_length=1000)  # Descrição/orientação das regras
    # Sugestão de capacidade diária para filas de exame de sangue (aditivo).
    # Usada para pré-preencher a liberação de vagas no calendário.
    vagas_padrao_dia: int | None = Field(default=None)
    procedimentos_vinculados: str = Field(default="", max_length=4000)  # JSON/CSV de códigos de exames liberados explicitamente (inclui códigos locais sem SIGTAP)
    medicos_permitidos: str = Field(default="", max_length=2000)  # JSON/CSV de IDs de médicos liberados (vazio = todos)
    unidades_permitidas: str = Field(default="", max_length=2000)  # JSON/CSV de IDs de unidades liberadas (vazio = todas)


class ProcedimentoCatalogo(SQLModel, table=True):
    __tablename__ = "tfd_procedimentos"

    id: int | None = Field(default=None, primary_key=True)
    codigo: str = Field(max_length=20, index=True)  # codigo_procedimento ex: 0205020186
    nome: str = Field(sa_column=Column(Text, nullable=False, index=True))  # nome_procedimento
    tipo_fila: str = Field(default="", max_length=80, index=True)
    fila_id: int | None = Field(default=None, foreign_key="tfd_tipos_fila.id", index=True)  # servico_tipo_nome
    codigo_especialidade: str = Field(default="", max_length=10, index=True)  # CBO padrão
    nome_especialidade: str = Field(default="", max_length=120)
    codigo_curto: str = Field(default="", max_length=12, index=True)
    sem_codigo_especifico: bool = Field(default=False, index=True)
    codigo_faturamento_sigtap: str = Field(default="", max_length=20, index=True)
    ativo: bool = Field(default=True, index=True)


class Especialidade(SQLModel, table=True):
    __tablename__ = "tfd_especialidades"

    id: int | None = Field(default=None, primary_key=True)
    codigo_cbo: str = Field(default="", max_length=10, index=True)  # ex: 225320
    nome: str = Field(max_length=120, index=True)  # ex: Médico em radiologia e diagnóstico por imagem
    ativo: bool = Field(default=True, index=True)
    # Tipo de profissional distinto que compartilha o CBO de outra especialidade
    # mas tem fila própria (ex.: Neuropediatra com CBO 225124 de Pediatria).
    tipo_profissional_distinto: bool = Field(default=False, index=True)


class Faturamento(SQLModel, table=True):
    __tablename__ = "tfd_faturamento"
    __table_args__ = (UniqueConstraint("viagem_id", "paciente_id", "codigo_sigtap", name="uq_tfd_faturamento_viagem_pac_cod"),)

    id: int | None = Field(default=None, primary_key=True)
    viagem_id: int | None = Field(default=None, foreign_key="tfd_viagens.id", index=True)
    paciente_id: int = Field(foreign_key="tfd_pacientes.id", index=True)
    procedimento: str = Field(sa_column=Column(Text, nullable=False))  # nome SIGTAP
    codigo_sigtap: str = Field(default="", max_length=20, index=True)
    competencia: str = Field(max_length=7, index=True)  # AAAA-MM
    quantidade: int = Field(default=1)
    valor: float = Field(default=0, sa_column=Column(Numeric(12, 2)))
    tipo: str = Field(default="BPA", max_length=10)  # BPA | APAC
    status: str = Field(
        default="pendente", max_length=20, index=True
    )  # pendente|aprovado|rejeitado
    observacoes: str = Field(default="", max_length=500)
    criado_por: str = Field(default="", max_length=120)
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False)),
    )


class PacienteHistorico(SQLModel, table=True):
    """Histórico clínico/cadastral do prontuário do paciente (baixas por óbito, mudança de município, etc.)."""

    __tablename__ = "tfd_pacientes_historico"

    id: int | None = Field(default=None, primary_key=True)
    paciente_id: int = Field(foreign_key="tfd_pacientes.id", index=True)
    tipo_evento: str = Field(max_length=60, index=True)  # OBITO_PEC | MUDANCA_MUNICIPIO_PEC | BAIXA_FILA
    motivo: str = Field(default="", max_length=500)
    descricao: str = Field(default="", max_length=1000)
    origem: str = Field(default="e-SUS PEC", max_length=100)
    exames_baixados_qtd: int = Field(default=0)
    exames_baixados_ids: str = Field(default="", max_length=500)
    registrado_por: str = Field(default="Sincronização Automática e-SUS PEC", max_length=120)
    registrado_em: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False), index=True),
    )
