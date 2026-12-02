"""Liveness probe for docker compose and nginx."""

from fastapi import APIRouter

from aity_web.models.api import HealthOut

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthOut)
async def health() -> HealthOut:
    """Return ok while the process serves requests; does not touch the database."""
    return HealthOut(status="ok")
