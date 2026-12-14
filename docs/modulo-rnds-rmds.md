# RNDS e RMDS — Operação e Prontidão

## RNDS (Ministério da Saúde / FHIR R4)

- **Ambientes**: `homologacao` (`ehr-auth-hmg`/`ehr-services.hmg`) e `producao`
  regional MG (`mg-ehr-auth`/`mg-ehr-services`). URLs podem ser sobrescritas
  em Configurações → RNDS ou por `RNDS_AUTH_URL` / `RNDS_SERVICES_URL`.
- **mTLS**: certificado ICP-Brasil e chave privada em PEM são validados quanto a
  legibilidade, expiração e correspondência antes de abrir a conexão. Em
  Configurações → RNDS é possível importar o certificado A1 (.pfx/.p12) com a
  senha: o servidor extrai certificado (com a cadeia, se houver) e chave para
  PEM sem senha e não armazena o arquivo nem a senha.
- **Headers EHR Services**: `X-Authorization-Server: Bearer <token>`,
  `Authorization: <CNS do profissional>` (15 dígitos, módulo 11) e
  `Content-Type: application/fhir+json`.
- **Token**: OAuth2 `client_credentials` em `POST <auth>/token`, com cache em
  memória e renovação antecipada.
- **Envios**: `REL` (prioritário), `RAC` e `RIRA`. Cada Bundle tem
  `identifier.system = .../NamingSystem/BRRNDS-<CNES>` e `value` único,
  persistido em `rnds_envio_logs`; reenvio do mesmo Bundle é bloqueado
  (`EHR-ERR866`). CNES/CBO inválidos retornam `EHR-ERR906`.
- **Automação**: em Configurações → RNDS, habilite o enfileiramento automático
  de resultados `REALIZADO`. O worker processa a fila com `pg_advisory_lock`.
- **Reprocessamento**: rejeições guardam o `OperationOutcome` e o Bundle
  original para reenvio fiel pela tela de Integrações.

## RMDS (SES-MG / Resolução SES/MG nº 11.569/2026)

- **Complementaridade**: resultados laboratoriais já aceitos pela RNDS são
  ignorados no pacote RMDS (`origem_rnds` + política anti-duplicidade).
- **Domínios**: Regulação/TFD, Assistência Farmacêutica, Encaminhamentos /
  Teleconsultoria e Devolutiva da Rede.
- **Governança**: status de adesão, Termo de Adesão, Ponto Focal titular e
  suplente e Unidade Regional (padrão `SRS Passos`).
- **Dois modos**:
  1. API push/sync (`OAuth2`/token/mTLS parametrizável) com worker protegido
     por advisory lock;
  2. Exportação em lote por competência: ZIP com `dados.json`,
     `registros.csv`, `manifest.json` e SHA-256 por arquivo/pacote.
- **Devolutiva**: `POST /api/integracoes/rmds/devolutiva` ingere eventos e
  vincula por CPF/CNS ao paciente unificado do PEC. Eventos sem
  correspondência ficam `nao_vinculado` — nenhum paciente é criado
  automaticamente.
- **Transparência**: a aba **Linha do Tempo na Rede (RMDS)** no prontuário
  exibe os eventos externos com data, estabelecimento, profissional e hash de
  integridade.

## Migração aditiva

`backend/migrations/005_rnds_rmds.sql` cria as tabelas `rnds_envio_logs`,
`rmds_remessas`, `rmds_envio_logs` e `rmds_devolutiva_eventos`, adiciona
colunas de configuração e aplica RLS no mesmo padrão da migration 001.
É idempotente: `CREATE TABLE IF NOT EXISTS` / `ADD COLUMN IF NOT EXISTS`.
