"""Current secret allowlists govern identity and admin decisions independently."""

import hashlib
import hmac
import json

import pytest
from matchwise_web.auth.codes import derive_code
from matchwise_web.auth.errors import AuthError
from matchwise_web.auth.inputs import LoginInput, LogoutInput
from matchwise_web.auth.policy import AuthPolicy
from matchwise_web.config import WebSettings
from pydantic import SecretStr

EMAIL = "student@example.invalid"
KEY = "synthetic-pilot-secret-for-tests"
CANARY = "SYNTHETIC PRIVATE AUTH CANARY"


def settings() -> WebSettings:
    return WebSettings.from_environment(
        {
            "APP_ENV": "development",
            "MOCK_MODE": "true",
            "SESSION_SECRET": "synthetic-session-signing-secret-for-tests",
            "EMAIL_HASH_SECRET": "synthetic-email-hashing-secret-for-tests",
            "PILOT_CODE_SECRET": KEY,
            "PILOT_ALLOWED_EMAILS": f" {EMAIL.upper()},other@example.invalid ",
            "ADMIN_EMAILS": "admin@example.invalid",
        }
    )


def test_invite_and_admin_membership_are_independent_current_decisions() -> None:
    current = [settings()]
    policy = AuthPolicy(lambda: current[0])
    email_hash = policy.email_hash(f"  {EMAIL.upper()}  ")
    expected = hmac.new(
        b"synthetic-email-hashing-secret-for-tests", EMAIL.encode(), hashlib.sha256
    ).hexdigest()
    assert email_hash == expected
    assert policy.is_invited_hash(email_hash)
    assert not policy.is_admin_hash(email_hash)
    current[0] = current[0].model_copy(update={"admin_emails": SecretStr(EMAIL)})
    assert policy.is_admin_hash(email_hash)
    current[0] = current[0].model_copy(update={"admin_emails": SecretStr("other@example.invalid")})
    assert not policy.is_admin_hash(email_hash)
    current[0] = current[0].model_copy(
        update={"pilot_allowed_emails": SecretStr("other@example.invalid")}
    )
    assert not policy.is_invited_hash(email_hash)


def test_uninvited_admin_and_wrong_codes_do_not_authenticate() -> None:
    policy = AuthPolicy(settings)
    valid = derive_code(EMAIL, SecretStr(KEY), 1)
    assert policy.verify(EMAIL, valid)[1]
    assert not policy.verify(EMAIL, "AAAA-AAAA")[1]
    assert not policy.verify(
        "admin@example.invalid", derive_code("admin@example.invalid", SecretStr(KEY), 1)
    )[1]
    assert not policy.verify(EMAIL, derive_code(EMAIL, SecretStr(KEY), 2))[1]


def test_allowlist_comparison_never_stops_at_the_first_match(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    policy = AuthPolicy(settings)
    targets = [
        policy.email_hash(email)
        for email in (EMAIL, "other@example.invalid", "absent@example.invalid")
    ]
    compare = hmac.compare_digest
    calls = 0

    def counted(left: str, right: str) -> bool:
        nonlocal calls
        calls += 1
        return compare(left, right)

    monkeypatch.setattr(hmac, "compare_digest", counted)
    for target in targets:
        calls = 0
        policy.is_invited_hash(target)
        assert calls == 2


@pytest.mark.parametrize(
    "changes",
    [
        {"auth_mode": "email_link"},
        {"session_secret": None},
        {"email_hash_secret": None},
        {"pilot_code_secret": None},
        {"pilot_allowed_emails": None},
    ],
)
def test_missing_or_unapproved_auth_dependencies_fail_closed(changes: dict[str, object]) -> None:
    configured = settings().model_copy(update=changes)
    policy = AuthPolicy(lambda: configured)
    with pytest.raises(AuthError, match="auth: unavailable") as error:
        policy.verify(EMAIL, "AAAA-AAAA")
    assert error.value.__context__ is None


def test_invalid_allowlist_diagnostics_do_not_retain_private_values() -> None:
    configured = settings().model_copy(update={"pilot_allowed_emails": SecretStr(CANARY)})
    with pytest.raises(AuthError, match="auth: unavailable") as error:
        AuthPolicy(lambda: configured).is_invited_hash("a" * 64)
    assert CANARY not in str(error.value)
    assert error.value.__cause__ is None and error.value.__context__ is None


@pytest.mark.parametrize(
    "value",
    [
        {"email": EMAIL, "code": 1},
        {"email": EMAIL, "code": "AAAA-AAAA", "isAdmin": True},
        {"email": EMAIL, "code": "AAAA-AAAA", "userId": CANARY},
        {"email": EMAIL, "code": CANARY},
    ],
)
def test_login_input_rejects_types_and_authority_fields_safely(value: dict[str, object]) -> None:
    with pytest.raises(AuthError, match="auth: invalid_request") as error:
        LoginInput.parse(json.dumps(value).encode())
    assert CANARY not in str(error.value)
    assert error.value.__cause__ is None and error.value.__context__ is None


def test_bounded_private_inputs_and_duplicate_fields() -> None:
    login = LoginInput.parse(json.dumps({"email": EMAIL, "code": "AAAA-AAAA"}).encode())
    assert EMAIL not in repr(login) and "AAAA-AAAA" not in repr(login)
    for raw in (
        b'{"email":"one@example.invalid","email":"two@example.invalid","code":"AAAA-AAAA"}',
        b"x" * 2049,
    ):
        with pytest.raises(AuthError):
            LoginInput.parse(raw)
    LogoutInput.parse(b"")
    LogoutInput.parse(b"{}")
    for raw in (b'{"secret":"private"}', b"[]", b"x" * 2049):
        with pytest.raises(AuthError):
            LogoutInput.parse(raw)
