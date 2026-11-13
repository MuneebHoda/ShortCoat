# Synthetic end-to-end journey and browser failure suite (#47)

The owner initially authorized local implementation of issue #47 on November 11,
2026, and subsequently asked Codex to pick up Claude Code's work and push it.
This authorizes publishing the branch and draft PR, not merge or deployment.
The GitHub backlog label has not been changed. The work is on
`agent/47-e2e-journey-suite`, originally based on `7149ed6` and now rebased onto
`origin/main` commit `abed8e9`, including merged #46 and #97. The existing #44
checkout and its local changes are untouched.

The suite adds tests and test harnesses only. It changes no product behavior,
dependency, lockfile, workflow, specification or faculty content.

## What runs

### Browser journey (`client/tests/browser/e2e-journey.spec.ts`)

Fourteen Playwright tests drive the actual React application in headless Chrome.
Real components: the App shell and routes, sign-in, the privacy notice, Coming Soon and
survey views, the setup journey and controller, the device check and interview
views, the interview and report controllers, the config, pilot, setup, start,
analytics, survey and report-event HTTP clients, the microphone controller with
Chromium's native fake capture device, and the report view with its PDF worker.

Only two parts are synthetic:

* `client/tests/fixtures/e2e-api.ts` is a disposable stand-in for the web API. It
  runs in the Playwright process, so its state survives reloads and is shared by
  every tab, like a server. It implements only the documented browser contracts
  the real clients call, issues an HttpOnly session cookie, binds setups to the
  issuing session and records request metadata (path, method, top-level keys,
  identifiers), never request content. Unknown requests are aborted and fail the
  test. Request bodies are scanned for private synthetic markers.
* `client/tests/browser/e2e-room.ts` stands in for the LiveKit room and the agent
  behind it. It speaks only the public `mw.status`, `mw.error`, `lk.transcription`,
  `mw.report` and control contracts, publishes a status heartbeat like the agent,
  and lets each test script interviewer speech, interruptions, reconnects,
  provider errors, endings and report deliveries. Speech, model and avatar
  providers run agent-side and are never loaded in the browser.

`client/tests/browser/e2e-harness.tsx` mounts the App through the existing
development composition point (`developmentJourney`, also used by the setup demo)
for the room journeys, because the production composition's start client hands
off to a real LiveKit room. Since #114 the first test uses the unmodified
production entry for sign-in, the privacy notice (refused before acceptance, kept
across reloads, accepted once), a counted coming-soon tap and setup through the
device check with every real HTTP client, stopping before Start. `e2e-boundary.ts` is imported first and installs browser
tripwires for storage, IndexedDB, Cache Storage, beacons, peer connections,
recording, screen capture, camera capture and sockets. The only socket allowed is
the Vite dev server's own `vite-hmr` client, which development CSS modules load;
production has no such client. The spec serves the harness document at real
application paths, so reloads and new tabs behave like the deployed router. Sign-in
and Coming Soon use the unmodified production entry (`index.html`, `main.tsx`).

Every test also asserts, through shared fixtures, that no request left the local
origin, no unexpected API call occurred, no private marker reached an API body or
the console, and that browser storage stayed empty.
The network/console observer is an automatic Playwright fixture. Merely declaring
it without requesting it would leave its assertions inactive; the handoff review
corrected that wiring. External HTTP(S) requests are aborted before transmission
and still recorded as violations.

### Composed Python boundaries (`tests/test_e2e_boundaries.py`)

Five tests compose real pilot-code sign-in and sessions, PostgreSQL allowance
accounting (disposable fixture), the #31 interview service and routes, the agent
web client, coordinator and `InterviewRuntime`. LiveKit dispatch and transport,
model and speech providers, clocks and the metadata sink are the existing explicit
fakes. Existing suites prove each boundary separately; these prove the agent's own
lifecycle posts drive real accounting:

* A student end, a repeated end, the browser's `client-end` and a late conflicting
  error End leave one counted `ended_early` interview; a new start is refused.
* Three failed model attempts end the interview with the fixed `provider_error`
  message, post a technical End and refund the counted interview.
* Unavailable or unknown specialties are rejected with `400 invalid_message` before
  any reservation or dispatch; another student cannot `client-end` the first
  student's interview and keeps an independent allowance.

### Supporting changes

* `client/tests/browser/accessibility.ts`: the agreed in-repository checks.
* `client/vite.config.ts`: adds `e2e.html` to the existing media-test list whose
  injected Vite client script is removed.
* `client/scripts/check-production-build.mjs`: fails the build if the harness
  marker or the synthetic room URL reaches production output. The build passes.
* The merged #46 pytest and browser gates now require both new suites. Browser
  gate tests also assert that the new journey is named when omitted.
* The Python journey owns its HTTP client through late terminal retries and
  cleans up all runtimes and clients on exit. Its terminal wait uses the actual
  `ended_early` database state rather than comparing against nonexistent `active`.

## Acceptance criteria evidence

| AC | Status | Evidence |
| --- | --- | --- |
| 1. Journey through real components | **Partial** | Sign-in with validation, wrong code and success reaches the privacy notice; acceptance (#114) leads through the production setup to the device check; a used allowance reaches Coming Soon and submits feedback once, and the server-owned window survives reload. Setup, CV item removal, device check, microphone interview, controls, end, report, ACK and PDF run in one keyboard-only test; the PDF is downloaded and parsed. **Not covered:** a single production-entry run through a room, because the production start client connects to LiveKit (the scripted room needs the development composition); the post-report survey is covered in Vitest (`views.test.tsx`). |
| 2. Failure paths | **Done in the browser; Python composition pending CI** | Denied Chromium microphone with typed fallback; interrupted speech shows only spoken words and rejects late, stale, control-text and forged captions; pause/resume only on confirmed status, lost ACK, agent pause limit; reconnect cycles, stale-status rejection, 15-second freshness bound, disconnect, agent's disconnect bound with no report; unverifiable connection stops the microphone; provider errors show only fixed text and end without a report; duplicate endings and resent reports; invalid and misbound reports never acknowledged; no client report deadline until the agent leaves; reload, reopened tab and `pagehide` cannot recover a report. |
| 3. Cross-boundary invariants | **Partial** | Exactly one microphone publication and audio-only capture; one start per interview with exact start keys; same-browser sign-out and second sign-in share no setup, interview or report; disabled unavailable specialties and a start client that refuses them before network; busy start returns 503 without media. Python composition adds real accounting, refund, cross-user `client-end` and HTTP specialty rejection (needs Linux CI with PostgreSQL). **Blocked:** optional camera in the App journey (B4). |
| 4. Accessibility | **Done (automated scope)** | Keyboard-only setup through PDF download; every visible control has an accessible name on each main screen; caption defaults; announced validation (`role="alert"`, `aria-invalid`, focus); readable key states (`aria-pressed`, state names, WCAG text contrast at least 4.5:1 in each state). These checks do not replace assistive-technology or device QA (#49). |
| 5. CI constraints | **Partial** | No vendor credentials, outside traffic or real content; bounded runtime; trace, video and screenshots stay off and the new spec attaches nothing. The merged #46 gates require the new suites and reject skips/omissions. Chrome only (see CI section). |
| 6. Deterministic protocol tests | **Done** | Scripted room, fake clocks (`page.clock`, agent `FakeClock`) and fake providers only. No latency or device measurements; those belong to #49. |

Agent-side behavior the browser only renders is proven by existing suites, for
example interruption accounting (`agent/tests/test_live_speech.py`,
`test_state_*`), disconnect and pause bounds (`test_room_controls.py`,
`test_state_timing.py`) and report delivery bounds (`test_report_delivery.py`).

## Deliberate failure injection

Each regression below was applied temporarily to product code, the named test was
run, and the file was restored with `git checkout`. Every one failed as required.

| Injected regression | Detecting test | Result |
| --- | --- | --- |
| Microphone published as a camera source | interrupted speech (microphone-only check) | Failed |
| Caption de-duplication removed | interrupted speech | Failed |
| Student's own captions on by default | keyboard-only journey | Failed |
| Invalid report acknowledged | invalid report | Failed |
| Report written to `sessionStorage` | invalid report | Failed |
| Start client accepts any specialty | unavailable specialties | Failed |

## Blocked items and missing prerequisites

These are recorded rather than worked around. No bypass, flag or product change
was added.

* **B1. Privacy notice and acknowledgement contract.** Resolved by #114: the
  production entry continues from sign-in through the notice to setup and the
  device check. Room journeys still start from a seeded synthetic session in the
  development composition, because the production start client connects to a
  real LiveKit room.
* **B2. Post-report survey is not mounted.** Resolved by #114: the production
  journey shows `PostReportSurvey` under the report (Vitest coverage).
* **B3. Live report composition.** Production never injects a report consumer, so
  the evaluator (#35) is not connected to delivery (#39) in a live worker
  (`docs/REPORT_DELIVERY.md`, "Not yet wired"). Browser reports arrive through
  the scripted room.
* **B4. Camera opt-in is not part of the App journey.** The setup flow has no camera
  toggle (#42 is not a listed dependency). The harness proves no video capture is
  requested; opted-in camera isolation stays proven at the media layer
  (`client/tests/browser/media.spec.ts`).
* **B5 resolved on the updated baseline.** The scoped PDF-worker CSP fix (#97,
  PR #98) is merged into `abed8e9`. These journey tests still run on Vite; they
  do not replace #97's production-policy verification or device QA.
* **B6. Avatar provider.** Boston Health AI (#41) is not integrated; only
  `AVATAR_MODE=none` exists, so there is no avatar to fake.

Observation for the owner (not changed here): after a permanent connection loss
the browser stays in a non-active "Reconnecting" or "Waiting for a fresh interview
status" state with controls disabled and the microphone released by the media
layer. It shows no terminal message; the two-minute bound is enforced by the agent.
Whether the browser needs its own terminal state is a product decision.

## CI integration

The existing commands discover everything; no workflow change is required for the
current Chrome job:

* `npm run test:coverage` runs Playwright from `client/tests/browser`, which picks up
  `e2e-journey.spec.ts`. `forbidOnly` and zero retries are unchanged.
* `pytest` discovers `tests/test_e2e_boundaries.py`. Without PostgreSQL its fixture
  raises "Disposable PostgreSQL required ... Tests cannot use SQLite or skip."
* Failure output names the failing test and shows assertion messages, which
  contain synthetic data only. CI uploads no test artifacts.

The #46 integration is included: `e2e-journey.spec.ts` is in the privacy
reporter's `REQUIRED_SPECS`, and `tests/test_e2e_boundaries.py` is in the pytest
gate's mandatory suites. Skips, expected failures and omissions fail CI; pytest
also rejects deselection of critical tests. Under `CI=true`, run the complete
browser suite; intentionally selecting only the journey spec fails the mandatory
suite gate. Focused local runs without `CI` remain supported.

### Proposed browser matrix change (not applied; protected path)

The current job runs installed Chrome only. A cross-engine matrix needs Playwright's
own Firefox and WebKit builds, which requires changing `.github/workflows/ci.yml`,
a protected path. Proposal for a separate high-risk issue with owner review:

```yaml
      - run: npx playwright install --with-deps firefox webkit
```

plus `firefox` and `webkit` projects in `client/playwright.config.ts` limited to
the journey spec, with each engine's own fake-media settings. Expected cost is
roughly 40 to 60 seconds per engine. Edge was not added: it is also Chromium and
would add runtime without new engine coverage.

## Fresh-checkout reproduction

```sh
git clone --branch agent/47-e2e-journey-suite <repository> shortcoat-47
cd shortcoat-47/client
npm ci --ignore-scripts
CI=true npm run test:browser
cd ..
uv sync --all-packages --group dev --locked
uv run --all-packages --locked pytest tests/test_e2e_boundaries.py
```

The Python command needs PostgreSQL server binaries or Docker for the disposable
fixture.

## Local verification (Windows, November 11, 2026)

Python commands used the worktree's `.venv`, created with
`uv sync --all-packages --group dev --locked` (Python 3.12), run as
`python -m <tool>` with the CI arguments. Client commands used Node 24.15.0 after
`npm ci --ignore-scripts`. No dependency or lockfile changed. Linux CI is the final
authority.

| Command/check | Observed result |
| --- | --- |
| `ruff check core web agent scripts tests` | Passed. |
| `ruff format --check core web agent scripts tests` | Passed, 236 files. |
| `mypy --platform linux core web agent scripts tests` | Passed, 234 source files. |
| `pytest --cov --cov-report=term-missing --cov-report=xml` | **2298 passed, 59 failed, 348 errors, 0 skipped.** The 5 new tests error at setup because no PostgreSQL is installed ("Tests cannot use SQLite or skip"). The other 343 errors are existing PostgreSQL-backed suites. The 59 failures are existing Windows limits (symlink privileges, POSIX process/resource APIs, the shell tool installer, line endings, parser worker). No Python product or existing test file differs from `origin/main`. |
| Isolated rerun of three of those failures | The LLM gateway deadline test passed alone (it was load-sensitive while Vitest ran concurrently); the report gateway deadline and shell installer tests also fail alone. |
| `tests/test_e2e_boundaries.py` agent mechanics, dry run against the in-memory allowance fake (scratch script, not committed) | Progress passed 300 seconds, a second end returned `ended`, three model failures ended with `provider_error` and an `error` End. PostgreSQL accounting itself was not executed. |
| `python -m scripts.repo_checks`, `git diff --check` | Passed. |
| `npm run typecheck`, `npm run lint`, `npm run build` | Passed. The existing large-chunk warning remains; no harness marker in `dist`. |
| `npm run format:check` | Failed on the CRLF checkout (149 files, `core.autocrlf=true`). `npx prettier --check --end-of-line auto .` passes for every client file. |
| `npx vitest run --coverage` | **733 passed** (37 files). |
| `CI=true npm run test:browser` | **114 passed** in 5.0 minutes, none failed, flaky or skipped. Baseline before this work: 100 passed in 3.1 minutes on the same machine. |
| `npx playwright test tests/browser/e2e-journey.spec.ts --repeat-each=3` | **42 passed** (about 40 seconds per run). |
| Fresh clone of the branch, `npm ci --ignore-scripts`, `CI=true npx playwright test tests/browser/e2e-journey.spec.ts` | **14 passed** in 1.4 minutes, including first-run Vite dependency optimization. |
| Deliberate failure injection (table above) | 6 of 6 regressions detected; product files restored. |

The Python fresh-checkout command was not reproduced: this machine has no
PostgreSQL server or Docker, and the fixture correctly refuses to substitute or skip.

## Remaining work

* B3, B4 and B6 above, each owned by its own issue or owner decision; B1, B2 and
  B5 are resolved.
* A green Linux CI run with disposable PostgreSQL for `tests/test_e2e_boundaries.py`.
* The browser matrix workflow change, if separately approved. The #46 follow-ups
  are included in this branch.
* Device, assistive-technology and real-provider measurements in #49.

Issue #47 should remain open and the PR should remain a draft until the blocked
items are resolved and the composed Python tests pass in CI. The historical
local results above describe Claude Code's pre-rebase run; follow-up verification
of the updated branch is recorded below.

## Codex handoff verification

After the owner's request to push, the four unpublished Claude Code commits were
rebased onto `abed8e9` without conflicts. Follow-up changes register both suites
with the merged privacy gates, make the browser observer automatic, block
external HTTP requests, and tighten the Python fixture's resource ownership and
terminal-state assertion. No workflow or product code was changed.

Python lint and formatting passed, Linux-target mypy passed for 237 source files,
and all nine privacy-gate tests passed. Client type checking, ESLint, all six
privacy-reporter unit tests, and the production build (including its synthetic
leak negative controls) passed. Repository checks and patch whitespace checks
also passed.

The five composed Python tests were rerun and all failed at fixture setup with
the explicit missing-disposable-PostgreSQL error. They were not skipped or
substituted with an in-memory database. Their database and late-terminal-retry
assertions remain unverified until the Linux/PostgreSQL run.

`CI=true npm run test:browser` passed all **115 tests** on the rebased branch,
with no failures or skips. That full run began before the automatic-observer
correction. After correcting the observer, a temporary
`SYNTHETIC_PRIVATE_OBSERVER_PROBE` console message in the test hook caused the
sign-in test to fail specifically at the observer's leak assertion. The source
was restored in a `finally` block, and the final
`npm run test:browser -- tests/browser/e2e-journey.spec.ts` run passed all
**14 journey tests** in 53.1 seconds. No deliberate fault remains in the branch.
