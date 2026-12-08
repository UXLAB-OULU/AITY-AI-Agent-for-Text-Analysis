"""The flow shared by comparisons and syntheses: submit checks, the job's run, retry, read and
delete (ADR-010 §4.9, ADR-006).
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, ClassVar, Generic, Literal, TypeVar
from uuid import UUID, uuid4

from pydantic import BaseModel

from aity_web.llm.prompts import render_prompt, with_retry_suffix
from aity_web.llm.registry import LLMProviderRegistry
from aity_web.models._result_rules import RETRYABLE_FAILURE_KINDS
from aity_web.models.llm_config import LLMConfig
from aity_web.repositories.base import ConflictError, NotFoundError, UnitOfWork
from aity_web.services._common import Clock, UowFactory, utc_now
from aity_web.services._inputs import Input, InputGoneError, InputIndex, InputSlot, require_ok
from aity_web.services._llm_call import CallResult, structured_call
from aity_web.services.analysis_service import (
    MissingApiKeyError,
    ResultGoneError,
    SessionGoneError,
    default_registry,
)
from aity_web.services.apikey_service import ApiKeyService, StoredKeyUnreadableError
from aity_web.services.jobs import (
    Job,
    JobFailure,
    JobRunner,
    NotRetryableError,
    RunOutcome,
    ensure_unused,
)

log = logging.getLogger(__name__)

R = TypeVar("R", bound=BaseModel)  # the stored result row
P = TypeVar("P", bound=BaseModel)  # the LLM payload

#: JobFailure code and message per start-of-job guard or execute error (ADR-006 §7.3); user-safe.
_JOB_FAILURES: tuple[tuple[type[Exception], str, str], ...] = (
    (ResultGoneError, "result_gone", "The result was deleted before the retry could finish."),
    (SessionGoneError, "session_gone", "The session was deleted before the job could finish."),
    (InputGoneError, "input_gone", "An input analysis was deleted before the job could finish."),
    (MissingApiKeyError, "missing_api_key",
     "No API key is saved for this provider. Add one, then start again."),
    (StoredKeyUnreadableError, "stored_key_unreadable",
     "The saved API key can no longer be read. Enter it again, then start again."),
)


@dataclass(frozen=True, slots=True)
class Plan:
    """What submit checked: the user, the session, the inputs in label order and the request."""

    user_id: UUID
    session_id: UUID
    analysis_ids: tuple[UUID, ...]
    config: LLMConfig
    requires_api_key: bool


@dataclass(frozen=True, slots=True)
class Shown(Generic[R]):
    """A stored result with its inputs, read live for display."""

    result: R
    inputs: list[InputSlot]


class MultiInputService(ABC, Generic[R, P]):
    """Submits, runs, retries, shows and deletes results built from several input analyses."""

    kind: ClassVar[Literal["comparison", "synthesis"]]
    prompt_variant: ClassVar[str]
    payload_model: ClassVar[type[BaseModel]]

    def __init__(
        self,
        uow_factory: UowFactory,
        apikeys: ApiKeyService,
        *,
        registry: LLMProviderRegistry | None = None,
        runner: JobRunner | None = None,
        clock: Clock = utc_now,
        new_id: Callable[[], UUID] = uuid4,
    ) -> None:
        """Create the service; the job runner is needed by submit and blocks deletes of rows in use."""
        self._uow_factory = uow_factory
        self._apikeys = apikeys
        self._registry = registry
        self._runner = runner
        self._clock = clock
        self._new_id = new_id

    # --- hooks of the concrete services ---

    @abstractmethod
    def _labels(self, n: int) -> tuple[str, ...]:
        """Labels of n inputs in order."""

    def _check_inputs(self, inputs: Sequence[Input]) -> None:
        """Extra submit checks after the ok check; none by default."""

    @abstractmethod
    def _repo(self, uow: UnitOfWork) -> Any:
        """The repository of the stored rows."""

    @abstractmethod
    def _row_id(self, row: R) -> UUID:
        """The row's id."""

    @abstractmethod
    def _row_inputs(self, row: R) -> tuple[UUID, ...]:
        """The row's input analysis ids in label order."""

    @abstractmethod
    def _block(self, inputs: Sequence[Input]) -> str:
        """The $inputs text of the prompt."""

    @abstractmethod
    def _figures(self, inputs: Sequence[Input]) -> BaseModel:
        """The computed sustainability figures."""

    @abstractmethod
    def _schema(self) -> dict[str, Any]:
        """The provider-facing JSON schema."""

    @abstractmethod
    def _normalize(self, payload: P) -> P:
        """The normalised payload."""

    @abstractmethod
    def _issues(self, payload: P) -> list[str]:
        """The issues of a normalised payload."""

    @abstractmethod
    def _build(
        self, *, row_id: UUID, plan: Plan, call: CallResult[P], sustainability: BaseModel,
        created_at: datetime, finished_at: datetime,
    ) -> R:
        """The row to store."""

    # --- submit (ADR-010 §4.1, ADR-006 §4.3) ---

    async def _submit(
        self, *, user_id: UUID, session_id: UUID, analysis_ids: Sequence[UUID],
        provider: str, model: str,
    ) -> Job:
        """Check the request and queue a job; raises before anything is queued."""
        runner = self._require_runner()
        ids = tuple(analysis_ids)
        if len(set(ids)) != len(ids):
            raise ValueError("input analyses must be distinct")
        async with self._uow_factory() as uow:  # another user's session: 404
            index = await InputIndex.load(uow, user_id=user_id, session_id=session_id)
        inputs = index.require(ids, self._labels(len(ids)))  # another session's input: 404
        require_ok(inputs)
        self._check_inputs(inputs)
        plan = self._plan(user_id, session_id, ids, provider, model, self.prompt_variant)
        await self._require_saved_key(plan)
        return await runner.submit(
            user_id=user_id, session_id=session_id, kind=self.kind,
            provider=plan.config.provider, model=plan.config.model,
            input_ids=ids, document_ids=[i.document.id for i in inputs],
            run=lambda: self._run_job(plan),
        )

    async def _submit_retry(self, *, user_id: UUID, row_id: UUID) -> Job:
        """Queue a retry of a failed row with a retryable failure_kind (ADR-006 §4.10)."""
        runner = self._require_runner()
        async with self._uow_factory() as uow:
            row = await self._repo(uow).get(user_id=user_id, **{self._id_arg: row_id})
            index = await InputIndex.load(uow, user_id=user_id, session_id=row.session_id)
        if row.status != "failed" or row.failure_kind not in RETRYABLE_FAILURE_KINDS:
            raise NotRetryableError()
        ids = self._row_inputs(row)
        inputs = index.require(ids, self._labels(len(ids)))
        plan = self._plan(user_id, row.session_id, ids, row.provider, row.model, row.prompt_variant)
        await self._require_saved_key(plan)
        return await runner.submit(
            user_id=user_id, session_id=row.session_id, kind=self.kind,
            provider=plan.config.provider, model=plan.config.model,
            input_ids=ids, document_ids=[i.document.id for i in inputs], retry_of=row_id,
            run=lambda: self._run_job(plan, retry_of=row_id),
        )

    # --- read and delete ---

    @property
    def _id_arg(self) -> str:
        """Keyword of the row id in the repository methods."""
        return f"{self.kind}_id"

    async def _get(self, *, user_id: UUID, row_id: UUID) -> R:
        """Return one of the user's rows."""
        async with self._uow_factory() as uow:
            return await self._repo(uow).get(user_id=user_id, **{self._id_arg: row_id})

    async def list_for_session(self, *, user_id: UUID, session_id: UUID) -> list[R]:
        """List a session's rows, newest first.

        Test-only: the routes use show_for_session(), which adds the inputs.
        """
        async with self._uow_factory() as uow:
            return await self._repo(uow).list_for_session(user_id=user_id, session_id=session_id)

    async def _show(self, *, user_id: UUID, row_id: UUID) -> Shown[R]:
        """One of the user's rows with its inputs read live."""
        async with self._uow_factory() as uow:
            row = await self._repo(uow).get(user_id=user_id, **{self._id_arg: row_id})
            index = await InputIndex.load(uow, user_id=user_id, session_id=row.session_id)
        return self._shown(row, index)

    async def show_for_session(self, *, user_id: UUID, session_id: UUID) -> list[Shown[R]]:
        """A session's rows, newest first, each with its inputs read live."""
        async with self._uow_factory() as uow:
            rows = await self._repo(uow).list_for_session(user_id=user_id, session_id=session_id)
            index = await InputIndex.load(uow, user_id=user_id, session_id=session_id)
        return [self._shown(row, index) for row in rows]

    async def _delete(self, *, user_id: UUID, row_id: UUID) -> None:
        """Delete one row, unless a retry job of it waits or runs (409)."""
        if self._runner is not None:
            await ensure_unused(self._runner.store, user_id=user_id, retry_of=(row_id,))
        async with self._uow_factory() as uow:
            await self._repo(uow).delete(user_id=user_id, **{self._id_arg: row_id})
            await uow.commit()

    def _shown(self, row: R, index: InputIndex) -> Shown[R]:
        """The row with its input slots."""
        ids = self._row_inputs(row)
        return Shown(row, index.slots(ids, self._labels(len(ids))))

    # --- the job's run ---

    def _plan(
        self, user_id: UUID, session_id: UUID, analysis_ids: tuple[UUID, ...],
        provider: str, model: str, prompt_variant: str,
    ) -> Plan:
        """Check provider and model against the registry (unknown or inactive raises) and fix the request."""
        handle = (self._registry or default_registry()).create(provider, model)
        config = LLMConfig(provider=provider, model=handle.model, prompt_variant=prompt_variant)
        return Plan(user_id, session_id, analysis_ids, config, handle.requires_api_key)

    async def _require_saved_key(self, plan: Plan) -> None:
        """MissingApiKeyError unless a key is saved for a cloud provider (not decrypted here)."""
        if not plan.requires_api_key:
            return
        info = await self._apikeys.get_info(user_id=plan.user_id, provider=plan.config.provider)
        if info is None:
            raise MissingApiKeyError(f"no {plan.config.provider} API key is saved for this account")

    def _require_runner(self) -> JobRunner:
        """The job runner; submit cannot work without one."""
        if self._runner is None:
            raise RuntimeError(f"{type(self).__name__} was created without a job runner")
        return self._runner

    async def _run_job(self, plan: Plan, *, retry_of: UUID | None = None) -> RunOutcome:
        """Execute; known failures become JobFailure."""
        try:
            row = await self._execute(plan, retry_of=retry_of)
        except Exception as exc:
            for cls, code, message in _JOB_FAILURES:
                if isinstance(exc, cls):
                    raise JobFailure(code, message) from None
            raise
        return RunOutcome(result_id=self._row_id(row), result_status=row.status)

    async def _execute(self, plan: Plan, *, retry_of: UUID | None = None) -> R:
        """Read the inputs, compute the figures, call the model, then add the row (or replace it)."""
        registry = self._registry or default_registry()
        config = plan.config

        # --- 1. inputs, figures and key; no transaction stays open ---
        inputs = await self._load_at_start(plan, retry_of)
        sustainability = self._figures(inputs)
        handle = registry.create(config.provider, config.model)
        prompt = render_prompt(
            config.prompt_variant, self._block(inputs), action=self.kind,
            profile=handle.prompt_profile,
        )
        if retry_of is not None:
            prompt = with_retry_suffix(prompt)
        api_key: str | None = None
        if plan.requires_api_key:  # the key saved now, even if replaced since submit
            api_key = await self._apikeys.get_key(user_id=plan.user_id, provider=config.provider)
            if not api_key:
                raise MissingApiKeyError(f"no {config.provider} API key is saved for this account")

        # --- 2. the LLM call, no transaction open, not measured (ADR-010 §4.6) ---
        created_at = self._clock()
        call: CallResult[P] = await structured_call(
            handle, api_key, prompt, payload_model=self.payload_model, schema=self._schema(),
            normalize=self._normalize, issues=self._issues, what=self.kind,
        )
        del api_key  # the plaintext key lives no longer than the call
        finished_at = self._clock()

        row = self._build(
            row_id=retry_of or self._new_id(), plan=plan, call=call,
            sustainability=sustainability, created_at=created_at, finished_at=finished_at,
        )

        # --- 3. write: one short transaction ---
        if retry_of is not None:
            await self._write_retry(plan, row)
        else:
            await self._write_new(plan, row)
        return row

    async def _load_at_start(self, plan: Plan, retry_of: UUID | None) -> list[Input]:
        """At job start: the session, an input or a retried row may have gone since submit."""
        user_id = plan.user_id
        async with self._uow_factory() as uow:
            try:
                index = await InputIndex.load(uow, user_id=user_id, session_id=plan.session_id)
            except NotFoundError:
                raise SessionGoneError("the session was deleted before the job started") from None
            try:
                inputs = index.require(plan.analysis_ids, self._labels(len(plan.analysis_ids)))
            except NotFoundError:
                raise InputGoneError("an input analysis was deleted before the job started") from None
            if retry_of is not None:
                try:
                    await self._repo(uow).get(user_id=user_id, **{self._id_arg: retry_of})
                except NotFoundError:
                    raise ResultGoneError("the retried result was deleted before the job started") from None
        return inputs

    async def _write_new(self, plan: Plan, row: R) -> None:
        """Add the row and touch the session; SessionGoneError or InputGoneError if they went."""
        try:
            async with self._uow_factory() as uow:
                await self._repo(uow).add(user_id=plan.user_id, result=row)
                await uow.sessions.touch(user_id=plan.user_id, session_id=plan.session_id)
                await uow.commit()
        except (NotFoundError, ConflictError) as exc:
            log.warning("%s %s dropped: its session or an input went during the call (%s)",
                        self.kind, self._row_id(row), type(exc).__name__)
            async with self._uow_factory() as uow:
                try:
                    await uow.sessions.get(user_id=plan.user_id, session_id=plan.session_id)
                except NotFoundError:
                    raise SessionGoneError("the session was deleted during the job") from exc
            raise InputGoneError("an input analysis was deleted during the job") from exc

    async def _write_retry(self, plan: Plan, row: R) -> None:
        """Overwrite the retried row in place; ResultGoneError if it went meanwhile."""
        try:
            async with self._uow_factory() as uow:
                await self._repo(uow).replace(user_id=plan.user_id, result=row)
                await uow.sessions.touch(user_id=plan.user_id, session_id=plan.session_id)
                await uow.commit()
        except NotFoundError as exc:
            log.warning("retry of %s %s dropped: the row was deleted during the call",
                        self.kind, self._row_id(row))
            raise ResultGoneError("the result was deleted while it was being retried") from exc


__all__ = ["MultiInputService", "Plan", "Shown"]
