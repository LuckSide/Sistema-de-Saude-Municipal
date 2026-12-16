-- =============================================================================
-- Migration 009 (aditiva e idempotente): REL conforme ao IG REL v1.0.0
-- (BRResultadoExameLaboratorial-3.2.1, BRCondicaoSaude,
--  BRDiagnosticoLaboratorioClinico-3.2.1, BRAmostraBiologica-1.0).
--
-- O Bundle REL oficial NÃO carrega Patient/Practitioner/Organization:
-- as referências são lógicas por identificador (CNS do paciente,
-- CNES/CNPJ do laboratório executante). Para montar um REL válido são
-- necessários dados que hoje não existem no modelo:
--   * mapeamento do procedimento para LOINC/GAL (Observation.code);
--   * suspeita diagnóstica CID-10 elegível (Condition.code);
--   * resultado estruturado por item (quantitativo/qualitativo,
--     interpretação, método, faixa de referência, tipo de amostra);
--   * data/hora do resultado (Observation.issued);
--   * responsável técnico do laboratório (performer lotacaoProfissional).
--
-- NÃO destrutiva: apenas ADD COLUMN IF NOT EXISTS. Registros antigos
-- ficam com os novos campos vazios e o builder REL falha localmente
-- (EHR-ERR906) listando o que falta — nada é transmitido inválido.
-- =============================================================================

BEGIN;

ALTER TABLE public.sigtap_procedimentos
  ADD COLUMN IF NOT EXISTS loinc_codigo VARCHAR(20) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS gal_codigo VARCHAR(40) DEFAULT '' NOT NULL;

ALTER TABLE public.lab_solic_mestre
  ADD COLUMN IF NOT EXISTS cid_suspeita_codigo VARCHAR(10) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS cid_suspeita_descricao VARCHAR(200) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS resultado_em TIMESTAMP;

ALTER TABLE public.lab_solic_itens
  ADD COLUMN IF NOT EXISTS resultado_tipo VARCHAR(20) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS resultado_quantidade DOUBLE PRECISION,
  ADD COLUMN IF NOT EXISTS resultado_unidade VARCHAR(50) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS resultado_qualitativo_sistema VARCHAR(200)
    DEFAULT 'http://www.saude.gov.br/fhir/r4/CodeSystem/BRResultadoQualitativoExame' NOT NULL,
  ADD COLUMN IF NOT EXISTS resultado_qualitativo_codigo VARCHAR(20) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS interpretacao_sistema VARCHAR(200)
    DEFAULT 'http://www.saude.gov.br/fhir/r4/CodeSystem/BRResultadoQualitativoExame' NOT NULL,
  ADD COLUMN IF NOT EXISTS interpretacao_codigo VARCHAR(20) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS metodo_analise VARCHAR(500) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS faixa_referencia VARCHAR(500) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS tipo_amostra_sistema VARCHAR(200)
    DEFAULT 'http://www.saude.gov.br/fhir/r4/CodeSystem/BRTipoAmostraGAL' NOT NULL,
  ADD COLUMN IF NOT EXISTS tipo_amostra_codigo VARCHAR(40) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS patogeno_codigo VARCHAR(20) DEFAULT '' NOT NULL;

ALTER TABLE public.lab_laboratorios
  ADD COLUMN IF NOT EXISTS responsavel_tecnico_cns VARCHAR(15) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS responsavel_tecnico_conselho_tipo VARCHAR(10) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS responsavel_tecnico_conselho_uf VARCHAR(2) DEFAULT '' NOT NULL,
  ADD COLUMN IF NOT EXISTS responsavel_tecnico_conselho_numero VARCHAR(30) DEFAULT '' NOT NULL;

COMMIT;
