"""In-memory TTL cache used to avoid hammering the Keitaro API.

A single ``TTLCache`` instance is shared across the reference-dictionary
endpoints and keyed by resource name (``offers``, ``domains`` ...). Concurrent
misses for the same key are coalesced behind a per-key ``asyncio.Lock`` so a
burst of requests triggers only one upstream call.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

T = TypeVar("T")


class TTLCache:
    """A minimal async-safe time-to-live cache."""

    def __init__(self, ttl: float = 60.0) -> None:
        self._ttl = ttl
        self._store: dict[str, tuple[float, Any]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def get_or_set(
        self,
        key: str,
        loader: Callable[[], Awaitable[T]],
        *,
        force_refresh: bool = False,
    ) -> T:
        """Return the cached value for ``key`` or compute and store it."""

        now = time.monotonic()
        if not force_refresh:
            cached = self._store.get(key)
            if cached is not None and cached[0] > now:
                return cached[1]

        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            # Re-check inside the lock (another coroutine may have filled it).
            now = time.monotonic()
            if not force_refresh:
                cached = self._store.get(key)
                if cached is not None and cached[0] > now:
                    return cached[1]

            value = await loader()
            self._store[key] = (now + self._ttl, value)
            return value

    def clear(self) -> None:
        """Drop every cached entry."""

        self._store.clear()