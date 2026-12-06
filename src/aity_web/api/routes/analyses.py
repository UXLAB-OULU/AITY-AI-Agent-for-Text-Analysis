"""Stored analysis results: read, list per session or document, and delete."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Response

from aity_web.api.deps import AnalysisServiceDep, CurrentUser
from aity_web.models.api import AnalysisResultOut, ErrorOut

router = APIRouter(
    tags=["analyses"],
    responses={401: {"model": ErrorOut}, 404: {"model": ErrorOut}, 422: {"model": ErrorOut}},
)


@router.get("/sessions/{session_id}/analyses", response_model=list[AnalysisResultOut])
async def list_session_analyses(
    session_id: UUID, user: CurrentUser, analyses: AnalysisServiceDep
) -> list[AnalysisResultOut]:
    """List a session's analyses, newest first, failed ones included."""
    rows = await analyses.list_for_session(user_id=user.id, session_id=session_id)
    return [AnalysisResultOut.from_domain(r) for r in rows]


@router.get("/documents/{document_id}/analyses", response_model=list[AnalysisResultOut])
async def list_document_analyses(
    document_id: UUID, user: CurrentUser, analyses: AnalysisServiceDep
) -> list[AnalysisResultOut]:
    """List a document's analyses, newest first, failed ones included."""
    rows = await analyses.list_for_document(user_id=user.id, document_id=document_id)
    return [AnalysisResultOut.from_domain(r) for r in rows]


@router.get("/analyses/{analysis_id}", response_model=AnalysisResultOut)
async def get_analysis(
    analysis_id: UUID, user: CurrentUser, analyses: AnalysisServiceDep
) -> AnalysisResultOut:
    """Return one analysis result."""
    return AnalysisResultOut.from_domain(
        await analyses.get(user_id=user.id, analysis_id=analysis_id)
    )


@router.delete("/analyses/{analysis_id}", status_code=204, response_class=Response)
async def delete_analysis(
    analysis_id: UUID, user: CurrentUser, analyses: AnalysisServiceDep
) -> Response:
    """Delete one analysis result."""
    await analyses.delete(user_id=user.id, analysis_id=analysis_id)
    return Response(status_code=204)
