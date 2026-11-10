"""Memory-only report validation and deterministic math; no generation or transport."""

from .base import REPORT_MAX_BYTES, ReportValidationError
from .context import AnswerSegment, AskedItem, ReportContext, SourceFact
from .models import Feedback, ItemResult, ScoreSheet, Synthesis
from .scoring import weighted_average
from .validation import ReportOutcome, ReportValidator

__all__ = [
    "REPORT_MAX_BYTES",
    "AnswerSegment",
    "AskedItem",
    "Feedback",
    "ItemResult",
    "ReportContext",
    "ReportOutcome",
    "ReportValidationError",
    "ReportValidator",
    "ScoreSheet",
    "SourceFact",
    "Synthesis",
    "weighted_average",
]
