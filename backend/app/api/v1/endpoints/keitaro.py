"""Reference-dictionary proxy endpoints with a 60s in-memory TTL cache."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request

from app.services.keitaro_client import KeitaroAPIError

router = APIRouter()


@router.get("/keitaro/{resource}", summary="Keitaro reference dictionary")
async def get_reference(
    resource: str,
    request: Request,
    force_refresh: bool = False,
) -> list[Any]:
    """Proxy a Keitaro reference dictionary, cached for 60 seconds.

    ``resource`` must be one of ``offers``, ``domains``, ``groups`` or
    ``traffic_sources``. Pass ``?force_refresh=true`` to bypass the cache.

    The response is the plain list of reference rows (``[...]``) so it matches
    the frontend TypeScript types (``OfferRef[]`` / ``DomainRef[]`` / ...). The
    ``resource``/``count`` metadata is intentionally not wrapped around the list.
    """

    client = request.app.state.keitaro_client
    cache = request.app.state.reference_cache

    loaders: dict[str, Callable[[], Any]] = {
        "offers": client.get_offers,
        "domains": client.get_domains,
        "groups": client.get_groups,
        "traffic_sources": client.get_traffic_sources,
    }

    loader = loaders.get(resource)
    if loader is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"Unknown reference resource '{resource}'. "
                "Expected one of: offers, domains, groups, traffic_sources."
            ),
        )

    try:
        data = await cache.get_or_set(
            resource, loader, force_refresh=force_refresh
        )
    except KeitaroAPIError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Upstream Keitaro error: {exc.message}",
        ) from exc

    # Return the plain list so the response shape matches the frontend types.
    # (Upstream is always a list; guard defensively if it ever is not.)
    return data if isinstance(data, list) else []