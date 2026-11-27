"""Shared pytest fixtures for the backend test-suite.

The pure unit tests (``test_share_calculator`` / ``test_error_handling``) need
no database. The integration tests exercise the FastAPI app against an
**in-memory-style SQLite** database (a temp file, so every connection sees the
same data) with a **fake Keitaro client** — no network, no real tracker.

Dummy settings are injected via environment variables *before* any ``app``
module is imported (``app.core.database`` reads settings at import time). The
real ``.env`` is never read and no secret is ever used.
"""

from __future__ import annotations

import asyncio
import os

# --- Dummy settings (must be set before importing anything under ``app``) ---
os.environ.setdefault("KEITARO_API_URL", "http://keitaro.test/admin_api/v1")
os.environ.setdefault("KEITARO_API_KEY", "test-key-not-a-secret")
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@db:5432/keitaro_wrapper",
)

from typing import Any  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.ext.compiler import compiles  # noqa: E402
from sqlalchemy.dialects.postgresql import JSONB  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool  # noqa: E402

from app.core.database import get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Base  # noqa: E402
from app.services.keitaro_client import KeitaroAPIError, KeitaroNotFound  # noqa: E402


@compiles(JSONB, "sqlite")
def _compile_jsonb_for_sqlite(type_, compiler, **kw):  # noqa: ANN001
    """Render the Postgres-only ``JSONB`` type as plain ``JSON`` on SQLite."""

    return "JSON"


class FakeKeitaroClient:
    """A no-network stand-in for :class:`KeitaroClient`.

    Records every create/update/delete call so tests can assert that the
    local-first create path performs **no** writes, and serves live stream state
    for cancel/fetch from mutable in-memory stores.
    """

    def __init__(self) -> None:
        self.created_campaigns: list[dict[str, Any]] = []
        self.created_streams: list[dict[str, Any]] = []
        self.updated_streams: list[tuple[int, dict[str, Any]]] = []
        self.deleted_campaigns: list[int] = []

        self._next_campaign_id = 5000
        self._next_stream_id = 9000

        self.offers = [
            {"id": 18001, "name": "Offer A"},
            {"id": 18002, "name": "Offer B"},
        ]
        self.domains = [{"id": 1813, "name": "kt-emulator.test"}]
        self.groups = [{"id": 10332, "name": "FORTESTS"}]
        self.sources = [{"id": 836, "name": "FORTESTS"}]

        # Live server state.
        self.live_campaign_streams: dict[int, list[dict[str, Any]]] = {}
        self.streams_by_id: dict[int, dict[str, Any]] = {}
        # Campaigns returned by ``list_campaigns`` (Fetch All).
        self.live_campaigns: list[dict[str, Any]] = []
        # Campaign ids whose ``get_campaign_streams`` should 404 (deleted
        # upstream between the list and the per-campaign read).
        self.notfound_campaign_streams: set[int] = set()

        # Fault-injection flags: when True the matching method raises a
        # KeitaroAPIError (used to test rollback / error-path invariants).
        self.raise_on_create_campaign = False
        self.raise_on_create_stream = False
        self.raise_on_update_stream = False
        self.raise_on_get_stream = False
        self.raise_on_get_campaign_streams = False
        self.raise_on_list_campaigns = False
        self.raise_on_delete_campaign = False
        self.raise_notfound_on_delete_campaign = False

        # Counters (to assert "no Keitaro call happened").
        self.get_campaign_streams_calls = 0

    def _maybe_raise(self, flag: bool) -> None:
        if flag:
            raise KeitaroAPIError(502, "simulated upstream failure")

    # Reference dictionaries -------------------------------------------------
    async def get_offers(self) -> list[dict[str, Any]]:
        return self.offers

    async def get_domains(self) -> list[dict[str, Any]]:
        return self.domains

    async def get_groups(self) -> list[dict[str, Any]]:
        return self.groups

    async def get_traffic_sources(self) -> list[dict[str, Any]]:
        return self.sources

    # Writes -----------------------------------------------------------------
    async def create_campaign(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._maybe_raise(self.raise_on_create_campaign)
        self.created_campaigns.append(payload)
        campaign_id = self._next_campaign_id
        self._next_campaign_id += 1
        return {"id": campaign_id, **payload}

    async def create_stream(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._maybe_raise(self.raise_on_create_stream)
        self.created_streams.append(payload)
        stream_id = self._next_stream_id
        self._next_stream_id += 1
        record = {"id": stream_id, **payload}
        self.streams_by_id[stream_id] = record
        return record

    async def update_stream(
        self, stream_id: int, payload: dict[str, Any]
    ) -> dict[str, Any]:
        self._maybe_raise(self.raise_on_update_stream)
        self.updated_streams.append((stream_id, payload))
        record = self.streams_by_id.setdefault(stream_id, {"id": stream_id})
        record.update(payload)
        return record

    async def delete_campaign(self, campaign_id: int) -> Any:
        if self.raise_notfound_on_delete_campaign:
            raise KeitaroNotFound(404, "campaign not found", "/campaigns")
        self._maybe_raise(self.raise_on_delete_campaign)
        self.deleted_campaigns.append(campaign_id)
        return {}

    # Reads ------------------------------------------------------------------
    async def list_campaigns(self) -> list[dict[str, Any]]:
        self._maybe_raise(self.raise_on_list_campaigns)
        return self.live_campaigns

    async def get_stream(self, stream_id: int) -> dict[str, Any]:
        self._maybe_raise(self.raise_on_get_stream)
        return self.streams_by_id[stream_id]

    async def get_campaign_streams(
        self, campaign_id: int
    ) -> list[dict[str, Any]]:
        self.get_campaign_streams_calls += 1
        self._maybe_raise(self.raise_on_get_campaign_streams)
        if campaign_id in self.notfound_campaign_streams:
            raise KeitaroNotFound(404, "campaign not found", "/campaigns")
        return self.live_campaign_streams.get(campaign_id, [])


@pytest.fixture
def fake_client() -> FakeKeitaroClient:
    return FakeKeitaroClient()


@pytest.fixture
def client(tmp_path, fake_client: FakeKeitaroClient):
    """A FastAPI ``TestClient`` wired to a temp SQLite DB + fake Keitaro."""

    db_path = tmp_path / "test.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path}",
        poolclass=NullPool,
        future=True,
    )
    session_maker = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    async def _create_all() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(_create_all())

    async def _override_get_db():
        async with session_maker() as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        # Replace the lifespan-created real client with the fake *after* startup
        # (endpoints read ``request.app.state.keitaro_client`` per request).
        app.state.keitaro_client = fake_client
        test_client.fake = fake_client  # convenience accessor
        yield test_client

    asyncio.run(engine.dispose())