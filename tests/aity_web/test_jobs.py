"""JobRunner and InMemoryJobStore (ADR-006 §7.5): order, positions, caps, duplicates, cancel, TTL, shutdown."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from uuid import RFC_4122, UUID, uuid4

import pytest
import pytest_asyncio

from aity_web.services.jobs import (
    DuplicateJobError,
    HasQueuedJobsError,
    HasRunningJobError,
    ApiKeyInUseError,
    InMemoryJobStore,
    JobFailure,
    JobFinishedError,
    JobLostError,
    JobNotFoundError,
    JobRunner,
    JobRunningError,
    RunOutcome,
    ShuttingDownError,
    TooManyJobsError,
    ensure_key_unused,
    ensure_unused,
    new_job_id,
    uuid7_millis,
)

pytestmark = pytest.mark.asyncio

ALICE, BOB = uuid4(), uuid4()
SESSION = uuid4()
BUILTIN = ("ollama", "qwen3.5:4b")
CLOUD = ("gemini", "gemini-3.5-flash-lite")


class Script:
    """Runs that log their start and end and wait on their own gate."""

    def __init__(self) -> None:
        self.log: list[tuple[str, str]] = []
        self.gates: dict[str, asyncio.Event] = {}

    def run(self, name: str, *, fail: BaseException | None = None, status: str = "ok"):
        gate = self.gates.setdefault(name, asyncio.Event())

        async def run() -> RunOutcome:
            self.log.append(("start", name))
            try:
                await gate.wait()
            except asyncio.CancelledError:
                self.log.append(("cancelled", name))
                raise
            self.log.append(("end", name))
            if fail is not None:
                raise fail
            return RunOutcome(result_id=uuid4(), result_status=status)

        return run

    def release(self, *names: str) -> None:
        for name in names:
            self.gates[name].set()

    def started(self) -> list[str]:
        return [name for event, name in self.log if event == "start"]


async def settle(rounds: int = 10) -> None:
    for _ in range(rounds):
        await asyncio.sleep(0)


async def submit(
    runner, script, name, *, user=ALICE, target=BUILTIN, inputs=None, kind="analysis",
    retry_of=None, documents=None, session=SESSION, **run_kw,
):
    inputs = inputs if inputs is not None else (uuid4(),)
    return await runner.submit(
        user_id=user, session_id=session, kind=kind, provider=target[0], model=target[1],
        input_ids=inputs, document_ids=documents if documents is not None else inputs,
        run=script.run(name, **run_kw), retry_of=retry_of,
    )


async def status(runner, job, user=ALICE) -> str:
    return (await runner.get(user_id=user, job_id=job.job_id)).status


@pytest.fixture
def script():
    return Script()


@pytest_asyncio.fixture
async def runner():
    r = JobRunner(user_caps={})  # caps tested separately
    yield r
    await r.shutdown(wait_s=0)


# --- ids ---


async def test_new_job_id_is_a_uuid7_with_the_creation_time():
    before = time.time_ns() // 1_000_000
    jid = new_job_id()
    after = time.time_ns() // 1_000_000
    assert jid.version == 7 and jid.variant == RFC_4122
    assert before <= uuid7_millis(jid) <= after
    assert new_job_id(now_ms=1234).int >> 80 == 1234
    assert len({new_job_id() for _ in range(1000)}) == 1000


async def test_uuid7_millis_is_none_for_other_uuids():
    assert uuid7_millis(uuid4()) is None
    assert uuid7_millis(UUID(int=0)) is None


# --- order and queue position on the Built-in semaphore ---


async def test_builtin_jobs_start_one_at_a_time_in_submit_order(runner, script):
    jobs = [await submit(runner, script, n) for n in "ABCD"]
    await settle()
    assert script.started() == ["A"]
    assert [await status(runner, j) for j in jobs] == ["running", "queued", "queued", "queued"]
    assert [await runner.queue_position(await runner.get(user_id=ALICE, job_id=j.job_id))
            for j in jobs] == [None, 1, 2, 3]
    script.release(*"ABCD")
    await runner.wait_idle()
    assert script.started() == list("ABCD")
    assert [await status(runner, j) for j in jobs] == ["finished"] * 4


async def test_order_holds_after_a_queued_waiter_is_cancelled(runner, script):
    jobs = dict(zip("ABCD", [await submit(runner, script, n) for n in "ABCD"]))
    await settle()
    await runner.cancel(user_id=ALICE, job_id=jobs["C"].job_id)
    with pytest.raises(JobNotFoundError):
        await runner.get(user_id=ALICE, job_id=jobs["C"].job_id)
    d = await runner.get(user_id=ALICE, job_id=jobs["D"].job_id)
    assert await runner.queue_position(d) == 2  # only B is still ahead
    script.release(*"ABCD")
    await runner.wait_idle()
    assert script.started() == ["A", "B", "D"]


async def test_cancel_right_after_wake_up_passes_the_permit_on(runner, script):
    jobs = dict(zip("ABC", [await submit(runner, script, n) for n in "ABC"]))
    await settle()
    script.release("A")
    await asyncio.sleep(0)  # A ends and releases: B is woken but has not run yet
    assert ("end", "A") in script.log and await status(runner, jobs["B"]) == "queued"
    await runner.cancel(user_id=ALICE, job_id=jobs["B"].job_id)
    script.release("B", "C")
    await runner.wait_idle()
    assert script.started() == ["A", "C"]  # the permit B was given went on to C


async def test_queue_position_counts_every_users_builtin_jobs(runner, script):
    await submit(runner, script, "A", user=BOB)
    await submit(runner, script, "B", user=BOB)
    mine = await submit(runner, script, "C")
    cloud = await submit(runner, script, "D", target=CLOUD)
    await settle()
    assert await runner.queue_position(mine) == 2
    assert await runner.queue_position(cloud) is None
    script.release(*"ABCD")


async def test_cloud_jobs_run_at_once_and_in_parallel(runner, script):
    jobs = [await submit(runner, script, n, target=CLOUD) for n in "AB"]
    assert [j.status for j in jobs] == ["running", "running"]
    assert all(j.started_at is not None for j in jobs)
    await settle()
    assert script.started() == ["A", "B"]
    script.release("A", "B")
    await runner.wait_idle()


# --- how a run ends ---


async def test_a_run_with_a_row_ends_finished_with_its_result(runner, script):
    job = await submit(runner, script, "A", target=CLOUD, status="failed")
    script.release("A")
    await runner.wait_idle()
    done = await runner.get(user_id=ALICE, job_id=job.job_id)
    assert done.status == "finished" and done.result_status == "failed"
    assert done.result_id is not None and done.error is None
    assert done.started_at <= done.finished_at


async def test_job_failure_ends_failed_with_its_code(runner, script):
    job = await submit(runner, script, "A", fail=JobFailure("document_gone", "The document went."))
    script.release("A")
    await runner.wait_idle()
    done = await runner.get(user_id=ALICE, job_id=job.job_id)
    assert done.status == "failed" and done.result_id is None
    assert (done.error.code, done.error.message) == ("document_gone", "The document went.")


async def test_an_escaping_exception_is_internal_error_and_logs_the_type_only(runner, script, caplog):
    caplog.set_level(logging.INFO)
    job = await submit(runner, script, "A", fail=ValueError("sk-secret-in-message"))
    script.release("A")
    await runner.wait_idle()
    done = await runner.get(user_id=ALICE, job_id=job.job_id)
    assert done.status == "failed" and done.error.code == "internal_error"
    assert "ValueError" in caplog.text and "sk-secret" not in caplog.text
    # the runner carries on
    nxt = await submit(runner, script, "B")
    script.release("B")
    await runner.wait_idle()
    assert await status(runner, nxt) == "finished"


# --- duplicates and the per-user cap ---


async def test_duplicates_compare_inputs_as_a_set(runner, script):
    a, b = uuid4(), uuid4()
    await submit(runner, script, "A", kind="comparison", inputs=(a, b))
    with pytest.raises(DuplicateJobError):
        await submit(runner, script, "B", kind="comparison", inputs=(b, a))
    await submit(runner, script, "C", kind="comparison", inputs=(a, b), target=CLOUD)  # other provider
    await submit(runner, script, "D", kind="synthesis", inputs=(a, b))  # other kind
    await submit(runner, script, "E", kind="comparison", inputs=(a, b), user=BOB)  # other user
    script.release(*"ACDE")
    await runner.wait_idle()
    await submit(runner, script, "F", kind="comparison", inputs=(a, b))  # finished jobs never block
    script.release("F")


async def test_a_retry_is_a_duplicate_only_of_a_retry_of_the_same_row(runner, script):
    doc, row = uuid4(), uuid4()
    await submit(runner, script, "A", inputs=(doc,), retry_of=row)
    with pytest.raises(DuplicateJobError):
        await submit(runner, script, "B", inputs=(doc,), retry_of=row)
    await submit(runner, script, "C", inputs=(doc,))  # a new run of the same document
    await submit(runner, script, "D", inputs=(doc,), retry_of=uuid4())  # another row
    script.release(*"ACD")


async def test_builtin_cap_is_two_per_user_across_sessions_and_kinds(script):
    runner = JobRunner()
    await submit(runner, script, "A")
    await submit(runner, script, "B", kind="synthesis", session=uuid4())
    with pytest.raises(TooManyJobsError):
        await submit(runner, script, "C", kind="comparison")
    await submit(runner, script, "D", user=BOB)  # other users are not affected
    for n in "EFGH":  # cloud is not capped
        await submit(runner, script, n, target=CLOUD)
    script.release("A")
    await settle()
    await submit(runner, script, "I")  # A ended: room for one more
    script.release(*"BDEFGHI")
    await runner.shutdown(wait_s=1)


# --- reading, cancelling, other users ---


async def test_another_users_job_is_not_found(runner, script):
    job = await submit(runner, script, "A")
    with pytest.raises(JobNotFoundError):
        await runner.get(user_id=BOB, job_id=job.job_id)
    with pytest.raises(JobNotFoundError):
        await runner.cancel(user_id=BOB, job_id=job.job_id)
    assert await runner.list_for_session(user_id=BOB, session_id=SESSION) == []
    script.release("A")


async def test_list_for_session_is_newest_first(runner, script):
    jobs = [await submit(runner, script, n) for n in "AB"]
    await submit(runner, script, "C", session=uuid4())
    listed = await runner.list_for_session(user_id=ALICE, session_id=SESSION)
    assert [j.job_id for j in listed] == [jobs[1].job_id, jobs[0].job_id]
    script.release(*"ABC")


async def test_cancel_only_queued_jobs(runner, script):
    running, queued = await submit(runner, script, "A"), await submit(runner, script, "B")
    await settle()
    with pytest.raises(JobRunningError):
        await runner.cancel(user_id=ALICE, job_id=running.job_id)
    await runner.cancel(user_id=ALICE, job_id=queued.job_id)
    with pytest.raises(JobNotFoundError):
        await runner.cancel(user_id=ALICE, job_id=queued.job_id)
    script.release("A")
    await runner.wait_idle()
    with pytest.raises(JobFinishedError):
        await runner.cancel(user_id=ALICE, job_id=running.job_id)
    assert script.started() == ["A"]


async def test_pre_restart_ids_are_lost_other_unknown_ids_not_found():
    start = datetime.now(timezone.utc)
    runner = JobRunner(InMemoryJobStore(started_at=start))
    old = new_job_id(now_ms=int(start.timestamp() * 1000) - 5_000)
    with pytest.raises(JobLostError):
        await runner.get(user_id=ALICE, job_id=old)
    with pytest.raises(JobLostError):
        await runner.cancel(user_id=BOB, job_id=old)  # whoever owned it
    for unknown in (uuid4(), new_job_id()):
        with pytest.raises(JobNotFoundError):
            await runner.get(user_id=ALICE, job_id=unknown)


async def test_finished_jobs_are_dropped_after_one_hour(script):
    now = [datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)]
    runner = JobRunner(clock=lambda: now[0])
    job = await submit(runner, script, "A", target=CLOUD)
    script.release("A")
    await runner.wait_idle()
    now[0] += timedelta(minutes=59)
    assert await status(runner, job) == "finished"
    now[0] += timedelta(minutes=1)
    with pytest.raises(JobNotFoundError):
        await runner.get(user_id=ALICE, job_id=job.job_id)


async def test_active_jobs_are_never_swept(script):
    now = [datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)]
    runner = JobRunner(clock=lambda: now[0])
    job = await submit(runner, script, "A")
    await settle()
    now[0] += timedelta(hours=5)
    assert await status(runner, job) == "running"
    script.release("A")
    await runner.wait_idle()


# --- blocked deletes ---


async def test_active_using_finds_a_comparison_through_its_documents(runner, script):
    doc_a, doc_b, an_a, an_b = uuid4(), uuid4(), uuid4(), uuid4()
    job = await submit(runner, script, "A", kind="comparison", inputs=(an_a, an_b),
                       documents=(doc_a, doc_b))
    store = runner.store
    for kw in ({"document_ids": (doc_b,)}, {"input_ids": (an_a,)}, {"session_ids": (SESSION,)}):
        assert [j.job_id for j in await store.active_using(user_id=ALICE, **kw)] == [job.job_id]
    assert await store.active_using(user_id=BOB, document_ids=(doc_b,)) == []
    assert await store.active_using(user_id=ALICE, document_ids=(uuid4(),)) == []
    script.release("A")
    await runner.wait_idle()
    assert await store.active_using(user_id=ALICE, document_ids=(doc_b,)) == []


async def test_ensure_unused_says_running_before_queued(runner, script):
    doc = uuid4()
    running = await submit(runner, script, "A", documents=(doc,))
    queued = await submit(runner, script, "B", documents=(doc,))
    await settle()
    with pytest.raises(HasRunningJobError):
        await ensure_unused(runner.store, user_id=ALICE, document_ids=(doc,))
    script.release("A")
    await settle()
    with pytest.raises(HasRunningJobError):  # B took the permit
        await ensure_unused(runner.store, user_id=ALICE, document_ids=(doc,))
    other = uuid4()
    q1 = await submit(runner, script, "C", documents=(other,))
    with pytest.raises(HasQueuedJobsError) as info:
        await ensure_unused(runner.store, user_id=ALICE, document_ids=(other,))
    assert info.value.job_ids == (q1.job_id,)
    await ensure_unused(runner.store, user_id=BOB, document_ids=(other,))
    script.release("B", "C")
    await runner.wait_idle()
    await ensure_unused(runner.store, user_id=ALICE, document_ids=(doc, other))
    assert running and queued


async def test_ensure_key_unused(runner, script):
    await submit(runner, script, "A", target=CLOUD)
    with pytest.raises(ApiKeyInUseError):
        await ensure_key_unused(runner.store, user_id=ALICE, provider="gemini")
    await ensure_key_unused(runner.store, user_id=ALICE, provider="openai")
    await ensure_key_unused(runner.store, user_id=BOB, provider="gemini")
    script.release("A")
    await runner.wait_idle()
    await ensure_key_unused(runner.store, user_id=ALICE, provider="gemini")


# --- shutdown ---


async def test_shutdown_cancels_queued_waits_for_running_then_cancels(script):
    runner = JobRunner(user_caps={})
    a = await submit(runner, script, "A")  # Built-in, running
    b = await submit(runner, script, "B")  # Built-in, queued
    c = await submit(runner, script, "C", target=CLOUD)  # cloud, never released
    await settle()
    stopping = asyncio.create_task(runner.shutdown(wait_s=0.2))
    await settle()
    assert not runner.accepting
    with pytest.raises(ShuttingDownError):
        await submit(runner, script, "D", target=CLOUD)
    with pytest.raises(JobNotFoundError):
        await runner.get(user_id=ALICE, job_id=b.job_id)
    script.release("A")  # A ends inside the wait and still records its result
    await stopping
    assert await status(runner, a) == "finished"
    assert ("cancelled", "C") in script.log and "B" not in script.started()
    assert c is not None


async def test_shutdown_with_nothing_running_returns_at_once():
    runner = JobRunner()
    await asyncio.wait_for(runner.shutdown(), timeout=1)


async def test_job_out_literals_match_the_job_record():
    from typing import get_args

    from aity_web.models.api import JobKindOut, JobStatusOut
    from aity_web.services.jobs import JobKind, JobStatus

    assert get_args(JobKindOut) == get_args(JobKind)
    assert get_args(JobStatusOut) == get_args(JobStatus)
