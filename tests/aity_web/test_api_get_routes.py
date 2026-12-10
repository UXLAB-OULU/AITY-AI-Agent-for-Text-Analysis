"""Every GET route is read-only (ADR-005 §3.5): reviewed list plus a walk that compares the store."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest

from aity_web.api import create_app
from aity_web.api.cookies import SESSION_COOKIE
from aity_web.api.settings import Settings
from aity_web.repositories.memory import InMemoryStore
from aity_web.services.jobs import Job, new_job_id

from _api_fixtures import FakeKeyRegistry, client_for, make_runtime, register
from _service_fixtures import StepClock
from test_repository_contract import build_analysis, build_comparison, build_synthesis

pytestmark = pytest.mark.asyncio

#: Every GET route, reviewed as read-only. A new GET route fails this test until it is
#: checked to change no state, added here, and given sample values in PATH_SAMPLES.
READ_ONLY_GET_PATHS = {
    "/api/v1/health",
    "/api/v1/health/ready",  # the uploads probe removes its file again
    "/api/v1/auth/me",
    "/api/v1/apikeys",
    "/api/v1/apikeys/{provider}",
    "/api/v1/providers",
    "/api/v1/sessions",
    "/api/v1/sessions/{session_id}",
    "/api/v1/sessions/{session_id}/documents",
    "/api/v1/sessions/{session_id}/analyses",
    "/api/v1/documents/{document_id}",
    "/api/v1/documents/{document_id}/analyses",
    "/api/v1/analyses/{analysis_id}",
    "/api/v1/sessions/{session_id}/comparisons",
    "/api/v1/comparisons/{comparison_id}",
    "/api/v1/sessions/{session_id}/syntheses",
    "/api/v1/syntheses/{synthesis_id}",
    "/api/v1/jobs/{job_id}",
    "/api/v1/sessions/{session_id}/jobs",
    "/api/v1/sessions/{session_id}/export",  # builds the zip in memory, writes nothing
}

#: Values tried for each path parameter: existing rows, missing rows and invalid input.
#: Row ids are added by the walk once the rows exist.
PATH_SAMPLES: dict[str, tuple[str, ...]] = {
    "provider": ("openai", "anthropic", "ollama", "not-a-provider"),
}

_PARAM = re.compile(r"{(\w+)}")


def _get_paths(app) -> set[str]:
    """GET paths from the OpenAPI schema (FastAPI includes routers lazily, so app.routes is not walkable)."""
    return {path for path, ops in app.openapi()["paths"].items() if "get" in ops}


def _expand(path: str, samples: dict[str, tuple[str, ...]]) -> list[str]:
    """Every combination of sample values for the path's parameters."""
    urls = [path]
    for name in _PARAM.findall(path):
        assert name in samples, f"add sample values for path parameter {name!r} of {path}"
        urls = [u.replace(f"{{{name}}}", value) for u in urls for value in samples[name]]
    return urls


def _id_samples(existing: UUID) -> tuple[str, ...]:
    """An existing row, a missing one and a value that is not a UUID."""
    return (str(existing), str(uuid4()), "not-a-uuid")


def _files(root) -> list[str]:
    """Every file under the upload folder."""
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


async def test_every_get_route_is_reviewed_as_read_only():
    app = create_app(Settings(), runtime=make_runtime())
    assert _get_paths(app) == READ_ONLY_GET_PATHS


async def test_no_get_route_changes_state():
    store = InMemoryStore(clock=StepClock())
    registry = FakeKeyRegistry()
    runtime = make_runtime(store, registry=registry)
    app = create_app(Settings(), runtime=runtime)

    async with client_for(app) as user:
        await register(user)
        for provider, key in (("openai", "sk-proj-abcdefghijklmnopqrstuvwxyz0123"), ("gemini", "AIza-key-9")):
            response = await user.post("/api/v1/apikeys", json={"provider": provider, "api_key": key})
            assert response.status_code == 200
        response = await user.post("/api/v1/sessions", json={"name": "SMS pilot"})
        session_id = response.json()["id"]
        response = await user.post(
            f"/api/v1/sessions/{session_id}/documents",
            files={"file": ("notes.txt", b"Quantum software libraries.", "text/plain")},
        )
        assert response.status_code == 201, response.text
        document_id = response.json()["id"]
        response = await user.post(
            f"/api/v1/sessions/{session_id}/documents",
            files={"file": ("more.txt", b"Classical compilers.", "text/plain")},
        )
        assert response.status_code == 201, response.text
        second_id = response.json()["id"]
        token = user.cookies[SESSION_COOKIE]

    user_id = _owner(store)
    async with store.uow_factory() as uow:  # results are written by jobs (groups D, E)
        document = await uow.documents.get(user_id=user_id, document_id=UUID(document_id))
        second = await uow.documents.get(user_id=user_id, document_id=UUID(second_id))
        analysis = build_analysis(document)
        other = build_analysis(second)
        await uow.analyses.add(user_id=user_id, result=analysis)
        await uow.analyses.add(user_id=user_id, result=other)
        comparison = build_comparison(analysis, other)
        synthesis = build_synthesis([analysis, other])
        await uow.comparisons.add(user_id=user_id, result=comparison)
        await uow.syntheses.add(user_id=user_id, result=synthesis)
        await uow.commit()
    jobs = runtime.job_runner.store  # a finished job as a run leaves it (now: the 1-hour sweep keeps it)
    now = datetime.now(timezone.utc)
    job = await jobs.add(Job(
        job_id=new_job_id(), user_id=user_id, session_id=UUID(session_id), kind="analysis",
        provider="gemini", model=analysis.model, input_ids=(document.id,),
        document_ids=(document.id,), created_at=now, status="finished",
        started_at=now, finished_at=now, result_id=analysis.analysis_id, result_status="ok",
    ))

    samples = {
        **PATH_SAMPLES,
        "session_id": _id_samples(UUID(session_id)),
        "document_id": _id_samples(UUID(document_id)),
        "analysis_id": _id_samples(analysis.analysis_id),
        "comparison_id": _id_samples(comparison.comparison_id),
        "synthesis_id": _id_samples(synthesis.synthesis_id),
        "job_id": (str(job.job_id), str(new_job_id()), str(uuid4()), "not-a-uuid"),
    }
    callers = {
        "logged in": {SESSION_COOKIE: token},
        "anonymous": {},
        "stale cookie": {SESSION_COOKIE: "not.a.jwt"},
    }
    before = store._state.copy()
    jobs_before = dict(jobs._jobs)
    files_before = _files(runtime.storage.root)
    urls = sorted(url for path in _get_paths(app) for url in _expand(path, samples))
    assert len(urls) > len(READ_ONLY_GET_PATHS)  # parameters were expanded

    for label, cookies in callers.items():
        async with client_for(app, raise_app_exceptions=False) as client:
            for name, value in cookies.items():
                client.cookies.set(name, value)
            for url in urls:
                response = await client.get(url)
                assert response.status_code < 500, (label, url, response.text)
                assert store._state == before, f"GET {url} ({label}) changed stored state"
                assert jobs._jobs == jobs_before, f"GET {url} ({label}) changed the job store"
                assert _files(runtime.storage.root) == files_before, f"GET {url} ({label}) changed files"
                assert registry.calls == [], f"GET {url} ({label}) called a provider"
                for header in response.headers.get_list("set-cookie"):  # never logs anyone in
                    assert "max-age=0" in header.lower(), (label, url, header)

    async with client_for(app) as client:  # the token still works: nothing was revoked
        client.cookies.set(SESSION_COOKIE, token)
        assert (await client.get("/api/v1/auth/me")).status_code == 200


def _owner(store: InMemoryStore) -> UUID:
    """The id of the one registered user."""
    (user,) = store._state.users.values()
    return user.id
