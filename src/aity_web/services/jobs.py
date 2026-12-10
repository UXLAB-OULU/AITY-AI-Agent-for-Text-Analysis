"""Background jobs (ADR-006): the job record, the in-memory job store and the job runner."""

from __future__ import annotations

import asyncio
import itertools
import logging
import os
import time
from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from types import MappingProxyType
from typing import Literal, Protocol
from uuid import UUID

from aity_web.log_context import job_id_var
from aity_web.services._common import Clock, utc_now

log = logging.getLogger(__name__)

JobKind = Literal["analysis", "comparison", "synthesis"]
JobStatus = Literal["queued", "running", "finished", "failed"]
ResultStatus = Literal["ok", "partial", "failed"]

PROVIDER_LIMITS: Mapping[str, int] = MappingProxyType({"ollama": 1})
"""Jobs of a provider that may run at once; a provider not listed has no limit."""

USER_CAPS: Mapping[str, int] = MappingProxyType({"ollama": 2})
"""Queued plus running jobs one user may have per provider; a provider not listed has no cap."""

USER_BUILTIN_CAP = USER_CAPS["ollama"]
JOB_TTL = timedelta(hours=1)
SHUTDOWN_WAIT_S = 45.0

_MS_MASK = (1 << 48) - 1


# --- ids ---


def new_job_id(now_ms: int | None = None) -> UUID:
    """Return a UUIDv7: 48-bit Unix time in ms, version 7, RFC 4122 variant, random bits."""
    ms = time.time_ns() // 1_000_000 if now_ms is None else now_ms
    value = ((ms & _MS_MASK) << 80) | int.from_bytes(os.urandom(10), "big")
    value = (value & ~(0xF << 76)) | (0x7 << 76)
    value = (value & ~(0x3 << 62)) | (0x2 << 62)
    return UUID(int=value)


def uuid7_millis(value: UUID) -> int | None:
    """Return the creation time of a UUIDv7 in Unix ms, or None for any other UUID."""
    if value.version != 7:  # None unless the variant is RFC 4122
        return None
    return value.int >> 80


# --- errors the API maps to an answer ---


class JobError(Exception):
    """Base of the job errors; the message is user-safe."""

    default_message = "The job request cannot be accepted."

    def __init__(self, message: str | None = None) -> None:
        """Create the error with its default message unless one is given."""
        super().__init__(message or self.default_message)

    @property
    def message(self) -> str:
        """The user-safe message."""
        return str(self)


class JobNotFoundError(JobError):
    """Unknown, expired, cancelled or another user's job."""

    default_message = "The job was not found."


class JobLostError(JobError):
    """The job was created before the last restart and was lost with it."""

    default_message = "The job was lost when the service restarted. Check the results, then start it again."


class DuplicateJobError(JobError):
    """The same job is already queued or running."""

    default_message = "The same job is already queued or running."

    def __init__(self, job_id: UUID | None = None) -> None:
        """Create the error; job_id is the existing job (logged, not shown)."""
        super().__init__()
        self.job_id = job_id


class TooManyJobsError(JobError):
    """The user already has the maximum of AITY Built-in jobs queued or running."""

    default_message = (
        f"You already have {USER_BUILTIN_CAP} AITY Built-in jobs queued or running. "
        "Wait until one ends."
    )


class ShuttingDownError(JobError):
    """The runner is stopping and accepts no new work."""

    default_message = "The service is restarting. Try again in a minute."


class JobRunningError(JobError):
    """A running job cannot be cancelled."""

    default_message = "The job is already running and cannot be cancelled."


class JobFinishedError(JobError):
    """The job has already ended."""

    default_message = "The job has already ended."


class HasQueuedJobsError(JobError):
    """Queued jobs use the data the user wants to delete."""

    default_message = "Queued jobs use this data. Cancel them first, then delete."

    def __init__(self, job_ids: Collection[UUID]) -> None:
        """Create the error with the ids of the blocking jobs."""
        super().__init__()
        self.job_ids = tuple(job_ids)


class HasRunningJobError(JobError):
    """A running job uses the data the user wants to delete."""

    default_message = "A running job uses this data. Wait until it ends, then delete."


class ApiKeyInUseError(JobError):
    """A queued or running job of the user needs the provider's key."""

    default_message = "A queued or running job uses this key. Wait until it ends or cancel it, then delete the key."


class NotRetryableError(JobError):
    """The row is not a failed result that a retry can fix."""

    default_message = (
        "Only results that failed because the output was broken or cut off can be retried. "
        "Start a new request instead."
    )


class JobFailure(Exception):
    """Raised by a job's run when it ends without writing a row; becomes the job's error."""

    def __init__(self, code: str, message: str) -> None:
        """Create the failure with a machine code and a user-safe message."""
        super().__init__(message)
        self.code = code
        self.message = message


# --- records ---


@dataclass(frozen=True, slots=True)
class JobErrorInfo:
    """The error of a failed job."""

    code: str
    message: str


@dataclass(frozen=True, slots=True)
class RunOutcome:
    """What a run returns when it wrote its result row."""

    result_id: UUID
    result_status: ResultStatus


@dataclass(frozen=True, slots=True)
class Job:
    """One job; a new instance replaces the old one on every state change."""

    job_id: UUID
    user_id: UUID
    session_id: UUID
    kind: JobKind
    provider: str
    model: str
    input_ids: tuple[UUID, ...]
    document_ids: tuple[UUID, ...]
    created_at: datetime
    retry_of: UUID | None = None
    seq: int = 0
    status: JobStatus = "queued"
    result_id: UUID | None = None
    result_status: ResultStatus | None = None
    error: JobErrorInfo | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @property
    def active(self) -> bool:
        """True while queued or running."""
        return self.status in ("queued", "running")

    @property
    def duplicate_key(self) -> tuple:
        """Jobs with equal keys are duplicates while active; inputs compare as a set."""
        return (
            self.user_id, self.kind, self.provider, self.model,
            frozenset(self.input_ids), self.retry_of,
        )


RunFn = Callable[[], Awaitable[RunOutcome]]


# --- store ---


class JobStore(Protocol):
    """Where jobs live; filters by owner. A SQL store can replace the in-memory one.
    For current MVP Objective, JobStore is a dict in memory, consider SQL job store as future improvement.
    """

    async def add(self, job: Job) -> Job:
        """Store a new job and return it with its insertion counter (seq) set."""
        ...

    async def get(self, *, user_id: UUID, job_id: UUID) -> Job | None:
        """Return the user's job, or None."""
        ...

    async def replace(self, job: Job) -> None:
        """Store a new state of an existing job."""
        ...

    async def remove(self, job_id: UUID) -> None:
        """Drop a job (cancelled while queued)."""
        ...

    async def list_for_session(self, *, user_id: UUID, session_id: UUID) -> list[Job]:
        """The user's jobs of a session, newest first."""
        ...

    async def find_active_duplicate(self, job: Job) -> Job | None:
        """An active job with the same duplicate key, or None."""
        ...

    async def count_active(self, *, user_id: UUID, provider: str) -> int:
        """Number of the user's queued and running jobs on a provider."""
        ...

    async def active_using(
        self,
        *,
        user_id: UUID,
        session_ids: Collection[UUID] = (),
        document_ids: Collection[UUID] = (),
        input_ids: Collection[UUID] = (),
        retry_of: Collection[UUID] = (),
    ) -> list[Job]:
        """The user's queued and running jobs that use any of the given rows."""
        ...

    async def queued_ahead(self, job: Job) -> int:
        """Queued jobs of the same provider (any user) with a lower seq."""
        ...

    async def is_lost(self, job_id: UUID) -> bool:
        """True for a UUIDv7 created before this store started (lost in a restart)."""
        ...


class InMemoryJobStore:
    """JobStore in a dict; finished jobs are swept 1 hour after they end, on every call."""

    def __init__(
        self,
        *,
        clock: Clock = utc_now,
        ttl: timedelta = JOB_TTL,
        started_at: datetime | None = None,
    ) -> None:
        """Create an empty store; started_at (default: now) separates lost ids from unknown ones.

        Test-only: clock, ttl and started_at; the app uses the defaults.
        """
        self._jobs: dict[UUID, Job] = {}
        self._seq = itertools.count(1)
        self._clock = clock
        self._ttl = ttl
        started = started_at or datetime.now(timezone.utc)
        self._started_ms = int(started.timestamp() * 1000)

    async def add(self, job: Job) -> Job:
        """Store a new job and return it with its insertion counter (seq) set."""
        self._sweep()
        if job.job_id in self._jobs:
            raise ValueError(f"job {job.job_id} already exists")
        job = replace(job, seq=next(self._seq))
        self._jobs[job.job_id] = job
        return job

    async def get(self, *, user_id: UUID, job_id: UUID) -> Job | None:
        """Return the user's job, or None."""
        self._sweep()
        job = self._jobs.get(job_id)
        return job if job is not None and job.user_id == user_id else None

    async def replace(self, job: Job) -> None:
        """Store a new state of an existing job; a job removed meanwhile stays removed."""
        if job.job_id in self._jobs:
            self._jobs[job.job_id] = job
        self._sweep()

    async def remove(self, job_id: UUID) -> None:
        """Drop a job."""
        self._jobs.pop(job_id, None)
        self._sweep()

    async def list_for_session(self, *, user_id: UUID, session_id: UUID) -> list[Job]:
        """The user's jobs of a session, newest first."""
        self._sweep()
        jobs = [j for j in self._jobs.values() if j.user_id == user_id and j.session_id == session_id]
        return sorted(jobs, key=lambda j: j.seq, reverse=True)

    async def find_active_duplicate(self, job: Job) -> Job | None:
        """An active job with the same duplicate key, or None."""
        self._sweep()
        key = job.duplicate_key
        return next(
            (j for j in self._jobs.values() if j.active and j.duplicate_key == key), None
        )

    async def count_active(self, *, user_id: UUID, provider: str) -> int:
        """Number of the user's queued and running jobs on a provider."""
        self._sweep()
        return sum(
            1 for j in self._jobs.values()
            if j.active and j.user_id == user_id and j.provider == provider
        )

    async def active_using(
        self,
        *,
        user_id: UUID,
        session_ids: Collection[UUID] = (),
        document_ids: Collection[UUID] = (),
        input_ids: Collection[UUID] = (),
        retry_of: Collection[UUID] = (),
    ) -> list[Job]:
        """The user's queued and running jobs that use any of the given rows, oldest first."""
        self._sweep()
        sessions, documents = set(session_ids), set(document_ids)
        inputs, retried = set(input_ids), set(retry_of)
        found = [
            j for j in self._jobs.values()
            if j.active and j.user_id == user_id and (
                j.session_id in sessions
                or not documents.isdisjoint(j.document_ids)
                or not inputs.isdisjoint(j.input_ids)
                or (j.retry_of is not None and j.retry_of in retried)
            )
        ]
        return sorted(found, key=lambda j: j.seq)

    async def queued_ahead(self, job: Job) -> int:
        """Queued jobs of the same provider (any user) with a lower seq."""
        self._sweep()
        return sum(
            1 for j in self._jobs.values()
            if j.status == "queued" and j.provider == job.provider and j.seq < job.seq
        )

    async def is_lost(self, job_id: UUID) -> bool:
        """True for a UUIDv7 created before this store started (lost in a restart)."""
        ms = uuid7_millis(job_id)
        return ms is not None and ms < self._started_ms

    def __len__(self) -> int:
        """Number of stored jobs; test-only, for assertions on sweeping."""
        return len(self._jobs)

    def _sweep(self) -> None:
        """Drop finished and failed jobs whose finished_at is at least ttl ago."""
        cutoff = self._clock() - self._ttl
        expired = [
            jid for jid, j in self._jobs.items()
            if not j.active and j.finished_at is not None and j.finished_at <= cutoff
        ]
        for jid in expired:
            del self._jobs[jid]


# --- blocked deletes (ADR-006 §4.9) ---


async def ensure_unused(
    store: JobStore,
    *,
    user_id: UUID,
    session_ids: Collection[UUID] = (),
    document_ids: Collection[UUID] = (),
    input_ids: Collection[UUID] = (),
    retry_of: Collection[UUID] = (),
) -> None:
    """Raise HasRunningJobError or HasQueuedJobsError if an active job uses any of the rows."""
    jobs = await store.active_using(
        user_id=user_id, session_ids=session_ids, document_ids=document_ids,
        input_ids=input_ids, retry_of=retry_of,
    )
    if any(j.status == "running" for j in jobs):
        raise HasRunningJobError()
    if jobs:
        raise HasQueuedJobsError([j.job_id for j in jobs])


async def ensure_key_unused(store: JobStore, *, user_id: UUID, provider: str) -> None:
    """Raise ApiKeyInUseError if the user has a queued or running job on the provider."""
    if await store.count_active(user_id=user_id, provider=provider):
        raise ApiKeyInUseError()


# --- runner ---


class JobRunner:
    """Runs jobs as tasks in this process: provider semaphores, per-user caps, cancel, shutdown."""

    def __init__(
        self,
        store: JobStore | None = None,
        *,
        limits: Mapping[str, int] = PROVIDER_LIMITS,
        user_caps: Mapping[str, int] = USER_CAPS,
        clock: Clock = utc_now,
        new_id: Callable[[], UUID] = new_job_id,
    ) -> None:
        """Create the runner; it accepts work at once, start() and shutdown() frame the app's life.

        Test-only: limits, user_caps, clock and new_id; the app uses the defaults.
        """
        self._store: JobStore = store if store is not None else InMemoryJobStore(clock=clock)
        self._limits = dict(limits)
        self._caps = dict(user_caps)
        self._clock = clock
        self._new_id = new_id
        # FIFO for waiting tasks on Python 3.11+ (ADR-006 §3.3); created before any loop runs
        self._semaphores = {p: asyncio.Semaphore(n) for p, n in self._limits.items()}
        self._tasks: dict[UUID, asyncio.Task[None]] = {}  # strong refs: no task is collected mid-run
        self._running: set[UUID] = set()
        self._submit_lock = asyncio.Lock()
        self._accepting = True

    @property
    def store(self) -> JobStore:
        """The job store (also used for the blocked-delete checks)."""
        return self._store

    @property
    def accepting(self) -> bool:
        """False once shutdown() has started."""
        return self._accepting

    async def start(self) -> None:
        """Open the runner for work at app startup (a new runner is already open)."""
        self._accepting = True

    async def submit(
        self,
        *,
        user_id: UUID,
        session_id: UUID,
        kind: JobKind,
        provider: str,
        model: str,
        input_ids: Collection[UUID],
        document_ids: Collection[UUID],
        run: RunFn,
        retry_of: UUID | None = None,
    ) -> Job:
        """Store a job and start its task; DuplicateJobError, TooManyJobsError, ShuttingDownError."""
        now = self._clock()
        limited = provider in self._semaphores
        job = Job(
            job_id=self._new_id(), user_id=user_id, session_id=session_id, kind=kind,
            provider=provider, model=model, input_ids=tuple(input_ids),
            document_ids=tuple(dict.fromkeys(document_ids)), created_at=now, retry_of=retry_of,
            status="queued" if limited else "running", started_at=None if limited else now,
        )
        async with self._submit_lock:  # checks and insert as one step
            duplicate = await self._store.find_active_duplicate(job)
            if duplicate is not None:
                raise DuplicateJobError(duplicate.job_id)
            cap = self._caps.get(provider)
            if cap is not None and await self._store.count_active(user_id=user_id, provider=provider) >= cap:
                raise TooManyJobsError()
            if not self._accepting:
                raise ShuttingDownError()
            job = await self._store.add(job)
            if not limited:
                self._running.add(job.job_id)
            self._tasks[job.job_id] = asyncio.create_task(self._run(job, run), name=f"job-{job.job_id}")
        log.info("job %s queued (%s, %s/%s)", job.job_id, kind, provider, model)
        return job

    async def get(self, *, user_id: UUID, job_id: UUID) -> Job:
        """Return the user's job; JobLostError for a pre-restart id, JobNotFoundError otherwise."""
        job = await self._store.get(user_id=user_id, job_id=job_id)
        if job is not None:
            return job
        if await self._store.is_lost(job_id):
            raise JobLostError()
        raise JobNotFoundError()

    async def list_for_session(self, *, user_id: UUID, session_id: UUID) -> list[Job]:
        """The user's jobs of a session still in memory, newest first."""
        return await self._store.list_for_session(user_id=user_id, session_id=session_id)

    async def queue_position(self, job: Job) -> int | None:
        """1 + queued jobs of the same provider ahead of this one; None unless queued."""
        if job.status != "queued":
            return None
        return 1 + await self._store.queued_ahead(job)

    async def cancel(self, *, user_id: UUID, job_id: UUID) -> None:
        """Cancel a queued job and drop it; JobRunningError, JobFinishedError, or as for get()."""
        job = await self.get(user_id=user_id, job_id=job_id)
        if job.status == "running":
            raise JobRunningError()
        if job.status != "queued":
            raise JobFinishedError()
        task = self._tasks.pop(job_id, None)
        if task is not None:
            task.cancel()
        await self._store.remove(job_id)
        log.info("job %s cancelled while queued", job_id)

    async def wait_idle(self) -> None:
        """Wait until no job task is left; test-only, the app never calls it."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks.values()), return_exceptions=True)

    async def shutdown(self, wait_s: float = SHUTDOWN_WAIT_S) -> None:
        """Stop accepting, cancel queued jobs, wait up to wait_s for running ones, cancel the rest."""
        self._accepting = False
        tasks = dict(self._tasks)
        queued = {jid: t for jid, t in tasks.items() if jid not in self._running}
        running = [t for jid, t in tasks.items() if jid in self._running]
        for jid, task in queued.items():
            task.cancel()
            await self._store.remove(jid)
        if running:
            log.info("shutdown: waiting up to %.0f s for %d running job(s)", wait_s, len(running))
            _, pending = await asyncio.wait(running, timeout=wait_s)
            for task in pending:
                task.cancel()
            if pending:
                log.warning("shutdown: cancelled %d job(s) still running", len(pending))
        await asyncio.gather(*tasks.values(), return_exceptions=True)

    # --- inside the task ---

    async def _run(self, job: Job, run: RunFn) -> None:
        """Wait for the provider's permit if it has a limit, then execute.

        The task's log lines carry the job ID (and the submitting request's ID, inherited).
        """
        job_id_var.set(str(job.job_id))  # the task has its own context copy
        try:
            semaphore = self._semaphores.get(job.provider)
            if semaphore is None:
                await self._execute(job, run)
                return
            async with semaphore:
                job = replace(job, status="running", started_at=self._clock())
                self._running.add(job.job_id)
                await self._store.replace(job)
                await self._execute(job, run)
        finally:
            self._tasks.pop(job.job_id, None)
            self._running.discard(job.job_id)

    async def _execute(self, job: Job, run: RunFn) -> None:
        """Call the run and record how it ended; an escaping exception becomes internal_error."""
        try:
            outcome = await run()
        except JobFailure as exc:
            log.info("job %s failed: %s", job.job_id, exc.code)
            await self._end(job, "failed", error=JobErrorInfo(exc.code, exc.message))
        except Exception as exc:  # CancelledError is not an Exception: it propagates
            log.error("job %s (%s): unexpected %s", job.job_id, job.kind, type(exc).__name__)
            await self._end(
                job, "failed",
                error=JobErrorInfo("internal_error", "The job failed because of an internal error."),
            )
        else:
            await self._end(
                job, "finished", result_id=outcome.result_id, result_status=outcome.result_status
            )

    async def _end(self, job: Job, status: JobStatus, **changes: object) -> None:
        """Store the final state of a job."""
        await self._store.replace(replace(job, status=status, finished_at=self._clock(), **changes))


__all__ = [
    "JOB_TTL",
    "PROVIDER_LIMITS",
    "SHUTDOWN_WAIT_S",
    "USER_BUILTIN_CAP",
    "USER_CAPS",
    "ApiKeyInUseError",
    "DuplicateJobError",
    "HasQueuedJobsError",
    "HasRunningJobError",
    "InMemoryJobStore",
    "Job",
    "JobError",
    "JobErrorInfo",
    "JobFailure",
    "JobFinishedError",
    "JobKind",
    "JobLostError",
    "JobNotFoundError",
    "JobRunner",
    "JobRunningError",
    "JobStatus",
    "JobStore",
    "NotRetryableError",
    "ResultStatus",
    "RunFn",
    "RunOutcome",
    "ShuttingDownError",
    "TooManyJobsError",
    "ensure_key_unused",
    "ensure_unused",
    "new_job_id",
    "uuid7_millis",
]
