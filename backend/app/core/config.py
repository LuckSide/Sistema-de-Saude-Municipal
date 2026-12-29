import os

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    DATABASE_URL: str = "postgresql://guape:guape123@localhost:5432/saude_guape"
    SECRET_KEY: str = Field(
        default="troque-esta-chave-em-producao-32chars-min", min_length=32
    )
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480
    FIRST_SUPERUSER: str = "admin"
    FIRST_SUPERUSER_PASSWORD: str = Field(default="admin123", min_length=6)
    CORS_ORIGINS: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    # Pool por worker do Gunicorn. 4 workers × (3 + 12) = no máximo 60 conexões,
    # com poucas conexões ociosas no PostgreSQL em idle.
    DB_POOL_SIZE: int = 3
    DB_MAX_OVERFLOW: int = 12
    DB_POOL_TIMEOUT: int = 10
    DB_POOL_RECYCLE: int = 1800
    GITHUB_OWNER: str = "LuckSide"
    GITHUB_REPO: str = "Sistema-de-Saude-Municipal"
    UPDATE_BRANCH: str = "main"
    # Seguro por padrão: auto-update só liga com UPDATE_ENABLED=true explícito (compose).
    UPDATE_ENABLED: bool = False
    # Seguro por padrão: carga automática da planilha oficial de oxigênio (Guapé) só liga se explicitamente habilitada.
    OXIGENIO_SEED_ENABLED: bool = False
    GITHUB_TOKEN: str = ""


settings = Settings()

APP_URL_PADRAO = "https://sigsm.duckdns.org"


def app_url_publica(request=None, base_url: str = "") -> str:
    """URL pública do sistema para links de WhatsApp, QR e confirmação de viagem."""
    base = (base_url or "").strip().rstrip("/")
    if base:
        return base
    env = (os.getenv("APP_URL", "") or "").strip().rstrip("/")
    if env:
        return env
    if request is not None:
        origin = str(request.base_url).rstrip("/")
        if origin and not origin.startswith("http://testserver"):
            return origin
    return APP_URL_PADRAO
