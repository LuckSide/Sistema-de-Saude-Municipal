from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Column, Date, DateTime, LargeBinary, Numeric, Text, UniqueConstraint
from sqlmodel import Field, SQLModel

STATUS_FILA = ("na_fila", "agendado", "cancelado")
STATUS_MESTRE = ("agendado", "coletado", "realizado", "cancelado")
STATUS_AUDIT = (
    "pendente_conferencia",
    "aprovado",
    "divergente",
    "aguardando_autorizacao_sec",
)


class Laboratorio(SQLModel, table=True):
    __tablename__ = "lab_laboratorios"

    id: int | None = Field(default=None, primary_key=True)
    nome: str = Field(max_length=120, unique=True, index=True)
    ativo: bool = Field(default=True, index=True)
    responsavel_tecnico: str = Field(default="", max_length=120)
    # RT para o REL/RNDS (aditivo): CNS alimenta o performer
    # `lotacaoProfissional` (BRLotacaoProfissional-1.0); conselho segue o MI
    # do REL (CRM/CRF/CRBM/CRBIO/CRQ + UF + número).
    responsavel_tecnico_cns: str = Field(default="", max_length=15)
    responsavel_tecnico_conselho_tipo: str = Field(default="", max_length=10)
    responsavel_tecnico_conselho_uf: str = Field(default="", max_length=2)
    responsavel_tecnico_conselho_numero: str = Field(default="", max_length=30)
    horario_funcionamento: str = Field(default="", max_length=120)
    # Dias da semana em que o laboratório atende, no formato "0,1,2,3,4"
    # (0=segunda ... 6=domingo). Aditivo: o padrão histórico é seg-sex.
    dias_funcionamento_semana: str = Field(default="0,1,2,3,4", max_length=30)
    cnpj: str = Field(default="", max_length=18)
    cnes: str = Field(default="", max_length=10)
    telefone: str = Field(default="", max_length=25)
    endereco: str = Field(default="", max_length=200)


class VagaLab(SQLModel, table=True):
    __tablename__ = "lab_vagas"
    __table_args__ = (UniqueConstraint("laboratorio_id", "data", name="uq_lab_vaga_lab_data"),)

    id: int | None = Field(default=None, primary_key=True)
    laboratorio_id: int = Field(foreign_key="lab_laboratorios.id", index=True)
    data: date = Field(sa_column=Column(Date, index=True))
    vagas_totais: int = Field(default=0)
    vagas_ocupadas: int = Field(default=0)
    tipo_servico: str = Field(default="rotina", max_length=50, index=True)
    # Separação operacional das cotas: agendamento direto x fila de rotina.
    # vagas_totais/vagas_ocupadas permanecem como agregado para compatibilidade.
    vagas_diretas_totais: int = Field(default=0)
    vagas_diretas_ocupadas: int = Field(default=0)
    vagas_fila_totais: int = Field(default=0)
    vagas_fila_ocupadas: int = Field(default=0)
    # Tipo de marcação direta/verba para o qual a cota do dia foi liberada.
    # Nulo mantém o comportamento legado: a vaga aceita qualquer tipo direto.
    tipo_marcacao_direta_id: int | None = Field(
        default=None, foreign_key="lab_tipos_marcacao_direta.id", index=True
    )
    # Cotas diretas por tipo de marcação no mesmo dia: JSON
    # {"<tipo_id>": {"totais": N, "ocupadas": M}, "": {...legado...}}.
    # Cada tipo consome somente a própria cota; os campos agregados
    # vagas_diretas_totais/ocupadas são a soma das entradas (compatibilidade).
    vagas_diretas_por_tipo_json: str = Field(default="{}")


class LabVagaFila(SQLModel, table=True):
    """Cota diária de vagas por laboratório + tipo de fila de exame de sangue.

    Tabela aditiva: convive com ``VagaLab`` (cotas de marcação direta/fila
    legada). Quando existe uma linha para ``laboratorio_id + data +
    tipo_fila_id``, ela é a fonte de verdade da capacidade daquela fila no dia.
    Sem linha, o motor mantém o comportamento anterior (cota única da fila em
    ``VagaLab``), garantindo compatibilidade retroativa.
    """

    __tablename__ = "lab_vagas_fila"
    __table_args__ = (
        UniqueConstraint(
            "laboratorio_id",
            "data",
            "tipo_fila_id",
            name="uq_lab_vaga_fila_lab_data_tipo",
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    laboratorio_id: int = Field(foreign_key="lab_laboratorios.id", index=True)
    tipo_fila_id: int = Field(foreign_key="tfd_tipos_fila.id", index=True)
    tipo_fila_nome: str = Field(default="", max_length=80)
    data: date = Field(sa_column=Column(Date, index=True))
    vagas_totais: int = Field(default=0)
    vagas_ocupadas: int = Field(default=0)
    criado_por: str = Field(default="", max_length=120)
    created_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )
    updated_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )


class LabFeriadoBloqueio(SQLModel, table=True):
    """Cadastro de feriados e bloqueios na agenda laboratorial."""

    __tablename__ = "lab_feriados_bloqueios"

    id: int | None = Field(default=None, primary_key=True)
    data: date = Field(sa_column=Column(Date, nullable=False, index=True))
    descricao: str = Field(default="", max_length=150)
    bloquear_agendamento: bool = Field(default=True)
    laboratorio_id: int | None = Field(default=None, foreign_key="lab_laboratorios.id", index=True)
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False)),
    )


class FilaPsf(SQLModel, table=True):
    __tablename__ = "lab_fila_psf"

    id: int | None = Field(default=None, primary_key=True)
    codigo_solicitacao: str = Field(default="", max_length=30, index=True)
    paciente_id: int = Field(foreign_key="tfd_pacientes.id", index=True)
    especialidade: str = Field(default="", max_length=120, index=True)
    unidade_psf: str = Field(default="", max_length=120, index=True)
    medico_solicitante: str = Field(default="", max_length=120)
    # Snapshot do CBO do médico requisitante no momento do lançamento (aditivo).
    medico_cbo_codigo: str = Field(default="", max_length=10)
    medico_cbo_descricao: str = Field(default="", max_length=120)
    data_solicitacao: date = Field(sa_column=Column(Date, index=True))
    data_pedido: date | None = Field(default=None, sa_column=Column(Date, index=True))
    status: str = Field(default="na_fila", max_length=20, index=True)
    prioridade: str = Field(default="rotina", max_length=20, index=True)  # urgente | alta | rotina
    justificativa: str = Field(default="", max_length=500)
    observacoes: str = Field(default="", max_length=500)
    # Motivo formal do cancelamento/remoção (aditivo; preserva observacoes legadas).
    motivo_cancelamento: str = Field(default="", max_length=500)
    sigtap_ids_json: str = Field(default="[]")
    lote_id: int | None = Field(default=None, foreign_key="lab_lotes_liberacao.id", index=True)
    fila_id: int | None = Field(default=None, foreign_key="tfd_tipos_fila.id", index=True)
    tipo_fila: str = Field(default="", max_length=80, index=True)
    unidade_saude_id: int | None = Field(default=None, index=True)
    data_agendada: date | None = Field(default=None, sa_column=Column(Date, index=True))
    hora_agendada: str = Field(default="", max_length=10)
    criado_por: str = Field(default="", max_length=120)
    public_token: str = Field(default="", max_length=64, index=True)


class SolicitacaoMestre(SQLModel, table=True):
    __tablename__ = "lab_solic_mestre"

    id: int | None = Field(default=None, primary_key=True)
    codigo_solicitacao: str = Field(default="", max_length=30, index=True)
    public_token: str = Field(default="", max_length=64, index=True)
    paciente_id: int = Field(foreign_key="tfd_pacientes.id", index=True)
    data_agendada: date = Field(sa_column=Column(Date, index=True))
    laboratorio_id: int = Field(foreign_key="lab_laboratorios.id", index=True)
    contrato_id: int | None = Field(default=None, foreign_key="lab_contratos.id", index=True)
    status: str = Field(default="agendado", max_length=40, index=True)
    agendado_por: str = Field(default="", max_length=120)
    origem_fila_id: int | None = Field(default=None, foreign_key="lab_fila_psf.id", index=True)
    lote_id: int | None = Field(default=None, foreign_key="lab_lotes_liberacao.id", index=True)
    status_auditoria: str = Field(
        default="pendente_conferencia", max_length=40, index=True
    )
    observacao_laboratorio: str = Field(default="", max_length=500)
    medico_id: int | None = Field(default=None, index=True)
    medico_solicitante: str = Field(default="", max_length=150)
    # Snapshot do CBO do médico requisitante no momento do pedido (aditivo).
    medico_cbo_codigo: str = Field(default="", max_length=10)
    medico_cbo_descricao: str = Field(default="", max_length=120)
    unidade_saude_id: int | None = Field(default=None, index=True)
    unidade_psf: str = Field(default="", max_length=150)
    # Snapshot do ACS do cadastro vigente (e-SUS/PEC) no momento da marcação.
    acs_nome: str = Field(default="", max_length=150)
    justificativa: str = Field(default="", max_length=500)
    instrucoes_transporte: str = Field(default="", max_length=500)
    hora_agendada: str = Field(default="07:00", max_length=10)
    # Tipo configurável de marcação direta (CAPS, Secretaria, Pré-natal...).
    # Fica nulo em agendamentos originados da fila/lote (sem verba direta).
    tipo_marcacao_direta_id: int | None = Field(
        default=None, foreign_key="lab_tipos_marcacao_direta.id", index=True
    )
    coletado_em: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False))
    )
    coletado_por: str = Field(default="", max_length=120)
    # --- REL/RNDS (aditivo, IG REL v1.0.0) ---
    # Suspeita diagnóstica codificada (Condition.code, BRCID10): o REL só
    # admite os CIDs da VS BRTerminologiaSuspeitaDiagnostica (arboviroses etc.).
    cid_suspeita_codigo: str = Field(default="", max_length=10)
    cid_suspeita_descricao: str = Field(default="", max_length=200)
    # Data/hora de liberação do resultado -> Observation.issued.
    resultado_em: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False))
    )
    laudo_arquivo_id: int | None = Field(default=None, index=True)
    # Snapshot dos dados do laboratório no momento da emissão do pedido (imutável após edição do cadastro)
    laboratorio_nome_snapshot: str = Field(default="", max_length=120)
    laboratorio_responsavel_snapshot: str = Field(default="", max_length=120)
    laboratorio_horario_snapshot: str = Field(default="", max_length=120)
    laboratorio_cnpj_snapshot: str = Field(default="", max_length=18)
    laboratorio_cnes_snapshot: str = Field(default="", max_length=10)
    laboratorio_telefone_snapshot: str = Field(default="", max_length=25)
    laboratorio_endereco_snapshot: str = Field(default="", max_length=200)


class ItemSolic(SQLModel, table=True):
    __tablename__ = "lab_solic_itens"

    id: int | None = Field(default=None, primary_key=True)
    solicitacao_id: int = Field(foreign_key="lab_solic_mestre.id", index=True)
    sigtap_id: int = Field(foreign_key="sigtap_procedimentos.id", index=True)
    contrato_id: int | None = Field(default=None, foreign_key="lab_contratos.id", index=True)
    quantidade: int = Field(default=1)
    valor_unitario_aplicado: float = Field(default=0.0)
    origem_preco: str = Field(default="sigtap_padrao", max_length=30)
    status_auditoria: str = Field(
        default="pendente_conferencia", max_length=40, index=True
    )
    observacao: str = Field(default="", max_length=500)
    # --- REL/RNDS: resultado estruturado (aditivo, IG REL v1.0.0) ---
    # tipo: "quantitativo" (valueQuantity) | "qualitativo" (valueCodeableConcept)
    resultado_tipo: str = Field(default="", max_length=20)
    resultado_quantidade: float | None = Field(default=None)
    resultado_unidade: str = Field(default="", max_length=50)
    resultado_qualitativo_sistema: str = Field(
        default="http://www.saude.gov.br/fhir/r4/CodeSystem/BRResultadoQualitativoExame",
        max_length=200,
    )
    resultado_qualitativo_codigo: str = Field(default="", max_length=20)
    # Interpretação (obrigatória no REL quando o resultado é quantitativo — RN2)
    interpretacao_sistema: str = Field(
        default="http://www.saude.gov.br/fhir/r4/CodeSystem/BRResultadoQualitativoExame",
        max_length=200,
    )
    interpretacao_codigo: str = Field(default="", max_length=20)
    metodo_analise: str = Field(default="", max_length=500)
    faixa_referencia: str = Field(default="", max_length=500)
    # Amostra biológica (Specimen.type): sistema GAL ou HL7 v2-0487
    tipo_amostra_sistema: str = Field(
        default="http://www.saude.gov.br/fhir/r4/CodeSystem/BRTipoAmostraGAL",
        max_length=200,
    )
    tipo_amostra_codigo: str = Field(default="", max_length=40)
    # Patógeno (extensão BRPatogeno, opcional)
    patogeno_codigo: str = Field(default="", max_length=20)


class LabPedidoAjuste(SQLModel, table=True):
    __tablename__ = "lab_pedidos_ajuste"

    id: int | None = Field(default=None, primary_key=True)
    solicitacao_id: int = Field(foreign_key="lab_solic_mestre.id", index=True)
    laboratorio_id: int = Field(foreign_key="lab_laboratorios.id", index=True)
    tipo_ajuste: str = Field(default="modificacao_exames", max_length=50)
    justificativa: str = Field(max_length=1000)
    itens_propostos: str = Field(default="[]")
    status: str = Field(default="pendente", max_length=20, index=True)
    solicitado_por: str = Field(default="", max_length=120)
    resposta_secretaria: str = Field(default="", max_length=1000)
    analisado_por: str = Field(default="", max_length=120)
    created_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )
    analisado_em: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False))
    )


class LabOrcamentoMensal(SQLModel, table=True):
    __tablename__ = "lab_orcamentos_mensais"
    __table_args__ = (UniqueConstraint("competencia", name="uq_lab_orcamento_competencia"),)

    id: int | None = Field(default=None, primary_key=True)
    competencia: str = Field(max_length=7, index=True)  # Ex.: "2026-11" (AAAA-MM)
    teto_mensal: float = Field(default=0.0)
    valor_consumido: float = Field(default=0.0)
    observacoes: str = Field(default="", max_length=500)
    atualizado_por: str = Field(default="", max_length=120)
    created_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )
    updated_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )


class LabOrcamentoFila(SQLModel, table=True):
    """Teto mensal independente por tipo de fila de exame de sangue.

    Aditivo e opcional: quando existe uma linha para ``competencia +
    tipo_fila_id``, o cálculo de saldo e a liberação usam esse teto isolado.
    Sem linha, o sistema continua aplicando o teto compartilhado legado de
    ``LabOrcamentoMensal`` (compatibilidade retroativa).
    """

    __tablename__ = "lab_orcamentos_fila"
    __table_args__ = (
        UniqueConstraint(
            "competencia",
            "tipo_fila_id",
            name="uq_lab_orcamento_fila_competencia_tipo",
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    competencia: str = Field(max_length=7, index=True)  # AAAA-MM
    tipo_fila_id: int = Field(foreign_key="tfd_tipos_fila.id", index=True)
    tipo_fila_nome: str = Field(default="", max_length=80)
    teto_mensal: Decimal = Field(
        default=Decimal("0.00"), sa_column=Column(Numeric(12, 2), nullable=False)
    )
    valor_consumido: Decimal = Field(
        default=Decimal("0.00"), sa_column=Column(Numeric(12, 2), nullable=False)
    )
    observacoes: str = Field(default="", max_length=500)
    atualizado_por: str = Field(default="", max_length=120)
    created_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )
    updated_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )


class LabTipoMarcacaoDireta(SQLModel, table=True):
    """Tipo configurável de marcação direta com verba mensal própria.

    O limite padrão é aplicado automaticamente em todos os meses; ajustes
    pontuais por competência ficam em ``LabTipoMarcacaoLimite``.
    """

    __tablename__ = "lab_tipos_marcacao_direta"

    id: int | None = Field(default=None, primary_key=True)
    nome: str = Field(max_length=120, index=True)
    codigo: str = Field(max_length=40, unique=True, index=True)
    # Sem FK física: mantém o módulo laboratorial independente de cadastros.
    unidade_saude_id: int | None = Field(default=None, index=True)
    limite_padrao_mensal: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(12, 2), nullable=True)
    )
    observacoes: str = Field(default="", max_length=500)
    ativo: bool = Field(default=True, index=True)
    created_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )
    updated_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )


class LabTipoMarcacaoLaboratorio(SQLModel, table=True):
    """Matriz de restrição/preço-teto entre tipo de marcação e laboratório.

    Se existir ao menos uma linha com ``permitido=True`` para o tipo, apenas
    esses laboratórios podem atender a marcação. Sem linhas, mantém-se o
    comportamento legado (todos os laboratórios ativos permitidos).
    """

    __tablename__ = "lab_tipos_marcacao_laboratorios"
    __table_args__ = (
        UniqueConstraint(
            "tipo_marcacao_id", "laboratorio_id", name="uq_lab_tipo_marcacao_laboratorio"
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    tipo_marcacao_id: int = Field(
        foreign_key="lab_tipos_marcacao_direta.id", index=True
    )
    laboratorio_id: int = Field(foreign_key="lab_laboratorios.id", index=True)
    permitido: bool = Field(default=True, index=True)
    limite_mensal_padrao: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(12, 2), nullable=True)
    )
    created_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )


class LabTipoMarcacaoLimite(SQLModel, table=True):
    """Ajuste de teto por competência (AAAA-MM).

    ``laboratorio_id`` nulo = teto do tipo; preenchido = teto específico
    daquele prestador/laboratório para o tipo.
    """

    __tablename__ = "lab_tipos_marcacao_limites"
    __table_args__ = (
        UniqueConstraint(
            "tipo_marcacao_id",
            "laboratorio_id",
            "competencia",
            name="uq_lab_tipo_marcacao_limite_competencia",
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    tipo_marcacao_id: int = Field(
        foreign_key="lab_tipos_marcacao_direta.id", index=True
    )
    laboratorio_id: int | None = Field(
        default=None, foreign_key="lab_laboratorios.id", index=True
    )
    competencia: str = Field(max_length=7, index=True)
    limite_mensal: Decimal = Field(
        default=Decimal("0.00"), sa_column=Column(Numeric(12, 2), nullable=False)
    )
    atualizado_por: str = Field(default="", max_length=120)
    updated_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )


class LabAlertaLimite(SQLModel, table=True):
    """Registro idempotente do alerta de teto atingido, vinculado ao ticket."""

    __tablename__ = "lab_alertas_limite"
    __table_args__ = (UniqueConstraint("chave", name="uq_lab_alerta_limite_chave"),)

    id: int | None = Field(default=None, primary_key=True)
    chave: str = Field(max_length=160, index=True)
    tipo_marcacao_id: int = Field(
        foreign_key="lab_tipos_marcacao_direta.id", index=True
    )
    laboratorio_id: int | None = Field(
        default=None, foreign_key="lab_laboratorios.id", index=True
    )
    competencia: str = Field(max_length=7, index=True)
    escopo: str = Field(default="tipo", max_length=20)  # tipo | laboratorio
    valor_limite: Decimal = Field(
        default=Decimal("0.00"), sa_column=Column(Numeric(12, 2), nullable=False)
    )
    valor_consumido: Decimal = Field(
        default=Decimal("0.00"), sa_column=Column(Numeric(12, 2), nullable=False)
    )
    # Sem FK física para o módulo de suporte (evita dependência circular).
    ticket_id: int | None = Field(default=None, index=True)
    created_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )


class LabLoteLiberacao(SQLModel, table=True):
    __tablename__ = "lab_lotes_liberacao"

    id: int | None = Field(default=None, primary_key=True)
    codigo_lote: str = Field(max_length=32, unique=True, index=True)  # Ex.: "LOTE-202611-0001"
    orcamento_id: int | None = Field(default=None, foreign_key="lab_orcamentos_mensais.id", index=True)
    competencia: str = Field(max_length=7, index=True)
    fila_id: int | None = Field(default=None, foreign_key="tfd_tipos_fila.id", index=True)
    tipo_fila: str = Field(default="", max_length=80, index=True)
    laboratorio_id: int = Field(foreign_key="lab_laboratorios.id", index=True)
    laboratorio_nome: str = Field(default="", max_length=120)

    valor_solicitado: float = Field(default=0.0)
    valor_consumido: float = Field(default=0.0)
    qtd_pacientes: int = Field(default=0)
    qtd_exames: int = Field(default=0)

    datas_alocacao_json: str = Field(default="[]")
    status: str = Field(default="consolidado", max_length=20, index=True)  # consolidado | cancelado
    observacoes: str = Field(default="", max_length=500)

    arquivo_comprovantes_nome: str = Field(default="", max_length=200)
    arquivo_comprovantes_sha256: str = Field(default="", max_length=64)
    arquivo_excel_nome: str = Field(default="", max_length=200)
    arquivo_excel_sha256: str = Field(default="", max_length=64)

    criado_por: str = Field(default="", max_length=120)
    created_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )


class LabLoteItem(SQLModel, table=True):
    __tablename__ = "lab_lote_itens"
    __table_args__ = (
        UniqueConstraint("fila_psf_id", name="uq_lab_lote_item_fila_psf"),
        UniqueConstraint("solicitacao_mestre_id", name="uq_lab_lote_item_solic_mestre"),
    )

    id: int | None = Field(default=None, primary_key=True)
    lote_id: int = Field(foreign_key="lab_lotes_liberacao.id", index=True)
    fila_psf_id: int = Field(foreign_key="lab_fila_psf.id", index=True)
    solicitacao_mestre_id: int = Field(foreign_key="lab_solic_mestre.id", index=True)
    paciente_id: int = Field(foreign_key="tfd_pacientes.id", index=True)
    paciente_nome: str = Field(default="", max_length=150)
    paciente_cpf: str = Field(default="", max_length=20)
    paciente_prontuario: str = Field(default="", max_length=30)

    data_agendada: date = Field(sa_column=Column(Date, index=True))
    ordem_selecao: int = Field(default=1)
    prioridade_fila: str = Field(default="rotina", max_length=20)
    valor_consumido: float = Field(default=0.0)
    exames_snapshot_json: str = Field(default="[]")


class LabLoteArtefato(SQLModel, table=True):
    __tablename__ = "lab_lote_artefatos"
    __table_args__ = (UniqueConstraint("lote_id", "tipo", name="uq_lab_lote_artefato_tipo"),)

    id: int | None = Field(default=None, primary_key=True)
    lote_id: int = Field(foreign_key="lab_lotes_liberacao.id", index=True)
    tipo: str = Field(max_length=30, index=True)  # comprovantes_zip | relatorio_xlsx
    nome_arquivo: str = Field(max_length=200)
    mime_type: str = Field(max_length=120)
    tamanho_bytes: int = Field(default=0)
    sha256: str = Field(default="", max_length=64)
    conteudo: bytes = Field(sa_column=Column(LargeBinary, nullable=False))
    created_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )


class LabContrato(SQLModel, table=True):
    """Contrato formal celebrado entre o Município e o Laboratório Credenciado."""
    __tablename__ = "lab_contratos"

    id: int | None = Field(default=None, primary_key=True)
    laboratorio_id: int = Field(foreign_key="lab_laboratorios.id", index=True)
    numero_contrato: str = Field(max_length=50, unique=True, index=True)  # Ex: "CONT-2026/014"
    processo_licitatorio: str = Field(default="", max_length=50)         # Ex: "PREGAO-008/2026"
    objeto: str = Field(default="", max_length=500)

    # Vigência
    data_inicio: date = Field(sa_column=Column(Date, index=True))
    data_fim: date = Field(sa_column=Column(Date, index=True))

    # Tetos Financeiros e Físicos
    valor_total_contrato: float = Field(default=0.0)      # Verba anual pactuada (base do limite mensal)
    valor_mensal_teto: float = Field(default=0.0)         # Teto mensal (automático = verba anual / 12)
    # Como o limite mensal foi definido: "anual" (divide a verba anual por 12)
    # ou "mensal" (valor informado diretamente para cada laboratório).
    base_limite_mensal: str = Field(default="mensal", max_length=10)
    valor_total_gasto: float = Field(default=0.0)         # Acumulado global histórico consumido
    cota_exames_mensal: int = Field(default=0)            # Cota física de exames (0 = sem limite físico)

    # Estado e Governança
    status: str = Field(default="ativo", max_length=20, index=True)  # ativo | suspenso | encerrado
    gestor_contrato: str = Field(default="", max_length=120)
    observacoes: str = Field(default="", max_length=500)

    created_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )
    updated_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )


class LabContratoPrecoCustomizado(SQLModel, table=True):
    """Sobrescrita de valor de procedimento para um contrato específico (Tabela Municipal Customizada)."""
    __tablename__ = "lab_contratos_precos"
    __table_args__ = (
        UniqueConstraint("contrato_id", "sigtap_id", name="uq_lab_contrato_proc_preco"),
    )

    id: int | None = Field(default=None, primary_key=True)
    contrato_id: int = Field(foreign_key="lab_contratos.id", index=True)
    sigtap_id: int = Field(foreign_key="sigtap_procedimentos.id", index=True)
    codigo_sigtap: str = Field(max_length=20, index=True)

    # Valor pactuado que sobrepõe a tabela federal SIGTAP
    valor_customizado: float = Field(default=0.0)
    vigencia_inicio: date = Field(sa_column=Column(Date))
    vigencia_fim: date | None = Field(default=None, sa_column=Column(Date, nullable=True))
    ativo: bool = Field(default=True, index=True)
    justificativa: str = Field(default="", max_length=255)

    created_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )


class LabFPOCompetencia(SQLModel, table=True):
    """Ficha de Programação Orçamentária (FPO) mensal pactuada por prestador/CNES."""
    __tablename__ = "lab_fpo_competencias"
    __table_args__ = (
        UniqueConstraint("laboratorio_id", "competencia", name="uq_lab_fpo_lab_competencia"),
    )

    id: int | None = Field(default=None, primary_key=True)
    laboratorio_id: int = Field(foreign_key="lab_laboratorios.id", index=True)
    contrato_id: int | None = Field(default=None, foreign_key="lab_contratos.id", index=True)
    competencia: str = Field(max_length=7, index=True)  # "AAAA-MM"
    cnes_prestador: str = Field(default="", max_length=20)
    numero_fpo: str = Field(default="", max_length=50)

    # Tetos Físicos e Orçamentários da Programação
    teto_fisico_programado: int = Field(default=0)
    teto_financeiro_programado: float = Field(default=0.0)
    total_fisico_executado: int = Field(default=0)
    total_financeiro_executado: float = Field(default=0.0)

    status: str = Field(default="programada", max_length=20, index=True)  # programada | consolidada | exportada_sia
    exportado_em: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=False)))
    criado_por: str = Field(default="", max_length=120)
    created_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )


class LabFPOItem(SQLModel, table=True):
    """Itens programados na FPO detalhados por procedimento SIGTAP."""
    __tablename__ = "lab_fpo_itens"
    __table_args__ = (
        UniqueConstraint("fpo_id", "sigtap_id", name="uq_lab_fpo_item_proc"),
    )

    id: int | None = Field(default=None, primary_key=True)
    fpo_id: int = Field(foreign_key="lab_fpo_competencias.id", index=True)
    sigtap_id: int = Field(foreign_key="sigtap_procedimentos.id", index=True)
    codigo_procedimento: str = Field(max_length=20, index=True)
    descricao_procedimento: str = Field(default="", max_length=255)

    quantidade_orcada: int = Field(default=0)
    valor_orcado: float = Field(default=0.0)
    quantidade_aprovada: int = Field(default=0)
    valor_aprovado: float = Field(default=0.0)


class LabFechamentoFaturamento(SQLModel, table=True):
    """Fechamento mensal da produção para faturamento com trava de liberação da Secretaria."""
    __tablename__ = "lab_faturamento_fechamentos"
    __table_args__ = (
        UniqueConstraint("laboratorio_id", "competencia", name="uq_lab_fat_fechamento_lab_comp"),
    )

    id: int | None = Field(default=None, primary_key=True)
    laboratorio_id: int = Field(foreign_key="lab_laboratorios.id", index=True)
    contrato_id: int | None = Field(default=None, foreign_key="lab_contratos.id", index=True)
    competencia: str = Field(max_length=7, index=True)  # "AAAA-MM"

    # Consolidado da Produção
    qtd_solicitacoes: int = Field(default=0)
    qtd_exames: int = Field(default=0)
    valor_total_apurado: float = Field(default=0.0)
    valor_total_glosado: float = Field(default=0.0)
    valor_total_aprovado: float = Field(default=0.0)

    # Trava de Liberação e Governança da Secretaria de Saúde
    status: str = Field(default="em_apuracao", max_length=30, index=True)  # em_apuracao | aguardando_aprovacao | aprovado_secretaria | fechado
    liberado_visualizacao_lab: bool = Field(default=False, index=True)     # TRAVA DE VISIBILIDADE DO PORTAL
    aprovado_por: str = Field(default="", max_length=120)
    aprovado_em: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=False)))
    parecer_secretaria: str = Field(default="", max_length=1000)

    # Congelamento no ato da aprovação/liberação: a partir daí o relatório
    # oficial usa somente este snapshot (ids de solicitações/itens e valores),
    # não muda mais com novos laudos do mês. Pedidos concluídos depois são
    # carregados para a competência seguinte ainda não congelada.
    congelado_em: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=False)))
    solicitacoes_snapshot_json: str = Field(default="[]", sa_column=Column(Text, default="[]"))
    itens_snapshot_json: str = Field(default="[]", sa_column=Column(Text, default="[]"))

    created_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )
    updated_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )


# ==============================================================================
# CONFERÊNCIA AUTOMATIZADA DE LAUDOS VIA PDF (SUBAGENTE 2)
# ==============================================================================

class LabResultadoArquivo(SQLModel, table=True):
    """Armazenamento seguro de arquivos de laudos de exames enviados pelo laboratório."""
    __tablename__ = "lab_resultado_arquivos"

    id: int | None = Field(default=None, primary_key=True)
    solicitacao_id: int = Field(foreign_key="lab_solic_mestre.id", index=True)
    paciente_id: int = Field(foreign_key="tfd_pacientes.id", index=True)
    laboratorio_id: int = Field(foreign_key="lab_laboratorios.id", index=True)

    nome_arquivo_original: str = Field(max_length=255)
    nome_arquivo_sistema: str = Field(max_length=255)
    caminho_storage: str = Field(default="", max_length=500)
    sha256_hash: str = Field(max_length=64, index=True)
    tamanho_bytes: int = Field(default=0)
    mime_type: str = Field(default="application/pdf", max_length=100)
    texto_extraido: str | None = Field(default=None)
    # Lista JSON com nome/tamanho/hash de cada PDF recebido antes da unificação.
    arquivos_originais_json: str = Field(default="[]")

    enviado_por: str = Field(default="", max_length=120)
    enviado_em: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False), index=True)
    )
    ativo: bool = Field(default=True, index=True)

    # --- Compressão interna sem perda (laudos sempre preservam conteúdo) ---
    # sha256_hash e arquivos_originais_json são identidade imutável do envio
    # original (deduplicação); sha256_arquivo_atual é o binário armazenado.
    status_compressao: str = Field(default="PENDENTE", max_length=20, index=True)
    compressao_run_id: int | None = Field(default=None, index=True)
    compressao_iniciada_em: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False), default=None)
    )
    compressao_tentativas: int = Field(default=0)
    compressao_duracao_ms: int = Field(default=0)
    compressao_versao: str = Field(default="", max_length=20)
    compressao_motivo: str = Field(default="", max_length=255)
    compressao_erro: str = Field(default="", max_length=1000)
    comprimido_em: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False), default=None)
    )
    sha256_arquivo_atual: str = Field(default="", max_length=64)
    tamanho_original_bytes: int = Field(default=0)


class LabConferenciaAutomatica(SQLModel, table=True):
    """Registro auditável do match de dados do paciente e cruzamento de exames no PDF."""
    __tablename__ = "lab_conferencias_automaticas"

    id: int | None = Field(default=None, primary_key=True)
    solicitacao_id: int = Field(foreign_key="lab_solic_mestre.id", index=True)
    arquivo_id: int = Field(foreign_key="lab_resultado_arquivos.id", index=True)

    match_paciente_ok: bool = Field(default=False, index=True)
    paciente_criterio_match: str = Field(default="", max_length=200)
    dados_paciente_encontrados_json: str = Field(default="{}")

    # "aprovado_automatico" | "inconsistente" | "revisado_secretaria" | "rejeitado_secretaria"
    status_conferencia: str = Field(default="inconsistente", max_length=50, index=True)

    # Detalhamento de exames em formato JSON
    exames_solicitados_json: str = Field(default="[]")
    exames_encontrados_json: str = Field(default="[]")
    exames_faltantes_json: str = Field(default="[]")
    exames_adicionais_json: str = Field(default="[]")

    total_solicitados: int = Field(default=0)
    total_encontrados: int = Field(default=0)
    total_faltantes: int = Field(default=0)
    total_adicionais: int = Field(default=0)
    score_confianca: float = Field(default=0.0)

    executado_em: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )


class LabInconsistenciaJustificativa(SQLModel, table=True):
    """Justificativa submetida pelo laboratório em caso de divergência e fluxo de aprovação da Secretaria."""
    __tablename__ = "lab_inconsistencias_justificativas"

    id: int | None = Field(default=None, primary_key=True)
    solicitacao_id: int = Field(foreign_key="lab_solic_mestre.id", index=True)
    conferencia_id: int = Field(foreign_key="lab_conferencias_automaticas.id", index=True)

    motivo_inconsistencia: str = Field(default="divergencia_exames", max_length=60)
    justificativa_laboratorio: str = Field(max_length=2000)
    registrado_por: str = Field(default="", max_length=120)
    registrado_em: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime(timezone=False))
    )

    # "pendente_secretaria" | "aprovado" | "rejeitado"
    status_revisao: str = Field(default="pendente_secretaria", max_length=30, index=True)
    parecer_secretaria: str = Field(default="", max_length=2000)
    revisado_por: str = Field(default="", max_length=120)
    revisado_em: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False))
    )


