"""Documents in a session: upload (streamed, size-limited), list, read and delete."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request, Response

from aity_web.api.deps import CurrentUser, DocumentServiceDep, SessionServiceDep, SettingsDep
from aity_web.api.uploads import UPLOAD_FIELD, read_upload
from aity_web.models.api import DocumentOut, ErrorOut

router = APIRouter(
    tags=["documents"],
    responses={401: {"model": ErrorOut}, 404: {"model": ErrorOut}, 422: {"model": ErrorOut}},
)

#: The request body for the docs; the route reads the body itself, so FastAPI cannot infer it.
_MULTIPART_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": [UPLOAD_FIELD],
                    "properties": {UPLOAD_FIELD: {"type": "string", "format": "binary"}},
                }
            }
        },
    }
}


@router.post(
    "/sessions/{session_id}/documents", status_code=201, response_model=DocumentOut,
    openapi_extra=_MULTIPART_BODY,
    responses={400: {"model": ErrorOut}, 413: {"model": ErrorOut}, 415: {"model": ErrorOut}},
)
async def upload_document(
    session_id: UUID,
    request: Request,
    user: CurrentUser,
    sessions: SessionServiceDep,
    documents: DocumentServiceDep,
    settings: SettingsDep,
) -> DocumentOut:
    """Upload a PDF, DOCX or TXT file; only its text is kept."""
    await sessions.get(user_id=user.id, session_id=session_id)  # 404 before reading the body
    filename, data = await read_upload(request, max_bytes=settings.max_upload_bytes)
    document = await documents.upload(
        user_id=user.id, session_id=session_id, filename=filename, data=data
    )
    return DocumentOut.from_domain(document)


@router.get("/sessions/{session_id}/documents", response_model=list[DocumentOut])
async def list_documents(
    session_id: UUID, user: CurrentUser, documents: DocumentServiceDep
) -> list[DocumentOut]:
    """List a session's documents, oldest upload first."""
    rows = await documents.list(user_id=user.id, session_id=session_id)
    return [DocumentOut.from_domain(d) for d in rows]


@router.get("/documents/{document_id}", response_model=DocumentOut)
async def get_document(
    document_id: UUID, user: CurrentUser, documents: DocumentServiceDep
) -> DocumentOut:
    """Return one document."""
    return DocumentOut.from_domain(await documents.get(user_id=user.id, document_id=document_id))


@router.delete(
    "/documents/{document_id}", status_code=204, response_class=Response,
    responses={409: {"model": ErrorOut}},
)
async def delete_document(
    document_id: UUID, user: CurrentUser, documents: DocumentServiceDep
) -> Response:
    """Delete a document, its results and its text file; 409 while a job uses it."""
    await documents.delete(user_id=user.id, document_id=document_id)
    return Response(status_code=204)
