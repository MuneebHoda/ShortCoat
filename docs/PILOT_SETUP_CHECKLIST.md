# Pilot setup checklist (voice-only Internal Medicine pilot)

**#147 preparation notice:** the offline v2 section below does not authorize any
environment change or live execution. Historical statements such as “not on main”
in this release checklist must be rechecked against the selected revision and
actual deployed services. Do not treat them as a current readiness audit.

**Who runs this:** Taha, or an operator Taha names. Coding agents never hold these
credentials, never provision accounts and never publish or deploy.
**Authority:** this list is derived from the code at the #48 branch (settings
classes `web/matchwise_web/config.py`, `agent/matchwise_agent/config.py`,
`core/matchwise_core/config.py`; the web allowlist in
`scripts/release/supervisor.py`). It does not authorize any step. Each live
environment, vendor account change, spend and publish needs the owner's explicit
authorization for that environment. Decisions D1 to D6 are in
[decisions](DECISIONS.md#release-and-pilot-operations).

**Evidence rule:** record identifiers, dates, yes/no answers, HTTP status codes
and setting names only. Never record secret values, connection strings, email
addresses, applicant content or screenshots that show any of those. Paste the
evidence into the [release checklist](RELEASE_CHECKLIST.md) section C.

Do every step twice: once for the development environment (`matchwise-dev`
LiveKit project, the Replit development workspace, a development database) and
once for production (`matchwise-prod`, the Reserved VM, a production database).
Never copy a secret value between environments.

## Step 1. Toolchain for the build

The release build refuses any other version (`packaging/toolchain.json`).

- [ ] Python 3.12, uv 0.13.7, Node 24.15.0, npm 11.12.1 on the build's `PATH`.
  Replit's default executables were observed to differ (see
  [staging preparation](STAGING_PREPARATION.md)); install the pinned versions
  using their official installation options, never a pipe-to-shell installer.
- **Readback:** the four version strings from `python3.12 --version`,
  `uv --version`, `node --version` and `npm --version`.

## Step 2. Replit Reserved VM and private access (blocker B5)

- [ ] A **separate** Repl or deployment for production, never the throwaway demo
  and never shared with development.
- [ ] Deployment type **Reserved VM**, **one** instance, no autoscaling (the
  ticket store is in process memory; runbook section 5.6).
- [ ] Build and run commands as in `packaging/replit-staging.toml.example`: the
  run command starts one `uvicorn ... --workers 1` and **never runs migrations**
  (D4).
- [ ] Private deployment access enabled (workspace-only or invite-only, as the
  plan allows; see [Replit development](REPLIT_DEVELOPMENT.md) section 5). The
  app's pilot sign-in is not the platform access boundary.
- [ ] **Owner decision to record:** how invited students pass the private
  deployment boundary (for example, whether each needs a Replit account or
  invitation). If private access would exclude the invited students, stop and
  decide before publishing.
- [ ] From a logged-out browser or a machine with no Replit session, request
  `/`, `/api/health`, `/api/config` and one built asset path. Each must be
  denied or redirected to the platform's sign-in, never served by the app.
- **Readback:** deployment type, instance count, access mode, and the HTTP
  status codes from the anonymous requests.

## Step 3. Secret and setting inventory, by process (names only)

Under D1 the web and the agent are separate processes on separate platforms.
Give each process only its own names. Generate each secret fresh per
environment (for example 32 or more random bytes) directly in the secret store.

### 3a. Web: Replit deployment secrets

The live web profile passes only these names to the web process (the web
allowlist in `scripts/release/supervisor.py`); anything else uses its code
default.

| Name | Kind | Production value or rule |
| --- | --- | --- |
| `DATABASE_URL` | secret | Production PostgreSQL (step 5); never the development database |
| `SESSION_SECRET`, `EMAIL_HASH_SECRET`, `PILOT_CODE_SECRET` | secret | Fresh per environment |
| `PILOT_ALLOWED_EMAILS`, `ADMIN_EMAILS` | secret | Comma-separated invited and admin emails (FR-2) |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | secret | The `matchwise-prod` project; URL must be `wss://` in production |
| `AGENT_SHARED_SECRET` | secret | Same value as the agent's, different per environment |
| `ANTHROPIC_API_KEY` | secret | Required by the web whenever mock mode is off (setup planner) |
| `APP_ENV` | setting | `production` |
| `MOCK_MODE` | setting | `false` |
| `DEV_AUDIO_ENABLED` | setting | `false` |
| `AVATAR_MODE` | setting | `none` |
| `PUBLIC_ORIGIN` | setting | Exact `https://` origin students use, no path or trailing slash |
| `AUTH_MODE` | setting | `code` (the only accepted value outside mock mode) |
| `PILOT_CODE_VERSION` | setting | `1` unless codes must be invalidated |
| `SETUP_PLANNER_ENABLED` | setting | `true` only after the #102 planner acceptance passes; otherwise `false` |
| `LLM_SETUP_PROVIDER`, `LLM_SETUP_MODEL` | setting | `anthropic`, `claude-haiku-5-5` |
| `LIVEKIT_AGENT_NAME`, `LIVEKIT_AGENT_DEPLOYMENT` | setting | Must match the agent's values |
| `MAX_CONCURRENT_INTERVIEWS` | setting | `3` (D5) |
| `SHOW_DOMAIN_SCORES`, `SHOW_WEIGHTED_AVERAGE`, `SHOW_GLOBAL_RATING` | setting | `false`, `true`, `true` (pilot report display, #115) |

Never set on the web: `SONIOX_API_KEY`, `WEB_API_BASE_URL`, `OPENAI_API_KEY`,
`GEMINI_API_KEY`, `BOSTON_HEALTH_AI_*`, `RESEND_API_KEY`.

### 3b. Agent: LiveKit Cloud agent secrets

| Name | Kind | Production value or rule |
| --- | --- | --- |
| `AGENT_SHARED_SECRET` | secret | Same value as the web's |
| `WEB_API_BASE_URL` | secret | The web's exact `https://` origin (production rejects `http` and loopback) |
| `SONIOX_API_KEY` | secret | Production Soniox project |
| `ANTHROPIC_API_KEY` | secret | Production Anthropic workspace |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | secret | Technical Specification 3.2 says LiveKit Cloud sets these for hosted agents; confirm per the LiveKit deploy procedure (#48 follow-up) before relying on it |
| `SONIOX_TTS_VOICE` | secret field | `Adrian` or `Daniel` (the only accepted values) |
| `APP_ENV`, `MOCK_MODE`, `DEV_AUDIO_ENABLED`, `AVATAR_MODE` | setting | `production`, `false`, `false`, `none` |
| `AGENT_RUN_MODE` | setting | `production` (added by #106; not on `main` yet) |
| `LIVEKIT_AGENT_NAME`, `LIVEKIT_AGENT_DEPLOYMENT` | setting | Same as the web's |
| `SONIOX_STT_MODEL`, `SONIOX_TTS_MODEL` | setting | `stt-rt-v6`, `tts-rt-v2` |
| `LLM_LIVE_PROVIDER`, `LLM_LIVE_MODEL` | setting | `anthropic`, `claude-haiku-5-5` |
| `LLM_REPORT_PROVIDER`, `LLM_REPORT_MODEL` | setting | `anthropic`, `claude-sonnet-5-5` |
| `REPORT_DELIVERY_TIMEOUT_SECONDS` | setting | `180` |

Never set on the agent: `DATABASE_URL`, `SESSION_SECRET`, `EMAIL_HASH_SECRET`,
`PILOT_CODE_SECRET`, `PILOT_ALLOWED_EMAILS`, `ADMIN_EMAILS`, avatar keys.
Set agent secrets from a local file that is never committed, as described in the
LiveKit deploy procedure; delete the file afterwards.

- **Readback:** for each process, the list of names present (no values), and a
  yes/no that development and production values differ.

## Step 4. Production safety settings

- [ ] Web and agent both: `APP_ENV=production`, `MOCK_MODE=false`,
  `DEV_AUDIO_ENABLED=false`, `AVATAR_MODE=none`.
- [ ] Web: exact HTTPS `PUBLIC_ORIGIN`; `MAX_CONCURRENT_INTERVIEWS=3`.
- [ ] The web refuses to start with `MOCK_MODE=true` or `DEV_AUDIO_ENABLED=true`
  in production (tested in `web/tests/test_http_security.py` and
  `core/tests/test_shared_config.py`); the live profile also refuses them before
  starting (`scripts/release/run.py`).
- **Readback:** the setting names and values above (they are not secrets), and
  `GET /api/health` returning 200 after deploy.

## Step 5. PostgreSQL and the manual migration (D4)

- [ ] A dedicated production database, separate from development and from the
  demo. Record the provider and region, not the URL.
- [ ] Replit managed schema publishing **off** for this deployment (D4; see
  [Replit's publish database changes documentation](https://docs.replit.com/features/data-and-storage/publish-database-changes)).
- [ ] Run the migration **by hand, only while drained** (no interviews in
  progress; on first setup the database is empty). From the deployment's shell,
  at the reviewed SHA, with `DATABASE_URL` provided by the secret store:

```bash
uv run --all-packages --locked python -B - <<'EOF'
import os
from pydantic import SecretStr
from matchwise_web.db import create_metadata_engine, metadata_transaction, migrate

engine = create_metadata_engine(SecretStr(os.environ["DATABASE_URL"]))
with metadata_transaction(engine) as connection:
    migrate(connection)
print("migration: done")
EOF
```

- [ ] Then the read-only check against the reviewed Alembic head:

```bash
uv run --all-packages --locked python -B - <<'EOF'
import os
from pathlib import Path
from pydantic import SecretStr
from matchwise_web.db import create_metadata_engine
from scripts.release.build import schema_head
from scripts.release.preflight import check_database

head = schema_head(Path.cwd())
engine = create_metadata_engine(SecretStr(os.environ["DATABASE_URL"]))
with engine.connect() as connection:
    check_database(connection, head)
print("schema:", head, "ok")
EOF
```

- **Readback:** the printed `schema: <revision> ok` line and the date. A failure
  prints a fixed code; do not retry by stamping or editing the database.

## Step 6. LiveKit `matchwise-prod`

- [ ] A separate project named `matchwise-prod`; development stays in
  `matchwise-dev`. The project data region is fixed at creation; choose it
  deliberately and record it.
- [ ] Agent observability **off**, session recording **off**, no Egress
  configured, no log drains (FR-66, spec 10.3). The code already passes
  `record=False` per session; this is the account-side control.
- [ ] Plan tier and its hosted-session limit read back (Build: 5 sessions;
  Ship: 20, per public pricing). `MAX_CONCURRENT_INTERVIEWS=3` must not exceed it.
- [ ] Project membership: only the people allowed to deploy.
- **Readback:** project name, data region, agent compute region, the four
  privacy controls as yes/no, plan tier, member count.

## Step 7. Soniox

- [ ] Request, in writing, the concurrent streaming capacity for STT and TTS the
  pilot needs. Until Soniox confirms more in writing, keep
  `MAX_CONCURRENT_INTERVIEWS=3` (D5; the published TTS default is 3).
- [ ] Confirm the account's retention terms for streaming STT and TTS (audio,
  transcripts, TTS input text and generated audio) and the project region.
- **Readback:** request date, Soniox's written answer date and the confirmed
  limits; retention terms as quoted by Soniox (no account identifiers).

## Step 8. Anthropic

- [ ] A production workspace and key, separate from development.
- [ ] A monthly spend cap set to the owner's approved amount.
- [ ] Confirm the organization's retention arrangement (standard commercial
  retention or an approved zero-data-retention agreement) and inference
  geography. Do not describe public eligibility as an active agreement.
- [ ] Read back the workspace's rate-limit tier for `claude-haiku-5-5` and
  `claude-sonnet-5-5`.
- **Readback:** spend cap amount and date set; retention arrangement as stated
  by Anthropic; geography; rate-limit tier.

## Step 9. Privacy notice

- [ ] The final privacy notice matches what each provider receives (Technical
  Specification 10.4) and the retention readbacks from steps 6 to 8. Under D1,
  LiveKit hosts the agent process (applicant context and transcripts in memory)
  and receives the confidential instruction packs in the build; the notice and
  the integration registry must reflect that.
- [ ] Owner approval of the notice text, recorded with date and approver.
- [ ] The production client still shows the privacy hold
  (`client/src/App.tsx`) until a separately approved change implements the
  acknowledgement (runbook blocker B6, item 3).
- **Readback:** notice version or date, approver, approval date.

## Step 10. Evidence summary to paste into the release checklist

| Step | Evidence | Development | Production |
| --- | --- | --- | --- |
| 1 | Tool versions | | |
| 2 | VM type / instances / access mode / anonymous status codes | | |
| 3 | Names present per process; values differ (yes/no) | | |
| 4 | Safety settings; health 200 | | |
| 5 | Schema revision check line; managed publishing off (yes/no) | | |
| 6 | LiveKit project, regions, observability/recording/Egress/log drains off (yes/no), tier | | |
| 7 | Soniox capacity answer and retention terms (dates) | | |
| 8 | Anthropic spend cap, retention arrangement, geography, tier | | |
| 9 | Privacy notice approval (date, approver) | | |

## Issue 147: offline feature-gate preparation

**Documentation/test plan only; no feature gate implemented or enabled here.**
Based on main `d2fdef6`. The #146 policy proposal is present, but its presence or
merge does not approve its wording, implement a distress response or permit v2.

### Inspected selection path

`agent/matchwise_agent/bound_runtime.py` constructs the hosted runtime through
`room_controls.create_bound_runtime()`. That factory constructs the coordinator
without selecting a conversation version. `InterviewCoordinator` defaults to
`v1`; explicit v2 construction is exercised in offline tests. The hosted input
binding checks the resulting version before attaching Director input.

This is not an operational v2 launch switch. Do not invent an environment key or
assume passing a browser/room value selects an authorized engine. A future
approved implementation must define the selection source, trusted authorization,
validation and rollout boundary before adding configuration.

### Proposed implementation/test scope for later approval

Candidate files to review, not permission to change them in this preparation:
`agent/matchwise_agent/config.py`, `bound_runtime.py`, `room_controls.py`, and
their existing tests. Touch shared settings or release allowlists only if the
reviewed design requires them and that scope is approved separately.

| Proposed offline test | Expected contract, subject to approval |
| --- | --- |
| Missing selection / current launch | v1 remains the default |
| Explicit v1 | Existing v1 behavior and one coordinator/state instance |
| Unknown/malformed selection | No silent v2 activation; fixed configuration error or documented v1 fallback |
| Unauthorized v2 (including production without independent approval) | v2 cannot start; no provider fallback or weakened auth |
| Approved synthetic v2 selection | Exactly one v2 coordinator with validated shortlists and correct input binding |
| Untrusted client/room/version metadata | Cannot override trusted selection/authorization |
| Missing prerequisites or invalid shortlists | No partially initialized v2 session, content leak or stray provider call |
| Resume/reconnect | Existing session engine and state remain consistent |
| Rollback to v1 | Future sessions select v1; no mid-session engine mutation |
| Observability | Only a non-content engine/version indicator; no new analytics subsystem |
| Both engines | Existing privacy guards, evidence attribution, cleanup and control tests pass |

The #146/#173 safety work is a recommendation for development and staging, not
a prerequisite (`DECISIONS.md`, 2026-11-23); it is still required before any
real-student pilot or production use. Do not weaken tests, add magic approval
flags or equate an environment variable with human safety authorization.

### Operator preflight after approval — not executed

1. Reconcile the reviewed revision with #138–#146, #139 benchmark evidence and
   report/CV integration; retain #49 as the overarching pilot QA checklist.
2. Before any real-student pilot (recommended, not required, for synthetic
   development runs): obtain recorded #146 decisions, exact messaging,
   contextual concern-to-control design, implementation evidence and human
   safety review.
3. Select one reviewed web/agent revision and verify deployed artifact identities
   and instruction version. GitHub CI or a local checkout alone is insufficient.
4. Confirm private development/restricted staging boundaries and a dedicated
   external staging PostgreSQL database, never demo/production. Use existing
   read-only verification only when separately authorized. Any schema upgrade
   requires explicit migration approval; do not run step 5 merely to prepare v2.
5. Verify required secret **names/presence**, exact approved origin, provider
   workspace/project separation and privacy/retention settings privately.
   Do not reveal values or copy credentials across environments.
6. Review the explicit synthetic v2 selection and rollback procedure. Keep v1
   default and preserve in-flight sessions. Do not change actual configuration
   during checklist preparation.
7. Obtain per-run human authorization for vendor use, spend, duration, operator
   and any outage exercise. Run the v2 addendum in
   [Live Smoke Test](LIVE_SMOKE_TEST.md#8-proposed-v2-acceptance-addendum-147-blocked-pending-prerequisites)
   only after prerequisites pass.
8. Collect sanitized measurements and independent qualitative review. Any
   missing mandatory metric or case is BLOCKED, not a passed pilot.

### Current preparation evidence

| Area | Status established by this change |
| --- | --- |
| Hosted selection | Inspected code defaults to v1; v2 launch contract remains to be approved/implemented |
| Safety | Proposal only; implementation/release prerequisites remain open |
| Runtime/feature tests | Existing tests located; proposed gate matrix above has not been implemented |
| Services / staging schema / credentials | Not inspected or changed by this work |
| Live audio, 15/30-minute runs, concurrency, PDF | NOT RUN; no authorization consumed |
| Latency / quality | No measured result claimed |
| Survey | Deferred; no schema, UI, migration or retention change |
| Release | No deployment, activation or merge authorization; #147 remains open |
