# Pilot-code authentication

Issue #9 implements the three pilot authentication endpoints and #31's identity
adapter. The owner's issue #9 request explicitly resolves the earlier OD-10
logout/revocation blocker: logout revokes only the current durable session.
Protected specifications remain unchanged; this guide records that approved
implementation decision.

## Configuration and boundaries

Use the existing server-only `DATABASE_URL`, `SESSION_SECRET`,
`EMAIL_HASH_SECRET`, `PILOT_CODE_SECRET`, `PILOT_CODE_VERSION`,
`PILOT_ALLOWED_EMAILS` and `ADMIN_EMAILS` settings. Email lists are comma-separated;
each entry is trimmed/lowercased. They are neither public configuration nor
database content. An absent admin list grants no administrative access. An admin
must also be an invited, authenticated user.

Only `AUTH_MODE=code` is implemented. Missing required settings, a failed database
operation or an unavailable throttle backend cannot authenticate anyone. Mock mode
does not supply fake authentication. Tests explicitly inject a service backed by
their disposable PostgreSQL engine. Imports/startup never migrate a database, and
no secret file is loaded automatically.

The default app can construct real authentication when its required settings are
present. The interview service still requires its separate allowance/setup
composition; authentication does not activate an interview. No sign-in UI, admin
dashboard, email delivery, refresh token or alternate authentication mode is added.

## Personal codes and identity

Email normalization is exactly `.strip().lower()`. It does not case-fold, perform
Unicode normalization or merge plus-address/dot aliases. User identity is
`HMAC-SHA256(EMAIL_HASH_SECRET, normalized_email)`; only its lowercase hex digest
is stored in `users.email_hash`.

Personal codes use HMAC-SHA256 over `normalized_email + ':' + PILOT_CODE_VERSION`
with `PILOT_CODE_SECRET`. Read the first forty digest bits in successive five-bit
groups, most-significant first, and map each to
`ABCDEFGHJKLMNPQRSTUVWXYZ23456789`. Display eight characters as `XXXX-XXXX`.
This is the owner-approved mapping, not standard Base32. Accept lowercase entry
and the single display hyphen at position four. Reject non-ASCII input before
uppercasing, ambiguous characters and extra separators. Code comparison uses
`hmac.compare_digest`; codes are computed and never persisted.

## Session lifecycle

Successful sign-in generates a fresh unpredictable 32-byte credential. Its
`v1.<credential>.<signature>` cookie is signed with a domain-separated HMAC using
`SESSION_SECRET`. The database stores only a domain-separated SHA-256 credential
digest, owning user UUID, creation/expiry and optional revocation timestamps in
`auth_sessions`. No readable email, raw credential, signature or signing key is
stored there or sent to analytics.

`__Host-mw-session` is Secure, HttpOnly, SameSite=Lax, Path `/`, with no Domain,
30-day Max-Age and UTC Expires. Cookie headers are its sole credential delivery
channel; JSON bodies, redirects, URLs and public configuration do not expose it.
Duplicate, oversized or malformed authentication cookies fail closed. Integrity
is checked before database lookup. Every authenticated request then verifies the
durable session, owner, expiry and revocation state. Current invitation eligibility
is checked again; admin authorization independently checks the current admin list
on each privileged request, without trusting a client/cookie admin flag.

The exact expiration boundary is `now >= expires_at`. Time is re-read after the
session row lock is acquired, so waiting on another transaction cannot validate
an already-expired session. Authentication and logout serialize on that same row.
A check after committed logout fails, including copied cookies and a new app
instance. Work authorized before logout may finish; this issue does not cancel
an existing interview. Other independently issued sessions remain valid.

Logout revokes only the current digest and expires its cookie. It is idempotent.
Every logout response clears the cookie, including validation failures; an invalid
origin/body never authorizes server-side revocation. Database failure returns an
unavailable response rather than claiming successful revocation. Restored database
access still observes the actual durable record. No in-memory revocation blacklist
or refresh mechanism exists.

## HTTP and throttling

| Endpoint | Behavior |
| --- | --- |
| `POST /api/auth/code` | Small strict JSON `{email,code}`; generic invalid/uninvited response; verified success sets the cookie and returns authentication/admin booleans only. |
| `GET /api/auth/me` | Verifies the server-side session and returns authentication/admin booleans; no user hash or session metadata. |
| `POST /api/auth/logout` | Empty body or JSON `{}`; validated same-origin revocation and unconditional cookie expiration. |

Authentication responses use `Cache-Control: no-store`. Credential input is not
accepted from query parameters. The existing public pilot contact in a generic
error is distinct from applicant email; applicant values are never reflected.

POST requires exactly one valid Origin matching the request scheme, hostname and
effective port, with no user information/path/query/fragment. Missing/null,
duplicate, malformed and cross-origin values fail. Cross-site Fetch Metadata is
rejected; forwarded headers cannot select a trusted origin. GET checks supplied
Origin/Fetch Metadata while supporting ordinary same-origin GETs without Origin.
Issue #37 adds the canonical-origin setting: when `PUBLIC_ORIGIN` is configured
(required, `https`, in production) the Origin is compared against it instead of the
request scheme and Host, so a TLS-terminating proxy needs no forwarded-header trust.
See [HTTP security](HTTP_SECURITY.md). Setting it on a deployment remains #48's task.

SlowAPI's pinned fixed-window engine enforces **five attempts per fifteen minutes**
independently for a trusted visitor key and keyed email identity. Its storage
adapter uses only PostgreSQL `auth_rate_limits` rows: opaque key digest, count and
expiry. It resets a window at the exact expiry boundary, re-reading time after
its row lock. Atomic operations work across app instances and restarts. There is
no Redis dependency, ambient rate-limit configuration override, swallowed backend
error or memory fallback. The counter is functional throttle state, not analytics
or a general credential store.

The visitor budget is consumed before credential JSON/type validation. Invalid
origins and invalid/oversized transport bodies are rejected before an
authentication attempt; they cannot reach code verification. A valid-sized JSON
attempt with malformed credentials still consumes its visitor budget.

The specified one-year `mw_vid` remains a random UUID. A separate Secure/HttpOnly
`__Host-mw-auth-visitor` proof authenticates that UUID for throttling. Changing the
analytics cookie cannot reset a valid proof's quota. Forged/missing proofs get a
fresh server-issued identity, while the independent email quota remains shared.
Clearing all cookies cannot establish physical-person continuity; no IP tracking
or fingerprinting policy is introduced or claimed.

## Database integration and recovery

Revision `0002_pilot_auth` adds the two narrowly scoped auth tables to #27. Session
creation upserts the existing unique email hash and inserts the session in one
transaction. Failures roll both back. FK/timestamp/hash constraints defend the
stored contract. Session records and revocations survive application restarts;
no general metadata-retention policy is changed and dormant `login_tokens` is not
repurposed.

The migration upgrades a populated `0001_metadata` without altering its users.
Downgrade locks/checks its auth tables and refuses to drop populated auth state.
Empty auth downgrade preserves the baseline; full empty downgrade/re-upgrade
remains tested. No production migration was run.

`AuthService.authenticate(Request)` implements the existing `IdentityPort` and
returns the server-verified user UUID and opaque session digest in `Principal`.
The digest stays private; no raw cookie is retained. #31 uses `session_valid` to
recheck durable revocation/expiry and the invitation policy before private handoff.
`require_admin(Request)` adds a fresh administrative check. Allowance, refund,
setup and room policies remain with their existing services.

Issue #11's [document boundary](DOCUMENT_PARSING.md) reuses verified `current` sessions
and the same-origin policy, adding an opaque session-digest binding to its private
in-memory store. Valid logout requests also purge that session's setup/lease references
before durable revocation; no authentication policy or database schema is changed.
Expired/revoked sessions cannot access setup state, and another login for the same
user does not inherit it. Work already moved to a consumer must obey its separate
bounded ownership contract; this does not add durable document recovery.

## Verification

Run with the existing disposable PostgreSQL prerequisites in [DATABASE.md](DATABASE.md):

```sh
uv sync --all-packages --group dev --locked
uv run --all-packages --locked pytest -q web/tests/test_auth_crypto.py web/tests/test_auth_policy.py web/tests/test_auth_store.py web/tests/test_auth_http.py web/tests/test_auth_security.py
uv run --all-packages --locked pytest --cov --cov-report=term-missing --cov-report=xml
```

Tests use independent encoding vectors, synthetic secrets/users/cookies, fake
time and actual disposable PostgreSQL. They cover normalization, malformed input,
CSRF/origin/cookie handling, both throttle dimensions and forged visitor values,
concurrent first sign-ins, independent sessions, exact/contended expiry,
logout/auth races, restart revocation, rollback and database failure. Canaries are
checked against database rows, application/server logs, exception chains, response
bodies and generated URLs. Raw database diagnostics are translated to fixed errors.
Live credentials/users, production services and a sign-in UI are not exercised.
