"""Module 2 — the stream editor and two-way synchronisation (local-first).

The local Postgres database is the primary **draft** store. The editor mutates
local ``Stream`` / ``StreamOffer`` rows and keeps ``Stream.is_dirty`` in sync
with the user's intent; nothing is written to Keitaro until the user explicitly
clicks "Push to KT".

Weight maths is delegated to :mod:`app.services.share_calculator` (pure,
unit-tested).

Every local mutation sets ``stream.is_dirty = True`` and commits in a single
transaction; on failure the transaction is rolled back and the exception
propagates to the API layer.

Keitaro is touched in exactly three places:

* :func:`push_stream` — the **only** write path. The first push of a draft
  campaign materialises the campaign and all of its streams on the server, then
  updates the target stream.
* :func:`cancel_stream` / :func:`cancel_campaign` — read the **live** server
  state and overwrite the local draft from it (or delete a never-pushed draft).
* :func:`fetch_streams` — live read that mirrors the server into the draft.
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
from app.services.campaign_service import (
    REDIRECT_URL,
    _resolve_domain_id,
    _resolve_group_id,
    _resolve_traffic_source_id,
)
from app.services.keitaro_client import (
    KeitaroAPIError,
    KeitaroClient,
    KeitaroNotFound,
)


class EditorError(Exception):
    """Raised for editor operations that conflict with the current state."""


class CampaignGone(Exception):
    """Raised when a pushed campaign/stream no longer exists in Keitaro (404).

    The API layer maps this to a clear ``{deleted: true}`` response so the UI can
    drop the orphaned local draft instead of showing a generic 502. The local
    rows have already been removed by the service before this is raised.
    """

    def __init__(self, keitaro_id: int) -> None:
        self.keitaro_id = keitaro_id
        super().__init__(f"Campaign #{keitaro_id} no longer exists in Keitaro")


async def _commit(db: AsyncSession) -> None:
    await db.commit()


async def _rollback(db: AsyncSession) -> None:
    await db.rollback()


async def _reload_campaign(db: AsyncSession, campaign_id: int) -> Campaign:
    """Reload a campaign with nested streams + offers after a mutation.

    This is the single source of truth for editor responses: every mutating
    operation returns the freshly reloaded :class:`Campaign` (with
    ``selectinload(streams + offers)``) so the frontend can re-apply the whole
    campaign tree from one consistent payload — and so Pydantic never triggers
    a lazy load (the MissingGreenlet regression) during serialisation.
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
# Add / remove / bring-back / patch (local-only mutations)
# --------------------------------------------------------------------------- #
async def add_offer(
    db: AsyncSession,
    stream: Stream,
    *,
    offer_id: int,
    offer_name: str | None = None,
    client: KeitaroClient | None = None,
) -> Campaign:
    """Add a new offer or restore a removed one, then recalculate weights.

    When ``offer_name`` is not supplied it is resolved from the cached Keitaro
    offers dictionary (best-effort, same source ``Fetch`` uses), falling back to
    the numeric id only if the lookup fails — so the row shows a real name
    instead of ``#<id>``.
    """

    if offer_name is None and client is not None:
        offer_name = (await _safe_offer_names(client)).get(offer_id)

    try:
        existing = _find_offer(stream, offer_id)
        if existing is not None:
            if calc.is_active(existing):
                # Already active — idempotent no-op, keep the stream clean.
                await _commit(db)
                return await _reload_campaign(db, stream.campaign_id)
            # Restore: refresh the name if we now have a better one.
            if offer_name:
                existing.offer_name = offer_name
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
# Cancel (rollback) — live server read, or delete a never-pushed draft
# --------------------------------------------------------------------------- #
async def _safe_offer_names(client: KeitaroClient) -> dict[int, str]:
    """Best-effort ``offer_id -> name`` map (never raises)."""

    names: dict[int, str] = {}
    try:
        for offer in await client.get_offers() or []:
            try:
                names[int(offer["id"])] = str(offer.get("name") or offer["id"])
            except (KeyError, TypeError, ValueError):
                continue
    except KeitaroAPIError:
        names = {}
    return names


async def _apply_kt_to_stream(
    db: AsyncSession,
    stream: Stream,
    kt_stream: dict[str, Any],
    offer_names: dict[int, str],
) -> None:
    """Overwrite a local stream's offers from a live Keitaro stream payload.

    * Local offers added locally and never pushed (``synced_status is None``)
      are deleted.
    * Every Keitaro offer is upserted as ``active`` with
      ``current_share = synced_share = share_from_kt`` and ``is_pinned=False``.
    * Local ``active`` offers absent from Keitaro become ``removed`` /
      ``synced_status=removed`` with zeroed weights and ``is_pinned=False``.

    The caller is responsible for setting ``stream.is_dirty = False`` and
    committing.
    """

    kt_offer_map = _kt_offers(kt_stream)

    # 1. Drop locally-added, never-pushed offers.
    for offer in list(stream.offers):
        if offer.synced_status is None:
            stream.offers.remove(offer)
            await db.delete(offer)

    # 2. Upsert every Keitaro offer as active.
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
            local.is_pinned = False

    # 3. Local active offers that disappeared from Keitaro -> removed.
    for offer in stream.offers:
        if calc.is_active(offer) and offer.offer_id not in kt_offer_map:
            offer.status = OfferStatus.removed
            offer.synced_status = OfferStatus.removed
            offer.current_share = 0
            offer.synced_share = 0
            offer.is_pinned = False


async def cancel_stream(
    db: AsyncSession, stream: Stream, client: KeitaroClient
) -> Campaign:
    """Cancel a stream's local draft.

    * Never pushed (``keitaro_id is None``): the local draft stream (and its
      offers, via cascade) is deleted.
    * Already on Keitaro: the live stream is fetched and the local draft is
      overwritten from it (see :func:`_apply_kt_to_stream`).
    """

    campaign_id = stream.campaign_id

    if stream.keitaro_id is None:
        try:
            await db.delete(stream)
            await _commit(db)
        except Exception:
            await _rollback(db)
            raise
        return await _reload_campaign(db, campaign_id)

    try:
        kt_stream = await client.get_stream(stream.keitaro_id)
    except KeitaroNotFound:
        # The stream (or its whole campaign) was deleted in the Keitaro admin.
        # Drop the orphaned local campaign (the parent is gone upstream too) and
        # signal the API layer to return a clear "deleted" response.
        await _rollback(db)
        try:
            parent = await db.get(Campaign, campaign_id)
            if parent is not None:
                await db.delete(parent)
            else:
                await db.delete(stream)
            await _commit(db)
        except Exception:
            await _rollback(db)
            raise
        raise CampaignGone(int(stream.keitaro_id))
    except KeitaroAPIError:
        await _rollback(db)
        raise

    offer_names = await _safe_offer_names(client)
    try:
        await _apply_kt_to_stream(db, stream, kt_stream, offer_names)
        stream.is_dirty = False
        await _commit(db)
        return await _reload_campaign(db, campaign_id)
    except Exception:
        await _rollback(db)
        raise


async def cancel_campaign(
    db: AsyncSession, campaign: Campaign, client: KeitaroClient
) -> Campaign | None:
    """Cancel a whole campaign's local draft.

    * Never pushed (``keitaro_id is None``): the entire local campaign (and its
      streams/offers, via cascade) is deleted and ``None`` is returned so the
      endpoint can respond with a "discarded" payload.
    * Already on Keitaro: every local stream/offer is overwritten from the live
      server (same rules as :func:`cancel_stream`, applied to all streams).
    """

    if campaign.keitaro_id is None:
        try:
            await db.delete(campaign)
            await _commit(db)
        except Exception:
            await _rollback(db)
            raise
        return None

    try:
        kt_streams = await client.get_campaign_streams(campaign.keitaro_id)
    except KeitaroNotFound:
        # Campaign deleted/archived in Keitaro: drop the orphaned local campaign.
        await _rollback(db)
        try:
            await db.delete(campaign)
            await _commit(db)
        except Exception:
            await _rollback(db)
            raise
        raise CampaignGone(int(campaign.keitaro_id))
    except KeitaroAPIError:
        await _rollback(db)
        raise

    offer_names = await _safe_offer_names(client)
    kt_by_id = {
        int(kt_stream["id"]): kt_stream
        for kt_stream in kt_streams
        if "id" in kt_stream
    }

    try:
        for stream in list(campaign.streams):
            if stream.keitaro_id is None:
                # Local-only draft stream inside a pushed campaign (not on the
                # server yet): drop it.
                await db.delete(stream)
                continue
            kt_stream = kt_by_id.get(stream.keitaro_id)
            if kt_stream is None:
                # The stream no longer exists upstream (deleted in the Keitaro
                # admin). There is nothing to overwrite the local draft from, so
                # we leave its offers untouched — but we still clear ``is_dirty``
                # so the draft reflects server truth (the stream is gone there)
                # and does not stay amber forever with no way to resolve via
                # Cancel (which would keep skipping it).
                stream.is_dirty = False
                continue
            await _apply_kt_to_stream(db, stream, kt_stream, offer_names)
            stream.is_dirty = False
        await _commit(db)
        return await _reload_campaign(db, campaign.id)
    except Exception:
        await _rollback(db)
        raise


# --------------------------------------------------------------------------- #
# Push to Keitaro — the ONLY write path
# --------------------------------------------------------------------------- #
def _country_filter(campaign: Campaign) -> list[dict[str, Any]]:
    if not campaign.geo:
        return []
    return [{"name": "country", "mode": "accept", "payload": campaign.geo}]


def _active_offer_payload(stream: Stream) -> list[dict[str, Any]]:
    return [
        {"offer_id": offer.offer_id, "share": offer.current_share, "state": "active"}
        for offer in stream.offers
        if calc.is_active(offer)
    ]


def _build_campaign_create_payload(campaign: Campaign) -> dict[str, Any]:
    return {
        "name": campaign.name,
        "alias": campaign.alias,
        "type": "position",
        "cost_type": "CPC",
        "cost_value": 0,
        "cost_auto": True,
        "domain_id": campaign.domain_id,
        # The Admin API schema types group_id as a string.
        "group_id": str(campaign.group_id) if campaign.group_id is not None else None,
        "traffic_source_id": campaign.traffic_source_id,
    }


def _build_stream_payload(
    campaign: Campaign, stream: Stream, *, include_campaign: bool
) -> dict[str, Any]:
    """Build a ``POST`` (include_campaign=True) or ``PUT`` stream body."""

    payload: dict[str, Any] = {
        "type": "regular",
        "name": stream.name,
        "position": stream.position,
        "schema": stream.schema,
        # ``action_type`` is required by the API schema for both schemas.
        "action_type": "http",
    }
    if include_campaign:
        payload["campaign_id"] = campaign.keitaro_id
    if stream.schema == "redirect":
        payload["action_options"] = {"url": REDIRECT_URL}
        payload["filters"] = _country_filter(campaign)
    else:  # landings
        payload["offers"] = _active_offer_payload(stream)
    return payload


async def _ensure_campaign_refs(client: KeitaroClient, campaign: Campaign) -> None:
    """Resolve any still-missing reference ids just before the first push."""

    if campaign.domain_id is None:
        campaign.domain_id = await _resolve_domain_id(client, None)
    if campaign.group_id is None:
        campaign.group_id = await _resolve_group_id(client, None)
    if campaign.traffic_source_id is None:
        campaign.traffic_source_id = await _resolve_traffic_source_id(client, None)


async def push_stream(
    db: AsyncSession, stream: Stream, client: KeitaroClient
) -> Campaign:
    """Push the local draft to Keitaro (the only write path).

    If the campaign has never been pushed (``keitaro_id is None``) the campaign
    is created first, then every stream that is not yet on the server is
    created. Finally the target stream is updated (``PUT``) with its current
    active offers. On success the pushed stream and any just-created sibling
    streams are marked clean with ``synced_* = current_*``.

    On **any** Keitaro error the transaction is rolled back (``is_dirty`` stays
    ``True`` and no ``keitaro_id`` is persisted) and :class:`KeitaroAPIError`
    propagates so the endpoint can return a redacted 502.
    """

    # Work against a fully-loaded campaign tree (siblings + offers included).
    campaign = await _reload_campaign(db, stream.campaign_id)
    target = next((s for s in campaign.streams if s.id == stream.id), None)
    if target is None:  # pragma: no cover - defensive; stream always belongs
        raise EditorError(f"Stream {stream.id} does not belong to its campaign.")

    newly_created: list[Stream] = []
    try:
        # 1. Materialise the campaign on the server if this is the first push.
        if campaign.keitaro_id is None:
            await _ensure_campaign_refs(client, campaign)
            kt_campaign = await client.create_campaign(
                _build_campaign_create_payload(campaign)
            )
            campaign.keitaro_id = int(kt_campaign["id"])

        # 2. Create any streams that are not yet on the server.
        for sibling in campaign.streams:
            if sibling.keitaro_id is None:
                kt_stream = await client.create_stream(
                    _build_stream_payload(campaign, sibling, include_campaign=True)
                )
                sibling.keitaro_id = int(kt_stream["id"])
                newly_created.append(sibling)

        # 3. Update the target stream with its current draft state.
        await client.update_stream(
            target.keitaro_id,
            _build_stream_payload(campaign, target, include_campaign=False),
        )
    except KeitaroAPIError:
        await _rollback(db)
        raise
    except (KeyError, TypeError) as exc:
        await _rollback(db)
        raise KeitaroAPIError(
            0, "Keitaro returned an unexpected create/update response."
        ) from exc

    try:
        # Mark the pushed stream clean.
        for offer in target.offers:
            offer.synced_share = offer.current_share
            offer.synced_status = offer.status
        target.is_dirty = False

        # Sibling streams just created on the server now exist there too.
        for sibling in newly_created:
            for offer in sibling.offers:
                offer.synced_share = offer.current_share
                offer.synced_status = offer.status
            sibling.is_dirty = False

        await _commit(db)
        return await _reload_campaign(db, campaign.id)
    except Exception:
        await _rollback(db)
        raise


# --------------------------------------------------------------------------- #
# Fetch streams from Keitaro (live read)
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

    if campaign.keitaro_id is None:
        # A never-pushed local draft has no server-side campaign to read from.
        # Fail fast (mapped to HTTP 409) instead of calling
        # ``GET /campaigns/None/streams``.
        raise EditorError(
            "Campaign has not been pushed to Keitaro yet (draft)."
        )

    try:
        kt_streams = await client.get_campaign_streams(campaign.keitaro_id)
    except KeitaroNotFound:
        # The campaign was deleted/archived directly in the Keitaro admin. The
        # local draft is now an orphan: remove it and signal the API layer to
        # return a clear "deleted" response instead of a 502.
        await _rollback(db)
        try:
            await db.delete(campaign)
            await _commit(db)
        except Exception:
            await _rollback(db)
            raise
        raise CampaignGone(int(campaign.keitaro_id))
    except KeitaroAPIError:
        await _rollback(db)
        raise

    offer_names = await _safe_offer_names(client)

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