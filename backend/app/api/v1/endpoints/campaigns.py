"""Campaign endpoints: Module 1 creation + listing."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.models.campaign import Campaign
from app.models.stream import Stream
from app.schemas.campaign import CampaignCreate, CampaignOut
from app.services.campaign_service import (
    CampaignCreationError,
    InvalidCampaignInput,
    create_campaign,
)

router = APIRouter()


@router.post(
    "/campaigns",
    response_model=CampaignOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a campaign (Module 1)",
)
async def create_campaign_endpoint(
    payload: CampaignCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Campaign:
    """Create a campaign + two streams in Keitaro and persist them locally."""

    client = request.app.state.keitaro_client
    try:
        campaign = await create_campaign(db, payload, client)
    except InvalidCampaignInput as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except CampaignCreationError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return campaign


@router.get(
    "/campaigns",
    response_model=list[CampaignOut],
    summary="List persisted campaigns",
)
async def list_campaigns(
    db: AsyncSession = Depends(get_db),
) -> list[Campaign]:
    """Return all locally persisted campaigns with nested streams + offers."""

    stmt = (
        select(Campaign)
        .options(
            selectinload(Campaign.streams).selectinload(Stream.offers)
        )
        .order_by(Campaign.created_at.desc())
    )
    result = await db.execute(stmt)
    return list(result.scalars().all())