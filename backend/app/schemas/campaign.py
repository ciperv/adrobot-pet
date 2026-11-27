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
    keitaro_id: int
    name: str
    position: int
    # Field is aliased to ``schema`` (its JSON/ORM name) to avoid shadowing
    # ``BaseModel.schema``.
    schema_: str = Field(alias="schema")
    is_dirty: bool
    offers: list[StreamOfferOut] = Field(default_factory=list)


class CampaignOut(BaseModel):
    """Serialised campaign with nested streams and offers."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    keitaro_id: int
    name: str
    alias: str | None
    geo: list[str]
    domain_id: int | None
    group_id: int | None
    traffic_source_id: int | None
    created_at: datetime
    streams: list[StreamOut] = Field(default_factory=list)