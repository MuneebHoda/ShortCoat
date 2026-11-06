# Transactional interview allowance

Issue #10 implements `AllowanceStore` and its asynchronous `AllowanceService`
adapter under `web/matchwise_web/allowance/`. It consumes the existing #31
`AllowancePort`, #27 metadata tables and #9 verified session identity. No dependency
or live service is added. The default application's configured interview start
now composes this adapter with #9 and #11/#29 through #31; missing dependencies
remain unavailable. Tests inject external room/agent providers.

## Transactions and capacity

Every accounting operation takes the same PostgreSQL transaction-scoped advisory
lock `(1936224116, 1634495607)` before reading eligibility or writing metadata.
Short READ COMMITTED transactions then use row locks on users, interviews and
grants. No network dispatch, private context or model work runs inside the lock.
This database lock serializes the global capacity check and insert across processes;
pending and started rows both occupy one slot, with a configured maximum of five.

Revision `0003_allowance_reservations` adds only `reserved_at` and the partial
unique index `uq_interviews_active_user` for pending/started rows. The index also
defends one active interview per user against direct competing inserts. Existing
grant uniqueness and composite ownership FK defend allocation. All writers of the
global allowance policy must use the store's lock; the index alone does not enforce
the global cap. A same-ID reservation retry is idempotent; another active ID is denied.

SQL statements time out after five seconds. Driver/constraint/serialization errors
roll back the unit and return fixed unavailable diagnostics; no hidden retry or
permissive fallback exists. A subsequent request can recover. Async cancellation
joins the bounded database operation before #31's start cleanup can abort its
reservation, preventing a late commit after cleanup. Shutdown joins pending SQL
operations before disposing an owned engine.

## Funding and lifecycle

Free eligibility uses the latest **still-counted free** row: `now >= counted_at +
30 × 24 hours`, in server UTC, including the exact boundary. Calendar months and
DST do not change that duration. Database timestamps are normalized to UTC before
arithmetic even when PostgreSQL returns a different session timezone.
Grant-funded rows do not reset this window.
Free funding is preferred again when counting occurs. Otherwise reservation holds
an owned, unused, unlinked grant; its `used_at` remains null until counting.

Only validated, bound agent progress with active elapsed **strictly greater than
300 seconds** counts. The maximum accepted elapsed value never decreases. The
state machine already excludes pauses/disconnection; the store adds no timer or
second subtraction. Counting, funding and grant consumption commit together.

End has no elapsed field. The agent therefore awaits one existing Progress message
with the state machine's frozen final elapsed before sending End. If that message
cannot be delivered, End never guesses missing elapsed or charges for it. Existing
bounded lifecycle retries remain in use. One retained terminal task survives
overlapping polls and cancellation; cleanup joins it before closing its HTTP client.
The bound runtime's close budget is 63 seconds for the two existing 31-second
lifecycle budgets, and cancellation still joins an already-running bounded post.
Completed/hard-stop End without trusted
started proof is rejected, rather than fabricating a start timestamp.

First committed terminal outcome wins. Repeated/conflicting End, late progress and
cleanup cannot resurrect an interview or refund a reused grant. A trusted error or
server start/context cleanup atomically clears `counted`, `counted_at`, funding and
the current grant link, and resets that grant's `used_at`. Historical content-free
lifecycle metadata remains. Normal/user/hard-stop End keeps any counted funding;
an uncounted held grant is released. Browser `client_end` cannot terminate or refund.
Selection, dispatch recording and job binding reject terminal/expired reservations;
a slow external operation cannot authorize credentials or context after expiry.

#31 retains service-credential and actual dispatch/job authorization. The store
also checks job binding, instruction version and transition preconditions. The
existing context-lost path may bind an otherwise unbound dispatched record only
after #31 verifies the actual external job. Arbitrary service callers must not
bypass that outer boundary.

## Heartbeats and abandonment

At `now >= last_progress_at + 180 seconds`, an active row becomes **abandoned**.
Pending rows use `reserved_at` until their first trusted progress. Counted funding
is retained; uncounted grant holds are released. The existing schema represents
this as `status=abandoned`, `end_reason=error`, `error_code=NULL`: the status makes
it distinct from a refundable technical failure. Late error End cannot overwrite it.

Valid regular progress refreshes liveness even when elapsed is unchanged or lower;
this supports paused/disconnected heartbeats. The current wire has no sequence ID,
so an identical retry cannot be distinguished from such a heartbeat. Repeated
`started` after an observed start is ignored and cannot reset time or accounting.
At the exact abandonment boundary, expiry is applied before processing a late beat.

Every store operation checks stale reservations. After the first requested database
operation, the app also runs a one-second maintenance poll, including after a
cancelled start or failed cleanup. Imports/startup construct lazy
engines without connecting or migrating. On restart, the next operation sweeps before
deciding eligibility. Database failure remains unavailable until recovery.

The cap is a durable accounting/reservation guarantee. It does not prove remote
cloud room termination during a network partition. Existing #31 room cleanup and
the separately owned signed `room_finished` backstop still require integration;
this issue implements no webhook or live vendor verification.

## Authenticated read API and metadata

`GET /api/allowance` verifies the #9 durable session and returns only:

```json
{"canStart":true,"reason":null,"nextFreeAt":null,"hasGrant":false}
```

Reasons are `active_interview`, `capacity_unavailable`, or `allowance_unavailable`,
in that priority order. `nextFreeAt` is null when free eligibility is available;
otherwise it is the UTC expiry of the latest counted free row, even if a grant
permits an extra start. `hasGrant` means an unused, unlinked eligible grant; a held
grant is unavailable for another reservation. Query parameters cannot select a user.
Missing/expired/revoked sessions return 401, database/configuration failure 503.
Responses use `Cache-Control: no-store`, `Pragma: no-cache` and `Vary: Cookie`.

Only opaque identities, timestamps/statuses, selected IDs and numeric elapsed/funding
metadata enter these transactions. No uploads, answers, prompts, raw cookies,
context tickets, media or reports are persisted or logged. Existing port selection
supplies drawn IDs only; unknown asked IDs remain unknown rather than being inferred.
Grant issuance/admin UI stays with #45, usage ingestion with #40, and UI with #30.

## Migration and verification

Migration requires an explicit reviewed database connection; no production migration
has been run. Legacy rows lack a reservation timestamp, so migration time supplies
a conservative initial grace anchor, not an observed heartbeat or active duration.
Pre-existing duplicate active users cause transactional upgrade failure for human
reconciliation; migration never rewrites their lifecycle. Downgrade refuses populated
interviews instead of discarding this metadata.

Use the owned disposable PostgreSQL prerequisites in [DATABASE.md](DATABASE.md):

```sh
uv run --all-packages --locked pytest -q web/tests/test_allowance_store.py web/tests/test_allowance_concurrency.py web/tests/test_allowance_integration.py web/tests/test_db_postgres.py
uv run --all-packages --locked pytest --cov --cov-report=term-missing --cov-report=xml
```

Tests use synthetic identities, fake UTC clocks and real independent PostgreSQL
connections. They inspect committed rows, race capacity/funding/terminal outcomes,
and verify rollback and recovery. Injected PostgreSQL serialization errors exercise
retryable failure handling; they are not claimed as PostgreSQL deadlock detection.
Exact local and remote results belong to the issue PR and its matching commit.

References: [PostgreSQL transaction locks](https://www.postgresql.org/docs/17/explicit-locking.html#ADVISORY-LOCKS),
[READ COMMITTED behavior](https://www.postgresql.org/docs/17/transaction-iso.html),
[partial indexes](https://www.postgresql.org/docs/17/indexes-partial.html).
