-- =============================================================================
-- Migration 006 (aditiva e idempotente): APAC com numeração BIGINT
--
-- Os números de APAC da SES-MG têm 13 dígitos (ex.: 3126100000001) e não
-- cabem em INTEGER (32 bits). Esta migração só amplia o tipo, preservando os
-- dados existentes. Pode ser executada repetidamente com segurança.
-- =============================================================================

BEGIN;

DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'apac_faixas'
      AND column_name = 'numero_inicial'
      AND data_type = 'integer'
  ) THEN
    ALTER TABLE public.apac_faixas ALTER COLUMN numero_inicial TYPE BIGINT;
  END IF;

  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'apac_faixas'
      AND column_name = 'numero_final'
      AND data_type = 'integer'
  ) THEN
    ALTER TABLE public.apac_faixas ALTER COLUMN numero_final TYPE BIGINT;
  END IF;

  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'apac_faixas'
      AND column_name = 'proximo_numero'
      AND data_type = 'integer'
  ) THEN
    ALTER TABLE public.apac_faixas ALTER COLUMN proximo_numero TYPE BIGINT;
  END IF;
END $$;

COMMIT;
