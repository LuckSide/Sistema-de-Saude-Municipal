-- CNES do laboratório executante dos exames no BPA (Centro Diagnóstico
-- Wellington Amaral Vilela, como no arquivo do sistema anterior).
-- NÃO destrutiva e idempotente. O boot também cria a coluna via
-- _sincronizar_colunas_faltantes; este arquivo cobre instalações manuais.

ALTER TABLE system_settings
  ADD COLUMN IF NOT EXISTS cnes_lab_padrao VARCHAR(7) DEFAULT '2172909' NOT NULL;

UPDATE system_settings
SET cnes_lab_padrao = '2172909'
WHERE id = 1 AND (cnes_lab_padrao IS NULL OR cnes_lab_padrao = '');
