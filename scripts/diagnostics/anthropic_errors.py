"""Diagnostic-only, in-memory classification. Never return provider text or paths."""

import json
import re
import zlib
from collections.abc import Mapping
from typing import Literal

ERROR_BODY_LIMIT = 16 * 1024

RejectionCategory = Literal[
    "schema_too_complex",
    "unsupported_schema_feature",
    "invalid_schema",
    "citations_incompatible",
    "prefill_incompatible",
    "deprecated_output_format",
    "thinking_rejected",
    "effort_rejected",
    "cache_control_rejected",
    "api_version_rejected",
    "max_tokens_rejected",
    "output_config_rejected",
    "model_rejected",
    "error_details_missing",
    "error_message_unrecognized",
    "error_body_unreadable",
    "error_body_too_large",
    "error_body_incomplete",
    "error_encoding_unsupported",
]

_UNSUPPORTED = ("not supported", "unsupported", "not allowed", "not permitted")
_REJECTION = (
    *_UNSUPPORTED,
    "invalid",
    "incompatible",
    "not compatible",
    "cannot",
    "requires",
    "not available",
    "unexpected value",
    "must be",
    "must not",
)
_PARAMETERS: tuple[tuple[tuple[str, ...], RejectionCategory], ...] = (
    (("thinking",), "thinking_rejected"),
    (("effort",), "effort_rejected"),
    (("cache_control", "cache control", "ttl"), "cache_control_rejected"),
    (("anthropic-version", "api version"), "api_version_rejected"),
    (("max_tokens",), "max_tokens_rejected"),
    (("output_config",), "output_config_rejected"),
    (("model",), "model_rejected"),
)


def _mentions(text: str, terms: tuple[str, ...]) -> bool:
    return any(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text) for term in terms)


def classify_rejection(message: str) -> RejectionCategory:
    """Recognize allowlisted patterns, not arbitrary parameter names or excerpts."""
    if len(message) > ERROR_BODY_LIMIT:
        return "error_body_too_large"
    if not message.strip():
        return "error_details_missing"
    text = message.lower()
    if _mentions(text, ("schema",)) and "too complex" in text:
        return "schema_too_complex"
    if not _mentions(text, _REJECTION):
        return "error_message_unrecognized"
    if _mentions(text, ("citation", "citations")):
        return "citations_incompatible"
    if _mentions(text, ("prefill", "prefilling")):
        return "prefill_incompatible"
    if _mentions(text, ("output_format",)):
        return "deprecated_output_format"
    if _mentions(text, ("schema",)):
        if _mentions(text, _UNSUPPORTED):
            return "unsupported_schema_feature"
        if _mentions(text, ("invalid",)):
            return "invalid_schema"
    for words, category in _PARAMETERS:
        if _mentions(text, words):
            return category
    return "error_message_unrecognized"


def classify_error_body(body: object) -> RejectionCategory:
    """SDK 1.17.0 preserves the full envelope in APIStatusError.body."""
    if isinstance(body, str):
        return "error_body_unreadable" if body.strip() else "error_details_missing"
    if not isinstance(body, Mapping):
        return "error_details_missing"
    error = body.get("error")
    if not isinstance(error, Mapping) or not isinstance(error.get("message"), str):
        return "error_details_missing"
    return classify_rejection(error["message"])


def classify_error_bytes(body: bytearray, encoding: str = "identity") -> RejectionCategory:
    """Decode only a bounded error envelope; retain no body, message or exception."""
    if len(body) > ERROR_BODY_LIMIT:
        return "error_body_too_large"
    if not body.strip():
        return "error_details_missing"
    content: bytes | bytearray = body
    if encoding in ("gzip", "deflate"):
        # Do not use unbounded gzip.decompress/Response(content=...). An encoded
        # error can expand far beyond the observation cap. Match HTTPX's two
        # deflate variants without changing the bytes passed to the SDK.
        windows = (31,) if encoding == "gzip" else (zlib.MAX_WBITS, -zlib.MAX_WBITS)
        for window in windows:
            try:
                decoder = zlib.decompressobj(window)
                content = decoder.decompress(body, ERROR_BODY_LIMIT + 1)
            except zlib.error:
                continue
            if len(content) > ERROR_BODY_LIMIT or decoder.unconsumed_tail:
                return "error_body_too_large"
            if not decoder.eof or decoder.unused_data:
                return "error_body_unreadable"
            break
        else:
            return "error_body_unreadable"
    elif encoding not in ("", "identity"):
        return "error_encoding_unsupported"
    try:
        return classify_error_body(json.loads(content))
    except (ValueError, RecursionError):
        return "error_body_unreadable"
