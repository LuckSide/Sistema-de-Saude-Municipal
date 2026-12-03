"""Cliente HTTP mínimo em Standard Library (urllib) para integrações externas.

Usado pela RNDS/RMDS para evitar dependência adicional no runtime de produção.
Suporta mTLS via ``ssl.SSLContext``, Basic Auth, corpo JSON/form/bytes e
devolve uma resposta uniforme (``status_code``/``text``/``json()``).
"""

from __future__ import annotations

import base64
import json as _json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class HttpErro(Exception):
    pass


class HttpResponse:
    def __init__(
        self,
        status_code: int,
        content: bytes,
        headers: dict[str, str] | None = None,
    ):
        self.status_code = int(status_code)
        self.content = content or b""
        self.headers = headers or {}

    @property
    def text(self) -> str:
        try:
            return self.content.decode("utf-8")
        except Exception:
            return self.content.decode("latin-1", errors="replace")

    def json(self) -> Any:
        return _json.loads(self.text)


class HttpClient:
    """Subconjunto síncrono da interface usada nos testes (``get``/``post``)."""

    def __init__(self, *, ssl_context: ssl.SSLContext | None = None, timeout: float = 20.0):
        self._ctx = ssl_context
        self._timeout = float(timeout)

    def _abrir(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        data: Any = None,
        json: Any = None,
        content: bytes | None = None,
        auth: tuple[str, str] | None = None,
        timeout: float | None = None,
    ) -> HttpResponse:
        hdrs = {str(k): str(v) for k, v in (headers or {}).items() if v is not None}
        if params:
            query = urllib.parse.urlencode(
                {k: v for k, v in params.items() if v is not None}, doseq=True
            )
            url = f"{url}{'&' if '?' in url else '?'}{query}"

        if auth is not None:
            token = base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode("ascii")
            hdrs["Authorization"] = f"Basic {token}"

        corpo: bytes | None = None
        if json is not None:
            corpo = _json.dumps(json, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        elif content is not None:
            corpo = bytes(content)
        elif data is not None:
            if isinstance(data, dict):
                corpo = urllib.parse.urlencode(data, doseq=True).encode("utf-8")
                hdrs.setdefault(
                    "Content-Type", "application/x-www-form-urlencoded"
                )
            elif isinstance(data, str):
                corpo = data.encode("utf-8")
            else:
                corpo = bytes(data)

        req = urllib.request.Request(url=url, data=corpo, headers=hdrs, method=method.upper())
        try:
            with urllib.request.urlopen(
                req, timeout=timeout or self._timeout, context=self._ctx
            ) as resp:
                return HttpResponse(
                    getattr(resp, "status", 200),
                    resp.read(),
                    dict(resp.headers.items()),
                )
        except urllib.error.HTTPError as exc:
            # Erros 4xx/5xx são respostas FHIR/OperationOutcome válidas.
            try:
                conteudo = exc.read()
            except Exception:
                conteudo = b""
            return HttpResponse(exc.code, conteudo, dict(exc.headers.items()) if exc.headers else {})
        except Exception as exc:
            raise HttpErro(f"Falha HTTP {method.upper()} {url}: {exc}") from exc

    def get(self, url: str, **kwargs: Any) -> HttpResponse:
        return self._abrir("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> HttpResponse:
        return self._abrir("POST", url, **kwargs)

    def close(self) -> None:
        return None
