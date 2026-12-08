"""Comparisons: start one as a job, retry a failed one, read, list per session, delete."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request, Response

from aity_web.api.deps import ComparisonServiceDep, CurrentUser, JobRunnerDep
from aity_web.api.routes._inputs import inputs_out
from aity_web.api.routes.jobs import accepted, job_out
from aity_web.models.api import ComparisonCreate, ComparisonOut, ErrorOut, JobOut

router = APIRouter(
    tags=["comparisons"],
    responses={401: {"model": ErrorOut}, 404: {"model": ErrorOut}, 422: {"model": ErrorOut}},
)

_SUBMIT_ANSWERS = {
    409: {"model": ErrorOut}, 429: {"model": ErrorOut}, 503: {"model": ErrorOut},
}


@router.post(
    "/sessions/{session_id}/comparisons", status_code=202, response_model=JobOut,
    responses=_SUBMIT_ANSWERS,
)
async def submit_comparison(
    session_id: UUID,
    body: ComparisonCreate,
    request: Request,
    response: Response,
    user: CurrentUser,
    comparisons: ComparisonServiceDep,
    runner: JobRunnerDep,
) -> JobOut:
    """Start a comparison of two ok analyses of the session as a job; the first is Result A."""
    job = await comparisons.submit_comparison(
        user_id=user.id, session_id=session_id, analysis_ids=body.analysis_ids,
        provider=body.provider, model=body.model,
    )
    accepted(request, response, job)
    return await job_out(runner, job)


@router.post(
    "/comparisons/{comparison_id}/retry", status_code=202, response_model=JobOut,
    responses=_SUBMIT_ANSWERS,
)
async def retry_comparison(
    comparison_id: UUID,
    request: Request,
    response: Response,
    user: CurrentUser,
    comparisons: ComparisonServiceDep,
    runner: JobRunnerDep,
) -> JobOut:
    """Retry a failed comparison whose output was broken or cut off; the row is overwritten in place."""
    job = await comparisons.submit_retry(user_id=user.id, comparison_id=comparison_id)
    accepted(request, response, job)
    return await job_out(runner, job)


@router.get("/sessions/{session_id}/comparisons", response_model=list[ComparisonOut])
async def list_session_comparisons(
    session_id: UUID, user: CurrentUser, comparisons: ComparisonServiceDep
) -> list[ComparisonOut]:
    """List a session's comparisons, newest first, failed ones included."""
    shown = await comparisons.show_for_session(user_id=user.id, session_id=session_id)
    return [ComparisonOut.from_domain(s.result, inputs_out(s.inputs)) for s in shown]


@router.get("/comparisons/{comparison_id}", response_model=ComparisonOut)
async def get_comparison(
    comparison_id: UUID, user: CurrentUser, comparisons: ComparisonServiceDep
) -> ComparisonOut:
    """Return one comparison with its two inputs."""
    shown = await comparisons.show(user_id=user.id, comparison_id=comparison_id)
    return ComparisonOut.from_domain(shown.result, inputs_out(shown.inputs))


@router.delete(
    "/comparisons/{comparison_id}", status_code=204, response_class=Response,
    responses={409: {"model": ErrorOut}},
)
async def delete_comparison(
    comparison_id: UUID, user: CurrentUser, comparisons: ComparisonServiceDep
) -> Response:
    """Delete one comparison; 409 while a retry of it waits or runs."""
    await comparisons.delete(user_id=user.id, comparison_id=comparison_id)
    return Response(status_code=204)
