"""Read the one uploaded file of a multipart request as a stream, stopping at the size limit."""

from __future__ import annotations

from collections.abc import AsyncIterator

from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import Request

from aity_web.api.errors import ApiError
from aity_web.api.settings import MIB

UPLOAD_FIELD = "file"
"""Name of the multipart field that carries the file."""

MULTIPART_OVERHEAD = 64 * 1024
"""Room for the multipart boundaries and part headers on top of the file size limit."""


class UploadTooLargeError(ApiError):
    """413: the upload is larger than the configured limit."""

    def __init__(self, max_bytes: int) -> None:
        """Record the limit; the message states it in whole megabytes."""
        self.max_bytes = max_bytes
        super().__init__(
            413, "upload_too_large",
            f"The file is larger than the {max(1, max_bytes // MIB)} MB upload limit.",
        )


class BadUploadError(ApiError):
    """400: the body is not a multipart form with exactly one file in the 'file' field."""

    def __init__(self) -> None:
        """Fixed, user-safe message; the parser's own text is not passed on."""
        super().__init__(
            400, "bad_upload",
            f"Send exactly one file in the '{UPLOAD_FIELD}' field of a multipart/form-data body.",
        )


async def read_upload(request: Request, *, max_bytes: int) -> tuple[str, bytes]:
    """Return the file name and bytes of the upload; raise before the body passes the limit."""
    content_type = request.headers.get("content-type", "")
    if not content_type.lower().startswith("multipart/form-data"):
        raise ApiError(
            415, "unsupported_media_type",
            f"Send the file as multipart/form-data in the '{UPLOAD_FIELD}' field.",
        )
    body_limit = max_bytes + MULTIPART_OVERHEAD
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > body_limit:  # refuse before reading anything
        raise UploadTooLargeError(max_bytes)

    parser = MultiPartParser(
        request.headers, _capped(request.stream(), body_limit, max_bytes),
        max_files=1, max_fields=0,
    )
    try:
        form = await parser.parse()
    except MultiPartException:  # no boundary, a second file, an extra field, a broken body
        raise BadUploadError() from None
    try:
        upload = form.get(UPLOAD_FIELD)
        if not isinstance(upload, UploadFile):
            raise BadUploadError()
        data = await upload.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise UploadTooLargeError(max_bytes)
        return upload.filename or "", data
    finally:
        await form.close()


async def _capped(
    stream: AsyncIterator[bytes], body_limit: int, max_bytes: int
) -> AsyncIterator[bytes]:
    """Pass the body through, raising UploadTooLargeError once it grows past body_limit."""
    received = 0
    async for chunk in stream:
        received += len(chunk)
        if received > body_limit:  # also covers chunked bodies with no Content-Length
            raise UploadTooLargeError(max_bytes)
        yield chunk


__all__ = [
    "MULTIPART_OVERHEAD",
    "UPLOAD_FIELD",
    "BadUploadError",
    "UploadTooLargeError",
    "read_upload",
]
