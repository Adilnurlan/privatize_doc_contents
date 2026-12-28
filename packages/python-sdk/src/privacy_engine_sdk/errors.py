"""Errors of the SDK. The engine's codes are stable; its messages hold no path and no
value, and neither do the SDK's own."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from privacy_engine_sdk.models import Job

__all__ = [
    "AnalysisTooLong",
    "BadRequest",
    "Conflict",
    "DocumentTooComplex",
    "EngineError",
    "EngineUnavailable",
    "ExportRefused",
    "HandshakeFailed",
    "JobFailed",
    "JobTimeout",
    "ModelMissing",
    "NotFound",
    "PathNotAllowed",
    "PendingReview",
    "TokenError",
    "Unauthorized",
    "UnreadableDocument",
    "VerificationFailed",
]


class EngineError(Exception):
    """An error of the engine or of talking to it. ``code`` is the engine's stable code
    (or the SDK's own, for errors before an answer); ``status`` the HTTP status, if any."""

    def __init__(self, code: str, message: str, status: int | None = None) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.status = status


class EngineUnavailable(EngineError):
    """Nothing answers on the port: the engine is not running (start the desktop
    application, or ``privacy-engine serve``)."""


class HandshakeFailed(EngineError):
    """What listens on the port could not prove it holds the token: it may be another
    program. The token was not sent."""


class TokenError(EngineError):
    """The token file is missing, unsafe (others can read it, another user owns it) or
    damaged."""


class Unauthorized(EngineError):
    """The engine refused the token."""


class BadRequest(EngineError):
    """The request was refused as invalid (status 400 or 422)."""


class PathNotAllowed(EngineError):
    """The engine may not read or write that path (status 403): outside the allowed
    folders, hidden, or not readable or writable."""


class NotFound(EngineError):
    """No such file, document, detection, job, mapping or report (status 404)."""


class Conflict(EngineError):
    """The request conflicts with the state (status 409): the output exists, the
    document is busy or not analyzed yet."""


class JobFailed(EngineError):
    """A job of the engine failed. ``job`` is its last state."""

    def __init__(self, job: Job) -> None:
        error = job.error
        super().__init__(
            error.code if error else "job_failed",
            error.message if error else "The job failed.",
        )
        self.job = job


class DocumentTooComplex(JobFailed):
    """The document needed more time or memory to read than allowed: it may be built to
    exhaust the computer (ADR 0023)."""


class AnalysisTooLong(JobFailed):
    """Detection took longer than allowed."""


class ExportRefused(JobFailed):
    """The export was refused before verification, e.g. content that cannot be inspected
    (embedded objects, macros) without ``allow_unsupported``; the report says why."""


class PendingReview(JobFailed):
    """Detections are not reviewed yet and the ``fail`` policy was asked for."""


class UnreadableDocument(JobFailed):
    """The file cannot be read, its format is not supported, or it is protected with a
    password (``code`` is ``password_protected``)."""


class VerificationFailed(JobFailed):
    """The output failed verification and was not written."""


class ModelMissing(JobFailed):
    """A model the analysis needs is not installed."""


class JobTimeout(EngineError):
    """A job did not finish in time. It may still be running in the engine."""


_BY_STATUS: dict[int, type[EngineError]] = {
    400: BadRequest,
    401: Unauthorized,
    403: PathNotAllowed,
    404: NotFound,
    409: Conflict,
    422: BadRequest,
}

_JOB_ERRORS: dict[str, type[JobFailed]] = {
    "document_too_complex": DocumentTooComplex,
    "analysis_too_long": AnalysisTooLong,
    "export_refused": ExportRefused,
    "pending_review": PendingReview,
    "unreadable_document": UnreadableDocument,
    "unreadable_file": UnreadableDocument,
    "password_protected": UnreadableDocument,
    "verification_failed": VerificationFailed,
    "model_missing": ModelMissing,
}


def error_for(status: int, code: str, message: str) -> EngineError:
    """The exception for an error answer of the API."""
    return _BY_STATUS.get(status, EngineError)(code, message, status)


def job_error(job: Job) -> JobFailed:
    """The exception for a failed job."""
    code = job.error.code if job.error else ""
    return _JOB_ERRORS.get(code, JobFailed)(job)
