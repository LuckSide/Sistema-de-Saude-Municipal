# Desempenho e uso de recursos — análise e correções

Data: 01/12/2026

## 1. Resumo

O gargalo não era o volume de acessos: era **trabalho pesado rodando dentro de cada
worker web** e **buscas que não usavam índice**. As correções abaixo isolam as
rotinas de background em um processo próprio, criam índices de busca por trecho e
reduzem o custo de inicialização e de conexões ociosas com o PostgreSQL.

## 2. Correções ao diagnóstico anterior

| Achado anterior | O que os dados mostram |
|---|---|
| "17 workers do Gunicorn" | O `ps` mostra **1 master + 4 workers** (`GUNICORN_WORKERS=4`). A fórmula `2×CPU+1` só valeria sem a variável definida. |
| "Processo usbmux suspeito / pode ser do PEC" | É o **próprio container da API**. O usuário `appuser` (UID 100) do Alpine aparece no host como `usbmux` (UID 100). Não é malware nem e-SUS. |
| "API com 204% de CPU em idle" | O `ps` mostra ~11% por worker (~44% de um núcleo somando os 4). Os 204% são **picos** durante sincronizações/higienização disparadas no boot, não consumo constante. |
| "Servidor com 3 containers" | Correto, mas agora são **4** com o `worker` dedicado. |

## 3. Causas encontradas no código

1. **`init_db()` rodava em cada worker** (4×) a cada boot **e a cada reciclagem**
   (`max_requests=1500`), repetindo DDL, seeds e backfills.
2. **Higienização pesada** (árvore SIGTAP, unificação de CBOs, deduplicação global
   de pacientes) subia uma thread **em cada worker**, a cada reinício, sem throttle.
3. **Loops de background** (PEC, SIGTAP/SIA, WhatsApp) subiam **em cada worker**,
   multiplicando polling e disputando CPU com login/buscas; sincronizações
   agendadas eram disparadas logo após o boot (ex.: virada de mês do SIGTAP).
4. **Advisory locks em conexões do pool**: o `pg_advisory_unlock` podia rodar em
   outra conexão e gerar `WARNING: you don't own a lock of type ExclusiveLock`;
   em erro de aquisição o código assumia liderança (`eh_lider = True`), permitindo
   sincronizações simultâneas ("thundering herd").
5. **Buscas com `ILIKE '%termo%'` sem índice adequado**: B-tree não atende busca
   por trecho, então cada tecla fazia *seq scan* em pacientes/usuários/SIGTAP.
6. **Pool grande por worker** (15 + 15): até 60 conexões ociosas no PostgreSQL.
7. **Nginx limitava login a 5 req/min por IP**. Em rede municipal com NAT (um IP
   público para todos), trocas de turno tomavam **429** — e a tela mostrava
   "usuário ou senha inválidos".
8. **Login chamava `/api/me` duas vezes** (contexto + tela).
9. **Corrida no primeiro boot**: dois workers podiam criar o superusuário e um
   caía com `UNIQUE constraint failed`.

## 4. O que mudou

| Área | Mudança | Efeito |
|---|---|---|
| Boot | `init_db()` roda **uma vez no master** do Gunicorn (`GUNICORN_INIT_DB_ON_START`); workers herdam `DB_INITIALIZED` e pulam | Startup ~4× mais leve; sem DDL a cada reciclagem |
| Background | Novo serviço `worker` (`python -m app.worker_main`) com 1 CPU; API sobe com `BACKGROUND_WORKERS_ENABLED=false` | Sincronizações/higienização não tiram CPU de login/buscas |
| Higienização | Roda só no `worker`, com throttle de 24 h (`system_settings.higienizacao_executada_em`) | Sem deduplicação global a cada reinício |
| Locks | Helper `app/db/advisory.py` usa conexão dedicada e só libera o que adquiriu | Fim do warning de lock e de sincronizações duplicadas |
| Busca | Extensão `pg_trgm` + função `sa_search_norm` + índices GIN (`app/db/indices_busca.py`, migration 004) | `%termo%` passa a usar índice |
| Pool | 3 + 12 por worker; `pool_use_lifo`; `max_connections=120` | Menos conexões ociosas e menos memória no banco |
| Logout/Login web | Nginx `auth_limit` 5 r/m → 60 r/m (burst 30); mensagem real de 429/rede; um `/api/me` a menos | Login previsível em troca de turno |
| Superuser | `IntegrityError` tratado na criação concorrente | Boot não falha em banco novo |
| Gunicorn | Máx. 4 workers, `preload_app` e pool descartado antes do fork | Menos RAM por worker e fork seguro |

## 5. Como aplicar em produção

```bash
# 1. Atualizar o código no servidor (git pull / script de atualização)
# 2. Rebuild e subir (cria o serviço worker)
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml ps

# 3. Acompanhar o boot (índices são criados em segundo plano)
docker compose -f docker-compose.prod.yml logs -f backend
docker compose -f docker-compose.prod.yml logs -f worker
```

Os índices também podem ser aplicados manualmente, fora de transação:

```bash
psql "$DATABASE_URL" -f backend/migrations/004_indices_busca_trgm.sql
```

## 6. Verificação

```bash
# Consumo por container (repetir algumas vezes; --no-stream é uma amostra)
docker stats --no-stream

# Conexões ociosas no PostgreSQL
docker exec -it sistema-saude-db-prod psql -U guape -d saude_guape -c \
  "SELECT state, count(*) FROM pg_stat_activity GROUP BY state;"

# Índices de busca criados
docker exec -it sistema-saude-db-prod psql -U guape -d saude_guape -c \
  "SELECT indexname FROM pg_indexes WHERE indexname LIKE '%_trgm';"

# Uma busca deve mostrar Bitmap Index Scan (e não Seq Scan)
docker exec -it sistema-saude-db-prod psql -U guape -d saude_guape -c \
  "EXPLAIN (ANALYZE, BUFFERS) SELECT id FROM tfd_pacientes WHERE sa_search_norm(nome) ILIKE '%maria%';"
```

## 7. Pendências (fora do escopo desta correção)

- **`duplicate key ... uq_tfd_especialidades_cbo`**: `unificar_cbos_duplicados`
  (`backend/app/services/cbo_normalizacao.py`) tenta atribuir a um registro um CBO
  que já pertence a outro. A rotina é revertida e o erro se repete. Precisa de
  correção no algoritmo de merge (fora do escopo de desempenho).
- **Limpeza do Docker**: `docker builder prune -a -f` (~5 GB) e
  `docker image prune -a -f` (remove imagens `rollback-backup-*` e dangling).
  Conferir antes se as imagens de rollback ainda são necessárias.
- **e-SUS PEC no host**: Java com `-Xmx8192M` reserva até 8 GB. Avaliar reduzir
  para 4 GB se o uso real permitir; ele não faz parte deste repositório.
- **`/api/me` por requisição**: cada chamada valida o token no banco
  (`token_version`). Se o volume crescer, avaliar cache curto por worker.
