"""Conservative extractive support, preserving complete ordered source clauses.

This deliberately rejects unsupported paraphrases. It does not verify the truth
of applicant documents or infer semantic entailment from a bag of shared words.
"""

import re
import unicodedata
from dataclasses import dataclass

from .base import ReportValidationError, invalid

MAX_INDEX_BYTES = 2 * 1024 * 1024
MAX_INDEX_SOURCES = 2048
MAX_QUERY_CHARS = 4000


def _clauses(text: str) -> tuple[str, ...]:
    normalized = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    return tuple(
        content
        for clause in re.split(r"(?<=[.!?;])\s+|[\r\n]+", normalized)
        if (content := " ".join(clause.split()).rstrip(".!;").strip())
    )


@dataclass(frozen=True, slots=True, repr=False, init=False)
class ExtractiveIndex:
    """Request-owned source clauses; no global cache, persistence or raw export."""

    _supported: frozenset[str]

    def __init__(self, sources: tuple[str, ...]) -> None:
        failed = False
        clauses: frozenset[str] = frozenset()
        try:
            if (
                type(sources) is not tuple
                or len(sources) > MAX_INDEX_SOURCES
                or any(type(source) is not str for source in sources)
                or sum(len(source) for source in sources) > MAX_INDEX_BYTES
                or sum(len(source.encode("utf-8")) for source in sources) > MAX_INDEX_BYTES
            ):
                raise ValueError("invalid_size")
            clauses = frozenset(clause for source in sources for clause in _clauses(source))
        except Exception:
            failed = True
        if failed:
            del self, sources, clauses
            invalid()
        object.__setattr__(self, "_supported", clauses)

    def __repr__(self) -> str:
        return "ExtractiveIndex(<private>)"

    def __str__(self) -> str:
        return repr(self)

    def supports(self, text: str) -> bool:
        if type(text) is not str or not text.strip() or len(text) > MAX_QUERY_CHARS:
            return False
        requested = _clauses(text)
        return bool(requested) and all(clause in self._supported for clause in requested)


def extractive_supported(text: str, sources: tuple[str, ...]) -> bool:
    """Accept complete source clauses, never reordered or qualifier-free excerpts."""
    try:
        index = ExtractiveIndex(sources)
    except ReportValidationError:
        return False
    return index.supports(text)
