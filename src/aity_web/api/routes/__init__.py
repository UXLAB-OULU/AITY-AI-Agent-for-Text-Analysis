"""The /api/v1 router; each feature adds its own sub-router here."""

from fastapi import APIRouter

from aity_web.api.routes import (
    analyses,
    apikeys,
    auth,
    comparisons,
    documents,
    export,
    health,
    jobs,
    providers,
    sessions,
    syntheses,
)

API_PREFIX = "/api/v1"

api_router = APIRouter(prefix=API_PREFIX)
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(apikeys.router)
api_router.include_router(providers.router)
api_router.include_router(sessions.router)
api_router.include_router(documents.router)
api_router.include_router(analyses.router)
api_router.include_router(comparisons.router)
api_router.include_router(syntheses.router)
api_router.include_router(export.router)
api_router.include_router(jobs.router)

__all__ = ["API_PREFIX", "api_router"]
