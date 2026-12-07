"""Background jobs (ADR-006): poll one job, cancel a queued one, list a session's jobs."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request, Response

from aity_web.api.deps import CurrentUser, JobRunnerDep, SessionServiceDep
from aity_web.models.api import ErrorOut, JobErrorOut, JobOut
from aity_web.services.jobs import Job, JobRunner

router = APIRouter(
    tags=["jobs"],
    responses={401: {"model": ErrorOut}, 404: {"model": ErrorOut}, 422: {"model": ErrorOut}},
)


async def job_out(runner: JobRunner, job: Job) -> JobOut:
    """Build the response for a job; the queue position is counted from the store now."""
    return JobOut(
        id=job.job_id, kind=job.kind, session_id=job.session_id, provider=job.provider,
        model=job.model, input_ids=list(job.input_ids), retry_of=job.retry_of, status=job.status,
        queue_position=await runner.queue_position(job), result_id=job.result_id,
        result_status=job.result_status,
        error=None if job.error is None else JobErrorOut(code=job.error.code, message=job.error.message),
        created_at=job.created_at, started_at=job.started_at, finished_at=job.finished_at,
    )


def accepted(request: Request, response: Response, job: Job) -> None:
    """Set the Location header of a 202 answer to the job's poll route."""
    response.headers["Location"] = request.app.url_path_for("get_job", job_id=str(job.job_id))


@router.get(
    "/jobs/{job_id}", name="get_job", response_model=JobOut,
    responses={410: {"model": ErrorOut}},
)
async def get_job(job_id: UUID, user: CurrentUser, runner: JobRunnerDep) -> JobOut:
    """Poll a job: 404 job_not_found if unknown, expired or not yours, 410 job_lost after a restart."""
    return await job_out(runner, await runner.get(user_id=user.id, job_id=job_id))


@router.delete(
    "/jobs/{job_id}", status_code=204, response_class=Response,
    responses={409: {"model": ErrorOut}, 410: {"model": ErrorOut}},
)
async def cancel_job(job_id: UUID, user: CurrentUser, runner: JobRunnerDep) -> Response:
    """Cancel a queued job; 409 job_running or job_finished otherwise."""
    await runner.cancel(user_id=user.id, job_id=job_id)
    return Response(status_code=204)


@router.get("/sessions/{session_id}/jobs", response_model=list[JobOut])
async def list_session_jobs(
    session_id: UUID, user: CurrentUser, runner: JobRunnerDep, sessions: SessionServiceDep
) -> list[JobOut]:
    """The session's jobs still in memory (finished ones for 1 hour), newest first."""
    await sessions.get(user_id=user.id, session_id=session_id)  # another user's session: 404
    jobs = await runner.list_for_session(user_id=user.id, session_id=session_id)
    return [await job_out(runner, j) for j in jobs]
