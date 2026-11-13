# First synthetic audio interview: integration handoff (#114)

This is an operator handoff, not authorization to deploy, change settings,
migrate a shared database or call providers. Inspected 2026-11-13. Use fictional
applicants and documents only. Keep camera feedback off for this first run.

## Integration and source identity

The inspected `main` is `3061ca03ec26a7137ebd027ca1ebc867a5eb9dee`.

| PR | Inspected head | Integration state |
| --- | --- | --- |
| #121 | `af8efaaed6d4b07a0bfd1877734ca5668a72a221` | Merged as `812925ca2ed5000795562a7a66a2aa3bea783add`, an ancestor of main. |
| #119 (#115 report step) | Reconciled at `a13c9d983d546286b45c30f20eef4f02d30b70ef` | Original `5a7c1e3` is the parent of #121's delivery-metrics commit. All four stale conflicts are resolved using the newer main versions; the entire reconciled tree equals main. No additional reporting implementation is needed. |
| #116 (#42 camera) | `0906b71363db7cd0ded1319baf0af1eb61f37447` | Independently reviewed first; this head is already an ancestor of #122. GitHub currently reports no conflict. |
| #122 (#114 journey) | Exact updated SHA and CI linked in the PR verification comment | Includes main and #116; requires independent human review after #116. |

Human integration order: **#116, then #122**. Keep the merged #121 reporting and
delivery collection. #119 is reconciled for review hygiene and has no remaining
source diff against main; a human can close it as superseded. No PR is
merged by this task. Recheck branch heads before integration, since other agents
can update them.

The failed #122 run [43377094731](https://github.com/MuneebHoda/ShortCoat/actions/runs/43377094731)
tested head `a20f702c2bec1e5cdbf8d1517821d3f5e18fc870` against updated main.
Main's #117 added eight full-signature drift cases expecting revision `0005`;
#114 added migration `0006`. The unmutated baseline failed with
`schema_revision_mismatch` before testing drift. The existing correction in
`75e96e23477cccbb8de1c99b71723ed6b4678c3d` updates those expectations to `0006`.
The follow-up adds explicit rejection of stale `0005`. All eight mutations,
strict signature comparison and revision/shape checks remain intact.

**There is no final integrated-main SHA yet.** The tested #122 SHA is recorded in
its verification comment; it is a review candidate, not a merged release. After
human integration, select the resulting full main SHA, obtain exact-SHA green CI
and approval, and use that same SHA for web and agent. If its tree differs from
the reviewed candidate, review and rerun verification. Do not use mutable Replit
editor contents or the old preview revision as release evidence.

On an operator's clean checkout after integration (replace the candidate with
the full SHA from the PR evidence):

```sh
git fetch origin
git checkout --detach origin/main
git status --porcelain                    # must be empty
git rev-parse HEAD                        # record as REVIEWED_SHA
git diff --exit-code REVIEWED_CANDIDATE_SHA HEAD
gh run list --branch main --commit REVIEWED_SHA --workflow CI
```

An empty diff establishes source equality, not human approval or live readiness.
Build clean artifacts with `scripts.release.build --sha REVIEWED_SHA` and stage
the agent with `scripts.release.agent_image stage --sha REVIEWED_SHA`, following
[the release runbook](RELEASE_RUNBOOK.md) and [agent procedure](LIVEKIT_DEPLOY.md).
Record the instruction version/hash and both artifact identifiers. The build
requires Python 3.12, uv 0.13.7, Node 24.15.0 and npm 11.12.1.

## Actual journey and evidence boundaries

The full automated results for the exact candidate are in the PR evidence.
All provider/room tests use explicit fakes. No stage below has been certified
against real development services by this integration task.

| Stage | Existing entry point and dependencies | Automated coverage | Real-service evidence / remaining blocker |
| --- | --- | --- | --- |
| Sign-in | `App.tsx` / `SignInView`; `POST /api/auth/code`, `GET /api/auth/me`; `AuthService`, PostgreSQL, same-origin HTTPS cookie and invited pilot code. | `test_auth_http.py`, `test_auth_security.py`, `App.test.tsx`, production-entry browser journey. | Current Replit origin, invited synthetic account and durable session database need operator verification. |
| Privacy acknowledgement | `/privacy`, `PrivacyNoticeView`; `GET /api/privacy`, `POST /api/privacy/acknowledge`; `PrivacyStore`. Both CV parse and start call `privacy_gate` before content or room creation. | `test_privacy_ack.py`, notice text equality, App and browser gate/reload tests, production notice scan. | Needs schema `0006`, approved version 1 and provider retention readbacks matching its text. |
| Allowance and admission | `GET /api/allowance`, `AllowanceService`; start reserves transactionally; paused/busy/used states have existing distinct outcomes. | Allowance concurrency/integration, admission-pause and E2E-boundary tests. | Confirm admission open and one available allowance for each synthetic account; no ad hoc database edits. |
| Setup | Production `ApplicationShell` mounts `SetupJourney` with `createSetupClient`; Internal Medicine, 15/30 minutes and existing preferences. State remains in memory. | Setup/App tests; production-entry browser journey through device check. | Needs authenticated origin, notice acceptance and current production bundle. |
| Synthetic CV / statement | `POST /api/cv/parse`, then `/api/cv/review`, `/remove`; `CvService`, bounded subprocess PDF/DOCX parser and `build_setup_planner` -> `SetupPlanner` -> Anthropic gateway. | Parser/resource, fake-HTTP planner, provenance/removal and schema-budget tests. | **Blocked for documents:** #102 live acceptance returned 400. Merging #103 did not establish a working planner. No-document setup explicitly avoids the planner; it does not verify the requested CV path. |
| LiveKit interview | Device check -> `createStartClient` -> `POST /api/interview/start`; reviewed setup, reservation, ticket/dispatch; browser microphone transport. Hosted `matchwise_agent.main start` -> `run_bound_session`. Agent fetches ticket-bound context through `/internal/interview-context`. | Start/ownership/bound-runtime/production-worker tests, microphone-only and scripted-room browser journeys. | Current agent deployment, dispatch name, project, internal HTTPS reachability/auth, Soniox STT/TTS, Anthropic live model and retention remain unverified. |
| Evaluation | `LiveReportStep` in `agent/report_pipeline.py`, installed by `bound_runtime.py`; original report evaluator and validators. ITEM concurrency 6, 30 s per ITEM, 60 s SYNTHESIS, absolute evaluation deadline 120 s. | Live-report-step, report-call-limit, evaluation and validation tests (fake model); cancellation, unavailable/refund and score-isolation negatives. | **Schema risk #107:** Synthesis has 18 expanded unions versus repository's documented limit 16. Pinned test exception is not evidence of live acceptance. 4096-token output cap and 40 s median remain live risks. |
| Report delivery | Validated ephemeral envelope through `mw.report`, ACK `mw.reportAck`; `ReportView` and report controller; delivery timeout 180 s. Usage posts only allowed metadata. | Agent delivery, protocol/controller and browser report/failure/retry/cross-student tests. | Real room delivery/ACK not verified. Unavailable is a failure to produce the report; item-only validation fallback is not a complete report. |
| PDF | `ReportView` download -> `createPDFTask` -> isolated `pdf.worker.ts` / `ReportPDF`; bundled fonts, memory-only Blob. Post-report survey is mounted by production App. | PDF rendering/export tests and scripted-room download checks; production bundle fixture/privacy gate. | Real browser download and readable PDF after an actual room still need verification. Leaving/reloading intentionally loses the report. |

The production-entry browser test covers sign-in through setup/device check and
Coming Soon using mocked HTTP responses. Interview through PDF runs in the
development composition with a scripted room. These are useful component and
boundary proofs, **not a full production-build/real-room E2E pass**. This remaining
#114 acceptance gap must be visible to the independent reviewer.

## Non-secret configuration, by process

Use isolated development resources, with production safety settings to exercise
the real composition. Configure through the approved operator workflow only.

| Setting | Replit web | LiveKit hosted agent |
| --- | --- | --- |
| `APP_ENV`, `MOCK_MODE`, `DEV_AUDIO_ENABLED`, `AVATAR_MODE` | `production`, `false`, `false`, `none` | Same |
| `PUBLIC_ORIGIN` | Exact HTTPS development-preview origin, no trailing slash/path | Not used |
| `AUTH_MODE`, `PILOT_CODE_VERSION` | `code`, `1` unless owner invalidates codes | Not used |
| `SETUP_PLANNER_ENABLED` | `false` until separately authorized compatibility acceptance; `true` is required for the CV run | Not used |
| `LLM_SETUP_PROVIDER`, `LLM_SETUP_MODEL` | `anthropic`, `claude-haiku-5-5` | Not used |
| `MAX_CONCURRENT_INTERVIEWS` | `3` (do not increase) | Not used |
| `EYE_TRACKING_ENABLED` | `false` for first audio-only run | Not used |
| `SHOW_DOMAIN_SCORES`, `SHOW_WEIGHTED_AVERAGE`, `SHOW_GLOBAL_RATING` | `false`, `true`, `true` | Not used |
| `LIVEKIT_AGENT_NAME`, `LIVEKIT_AGENT_DEPLOYMENT` | Match the actual hosted dispatch target | Same name; deployment injected by Cloud (empty for reserved production deployment) |
| `AGENT_RUN_MODE` | Not used | `production` (fixed in image) |
| `SONIOX_STT_MODEL`, `SONIOX_TTS_MODEL`, `SONIOX_TTS_VOICE` | Not used | `stt-rt-v6`, `tts-rt-v2`, approved `Adrian` or `Daniel` |
| `LLM_LIVE_PROVIDER`, `LLM_LIVE_MODEL` | Not used | `anthropic`, `claude-haiku-5-5` |
| `LLM_REPORT_PROVIDER`, `LLM_REPORT_MODEL` | Not used | `anthropic`, `claude-sonnet-5-5` |
| `REPORT_DELIVERY_TIMEOUT_SECONDS` | Not used | `180` |

Secret **names only**: web needs `DATABASE_URL`, `SESSION_SECRET`,
`EMAIL_HASH_SECRET`, `PILOT_CODE_SECRET`, `PILOT_ALLOWED_EMAILS`, `ADMIN_EMAILS`,
`AGENT_SHARED_SECRET`, the LiveKit connection credentials and `ANTHROPIC_API_KEY`.
Agent needs `AGENT_SHARED_SECRET`, `WEB_API_BASE_URL` (web's exact HTTPS origin),
`SONIOX_API_KEY`, `ANTHROPIC_API_KEY`; Cloud supplies its LiveKit credentials.
Match the service binding secret across these two development processes. Never
give the database/auth secrets to the agent or speech credentials to the web.
Do not print or copy values into this handoff, shell arguments or PR evidence.

## Schema and platform prerequisites

- Required Alembic head: **`0006_privacy_and_specialty_taps`**, after
  `0005_admission_pause`. It creates acknowledgement metadata and changes the
  fixed-enum specialty-tap constraint. No student content column is introduced.
- Obtain separate authorization for the **named database** and exact pending
  revisions. Pause admission, drain all sessions, and use a direct endpoint with
  DDL privileges and bounded lock/statement timeouts. Alembic is the authority;
  managed schema publishing stays off. Never stamp, auto-migrate at startup or
  downgrade a shared database to get past a check. Downgrade refuses populated
  acknowledgements or specialty taps.
- Follow [NEON_STAGING.md sections 3–4](NEON_STAGING.md#3-read-only-identity-and-schema-check)
  for the existing migration operation and independent disposable-database
  signature. Run the read-only identity/schema command **after separate access
  approval**, using owner-confirmed endpoint/database and the schema reference.
  Match revision, columns, indexes, keys and CHECK definitions. A stale revision
  or reflection difference fails closed and requires investigation.
- The documented owner-confirmed staging resource is project
  `shy-tooth-42922431`, branch `br-weathered-snow-bdei05kd`, endpoint
  `ep-patient-credit-bdp0lv8h`, database `neondb`. Its branch name `production`
  does not make it the application's production database. Reconfirm identity;
  do not follow the older proposed-resource names elsewhere in the guide or
  create duplicate resources.
- Replit: exact reviewed source, pinned toolchain, built `client/dist`, one
  uvicorn process/worker and one instance (tickets/setup are in memory), stable
  HTTPS origin, private access tested for page/API/assets, persistent metadata
  database, memory-only document extraction. No hot reload or rolling web
  restart during a session. Replit's current preview SHA/settings were not read.
- Neon: direct endpoint, Psycopg/libpq compatible with system CA or approved
  explicit CA bundle, `sslmode=verify-full`; cold-start and timeout behavior
  checked by the operator. A local PostgreSQL pass does not prove Neon TLS,
  grants or account identity. No shared database was contacted here.
- LiveKit: matching reviewed agent/web SHA and instruction version; named
  explicit-dispatch target; agent `start` entry point and health `0.0.0.0:8081`;
  agent can reach web internal endpoints despite Replit's private boundary.
  If that boundary blocks service requests, stop for an approved access design;
  do not make the app public as a workaround. Microphone-only publishing,
  observability/recording/training off, no Egress or log drains must be read back.
- The packaged `scripts.release.run --profile staging` **still exits 2** while
  `STAGING_BLOCKERS` is nonempty. This task does not remove those gates. An
  authorized operator must resolve the release evidence and reviewed startup
  path; do not bypass it by silently substituting another launcher.

## Operator acceptance sequence (not executed)

1. Human reviews #116 then #122 and the exact green CI; select and record the
   integrated SHA. Approve the named development environment and rollout.
2. Establish whether the already-approved five-case #102 diagnostic has been
   run; collect only its category/status/duration matrix. No results were found
   in the inspected issue/PR evidence. Do not repeat it or infer new call
   authorization. It is documented in [CV compatibility](CV_PROVIDER_COMPATIBILITY.md).
   A later CV acceptance call needs separate approval. #107's owner comment
   conditionally approves a separate repair if report schemas are rejected;
   this task neither implements it nor invokes the diagnostic.
3. Operator verifies configuration names/presence, vendor region/retention,
   spend/rate limits, private access, agent/web identity and schema as above.
   Complete the existing [pilot checklist](PILOT_SETUP_CHECKLIST.md). Its older
   statements that #106 is unmerged and privacy is still held are superseded by
   the inspected code; they are not extra missing implementations.
4. After explicit migration/deployment/live-test authorization and provider
   compatibility acceptance, build/launch the same integrated SHA on both
   platforms using the reviewed runbooks. No migration in build/run commands.
5. In a fresh browser, sign in with synthetic account A. Direct `/setup` before
   acknowledgement must redirect to notice; direct CV parse/start must refuse
   before acceptance. Accept version 1, reload, confirm no second prompt.
6. Select Internal Medicine, 15 minutes, camera off. Upload a fictional PDF CV
   (test DOCX separately if authorized); review the parsed profile and remove an
   item. A fixed planner error is a blocker, not permission to use a fake profile.
7. Run speaker and local microphone tests. Start once: microphone audio only,
   no camera publishing, Dr. Morgan speaks, synthetic answers transcribe,
   interruption/pause/resume work and the hard stop is enforced.
8. End normally. Record seconds to report, fixed status and ACK yes/no only.
   Require a complete report (not unavailable/item-only fallback), expected
   pilot display and readable downloaded PDF. Verify the optional survey.
   Do not put report text, transcript, audio or CV into evidence or logs.
9. Leaving/reloading cannot recover the report; account B cannot see A's data;
   used allowance reaches Coming Soon. Run early-ending/refund failure cases
   only under the separately approved [live smoke plan](LIVE_SMOKE_TEST.md).

Record: SHA, schema revision, build IDs, stage pass/fail, fixed error category,
HTTP status, timings and yes/no. Abort on content in logs/storage, camera video
published, unauthorized setup/start, wrong-account data, schema mismatch or any
unapproved provider request. Stop after two unsuccessful repairs of one error.

**Still blocking a certified complete CV-to-PDF interview:** human integration
and review, refreshed Replit/agent source and configuration, approved schema
migration/readback, unresolved CV-provider acceptance (#102), report schema
diagnostic/conditional #107 repair, release startup gates and real-service
privacy/compatibility plus full journey evidence. Offline green tests alone do
not clear these gates.
