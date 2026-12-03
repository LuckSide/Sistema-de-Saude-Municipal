-- =============================================================================
-- Migration 005 (aditiva e idempotente): RNDS (fila/log de envios) e RMDS
-- (remessas, devolutiva e configuração SES-MG / Res. SES/MG nº 11.569/2026).
--
-- NÃO destrutiva: apenas CREATE TABLE IF NOT EXISTS, ADD COLUMN IF NOT EXISTS
-- e índices IF NOT EXISTS. Pode ser executada repetidamente em produção.
-- =============================================================================

BEGIN;

-- --------------------------------------------------------------------------
-- 1. Configuração RMDS em integration_settings (linha única id=1)
-- --------------------------------------------------------------------------
ALTER TABLE public.integration_settings
  ADD COLUMN IF NOT EXISTS rnds_auth_url VARCHAR(500) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS rnds_services_url VARCHAR(500) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS rnds_enviar_resultados_automatico BOOLEAN DEFAULT FALSE NOT NULL,
  ADD COLUMN IF NOT EXISTS rnds_sync_intervalo_minutos INTEGER DEFAULT 15 NOT NULL,
  ADD COLUMN IF NOT EXISTS rnds_ultima_execucao TIMESTAMP,
  ADD COLUMN IF NOT EXISTS rnds_ultimo_status VARCHAR(30) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_habilitado BOOLEAN DEFAULT FALSE NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_adesao_status VARCHAR(30) DEFAULT 'nao_aderido' NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_termo_adesao VARCHAR(80) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_ponto_focal_titular VARCHAR(150) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_ponto_focal_suplente VARCHAR(150) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_unidade_regional VARCHAR(120) DEFAULT 'SRS Passos' NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_ambiente VARCHAR(20) DEFAULT 'homologacao' NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_endpoint_url VARCHAR(500) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_auth_url VARCHAR(500) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_auth_tipo VARCHAR(30) DEFAULT 'oauth2_mtls' NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_client_id VARCHAR(120) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_secret VARCHAR(255) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_cert_pem VARCHAR(8000) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_key_pem VARCHAR(8000) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_dominios_json TEXT DEFAULT '{"regulacao_tfd": true, "farmacia": true, "encaminhamentos": true, "devolutiva": true}' NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_envio_automatico BOOLEAN DEFAULT FALSE NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_intervalo_horas INTEGER DEFAULT 24 NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_ultima_execucao TIMESTAMP,
  ADD COLUMN IF NOT EXISTS rmds_ultimo_status VARCHAR(30) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_ultima_competencia VARCHAR(7) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_ultimo_erro VARCHAR(500) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS rmds_ignorar_ja_enviado_rnds BOOLEAN DEFAULT TRUE NOT NULL;

-- --------------------------------------------------------------------------
-- 2. RNDS: fila e trilha de transmissão FHIR R4
-- --------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.rnds_envio_logs (
  id SERIAL PRIMARY KEY,
  criado_em TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'utc'),
  finalizado_em TIMESTAMP,
  ultima_tentativa_em TIMESTAMP,
  tipo_recurso VARCHAR(10) NOT NULL DEFAULT 'REL',
  recurso_id INTEGER,
  paciente_id INTEGER REFERENCES public.tfd_pacientes(id),
  bundle_identifier VARCHAR(500) NOT NULL DEFAULT '',
  bundle_id VARCHAR(100) NOT NULL DEFAULT '',
  ambiente VARCHAR(20) NOT NULL DEFAULT 'homologacao',
  status VARCHAR(30) NOT NULL DEFAULT 'PENDENTE',
  http_status INTEGER,
  operation_outcome TEXT NOT NULL DEFAULT '',
  resposta_resumo TEXT NOT NULL DEFAULT '',
  erro VARCHAR(1000) NOT NULL DEFAULT '',
  tentativas INTEGER NOT NULL DEFAULT 0,
  hash_payload VARCHAR(64) NOT NULL DEFAULT '',
  bundle_json TEXT NOT NULL DEFAULT '',
  criado_por VARCHAR(120) NOT NULL DEFAULT '',
  enviado_em TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_rnds_envio_logs_enviado
  ON public.rnds_envio_logs (bundle_identifier) WHERE status = 'ENVIADO';
CREATE INDEX IF NOT EXISTS ix_rnds_envio_logs_status_created
  ON public.rnds_envio_logs (status, criado_em DESC);
CREATE INDEX IF NOT EXISTS ix_rnds_envio_logs_recurso
  ON public.rnds_envio_logs (tipo_recurso, recurso_id);
CREATE INDEX IF NOT EXISTS ix_rnds_envio_logs_paciente
  ON public.rnds_envio_logs (paciente_id);

-- --------------------------------------------------------------------------
-- 3. RMDS: remessas, envios e devolutiva
-- --------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.rmds_remessas (
  id SERIAL PRIMARY KEY,
  competencia VARCHAR(7) NOT NULL DEFAULT '',
  dominios_json TEXT NOT NULL DEFAULT '[]',
  nome_arquivo VARCHAR(200) NOT NULL DEFAULT '',
  sha256 VARCHAR(64) NOT NULL DEFAULT '',
  tamanho_bytes INTEGER NOT NULL DEFAULT 0,
  total_registros INTEGER NOT NULL DEFAULT 0,
  status VARCHAR(20) NOT NULL DEFAULT 'GERADO',
  observacoes VARCHAR(500) NOT NULL DEFAULT '',
  conteudo BYTEA NOT NULL,
  criado_em TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'utc'),
  criado_por VARCHAR(120) NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_rmds_remessas_competencia
  ON public.rmds_remessas (competencia, status);
CREATE INDEX IF NOT EXISTS ix_rmds_remessas_sha256
  ON public.rmds_remessas (sha256);

CREATE TABLE IF NOT EXISTS public.rmds_envio_logs (
  id SERIAL PRIMARY KEY,
  criado_em TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'utc'),
  finalizado_em TIMESTAMP,
  remessa_id INTEGER REFERENCES public.rmds_remessas(id),
  competencia VARCHAR(7) NOT NULL DEFAULT '',
  status VARCHAR(30) NOT NULL DEFAULT 'PENDENTE',
  http_status INTEGER,
  detalhe TEXT NOT NULL DEFAULT '',
  criado_por VARCHAR(120) NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_rmds_envio_logs_competencia
  ON public.rmds_envio_logs (competencia, status);

CREATE TABLE IF NOT EXISTS public.rmds_devolutiva_eventos (
  id SERIAL PRIMARY KEY,
  chave_externa VARCHAR(120) NOT NULL DEFAULT '',
  paciente_id INTEGER REFERENCES public.tfd_pacientes(id),
  cpf VARCHAR(14) NOT NULL DEFAULT '',
  cns VARCHAR(20) NOT NULL DEFAULT '',
  nome VARCHAR(200) NOT NULL DEFAULT '',
  tipo_evento VARCHAR(40) NOT NULL DEFAULT '',
  data_evento DATE,
  estabelecimento VARCHAR(200) NOT NULL DEFAULT '',
  municipio VARCHAR(120) NOT NULL DEFAULT '',
  profissional VARCHAR(150) NOT NULL DEFAULT '',
  cbo_codigo VARCHAR(10) NOT NULL DEFAULT '',
  descricao TEXT NOT NULL DEFAULT '',
  origem VARCHAR(80) NOT NULL DEFAULT 'RMDS',
  status VARCHAR(30) NOT NULL DEFAULT 'recebido',
  payload_json TEXT NOT NULL DEFAULT '{}',
  hash_integridade VARCHAR(64) NOT NULL DEFAULT '',
  recebido_em TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'utc'),
  recebido_por VARCHAR(120) NOT NULL DEFAULT '',
  processado_em TIMESTAMP,
  CONSTRAINT uq_rmds_devolutiva_chave_externa UNIQUE (chave_externa)
);
CREATE INDEX IF NOT EXISTS ix_rmds_devolutiva_paciente_data
  ON public.rmds_devolutiva_eventos (paciente_id, data_evento DESC);
CREATE INDEX IF NOT EXISTS ix_rmds_devolutiva_cpf_cns
  ON public.rmds_devolutiva_eventos (cpf, cns);

-- --------------------------------------------------------------------------
-- 4. RLS (mesmo padrão da migration 001): leitura/escrita só superuser.
-- --------------------------------------------------------------------------
ALTER TABLE public.rnds_envio_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rmds_remessas ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rmds_envio_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rmds_devolutiva_eventos ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'rnds_envio_logs' AND policyname = 'rnds_envio_logs_admin') THEN
    CREATE POLICY rnds_envio_logs_admin ON public.rnds_envio_logs
      FOR ALL USING (auth_is_superuser()) WITH CHECK (auth_is_superuser());
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'rmds_remessas' AND policyname = 'rmds_remessas_admin') THEN
    CREATE POLICY rmds_remessas_admin ON public.rmds_remessas
      FOR ALL USING (auth_is_superuser()) WITH CHECK (auth_is_superuser());
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'rmds_envio_logs' AND policyname = 'rmds_envio_logs_admin') THEN
    CREATE POLICY rmds_envio_logs_admin ON public.rmds_envio_logs
      FOR ALL USING (auth_is_superuser()) WITH CHECK (auth_is_superuser());
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'rmds_devolutiva_eventos' AND policyname = 'rmds_devolutiva_admin') THEN
    CREATE POLICY rmds_devolutiva_admin ON public.rmds_devolutiva_eventos
      FOR ALL USING (auth_is_superuser()) WITH CHECK (auth_is_superuser());
  END IF;
END $$;

COMMIT;
