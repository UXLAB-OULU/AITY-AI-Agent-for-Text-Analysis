"""Liveness and readiness probes for docker compose, nginx and deploy.yml."""

from fastapi import APIRouter, Response

from aity_web.api.deps import RuntimeDep
from aity_web.models.api import HealthOut, ReadinessChecksOut, ReadyOut

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthOut)
async def health() -> HealthOut:
    """Return ok while the process serves requests; does not touch the database."""
    return HealthOut(status="ok")


@router.get("/health/ready", response_model=ReadyOut, responses={503: {"model": ReadyOut}})
async def ready(runtime: RuntimeDep, response: Response) -> ReadyOut:
    """Check the database, Ollama, the pinned Built-in model and the uploads folder; 503 if any fails.

    No login, no error text. A runtime built without checks (tests) is not ready.
    """
    if runtime.readiness is None:
        checks = ReadinessChecksOut(
            database="fail", ollama="fail", pinned_model="fail", uploads_dir="fail"
        )
        ready_now = False
    else:
        report = await runtime.readiness.check()
        checks = ReadinessChecksOut(
            database=report.database, ollama=report.ollama,
            pinned_model=report.pinned_model, uploads_dir=report.uploads_dir,
        )
        ready_now = report.ready
    if not ready_now:
        response.status_code = 503
    return ReadyOut(status="ready" if ready_now else "not_ready", checks=checks)
