-- =============================================================================
-- Rollback da migration 004 — remove índices de busca por trigram.
-- As extensões pg_trgm/unaccent são mantidas (podem ser usadas por outras
-- consultas do sistema). Remova-as manualmente se desejar.
-- =============================================================================

DROP INDEX CONCURRENTLY IF EXISTS ix_tfd_pacientes_nome_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_tfd_pacientes_nome_norm_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_tfd_pacientes_cpf_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_tfd_pacientes_cns_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_tfd_pacientes_prontuario_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_tfd_pacientes_cpf_digitos_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_usuarios_username_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_usuarios_nome_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_sigtap_procedimentos_desc_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_sigtap_procedimentos_desc_norm_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_sigtap_procedimentos_codigo_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_lab_fila_psf_codigo_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_lab_fila_psf_unidade_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_lab_fila_psf_medico_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_lab_fila_psf_especialidade_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_lab_fila_psf_tipo_fila_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_lab_solic_mestre_codigo_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_tfd_exames_especialidade_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_tfd_exames_tipo_fila_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_tfd_exames_nome_esp_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_tfd_exames_unidade_nome_trgm;
DROP INDEX CONCURRENTLY IF EXISTS ix_tfd_exames_procedimento_trgm;

DROP FUNCTION IF EXISTS sa_search_norm(text);
