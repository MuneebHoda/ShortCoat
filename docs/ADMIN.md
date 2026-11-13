# Pilot dashboard and tools

Issue #45 implements PRD FR-54–61 and Technical Specification sections 12.1,
16.2 and 17. The owner approved implementation and then explicitly approved a
narrow grant-issuance extension to the existing allowance service. No allowance,
authentication, retention, faculty content or deployment policy changes.

The implementation authorization is recorded in this task's owner chat, including
“Approve the narrow grant-service extension.” At review on 2026-11-10, issue #45
still had its historical backlog wording and no comments. This document does not
substitute for owner review of the allowance changes and exact admin body-boundary
registrations, or provide merge approval. The PR remains draft for that review.

The dashboard is `/admin`. Each API independently revalidates the existing
durable session and current admin allowlist; page visibility grants no access.
Anonymous callers receive 401, authenticated non-admins 403. Missing dependencies
and query failures fail closed with fixed diagnostics. Responses are uncached.

| Route                           | Contract                                                                                       |
| ------------------------------- | ---------------------------------------------------------------------------------------------- |
| `GET /api/admin/metrics`        | Aggregate tables only; schema version 1                                                        |
| `GET /api/admin/export.csv`     | The same aggregate tables, normalized as table/row/column/value                                |
| `POST /api/admin/generate-code` | JSON `{email}`; returns the existing deterministic sign-in code for an invited email only      |
| `POST /api/admin/grant-extra`   | JSON `{email, requestId}`; invited, already-created account only; UUID4 per intentional action |

All routes require same-origin requests under the existing session rules. Tool
bodies are bounded to 2 KiB, reject duplicate/extra fields and never accept
caller-selected admin identity. Codes/emails are used transiently, never returned
in aggregates, stored by the tools, emitted as events, placed in URLs or logged.
Grant rows contain only the existing UUIDs, timestamps and hashed actor metadata.
The browser clears displayed codes on recipient changes, explicit clearing and
departure; it uses no browser storage. CSV string cells with spreadsheet formula
prefixes are apostrophe-escaped, separately from CSV quoting. Numeric cells retain
their numeric values. CSV rows are table-local ordinals, not record identifiers.

## Metric semantics and missing data

`start` and `end` are inclusive ISO UTC dates, at most 366 dates. `specialty` is
optional (`internal-medicine` or `general-surgery`). Unknown/repeated query keys,
invalid dates and invalid specialties are rejected. Each request uses a bounded,
read-only PostgreSQL REPEATABLE READ transaction and explicit metadata columns.
No content or faculty text is queried or exposed. All grouping happens server-side.

- Interview panels use the reservation-date cohort and **current** lifecycle
  state, including refunds, failures and abandonment. Historical events never
  substitute for current counted/completed state. Completion is completed/started;
  average active duration uses terminal starts. Active starts remain in the
  completion denominator. These are cohort statistics, not historical state replay.
- Visitor, sign-in, setup and demand milestones use event dates and ingestion's
  deduplicated milestone semantics. Funnel units are explicit. “Never started”
  means a user signed in during the period with no observed start before its end,
  including starts before the period. Pre-interview milestones have no specialty
  attribution; they become unavailable under a specialty filter. Since #114 a
  coming-soon tap names its specialty from the fixed list, and the
  "Coming-soon specialty demand" table counts taps per specialty; older
  empty-props taps are shown as "unattributed". No later interview is used to
  invent a tap target.
  Busy is a count with no rate denominator, and is unavailable under a specialty
  filter. Coming-soon survey means, sample sizes, willingness and price-band counts
  likewise remain unavailable for a selected specialty, rather than becoming zero.
- Surveys use submission dates and separate context denominators. Optional answers
  remain null, distinct from zero. Confidence requires the same user/interview,
  exactly one pre-interview and one post-report submission, ordered in time with
  both values observed. The pre-survey may precede the selected period. Ambiguous
  duplicates and missing links are excluded and counted explicitly. Collection and
  its deduplication policy remain owned by #36; this feature does not create it.
- Costs are stored USD estimates from #40's explicitly configured price table.
  Known subtotal, known/unknown sample sizes and mean known cost are separate.
  Whole-cohort unit costs stay unknown when any cost is absent. Cost per completed
  interview divides the entire cohort's cost by its completed count. Zero-priced
  measurements remain known zero. No prices are inferred or refreshed here.
- Model comparison groups live/report provider/model pairs. Survey samples require
  one unambiguous post-report submission in the submission period for an interview
  in the reservation cohort. Latency is the median of measured interview medians;
  a pooled turn median cannot be reconstructed from the stored summaries.
- Errors use event dates and cumulative deduplicated counters. Lifecycle errors
  use their end dates, independently of reservation cohorts, only when no matching
  event exists in any period. This global match prevents a delayed event from
  duplicating an earlier lifecycle fallback across adjacent periods. Fallback mode
  counts use reservation dates. Specialty-filtered error tables explicitly mark
  unlinked error coverage unavailable, alongside known interview-linked counts.
  Undelivered-report counts are distinct affected interviews.
- No-data counts are zero; unavailable means, rates and measurements are null.
  Version identifiers and their counts are returned, never instruction text.

## Explicit account and content metadata

`ADMIN_CONTENT_STATUS` is `unknown` (default), `draft` or `reviewed`. It is an owner
declaration, not an automated faculty review. The actual loaded instruction version
is displayed separately; the server does not parse faculty text to infer status.

`ADMIN_PLAN_JSON` is optional and private. It must be populated only from a verified
account readback, not an assumed public tier. Fields:

| Field                      | Meaning                                                     |
| -------------------------- | ----------------------------------------------------------- |
| `verifiedOn`               | ISO date of the owner's account readback, inside the period |
| `periodStart`, `periodEnd` | UTC dates, start inclusive/end exclusive, 1–31 days         |
| `includedAgentMinutes`     | Positive finite decimal allowance for that period           |

With no configured plan all plan values are unknown. This is a project-wide
coverage panel, explicitly independent of dashboard filters. Recorded minutes are
assigned by reservation date, including failed/uncounted interviews. Unmeasured
interviews suppress the fraction; observed minutes at or above 80% still warn.
These are lower-bound app observations, not a complete vendor account meter:
external use and cross-period usage attribution are unavailable. This panel does
not enforce or alter a cost/safety limit. No vendor account is contacted.

## Grant retry semantics

`AllowanceStore.issue_grant` takes the existing transaction advisory lock. The
existing grant UUID primary key is the action's durable request ID. It resolves
the recipient and actor in the existing users table and inserts one grant.
Replays for the same recipient and actor succeed without inserting, even after
consumption or restart. Reusing a key for another actor/recipient is rejected.
The endpoint obtains the actor from the verified session and checks the current
invite policy; it cannot accept an actor from the body. The existing reservation,
funding, consumption, refund, capacity and free-window algorithms are unchanged.

The UI retains the exact key/recipient across pending clicks and ambiguous
failures, locks filters while an outcome is unresolved, and offers “Retry the
same grant.” A confirmed success enables an explicit new action. A definitive
400 rejection permits correcting the recipient. This is per-action idempotency;
a human's new explicit action can intentionally issue another grant. There is no
emailing, invitation, payment or bulk administration feature.

### Owner decision: fixed codes and admin impersonation

FR-60 and the existing deterministic code policy let any admin generate the code
for any invited email, including another admin. An admin holding that code can
sign in as that other account; a grant would then identify the signed-in account's
hash, not prove which human operated it. The owner must review this pilot access
implication before enabling the tool for real accounts. Restricting recipients or
introducing separate admin authentication would change approved auth policy and
requires a separately approved high-risk issue. No such policy change is made here.

## Offline synthetic seed and verification

From the source checkout:

```sh
uv run --all-packages --locked python -m matchwise_web.admin.seed
uv run --all-packages --locked python -m matchwise_web.admin.seed --write-preview
```

The first command prints aggregate JSON. The second regenerates the fixed client
development fixture. It creates no database, reads no application credentials,
accepts no database URL and refuses `APP_ENV` other than `development`. Open
`/admin?mock=1` in Vite development mode to view it. Tools, exports and filters
are disabled in this labeled synthetic preview. The production build removes
the fixture import and checks that its unique version marker is absent.

Tests independently assert counts/costs, partial periods, absent/ambiguous data,
UTC/specialty filters, CSV fields/escaping, permission matrices and content-free
failures. Disposable PostgreSQL tests exercise actual projections, rollback,
concurrent retries, changed recipients/actors and consumed-grant replay.
Vitest/Playwright cover the dashboard and tools, including recipient/code clearing,
retry keys, authorization loss, filtered downloads and mobile overflow.

No dependency, schema migration, live account access or production operation is
added. Existing limitations remain: #36 survey collection is pending, setup/report
token emission and price archival are absent in #40, and actual plan/content review
metadata requires an owner declaration. These missing measurements remain visible.
