"""FastAPI application factory for the Keitaro Wrapper backend."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.api import api_router
from app.core.config import get_settings
from app.services.cache import TTLCache
from app.services.keitaro_client import KeitaroAPIError, KeitaroClient

logger = logging.getLogger("app.main")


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

    # --- Global error handling ------------------------------------------- #
    # Defense-in-depth: any KeitaroAPIError that escapes an endpoint becomes a
    # clean 502 whose message is already scrubbed of the API key by the client.
    # (Endpoints that talk to Keitaro already catch it for richer context; this
    # is the safety net for any path that forgets to.)
    @app.exception_handler(KeitaroAPIError)
    async def _keitaro_error_handler(
        request: Request, exc: KeitaroAPIError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=502,
            content={
                "detail": f"Upstream Keitaro error: {exc.message}",
            },
        )

    # Catch-all: unexpected exceptions return a generic 500 without leaking
    # internals, file paths or stack traces to the client. The full traceback
    # is logged server-side (it never contains the API key).
    @app.exception_handler(Exception)
    async def _unhandled_error_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        logger.exception(
            "Unhandled error on %s %s: %s",
            request.method,
            request.url.path,
            exc,
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error."},
        )

    return app


app = create_app()