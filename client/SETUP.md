# Setup and profile review (#33)

The owner approved issue #33 plus narrow review/removal/discard HTTP wrappers,
connection to the existing start client, the visual redesign and a synthetic
local demonstration. Parsing, planning, provenance, authentication, allowance
and interview orchestration continue to use the existing services.

## Local demonstration

```sh
npm run dev --prefix client
```

Open <http://127.0.0.1:5173/?demo=1> and choose **Start synthetic demo**.
Preferences → Documents → Review → Device check → Interview uses the actual
screens and validated HTTP adapters with fixed fictional responses. Use the
sample statement, remove profile items, or skip both documents. Pause, mute,
typed answers and end exercise the existing controller with its fake transport.
Captions and interview events are simulated; there is no recorded speech, spoken
AI response, LiveKit connection, credential requirement or paid vendor call.
Arbitrary uploads and editable statement text are disabled in this demonstration.

This entry is Vite-development-only. Its fixtures and marker are checked absent
from the production build. Neither `?demo=1` nor `?mock=1` enables it in production.
A backend mock flag alone does not activate it or bypass the privacy notice.

## Browser integration

`SetupJourney` owns one memory-only setup controller across preferences,
documents, profile review, device check and interview. The source-approved runtime
specialty is Internal Medicine. All three styles start selected, duration starts
at 15 minutes and confidence is optional. Confidence remains a local reflection;
the current setup/start contracts have no confidence field and none is invented.
Turning program tailoring off drops the name and notes from subsequent payloads.

PDF/DOCX files are limited to 5 MiB each. The statement can instead be pasted
(up to the existing 512-KiB UTF-8 bound). JSON without either document still
creates a configured, session-owned no-profile setup and never calls the planner.
Document failures display fixed errors and support retry or skipping.

Since #114 the production HTTP application mounts this journey with the real
setup client and the default start factory (real start client, LiveKit transport)
once the student is signed in, has an available allowance and has accepted the
current privacy notice ([access](ACCESS.md#privacy-notice-and-acknowledgement-114)).
Only Internal Medicine can be selected; the six coming-soon specialties are
`aria-disabled` buttons whose taps send their fixed ID
(`coming_soon_specialty_tapped`). The documents step shows the PRD CV notice. The
device check adds a speaker tone, a local 10-second microphone level test that is
never published or sent, and phone tips on touch devices. After the report the
optional post-report survey is shown. Mock mode and the static preview stay
local-only and start nothing.

## HTTP contract

All routes authenticate using the existing cookie session and enforce same-origin
requests. Bodies and responses are bounded, errors contain fixed codes/messages,
and responses use no-store headers. Setup IDs remain in POST bodies, not URLs.

| Route                  | Body                                                   | Success                  |
| ---------------------- | ------------------------------------------------------ | ------------------------ |
| `POST /api/cv/parse`   | Existing multipart/JSON documents plus `configuration` | Existing review envelope |
| `POST /api/cv/review`  | `{setupId}`                                            | Existing review envelope |
| `POST /api/cv/remove`  | `{setupId, factIds}`                                   | Updated review envelope  |
| `POST /api/cv/discard` | `{setupId}`                                            | 204                      |

The operation bodies reject unknown/duplicate fields, noncanonical UUIDs and
malformed fact IDs. Review/remove cannot access another session's setup.
Discard is idempotent and atomically matches both session and ID; it cannot erase
a newer reservation or close a claimed interview lease.

The envelope includes only `setupId`, `cvProfile`, removable `facts`,
`removedFactIds` and extraction outcomes. It excludes original documents,
interview questions, red flags, inferred context, prompts and question banks.
Fact IDs are stable; display paths are refreshed after array removals.

## Ownership and handoff

New configuration or document selection invalidates prepared state. Requests
have bounded deadlines and cancellation; late completions cannot restore an old
review and any returned stale setup ID is discarded. Removals are serialized.
An uncertain removal blocks start until a successful review refresh. There is
no client-side recreation of provenance or derived questions.

Removing a fact suppresses it and dependent live fields on the server. The review
explains that the evaluator may still receive the original documents. Going back
without replacing inputs keeps server-confirmed removals. The final start payload
contains only the existing configuration fields and setup ID; the backend claims
the final filtered snapshot. Original uploads never enter the browser response.

Logout, expiry, abandonment and route departure clear owned UI state and dispose
prepared interview resources. Explicit discard clears the known server setup;
client disconnects are not a guarantee of immediate server deletion. The existing
absolute 30-minute setup TTL and logout cleanup remain the safety boundary, and
reads/removals never renew that lifetime. Disposed interview controllers cannot
be reused through browser Back/Forward.

## Verification

Unit, authenticated Python HTTP/store/handoff and synthetic browser tests cover
upload combinations, validation, cancellation, replacement races, ownership,
expiry, removal, back navigation, start and cleanup. Privacy assertions cover
browser persistence, logs and network destinations. Existing media tests continue
to enforce microphone-only publication and local camera isolation.

Run the commands in [README Checks](../README.md#checks). The draft PR records
observed local results and the GitHub Actions run for its exact pushed commit.
Live vendor calls, Safari session-cookie behavior and public privacy approval are
not established by these synthetic tests.

Observed local verification on 2026-11-06: full Python pytest/coverage **2,045
passed** (87% coverage); client **443 unit tests** (90.48% statements, 93.25%
lines) and **56 Chrome browser tests** passed. Ruff, mypy, formatting, TypeScript,
ESLint, production fixture exclusion, repository governance, locked dependency
audits, Gitleaks and offline Zizmor passed. Existing large-bundle and Python
warnings remain. Final screenshot/focus checks also exercise the enlarged mobile
profile layout. GitHub Actions evidence for the pushed commit is recorded in the
PR/human handoff separately; these numbers are local results.
