"""Campaign endpoints: Module 1 creation + listing."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.models.campaign import Campaign
from app.models.stream import Stream
from app.schemas.campaign import CampaignCreate, CampaignOut
from app.services import editor_service
from app.services.campaign_service import (
    InvalidCampaignInput,
    create_campaign,
)
from app.services.keitaro_client import KeitaroAPIError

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
    """Create a local draft campaign + two streams (no Keitaro writes)."""

    client = request.app.state.keitaro_client
    try:
        campaign = await create_campaign(db, payload, client)
    except InvalidCampaignInput as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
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


@router.post(
    "/campaigns/{campaign_id}/cancel",
    response_model=CampaignOut,
    summary="Discard a campaign's local draft (live server read or delete)",
)
async def cancel_campaign_endpoint(
    campaign_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Cancel a campaign's local draft.

    * A never-pushed draft (``keitaro_id is None``) is deleted outright and a
      ``{"detail": ..., "deleted": true}`` payload is returned so the frontend
      can reload its campaign list.
    * A pushed campaign is overwritten from the live Keitaro server and the
      refreshed :class:`CampaignOut` is returned.
    """

    stmt = (
        select(Campaign)
        .options(selectinload(Campaign.streams).selectinload(Stream.offers))
        .where(Campaign.id == campaign_id)
    )
    result = await db.execute(stmt)
    campaign = result.scalar_one_or_none()
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Campaign {campaign_id} not found.",
        )

    client = request.app.state.keitaro_client
    try:
        reloaded = await editor_service.cancel_campaign(db, campaign, client)
    except editor_service.CampaignGone as exc:
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "detail": f"Campaign #{exc.keitaro_id} no longer exists in Keitaro",
                "deleted": True,
            },
        )
    except KeitaroAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to cancel from Keitaro: {exc.message}",
        ) from exc

    if reloaded is None:
        # Pure local draft: it was deleted. Returning a JSONResponse bypasses
        # the CampaignOut response_model (there is no campaign to serialise).
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={"detail": "Draft campaign discarded", "deleted": True},
        )
    return reloaded