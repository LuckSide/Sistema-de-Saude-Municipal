from datetime import date, datetime

from sqlalchemy import BigInteger, Column, Date, DateTime, LargeBinary, Text, UniqueConstraint
from sqlmodel import Field, SQLModel


class IntegrationSettings(SQLModel, table=True):
    """Configurações de integrações (linha única id=1).

    Segredos (senhas, DSN completo, RNDS secret, chave privada) ficam
    armazenados aqui e NUNCA retornados em claro — só flags `*_configurado`
    e resumos mascarados. Env vars continuam suportadas como fallback
    (ex: PEC_DATABASE_URL) quando o campo do banco está vazio.
    """

    __tablename__ = "integration_settings"

    id: int | None = Field(default=None, primary_key=True)

    # --- e-SUS APS / PEC ---
    pec_fonte: str = Field(default="auto", max_length=10)  # auto|postgres|files|mock
    pec_servidor_url: str = Field(default="", max_length=255)
    pec_banco_nome: str = Field(default="esus", max_length=80)
    pec_usuario: str = Field(default="", max_length=120)
    pec_senha: str = Field(default="", max_length=255)
    pec_database_url: str = Field(default="", max_length=500)
    # SSH Tunnel p/ conexão segura sem expor banco
    pec_ssh_habilitado: bool = Field(default=False)
    pec_ssh_host: str = Field(default="", max_length=150)
    pec_ssh_porta: int = Field(default=22)
    pec_ssh_usuario: str = Field(default="", max_length=120)
    pec_ssh_senha: str = Field(default="", max_length=255)
    pec_ssh_chave_privada: str = Field(default="", max_length=8000)
    pec_porta_local: int = Field(default=5433)

    # --- Sincronização Periódica de Pacientes ---
    pec_sync_automatica: bool = Field(default=True)
    pec_sync_intervalo_horas: int = Field(default=6)  # 1, 6, 12, 24
    pec_sync_ultima_execucao: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=False)),
    )
    pec_sync_ultimo_status: str = Field(default="", max_length=30)  # SUCESSO | ERRO | EM_EXECUCAO
    pec_sync_total_pacientes: int = Field(default=0)

    # --- Atualização Automática Tabela Unificada SIGTAP / DATASUS ---
    sigtap_sync_automatica: bool = Field(default=True)
    sigtap_sync_intervalo_horas: int = Field(default=24)
    sigtap_sync_ultima_execucao: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=False)),
    )
    sigtap_sync_ultimo_status: str = Field(default="", max_length=30)  # SUCESSO | SEM_NOVIDADE | ERRO
    sigtap_sync_ultima_competencia: str = Field(default="", max_length=10)
    sigtap_sync_ultimo_erro: str = Field(default="", max_length=500)

    # --- Atualização Automática Tabela SIA (DATASUS FTP Oficial) ---
    sia_sync_automatica: bool = Field(default=True)
    sia_sync_ultima_execucao: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=False)),
    )
    sia_sync_ultimo_status: str = Field(default="", max_length=30)  # SUCESSO | SEM_NOVIDADE | ERRO | INDISPONIVEL
    sia_sync_ultima_competencia: str = Field(default="", max_length=10)
    sia_sync_ultimo_erro: str = Field(default="", max_length=500)

    # --- Sincronização CNES / DATASUS ---
    cnes_sync_ultima_execucao: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=False)),
    )
    cnes_sync_origem: str = Field(default="", max_length=30)
    cnes_sync_ultimo_status: str = Field(default="", max_length=30)
    cnes_sync_codigo_ibge: str = Field(default="", max_length=10)
    cnes_sync_ultimo_resumo_json: str = Field(
        default="{}",
        sa_column=Column(Text, default="{}"),
    )
    cnes_sync_ultimo_erro: str = Field(default="", max_length=500)

    # --- RNDS ---
    rnds_ambiente: str = Field(default="homologacao", max_length=20)  # homologacao|producao
    rnds_identificador_solicitante: str = Field(default="", max_length=60)
    rnds_cnes_autorizado: str = Field(default="", max_length=10)
    rnds_auth_url: str = Field(default="", max_length=500)
    rnds_services_url: str = Field(default="", max_length=500)
    rnds_cert_pem: str = Field(default="", max_length=8000)
    rnds_key_pem: str = Field(default="", max_length=8000)
    # Enfileira automaticamente resultados laboratoriais concluídos (REL) na RNDS.
    rnds_enviar_resultados_automatico: bool = Field(default=False)
    rnds_sync_intervalo_minutos: int = Field(default=15)
    rnds_ultima_execucao: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=False)),
    )
    rnds_ultimo_status: str = Field(default="", max_length=30)

    # --- RMDS (SES-MG / Resolução SES/MG nº 11.569/2026) ---
    rmds_habilitado: bool = Field(default=False, index=True)
    rmds_adesao_status: str = Field(
        default="nao_aderido", max_length=30, index=True
    )  # nao_aderido | em_plano_de_trabalho | ativo
    rmds_termo_adesao: str = Field(default="", max_length=80)
    rmds_ponto_focal_titular: str = Field(default="", max_length=150)
    rmds_ponto_focal_suplente: str = Field(default="", max_length=150)
    rmds_unidade_regional: str = Field(default="SRS Passos", max_length=120)
    rmds_ambiente: str = Field(default="homologacao", max_length=20)  # homologacao|producao
    rmds_endpoint_url: str = Field(default="", max_length=500)
    rmds_auth_url: str = Field(default="", max_length=500)
    rmds_auth_tipo: str = Field(default="oauth2_mtls", max_length=30)  # token|oauth2|oauth2_mtls
    rmds_client_id: str = Field(default="", max_length=120)
    rmds_secret: str = Field(default="", max_length=255)
    rmds_cert_pem: str = Field(default="", max_length=8000)
    rmds_key_pem: str = Field(default="", max_length=8000)
    rmds_dominios_json: str = Field(
        default='{"regulacao_tfd": true, "farmacia": true, "encaminhamentos": true, "devolutiva": true}',
        sa_column=Column(Text, default='{"regulacao_tfd": true, "farmacia": true, "encaminhamentos": true, "devolutiva": true}'),
    )
    rmds_envio_automatico: bool = Field(default=False)
    rmds_intervalo_horas: int = Field(default=24)
    rmds_ultima_execucao: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=False)),
    )
    rmds_ultimo_status: str = Field(default="", max_length=30)
    rmds_ultima_competencia: str = Field(default="", max_length=7)
    rmds_ultimo_erro: str = Field(default="", max_length=500)
    # Política anti-duplicidade: nunca reenviar à RMDS o que já foi aceito pela RNDS.
    rmds_ignorar_ja_enviado_rnds: bool = Field(default=True)

    # --- WhatsApp / Mensageria de Pacientes ---
    whatsapp_habilitado: bool = Field(default=False)
    whatsapp_provedor: str = Field(default="api_oficial", max_length=50)  # api_oficial | z_api | evolution | webhook_generico
    whatsapp_api_url: str = Field(default="", max_length=500)
    whatsapp_api_token: str = Field(default="", max_length=500)
    whatsapp_instancia_id: str = Field(default="", max_length=150)
    whatsapp_notificar_entrada_fila: bool = Field(default=True)
    whatsapp_notificar_agendamento: bool = Field(default=True)
    whatsapp_ddd_padrao: str = Field(default="35", max_length=5)


class PecSyncLog(SQLModel, table=True):
    """Registro de auditoria/log das sincronizações de cadastros com o e-SUS PEC."""

    __tablename__ = "pec_sync_logs"

    id: int | None = Field(default=None, primary_key=True)
    iniciado_em: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False), index=True),
    )
    finalizado_em: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=False)),
    )
    status: str = Field(default="EM_EXECUCAO", max_length=20, index=True)  # SUCESSO | ERRO | EM_EXECUCAO
    total_lidos: int = Field(default=0)
    total_inseridos: int = Field(default=0)
    total_atualizados: int = Field(default=0)
    total_duplicados_mesclados: int = Field(default=0)
    total_baixas_fila: int = Field(default=0)
    total_ignorados_pec: int = Field(default=0)
    total_removidos_inativos: int = Field(default=0)
    total_erros: int = Field(default=0)
    duracao_segundos: float = Field(default=0.0)
    mensagem: str = Field(default="", max_length=1000)
    detalhes: str = Field(default="", sa_column=Column(Text))
    origem: str = Field(default="agendado", max_length=20)  # agendado | manual


class PecIndicadorCache(SQLModel, table=True):
    """Cache persistente local dos indicadores do e-SUS PEC (Previne Brasil / APS).
    Elimina a lentidão de 8s de queries remotas via SSH, respondendo em <10ms.
    """

    __tablename__ = "pec_indicadores_cache"

    id: int | None = Field(default=None, primary_key=True)
    indicador_id: str = Field(max_length=20, index=True)
    nome: str = Field(default="", max_length=150)
    meta: int = Field(default=60)
    numerador: int = Field(default=0)
    denominador: int = Field(default=0)
    resultado: int = Field(default=0)
    periodo: str = Field(max_length=20, index=True)
    ubs: str = Field(default="todas", max_length=50, index=True)
    equipe: str = Field(default="todas", max_length=50, index=True)
    atualizado_em: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False)),
    )


class WhatsAppLog(SQLModel, table=True):
    """Auditoria de mensagens e notificações via WhatsApp enviadas aos pacientes."""

    __tablename__ = "whatsapp_logs"

    id: int | None = Field(default=None, primary_key=True)
    criado_em: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False), index=True),
    )
    exame_id: int | None = Field(default=None, index=True)
    paciente_id: int | None = Field(default=None, index=True)
    tipo_evento: str = Field(default="geral", max_length=30, index=True)  # entrada_fila | agendamento | teste | manual
    telefone_destinatario: str = Field(default="", max_length=30)
    paciente_nome: str = Field(default="", max_length=150)
    mensagem: str = Field(default="", sa_column=Column(Text))
    status: str = Field(default="PENDENTE", max_length=20, index=True)  # ENVIADO | FALHA | PENDENTE | COPIADO
    sucesso: bool = Field(default=False)
    resposta_gateway: str = Field(default="", sa_column=Column(Text))
    erro: str = Field(default="", max_length=500)





class RndsEnvioLog(SQLModel, table=True):
    """Fila e trilha de auditoria de transmissões de recursos FHIR R4 à RNDS.

    O ``bundle_identifier`` é único por envio e persistido para impedir
    duplicidade (erro ``EHR-ERR866``). O ``bundle_json`` fica armazenado para
    permitir reprocessamento fiel (inclusive de rejeições) sem remontar o
    recurso a partir de dados que podem ter mudado desde o envio.
    """

    __tablename__ = "rnds_envio_logs"

    id: int | None = Field(default=None, primary_key=True)
    criado_em: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False), index=True),
    )
    finalizado_em: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False))
    )
    ultima_tentativa_em: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False))
    )
    tipo_recurso: str = Field(default="REL", max_length=10, index=True)  # REL | RAC | RIRA
    recurso_id: int | None = Field(default=None, index=True)
    paciente_id: int | None = Field(
        default=None, foreign_key="tfd_pacientes.id", index=True
    )
    medico_id: int | None = Field(default=None, index=True)
    cns_profissional: str = Field(default="", max_length=15)
    bundle_identifier: str = Field(default="", max_length=500, index=True)
    bundle_id: str = Field(default="", max_length=100, index=True)
    ambiente: str = Field(default="homologacao", max_length=20, index=True)
    status: str = Field(
        default="PENDENTE", max_length=30, index=True
    )  # PENDENTE|ENVIADO|ERRO_VALIDACAO|REJEITADO_RNDS|ERRO_TRANSPORTE
    http_status: int | None = Field(default=None)
    rnds_id: str = Field(default="", max_length=200, index=True)
    rnds_location: str = Field(default="", max_length=500)
    operation_outcome: str = Field(default="", sa_column=Column(Text))
    resposta_resumo: str = Field(default="", sa_column=Column(Text))
    erro: str = Field(default="", max_length=1000)
    tentativas: int = Field(default=0)
    hash_payload: str = Field(default="", max_length=64, index=True)
    bundle_json: str = Field(default="", sa_column=Column(Text))
    criado_por: str = Field(default="", max_length=120)
    enviado_em: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False))
    )


class RmdsRemessa(SQLModel, table=True):
    """Pacote de arquivos RMDS gerado por competência (ZIP + manifesto + SHA-256)."""

    __tablename__ = "rmds_remessas"

    id: int | None = Field(default=None, primary_key=True)
    competencia: str = Field(default="", max_length=7, index=True)  # AAAA-MM
    dominios_json: str = Field(default="[]", sa_column=Column(Text))
    nome_arquivo: str = Field(default="", max_length=200)
    sha256: str = Field(default="", max_length=64, index=True)
    tamanho_bytes: int = Field(default=0)
    total_registros: int = Field(default=0)
    status: str = Field(default="GERADO", max_length=20, index=True)
    observacoes: str = Field(default="", max_length=500)
    conteudo: bytes = Field(sa_column=Column(LargeBinary, nullable=False))
    criado_em: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False), index=True),
    )
    criado_por: str = Field(default="", max_length=120)


class RmdsEnvioLog(SQLModel, table=True):
    """Tentativas de envio automático (push/sync) de lotes à RMDS."""

    __tablename__ = "rmds_envio_logs"

    id: int | None = Field(default=None, primary_key=True)
    criado_em: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False), index=True),
    )
    finalizado_em: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False))
    )
    remessa_id: int | None = Field(
        default=None, foreign_key="rmds_remessas.id", index=True
    )
    competencia: str = Field(default="", max_length=7, index=True)
    status: str = Field(default="PENDENTE", max_length=30, index=True)
    http_status: int | None = Field(default=None)
    detalhe: str = Field(default="", sa_column=Column(Text))
    criado_por: str = Field(default="", max_length=120)


class RmdsDevolutivaEvento(SQLModel, table=True):
    """Evento externo recebido da RMDS (linha do tempo do cuidado na rede).

    Vinculado ao paciente unificado do e-SUS PEC por CPF/CNS. Quando o
    cidadão ainda não existe localmente, o evento é preservado com
    ``paciente_id`` nulo para conciliação posterior — nunca cria cadastro
    duplicado.
    """

    __tablename__ = "rmds_devolutiva_eventos"
    __table_args__ = (
        UniqueConstraint("chave_externa", name="uq_rmds_devolutiva_chave_externa"),
    )

    id: int | None = Field(default=None, primary_key=True)
    chave_externa: str = Field(default="", max_length=120, index=True)
    paciente_id: int | None = Field(
        default=None, foreign_key="tfd_pacientes.id", index=True
    )
    cpf: str = Field(default="", max_length=14, index=True)
    cns: str = Field(default="", max_length=20, index=True)
    nome: str = Field(default="", max_length=200)
    tipo_evento: str = Field(default="", max_length=40, index=True)
    data_evento: date | None = Field(default=None, sa_column=Column(Date, index=True))
    estabelecimento: str = Field(default="", max_length=200)
    municipio: str = Field(default="", max_length=120, index=True)
    profissional: str = Field(default="", max_length=150)
    cbo_codigo: str = Field(default="", max_length=10)
    descricao: str = Field(default="", sa_column=Column(Text))
    origem: str = Field(default="RMDS", max_length=80, index=True)
    status: str = Field(
        default="recebido", max_length=30, index=True
    )  # recebido|vinculado|nao_vinculado|processado
    payload_json: str = Field(default="{}", sa_column=Column(Text))
    hash_integridade: str = Field(default="", max_length=64, index=True)
    recebido_em: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime(timezone=False), index=True),
    )
    recebido_por: str = Field(default="", max_length=120)
    processado_em: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False))
    )
