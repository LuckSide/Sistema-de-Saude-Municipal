"""Configuração de Produção para Gunicorn + Uvicorn Workers.

Dimensionado para suportar alta concorrência (100+ usuários simultâneos)
com reciclagem segura de workers e controle de concorrência.
"""

import multiprocessing
import os

# Número de workers: no máximo 4 (o suficiente para o banco e para o volume
# de usuários) e nunca mais do que CPUs disponíveis. A fórmula antiga
# (2 × CPU + 1) criava 17 workers em um host de 8 CPUs, multiplicando pools de
# banco e threads de background por 17.
cpu_count = multiprocessing.cpu_count() or 1
default_workers = max(2, min(4, cpu_count))
workers = int(os.environ.get("GUNICORN_WORKERS", default_workers))

# Classe do worker ASGI
worker_class = "uvicorn.workers.UvicornWorker"

# Endereço de escuta
bind = os.environ.get("GUNICORN_BIND", "0.0.0.0:8000")

# Conexões simultâneas por worker (Uvicorn gerencia via asyncio)
worker_connections = int(os.environ.get("GUNICORN_WORKER_CONNECTIONS", 1000))

# Prevenção de vazamento de memória: reinicia o worker suavemente após N requisições
max_requests = int(os.environ.get("GUNICORN_MAX_REQUESTS", 1500))
max_requests_jitter = int(os.environ.get("GUNICORN_MAX_REQUESTS_JITTER", 200))

# Timeouts
timeout = int(os.environ.get("GUNICORN_TIMEOUT", 120))
keepalive = int(os.environ.get("GUNICORN_KEEPALIVE", 65))
graceful_timeout = int(os.environ.get("GUNICORN_GRACEFUL_TIMEOUT", 30))

# Heartbeat do master em memória (evita I/O em disco no /tmp do container).
worker_tmp_dir = os.environ.get("GUNICORN_WORKER_TMP_DIR", "/dev/shm")

# Importa a aplicação uma vez no master e compartilha as páginas de código
# entre os workers (menos RAM). Seguro porque nenhuma conexão de banco é
# aberta no import: o pool é criado sob demanda e o master o descarta antes
# do fork (ver on_starting).
preload_app = os.environ.get("GUNICORN_PRELOAD", "true").strip().lower() in (
    "1",
    "true",
    "yes",
    "sim",
    "on",
)


def on_starting(server):
    """Inicializa o schema UMA vez no master, antes do fork.

    Sem isso cada um dos workers executa `init_db()` (DDL + seeds + backfills)
    em sequência, segurando o startup e queimando CPU em todo deploy. O env
    `DB_INITIALIZED` é herdado pelos workers, que então pulam a rotina.
    """
    if os.environ.get("GUNICORN_INIT_DB_ON_START", "true").strip().lower() not in (
        "1",
        "true",
        "yes",
        "sim",
        "on",
    ):
        return
    try:
        from app.db.session import init_db

        init_db()
        os.environ["DB_INITIALIZED"] = "1"
    except Exception as exc:  # workers tentam de novo no lifespan
        print(f"[gunicorn] init_db no master falhou: {exc}", flush=True)
    finally:
        # CRÍTICO: o master não pode forkar workers com conexões abertas no
        # pool (elas seriam compartilhadas entre processos). Zera o pool.
        try:
            from app.db.session import engine

            engine.dispose()
        except Exception:
            pass

# Logs
accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")
access_log_format = '%(h)s %(l)s %(u)s %(t)s "%(r)s" %(s)s %(b)s "%(f)s" "%(a)s" %(L)ss'

# Headers e segurança de proxy reverso (Nginx interno na rede Docker app-network;
# Gunicorn 23.0.0 não suporta blocos CIDR em proxy_allow_ips/forwarded_allow_ips)
forwarded_allow_ips = os.environ.get("GUNICORN_FORWARDED_ALLOW_IPS", "*")
proxy_allow_ips = os.environ.get("GUNICORN_PROXY_ALLOW_IPS", "*")
secure_scheme_headers = {
    "X-FORWARDED-PROTOCOL": "ssl",
    "X-FORWARDED-PROTO": "https",
    "X-FORWARDED-SSL": "on",
}
