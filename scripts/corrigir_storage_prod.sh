#!/usr/bin/env bash
# Corrige o docker-compose de produção para persistir os laudos laboratoriais.
#
# Sem volume, os PDFs enviados ficam na camada do container e são apagados a
# cada atualização (docker compose recria o backend). Este script injeta os
# volumes app_storage e app_logs_archive no compose usado pelo atualizar.sh.
#
# Uso (uma única vez, no host de produção):
#   sudo bash scripts/corrigir_storage_prod.sh
#
# É idempotente: se os volumes já existirem, não altera nada.

set -euo pipefail

COMPOSE="${COMPOSE_FILE:-/home/master/sistema-saude-deploy/docker-compose.prod.yml}"

if [ ! -f "$COMPOSE" ]; then
  echo "[ERRO] Compose não encontrado: $COMPOSE" >&2
  exit 1
fi

if grep -q "app_storage:/code/storage" "$COMPOSE"; then
  echo "[OK] Volumes de storage já configurados em $COMPOSE. Nada a fazer."
  exit 0
fi

BACKUP="${COMPOSE}.bak-storage-$(date +%Y%m%d-%H%M%S)"
cp "$COMPOSE" "$BACKUP"
echo "[INFO] Backup criado: $BACKUP"

python3 - "$COMPOSE" <<'PY'
import sys
from pathlib import Path

caminho = Path(sys.argv[1])
linhas = caminho.read_text(encoding="utf-8").splitlines()
saida: list[str] = []
servicos_com_volume: set[str] = set()

MONTAGENS = [
    "      - app_storage:/code/storage",
    "      - app_logs_archive:/code/app/data/logs_archive",
]

for linha in linhas:
    saida.append(linha)
    alvo = None
    if linha.strip() == "container_name: sistema-saude-api-prod":
        alvo = "api"
    elif linha.strip() == "container_name: sistema-saude-worker-prod":
        alvo = "worker"
    if alvo and alvo not in servicos_com_volume:
        saida.append("    volumes:")
        saida.extend(MONTAGENS)
        servicos_com_volume.add(alvo)

if "api" not in servicos_com_volume or "worker" not in servicos_com_volume:
    raise SystemExit(
        "Não encontrei os serviços api/worker no compose. Ajuste manualmente."
    )

# Declara os volumes nomeados no bloco final, se ainda não existirem.
texto = "\n".join(saida)
if not any(l.strip() == "app_storage:" for l in saida):
    # Acrescenta ao bloco volumes: existente (pgdata) ou cria um novo.
    if any(l.strip() == "volumes:" for l in saida):
        saida.extend([
            "  app_storage:",
            "    driver: local",
            "  app_logs_archive:",
            "    driver: local",
        ])
    else:
        saida.extend([
            "",
            "volumes:",
            "  app_storage:",
            "    driver: local",
            "  app_logs_archive:",
            "    driver: local",
        ])
    texto = "\n".join(saida)

caminho.write_text(texto + "\n", encoding="utf-8")
print("[OK] Volumes injetados no compose.")
PY

# Valida a sintaxe do compose (sem subir nada).
if command -v docker >/dev/null 2>&1; then
  ENV_DIR="$(dirname "$COMPOSE")"
  ARGS=(-f "$COMPOSE")
  if [ -f "$ENV_DIR/.env" ]; then
    ARGS+=(--env-file "$ENV_DIR/.env")
  fi
  if docker compose "${ARGS[@]}" config -q; then
    echo "[OK] Sintaxe do compose validada."
  else
    echo "[ERRO] Compose inválido após a alteração. Restaure o backup: $BACKUP" >&2
    exit 1
  fi
fi

echo "[OK] Pronto. Rode agora: cd /home/master/sistema-saude-deploy && sudo ./atualizar.sh"
