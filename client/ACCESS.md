# Pilot access experience (#30)

The landing, invited-email/personal-code form, session lifecycle and allowance
views use the existing #9/#10 services. This is a partial implementation of #30:
privacy acknowledgement and onward pilot setup remain blocked.

Issue #70 replaces the static landing with a public, local-only fictional studio.
Its primary action explores that sample; pilot sign-in remains a secondary link.
It adds no authentication, consent, capture or persistence operation. See the
[landing design and behaviour](design-system/shortcoat/pages/landing.md).

## Privacy contract is unavailable

The owner confirmed on 2026-11-05 that no final privacy notice or acknowledgement
contract has been approved outside the repository. PRD §6 steps 1–4 contains
provisional wording; its anonymous-usage claim is superseded by OPEN_DECISIONS
decision 8's pseudonymous, content-free metadata policy. Technical Specification
§10.4 and issue #49 still require provider/account evidence and an approved
accurate notice.

There is no approved notice version, acknowledgement payload, storage location
or API. `PublicConfig` also has no privacy-readiness flag. The client therefore
does not implement an acknowledgement checkbox, consent record, invented endpoint
or bypass flag. `/privacy` explains the hold and offers no pilot continuation.
It is a status screen, not a substitute privacy notice. No public pilot or real
interview-start integration is enabled by this work.

The existing #7 synthetic setup preview is a separate public exploration path.
It transfers no choices to pilot setup and invokes no interview service. Its
selectable General Surgery option does not alter runtime availability.

## Existing API boundaries

| Operation       | Fixed endpoint          | Valid success                                               |
| --------------- | ----------------------- | ----------------------------------------------------------- |
| Restore session | `GET /api/auth/me`      | `authenticated: true`, `isAdmin: boolean`; 401 is anonymous |
| Sign in         | `POST /api/auth/code`   | Same session flags; request has only email and code         |
| Sign out        | `POST /api/auth/logout` | Both flags false; cookie handling stays with the server     |
| Read allowance  | `GET /api/allowance`    | `canStart`, `reason`, `nextFreeAt`, `hasGrant`              |

`access/api.ts` validates the exact bounded responses and uses fixed same-origin
paths, `credentials: same-origin`, `cache: no-store` and `redirect: error`.
The existing Secure, HttpOnly, SameSite=Lax cookie remains browser/server-owned;
no token, expiry time or readable identity is invented in client state.
Error bodies are discarded; UI diagnostics come from fixed local messages.
The server deliberately returns one error for invalid and uninvited credentials.
429 has no verified retry timestamp, so the UI provides no reset countdown.

## State, routing and cleanup

`access/controller.ts` owns only in-memory session flags, allowance metadata,
fixed error codes and lifecycle state. Sign-in inputs are component-owned and
clear when a request is submitted, when their view unmounts and when the session
lifecycle changes. Nothing is written to browser storage, URLs, analytics or logs.
This drops owned references; JavaScript cannot promise physical memory zeroization.

The client never calculates eligibility from the clock or `nextFreeAt`. After
sign-in, `allowance_unavailable` routes to Coming Soon; capacity/active-session
responses remain distinct busy states. Eligible, busy and failed allowance checks
lead to the privacy notice (#114), which shows the allowance status under it. An
unavailable check is not presented as a used interview.
No survey, payment or grant operation is added. Untrusted return-URL parameters
are not used; existing explicit development configuration selection is preserved.

Session checks happen on initial loading and when an authenticated window regains
focus/visibility. A valid recheck preserves the current practice view. A server
401 clears local state and requests sign-in; an unverifiable session fails closed.
The API exposes no session identity for comparing different valid cookies, so this
client does not claim cross-account content ownership; later content APIs must
retain their existing server ownership checks. No client
expiry countdown is fabricated. Each operation has a 15-second UI request budget;
restore/sign-in and its allowance read share that budget. There are no automatic
credential retries. Replaced requests are aborted and stale results cannot restore
an old session or allowance.

Sign-out clears the mounted practice view immediately, then uses the existing
logout endpoint. If a sign-in request is already dispatched, its bounded response
settles before logout is sent, preserving cookie-header order. That case can take
up to two request budgets. Logout failure remains explicitly unconfirmed and can
be retried; it is never labelled confirmed durable revocation. The existing
interview controller is disposed and later lifecycles get a fresh controller.
A visible Cancel sign-in action uses this same ordered cleanup while authentication
is pending; it does not create a second cancellation or session mechanism.

## Design and verification

The installed `ui-ux-pro-max` workflow used `medical education pilot onboarding`
with `--design-system`, `accessible authentication password managers` with
`--domain ux`, and `async state cleanup` with `--stack react`. The relevant
Accessible & Ethical guidance extends [#7's design foundation](design-system/shortcoat/MASTER.md):
system sans-serif, white/slate surfaces, restrained blue actions, compact
layout and native form controls, updated by the approved #33 redesign. Generated marketing badges,
remote fonts and institutional proof were not applicable and were omitted.

Scoped CSS supplies 120-ms press feedback, 180-ms input/selection transitions and
280-ms entrance/state reveals. Reduced motion disables all access-page animation
and transitions; forced colors retains explicit input focus. Password managers,
paste, keyboard navigation and a show/hide-code control remain available.

API, controller, view and actual-App browser tests use synthetic credentials and
mock HTTP responses. They cover auth failures, expiry, logout ordering, privacy
blocking, allowance outcomes and content-free browser boundaries. The draft PR
records exact local commands, results, screenshots and separate CI evidence.

| Screen         | Desktop                                                                   | Mobile                                                                   |
| -------------- | ------------------------------------------------------------------------- | ------------------------------------------------------------------------ |
| Landing        | [Image](design-system/shortcoat/access/access-landing-desktop.png)        | [Image](design-system/shortcoat/access/access-landing-mobile.png)        |
| Sign-in        | [Image](design-system/shortcoat/access/access-sign-in-desktop.png)        | [Image](design-system/shortcoat/access/access-sign-in-mobile.png)        |
| Privacy notice | [Image](design-system/shortcoat/access/access-privacy-notice-desktop.png) | [Image](design-system/shortcoat/access/access-privacy-notice-mobile.png) |
| Used allowance | [Image](design-system/shortcoat/access/access-allowance-used-desktop.png) | [Image](design-system/shortcoat/access/access-allowance-used-mobile.png) |

Additional captures show [busy capacity](design-system/shortcoat/access/access-allowance-busy-desktop.png)
and an [unavailable allowance check](design-system/shortcoat/access/access-allowance-failure-desktop.png).
All images contain only synthetic public configuration and empty credential fields.

Observed locally on 2026-11-05: 371 unit tests and 50 browser tests passed;
TypeScript, ESLint, formatting, production build/fixture exclusion, repository
governance and the npm dependency audit passed. Unit coverage was 90.25%
statements and 92.89% lines. No dependency or lockfile changed. The existing
application bundle-size warning remains. This does not establish live vendor
readiness or approve the missing privacy contract.
The first Linux CI run exposed a startup race in the existing setup privacy
fixture. It now waits for the initial session response before monitoring form
interactions; the strict zero-request assertion and all storage/media checks
remain. The complete 371-unit/50-browser suite passed again after that correction.

Completion requires approved notice wording plus its version and permitted
acknowledgement contract. Those decisions must be supplied through the existing
privacy/readiness work; this client-only issue does not authorize a backend change.

## Privacy notice and acknowledgement (#114)

`/privacy` renders the owner-approved notice version 1 word for word
(`src/access/privacy-notice.ts`, compared by a test with
[`docs/PRIVACY_NOTICE.md`](../docs/PRIVACY_NOTICE.md) and checked again in the
production bundle). Signed out, it offers sign-in only. Signed in, the student
ticks "I understand how ShortCoat handles my information." and continues; the
client sends only `{"schemaVersion": 1, "noticeVersion": 1}` to
`POST /api/privacy/acknowledge`. The server stores the account, version and time,
once per version, and refuses setup creation and interview start until the
current version is accepted. Nothing about the acknowledgement is kept in
browser storage. In the production app every `/setup*` and `/interview` route
waits for the session check, then sends a signed-out visitor to sign-in, a used
allowance to Coming Soon, and an unacknowledged account to the notice. Mock-mode
and development previews keep their local, start-nothing behaviour.
