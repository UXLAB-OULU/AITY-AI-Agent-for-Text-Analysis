"""Syntheses: start one as a job, retry a failed one, read, list per session, delete."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request, Response

from aity_web.api.deps import SynthesisServiceDep, CurrentUser, JobRunnerDep
from aity_web.api.routes._inputs import inputs_out
from aity_web.api.routes.jobs import accepted, job_out
from aity_web.models.api import SynthesisCreate, SynthesisOut, ErrorOut, JobOut

router = APIRouter(
    tags=["syntheses"],
    responses={401: {"model": ErrorOut}, 404: {"model": ErrorOut}, 422: {"model": ErrorOut}},
)

_SUBMIT_ANSWERS = {
    409: {"model": ErrorOut}, 429: {"model": ErrorOut}, 503: {"model": ErrorOut},
}


@router.post(
    "/sessions/{session_id}/syntheses", status_code=202, response_model=JobOut,
    responses=_SUBMIT_ANSWERS,
)
async def submit_synthesis(
    session_id: UUID,
    body: SynthesisCreate,
    request: Request,
    response: Response,
    user: CurrentUser,
    syntheses: SynthesisServiceDep,
    runner: JobRunnerDep,
) -> JobOut:
    """Start a synthesis of 2-5 ok analyses of the session, one per document, as a job; the order gives the labels 1 to n."""
    job = await syntheses.submit_synthesis(
        user_id=user.id, session_id=session_id, analysis_ids=body.analysis_ids,
        provider=body.provider, model=body.model,
    )
    accepted(request, response, job)
    return await job_out(runner, job)


@router.post(
    "/syntheses/{synthesis_id}/retry", status_code=202, response_model=JobOut,
    responses=_SUBMIT_ANSWERS,
)
async def retry_synthesis(
    synthesis_id: UUID,
    request: Request,
    response: Response,
    user: CurrentUser,
    syntheses: SynthesisServiceDep,
    runner: JobRunnerDep,
) -> JobOut:
    """Retry a failed synthesis whose output was broken or cut off; the row is overwritten in place."""
    job = await syntheses.submit_retry(user_id=user.id, synthesis_id=synthesis_id)
    accepted(request, response, job)
    return await job_out(runner, job)


@router.get("/sessions/{session_id}/syntheses", response_model=list[SynthesisOut])
async def list_session_syntheses(
    session_id: UUID, user: CurrentUser, syntheses: SynthesisServiceDep
) -> list[SynthesisOut]:
    """List a session's syntheses, newest first, failed ones included."""
    shown = await syntheses.show_for_session(user_id=user.id, session_id=session_id)
    return [SynthesisOut.from_domain(s.result, inputs_out(s.inputs)) for s in shown]


@router.get("/syntheses/{synthesis_id}", response_model=SynthesisOut)
async def get_synthesis(
    synthesis_id: UUID, user: CurrentUser, syntheses: SynthesisServiceDep
) -> SynthesisOut:
    """Return one synthesis with its inputs."""
    shown = await syntheses.show(user_id=user.id, synthesis_id=synthesis_id)
    return SynthesisOut.from_domain(shown.result, inputs_out(shown.inputs))


@router.delete(
    "/syntheses/{synthesis_id}", status_code=204, response_class=Response,
    responses={409: {"model": ErrorOut}},
)
async def delete_synthesis(
    synthesis_id: UUID, user: CurrentUser, syntheses: SynthesisServiceDep
) -> Response:
    """Delete one synthesis; 409 while a retry of it waits or runs."""
    await syntheses.delete(user_id=user.id, synthesis_id=synthesis_id)
    return Response(status_code=204)
