"""FastAPI application factory for the Keitaro Wrapper backend."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.api import api_router
from app.core.config import get_settings
from app.services.cache import TTLCache
from app.services.keitaro_client import KeitaroClient


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Create and dispose of shared resources (Keitaro client, cache)."""

    settings = get_settings()
    client = KeitaroClient(
        settings.keitaro_api_url,
        settings.keitaro_api_key.get_secret_value(),
    )
    app.state.keitaro_client = client
    app.state.reference_cache = TTLCache(ttl=settings.keitaro_cache_ttl_seconds)
    try:
        yield
    finally:
        await client.aclose()


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""

    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(api_router, prefix=settings.api_v1_prefix)

    return app


app = create_app()