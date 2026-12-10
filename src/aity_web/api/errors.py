"""The single error shape {"error": {"code", "message"}} and the exception handlers."""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from http import HTTPStatus
from typing import Any
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from aity_web.llm.catalog import ModelNotActiveError, UnknownModelError, UnknownProviderError
from aity_web.llm.errors import ProviderError
from aity_web.models.api import ErrorDetail, ErrorOut
from aity_web.repositories.base import NotFoundError
from aity_web.services.analysis_service import MissingApiKeyError
from aity_web.services.apikey_service import (
    ApiKeyError,
    StoredKeyUnreadableError,
    UnsupportedKeyProviderError,
)
from aity_web.services.auth_service import (
    InvalidCredentialsError,
    InvalidInviteCodeError,
    InvalidUsernameError,
    RegistrationError,
    UsernameTakenError,
)
from aity_web.services.comparison_service import InputNotOkError
from aity_web.services.synthesis_service import DuplicateDocumentInputError
from aity_web.services.jobs import (
    ApiKeyInUseError,
    DuplicateJobError,
    HasQueuedJobsError,
    HasRunningJobError,
    JobError,
    JobFinishedError,
    JobLostError,
    JobNotFoundError,
    JobRunningError,
    NotRetryableError,
    ShuttingDownError,
    TooManyJobsError,
)
from aity_web.services.text_extraction import (
    DocumentRejectedError,
    EmptyDocumentError,
    EncryptedPdfError,
    NoTextLayerError,
    NotUtf8Error,
    UnreadableDocumentError,
    UnsupportedFileTypeError,
)

log = logging.getLogger(__name__)

#: HTTP status per ProviderError.kind (ADR-005 §6.5).
PROVIDER_ERROR_STATUS: Mapping[str, int] = {
    "auth": 400,
    "rate_limit": 429,
    "unavailable": 503,
    "bad_request": 502,
}

#: Error code for status codes raised as plain HTTPException (routing, 405 ...).
_HTTP_CODES: Mapping[int, str] = {
    400: "bad_request",
    401: "not_authenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    406: "not_acceptable",
    413: "payload_too_large",
    415: "unsupported_media_type",
}
_VALIDATION_ERRORS_SHOWN = 5

#: Error code per upload rejection; the message is the exception's own user-safe text.
DOCUMENT_REJECTED_CODES: Mapping[type[DocumentRejectedError], str] = {
    UnsupportedFileTypeError: "unsupported_file_type",
    UnreadableDocumentError: "unreadable_document",
    EncryptedPdfError: "encrypted_pdf",
    NoTextLayerError: "no_text_layer",
    NotUtf8Error: "not_utf8",
    EmptyDocumentError: "empty_document",
}


#: Status and error code per job error (ADR-006 §7.3); the message is the error's own.
JOB_ERROR_ANSWERS: Mapping[type[JobError], tuple[int, str]] = {
    JobNotFoundError: (404, "job_not_found"),
    JobLostError: (410, "job_lost"),
    DuplicateJobError: (409, "duplicate_job"),
    JobRunningError: (409, "job_running"),
    JobFinishedError: (409, "job_finished"),
    HasQueuedJobsError: (409, "has_queued_jobs"),
    HasRunningJobError: (409, "has_running_job"),
    ApiKeyInUseError: (409, "api_key_in_use"),
    NotRetryableError: (409, "not_retryable"),
    TooManyJobsError: (429, "too_many_jobs"),
    ShuttingDownError: (503, "shutting_down"),
}


class ApiError(Exception):
    """Raised by routes and dependencies to answer with a given status, code and message."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        """Create the error; message is shown to the user and must be safe."""
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = dict(headers or {})


def error_response(
    status_code: int,
    code: str,
    message: str,
    *,
    headers: Mapping[str, str] | None = None,
    job_ids: list[UUID] | None = None,
) -> JSONResponse:
    """Build a JSON response in the single error shape (job_ids only when given)."""
    body = ErrorOut(error=ErrorDetail(code=code, message=message, job_ids=job_ids))
    return JSONResponse(
        body.model_dump(mode="json", exclude_none=True),
        status_code=status_code, headers=dict(headers or {}),
    )


# --- handlers ---


async def _api_error(request: Request, exc: ApiError) -> JSONResponse:
    """ApiError carries its own status and code."""
    return error_response(exc.status_code, exc.code, exc.message, headers=exc.headers)


async def _http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Plain HTTP errors (unknown route, wrong method) in the single shape."""
    status = exc.status_code
    phrase = HTTPStatus(status).phrase if status in HTTPStatus._value2member_map_ else "Error"
    message = exc.detail if isinstance(exc.detail, str) and exc.detail else phrase
    return error_response(
        status, _HTTP_CODES.get(status, "http_error"), message, headers=exc.headers
    )


async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Request validation: field locations and messages only, never the input values."""
    errors = exc.errors()
    parts = [_describe(err) for err in errors[:_VALIDATION_ERRORS_SHOWN]]
    if len(errors) > _VALIDATION_ERRORS_SHOWN:
        parts.append(f"and {len(errors) - _VALIDATION_ERRORS_SHOWN} more")
    message = "; ".join(parts) or "The request is not valid."
    return error_response(422, "validation_error", message)


async def _not_found(request: Request, exc: NotFoundError) -> JSONResponse:
    """Missing and not-owned rows look the same."""
    return error_response(404, "not_found", "The requested item was not found.")


async def _stored_key_unreadable(request: Request, exc: StoredKeyUnreadableError) -> JSONResponse:
    """The saved key cannot be decrypted; the user enters it again."""
    return error_response(
        409, "stored_key_unreadable", "The saved API key can no longer be read. Enter it again."
    )


async def _api_key_error(request: Request, exc: ApiKeyError) -> JSONResponse:
    """Bad key input or a provider that takes no key; messages never contain a key."""
    code = "unsupported_provider" if isinstance(exc, UnsupportedKeyProviderError) else "invalid_api_key"
    return error_response(422, code, str(exc))


async def _provider_error(request: Request, exc: ProviderError) -> JSONResponse:
    """A provider call failed: status by kind, sanitised user_message, Retry-After if known."""
    headers: dict[str, str] = {}
    if exc.retryable and exc.retry_after_s is not None and exc.retry_after_s > 0:
        headers["Retry-After"] = str(math.ceil(exc.retry_after_s))
    return error_response(
        PROVIDER_ERROR_STATUS[exc.kind], f"provider_{exc.kind}", exc.user_message, headers=headers
    )


async def _invalid_credentials(request: Request, exc: InvalidCredentialsError) -> JSONResponse:
    """Wrong username or password: one answer for both, so usernames do not leak."""
    return error_response(401, "invalid_credentials", "Invalid username or password.")


async def _invalid_invite_code(request: Request, exc: InvalidInviteCodeError) -> JSONResponse:
    """Sign-up without the right invite code (ADR-005 §3.3); the message never repeats it."""
    return error_response(403, "invalid_invite_code", "The invite code is missing or wrong.")


async def _username_taken(request: Request, exc: UsernameTakenError) -> JSONResponse:
    """Signup with a taken username; the message does not repeat the name."""
    return error_response(409, "username_taken", "This username is already taken.")


async def _registration_error(request: Request, exc: RegistrationError) -> JSONResponse:
    """Signup input breaks the username or password rules; the message states the rule."""
    code = "invalid_username" if isinstance(exc, InvalidUsernameError) else "invalid_password"
    return error_response(422, code, str(exc))


async def _document_rejected(request: Request, exc: DocumentRejectedError) -> JSONResponse:
    """The upload cannot become a document; the message says why and holds no file content."""
    code = next(
        (c for cls, c in DOCUMENT_REJECTED_CODES.items() if isinstance(exc, cls)), "document_rejected"
    )
    return error_response(422, code, str(exc))


async def _job_error(request: Request, exc: JobError) -> JSONResponse:
    """Job errors: status and code from JOB_ERROR_ANSWERS; 409 has_queued_jobs lists the jobs."""
    status, code = next(
        (answer for cls, answer in JOB_ERROR_ANSWERS.items() if isinstance(exc, cls)),
        (409, "job_error"),
    )
    job_ids = list(exc.job_ids) if isinstance(exc, HasQueuedJobsError) else None
    return error_response(status, code, exc.message, job_ids=job_ids)


async def _unknown_model(request: Request, exc: LookupError) -> JSONResponse:
    """Provider or model not in the catalogue."""
    return error_response(422, "unknown_model", "This provider does not offer the selected model.")


async def _model_not_active(request: Request, exc: ModelNotActiveError) -> JSONResponse:
    """A Built-in model other than the pinned one; the message names the active model."""
    return error_response(422, "model_not_active", str(exc))


async def _missing_api_key(request: Request, exc: MissingApiKeyError) -> JSONResponse:
    """A cloud provider was chosen with no key saved."""
    return error_response(
        422, "missing_api_key", "No API key is saved for this provider. Add one first."
    )


async def _input_not_ok(request: Request, exc: InputNotOkError) -> JSONResponse:
    """A comparison or synthesis input is partial or failed; the message names it by label."""
    return error_response(422, "input_not_ok", str(exc))


async def _duplicate_document_input(
    request: Request, exc: DuplicateDocumentInputError
) -> JSONResponse:
    """Two synthesis inputs are analyses of one document; the message names them by label."""
    return error_response(422, "duplicate_document_input", str(exc))


async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
    """Anything else: 500 with a fixed message; only the exception type is logged here."""
    log.error("unhandled %s on %s %s", type(exc).__name__, request.method, request.url.path)
    return error_response(500, "internal_error", "Internal server error.")


def install_exception_handlers(app: FastAPI) -> None:
    """Register every handler; Starlette picks the most specific class in the MRO."""
    handlers: list[tuple[type[Exception], Any]] = [
        (ApiError, _api_error),
        (StarletteHTTPException, _http_exception),
        (RequestValidationError, _validation_error),
        (NotFoundError, _not_found),
        (StoredKeyUnreadableError, _stored_key_unreadable),
        (ApiKeyError, _api_key_error),
        (ProviderError, _provider_error),
        (InvalidCredentialsError, _invalid_credentials),
        (InvalidInviteCodeError, _invalid_invite_code),
        (UsernameTakenError, _username_taken),
        (RegistrationError, _registration_error),
        (DocumentRejectedError, _document_rejected),
        (JobError, _job_error),
        (UnknownProviderError, _unknown_model),
        (UnknownModelError, _unknown_model),
        (ModelNotActiveError, _model_not_active),
        (MissingApiKeyError, _missing_api_key),
        (InputNotOkError, _input_not_ok),
        (DuplicateDocumentInputError, _duplicate_document_input),
        (Exception, _unhandled),
    ]
    for exc_class, handler in handlers:
        app.add_exception_handler(exc_class, handler)


def _describe(err: Mapping[str, Any]) -> str:
    """One validation error as 'loc: msg' (the 'input' value is left out on purpose)."""
    loc = ".".join(str(part) for part in err.get("loc", ()))
    msg = str(err.get("msg", "invalid value"))
    return f"{loc}: {msg}" if loc else msg


__all__ = [
    "DOCUMENT_REJECTED_CODES",
    "JOB_ERROR_ANSWERS",
    "PROVIDER_ERROR_STATUS",
    "ApiError",
    "error_response",
    "install_exception_handlers",
]
