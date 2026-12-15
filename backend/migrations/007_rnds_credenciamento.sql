-- =============================================================================
-- Migration 007 (aditiva e idempotente): credenciamento RNDS por certificado
-- (mTLS) e rastreabilidade do envio.
--
-- Contexto: o credenciamento oficial da RNDS autentica apenas pelo certificado
-- ICP-Brasil (GET /api/token). Não há client_id/secret. O identificador do
-- solicitante é fornecido pelo DATASUS e NÃO é o CNES. O location devolvido no
-- 201 deve ser persistido para consulta/retificação.
--
-- NÃO destrutiva: apenas ADD COLUMN IF NOT EXISTS e índices IF NOT EXISTS.
-- As colunas legadas rnds_client_id/rnds_secret não são removidas (histórico),
-- apenas deixam de ser usadas pelo código.
-- =============================================================================

BEGIN;

ALTER TABLE public.integration_settings
  ADD COLUMN IF NOT EXISTS rnds_identificador_solicitante VARCHAR(60) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS rnds_cnes_autorizado VARCHAR(10) DEFAULT '' NOT NULL;

ALTER TABLE public.rnds_envio_logs
  ADD COLUMN IF NOT EXISTS medico_id INTEGER,
  ADD COLUMN IF NOT EXISTS cns_profissional VARCHAR(15) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS rnds_id VARCHAR(200) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS rnds_location VARCHAR(500) DEFAULT '' NOT NULL;

CREATE INDEX IF NOT EXISTS ix_rnds_envio_logs_rnds_id
  ON public.rnds_envio_logs (rnds_id);
CREATE INDEX IF NOT EXISTS ix_rnds_envio_logs_medico
  ON public.rnds_envio_logs (medico_id);

COMMIT;
