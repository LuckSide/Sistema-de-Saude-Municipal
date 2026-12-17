-- =============================================================================
-- Migration 010 (aditiva e idempotente): permite CBO repetido para tipos de
-- profissional distintos.
--
-- A migration 009 criou a coluna tipo_profissional_distinto, mas o índice
-- único antigo (uq_tfd_especialidades_cbo) continuava impedindo dois
-- registros com o mesmo CBO. Ex.: Neuropediatra (225112) x Neurologista
-- (225112) -> IntegrityError no INSERT, retornando 500 ao usuário.
--
-- O novo índice é único apenas para registros normais; registros marcados
-- como tipo_profissional_distinto podem compartilhar o CBO.
-- =============================================================================

BEGIN;

ALTER TABLE public.tfd_especialidades
  DROP CONSTRAINT IF EXISTS tfd_especialidades_codigo_cbo_key;

DROP INDEX IF EXISTS public.uq_tfd_especialidades_cbo;

CREATE UNIQUE INDEX IF NOT EXISTS uq_tfd_especialidades_cbo
  ON public.tfd_especialidades (codigo_cbo)
  WHERE codigo_cbo IS NOT NULL
    AND codigo_cbo <> ''
    AND COALESCE(tipo_profissional_distinto, FALSE) = FALSE;

COMMIT;
