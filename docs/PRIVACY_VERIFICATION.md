# Privacy regression gate (#46)

The owner authorized local implementation on November 11, 2026, with no GitHub
push or PR creation until review with Claude Code and explicit confirmation.
The implementation is on `agent/46-privacy-boundaries`, based on locally available
`origin/main` commit `7149ed6`. The previous #44 checkout and its local changes
are preserved.

## Progress review and implementation

Most individual feature boundaries already existed. #11 covers memory-only
uploads, parser failures and cancellation; #31 composes authenticated setup and
context handoff; #35/#39 cover evaluation and bounded report delivery; #44 covers
report/PDF memory ownership; #40 and #36 restrict analytics and survey metadata.
The new work adds an enforced cross-layer regression set and closes two HTTP
diagnostic leaks. It does not replace those feature tests.

* Access records now contain only an allowlisted HTTP method and numeric status.
  Query removal alone was insufficient: a path, method, address, structured extra
  or cached exception text could contain private content. Unknown record shapes
  are discarded. Route and client-address information are intentionally absent.
  Fixed placeholders preserve Uvicorn's five-field formatter contract; regression
  tests use the actual `AccessFormatter`, not only a generic logging formatter.
* Before response start, unexpected failures still return the existing fixed 500
  response and log only `request_failed`. Exception class names are no longer
  treated as safe metadata. After response start, a cause-free
  `ResponseDeliveryError("response_delivery_failed")` propagates, so the server
  observes lost delivery without logging the private transport exception. Cleanup
  still runs; the existing composed delivery tests retain their state assertions.
  Cancellation remains cancellation, but its message and exception chain are
  sanitized as well.
* The synthetic HTTP-to-interview journey now uses the actual report envelope and
  delivery loop. It exercises a lost ACK/resend, successful ACK, private transport
  failure and cancellation, verifies lease disposal, and prohibits runtime file
  writes. Auth, metadata persistence, providers and media transport in this test
  remain explicit fakes; its sparse evaluator outcome is synthetic.
* The production build scans every output file, including the PDF worker. It
  rejects source maps, server-source file types, secret identifiers, synthetic
  privacy markers, evaluator markers and long matching fragments of the private
  instruction sources. Faculty comparisons occur only in memory; diagnostics
  never include matching text or filenames. Missing source/build inputs fail.
  Synthetic negative tests demonstrate detection before the real build scan.
* The browser negative controls prove that storage, IndexedDB, Cache Storage,
  beacon, fetch, XHR and socket spies actually reject attempted writes. The same
  harness then exercises report preparation cancellation and page-leave cleanup.
  The existing report test still parses the student's explicit PDF download.

The artifact scanner is a regression detector, not proof against arbitrary
encoding or transformation of confidential material. It uses 80-character source
fragments to avoid matching approved public names/metadata. Synthetic projection
tests, server-only loading, API contracts and human review remain necessary.

## CI integration and sanitized results

The existing CI commands discover the changes without workflow edits:

* Root `conftest.py` loads `scripts.privacy_gate`. A normal full pytest invocation
  must collect every listed implemented privacy suite. Skips, expected failures,
  and deselection of critical tests make the run fail. Missing PostgreSQL remains
  an error, never a skip. Explicit file/node targets support focused local runs.
* Critical Python failure reports suppress assertion values, captured output and
  exception details; negative controls verify that deliberate private diagnostic
  canaries do not reach pytest output. Test outcomes remain failures.
* `npm run build` runs the scanner's negative controls and scans the actual Vite
  output. Build rejection messages are fixed strings.
* Playwright uses a content-free reporter: only counts and status are printed;
  skipped/expected failures are failures. Existing trace/video/screenshot settings
  remain off. Its unit tests prove that error payloads are not printed. This
  reporter also requires the access/setup/media/interview/report/privacy suites
  when `CI` is set. Local explicit file targets remain supported. Custom commands
  overriding the reporter are not an independent enforcement boundary.

No new dependency, telemetry destination, persistent content store, vendor access,
retention change or deployment is introduced. The browser PDF is the deliberate
user export, not application persistence. Existing allowlisted pseudonymous
metadata remains permitted. Database assertions use disposable PostgreSQL only.

## Evidence boundaries and remaining acceptance work

| Acceptance area | Evidence / remaining requirement |
| --- | --- |
| Content-free logs, traces and files | New HTTP negative controls and composed report journey; existing parser, setup gateway and upload storage/SQL spies are mandatory in the full gate. |
| Faculty, evaluator and secret isolation | Production asset scan plus existing public config, selection projection and report-envelope tests. Synthetic sources only in test fixtures. |
| Failure, cancellation, retry, departure/logout | Existing parser/setup/App/report lifecycle tests plus real report-delivery integration and browser cancellation/negative controls. |
| Metadata-only database and analytics | Existing strict metadata, analytics and survey suites remain mandatory. Real database verification requires disposable PostgreSQL; mocked HTTP journeys are not substituted for it. |
| Local recording/tracing configuration | Existing actual SDK construction tests require recording/log/transcript/audio/trace controls off and verify no-op tracing. These do not establish account-side provider settings. |
| Provider readback | **Pending; no account access performed.** See the separate evidence requirements below. |
| Full CI-equivalent execution | **Pending on Linux with disposable PostgreSQL.** Local Windows checks and their results are recorded in the review handoff. |

Provider signoff remains distinct from code/configuration tests. Under separately
authorized access, record provider, project/account, environment, observation date,
reviewer and the observed control values without copying credentials or content:

* LiveKit production project identity, recording/observability, session capture,
  Egress and log-drain settings; verify production is separate from synthetic dev.
* Soniox applicable streaming retention/data terms and account/region settings.
* Anthropic applicable organization retention terms, including prompt-cache
  behavior and whether any claimed zero-retention agreement actually applies.
* Boston Health AI terms/settings before enabling the avatar. Audio-only testing
  does not verify this provider.

Use the existing `docs/vendor/` evidence legend: documentation, local execution,
and account readback are different evidence. Do not fill pending fields from
assumptions or infer vendor guarantees from passing tests. Public pilot/privacy
holds and release preflight blockers remain in force. The #44 built PDF worker's
production CSP/WebAssembly incompatibility remains a separately documented
dependency; this issue does not relax CSP.

Issue #46 should remain open until its required Linux/database verification and
authorized provider evidence are complete. No merge or production readiness is
claimed by this local implementation.

## Local review results (November 11, 2026)

Python commands used the existing Python 3.12 virtual environment, with this
worktree's `core`, `web`, `agent` and repository root prepended to `PYTHONPATH`.
Client commands used the existing Node 24.15.0 runtime and installed dependencies.
No dependency versions or lockfiles were changed.

| Command/check | Observed result |
| --- | --- |
| `python -m ruff check core web agent scripts tests conftest.py` | Passed. |
| `python -m ruff format --check core web agent scripts tests conftest.py` | Passed, 239 files. |
| `python -m mypy --platform linux core web agent scripts tests` | Passed, 236 files. |
| `python -m mypy conftest.py` | Passed separately; combining both root and package-local `conftest.py` as explicit mypy targets causes a duplicate-module error. |
| Native Windows mypy command | Four POSIX-symbol errors in unchanged release-supervisor/parser tests (`killpg`, `SIGKILL`, `SIGXCPU`). Linux-target checking above is static verification, not a Linux execution claim. |
| Focused pytest: `tests/test_privacy_gate.py tests/test_privacy_boundaries.py tests/test_interview_flow.py agent/tests/test_report_delivery.py web/tests/test_db_inputs.py web/tests/test_http_security.py -q` | **197 passed.** |
| `python -m pytest --cov --cov-report=term-missing --cov-report=xml` | **Failed: 2315 passed, 58 failed, 343 errors.** No skips. Full run preceded the last additional gate/cancellation tests. |
| `python -m scripts.repo_checks` and `git diff --check` | Passed. |
| `npm run test -- --reporter=dot` | **733 passed** before adding the reporter unit suite. |
| `npm run test -- tests/privacy-reporter.test.ts` | **6 passed.** |
| `npm run typecheck`, `npm run lint`, `npm run build` | Passed. Build includes the scanner negative controls and actual built-asset inspection. Existing large-chunk warnings remain. |
| `npm run test:browser -- privacy.spec.ts report.spec.ts` | **3 passed**, including real synthetic PDF download/parsing and cancellation cleanup. |
| `CI=true npm run test:browser` | **101 passed, zero failed or omitted.** Complete browser suite with mandatory privacy-suite collection enabled. |
| `npm run format:check` | Failed on inherited CRLF checkouts (146 files reported). A read-only in-memory LF check found no non-line-ending formatting defects among tracked client files. Unrelated files were not rewritten. |

The full Python run confirms unavailable disposable PostgreSQL, Windows symlink
privilege failures, missing shell/POSIX process/resource support, and existing
worker/line-ending test failures. The worker-lifecycle and instruction-hash
failures were reproduced in the untouched original checkout (four failures,
one pass). The parser worker imports POSIX `resource`; Windows is not equivalent
to the required Linux runner. WSL is not installed and no Docker/PostgreSQL
server command is available. None of these tests were weakened, skipped or
replaced with SQLite. A complete green Linux run is still required; the failed
Windows run does not establish that every failing case would pass on Linux.

Review all added files as well as the tracked diff. The implementation touches
HTTP diagnostics and their tests, the composed interview test, pytest and browser
reporting gates, build inspection and negative controls, and these verification
notes. No protected specification, faculty content, workflow, authentication,
allowance or report-persistence implementation is changed. The draft PR must
reference #46 and carry these outstanding limitations when the owner authorizes
the first push. It has deliberately not been created yet.
