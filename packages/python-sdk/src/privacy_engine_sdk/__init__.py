"""Python client of the privacy engine's local API.

    from privacy_engine_sdk import Client

    client = Client()                       # the engine on 127.0.0.1:8765
    result = client.process("~/report.docx", "~/report.anonymized.docx")
    print(result.verified, result.report.replaced_by_type)

Standard library only. Nothing leaves the computer: the client talks to 127.0.0.1 and
nowhere else, and the engine reads and writes the documents itself. Automatic
detection is never complete: look at the output before sharing it.
"""

from privacy_engine_sdk.client import DEFAULT_PORT, Client, Document
from privacy_engine_sdk.errors import (
    AnalysisTooLong,
    BadRequest,
    Conflict,
    DocumentTooComplex,
    EngineError,
    EngineUnavailable,
    ExportRefused,
    HandshakeFailed,
    JobFailed,
    JobTimeout,
    ModelMissing,
    NotFound,
    PathNotAllowed,
    PendingReview,
    TokenError,
    Unauthorized,
    UnreadableDocument,
    VerificationFailed,
)
from privacy_engine_sdk.models import (
    Block,
    BlockFormat,
    BlockOrigin,
    Decision,
    DocumentInfo,
    Entity,
    ErrorInfo,
    ExportResult,
    Formatting,
    Health,
    Job,
    Location,
    Mode,
    Models,
    PageArea,
    PageSize,
    Pending,
    Place,
    ProcessingWarning,
    Report,
    Restored,
    Review,
    SavedMapping,
    Scope,
    TextPicture,
    TextSpan,
)

__version__ = "0.1.0"

__all__ = [
    "DEFAULT_PORT",
    "AnalysisTooLong",
    "BadRequest",
    "Block",
    "BlockFormat",
    "BlockOrigin",
    "Client",
    "Conflict",
    "Decision",
    "Document",
    "DocumentInfo",
    "DocumentTooComplex",
    "EngineError",
    "EngineUnavailable",
    "Entity",
    "ErrorInfo",
    "ExportRefused",
    "ExportResult",
    "Formatting",
    "HandshakeFailed",
    "Health",
    "Job",
    "JobFailed",
    "JobTimeout",
    "Location",
    "Mode",
    "ModelMissing",
    "Models",
    "NotFound",
    "PageArea",
    "PageSize",
    "PathNotAllowed",
    "Pending",
    "PendingReview",
    "Place",
    "ProcessingWarning",
    "Report",
    "Restored",
    "Review",
    "SavedMapping",
    "Scope",
    "TextPicture",
    "TextSpan",
    "TokenError",
    "Unauthorized",
    "UnreadableDocument",
    "VerificationFailed",
]
