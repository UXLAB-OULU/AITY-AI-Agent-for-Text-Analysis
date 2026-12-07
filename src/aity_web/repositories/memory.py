"""In-memory repositories and unit of work, used only in tests."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import UUID, uuid4

from aity_web.models import (
    AnalysisResult,
    CloudProviderName,
    ComparisonResult,
    Document,
    Session,
    SynthesisResult,
    User,
    UserApiKey,
)
from aity_web.repositories.base import (
    DEFAULT_PAGE_SIZE,
    UNSET,
    AnalysisRepository,
    ComparisonRepository,
    ConflictError,
    CredentialRepository,
    DocumentRepository,
    NotFoundError,
    SessionRepository,
    SynthesisRepository,
    UnitOfWork,
    Unset,
    UserRepository,
)
from aity_web.repositories._identity import (
    ANALYSIS_IDENTITY,
    COMPARISON_IDENTITY,
    SYNTHESIS_IDENTITY,
    check_same_identity,
)

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    """Return the current time in UTC."""
    return datetime.now(timezone.utc)


@dataclass
class _State:
    """All rows held by the in-memory store."""

    users: dict[UUID, User] = field(default_factory=dict)
    sessions: dict[UUID, Session] = field(default_factory=dict)
    documents: dict[UUID, Document] = field(default_factory=dict)
    analyses: dict[UUID, AnalysisResult] = field(default_factory=dict)
    comparisons: dict[UUID, ComparisonResult] = field(default_factory=dict)
    syntheses: dict[UUID, SynthesisResult] = field(default_factory=dict)
    credentials: dict[tuple[UUID, str], UserApiKey] = field(default_factory=dict)

    def copy(self) -> _State:
        # Domain models are frozen, so copying the dicts is enough.
        """Return a copy of the state; frozen models make copying the dicts enough."""
        return _State(
            users=dict(self.users),
            sessions=dict(self.sessions),
            documents=dict(self.documents),
            analyses=dict(self.analyses),
            comparisons=dict(self.comparisons),
            syntheses=dict(self.syntheses),
            credentials=dict(self.credentials),
        )


class InMemoryStore:
    """The committed data shared by every unit of work built from it."""

    def __init__(self, *, clock: Clock = utc_now) -> None:
        """Create an empty store with a clock."""
        self.clock = clock
        self._state = _State()

    def uow_factory(self) -> InMemoryUnitOfWork:
        """Build a unit of work on this store."""
        return InMemoryUnitOfWork(self)

    def _snapshot(self) -> _State:
        """Copy the committed state for a unit of work."""
        return self._state.copy()

    def _publish(self, state: _State) -> None:
        """Replace the committed state with a unit of work's copy."""
        self._state = state.copy()


class _Repo:
    """Base class of the in-memory repositories."""

    def __init__(self, uow: InMemoryUnitOfWork) -> None:
        """Bind the repository to its unit of work."""
        self._uow = uow

    @property
    def _s(self) -> _State:
        """The unit of work's private working state."""
        return self._uow._active_state()

    def _now(self) -> datetime:
        """Return the current time from the store's clock."""
        return self._uow._store.clock()

    def _owned_session(self, user_id: UUID, session_id: UUID) -> Session:
        """Return the user's session; missing and not-owned both raise NotFoundError."""
        row = self._s.sessions.get(session_id)
        if row is None or row.user_id != user_id:
            raise NotFoundError(f"session {session_id} not found")
        return row

    def _owned_document(self, user_id: UUID, document_id: UUID) -> Document:
        """Return the user's document; missing and not-owned both raise NotFoundError."""
        row = self._s.documents.get(document_id)
        if row is None or row.user_id != user_id:
            raise NotFoundError(f"document {document_id} not found")
        return row

    def _owned_analysis(self, user_id: UUID, analysis_id: UUID) -> AnalysisResult:
        """Return the user's result; missing and not-owned both raise NotFoundError."""
        row = self._s.analyses.get(analysis_id)
        if row is None or row.user_id != user_id:
            raise NotFoundError(f"analysis {analysis_id} not found")
        return row

    def _owned_inputs(self, user_id: UUID, session_id: UUID, analysis_ids) -> None:
        """Check that every input analysis is the user's (NotFoundError) and in the session
        (ValueError).
        """
        for aid in analysis_ids:
            if self._owned_analysis(user_id, aid).session_id != session_id:
                raise ValueError(f"input analysis {aid} is not in the result's session")

    def _require_user(self, user_id: UUID) -> None:
        """Raise NotFoundError if the user does not exist."""
        if user_id not in self._s.users:
            raise NotFoundError(f"user {user_id} not found")


class InMemoryUserRepository(_Repo, UserRepository):
    """In-memory UserRepository."""

    async def add(self, *, username: str, password_hash: str) -> User:
        """Create a user; ConflictError if the username is taken."""
        if any(u.username == username for u in self._s.users.values()):
            raise ConflictError(f"username {username!r} is taken")
        user = User(id=uuid4(), username=username, password_hash=password_hash, created_at=self._now())
        self._s.users[user.id] = user
        return user

    async def get(self, *, user_id: UUID) -> User:
        """Return the user; NotFoundError if there is none."""
        user = self._s.users.get(user_id)
        if user is None:
            raise NotFoundError(f"user {user_id} not found")
        return user

    async def get_by_username(self, *, username: str) -> User | None:
        """Return the user with this exact username, or None."""
        return next((u for u in self._s.users.values() if u.username == username), None)

    async def update_password_hash(self, *, user_id: UUID, password_hash: str) -> None:
        """Replace the user's stored password hash; NotFoundError if there is no such user."""
        user = await self.get(user_id=user_id)
        self._s.users[user_id] = User.model_validate(
            {**user.model_dump(), "password_hash": password_hash}
        )

    async def set_tokens_valid_after(self, *, user_id: UUID, at: datetime) -> None:
        """Store `at` as the user's logout cut-off (tokens_valid_after); NotFoundError if no such user."""
        user = await self.get(user_id=user_id)
        self._s.users[user_id] = User.model_validate(
            {**user.model_dump(), "tokens_valid_after": at}
        )


class InMemorySessionRepository(_Repo, SessionRepository):
    """In-memory SessionRepository."""

    async def add(self, *, user_id: UUID, name: str, description: str | None = None) -> Session:
        """Create a session for the user."""
        self._require_user(user_id)
        now = self._now()
        row = Session(
            id=uuid4(), user_id=user_id, name=name, description=description,
            created_at=now, updated_at=now,
        )
        self._s.sessions[row.id] = row
        return row

    async def get(self, *, user_id: UUID, session_id: UUID) -> Session:
        """Return one of the user's sessions."""
        return self._owned_session(user_id, session_id)

    async def list(
        self, *, user_id: UUID, limit: int = DEFAULT_PAGE_SIZE, offset: int = 0
    ) -> list[Session]:
        """List the user's sessions, most recently updated first."""
        if limit < 1 or offset < 0:
            raise ValueError("limit must be >= 1 and offset >= 0")
        rows = [s for s in self._s.sessions.values() if s.user_id == user_id]
        rows.sort(key=lambda s: str(s.id))
        rows.sort(key=lambda s: s.updated_at, reverse=True)
        return rows[offset : offset + limit]

    async def update(
        self,
        *,
        user_id: UUID,
        session_id: UUID,
        name: str | Unset = UNSET,
        description: str | None | Unset = UNSET,
    ) -> Session:
        """Change the name and/or description and bump updated_at."""
        row = self._owned_session(user_id, session_id)
        data = row.model_dump()
        if name is not UNSET:
            data["name"] = name
        if description is not UNSET:
            data["description"] = description
        data["updated_at"] = self._now()
        new = Session.model_validate(data)  # re-validates name/description
        self._s.sessions[session_id] = new
        return new

    async def touch(self, *, user_id: UUID, session_id: UUID) -> Session:
        """Bump a session's updated_at to now."""
        row = self._owned_session(user_id, session_id)
        new = Session.model_validate({**row.model_dump(), "updated_at": self._now()})
        self._s.sessions[session_id] = new
        return new

    async def delete(self, *, user_id: UUID, session_id: UUID) -> list[str]:
        """Delete a session with its documents, analyses, comparisons and syntheses; return the
        text paths to remove.
        """
        self._owned_session(user_id, session_id)
        docs = sorted(
            (d for d in self._s.documents.values() if d.session_id == session_id),
            key=lambda d: (d.uploaded_at, str(d.id)),
        )
        for a in [a for a in self._s.analyses.values() if a.session_id == session_id]:
            _delete_analysis(self._s, a.analysis_id)
        # mirrors the session_id CASCADE on comparisons and syntheses
        for cid in [c.comparison_id for c in self._s.comparisons.values() if c.session_id == session_id]:
            del self._s.comparisons[cid]
        for yid in [y.synthesis_id for y in self._s.syntheses.values() if y.session_id == session_id]:
            del self._s.syntheses[yid]
        for d in docs:
            del self._s.documents[d.id]
        del self._s.sessions[session_id]
        return [d.text_path for d in docs]


class InMemoryDocumentRepository(_Repo, DocumentRepository):
    """In-memory DocumentRepository."""

    async def add(self, *, user_id: UUID, document: Document) -> Document:
        """Insert a document built by the service."""
        if document.user_id != user_id:
            raise ValueError("document.user_id does not match user_id")
        self._owned_session(user_id, document.session_id)
        if document.id in self._s.documents:
            raise ConflictError(f"document id {document.id} already exists")
        self._s.documents[document.id] = document
        return document

    async def get(self, *, user_id: UUID, document_id: UUID) -> Document:
        """Return one of the user's documents."""
        return self._owned_document(user_id, document_id)

    async def list_for_session(self, *, user_id: UUID, session_id: UUID) -> list[Document]:
        """List a session's documents, oldest upload first."""
        self._owned_session(user_id, session_id)
        rows = [d for d in self._s.documents.values() if d.session_id == session_id]
        return sorted(rows, key=lambda d: (d.uploaded_at, str(d.id)))

    async def count_by_session(
        self, *, user_id: UUID, session_ids: Collection[UUID]
    ) -> dict[UUID, int]:
        """Count documents per session; sessions with none, or not the user's, are left out."""
        wanted = set(session_ids)
        counts: dict[UUID, int] = {}
        for d in self._s.documents.values():
            if d.user_id == user_id and d.session_id in wanted:
                counts[d.session_id] = counts.get(d.session_id, 0) + 1
        return counts

    async def delete(self, *, user_id: UUID, document_id: UUID) -> Document:
        """Delete a document, its analyses and the comparisons and syntheses built on them;
        return the deleted row.
        """
        row = self._owned_document(user_id, document_id)
        for a in [a for a in self._s.analyses.values() if a.document_id == document_id]:
            _delete_analysis(self._s, a.analysis_id)
        del self._s.documents[document_id]
        return row


class InMemoryAnalysisRepository(_Repo, AnalysisRepository):
    """In-memory AnalysisRepository."""

    async def add(self, *, user_id: UUID, result: AnalysisResult) -> AnalysisResult:
        """Insert a result built by the service."""
        if result.user_id != user_id:
            raise ValueError("result.user_id does not match user_id")
        doc = self._owned_document(user_id, result.document_id)
        if doc.session_id != result.session_id:
            raise ValueError("result.session_id is not the document's session")
        if result.analysis_id in self._s.analyses:
            raise ConflictError(f"analysis id {result.analysis_id} already exists")
        self._s.analyses[result.analysis_id] = result
        return result

    async def replace(self, *, user_id: UUID, result: AnalysisResult) -> AnalysisResult:
        """Overwrite a stored result in place; identity fields may not change."""
        stored = self._owned_analysis(user_id, result.analysis_id)
        check_same_identity(stored, result, ANALYSIS_IDENTITY)
        self._s.analyses[result.analysis_id] = result
        return result

    async def get(self, *, user_id: UUID, analysis_id: UUID) -> AnalysisResult:
        """Return one of the user's results."""
        return self._owned_analysis(user_id, analysis_id)

    async def list_for_document(self, *, user_id: UUID, document_id: UUID) -> list[AnalysisResult]:
        """List a document's results, newest first."""
        self._owned_document(user_id, document_id)
        return _newest_first(a for a in self._s.analyses.values() if a.document_id == document_id)

    async def list_for_session(self, *, user_id: UUID, session_id: UUID) -> list[AnalysisResult]:
        """List a session's results, newest first."""
        self._owned_session(user_id, session_id)
        return _newest_first(a for a in self._s.analyses.values() if a.session_id == session_id)

    async def delete(self, *, user_id: UUID, analysis_id: UUID) -> None:
        """Delete one result and the comparisons and syntheses built on it."""
        self._owned_analysis(user_id, analysis_id)
        _delete_analysis(self._s, analysis_id)


class InMemoryComparisonRepository(_Repo, ComparisonRepository):
    """In-memory ComparisonRepository."""

    def _owned(self, user_id: UUID, comparison_id: UUID) -> ComparisonResult:
        """Return the user's comparison; missing and not-owned both raise NotFoundError."""
        row = self._s.comparisons.get(comparison_id)
        if row is None or row.user_id != user_id:
            raise NotFoundError(f"comparison {comparison_id} not found")
        return row

    async def add(self, *, user_id: UUID, result: ComparisonResult) -> ComparisonResult:
        """Insert a result built by the service."""
        if result.user_id != user_id:
            raise ValueError("result.user_id does not match user_id")
        self._owned_inputs(user_id, result.session_id, result.analysis_ids)
        if result.comparison_id in self._s.comparisons:
            raise ConflictError(f"comparison id {result.comparison_id} already exists")
        self._s.comparisons[result.comparison_id] = result
        return result

    async def replace(self, *, user_id: UUID, result: ComparisonResult) -> ComparisonResult:
        """Overwrite a stored result in place; identity fields may not change."""
        stored = self._owned(user_id, result.comparison_id)
        check_same_identity(stored, result, COMPARISON_IDENTITY)
        self._s.comparisons[result.comparison_id] = result
        return result

    async def get(self, *, user_id: UUID, comparison_id: UUID) -> ComparisonResult:
        """Return one of the user's comparisons."""
        return self._owned(user_id, comparison_id)

    async def list_for_session(self, *, user_id: UUID, session_id: UUID) -> list[ComparisonResult]:
        """List a session's comparisons, newest first."""
        self._owned_session(user_id, session_id)
        rows = sorted(
            (c for c in self._s.comparisons.values() if c.session_id == session_id),
            key=lambda c: str(c.comparison_id),
        )
        rows.sort(key=lambda c: c.created_at, reverse=True)
        return rows

    async def delete(self, *, user_id: UUID, comparison_id: UUID) -> None:
        """Delete one comparison; its input analyses are kept."""
        self._owned(user_id, comparison_id)
        del self._s.comparisons[comparison_id]


class InMemorySynthesisRepository(_Repo, SynthesisRepository):
    """In-memory SynthesisRepository."""

    def _owned(self, user_id: UUID, synthesis_id: UUID) -> SynthesisResult:
        """Return the user's synthesis; missing and not-owned both raise NotFoundError."""
        row = self._s.syntheses.get(synthesis_id)
        if row is None or row.user_id != user_id:
            raise NotFoundError(f"synthesis {synthesis_id} not found")
        return row

    async def add(self, *, user_id: UUID, result: SynthesisResult) -> SynthesisResult:
        """Insert a result built by the service, with its inputs in label order."""
        if result.user_id != user_id:
            raise ValueError("result.user_id does not match user_id")
        self._owned_inputs(user_id, result.session_id, result.analysis_ids)
        if result.synthesis_id in self._s.syntheses:
            raise ConflictError(f"synthesis id {result.synthesis_id} already exists")
        self._s.syntheses[result.synthesis_id] = result
        return result

    async def replace(self, *, user_id: UUID, result: SynthesisResult) -> SynthesisResult:
        """Overwrite a stored result in place; identity fields and inputs may not change."""
        stored = self._owned(user_id, result.synthesis_id)
        check_same_identity(stored, result, SYNTHESIS_IDENTITY)
        self._s.syntheses[result.synthesis_id] = result
        return result

    async def get(self, *, user_id: UUID, synthesis_id: UUID) -> SynthesisResult:
        """Return one of the user's syntheses."""
        return self._owned(user_id, synthesis_id)

    async def list_for_session(self, *, user_id: UUID, session_id: UUID) -> list[SynthesisResult]:
        """List a session's syntheses, newest first."""
        self._owned_session(user_id, session_id)
        rows = sorted(
            (y for y in self._s.syntheses.values() if y.session_id == session_id),
            key=lambda y: str(y.synthesis_id),
        )
        rows.sort(key=lambda y: y.created_at, reverse=True)
        return rows

    async def delete(self, *, user_id: UUID, synthesis_id: UUID) -> None:
        """Delete one synthesis; its input analyses are kept."""
        self._owned(user_id, synthesis_id)
        del self._s.syntheses[synthesis_id]


class InMemoryCredentialRepository(_Repo, CredentialRepository):
    """In-memory CredentialRepository."""

    async def upsert(
        self, *, user_id: UUID, provider: CloudProviderName, ciphertext: bytes, key_hint: str
    ) -> UserApiKey:
        """Insert or replace the ciphertext and key hint for a provider."""
        self._require_user(user_id)
        now = self._now()
        old = self._s.credentials.get((user_id, provider))
        row = UserApiKey(
            user_id=user_id, provider=provider, ciphertext=ciphertext, key_hint=key_hint,
            created_at=old.created_at if old else now, updated_at=now,
        )
        self._s.credentials[(user_id, row.provider)] = row
        return row

    async def get(self, *, user_id: UUID, provider: CloudProviderName) -> UserApiKey | None:
        """Return the stored key for a provider, or None."""
        return self._s.credentials.get((user_id, provider))

    async def list(self, *, user_id: UUID) -> list[UserApiKey]:
        """List the user's stored keys, ordered by provider."""
        rows = [k for (uid, _), k in self._s.credentials.items() if uid == user_id]
        return sorted(rows, key=lambda k: k.provider)

    async def delete(self, *, user_id: UUID, provider: CloudProviderName) -> None:
        """Delete the stored key for a provider."""
        if self._s.credentials.pop((user_id, provider), None) is None:
            raise NotFoundError(f"no {provider} key for user {user_id}")


def _newest_first(rows) -> list[AnalysisResult]:
    out = sorted(rows, key=lambda a: str(a.analysis_id))
    out.sort(key=lambda a: a.created_at, reverse=True)
    return out


def _delete_analysis(state: _State, analysis_id: UUID) -> None:
    """Delete one result with the syntheses and comparisons that use it.

    Mirrors Postgres: syntheses by the repository rule (ADR-010 §4.8), comparisons by the
    analysis_a_id / analysis_b_id CASCADE.
    """
    for yid in [y.synthesis_id for y in state.syntheses.values() if analysis_id in y.analysis_ids]:
        del state.syntheses[yid]
    for cid in [c.comparison_id for c in state.comparisons.values() if analysis_id in c.analysis_ids]:
        del state.comparisons[cid]
    del state.analyses[analysis_id]


class InMemoryUnitOfWork(UnitOfWork):
    """In-memory unit of work working on a private copy of the store."""

    def __init__(self, store: InMemoryStore) -> None:
        """Create a unit of work and its repositories on a store."""
        self._store = store
        self._state: _State | None = None
        self.users = InMemoryUserRepository(self)
        self.sessions = InMemorySessionRepository(self)
        self.documents = InMemoryDocumentRepository(self)
        self.analyses = InMemoryAnalysisRepository(self)
        self.comparisons = InMemoryComparisonRepository(self)
        self.syntheses = InMemorySynthesisRepository(self)
        self.credentials = InMemoryCredentialRepository(self)

    def _active_state(self) -> _State:
        if self._state is None:
            raise RuntimeError("repositories are only usable inside 'async with uow:'")
        return self._state

    async def __aenter__(self) -> InMemoryUnitOfWork:
        if self._state is not None:
            raise RuntimeError("unit of work is already open")
        self._state = self._store._snapshot()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        self._state = None  # uncommitted writes are dropped

    async def commit(self) -> None:
        """Publish the working copy to the store."""
        self._store._publish(self._active_state())
        self._state = self._store._snapshot()

    async def rollback(self) -> None:
        """Drop the working copy and start a fresh one."""
        self._active_state()
        self._state = self._store._snapshot()
