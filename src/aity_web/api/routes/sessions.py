"""The user's sessions: create, list, read, rename or describe, and delete."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Query, Response

from aity_web.api.deps import CurrentUser, SessionServiceDep
from aity_web.models import Session
from aity_web.models.api import ErrorOut, SessionCreate, SessionOut, SessionUpdate
from aity_web.repositories.base import DEFAULT_PAGE_SIZE
from aity_web.services.session_service import SessionService

MAX_PAGE_SIZE = 100

router = APIRouter(
    prefix="/sessions", tags=["sessions"],
    responses={401: {"model": ErrorOut}, 422: {"model": ErrorOut}},
)


@router.post("", status_code=201, response_model=SessionOut)
async def create_session(
    body: SessionCreate, user: CurrentUser, sessions: SessionServiceDep
) -> SessionOut:
    """Create an empty session."""
    session = await sessions.create(user_id=user.id, name=body.name, description=body.description)
    return SessionOut.from_domain(session, document_count=0)


@router.get("", response_model=list[SessionOut])
async def list_sessions(
    user: CurrentUser,
    sessions: SessionServiceDep,
    limit: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(0, ge=0),
) -> list[SessionOut]:
    """List the user's sessions, most recently changed first, with their document counts."""
    rows = await sessions.list(user_id=user.id, limit=limit, offset=offset)
    counts = await sessions.document_counts(user_id=user.id, session_ids=[s.id for s in rows])
    return [SessionOut.from_domain(s, document_count=counts.get(s.id, 0)) for s in rows]


@router.get("/{session_id}", response_model=SessionOut, responses={404: {"model": ErrorOut}})
async def get_session(
    session_id: UUID, user: CurrentUser, sessions: SessionServiceDep
) -> SessionOut:
    """Return one session; another user's session is 404 like a missing one."""
    session = await sessions.get(user_id=user.id, session_id=session_id)
    return await _out(sessions, user.id, session)


@router.patch("/{session_id}", response_model=SessionOut, responses={404: {"model": ErrorOut}})
async def update_session(
    session_id: UUID, body: SessionUpdate, user: CurrentUser, sessions: SessionServiceDep
) -> SessionOut:
    """Rename or describe a session; omitted fields stay, a null or blank description clears it."""
    session = await sessions.update(user_id=user.id, session_id=session_id, **body.changes())
    return await _out(sessions, user.id, session)


@router.delete(
    "/{session_id}", status_code=204, response_class=Response,
    responses={404: {"model": ErrorOut}, 409: {"model": ErrorOut}},
)
async def delete_session(
    session_id: UUID, user: CurrentUser, sessions: SessionServiceDep
) -> Response:
    """Delete a session with its documents, text files and results; 409 while a job uses it."""
    await sessions.delete(user_id=user.id, session_id=session_id)
    return Response(status_code=204)


async def _out(sessions: SessionService, user_id: UUID, session: Session) -> SessionOut:
    """The response for one session, with its document count."""
    counts = await sessions.document_counts(user_id=user_id, session_ids=[session.id])
    return SessionOut.from_domain(session, document_count=counts.get(session.id, 0))
