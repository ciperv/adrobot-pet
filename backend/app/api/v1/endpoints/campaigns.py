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


async def _load_campaign(db: AsyncSession, campaign_id: int) -> Campaign:
    """Load a campaign with nested streams + offers, or raise 404."""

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
    return campaign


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


@router.post(
    "/campaigns/{campaign_id}/push",
    response_model=CampaignOut,
    summary="Push the whole campaign to Keitaro (Push All)",
)
async def push_campaign_endpoint(
    campaign_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Push an entire campaign to Keitaro.

    * A pending-delete campaign (``is_deleted``) is purged: deleted in Keitaro
      (a 404 is ignored) and removed locally, returning
      ``{"detail": "Campaign #N deleted from Keitaro", "deleted": true}``.
    * A draft is created in full (campaign + all streams).
    * An existing campaign has only its dirty streams pushed.
    """

    campaign = await _load_campaign(db, campaign_id)
    client = request.app.state.keitaro_client
    try:
        result = await editor_service.push_campaign(db, campaign, client)
    except KeitaroAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to push to Keitaro: {exc.message}",
        ) from exc

    if isinstance(result, editor_service.CampaignDeleted):
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "detail": f"Campaign #{result.keitaro_id} deleted from Keitaro",
                "deleted": True,
            },
        )
    return result


@router.delete(
    "/campaigns/{campaign_id}",
    response_model=CampaignOut,
    summary="Delete a campaign (deferred for pushed campaigns)",
)
async def delete_campaign_endpoint(
    campaign_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Delete a campaign (local-first deferred delete).

    * A never-pushed draft is deleted immediately and a
      ``{"detail": "Draft campaign deleted", "deleted": true}`` payload is
      returned.
    * A pushed campaign is flagged ``is_deleted`` (PENDING DELETE) locally with
      **no** Keitaro call; the refreshed campaign is returned. The upstream
      delete happens on the next "Push All", and Cancel/Discard restores it.
    """

    campaign = await _load_campaign(db, campaign_id)
    client = request.app.state.keitaro_client
    result = await editor_service.delete_campaign(db, campaign, client)
    if result is None:
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={"detail": "Draft campaign deleted", "deleted": True},
        )
    return result


@router.post(
    "/campaigns/fetch-all",
    summary="Fetch / import all campaigns from Keitaro",
)
async def fetch_all_campaigns_endpoint(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    """Import or refresh every campaign from Keitaro.

    Returns a ``{campaigns_fetched, streams_fetched, campaigns_skipped}`` summary.
    Clean local campaigns are refreshed; ones with unsaved edits or a pending
    delete are skipped (never overwritten).
    """

    client = request.app.state.keitaro_client
    try:
        return await editor_service.fetch_all_from_kt(db, client)
    except KeitaroAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to fetch campaigns from Keitaro: {exc.message}",
        ) from exc