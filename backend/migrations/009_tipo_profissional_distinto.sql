-- =============================================================================
-- Migration 009 (aditiva e idempotente): tipo de profissional distinto por CBO.
--
-- Permite cadastrar um tipo de profissional com fila própria mesmo usando o
-- CBO de outra especialidade (ex.: Neuropediatra com CBO 225124, o mesmo de
-- Pediatra, mas em fila separada). A coluna também é criada automaticamente
-- por _sincronizar_colunas_faltantes no boot (init_db).
--
-- NÃO destrutiva: apenas ADD COLUMN IF NOT EXISTS + índice.
-- =============================================================================

BEGIN;

ALTER TABLE public.tfd_especialidades
  ADD COLUMN IF NOT EXISTS tipo_profissional_distinto BOOLEAN DEFAULT FALSE NOT NULL;

CREATE INDEX IF NOT EXISTS ix_tfd_especialidades_tipo_profissional_distinto
  ON public.tfd_especialidades (tipo_profissional_distinto);

COMMIT;
