-- =============================================================================
-- Migration 008 (aditiva e idempotente): número da solicitação de origem (Vivver).
--
-- Preserva o `codigo_solicitacao` do sistema anterior nos lançamentos importados
-- de tfd_exames_fila, para localização/conferência com as listas antigas.
-- A coluna também é criada automaticamente por _sincronizar_colunas_faltantes
-- no boot (init_db); este arquivo permite aplicação manual idempotente.
--
-- NÃO destrutiva: apenas ADD COLUMN IF NOT EXISTS + índice.
-- =============================================================================

BEGIN;

ALTER TABLE public.tfd_exames_fila
  ADD COLUMN IF NOT EXISTS codigo_solicitacao_origem VARCHAR(30) DEFAULT '' NOT NULL;

CREATE INDEX IF NOT EXISTS ix_tfd_exames_fila_codigo_solicitacao_origem
  ON public.tfd_exames_fila (codigo_solicitacao_origem);

COMMIT;
