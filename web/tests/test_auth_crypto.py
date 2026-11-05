"""Independent synthetic vectors and malformed-credential regressions."""

from uuid import UUID

import pytest
from fastapi import Request
from matchwise_web.auth.codes import derive_code, encode_digest, normalize_email, verify_code
from matchwise_web.auth.cookies import (
    SESSION_COOKIE,
    CookieCodec,
    read_cookie,
)
from pydantic import SecretStr

_PILOT_KEY = SecretStr("synthetic-pilot-secret-for-tests")
_SESSION_KEY = SecretStr("synthetic-session-signing-secret-for-tests")
_EMAIL = "student@example.invalid"


@pytest.mark.parametrize(
    ("email", "version", "expected"),
    [
        (_EMAIL, 1, "VF3A-GTK9"),
        ("\t STUDENT@EXAMPLE.INVALID \n", 1, "VF3A-GTK9"),
        (_EMAIL, 2, "AX9W-KZFD"),
        ("other@example.invalid", 1, "VFJ7-CLBR"),
    ],
)
def test_independently_computed_hmac_vectors(email: str, version: int, expected: str) -> None:
    assert derive_code(email, _PILOT_KEY, version) == expected


@pytest.mark.parametrize(
    ("prefix", "expected"),
    [
        ("0000000000", "AAAA-AAAA"),
        ("ffffffffff", "9999-9999"),
        ("01d0c6df1f", "AHJN-PZ29"),
    ],
)
def test_five_bit_mapping_is_most_significant_first(prefix: str, expected: str) -> None:
    digest = bytes.fromhex(prefix) + bytes(27)
    assert encode_digest(digest) == expected


def test_email_normalization_only_trims_and_lowercases() -> None:
    assert normalize_email(" \tStudent@Example.Invalid\n") == _EMAIL
    assert normalize_email("Student+Rotation@Example.Invalid") == "student+rotation@example.invalid"
    assert normalize_email("Stu.Dent@Example.Invalid") == "stu.dent@example.invalid"
    assert normalize_email("Straße@Example.Invalid") == "straße@example.invalid"
    assert normalize_email("İ@Example.Invalid") == "i\u0307@example.invalid"
    assert derive_code("student+rotation@example.invalid", _PILOT_KEY, 1) != derive_code(
        _EMAIL, _PILOT_KEY, 1
    )


@pytest.mark.parametrize("code", ["VF3A-GTK9", "vf3a-gtk9", "VF3AGTK9", "vf3agtk9"])
def test_only_supported_case_and_display_hyphen_variants_are_accepted(code: str) -> None:
    assert verify_code(_EMAIL, code, _PILOT_KEY, 1)
    assert not verify_code(_EMAIL, code, _PILOT_KEY, 2)


@pytest.mark.parametrize(
    "code",
    [
        "VF3A-GTK0",
        "VF3A-GTK1",
        "VF3A-GTKO",
        "VF3A-GTKI",
        "VF3A--GTK9",
        "VF-3AGTK9",
        "VF3A-GTK9-",
        " VF3A-GTK9",
        "VF3A-GTK9\n",
        "VF3A–GTK9",
        "VF3A-GTK9",
        "VF3A-GTı9",
        "VF3A-GTİ9",
        "VF3A-GTſ9",
        "VF3A-ßK9",
        "",
        "VF3AGTK",
        "VF3AGTK99",
    ],
)
def test_ambiguous_unicode_whitespace_and_malformed_codes_fail_closed(code: str) -> None:
    assert not verify_code(_EMAIL, code, _PILOT_KEY, 1)


def test_long_s_and_sharp_s_are_not_normalized_into_accepted_code_letters() -> None:
    # This synthetic vector has S characters, making Unicode uppercase expansion observable.
    key = SecretStr("synthetic-pilot-key")
    assert derive_code(_EMAIL, key, 1) == "JB5D-ESBQ"
    assert not verify_code(_EMAIL, "JB5D-EſBQ", key, 1)


def test_session_credentials_are_fresh_signed_opaque_and_digest_only() -> None:
    codec = CookieCodec(_SESSION_KEY)
    issued = [codec.new_session() for _ in range(12)]
    values = {item.value.get_secret_value() for item in issued}
    digests = {item.digest.get_secret_value() for item in issued}
    assert len(values) == len(digests) == 12
    for item in issued:
        value, digest = item.value.get_secret_value(), item.digest.get_secret_value()
        assert len(value) == 90 and value.startswith("v1.")
        assert len(digest) == 64 and set(digest) <= set("0123456789abcdef")
        assert codec.session_digest(value) == digest
        assert value not in repr(item) and digest not in repr(item)
        assert _SESSION_KEY.get_secret_value() not in value


@pytest.mark.parametrize("part", [0, 1, 2])
def test_tampering_any_signed_cookie_component_is_rejected(part: int) -> None:
    codec = CookieCodec(_SESSION_KEY)
    parts = codec.new_session().value.get_secret_value().split(".")
    parts[part] = ("x" if parts[part][0] != "x" else "y") + parts[part][1:]
    assert codec.session_digest(".".join(parts)) is None


@pytest.mark.parametrize(
    "value",
    [None, "", "v1", "v1..", "v1." + "a" * 43 + "." + "b" * 43, "x" * 8193, "v1.秘密.signature"],
)
def test_missing_malformed_and_unverified_cookies_are_not_credentials(value: str | None) -> None:
    assert CookieCodec(_SESSION_KEY).session_digest(value) is None


def test_cookie_signatures_are_bound_to_the_configured_key() -> None:
    value = CookieCodec(_SESSION_KEY).new_session().value.get_secret_value()
    assert (
        CookieCodec(SecretStr("different-synthetic-session-signing-secret")).session_digest(value)
        is None
    )


def _request(cookie_headers: list[str]) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "scheme": "https",
            "path": "/api/auth/me",
            "query_string": b"",
            "server": ("auth.example.invalid", 443),
            "headers": [(b"cookie", value.encode("ascii")) for value in cookie_headers],
        }
    )


def test_duplicate_authentication_cookie_names_are_never_last_value_wins() -> None:
    cookie = CookieCodec(_SESSION_KEY).new_session().value.get_secret_value()
    assert read_cookie(_request([f"{SESSION_COOKIE}={cookie}"]), SESSION_COOKIE) == cookie
    assert (
        read_cookie(
            _request([f"{SESSION_COOKIE}=forged; {SESSION_COOKIE}={cookie}"]), SESSION_COOKIE
        )
        is None
    )
    assert (
        read_cookie(
            _request([f"{SESSION_COOKIE}={cookie}", f"{SESSION_COOKIE}=forged"]), SESSION_COOKIE
        )
        is None
    )


def test_signed_visitor_proof_preserves_quota_when_raw_analytics_id_is_altered() -> None:
    codec = CookieCodec(_SESSION_KEY)
    original = codec.visitor(None, None)
    assert isinstance(original.id, UUID)
    restored = codec.visitor(str(UUID(int=1)), original.proof.get_secret_value())
    assert restored.id == original.id and restored.key_hash == original.key_hash
    assert codec.session_digest(original.proof.get_secret_value()) is None
    fresh = codec.visitor(str(original.id), "forged-proof")
    assert fresh.id != original.id and fresh.key_hash != original.key_hash
