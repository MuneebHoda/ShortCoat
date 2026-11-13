# Metadata-only PostgreSQL baseline

Issue #27 supplies SQLAlchemy 2 Core tables and an Alembic baseline under
`web/matchwise_web/db/`. Importing the package neither connects nor migrates. The
web application constructs configured auth/allowance services lazily; imports and
startup never connect or migrate.

Issue #9 extends this baseline with dedicated `auth_sessions` (credential digest,
owner and lifecycle timestamps) and `auth_rate_limits` (opaque counter key, count
and expiry) through revision `0002_pilot_auth`. These are internal authentication
state, excluded from analytics/public APIs; they do not repurpose `login_tokens`.
See [pilot authentication](AUTHENTICATION.md) for the owner's session policy and
the real PostgreSQL revocation/concurrency tests. The current migration head
creates eight tables; the original six-table baseline remains revision
`0001_metadata` and can be upgraded without losing existing users.
Issue #10 adds revision `0003_allowance_reservations`: a durable `reserved_at`
anchor and partial unique active-user index, without adding tables. See
[allowance accounting](ALLOWANCE.md) for locking, funding, migration compatibility
and real PostgreSQL race verification.

## Stored contract

| Table | Purpose and constraints |
| --- | --- |
| `users` | UUID identity; unique, lowercase 64-hex keyed email hash; creation/last-seen timestamps. Hash computation belongs to #9. |
| `grants` | UUID, owning user FK, granting administrator's hash, creation/use timestamps. |
| `interviews` | One usage/lifecycle row per UUID; unique room/dispatch/job identifiers; user and optional current grant linkage; approved setup identifiers, question IDs, numeric usage/cost and report-delivery flags. |
| `events` | Unique event UUID, timestamp, opaque visitor UUID and optional user/interview linkage; checked type and constrained properties. |
| `surveys` | User/interview ownership, declared survey context, optional 1–5 ratings and fixed willingness-to-pay/price choices. No free text. |
| `login_tokens` | Dormant SHA-256 token hash, email hash, expiry/use timestamps. This does not activate email-link authentication. |
| `privacy_acknowledgements` | Owning user FK, notice version and acknowledgement time; primary key (user, version), so each version is accepted once (#114). |

Foreign keys restrict deletion. A grant/interview link must belong to the same
user, and each grant can have only one current link. #10 atomically clears
that link when it releases/refunds a grant; it is not an immutable funding audit
history. Survey/event interview links also enforce ownership when user linkage
is supplied. Nullable event ownership preserves the specified pre-sign-in case.
Indexes support owner/history, grant availability, lifecycle progress, event time
and survey queries. #10 implements reservation/counting/lifecycle policy through
the allowance store; other ingestion/frequency algorithms remain with their owners.

These are **pseudonymous, content-free metadata**, retained indefinitely under
approved OD-08. Stable hashes and linked visitor/interview IDs do not make them
unlinked anonymous data. No readable email, code, session secret, applicant
document/profile, notes, plan, question text, prompt, transcript, media or report
column exists. Question IDs are bounded, distinct identifier arrays, never text.

Specialty/provider/model identifiers describe metadata; accepting an identifier
does not enable a runtime integration. Internal Medicine remains the only initial
development specialty, and General Surgery still requires #24's authorized pack.

## JSON allowlists

There are exactly three JSONB columns, each protected by PostgreSQL CHECKs and
typed input validation:

- `interviews.usage`: exactly `live`, `setup`, `report`; each known purpose contains exactly
  `inputTokens`, `outputTokens`, `cacheReadTokens`, `cacheWriteTokens`, all
  nonnegative integer counters compatible with #31's handoff. Issue #40's
  `0004_partial_usage` migration permits null for an unobserved purpose, keeping
  unknown distinct from measured zero without adding arbitrary fields.
- `interviews.timings`: exactly `turns`, `medianEndToFirstAudioSeconds`,
  `p90EndToFirstAudioSeconds`. Zero turns has null measurements; positive turns
  requires finite nonnegative measurements with p90 at least the median. No raw
  per-turn transcript or provider event object is accepted.
- `events.props`: empty for ordinary declared events; existing agent event codes
  allow only integer `count`; `error` requires only an approved `code` and integer
  `count`; `coming_soon_specialty_tapped` allows empty props or exactly
  `specialty` from the fixed coming-soon list (#114). Unknown keys, nested
  content, free-form strings and unknown types fail.

Unknown usage/timings and estimated cost remain SQL NULL, not fabricated zero
estimates or an untyped top-level JSON null. [Analytics ingestion](ANALYTICS.md)
defines #40's public event mapping, cumulative retry semantics and price-table
handling. Extending these allowlists
requires a reviewed schema/input change and migration; no generic escape field is
provided.

## Using the foundation

`create_metadata_engine(SecretStr(url))` constructs a PostgreSQL/psycopg engine
with SQL parameter rendering disabled. It does not connect immediately or read
environment/application settings. Callers explicitly own its disposal.

`UserMetadata`, `GrantMetadata`, `InterviewMetadata`, `EventMetadata`,
`SurveyMetadata` and `LoginTokenMetadata` define the input contract. Their
`.parse(mapping_or_json)` boundary rejects unknown fields, malformed/duplicate
JSON keys and invalid types/identifiers using a fixed `MetadataError` diagnostic.
`insert_metadata(connection, record)` revalidates even constructed/mutated models
before SQL and joins the caller's transaction. Use `metadata_transaction(engine)`
to commit a unit together or roll it back. Let errors leave that context; callers
must not swallow a failed unit and commit its remaining work.

Driver diagnostics can contain rejected values even with SQLAlchemy's
`hide_parameters=True`. The boundary exposes fixed codes and clears exception
causes/contexts; it never logs payloads or driver exceptions. Raw SQLAlchemy
connections/table handles are service implementation tools, not an untrusted
input boundary. Feature owners must validate before executing SQL.

#9 upserts/looks up hashed identities; #10 locks/queries these tables and updates
funding/lifecycle fields transactionally. #31 persists its content-free
interview/dispatch/job binding through that allowance adapter. #40 still owns
approved usage/events ingestion. The baseline itself does not create rooms,
store reports or activate analytics ingestion.

## Migration and recovery

Revision `0001_metadata` is a static SQL snapshot, independent of later edits to
the runtime tables. It creates six tables, named constraints/indexes and the
immutable `shortcoat_valid_item_ids(text[])` CHECK helper. The helper validates
array dimensions, length, unique non-null IDs and their bounded syntax.

`migrate(connection)` requires an explicit PostgreSQL connection. Alembic uses
transactional DDL and the caller's transaction; neither an environment URL nor an
offline/automatic engine fallback exists. Tests use `engine.begin()` or
`metadata_transaction(engine)` and prove an injected failure rolls back DDL and
data. Upgrading a database already at the baseline is harmless.

`downgrade(connection)` reverses an **empty** baseline, removing its own tables
and helper while preserving unrelated tables. It locks all six tables and refuses
to proceed if any holds metadata. Populated databases require a separately
reviewed forward recovery migration; deleting retained metadata is not an approved
rollback mechanism. No production database was accessed or migrated.

### Admission pause (`0005_admission_pause`, #109)

Revision `0005_admission_pause` adds two metadata-only tables for decision D3's
release order. `admission_state` holds exactly one row (`id = 1`) with `paused`
and `changed_at`; it is seeded with `paused = false`. `admission_changes` is an
append-only log of actual changes (`changed_at`, `previous`, `paused`, with a
check that the value changed); it holds no identity or free text. Reservations
read the pause inside the existing serialized allowance transaction, so no
reservation can commit after a pause commits. Running interviews, report
delivery and health checks never read it. Its downgrade drops both tables and
therefore forgets a pause; run it only on a drained, disposable database.
Migrations run by hand while drained (decision D4).

### Privacy acknowledgement and specialty taps (`0006_privacy_and_specialty_taps`, #114)

Revision `0006_privacy_and_specialty_taps` adds `privacy_acknowledgements`
(`user_id`, `notice_version`, `acknowledged_at`; primary key on the first two, so
repeating an acknowledgement keeps the first time) and widens the `events.props`
check so a coming-soon tap may name one specialty from the fixed list. No notice
text, IP address or browser detail is stored. The downgrade refuses with
`lossy_downgrade_refused` when either an acknowledgement or a specialty-named tap
exists, because dropping them would lose retained metadata; on an empty,
drained, disposable database it restores the previous check. Migrations run by
hand while drained (decision D4).

## Disposable PostgreSQL verification

Run from the repository root after locked installation:

```sh
uv sync --all-packages --group dev --locked
uv run --all-packages --locked pytest -q web/tests/test_db_inputs.py web/tests/test_db_postgres.py
uv run --all-packages --locked pytest --cov --cov-report=term-missing --cov-report=xml
```

The fixture creates and removes its own database/server resources. It never reads
`DATABASE_URL` or connects to an existing application database. It uses local
`initdb`/`pg_ctl` binaries when available, including the existing Ubuntu CI image's
PostgreSQL installation. Run native clusters as a non-root user. Otherwise it uses
the already-cached official Docker image
`postgres@sha256:18cfe3ef5e6815560c98237d6216d1e5119702fb0f3894c8785dd58b8bbe5d73`.
It does not download an image automatically. Docker uses a uniquely named
container, temporary memory filesystem and random loopback-only port; native
clusters use a temporary directory and random loopback-only port. Synthetic trust
authentication is restricted to those owned disposable resources.

Startup/teardown are bounded. Statement/parameter/error-detail logging is disabled
on the disposable server so rejection tests can inspect application and server
logs for synthetic canaries. This is test-server setup, not a change to production
observability policy. Missing binaries, an unavailable Docker engine/image or
failed startup causes an explicit test failure. There is no SQLite substitute,
skip marker or protected workflow change.

Tests cover fresh upgrade/repeatability, schema/index inspection, reversible empty
downgrade and populated refusal, concurrent uniqueness, ownership/FKs, lifecycle
and JSON constraints, typed round trips, injected transaction rollback and content
rejection without leaking canaries. Local PostgreSQL version and exact run results
are recorded in each issue PR. Authentication and allowance have their own real
PostgreSQL transaction/integration tests, documented in their linked guides.

Library references: [SQLAlchemy engine options](https://docs.sqlalchemy.org/en/20/core/engines.html),
[Alembic connection ownership](https://alembic.sqlalchemy.org/en/latest/cookbook.html#connection-sharing),
[Alembic transactional DDL](https://alembic.sqlalchemy.org/en/latest/api/runtime.html).
