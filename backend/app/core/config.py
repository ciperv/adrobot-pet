"""Application settings loaded from the environment / ``.env`` file.

Security note: ``KEITARO_API_KEY`` is stored as a ``SecretStr`` so that it is
never accidentally rendered in logs, tracebacks or ``repr`` output. Call
``get_secret_value()`` only at the point where the header value is required.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the Keitaro Wrapper backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Application ---
    app_name: str = "Keitaro Wrapper API"
    api_v1_prefix: str = "/api/v1"

    # --- Keitaro Admin API ---
    # Base URL already includes the ``/admin_api/v1`` suffix.
    keitaro_api_url: str
    keitaro_api_key: SecretStr

    # --- Database (async SQLAlchemy + asyncpg) ---
    database_url: str

    # --- CORS ---
    # Comma-separated list of allowed browser origins.
    backend_cors_origins: str = "http://localhost:5173,http://localhost:3000"

    # --- Reference cache ---
    keitaro_cache_ttl_seconds: int = 60

    @property
    def cors_origins(self) -> list[str]:
        """Return the merged, de-duplicated list of allowed CORS origins.

        Always includes the local Vite/React dev origins plus docker-internal
        service origins so the stack works both behind the Vite proxy and when
        the browser talks to the backend directly.
        """

        configured = [
            origin.strip()
            for origin in self.backend_cors_origins.split(",")
            if origin.strip()
        ]
        docker_internal = [
            "http://localhost:5173",
            "http://localhost:3000",
            "http://frontend:5173",
            "http://backend:8000",
        ]

        merged: list[str] = []
        for origin in (*configured, *docker_internal):
            if origin not in merged:
                merged.append(origin)
        return merged


@lru_cache
def get_settings() -> Settings:
    """Return a cached ``Settings`` instance."""

    return Settings()