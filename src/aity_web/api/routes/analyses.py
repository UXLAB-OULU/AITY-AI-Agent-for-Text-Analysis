"""Analyses: start one as a job, retry a failed one, read, list per session or document, delete."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request, Response

from aity_web.api.deps import AnalysisServiceDep, CurrentUser, JobRunnerDep
from aity_web.api.routes.jobs import accepted, job_out
from aity_web.models.api import AnalysisCreate, AnalysisResultOut, ErrorOut, JobOut

router = APIRouter(
    tags=["analyses"],
    responses={401: {"model": ErrorOut}, 404: {"model": ErrorOut}, 422: {"model": ErrorOut}},
)

_SUBMIT_ANSWERS = {
    409: {"model": ErrorOut}, 429: {"model": ErrorOut}, 503: {"model": ErrorOut},
}


@router.post(
    "/sessions/{session_id}/analyses", status_code=202, response_model=JobOut,
    responses=_SUBMIT_ANSWERS,
)
async def submit_analysis(
    session_id: UUID,
    body: AnalysisCreate,
    request: Request,
    response: Response,
    user: CurrentUser,
    analyses: AnalysisServiceDep,
    runner: JobRunnerDep,
) -> JobOut:
    """Start an analysis of a document of the session as a job; poll the Location for its end."""
    job = await analyses.submit_analysis(
        user_id=user.id, session_id=session_id, document_id=body.document_id,
        provider=body.provider, model=body.model,
    )
    accepted(request, response, job)
    return await job_out(runner, job)


@router.post(
    "/analyses/{analysis_id}/retry", status_code=202, response_model=JobOut,
    responses=_SUBMIT_ANSWERS,
)
async def retry_analysis(
    analysis_id: UUID,
    request: Request,
    response: Response,
    user: CurrentUser,
    analyses: AnalysisServiceDep,
    runner: JobRunnerDep,
) -> JobOut:
    """Retry a failed analysis whose output was broken or cut off; the row is overwritten in place."""
    job = await analyses.submit_retry(user_id=user.id, analysis_id=analysis_id)
    accepted(request, response, job)
    return await job_out(runner, job)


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


@router.delete(
    "/analyses/{analysis_id}", status_code=204, response_class=Response,
    responses={409: {"model": ErrorOut}},
)
async def delete_analysis(
    analysis_id: UUID, user: CurrentUser, analyses: AnalysisServiceDep
) -> Response:
    """Delete one analysis result and the comparisons and syntheses built on it; 409 while a job uses it."""
    await analyses.delete(user_id=user.id, analysis_id=analysis_id)
    return Response(status_code=204)
