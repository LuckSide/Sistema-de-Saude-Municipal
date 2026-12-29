"""Checagem de atualizações via GitHub + disparo de auto-update (só comandos whitelist)."""

import json
import time
import urllib.request
from datetime import datetime, timezone

from app.core.config import settings
from app.core.version import APP_VERSION, commit_local

_CACHE: dict = {"em": 0.0, "dados": None}
CACHE_SEGUNDOS = 300


def _github_get(url: str) -> dict | list | None:
    req = urllib.request.Request(
        url, headers={"User-Agent": "saude-municipal-update", "Accept": "application/vnd.github+json"}
    )
    if settings.GITHUB_TOKEN:
        req.add_header("Authorization", f"Bearer {settings.GITHUB_TOKEN}")
    try:
        with urllib.request.urlopen(req, timeout=10) as res:
            return json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        # 404 anônimo = repo privado ou inexistente; 401/403/429 = token/rate-limit
        _CACHE["http_status"] = e.code
        return None
    except Exception:
        _CACHE["http_status"] = 0
        return None


def verificar_atualizacoes(forcar: bool = False) -> dict:
    agora = time.time()
    if not forcar and _CACHE["dados"] and (agora - _CACHE["em"]) < CACHE_SEGUNDOS:
        return _CACHE["dados"]

    owner, repo = settings.GITHUB_OWNER, settings.GITHUB_REPO
    branch = settings.UPDATE_BRANCH
    local = commit_local()
    remoto: str | None = None
    release: str | None = None
    release_url: str | None = None
    erro: str | None = None

    if not settings.UPDATE_ENABLED:
        # Check continua funcionando p/ alerta; só execução fica bloqueada.
        # Erro de execução aparece só no POST /executar, não aqui.
        pass

    # Compara SHA local x remoto (fonte: branch main) — sempre, mesmo com auto-update off
    data = _github_get(f"https://api.github.com/repos/{owner}/{repo}/commits/{branch}")
    if isinstance(data, dict) and data.get("sha"):
        remoto = data["sha"]
    elif _CACHE.get("http_status") == 404 and not settings.GITHUB_TOKEN:
        erro = "Repo privado ou inexistente — configure GITHUB_TOKEN p/ checar (admin)"
    else:
        erro = "Falha ao consultar GitHub (rede ou repo inexistente)"
    # Release latest só p/ exibir tag/link (não bloqueia)
    rel = _github_get(f"https://api.github.com/repos/{owner}/{repo}/releases/latest")
    if isinstance(rel, dict) and rel.get("tag_name"):
        release = rel["tag_name"]
        release_url = rel.get("html_url")

    tem_update = bool(local and remoto and local != remoto)
    out = {
        "versao": APP_VERSION,
        "atual": not tem_update,
        "tem_atualizacao": tem_update,
        "commit_local": local[:12] if local else None,
        "commit_remoto": remoto[:12] if remoto else None,
        "release": release,
        "release_url": release_url,
        "branch": branch,
        "repo": f"{owner}/{repo}",
        "verificado_em": datetime.now(timezone.utc).isoformat(),
        "erro": erro,
        "update_enabled": bool(settings.UPDATE_ENABLED),
    }
    _CACHE["em"] = agora
    _CACHE["dados"] = out
    return out



