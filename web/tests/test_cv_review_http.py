"""Browser review operations exercise the real session, ownership and provenance boundary."""

import asyncio
from collections.abc import Iterator
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import Request
from httpx2 import Response
from matchwise_web.auth.cookies import SESSION_COOKIE
from matchwise_web.auth.policy import AuthPolicy
from matchwise_web.config import WebSettings
from matchwise_web.cv.errors import CvError
from matchwise_web.cv.routes import _operation, _ProfileResponse
from matchwise_web.db.auth_schema import auth_sessions
from sqlalchemy import update
from starlette.types import Message
from test_cv_http import (
    _CANARY,
    _EMAIL,
    _ENV,
    _ORIGIN,
    _OTHER_EMAIL,
    Harness,
)
from test_cv_http import (
    integrated as integrated,
)

pytest_plugins = ["postgres_fixtures"]

_ROUTES = ("review", "remove", "discard")


def operation(
    h: Harness, action: str, identifier: str, fact_ids: list[str] | None = None
) -> Response:
    value: dict[str, object] = {"setupId": identifier}
    if action == "remove":
        value["factIds"] = fact_ids or []
    return h.client.post(f"/api/cv/{action}", headers={"Origin": _ORIGIN}, json=value)


@pytest.mark.parametrize("restored", [False, True])
def test_promoted_user_cannot_retrieve_or_keep_their_private_setup(
    integrated: Harness, restored: bool
) -> None:
    h = integrated
    h.login()
    identifier = h.upload("pasted")["setupId"]
    settings = WebSettings.from_environment(_ENV | {"ADMIN_EMAILS": _EMAIL})
    h.auth.policy = AuthPolicy(lambda: settings)
    if restored:
        assert h.client.get("/api/auth/me").json() == {"authenticated": True, "isAdmin": True}
    else:
        assert operation(h, "review", identifier).status_code == 403
    assert not h.service.store._entries
    settings = WebSettings.from_environment(_ENV)
    assert operation(h, "review", identifier).status_code == 404


def test_http_review_and_removal_filter_live_derivatives_without_exposing_them(
    integrated: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    h = integrated
    cookie = h.login()
    original = h.upload("pasted")
    identifier = original["setupId"]
    assert operation(h, "review", identifier).json() == original
    removed = operation(h, "remove", identifier, ["exp_1", "skill_0"])
    assert removed.status_code == 200
    assert removed.headers["cache-control"] == "no-store"
    assert removed.headers["pragma"] == "no-cache" and removed.headers["vary"] == "Cookie"
    result = removed.json()
    assert result["removedFactIds"] == ["exp_1", "skill_0"]
    assert [item["id"] for item in result["cvProfile"]["experiences"]] == ["exp_2"]
    assert [item["id"] for item in result["cvProfile"]["talkingPoints"]] == ["hook_2", "hook_3"]
    assert result["cvProfile"]["skillsAndLanguages"] == ["Statistics"]
    assert {"id": "skill_1", "path": ["skillsAndLanguages", 0]} in result["facts"]
    assert operation(h, "review", identifier).json() == result
    repeated = operation(h, "remove", identifier, ["exp_1"])
    assert repeated.status_code == 200 and repeated.json() == result
    assert set(result) == {
        "setupId",
        "cvProfile",
        "facts",
        "removedFactIds",
        "extraction",
        "processingOutcome",
        "interviewReady",
        "notices",
    }
    assert _CANARY not in removed.text and "Synthetic hidden" not in removed.text

    async def handoff() -> None:
        async with h.service.claim(h.request(cookie), UUID(identifier)) as lease:
            owned = lease.value
            live = owned.live()
            assert not live.cv_questions and not live.inferred_context and live.red_flag is None
            assert owned.documents.personal_statement_text is not None
            assert _CANARY in owned.documents.personal_statement_text
            assert _CANARY not in live.model_dump_json()

    asyncio.run(handoff())
    assert _CANARY not in caplog.text


@pytest.mark.parametrize("action", _ROUTES)
@pytest.mark.parametrize(
    "case", ["missing", "invalid", "expired", "revoked", "cross_origin", "no_origin"]
)
def test_review_operations_authenticate_before_reading_body(
    integrated: Harness, action: str, case: str
) -> None:
    h = integrated
    if case not in {"missing", "invalid"}:
        h.login()
        h.upload("pasted")
    if case == "invalid":
        h.client.cookies.set(SESSION_COOKIE, "invalid", domain="shortcoat.test", path="/")
    if case == "expired":
        h.clock.wall += timedelta(days=30)
    if case == "revoked":
        with h.engine.begin() as connection:
            connection.execute(update(auth_sessions).values(revoked_at=h.clock.wall))
    consumed: list[bool] = []

    def body() -> Iterator[bytes]:
        consumed.append(True)
        yield _CANARY.encode()

    headers = {"Content-Type": "application/json"}
    if case != "no_origin":
        headers["Origin"] = "https://other.invalid" if case == "cross_origin" else _ORIGIN
    response = h.client.post(f"/api/cv/{action}", headers=headers, content=body())
    assert response.status_code == (403 if case in {"cross_origin", "no_origin"} else 401)
    assert not consumed and _CANARY not in response.text
    if case in {"expired", "revoked"}:
        assert not h.service.store._entries


@pytest.mark.parametrize("action", ["review", "remove"])
@pytest.mark.parametrize("other_session", ["same_user", "other_user"])
def test_review_operations_cannot_access_another_login_session(
    integrated: Harness, action: str, other_session: str
) -> None:
    h = integrated
    first = h.login()
    identifier = h.upload("pasted")["setupId"]
    h.login(_EMAIL if other_session == "same_user" else _OTHER_EMAIL)
    foreign = operation(h, action, identifier, ["exp_1"])
    unknown = operation(h, action, str(uuid4()), ["exp_1"])
    assert foreign.status_code == unknown.status_code == 404
    assert foreign.json() == unknown.json()
    assert asyncio.run(h.service.review(h.request(first), UUID(identifier)))["removedFactIds"] == []


@pytest.mark.parametrize("action", ["review", "remove"])
def test_review_and_removal_do_not_extend_setup_deadline(integrated: Harness, action: str) -> None:
    h = integrated
    h.login()
    identifier = h.upload("pasted")["setupId"]
    h.clock.monotonic = 1799.999
    assert operation(h, action, identifier, ["exp_1"]).status_code == 200
    h.clock.monotonic = 1800.0
    expired = operation(h, action, identifier, ["exp_1"])
    assert expired.status_code == 404 and expired.json()["code"] == "not_found"
    assert not h.service.store._entries


@pytest.mark.parametrize("action", _ROUTES)
@pytest.mark.parametrize(
    "raw",
    [
        b"not-json",
        b"[]",
        b"null",
        b'{"setupId":null}',
        b'{"setupId":123}',
        b'{"setupId":"not-a-uuid"}',
        b'{"setupId":"00000000-0000-0000-0000-000000000000","setupId":"duplicate"}',
        b'{"setupId":"00000000-0000-0000-0000-000000000000","unknown":"' + _CANARY.encode() + b'"}',
        b"[" * 2000,
    ],
)
def test_review_operation_bodies_are_strict_and_errors_are_safe(
    integrated: Harness, action: str, raw: bytes, caplog: pytest.LogCaptureFixture
) -> None:
    h = integrated
    h.login()
    response = h.client.post(
        f"/api/cv/{action}",
        headers={"Origin": _ORIGIN, "Content-Type": "application/json"},
        content=raw,
    )
    assert response.status_code == 400 and response.json()["code"] == "invalid_request"
    assert set(response.json()) == {"code", "message"}
    assert _CANARY not in response.text and _CANARY not in caplog.text
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("fact_ids", [None, "exp_1", [1], ["bad.id"], ["x" * 129]])
def test_removal_rejects_invalid_fact_id_types(integrated: Harness, fact_ids: object) -> None:
    h = integrated
    h.login()
    identifier = h.upload("pasted")["setupId"]
    response = h.client.post(
        "/api/cv/remove",
        headers={"Origin": _ORIGIN},
        json={"setupId": identifier, "factIds": fact_ids},
    )
    assert response.status_code == 400 and response.json()["code"] == "invalid_request"
    assert operation(h, "review", identifier).json()["removedFactIds"] == []


@pytest.mark.parametrize("fact_ids", [["exp_1", "exp_1"], ["unknown"]])
def test_removal_rejects_duplicate_or_unknown_facts_without_partial_mutation(
    integrated: Harness, fact_ids: list[str]
) -> None:
    h = integrated
    h.login()
    identifier = h.upload("pasted")["setupId"]
    response = operation(h, "remove", identifier, fact_ids)
    assert response.status_code == 422 and response.json()["code"] == "invalid_profile"
    assert operation(h, "review", identifier).json()["removedFactIds"] == []


@pytest.mark.parametrize("action", _ROUTES)
@pytest.mark.parametrize("with_length", [False, True])
def test_review_operations_bound_raw_frames_and_declared_length(
    integrated: Harness, action: str, with_length: bool
) -> None:
    h = integrated
    h.login()
    consumed: list[bool] = []

    def body() -> Iterator[bytes]:
        consumed.append(True)
        yield b"x" * (64 * 1024 + 1)

    headers = {"Origin": _ORIGIN, "Content-Type": "application/json"}
    if with_length:
        headers["Content-Length"] = str(64 * 1024 + 1)
    response = h.client.post(f"/api/cv/{action}", headers=headers, content=body())
    assert response.status_code == 422 and response.json()["code"] == "resource_limit"
    assert bool(consumed) is not with_length


def test_discard_is_idempotent_and_does_not_delete_replacement_or_another_session(
    integrated: Harness,
) -> None:
    h = integrated
    first_cookie = h.login()
    first = h.upload("pasted")["setupId"]
    replacement = h.upload("pasted")["setupId"]
    stale = operation(h, "discard", first)
    assert stale.status_code == 204 and stale.content == b""
    assert operation(h, "review", replacement).status_code == 200
    h.login(_OTHER_EMAIL)
    assert operation(h, "discard", replacement).status_code == 204
    assert (
        asyncio.run(h.service.review(h.request(first_cookie), UUID(replacement)))["setupId"]
        == replacement
    )
    h.client.cookies.set(SESSION_COOKIE, first_cookie, domain="shortcoat.test", path="/")
    discarded = operation(h, "discard", replacement)
    assert discarded.status_code == 204 and discarded.headers["cache-control"] == "no-store"
    assert operation(h, "discard", replacement).status_code == 204
    assert operation(h, "review", replacement).status_code == 404
    assert not h.service.store._entries


def test_logout_invalidates_review_removal_and_discard(integrated: Harness) -> None:
    h = integrated
    h.login()
    identifier = h.upload("pasted")["setupId"]
    assert h.client.post("/api/auth/logout", headers={"Origin": _ORIGIN}).status_code == 200
    for action in _ROUTES:
        assert operation(h, action, identifier, ["exp_1"]).status_code == 401
    assert not h.service.store._entries


@pytest.mark.parametrize("action", _ROUTES)
@pytest.mark.parametrize("case", ["media_type", "query", "extra_field"])
def test_review_operations_reject_unapproved_request_shapes(
    integrated: Harness, action: str, case: str
) -> None:
    h = integrated
    h.login()
    identifier = h.upload("neither")["setupId"]
    body = {"setupId": identifier}
    if case == "extra_field":
        body["ownerId"] = "untrusted-owner"
    headers = {"Origin": _ORIGIN}
    if case == "media_type":
        headers["Content-Type"] = "text/plain"
    response = h.client.post(
        f"/api/cv/{action}" + ("?unexpected=1" if case == "query" else ""),
        headers=headers,
        json=body,
    )
    assert response.status_code == (415 if case == "media_type" else 400)


def test_revocation_while_receiving_operation_is_rechecked_before_profile_access(
    integrated: Harness,
) -> None:
    h = integrated
    h.login()
    identifier = h.upload("pasted")["setupId"]

    def body() -> Iterator[bytes]:
        with h.engine.begin() as connection:
            connection.execute(update(auth_sessions).values(revoked_at=h.clock.wall))
        yield ('{"setupId":"' + identifier + '"}').encode()

    response = h.client.post(
        "/api/cv/review",
        headers={"Origin": _ORIGIN, "Content-Type": "application/json"},
        content=body(),
    )
    assert response.status_code == 401
    assert "cvProfile" not in response.json() and not h.service.store._entries


def test_invalid_operation_drops_decoded_body_from_retained_safe_traceback(
    integrated: Harness,
) -> None:
    h = integrated
    cookie = h.login()

    async def scenario() -> None:
        async def receive() -> Message:
            return {
                "type": "http.request",
                "body": ('{"setupId":"' + _CANARY + '","factIds":["' + _CANARY + '"]}').encode(),
                "more_body": False,
            }

        scope = dict(h.request(cookie).scope)
        scope["headers"] = [*scope["headers"], (b"content-type", b"application/json")]
        request = Request(scope, receive)
        with pytest.raises(CvError, match="invalid_request") as caught:
            await _operation(request, removal=True)
        assert caught.value.__cause__ is None and caught.value.__context__ is None
        traceback = caught.value.__traceback__
        while traceback is not None:
            frame = traceback.tb_frame
            if frame.f_code.co_filename.endswith("cv/routes.py"):
                assert _CANARY not in repr(frame.f_locals)
            traceback = traceback.tb_next

    asyncio.run(scenario())


@pytest.mark.parametrize("fail_delivery", [False, True])
def test_review_response_disposes_owned_bytes_even_when_delivery_fails(fail_delivery: bool) -> None:
    async def scenario() -> None:
        async def receive() -> Message:
            return {"type": "http.disconnect"}

        async def send(message: Message) -> None:
            if fail_delivery and message["type"] == "http.response.body":
                raise RuntimeError("synthetic-disconnect")

        response = _ProfileResponse({"private": _CANARY})
        if fail_delivery:
            with pytest.raises(RuntimeError, match="synthetic-disconnect"):
                await response({"type": "http"}, receive, send)
        else:
            await response({"type": "http"}, receive, send)
        assert response.body == b""

    asyncio.run(scenario())
