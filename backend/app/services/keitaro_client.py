"""Thin async wrapper around the Keitaro Admin API v1.

The base URL (including the ``/admin_api/v1`` suffix) and the API key are read
from settings by the caller. The API key is only ever placed in the ``Api-Key``
request header; it is never logged or included in error messages. A private copy
is retained on the instance solely so :func:`redact` can scrub the key out of
any error text (e.g. an upstream that echoes the header back).
"""

from __future__ import annotations

from typing import Any

import httpx

# Placeholder substituted for the API key anywhere it might surface in text.
REDACTED = "***REDACTED***"


def redact(text: str, secret: str | None) -> str:
    """Return ``text`` with any occurrence of ``secret`` replaced.

    This is the last line of defence that guarantees the Keitaro API key can
    never leak through an error message, even if an upstream (or a misbehaving
    proxy) echoes the ``Api-Key`` request header back in its response body.
    Pure and side-effect free so it can be unit-tested in isolation.
    """

    if not secret:
        return text
    return text.replace(secret, REDACTED)


class KeitaroAPIError(Exception):
    """Raised when the Keitaro API returns an error or is unreachable."""

    def __init__(self, status_code: int, message: str, resource: str = "") -> None:
        self.status_code = status_code
        self.message = message
        self.resource = resource
        location = f" [{resource}]" if resource else ""
        super().__init__(f"Keitaro API error {status_code}{location}: {message}")


class KeitaroNotFound(KeitaroAPIError):
    """Raised when Keitaro returns 404 for a resource that no longer exists.

    A distinct subclass so callers (fetch/cancel) can detect a campaign/stream
    that was deleted or archived directly in the Keitaro admin and reconcile the
    orphaned local draft instead of surfacing a generic 502.
    """


class KeitaroClient:
    """Async client for the subset of the Keitaro Admin API we need."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = 30.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        # Kept solely so error text can be scrubbed of the key (see ``redact``);
        # it is otherwise only ever placed in the ``Api-Key`` request header.
        self._api_key = api_key
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            headers={
                "Api-Key": api_key,
                "Accept": "application/json",
            },
            timeout=timeout,
        )

    async def aclose(self) -> None:
        """Close the underlying HTTP connection pool."""

        await self._client.aclose()

    # ------------------------------------------------------------------ #
    # Low-level helpers
    # ------------------------------------------------------------------ #
    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any | None = None,
    ) -> Any:
        try:
            response = await self._client.request(
                method, path, params=params, json=json
            )
        except httpx.HTTPError as exc:  # network / timeout / protocol error
            # Never interpolate request headers (they carry the API key); scrub
            # the key from the exception text as a belt-and-braces measure.
            raise KeitaroAPIError(
                0, redact(f"network error: {exc}", self._api_key), path
            ) from exc

        if response.status_code >= 400:
            # NOTE: never interpolate request headers (they carry the API key).
            # The upstream body is scrubbed of the key before it is surfaced.
            message = redact(response.text[:500], self._api_key)
            if response.status_code == 404:
                raise KeitaroNotFound(404, message, path)
            raise KeitaroAPIError(response.status_code, message, path)

        if not response.content:
            return None
        return response.json()

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return await self._request("GET", path, params=params)

    async def _post(self, path: str, json: Any | None = None) -> Any:
        return await self._request("POST", path, json=json)

    async def _put(self, path: str, json: Any | None = None) -> Any:
        return await self._request("PUT", path, json=json)

    # ------------------------------------------------------------------ #
    # Reference dictionaries
    # ------------------------------------------------------------------ #
    async def get_offers(self) -> list[dict[str, Any]]:
        return await self._get("/offers")

    async def get_domains(self) -> list[dict[str, Any]]:
        return await self._get("/domains")

    async def get_groups(self) -> list[dict[str, Any]]:
        return await self._get("/groups")

    async def get_traffic_sources(self) -> list[dict[str, Any]]:
        return await self._get("/traffic_sources")

    # ------------------------------------------------------------------ #
    # Campaigns & streams
    # ------------------------------------------------------------------ #
    async def list_campaigns(self) -> list[dict[str, Any]]:
        return await self._get("/campaigns")

    async def create_campaign(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._post("/campaigns", json=payload)

    async def create_stream(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._post("/streams", json=payload)

    async def get_campaign_streams(
        self, campaign_id: int
    ) -> list[dict[str, Any]]:
        return await self._get(f"/campaigns/{campaign_id}/streams")

    async def get_stream(self, stream_id: int) -> dict[str, Any]:
        """Fetch a single live stream (with its offers) from Keitaro."""

        return await self._get(f"/streams/{stream_id}")

    async def update_stream(
        self, stream_id: int, payload: dict[str, Any]
    ) -> dict[str, Any]:
        return await self._put(f"/streams/{stream_id}", json=payload)

    async def delete_campaign(self, campaign_id: int) -> Any:
        """Archive/delete a campaign in Keitaro (``DELETE /campaigns/{id}``).

        The Admin API archives the campaign and returns ``200`` even when it is
        already gone, so a :class:`KeitaroNotFound` is not normally raised here;
        callers still treat it as "already deleted" defensively.
        """

        return await self._request("DELETE", f"/campaigns/{campaign_id}")