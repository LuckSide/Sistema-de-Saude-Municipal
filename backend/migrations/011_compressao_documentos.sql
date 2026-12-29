-- Compressão interna de documentos de pacientes e laudos laboratoriais.
-- Campos de compressão em paciente_documentos
ALTER TABLE paciente_documentos ADD COLUMN IF NOT EXISTS perfil_compressao VARCHAR(20) NOT NULL DEFAULT 'PRESERVAR';
ALTER TABLE paciente_documentos ADD COLUMN IF NOT EXISTS classificacao_confianca DOUBLE PRECISION NOT NULL DEFAULT 0;
ALTER TABLE paciente_documentos ADD COLUMN IF NOT EXISTS classificacao_motivo VARCHAR(255) NOT NULL DEFAULT '';
ALTER TABLE paciente_documentos ADD COLUMN IF NOT EXISTS classificador_versao VARCHAR(20) NOT NULL DEFAULT '';
ALTER TABLE paciente_documentos ADD COLUMN IF NOT EXISTS status_compressao VARCHAR(20) NOT NULL DEFAULT 'PENDENTE';
ALTER TABLE paciente_documentos ADD COLUMN IF NOT EXISTS compressao_run_id INTEGER;
ALTER TABLE paciente_documentos ADD COLUMN IF NOT EXISTS compressao_iniciada_em TIMESTAMP;
ALTER TABLE paciente_documentos ADD COLUMN IF NOT EXISTS compressao_tentativas INTEGER NOT NULL DEFAULT 0;
ALTER TABLE paciente_documentos ADD COLUMN IF NOT EXISTS compressao_duracao_ms INTEGER NOT NULL DEFAULT 0;
ALTER TABLE paciente_documentos ADD COLUMN IF NOT EXISTS compressao_versao VARCHAR(20) NOT NULL DEFAULT '';
ALTER TABLE paciente_documentos ADD COLUMN IF NOT EXISTS compressao_motivo VARCHAR(255) NOT NULL DEFAULT '';
ALTER TABLE paciente_documentos ADD COLUMN IF NOT EXISTS compressao_erro VARCHAR(1000) NOT NULL DEFAULT '';
ALTER TABLE paciente_documentos ADD COLUMN IF NOT EXISTS comprimido_em TIMESTAMP;
ALTER TABLE paciente_documentos ADD COLUMN IF NOT EXISTS sha256_arquivo_atual VARCHAR(64) NOT NULL DEFAULT '';
ALTER TABLE paciente_documentos ADD COLUMN IF NOT EXISTS tamanho_original_bytes INTEGER NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS ix_paciente_documentos_perfil_compressao ON paciente_documentos (perfil_compressao);
CREATE INDEX IF NOT EXISTS ix_paciente_documentos_status_compressao ON paciente_documentos (status_compressao);
CREATE INDEX IF NOT EXISTS ix_paciente_documentos_compressao_run_id ON paciente_documentos (compressao_run_id);

UPDATE paciente_documentos SET sha256_arquivo_atual = sha256_hash WHERE sha256_arquivo_atual = '';
UPDATE paciente_documentos SET tamanho_original_bytes = tamanho_bytes WHERE tamanho_original_bytes = 0;

-- Campos de compressão em lab_resultado_arquivos (preservação sem perda)
ALTER TABLE lab_resultado_arquivos ADD COLUMN IF NOT EXISTS status_compressao VARCHAR(20) NOT NULL DEFAULT 'PENDENTE';
ALTER TABLE lab_resultado_arquivos ADD COLUMN IF NOT EXISTS compressao_run_id INTEGER;
ALTER TABLE lab_resultado_arquivos ADD COLUMN IF NOT EXISTS compressao_iniciada_em TIMESTAMP;
ALTER TABLE lab_resultado_arquivos ADD COLUMN IF NOT EXISTS compressao_tentativas INTEGER NOT NULL DEFAULT 0;
ALTER TABLE lab_resultado_arquivos ADD COLUMN IF NOT EXISTS compressao_duracao_ms INTEGER NOT NULL DEFAULT 0;
ALTER TABLE lab_resultado_arquivos ADD COLUMN IF NOT EXISTS compressao_versao VARCHAR(20) NOT NULL DEFAULT '';
ALTER TABLE lab_resultado_arquivos ADD COLUMN IF NOT EXISTS compressao_motivo VARCHAR(255) NOT NULL DEFAULT '';
ALTER TABLE lab_resultado_arquivos ADD COLUMN IF NOT EXISTS compressao_erro VARCHAR(1000) NOT NULL DEFAULT '';
ALTER TABLE lab_resultado_arquivos ADD COLUMN IF NOT EXISTS comprimido_em TIMESTAMP;
ALTER TABLE lab_resultado_arquivos ADD COLUMN IF NOT EXISTS sha256_arquivo_atual VARCHAR(64) NOT NULL DEFAULT '';
ALTER TABLE lab_resultado_arquivos ADD COLUMN IF NOT EXISTS tamanho_original_bytes INTEGER NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS ix_lab_resultado_arquivos_status_compressao ON lab_resultado_arquivos (status_compressao);
CREATE INDEX IF NOT EXISTS ix_lab_resultado_arquivos_compressao_run_id ON lab_resultado_arquivos (compressao_run_id);

UPDATE lab_resultado_arquivos SET sha256_arquivo_atual = sha256_hash WHERE sha256_arquivo_atual = '';
UPDATE lab_resultado_arquivos SET tamanho_original_bytes = tamanho_bytes WHERE tamanho_original_bytes = 0;

CREATE TABLE IF NOT EXISTS document_compression_settings (
    id INTEGER PRIMARY KEY,
    habilitado BOOLEAN NOT NULL DEFAULT TRUE,
    hora_inicio VARCHAR(5) NOT NULL DEFAULT '01:00',
    hora_fim VARCHAR(5) NOT NULL DEFAULT '05:00',
    ritmo VARCHAR(20) NOT NULL DEFAULT 'EQUILIBRADO',
    limite_minutos INTEGER NOT NULL DEFAULT 90,
    atualizado_em TIMESTAMP,
    atualizado_por_nome VARCHAR(120) NOT NULL DEFAULT ''
);
INSERT INTO document_compression_settings (id, habilitado, hora_inicio, hora_fim, ritmo, limite_minutos)
VALUES (1, TRUE, '01:00', '05:00', 'EQUILIBRADO', 90)
ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS document_compression_runs (
    id SERIAL PRIMARY KEY,
    origem VARCHAR(20) NOT NULL DEFAULT 'MANUAL',
    status VARCHAR(20) NOT NULL DEFAULT 'SOLICITADO',
    ativa_marker INTEGER UNIQUE,
    total_arquivos INTEGER NOT NULL DEFAULT 0,
    processados INTEGER NOT NULL DEFAULT 0,
    comprimidos INTEGER NOT NULL DEFAULT 0,
    sem_ganho INTEGER NOT NULL DEFAULT 0,
    ignorados INTEGER NOT NULL DEFAULT 0,
    erros INTEGER NOT NULL DEFAULT 0,
    bytes_antes BIGINT NOT NULL DEFAULT 0,
    bytes_depois BIGINT NOT NULL DEFAULT 0,
    media_ms DOUBLE PRECISION NOT NULL DEFAULT 0,
    arquivo_atual VARCHAR(255) NOT NULL DEFAULT '',
    janela_ref VARCHAR(10) NOT NULL DEFAULT '',
    ritmo VARCHAR(20) NOT NULL DEFAULT 'EQUILIBRADO',
    limite_minutos INTEGER NOT NULL DEFAULT 90,
    pausa_solicitada BOOLEAN NOT NULL DEFAULT FALSE,
    cancelamento_solicitado BOOLEAN NOT NULL DEFAULT FALSE,
    motivo_pausa VARCHAR(255) NOT NULL DEFAULT '',
    mensagem_erro VARCHAR(1000) NOT NULL DEFAULT '',
    solicitado_por_id INTEGER,
    solicitado_por_nome VARCHAR(120) NOT NULL DEFAULT '',
    criado_em TIMESTAMP NOT NULL DEFAULT NOW(),
    iniciado_em TIMESTAMP,
    finalizado_em TIMESTAMP,
    ultima_atualizacao TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_document_compression_runs_status ON document_compression_runs (status);
CREATE INDEX IF NOT EXISTS ix_document_compression_runs_criado_em ON document_compression_runs (criado_em);
