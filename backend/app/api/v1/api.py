"""Aggregated API v1 router."""

from fastapi import APIRouter

from app.api.v1.endpoints import campaigns, health, keitaro, streams

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(keitaro.router)
api_router.include_router(campaigns.router)
api_router.include_router(streams.router)