"""The /api/v1 router; each feature adds its own sub-router here."""

from fastapi import APIRouter

from aity_web.api.routes import apikeys, auth, health

API_PREFIX = "/api/v1"

api_router = APIRouter(prefix=API_PREFIX)
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(apikeys.router)

__all__ = ["API_PREFIX", "api_router"]
