"""Stream editor endpoints (Module 2): add/remove/patch offers, cancel, push,
and fetch-from-Keitaro. All routes live under ``/api/v1``.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.models.campaign import Campaign
from app.models.stream import Stream
from app.schemas.campaign import CampaignOut, OfferAdd, OfferPatch, StreamConfigPatch
from app.services import editor_service
from app.services.editor_service import CampaignGone, EditorError, stream_label
from app.services.keitaro_client import KeitaroAPIError
from app.services.share_calculator import ShareCalculationError


def _gone_response(exc: CampaignGone) -> JSONResponse:
    """Build a clear response for a campaign/stream deleted in Keitaro (404)."""

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "detail": f"Campaign #{exc.keitaro_id} no longer exists in Keitaro",
            "deleted": True,
        },
    )

router = APIRouter()


async def _load_stream(db: AsyncSession, stream_id: int) -> Stream:
    stmt = (
        select(Stream)
        .options(selectinload(Stream.offers))
        .where(Stream.id == stream_id)
    )
    result = await db.execute(stmt)
    stream = result.scalar_one_or_none()
    if stream is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Stream {stream_id} not found.",
        )
    return stream


async def _load_campaign(db: AsyncSession, campaign_id: int) -> Campaign:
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


def _map_share_error(exc: ShareCalculationError | None = None) -> HTTPException:
    # ``ShareCalculationError`` messages are pure weight-math text (never the
    # API key), so they are safe to surface verbatim and tell the user exactly
    # which constraint was violated.
    detail = (
        str(exc)
        if exc is not None and str(exc)
        else "The requested weights are mathematically impossible."
    )
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail=detail,
    )


# --------------------------------------------------------------------------- #
# Offer mutations
# --------------------------------------------------------------------------- #
@router.post(
    "/campaigns/{campaign_id}/streams/{stream_id}/offers",
    response_model=CampaignOut,
    summary="Add (or restore) an offer in a stream",
)
async def add_offer_endpoint(
    campaign_id: int,
    stream_id: int,
    payload: OfferAdd,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Campaign:
    stream = await _load_stream(db, stream_id)
    if stream.campaign_id != campaign_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Stream {stream_label(stream)} does not belong to campaign {campaign_id}.",
        )
    client = request.app.state.keitaro_client
    try:
        return await editor_service.add_offer(
            db,
            stream,
            offer_id=payload.offer_id,
            offer_name=payload.offer_name,
            client=client,
        )
    except ShareCalculationError as exc:
        raise _map_share_error(exc) from exc


@router.post(
    "/campaigns/{campaign_id}/streams/{stream_id}/offers/{offer_id}/remove",
    response_model=CampaignOut,
    summary="Soft-remove an offer from a stream",
)
async def remove_offer_endpoint(
    campaign_id: int,
    stream_id: int,
    offer_id: int,
    db: AsyncSession = Depends(get_db),
) -> Campaign:
    stream = await _load_stream(db, stream_id)
    if stream.campaign_id != campaign_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Stream {stream_label(stream)} does not belong to campaign {campaign_id}.",
        )
    try:
        return await editor_service.remove_offer(db, stream, offer_id)
    except EditorError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except ShareCalculationError as exc:
        raise _map_share_error(exc) from exc


@router.post(
    "/campaigns/{campaign_id}/streams/{stream_id}/offers/{offer_id}/bring-back",
    response_model=CampaignOut,
    summary="Restore a removed offer to active",
)
async def bring_back_offer_endpoint(
    campaign_id: int,
    stream_id: int,
    offer_id: int,
    db: AsyncSession = Depends(get_db),
) -> Campaign:
    stream = await _load_stream(db, stream_id)
    if stream.campaign_id != campaign_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Stream {stream_label(stream)} does not belong to campaign {campaign_id}.",
        )
    try:
        return await editor_service.bring_back_offer(db, stream, offer_id)
    except EditorError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    except ShareCalculationError as exc:
        raise _map_share_error(exc) from exc


@router.patch(
    "/campaigns/{campaign_id}/streams/{stream_id}/offers/{offer_id}",
    response_model=CampaignOut,
    summary="Set an offer's share and/or pinned flag",
)
async def patch_offer_endpoint(
    campaign_id: int,
    stream_id: int,
    offer_id: int,
    payload: OfferPatch,
    db: AsyncSession = Depends(get_db),
) -> Campaign:
    stream = await _load_stream(db, stream_id)
    if stream.campaign_id != campaign_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Stream {stream_label(stream)} does not belong to campaign {campaign_id}.",
        )
    try:
        return await editor_service.update_offer(
            db,
            stream,
            offer_id,
            current_share=payload.current_share,
            is_pinned=payload.is_pinned,
        )
    except EditorError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except ShareCalculationError as exc:
        raise _map_share_error(exc) from exc


# --------------------------------------------------------------------------- #
# Stream-level actions
# --------------------------------------------------------------------------- #
@router.patch(
    "/streams/{stream_id}",
    response_model=CampaignOut,
    summary="Update a stream's redirect config (URL + geo filters)",
)
async def patch_stream_endpoint(
    stream_id: int,
    payload: StreamConfigPatch,
    db: AsyncSession = Depends(get_db),
) -> Campaign:
    """Edit the redirect URL / geo filters of a stream (Stream 1).

    Local-only: marks the stream dirty; Push/Cancel then sync it via the
    existing paths. 404 if the stream does not exist.
    """

    stream = await _load_stream(db, stream_id)
    try:
        return await editor_service.update_stream_config(
            db,
            stream,
            redirect_url=payload.redirect_url,
            geo_filters=payload.geo_filters,
        )
    except EditorError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc


@router.post(
    "/streams/{stream_id}/cancel",
    response_model=CampaignOut,
    summary="Discard a stream's local draft (live server read or delete)",
)
async def cancel_stream_endpoint(
    stream_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Campaign:
    stream = await _load_stream(db, stream_id)
    client = request.app.state.keitaro_client
    try:
        return await editor_service.cancel_stream(db, stream, client)
    except CampaignGone as exc:
        return _gone_response(exc)
    except KeitaroAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to cancel from Keitaro: {exc.message}",
        ) from exc


@router.post(
    "/streams/{stream_id}/push",
    response_model=CampaignOut,
    summary="Push the stream's active offers to Keitaro",
)
async def push_stream_endpoint(
    stream_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Campaign:
    stream = await _load_stream(db, stream_id)
    client = request.app.state.keitaro_client
    try:
        return await editor_service.push_stream(db, stream, client)
    except KeitaroAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to push to Keitaro: {exc.message}",
        ) from exc


@router.post(
    "/campaigns/{campaign_id}/fetch-streams",
    response_model=CampaignOut,
    summary="Fetch the latest streams/offers from Keitaro",
)
async def fetch_streams_endpoint(
    campaign_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Campaign:
    campaign = await _load_campaign(db, campaign_id)
    client = request.app.state.keitaro_client
    try:
        return await editor_service.fetch_streams(db, campaign, client)
    except CampaignGone as exc:
        return _gone_response(exc)
    except EditorError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    except KeitaroAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to fetch streams from Keitaro: {exc.message}",
        ) from exc