# Analytics ingestion and usage accounting

Issue #40 implements PRD FR-46, FR-48–50, FR-53 and FR-57–59, using
Technical Specification sections 10, 12, 16.2 and 17 and approved OD-08.
The owner's instruction to start, design and implement #40 authorizes this work;
the issue's historical backlog label is not an independent approval record.

These records are **pseudonymous, content-free usage metadata**, retained
indefinitely under the existing owner-approved policy. Stable visitor/user links
are not anonymous. This work introduces no observability service or vendor call.

## Identity and public events

`POST /api/events` accepts only `schemaVersion: 1`, a UUID4 `eventId`, an allowed
`type`, empty `props: {}` (a `coming_soon_specialty_tapped` event may instead
carry exactly `{"specialty": <id>}` from the fixed coming-soon list, #114), and
an optional UUID4 `interviewId`. It rejects unknown
fields, duplicate JSON keys, non-JSON bodies, query strings, more than 4 KiB, and
wrong origins. It uses the existing signed first-party `mw_vid`/proof cookies,
with Secure, HttpOnly, SameSite=Lax and a one-year lifetime. Unsigned caller IDs
cannot select another visitor. The existing verified session supplies `user_id`;
the public body cannot supply user/visitor identity, timestamps or usage.

| Public type | Scope |
| --- | --- |
| `visit` | Visitor funnel milestone |
| `setup_started` | Visitor funnel milestone |
| `coming_soon_specialty_tapped` | Visitor funnel milestone |
| `coming_soon_viewed` | Visitor funnel milestone |
| `report_viewed` | Authenticated, owned interview |
| `pdf_downloaded` | Authenticated, owned interview; sets the metadata flag |

The existing authentication route observes sign-in attempts and successful
verified identities. Analytics errors do not alter authentication outcomes. Only
UUIDs and the fixed event type enter that observation; credentials remain in the
existing authentication boundary. Successful sign-in links previously anonymous
events for the verified visitor. Existing records for another user are never
reassigned. Public authenticated events also reconcile linkage after an earlier
temporary analytics failure.

Public funnel IDs are deterministic UUID5 values of visitor, user, type and
optional interview. A linked anonymous milestone is reused on sign-in. Retrying
with a new request UUID therefore cannot inflate milestone counts. These are
distinct visitor/user milestones, not a count of every page load or click.
Shared-device users keep separate later milestones. Public IDs cannot overwrite
an existing server event. Per-process SlowAPI limits public ingress to 60 requests
per minute per direct peer, independently of authentication limits; the transient
key is an HMAC using a process-random secret. Proxy headers cannot change it, and
raw peer addresses never enter analytics storage. This limit is not a distributed
rate-limit guarantee; the existing single-process platform boundary still applies.

The browser emits only real API-backed navigation/authentication milestones.
Mock previews and decorative landing interactions emit nothing. The synthetic
setup preview does not emit `setup_started`; the production setup (#114) emits it
once per page load after sign-in and the privacy acknowledgement, and each
coming-soon tap sends its fixed specialty ID. Taps are deduplicated per visitor,
user and specialty, so a repeated tap on the same specialty counts once. Its bounded
memory queue makes one bounded best-effort attempt and never uses browser storage.
Report placeholders do not claim that a report was viewed or downloaded.

## Internal metadata and cumulative semantics

The existing bearer-authenticated, dispatch/job-bound internal routes remain the
only usage/agent event authority. Their existing 16-KiB request bound applies.
Unknown types/props, bool-as-number, nonfinite values, out-of-range values,
unknown error codes and extra strings fail before database writes. Database
CHECKs remain an independent allowlist. Statements have the existing five-second
transaction timeout; errors expose fixed codes without driver diagnostics.

- `EventRequest.count` is cumulative for `(interviewId, jobId, code)`, never a
  delta. A deterministic UUID5 row holds the maximum count seen.
- `UsageRequest` contains cumulative token, STT/TTS-second and agent-minute
  totals since job start. A locked interview row merges each counter by maximum,
  asked IDs by union and report/red-flag booleans by OR. Concurrent, duplicate and
  reordered requests cannot add the same usage again. A new job cannot reuse the
  existing binding. Asked IDs must be a subset of the code-selected draw.
- Token purposes `live`, `setup`, `report` are either a complete four-counter
  object or null (unobserved). Null never erases a known value. Zero means a
  measured zero. Migration `0004_partial_usage` adds this narrow distinction;
  unknown keys and content are still rejected. A downgrade that would lose this
  distinction is refused.
- Timings contain only turn count, median and p90 seconds. A larger turn count
  replaces an earlier summary; equal counts retain the first summary. No raw
  per-turn objects, transcript or provider response enters storage.
- Live model identity is supplied only from the approved agent configuration,
  using the current explicit Anthropic/Haiku model enum, not SDK strings. It
  cannot change within a job. API setup/report model configuration, selected
  IDs and setup choice enums/booleans are projected separately without content.
- API and agent instruction versions are compared after the existing job check.
  A mismatch records the approved `incompatible` code and preserves the existing
  rejection. No new error strings are stored.

The allowance service remains the lifecycle/count/refund authority. Analytics
projects stored lifecycle milestones after trusted progress/end/abort and usage;
it never counts an allowance or authorizes a refund. A historical counted event
can survive a later refund. Dashboard/export work (#45) must use `interviews`
state for current counted/completed/failed totals, including abandonment and
room-finished backstops that can run independently of event delivery.

## Prices and unknown values

`PRICE_TABLE_JSON` is optional and private. It must contain a dated, explicitly
approved table; no built-in vendor price, network lookup or free-tier assumption
is supplied. Fields are:

| Field | Contract |
| --- | --- |
| `schemaVersion`, `asOf`, `currency` | `1`, ISO date, `USD` |
| `models` | At most 32 unique provider/model pairs |
| Model rate fields | `inputUsdPerMillion`, `outputUsdPerMillion`, `cacheReadUsdPerMillion`, `cacheWriteUsdPerMillion` |
| Duration rates | `sttUsdPerHour`, `ttsUsdPerHour`, `agentUsdPerMinute`, each nullable |

Rates are nonnegative finite decimals, at most eight fractional digits. Decimal
strings preserve explicit precision. The estimator uses Decimal arithmetic and
rounds once to eight USD decimal places (half up), matching the existing numeric
column. Cache read/write tokens are billed separately from uncached input.
LiveKit Anthropic prompt totals include cache categories; the agent subtracts
those categories before producing the shared uncached-input counter.

Unconfigured tables, unobserved purposes, missing rates for nonzero measured
usage, unknown model prices and unrepresentable costs produce SQL NULL. An
explicit zero price can produce zero cost. STT/TTS duration rates are configurable
estimates, not claims to reproduce token-based vendor invoices. Plan fees, tiers,
network charges and avatar prices are not inferred. The table's `asOf` identifies
the configured estimate basis, not a live-price verification. Changing the table
re-estimates subsequent cumulative snapshots; historical immutable price-table
archival is not implemented by this schema.

The bound agent emits numeric SDK/coordinator usage after shutdown, before its
HTTP client closes, using existing bounded retries. Setup/report owners do not
yet emit their observed token totals into this path, so those purposes remain
null and whole-interview cost remains unknown. A job crash before final emission
can also leave unknown usage. No durable queue or content recovery is introduced.

## Verification

Synthetic tests cover public identity/origin/body limits, signed visitor linkage,
forged ownership, extra strings, duplicate JSON keys, invalid numbers, concurrent
and reordered usage, model identity, null versus zero, exact arithmetic,
instruction mismatch, migration preservation, and database/log content sentinels.
The default suite uses the existing disposable PostgreSQL fixture and fake
vendor sessions; it requires no vendor credentials. Client tests cover typed
emission, queue bounds and real-versus-preview navigation.

No production migration, merge or deployment is part of this issue. Human review
must assess the draft PR and exact-commit checks before any merge decision.
