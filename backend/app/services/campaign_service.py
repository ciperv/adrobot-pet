"""Module 1 — the "campaign creator".

Implements ``POST /api/v1/campaigns`` per AGENTS.md section 2:

1. Resolve defaults (domain / group / traffic source) from the Keitaro
   reference dictionaries, falling back to the first available item when the
   preferred name is absent (the live stand has no ``in.posdk.xyz`` domain).
2. Create the campaign in Keitaro (``type=position``, ``cost_type=CPC``,
   ``cost_value=0``, ``cost_auto=True``).
3. Create Stream 1 (position 1, country ``accept`` filter, redirect to
   ``https://google.com``).
4. Create Stream 2 (position 2, ``landings`` schema, the chosen offer at
   ``share=100``).
5. Persist the campaign, both streams (``is_dirty=False``) and the offer
   (``current_share=synced_share=100``, ``active``/``active``) in a single DB
   transaction. If any Keitaro call fails, no local rows are written and a
   best-effort cleanup of the remote campaign is attempted.
"""

from __future__ import annotations

import re
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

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

# Redirect target for Stream 1.
REDIRECT_URL = "https://google.com"


class CampaignCreationError(Exception):
    """Raised when a campaign cannot be created end-to-end."""


class InvalidCampaignInput(Exception):
    """Raised when the request payload is semantically invalid (HTTP 422)."""


def parse_geo(geo: str) -> list[str]:
    """Parse a comma-separated country string into an upper-cased list."""

    return [code.strip().upper() for code in geo.split(",") if code.strip()]


def generate_alias(name: str) -> str:
    """Build a URL-safe, collision-resistant campaign alias from its name."""

    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "campaign"
    return f"{slug[:40]}-{uuid.uuid4().hex[:6]}"


async def _resolve_domain_id(
    client: KeitaroClient, explicit: int | None
) -> int:
    if explicit is not None:
        return explicit
    domains = await client.get_domains() or []
    for domain in domains:
        if domain.get("name") == DEFAULT_DOMAIN_NAME:
            return int(domain["id"])
    if domains:
        return int(domains[0]["id"])
    raise CampaignCreationError(
        "No domains available in Keitaro to use as the default domain."
    )


async def _resolve_group_id(client: KeitaroClient, explicit: int | None) -> int:
    if explicit is not None:
        return explicit
    groups = await client.get_groups() or []
    for group in groups:
        if group.get("name") == DEFAULT_GROUP_NAME:
            return int(group["id"])
    if groups:
        return int(groups[0]["id"])
    raise CampaignCreationError(
        "No campaign groups available in Keitaro to use as the default group."
    )


async def _resolve_traffic_source_id(
    client: KeitaroClient, explicit: int | None
) -> int:
    if explicit is not None:
        return explicit
    sources = await client.get_traffic_sources() or []
    for source in sources:
        if source.get("name") == DEFAULT_SOURCE_NAME:
            return int(source["id"])
    if sources:
        return int(sources[0]["id"])
    raise CampaignCreationError(
        "No traffic sources available in Keitaro to use as the default source."
    )


async def _resolve_offer_name(client: KeitaroClient, offer_id: int) -> str:
    offers = await client.get_offers() or []
    for offer in offers:
        if offer.get("id") == offer_id:
            return str(offer.get("name") or offer_id)
    # Offer not found in the dictionary: keep going with a numeric name.
    return str(offer_id)


async def _safe_delete_campaign(client: KeitaroClient, campaign_id: int) -> None:
    """Best-effort cleanup of a remote campaign; never raises."""

    try:
        await client.delete_campaign(campaign_id)
    except KeitaroAPIError:
        pass


async def create_campaign(
    db: AsyncSession, data: CampaignCreate, client: KeitaroClient
) -> Campaign:
    """Create a campaign in Keitaro and persist it locally."""

    geo = parse_geo(data.geo)
    if not geo:
        # Reject empty/whitespace-only geo so we never create a Stream 1
        # without a country filter (HTTP 422 via the endpoint).
        raise InvalidCampaignInput(
            "geo must contain at least one country code (e.g. 'MX,AU,RO')."
        )

    # --- Resolve defaults from the reference dictionaries -----------------
    try:
        domain_id = await _resolve_domain_id(client, data.domain_id)
        group_id = await _resolve_group_id(client, data.group_id)
        traffic_source_id = await _resolve_traffic_source_id(
            client, data.traffic_source_id
        )
        offer_name = await _resolve_offer_name(client, data.offer_id)
    except KeitaroAPIError as exc:
        raise CampaignCreationError(
            f"Failed to read Keitaro reference data: {exc.message}"
        ) from exc

    alias = generate_alias(data.name)

    # --- 1. Create the campaign in Keitaro -------------------------------
    campaign_payload = {
        "name": data.name,
        "alias": alias,
        "type": "position",
        "cost_type": "CPC",
        "cost_value": 0,
        "cost_auto": True,
        "domain_id": domain_id,
        # The Admin API schema types group_id as a string.
        "group_id": str(group_id),
        "traffic_source_id": traffic_source_id,
    }
    try:
        kt_campaign = await client.create_campaign(campaign_payload)
        kt_campaign_id = int(kt_campaign["id"])
    except KeitaroAPIError as exc:
        raise CampaignCreationError(
            f"Failed to create campaign in Keitaro: {exc.message}"
        ) from exc
    except (KeyError, TypeError) as exc:
        raise CampaignCreationError(
            "Keitaro returned an unexpected campaign create response."
        ) from exc

    # --- 2 & 3. Create the two streams in Keitaro ------------------------
    stream1_name = f"{data.name} - Stream 1"
    stream2_name = f"{data.name} - Stream 2"

    stream1_payload: dict = {
        "campaign_id": kt_campaign_id,
        "type": "regular",
        "name": stream1_name,
        "position": 1,
        "schema": "redirect",
        "action_type": "http",
        "action_options": {"url": REDIRECT_URL},
        "filters": (
            [{"name": "country", "mode": "accept", "payload": geo}]
            if geo
            else []
        ),
    }
    stream2_payload: dict = {
        "campaign_id": kt_campaign_id,
        "type": "regular",
        "name": stream2_name,
        "position": 2,
        "schema": "landings",
        # ``action_type`` is required by the API schema even for landings.
        "action_type": "http",
        "offers": [
            {"offer_id": data.offer_id, "share": 100, "state": "active"}
        ],
    }

    try:
        kt_stream1 = await client.create_stream(stream1_payload)
        kt_stream2 = await client.create_stream(stream2_payload)
        kt_stream1_id = int(kt_stream1["id"])
        kt_stream2_id = int(kt_stream2["id"])
    except KeitaroAPIError as exc:
        await _safe_delete_campaign(client, kt_campaign_id)
        raise CampaignCreationError(
            f"Failed to create streams in Keitaro: {exc.message}"
        ) from exc
    except (KeyError, TypeError) as exc:
        await _safe_delete_campaign(client, kt_campaign_id)
        raise CampaignCreationError(
            "Keitaro returned an unexpected stream create response."
        ) from exc

    # --- 4. Persist everything locally in one transaction ----------------
    try:
        campaign = Campaign(
            keitaro_id=kt_campaign_id,
            name=data.name,
            alias=alias,
            geo=geo,
            domain_id=domain_id,
            group_id=group_id,
            traffic_source_id=traffic_source_id,
        )
        stream1 = Stream(
            keitaro_id=kt_stream1_id,
            name=stream1_name,
            position=1,
            schema="redirect",
            is_dirty=False,
        )
        stream2 = Stream(
            keitaro_id=kt_stream2_id,
            name=stream2_name,
            position=2,
            schema="landings",
            is_dirty=False,
        )
        offer = StreamOffer(
            offer_id=data.offer_id,
            offer_name=offer_name,
            current_share=100,
            synced_share=100,
            is_pinned=False,
            status=OfferStatus.active,
            synced_status=OfferStatus.active,
        )
        stream2.offers.append(offer)
        campaign.streams.extend([stream1, stream2])

        db.add(campaign)
        await db.commit()
        return campaign
    except Exception:
        await db.rollback()
        # Local writes failed: archive the remote campaign to avoid orphans.
        await _safe_delete_campaign(client, kt_campaign_id)
        raise