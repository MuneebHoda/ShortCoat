# Optional surveys and allowance-used feedback

Issue #36 was explicitly approved by the owner. The missing submission contract
was separately approved and recorded in
[the issue discussion](https://github.com/MuneebHoda/ShortCoat/issues/36#issuecomment-6784715703).
This implements PRD FR-13/48–53 and the existing metadata/analysis contracts,
without changing interview allowance calculations, authentication, privacy holds
or report ownership. No migration or new dependency is required.

## HTTP and persistence

`POST /api/survey` requires the existing authenticated session and same-origin
protection. The bounded JSON request contains `schemaVersion: 1`, a UUIDv4
`submissionId`, a `context`, and only the answers appropriate to that context:

| Context | Interview | Optional fields |
| --- | --- | --- |
| `pre_interview` | Owned interview, not ended/reported | `confidenceBefore` (1–5) |
| `post_report` | Owned interview with server-recorded report delivery | `usefulness`, `realism`, `confidenceAfter` (1–5), `wouldPay`, `priceBand` |
| `coming_soon` | No interview identifier | `wouldPay`, `priceBand` |

`wouldPay` is `yes`, `maybe` or `no`. `priceBand` is `5`, `10`, `15`,
`20_plus` or `wont_pay`. Omitted/null answers remain null, never zero.
User identity and timestamps come from the session/server. Extra keys, free
text, booleans as ratings, malformed UUIDs, duplicate JSON keys, wrong contexts
and out-of-range values are rejected. The exact new route is registered with a
4 KiB request-body bound; all existing bounds, redaction and error controls
remain unchanged. Client requests are additionally bounded at 2 KiB.

`GET /api/survey?context=...&interviewId=...` returns only `schemaVersion`,
`canSubmit` and `nextEligibleAt`; Coming Soon omits `interviewId`. It does not
return saved answers or identity. Responses are uncached. Fixed error codes cover
invalid requests, missing/expired sessions, origin violations, inaccessible
interviews, conflicts, window limits and unavailable dependencies.

Transactions lock the existing user row before checking/inserting survey rows.
This serializes different submission IDs as well as duplicate concurrent retries.
One immutable row is accepted per user/interview/pre-or-post context. Identical
retries with the same ID return `duplicate`; changed payloads or an already-used
context return conflict. A reused ID cannot move between users or interviews.
No separate survey analytics event is invented; existing analytics reads these
approved survey rows directly.

Coming Soon allows a new accepted row exactly 30 days after the most recent
accepted row, using server UTC time. This is a rolling survey window, independent
of free-interview eligibility or grants. Retries do not shift it. Empty responses
and skips create no row and consume no window. Existing pseudonymous,
content-free metadata retention remains unchanged.

## Client integration and ownership

- Coming Soon renders the optional form only for an authenticated session with
  a ready server allowance response of `allowance_unavailable`. Pending/failed
  checks, grants, active interviews and capacity failures are not treated as
  consumed allowance. Existing contact copy and the privacy hold remain intact.
- The default setup start adapter links optional confidence only after receiving
  the server's interview ID. Submission is non-blocking, stays in memory, uses
  the same immutable attempt for retries, and reports failure without blocking
  the interview. Injected development/test factories keep their existing
  interface and do not accidentally acquire real survey network side effects.
- `PostReportSurvey({ interviewId })` is the integration component exported from
  `client/src/surveys`. The owner of #44 should mount it for the validated,
  delivered report's interview ID. It does not receive or persist report content.
  Availability can be rechecked if delivery acknowledgement has not reached the
  server yet.
- #44's branch, report/PDF components, envelope and interfaces are untouched.
  Post-report mounting is demonstrated using synthetic completion fixtures only,
  as authorized by #36. Production report integration remains with #44.
- Form state and uncertain attempts are discarded on target change/unmount.
  Retries freeze submitted values; no answers go into browser storage, telemetry,
  URLs or logs. A status request contains only context and
  the approved interview metadata identifier, not any survey answers.
- Forms use native labelled controls, optional no-answer selections, focus/error
  announcements, explicit skip and server-owned dates. No payment flow or
  new specialty is added.

## Verification

Run the existing README checks. Focused commands:

```sh
uv run --all-packages --locked pytest web/tests/test_surveys.py -q
npm --prefix client run test -- --run src/surveys
npm --prefix client run test:browser -- tests/browser/surveys.spec.ts tests/browser/access.spec.ts
```

Python integration tests use real signed pilot sessions and the repository's
test-owned disposable PostgreSQL fixture. They test ownership, partial/null
answers, invalid payloads, exact microsecond window boundaries, concurrent
requests, immutable retries, paired confidence and content-free errors.
Browser tests use synthetic HTTP responses and a test-only report-completion
fixture, never real applicant/vendor data. Production builds exclude fixtures.
Local browser verification uses the available Chromium executable through an
ignored temporary configuration; tracked Chrome CI configuration is unchanged.
Exact pushed-SHA CI and final observed counts are recorded in the draft PR.

## Read-only pilot dependency assessment

- **#44:** existing `agent/44-ephemeral-report-pdf` / PR #95 owns rendering/PDF.
  Review and complete that work independently; coordinate the optional component
  above without changing its interfaces in this branch.
- **#46:** cross-layer privacy assurance still requires report/PDF implementation
  and vendor/configuration evidence; local survey privacy tests are not its
  completion.
- **#47:** full student-journey coverage depends on #36, #44 and the still-missing
  approved privacy acknowledgement path. Do not make it green with a bypass.
- **#48:** broader deployment remains gated by #46/#47, production-worker,
  schema/promotion decisions and explicit environment authorization. Merged #93
  provides offline packaging only, not release or publishing approval.

`client/ACCESS.md` and `client/src/access/controller.ts` confirm that #30 left
the privacy notice/acknowledgement gate unresolved: no approved final version,
acknowledgement payload, storage lifetime/location, endpoint or readiness flag.
Decision 8 approves pseudonymous indefinite metadata retention, not a finished
notice or acknowledgement mechanism. That hold is preserved here.

### Draft for owner review — not filed or implemented

**Title:** Approve the pilot privacy notice and acknowledgement contract

**Why:** #30 is closed but the normal eligible-student flow must still stop at
the privacy hold; #47 cannot exercise a legitimate complete journey.

**Proposed scope:** review #2/#3's approved wording and verified vendor facts;
obtain owner approval of final copy/version, when re-acknowledgement is required,
minimal acknowledgement metadata, ownership, storage/retention and readiness
rules. Only after those decisions, separately authorize the narrow client/API
implementation and tests. Existing auth algorithms/allowances remain unchanged.

**Acceptance:** accurate disclosed data flows and retention; no unsupported
anonymity/zero-retention claims; versioned owner-approved wording; authenticated,
minimal, retry-safe acknowledgement; server-enforced admission; unavailable or
changed notice fails closed; logout/user isolation and synthetic accessible
journey tests; no applicant content or readable email in acknowledgement records.

**Dependencies:** owner copy/contract approval, #2 decisions and #3's relevant
vendor evidence. Search existing issues again before filing to avoid duplication.

**Prohibited:** invented checkbox/bypass flags, blanket retrospective consent,
extra personal data, provider/credential changes, live tests, publication or merge.

The next existing work to finish is #44's already-open review. The privacy
contract decision can proceed independently with owner approval; #46/#47/#48
still require their own explicit implementation approvals and prerequisites.
