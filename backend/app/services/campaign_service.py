"""Module 1 — the local-first "campaign creator".

Implements ``POST /api/v1/campaigns`` per the local-first (draft-first)
architecture: the endpoint creates **only a local draft** and never writes to
Keitaro. Keitaro is touched exclusively by the editor's "Push to KT" action
(see :mod:`app.services.editor_service`).

Create flow:

1. Parse ``geo`` (a non-empty comma-separated country list is required, else
   HTTP 422).
2. Best-effort resolve ``domain_id`` / ``group_id`` / ``traffic_source_id`` from
   the Keitaro reference dictionaries (preferred names first, otherwise the
   first available item; explicit ids always win) and the offer display name.
   These are *reads* only. If Keitaro is unreachable the ids are left ``None``
   and resolved later at push time — a draft never fails to be created because
   the tracker is down.
3. Persist ``Campaign(keitaro_id=None)`` + Stream 1 (``redirect``, dirty) +
   Stream 2 (``landings``, dirty) + the chosen offer (``current_share=100``,
   ``synced_share=0``, ``active`` / ``synced_status=None``) in one transaction.
4. Reload the campaign with ``selectinload`` and return it fully loaded so
   Pydantic never lazy-loads a collection during response rendering.
"""

from __future__ import annotations

import re
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.campaign import Campaign
from app.models.stream import Stream
from app.models.stream_offer import OfferStatus, StreamOffer
from app.schemas.campaign import CampaignCreate
from app.services.keitaro_client import KeitaroAPIError, KeitaroClient

# Preferred default reference names (AGENTS.md). The live stand does not have
# ``in.posdk.xyz`` so domain resolution falls back to the first domain.
DEFAULT_DOMAIN_NAME = "in.posdk.xyz"
DEFAULT_GROUP_NAME = "FORTESTS"
DEFAULT_SOURCE_NAME = "FORTESTS"

# Redirect target for Stream 1 (stored implicitly; only used at push time).
REDIRECT_URL = "https://google.com"


class InvalidCampaignInput(Exception):
    """Raised when the request payload is semantically invalid (HTTP 422)."""


def parse_geo(geo: str) -> list[str]:
    """Parse a comma-separated country string into an upper-cased list."""

    return [code.strip().upper() for code in geo.split(",") if code.strip()]


def generate_alias(name: str) -> str:
    """Build a URL-safe, collision-resistant campaign alias from its name."""

    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "campaign"
    return f"{slug[:40]}-{uuid.uuid4().hex[:6]}"


async def _resolve_domain_id(client: KeitaroClient, explicit: int | None) -> int | None:
    if explicit is not None:
        return explicit
    domains = await client.get_domains() or []
    for domain in domains:
        if domain.get("name") == DEFAULT_DOMAIN_NAME:
            return int(domain["id"])
    if domains:
        return int(domains[0]["id"])
    return None


async def _resolve_group_id(client: KeitaroClient, explicit: int | None) -> int | None:
    if explicit is not None:
        return explicit
    groups = await client.get_groups() or []
    for group in groups:
        if group.get("name") == DEFAULT_GROUP_NAME:
            return int(group["id"])
    if groups:
        return int(groups[0]["id"])
    return None


async def _resolve_traffic_source_id(
    client: KeitaroClient, explicit: int | None
) -> int | None:
    if explicit is not None:
        return explicit
    sources = await client.get_traffic_sources() or []
    for source in sources:
        if source.get("name") == DEFAULT_SOURCE_NAME:
            return int(source["id"])
    if sources:
        return int(sources[0]["id"])
    return None


async def _resolve_offer_name(client: KeitaroClient, offer_id: int) -> str:
    offers = await client.get_offers() or []
    for offer in offers:
        if offer.get("id") == offer_id:
            return str(offer.get("name") or offer_id)
    # Offer not found in the dictionary: keep going with a numeric name.
    return str(offer_id)


async def _resolve_reference_data(
    client: KeitaroClient, data: CampaignCreate
) -> tuple[int | None, int | None, int | None, str]:
    """Best-effort resolution of the reference ids + offer name.

    Reads only — never creates anything in Keitaro. Any Keitaro failure is
    swallowed (ids fall back to ``None``) so a draft can always be created
    offline; the ids are resolved again at push time if still missing.
    """

    try:
        domain_id = await _resolve_domain_id(client, data.domain_id)
        group_id = await _resolve_group_id(client, data.group_id)
        traffic_source_id = await _resolve_traffic_source_id(
            client, data.traffic_source_id
        )
        offer_name = await _resolve_offer_name(client, data.offer_id)
    except KeitaroAPIError:
        # Offline / tracker down: keep the explicit ids (if any) and fall back
        # to the numeric offer id. Push will resolve the rest later.
        return (
            data.domain_id,
            data.group_id,
            data.traffic_source_id,
            str(data.offer_id),
        )

    return domain_id, group_id, traffic_source_id, offer_name


async def reload_campaign(db: AsyncSession, campaign_id: int) -> Campaign:
    """Reload a campaign with nested streams + offers (fully eager-loaded)."""

    stmt = (
        select(Campaign)
        .options(selectinload(Campaign.streams).selectinload(Stream.offers))
        .where(Campaign.id == campaign_id)
    )
    result = await db.execute(stmt)
    return result.scalar_one()


async def create_campaign(
    db: AsyncSession, data: CampaignCreate, client: KeitaroClient
) -> Campaign:
    """Create a **local draft** campaign (no Keitaro writes)."""

    geo = parse_geo(data.geo)
    if not geo:
        # Reject empty/whitespace-only geo so we never create a Stream 1
        # without a country filter (HTTP 422 via the endpoint).
        raise InvalidCampaignInput(
            "geo must contain at least one country code (e.g. 'MX,AU,RO')."
        )

    # --- Resolve defaults from the reference dictionaries (reads only) ----
    domain_id, group_id, traffic_source_id, offer_name = await _resolve_reference_data(
        client, data
    )

    alias = generate_alias(data.name)
    stream1_name = f"{data.name} - Stream 1"
    stream2_name = f"{data.name} - Stream 2"

    # --- Persist the local draft in one transaction ----------------------
    try:
        campaign = Campaign(
            keitaro_id=None,
            name=data.name,
            alias=alias,
            geo=geo,
            domain_id=domain_id,
            group_id=group_id,
            traffic_source_id=traffic_source_id,
        )
        stream1 = Stream(
            keitaro_id=None,
            name=stream1_name,
            position=1,
            schema="redirect",
            # Persist the chosen redirect target + geo on the stream so the UI
            # can edit them and Push sends action_payload + a country filter.
            redirect_url=data.redirect_url or REDIRECT_URL,
            geo_filters=",".join(geo),
            is_dirty=True,
        )
        stream2 = Stream(
            keitaro_id=None,
            name=stream2_name,
            position=2,
            schema="landings",
            is_dirty=True,
        )
        offer = StreamOffer(
            offer_id=data.offer_id,
            offer_name=offer_name,
            current_share=100,
            synced_share=0,
            is_pinned=False,
            status=OfferStatus.active,
            synced_status=None,
        )
        stream2.offers.append(offer)
        campaign.streams.extend([stream1, stream2])

        db.add(campaign)
        await db.commit()
    except Exception:
        await db.rollback()
        raise

    # Reload with selectinload so Pydantic never triggers a lazy load (the
    # MissingGreenlet regression) while serialising the response.
    return await reload_campaign(db, campaign.id)