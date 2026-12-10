"""Session export as a CSV zip download (docs/export.md)."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response

from aity_web.api.deps import CurrentUser, ExportServiceDep
from aity_web.models.api import ErrorOut

router = APIRouter(tags=["export"], responses={401: {"model": ErrorOut}, 422: {"model": ErrorOut}})


@router.get(
    "/sessions/{session_id}/export",
    response_class=Response,
    responses={
        200: {"content": {"application/zip": {}}, "description": "The session as a zip of CSVs"},
        404: {"model": ErrorOut},
    },
)
async def export_session(
    session_id: UUID,
    user: CurrentUser,
    exports: ExportServiceDep,
    format: Literal["csv"] = Query("csv", description="Only csv in v1; json is future work."),  # noqa: A002
) -> Response:
    """Download the session's documents, analyses, comparisons and syntheses as CSV files in a zip."""
    export = await exports.export_csv(user_id=user.id, session_id=session_id)
    return Response(
        content=export.content,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{export.filename}"',
            "Cache-Control": "no-store",
        },
    )
