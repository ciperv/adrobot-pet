"""Pydantic v2 schemas for campaign creation and serialisation."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CampaignCreate(BaseModel):
    """Input payload for ``POST /api/v1/campaigns`` (Module 1)."""

    name: str = Field(min_length=1, max_length=255)
    geo: str = Field(
        min_length=1,
        description=(
            "Comma-separated country codes, e.g. 'MX,AU,RO'. "
            "Required: at least one code must be present."
        ),
    )
    offer_id: int = Field(description="Keitaro offer ID to attach to Stream 2.")
    domain_id: int | None = Field(default=None)
    group_id: int | None = Field(default=None)
    traffic_source_id: int | None = Field(default=None)
    redirect_url: str | None = Field(
        default="https://google.com",
        description=(
            "Redirect target for Stream 1 (schema='redirect'). Persisted on the "
            "stream and sent to Keitaro as ``action_payload`` on push."
        ),
    )


class OfferAdd(BaseModel):
    """Input payload for adding an offer to a stream (Module 2)."""

    offer_id: int = Field(description="Keitaro offer ID to add to the stream.")
    offer_name: str | None = Field(
        default=None,
        description="Optional display name; defaults to the offer ID.",
    )


class StreamConfigPatch(BaseModel):
    """Input payload for ``PATCH /api/v1/streams/{stream_id}`` (Module 2).

    Edits the redirect configuration of a stream (Stream 1). Both fields are
    optional; at least one must be supplied. The change marks the stream dirty;
    the existing Push/Cancel paths then synchronise it with Keitaro.
    """

    redirect_url: str | None = Field(default=None)
    geo_filters: str | None = Field(
        default=None,
        description=(
            "Comma-separated country codes for the redirect country accept "
            "filter, e.g. 'MX,AU,RO'."
        ),
    )


class OfferPatch(BaseModel):
    """Input payload for ``PATCH .../offers/{offer_id}`` (Module 2).

    Both fields are optional but at least one must be supplied. ``current_share``
    is validated/clamped against ``100 - sum(other pinned)``; ``is_pinned`` is
    applied verbatim.
    """

    current_share: int | None = Field(default=None, ge=0, le=100)
    is_pinned: bool | None = Field(default=None)


class StreamOfferOut(BaseModel):
    """Serialised offer row inside a stream."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    stream_id: int
    offer_id: int
    offer_name: str
    current_share: int
    synced_share: int
    is_pinned: bool
    status: str
    synced_status: str | None


class StreamOut(BaseModel):
    """Serialised stream with its offers."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    campaign_id: int
    keitaro_id: int | None
    name: str
    position: int
    # Field is aliased to ``schema`` (its JSON/ORM name) to avoid shadowing
    # ``BaseModel.schema``.
    schema_: str = Field(alias="schema")
    redirect_url: str | None
    geo_filters: str | None
    is_dirty: bool
    offers: list[StreamOfferOut] = Field(default_factory=list)


class CampaignOut(BaseModel):
    """Serialised campaign with nested streams and offers."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    keitaro_id: int | None
    name: str
    alias: str | None
    geo: list[str]
    domain_id: int | None
    group_id: int | None
    traffic_source_id: int | None
    # Deferred-delete (PENDING DELETE) flag, see ``Campaign.is_deleted``.
    is_deleted: bool
    created_at: datetime
    streams: list[StreamOut] = Field(default_factory=list)