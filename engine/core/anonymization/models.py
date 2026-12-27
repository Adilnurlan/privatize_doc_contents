"""Anonymization options and results.

The result holds the anonymized text and a report. It never holds original values or a
mapping back to them: in Phase 1 anonymization is irreversible. (Encrypted, local-only
mapping storage is Phase 5.)
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from engine.core.detection.models import ProcessingWarning

__all__ = [
    "AnonymizationMode",
    "AnonymizationReport",
    "AnonymizationResult",
    "PendingPolicy",
    "PendingReviewError",
    "VerificationReport",
]


class AnonymizationMode(StrEnum):
    # "John Smith" -> "[PERSON_001]", the same value always gets the same placeholder.
    PLACEHOLDER = "placeholder"
    # "John Smith" -> "█████": fixed width, so the length of the original is not revealed.
    BLACKOUT = "blackout"


class PendingPolicy(StrEnum):
    """What to do with detections nobody reviewed."""

    REDACT = "redact"  # fail-closed default: treat them as approved
    FAIL = "fail"  # refuse to anonymize until every detection is reviewed


class PendingReviewError(RuntimeError):
    def __init__(self, count: int) -> None:
        super().__init__(f"{count} detection(s) are still pending review")
        self.count = count


class VerificationReport(BaseModel):
    """Result of re-checking the output. Counts only: no values."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    passed: bool
    # The output could be read back with the format's parser. If not, nothing was checked.
    readable: bool = True
    # Replaced values that still occur in the output (should be 0).
    residual_by_type: dict[str, int] = Field(default_factory=dict)
    # Values the reviewer rejected that occur in the output: kept on purpose.
    kept_by_reviewer: int = 0
    # Identifiers found in the output by a fresh deterministic scan that no reviewer saw.
    unreviewed_by_type: dict[str, int] = Field(default_factory=dict)
    # Pages where something was left under an area painted over by hand (should be none).
    areas_failed: tuple[int, ...] = ()


class AnonymizationReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: AnonymizationMode
    pending_policy: PendingPolicy
    replaced_by_type: dict[str, int] = Field(default_factory=dict)
    approved: int = 0
    pending_redacted: int = 0
    # Organizations only a model found, pending: kept (see the anonymizer).
    suggestions_kept: int = 0
    rejected: int = 0
    areas: int = 0  # painted over by hand
    warnings: list[ProcessingWarning] = Field(default_factory=list)
    verification: VerificationReport


class AnonymizationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(repr=False)
    report: AnonymizationReport
