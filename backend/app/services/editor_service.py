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

Keitaro is touched in exactly these places:

* :func:`push_stream` — per-stream write path. The first push of a draft
  campaign materialises the campaign and **only that target stream** on the
  server (siblings stay local drafts); later pushes update strictly that stream.
* :func:`push_campaign` — "Push All": creates a draft campaign + all its
  streams, or pushes only the dirty streams of an existing campaign, or purges a
  pending-delete campaign (``DELETE`` upstream + local removal).
* :func:`delete_campaign` — deferred delete: flags a pushed campaign
  ``is_deleted`` (PENDING DELETE) without calling Keitaro; a draft is removed
  locally at once.
* :func:`cancel_stream` / :func:`cancel_campaign` — read the **live** server
  state and overwrite the local draft from it (or delete a never-pushed draft).
  Cancelling a pending-delete campaign restores it from the server.
* :func:`fetch_streams` / :func:`fetch_all_from_kt` — live reads that mirror the
  server into the draft (single campaign, or every campaign).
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


class CampaignDeleted:
    """Sentinel returned by :func:`push_campaign` when a pending-delete campaign
    was purged (DELETE upstream + local row removed).

    Carries the Keitaro id so the endpoint can build a clear
    ``{"detail": "Campaign #N deleted from Keitaro", "deleted": true}`` payload
    instead of serialising a campaign that no longer exists.
    """

    def __init__(self, keitaro_id: int) -> None:
        self.keitaro_id = keitaro_id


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


def stream_label(stream: Stream) -> str:
    """Human label for a stream that never leaks its internal local PK.

    Uses the stream name + position and the Keitaro id (or ``DRAFT`` when the
    stream has not been pushed yet), per the no-internal-id logging rule.
    """

    if stream.keitaro_id is not None:
        return f'"{stream.name}" (POS {stream.position}, KT #{stream.keitaro_id})'
    return f'"{stream.name}" (POS {stream.position}, DRAFT)'


def campaign_is_dirty(campaign: Campaign) -> bool:
    """A campaign is "dirty" when any of its streams has unsaved local edits.

    There is no campaign-level ``is_dirty`` column; dirtiness is derived from the
    per-stream flags (the editor only ever mutates streams/offers).
    """

    return any(stream.is_dirty for stream in campaign.streams)


def _mark_stream_synced(stream: Stream) -> None:
    """Mark a stream clean: ``synced_* = current_*`` and ``is_dirty = False``."""

    for offer in stream.offers:
        offer.synced_share = offer.current_share
        offer.synced_status = offer.status
    stream.is_dirty = False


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


async def update_stream_config(
    db: AsyncSession,
    stream: Stream,
    *,
    redirect_url: str | None = None,
    geo_filters: str | None = None,
) -> Campaign:
    """Patch a stream's redirect config (URL and/or geo filters); mark dirty.

    Local-only: nothing is written to Keitaro. The change sets
    ``stream.is_dirty = True`` so the existing Push/Cancel paths synchronise it
    (Push sends the new ``action_payload`` + country filter). At least one field
    must be supplied.
    """

    if redirect_url is None and geo_filters is None:
        raise EditorError(
            "Provide 'redirect_url' and/or 'geo_filters' to patch."
        )

    try:
        if redirect_url is not None:
            stream.redirect_url = redirect_url
        if geo_filters is not None:
            stream.geo_filters = geo_filters
        stream.is_dirty = True
        await _commit(db)
        return await _reload_campaign(db, stream.campaign_id)
    except Exception:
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


def _kt_redirect_url(kt_stream: dict[str, Any]) -> str | None:
    """Extract the redirect URL from a Keitaro stream's ``action_payload``.

    Handles the plain-string form and, defensively, a dict variant (some Keitaro
    builds nest the URL under ``url`` / ``value``). Never raises: returns
    ``None`` when the field is absent/odd so the caller keeps the existing value.
    """

    if "action_payload" not in kt_stream:
        return None
    payload = kt_stream.get("action_payload")
    if isinstance(payload, str):
        return payload or None
    if isinstance(payload, dict):
        for key in ("url", "value"):
            value = payload.get(key)
            if isinstance(value, str) and value:
                return value
        return str(payload)
    return None


def _kt_country_csv(kt_stream: dict[str, Any]) -> str | None:
    """Join a Keitaro stream's country *accept* filter payload into a CSV.

    Returns ``None`` when no ``{name: country, mode: accept}`` filter is present
    so the caller keeps the existing ``geo_filters`` value.
    """

    for flt in kt_stream.get("filters") or []:
        if not isinstance(flt, dict):
            continue
        if flt.get("name") == "country" and flt.get("mode") == "accept":
            payload = flt.get("payload")
            if isinstance(payload, list):
                return ",".join(str(code) for code in payload)
    return None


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

    For a ``redirect`` stream the redirect target (``action_payload``) and the
    country *accept* filter are also mirrored back onto the local stream
    (``redirect_url`` / ``geo_filters``); landings streams leave them untouched.

    The caller is responsible for setting ``stream.is_dirty = False`` and
    committing.
    """

    # Mirror the redirect configuration (redirect streams only). Never raises on
    # missing/odd shapes — the existing local value is kept when absent.
    if stream.schema == "redirect":
        url = _kt_redirect_url(kt_stream)
        if url is not None:
            stream.redirect_url = url
        geo_csv = _kt_country_csv(kt_stream)
        if geo_csv is not None:
            stream.geo_filters = geo_csv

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
    * Pending delete (``is_deleted is True``): Cancel/Discard **undoes** the
      deferred delete — ``is_deleted`` is cleared and the campaign is re-synced
      from the live server (it still exists in Keitaro until "Push All" purges
      it), so the local draft is restored to server truth.
    """

    # Undo a pending deferred delete before anything else: the campaign still
    # lives in Keitaro (Push All is what purges it), so re-reading the live
    # state below restores the local draft and clears the PENDING DELETE flag.
    if campaign.is_deleted:
        campaign.is_deleted = False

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
def _parse_geo_csv(value: str | None) -> list[str]:
    """Parse a comma-separated country string into an upper-cased list."""

    if not value:
        return []
    return [code.strip().upper() for code in value.split(",") if code.strip()]


def _redirect_country_filter(
    stream: Stream, campaign: Campaign
) -> list[dict[str, Any]]:
    """Country *accept* filter for a redirect stream.

    Uses the stream's own ``geo_filters`` (CSV) when present, otherwise falls
    back to the campaign geo (the create-time default).
    """

    geo = _parse_geo_csv(stream.geo_filters) or campaign.geo
    if not geo:
        return []
    return [{"name": "country", "mode": "accept", "payload": geo}]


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
        # The Keitaro admin reads the redirect target from ``action_payload`` (a
        # plain URL string), not ``action_options``. Fall back to the service
        # constant when the stream has no URL configured.
        payload["action_payload"] = stream.redirect_url or REDIRECT_URL
        payload["filters"] = _redirect_country_filter(stream, campaign)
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
    """Push **only this stream** to Keitaro (per-stream write path).

    * Draft campaign (``keitaro_id is None``): the campaign is created first
      (``POST /campaigns``) and then **only this target stream** is created
      (``POST /streams``). Sibling streams are left as local drafts
      (``keitaro_id`` stays ``None``, ``is_dirty`` stays ``True``).
    * Campaign already in Keitaro: strictly this stream is updated
      (``PUT /streams/{target.keitaro_id}``); sibling streams' dirty/sync state
      is **not** touched.

    On success the target stream is marked clean (``synced_* = current_*``,
    ``is_dirty = False``). On **any** Keitaro error the transaction is rolled
    back (``is_dirty`` stays ``True`` and no ``keitaro_id`` is persisted) and
    :class:`KeitaroAPIError` propagates so the endpoint can return a redacted
    502.
    """

    # Work against a fully-loaded campaign tree (siblings + offers included).
    campaign = await _reload_campaign(db, stream.campaign_id)
    target = next((s for s in campaign.streams if s.id == stream.id), None)
    if target is None:  # pragma: no cover - defensive; stream always belongs
        raise EditorError(
            f"Stream {stream_label(stream)} does not belong to its campaign."
        )

    # Capture whether this is the first push of a DRAFT campaign. When we create
    # the campaign + target stream fresh (POST), the POST body already wrote the
    # full state, so a follow-up PUT is redundant and only adds a second failure
    # point that could orphan a campaign/stream upstream. Only PUT a stream that
    # already existed on the server.
    was_draft = campaign.keitaro_id is None

    try:
        # 1. Materialise the campaign on the server if this is the first push,
        #    then create ONLY the target stream (siblings stay local drafts).
        if was_draft:
            await _ensure_campaign_refs(client, campaign)
            kt_campaign = await client.create_campaign(
                _build_campaign_create_payload(campaign)
            )
            campaign.keitaro_id = int(kt_campaign["id"])
            kt_stream = await client.create_stream(
                _build_stream_payload(campaign, target, include_campaign=True)
            )
            target.keitaro_id = int(kt_stream["id"])

        # 2. Update the target stream with its current draft state — only when it
        #    pre-existed (a freshly created draft stream was already written by
        #    the POST above). This is the only stream touched on this path.
        if not was_draft:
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
        # Mark only the pushed stream clean; siblings are left untouched.
        _mark_stream_synced(target)
        await _commit(db)
        return await _reload_campaign(db, campaign.id)
    except Exception:
        await _rollback(db)
        raise


# --------------------------------------------------------------------------- #
# Push All (whole campaign) + deferred delete
# --------------------------------------------------------------------------- #
async def push_campaign(
    db: AsyncSession, campaign: Campaign, client: KeitaroClient
) -> Campaign | CampaignDeleted:
    """Push the whole campaign to Keitaro ("Push All").

    * Pending delete (``is_deleted is True``): the campaign is **purged** — a
      ``DELETE /campaigns/{keitaro_id}`` is sent upstream (a 404 is ignored, the
      campaign is already gone) and the local row is removed. Returns a
      :class:`CampaignDeleted` sentinel carrying the Keitaro id.
    * Draft (``keitaro_id is None``): the campaign and **all** its streams are
      created with their current offers/filters; ids are written back and every
      stream is marked clean.
    * Already in Keitaro: each **dirty** stream is pushed (``PUT``, or ``POST``
      if a sibling is still a never-pushed local draft); clean streams are left
      untouched.

    Single transaction; on any Keitaro error it is rolled back and
    :class:`KeitaroAPIError` propagates (redacted 502 at the API layer).
    """

    campaign = await _reload_campaign(db, campaign.id)

    # --- Pending delete: purge from Keitaro, then drop the local row. ------ #
    if campaign.is_deleted:
        kt_id = campaign.keitaro_id
        if kt_id is not None:
            try:
                await client.delete_campaign(kt_id)
            except KeitaroNotFound:
                # Already gone upstream — treat as a successful purge.
                pass
            except KeitaroAPIError:
                await _rollback(db)
                raise
        try:
            await db.delete(campaign)
            await _commit(db)
        except Exception:
            await _rollback(db)
            raise
        return CampaignDeleted(int(kt_id) if kt_id is not None else 0)

    try:
        if campaign.keitaro_id is None:
            # First push of a draft: create the campaign + every stream.
            await _ensure_campaign_refs(client, campaign)
            kt_campaign = await client.create_campaign(
                _build_campaign_create_payload(campaign)
            )
            campaign.keitaro_id = int(kt_campaign["id"])
            for stream in campaign.streams:
                kt_stream = await client.create_stream(
                    _build_stream_payload(campaign, stream, include_campaign=True)
                )
                stream.keitaro_id = int(kt_stream["id"])
                _mark_stream_synced(stream)
        else:
            # Already in Keitaro: push only the streams with unsaved edits.
            for stream in campaign.streams:
                if not stream.is_dirty:
                    continue
                if stream.keitaro_id is None:
                    # A sibling still a local draft inside a pushed campaign:
                    # materialise it on the server first.
                    kt_stream = await client.create_stream(
                        _build_stream_payload(campaign, stream, include_campaign=True)
                    )
                    stream.keitaro_id = int(kt_stream["id"])
                else:
                    await client.update_stream(
                        stream.keitaro_id,
                        _build_stream_payload(campaign, stream, include_campaign=False),
                    )
                _mark_stream_synced(stream)
    except KeitaroAPIError:
        await _rollback(db)
        raise
    except (KeyError, TypeError) as exc:
        await _rollback(db)
        raise KeitaroAPIError(
            0, "Keitaro returned an unexpected create/update response."
        ) from exc

    try:
        await _commit(db)
        return await _reload_campaign(db, campaign.id)
    except Exception:
        await _rollback(db)
        raise


async def delete_campaign(
    db: AsyncSession, campaign: Campaign, client: KeitaroClient
) -> Campaign | None:
    """Deferred delete of a campaign (the ``DELETE /campaigns/{id}`` endpoint).

    * Never-pushed draft (``keitaro_id is None``): deleted from the local DB
      immediately; ``None`` is returned so the endpoint responds with a
      ``{"detail": "Draft campaign deleted", "deleted": true}`` payload.
    * Already in Keitaro: **no** Keitaro call is made. The campaign is flagged
      ``is_deleted = True`` (PENDING DELETE) and its streams marked dirty so the
      campaign reads as having unsaved changes; the actual upstream ``DELETE``
      happens later on "Push All". The refreshed campaign is returned.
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
        campaign.is_deleted = True
        # There is no campaign-level is_dirty column; mark the streams dirty so
        # the campaign is seen as having pending (unsaved) changes.
        for stream in campaign.streams:
            stream.is_dirty = True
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


# --------------------------------------------------------------------------- #
# Fetch ALL campaigns from Keitaro (live read, bulk import)
# --------------------------------------------------------------------------- #
def _build_local_campaign(kt_campaign: dict[str, Any]) -> Campaign:
    """Create a local ``Campaign`` (no streams yet) from a Keitaro payload."""

    kt_id = int(kt_campaign["id"])
    return Campaign(
        keitaro_id=kt_id,
        name=str(kt_campaign.get("name") or f"Campaign #{kt_id}"),
        alias=kt_campaign.get("alias"),
        geo=[],
        domain_id=None,
        group_id=None,
        traffic_source_id=None,
        is_deleted=False,
    )


def _build_local_stream(
    campaign: Campaign, kt_stream: dict[str, Any], offer_names: dict[int, str]
) -> Stream:
    """Create a local ``Stream`` (+ active offers) from a Keitaro payload."""

    position = kt_stream.get("position")
    try:
        position = int(position)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        position = 1
    stream = Stream(
        keitaro_id=int(kt_stream["id"]),
        name=str(kt_stream.get("name") or f"Stream {position}"),
        position=position,
        schema=str(kt_stream.get("schema") or "landings"),
        is_dirty=False,
    )
    for offer in kt_stream.get("offers") or []:
        try:
            offer_id = int(offer["offer_id"])
            share = int(offer.get("share", 0))
        except (KeyError, TypeError, ValueError):
            continue
        stream.offers.append(
            StreamOffer(
                offer_id=offer_id,
                offer_name=offer_names.get(offer_id, str(offer_id)),
                current_share=share,
                synced_share=share,
                is_pinned=False,
                status=OfferStatus.active,
                synced_status=OfferStatus.active,
            )
        )
    campaign.streams.append(stream)
    return stream


async def fetch_all_from_kt(db: AsyncSession, client: KeitaroClient) -> dict[str, int]:
    """Import / refresh **all** campaigns from Keitaro (bulk "Fetch All").

    * ``GET /campaigns`` then, per campaign, ``GET /campaigns/{id}/streams``.
    * A campaign missing locally (by ``keitaro_id``) is created with its streams
      and offers (active, ``current = synced = share``).
    * A clean local campaign (not ``is_deleted``, no dirty streams) is refreshed
      from the server (same rules as :func:`fetch_streams`).
    * A campaign with unsaved local edits (dirty) or pending delete
      (``is_deleted``) is **skipped** and counted, never overwritten.
    * A per-campaign 404 (deleted upstream between the two calls) is skipped.

    Returns ``{campaigns_fetched, streams_fetched, campaigns_skipped}``. Any other
    Keitaro error rolls back and propagates (-> redacted 502).
    """

    kt_campaigns = await client.list_campaigns()
    offer_names = await _safe_offer_names(client)

    # Index existing local campaigns by their Keitaro id (only pushed ones have
    # a non-null keitaro_id; drafts are never matched to a server campaign).
    stmt = select(Campaign).options(
        selectinload(Campaign.streams).selectinload(Stream.offers)
    )
    existing = (await db.execute(stmt)).scalars().all()
    local_by_kt: dict[int, Campaign] = {
        c.keitaro_id: c for c in existing if c.keitaro_id is not None
    }

    campaigns_fetched = 0
    streams_fetched = 0
    campaigns_skipped = 0

    try:
        for kt_campaign in kt_campaigns:
            try:
                kt_id = int(kt_campaign["id"])
            except (KeyError, TypeError, ValueError):
                continue

            try:
                kt_streams = await client.get_campaign_streams(kt_id)
            except KeitaroNotFound:
                # Deleted upstream between list and streams read: skip it.
                continue
            except KeitaroAPIError:
                raise

            local = local_by_kt.get(kt_id)

            if local is None:
                # Brand-new campaign: create it + its streams/offers locally.
                campaign = _build_local_campaign(kt_campaign)
                for kt_stream in kt_streams:
                    if "id" not in kt_stream:
                        continue
                    _build_local_stream(campaign, kt_stream, offer_names)
                db.add(campaign)
                campaigns_fetched += 1
                streams_fetched += len(campaign.streams)
                continue

            # Existing local campaign: never clobber unsaved edits / pending
            # deletes — skip but count them.
            if local.is_deleted or campaign_is_dirty(local):
                campaigns_skipped += 1
                continue

            # Clean record: refresh streams/offers from the server.
            kt_by_id = {
                int(kt_stream["id"]): kt_stream
                for kt_stream in kt_streams
                if "id" in kt_stream
            }
            for stream in local.streams:
                kt_stream = kt_by_id.get(stream.keitaro_id)
                if kt_stream is None:
                    continue
                await _apply_kt_to_stream(db, stream, kt_stream, offer_names)
                stream.is_dirty = False
                streams_fetched += 1
            campaigns_fetched += 1

        await _commit(db)
    except KeitaroAPIError:
        await _rollback(db)
        raise
    except Exception:
        await _rollback(db)
        raise

    return {
        "campaigns_fetched": campaigns_fetched,
        "streams_fetched": streams_fetched,
        "campaigns_skipped": campaigns_skipped,
    }