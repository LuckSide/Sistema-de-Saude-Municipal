-- =============================================================================
-- Migration 004: Índices de busca por trecho (trigram) — login/buscas rápidas
--
-- As buscas do sistema usam ILIKE '%termo%'. Sem pg_trgm o PostgreSQL varre a
-- tabela inteira em cada tecla digitada (seq scan). Estes índices GIN fazem a
-- busca por trecho usar índice.
--
-- A aplicação também cria estes índices automaticamente em segundo plano no
-- boot (app/db/indices_busca.py). Este arquivo serve para aplicar manualmente
-- ou reaplicar de forma idempotente.
--
-- Executar via psql, FORA de transação (CONCURRENTLY):
--   psql "$DATABASE_URL" -f backend/migrations/004_indices_busca_trgm.sql
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS unaccent;

-- unaccent(text) é STABLE e não pode ser indexado; esta versão IMMUTABLE usa o
-- dicionário explicitamente e é a mesma expressão usada nas consultas.
CREATE OR REPLACE FUNCTION sa_search_norm(text) RETURNS text
LANGUAGE sql
IMMUTABLE
PARALLEL SAFE
AS $fn$
  SELECT lower(public.unaccent('public.unaccent'::regdictionary, coalesce($1, '')))
$fn$;

-- Pacientes (buscas por nome com e sem normalização de acento, CPF, CNS e prontuário)
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_tfd_pacientes_nome_trgm
  ON tfd_pacientes USING gin (nome gin_trgm_ops);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_tfd_pacientes_nome_norm_trgm
  ON tfd_pacientes USING gin (sa_search_norm(nome) gin_trgm_ops);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_tfd_pacientes_cpf_trgm
  ON tfd_pacientes USING gin (cpf gin_trgm_ops);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_tfd_pacientes_cns_trgm
  ON tfd_pacientes USING gin (cns gin_trgm_ops);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_tfd_pacientes_prontuario_trgm
  ON tfd_pacientes USING gin (codigo_prontuario gin_trgm_ops);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_tfd_pacientes_cpf_digitos_trgm
  ON tfd_pacientes USING gin (replace(replace(cpf, '.', ''), '-', '') gin_trgm_ops);

-- Contas de usuário
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_usuarios_username_trgm
  ON usuarios USING gin (username gin_trgm_ops);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_usuarios_nome_trgm
  ON usuarios USING gin (nome gin_trgm_ops);

-- Catálogo SIGTAP (procedimentos)
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_sigtap_procedimentos_desc_trgm
  ON sigtap_procedimentos USING gin (descricao gin_trgm_ops);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_sigtap_procedimentos_desc_norm_trgm
  ON sigtap_procedimentos USING gin (sa_search_norm(descricao) gin_trgm_ops);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_sigtap_procedimentos_codigo_trgm
  ON sigtap_procedimentos USING gin (codigo gin_trgm_ops);

-- Fila laboratorial (PSF)
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_lab_fila_psf_codigo_trgm
  ON lab_fila_psf USING gin (codigo_solicitacao gin_trgm_ops);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_lab_fila_psf_unidade_trgm
  ON lab_fila_psf USING gin (unidade_psf gin_trgm_ops);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_lab_fila_psf_medico_trgm
  ON lab_fila_psf USING gin (medico_solicitante gin_trgm_ops);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_lab_fila_psf_especialidade_trgm
  ON lab_fila_psf USING gin (especialidade gin_trgm_ops);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_lab_fila_psf_tipo_fila_trgm
  ON lab_fila_psf USING gin (tipo_fila gin_trgm_ops);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_lab_solic_mestre_codigo_trgm
  ON lab_solic_mestre USING gin (codigo_solicitacao gin_trgm_ops);

-- Fila TFD (filtros por especialidade/tipo/procedimento)
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_tfd_exames_especialidade_trgm
  ON tfd_exames_fila USING gin (especialidade gin_trgm_ops);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_tfd_exames_tipo_fila_trgm
  ON tfd_exames_fila USING gin (tipo_fila gin_trgm_ops);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_tfd_exames_nome_esp_trgm
  ON tfd_exames_fila USING gin (nome_especialidade gin_trgm_ops);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_tfd_exames_unidade_nome_trgm
  ON tfd_exames_fila USING gin (unidade_nome gin_trgm_ops);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_tfd_exames_procedimento_trgm
  ON tfd_exames_fila USING gin (exame gin_trgm_ops);
