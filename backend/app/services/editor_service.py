"""Module 2 — the stream editor and two-way synchronisation.

These coroutines mutate the local draft state (the ``Stream`` / ``StreamOffer``
rows) and keep ``Stream.is_dirty`` in sync with the user's intent. All weight
maths is delegated to :mod:`app.services.share_calculator` (pure, unit-tested).

Every function that changes the draft sets ``stream.is_dirty = True`` and
commits in a single transaction; on failure the transaction is rolled back and
the exception propagates to the API layer. ``push_stream`` and ``fetch_streams``
talk to Keitaro through :class:`~app.services.keitaro_client.KeitaroClient`.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.campaign import Campaign
from app.models.stream import Stream
from app.models.stream_offer import OfferStatus, StreamOffer
from app.services import share_calculator as calc
from app.services.keitaro_client import KeitaroAPIError, KeitaroClient


class EditorError(Exception):
    """Raised for editor operations that conflict with the current state."""


async def _commit(db: AsyncSession) -> None:
    await db.commit()


async def _rollback(db: AsyncSession) -> None:
    await db.rollback()


async def _reload_campaign(db: AsyncSession, campaign_id: int) -> Campaign:
    """Reload a campaign with nested streams + offers after a mutation.

    This is the single source of truth for editor responses: every mutating
    operation returns the freshly reloaded :class:`Campaign` (with
    ``selectinload(streams + offers)``) so the frontend can re-apply the whole
    campaign tree from one consistent payload.
    """

    stmt = (
        select(Campaign)
        .options(selectinload(Campaign.streams).selectinload(Stream.offers))
        .where(Campaign.id == campaign_id)
    )
    result = await db.execute(stmt)
    return result.scalar_one()


def _find_offer(stream: Stream, offer_id: int) -> StreamOffer | None:
    return next(
        (offer for offer in stream.offers if offer.offer_id == offer_id), None
    )


# --------------------------------------------------------------------------- #
# Add / remove / bring-back
# --------------------------------------------------------------------------- #
async def add_offer(
    db: AsyncSession,
    stream: Stream,
    *,
    offer_id: int,
    offer_name: str | None = None,
) -> Campaign:
    """Add a new offer or restore a removed one, then recalculate weights."""

    try:
        existing = _find_offer(stream, offer_id)
        if existing is not None:
            if calc.is_active(existing):
                # Already active — idempotent no-op, keep the stream clean.
                await _commit(db)
                return await _reload_campaign(db, stream.campaign_id)
            calc.bring_back(existing, OfferStatus.active)
        else:
            existing = StreamOffer(
                stream_id=stream.id,
                offer_id=offer_id,
                offer_name=offer_name or str(offer_id),
                current_share=0,
                synced_share=0,
                is_pinned=False,
                status=OfferStatus.active,
                synced_status=None,
            )
            stream.offers.append(existing)

        calc.recalc(stream.offers)
        stream.is_dirty = True
        await _commit(db)
        return await _reload_campaign(db, stream.campaign_id)
    except Exception:
        await _rollback(db)
        raise


async def remove_offer(
    db: AsyncSession, stream: Stream, offer_id: int
) -> Campaign:
    """Soft-remove an offer and redistribute its weight among the rest."""

    offer = _find_offer(stream, offer_id)
    if offer is None:
        raise EditorError(f"Offer {offer_id} is not part of this stream.")

    try:
        calc.remove_offer(offer, OfferStatus.removed)
        calc.recalc(stream.offers)
        stream.is_dirty = True
        await _commit(db)
        return await _reload_campaign(db, stream.campaign_id)
    except Exception:
        await _rollback(db)
        raise


async def bring_back_offer(
    db: AsyncSession, stream: Stream, offer_id: int
) -> Campaign:
    """Restore a removed offer to active and recalculate weights."""

    offer = _find_offer(stream, offer_id)
    if offer is None:
        raise EditorError(f"Offer {offer_id} is not part of this stream.")
    if calc.is_active(offer):
        raise EditorError(f"Offer {offer_id} is already active.")

    try:
        calc.bring_back(offer, OfferStatus.active)
        calc.recalc(stream.offers)
        stream.is_dirty = True
        await _commit(db)
        return await _reload_campaign(db, stream.campaign_id)
    except Exception:
        await _rollback(db)
        raise


async def update_offer(
    db: AsyncSession,
    stream: Stream,
    offer_id: int,
    *,
    current_share: int | None = None,
    is_pinned: bool | None = None,
) -> Campaign:
    """Patch an offer's manual share and/or pinned flag, then recalculate.

    ``current_share`` is validated/clamped against ``100 - sum(other pinned)``
    by :func:`share_calculator.set_share`. When an explicit ``current_share`` is
    supplied without an explicit ``is_pinned``, the offer is **auto-pinned** so
    the entered value is authoritative and survives the subsequent recalc
    (which would otherwise redistribute unpinned weight evenly). An explicit
    ``is_pinned`` in the payload always wins.
    """

    offer = _find_offer(stream, offer_id)
    if offer is None:
        raise EditorError(f"Offer {offer_id} is not part of this stream.")
    if current_share is None and is_pinned is None:
        raise EditorError("Provide 'current_share' and/or 'is_pinned' to patch.")

    try:
        # An explicit manual share is authoritative: pin the offer (unless the
        # client sent an explicit is_pinned) so recalc keeps the entered value.
        if current_share is not None and is_pinned is None:
            is_pinned = True
        if is_pinned is not None:
            offer.is_pinned = is_pinned
        if current_share is not None:
            calc.set_share(offer, current_share, stream.offers, clamp=True)
        calc.recalc(stream.offers)
        stream.is_dirty = True
        await _commit(db)
        return await _reload_campaign(db, stream.campaign_id)
    except Exception:
        # Single rollback path for both ShareCalculationError and any other
        # failure; the API layer maps ShareCalculationError to HTTP 422.
        await _rollback(db)
        raise


# --------------------------------------------------------------------------- #
# Cancel (rollback to synced state)
# --------------------------------------------------------------------------- #
async def cancel_stream(db: AsyncSession, stream: Stream) -> Campaign:
    """Roll the stream back to its last synced state and clear the dirty flag.

    ``current_share`` / ``status`` are restored from ``synced_*``. Rows that were
    added locally and never pushed (``synced_status is None``) are deleted.

    Note (intended behaviour): there is no ``synced_pinned`` column, so Cancel
    also resets ``is_pinned = False`` on every rolled-back offer — pins are a
    draft-only concept and do not survive a Cancel. This is documented in the
    README.
    """

    try:
        for offer in list(stream.offers):
            if offer.synced_status is None:
                stream.offers.remove(offer)
                await db.delete(offer)
            else:
                offer.current_share = offer.synced_share
                offer.status = offer.synced_status
                # Pins are draft-only: Cancel drops them (no synced_pinned).
                offer.is_pinned = False
        stream.is_dirty = False
        await _commit(db)
        return await _reload_campaign(db, stream.campaign_id)
    except Exception:
        await _rollback(db)
        raise


# --------------------------------------------------------------------------- #
# Push to Keitaro
# --------------------------------------------------------------------------- #
def _build_stream_update_payload(stream: Stream) -> dict[str, Any]:
    """Build the ``PUT /streams/{id}`` body from the local active offers."""

    active_offers = [
        {"offer_id": offer.offer_id, "share": offer.current_share, "state": "active"}
        for offer in stream.offers
        if calc.is_active(offer)
    ]
    return {
        "name": stream.name,
        "type": "regular",
        "position": stream.position,
        "schema": stream.schema,
        "action_type": "http",
        "offers": active_offers,
    }


async def push_stream(
    db: AsyncSession, stream: Stream, client: KeitaroClient
) -> Campaign:
    """Push the active offers' ``current_share`` to Keitaro.

    On success ``synced_share`` / ``synced_status`` are refreshed and the stream
    is marked clean. On a Keitaro error the transaction is rolled back, leaving
    ``is_dirty`` untouched (``True``) so the user can retry.
    """

    payload = _build_stream_update_payload(stream)
    try:
        await client.update_stream(stream.keitaro_id, payload)
    except KeitaroAPIError:
        await _rollback(db)
        raise

    try:
        for offer in stream.offers:
            offer.synced_share = offer.current_share
            offer.synced_status = offer.status
        stream.is_dirty = False
        await _commit(db)
        return await _reload_campaign(db, stream.campaign_id)
    except Exception:
        await _rollback(db)
        raise


# --------------------------------------------------------------------------- #
# Fetch streams from Keitaro
# --------------------------------------------------------------------------- #
def _kt_offers(kt_stream: dict[str, Any]) -> dict[int, int]:
    """Map ``offer_id -> share`` from a Keitaro stream payload."""

    result: dict[int, int] = {}
    for offer in kt_stream.get("offers") or []:
        try:
            result[int(offer["offer_id"])] = int(offer.get("share", 0))
        except (KeyError, TypeError, ValueError):
            continue
    return result


async def fetch_streams(
    db: AsyncSession, campaign: Any, client: KeitaroClient
) -> Any:
    """Synchronise local streams/offers with the live Keitaro campaign.

    * Offers present in Keitaro are upserted as ``active`` with
      ``synced_share = current_share = share_from_kt``.
    * Local ``active`` offers missing from Keitaro become ``removed`` with
      ``synced_status = removed`` and zeroed weights.
    * New Keitaro offers not yet tracked locally are created as ``active``.
    * Every touched stream is marked clean (``is_dirty = False``).
    """

    try:
        kt_streams = await client.get_campaign_streams(campaign.keitaro_id)
    except KeitaroAPIError:
        await _rollback(db)
        raise

    # Best-effort offer-name dictionary so freshly created offers get a real
    # name instead of the numeric ID. Falls back to str(id) when unavailable.
    offer_names: dict[int, str] = {}
    try:
        for offer in await client.get_offers() or []:
            try:
                offer_names[int(offer["id"])] = str(offer.get("name") or offer["id"])
            except (KeyError, TypeError, ValueError):
                continue
    except KeitaroAPIError:
        offer_names = {}

    kt_by_id = {
        int(kt_stream["id"]): kt_stream
        for kt_stream in kt_streams
        if "id" in kt_stream
    }

    try:
        for stream in campaign.streams:
            kt_stream = kt_by_id.get(stream.keitaro_id)
            if kt_stream is None:
                # Stream vanished upstream: leave it untouched.
                continue

            kt_offer_map = _kt_offers(kt_stream)
            local_by_offer = {offer.offer_id: offer for offer in stream.offers}

            for offer_id, share in kt_offer_map.items():
                local = local_by_offer.get(offer_id)
                if local is None:
                    stream.offers.append(
                        StreamOffer(
                            stream_id=stream.id,
                            offer_id=offer_id,
                            offer_name=offer_names.get(offer_id, str(offer_id)),
                            current_share=share,
                            synced_share=share,
                            is_pinned=False,
                            status=OfferStatus.active,
                            synced_status=OfferStatus.active,
                        )
                    )
                else:
                    local.current_share = share
                    local.synced_share = share
                    local.status = OfferStatus.active
                    local.synced_status = OfferStatus.active

            # Local active offers that disappeared from Keitaro -> removed.
            for offer in stream.offers:
                if calc.is_active(offer) and offer.offer_id not in kt_offer_map:
                    offer.status = OfferStatus.removed
                    offer.synced_status = OfferStatus.removed
                    offer.current_share = 0
                    offer.synced_share = 0
                    offer.is_pinned = False

            stream.is_dirty = False

        await _commit(db)
        return campaign
    except Exception:
        await _rollback(db)
        raise