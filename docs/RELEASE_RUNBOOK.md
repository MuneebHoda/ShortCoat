# Release runbook: coordinated web and agent releases (#48)

**Status: not release-ready. Nothing in this document authorizes a deployment.**
Owner approval to implement #48 was relayed to the coding agent on 2026-11-11.
On 2026-11-12 the owner (Taha Nasim) recorded decisions D1 to D6 in
[decisions](DECISIONS.md#release-and-pilot-operations): hosting Option A,
Internal Medicine only, the release and rollback order (OD-11), Alembic as the
only schema authority, a pilot concurrency of 3 and the refund rule. Those
decisions do not authorize publication, staging provisioning, account or plan
changes, spending, migrations against a shared database, or access to
production secrets. Each of those still needs explicit owner authorization for
the named environment. Pilot QA and the release signoff belong to #49.

This runbook builds on the offline packaging from #93
([staging preparation](STAGING_PREPARATION.md)) and the Replit governance from
#91 ([Replit development](REPLIT_DEVELOPMENT.md)). It does not repeat their
detail. The per-release record and evidence links are in the
[release checklist](RELEASE_CHECKLIST.md). Provisioning steps are in the
[pilot setup checklist](PILOT_SETUP_CHECKLIST.md) and the synthetic live test is
in the [live smoke test](LIVE_SMOKE_TEST.md).

Where this document states what the code does, it cites the file. Where it
depends on code that is not merged yet, it says so.

## 1. Release blockers

Every open row must be cleared, with recorded evidence, before any staging or
production session. The staging preflight
(`python -B -m scripts.release.preflight ... --staging`) and the live web
profile (`scripts.release.run --profile staging`) report the open codes and
exit 2. A code is removed only by a reviewed change, once its decision is
recorded and no required code is missing. Do not edit the list to get a release
through.

| # | Blocker | Preflight code | Status | Cleared by |
| --- | --- | --- | --- | --- |
| B1 | **No production agent runtime.** The worker refuses to start outside development (section 2.2). | `production_worker_enablement_not_approved` | Open | #106 (PR #108) merged, then the agent image and LiveKit deploy procedure (PR #110), and the first `matchwise-dev` deploy checks passed. |
| B2 | Hosting target. | (cleared) | **Decided 2026-11-12: Option A (D1).** | Recorded in [decisions](DECISIONS.md#release-and-pilot-operations). Code removed from preflight. |
| B3 | **Release and rollback order (OD-11).** Decided as D3 (section 5), but its first step needs an admission pause and an in-progress count that are not on `main` yet. | `rollout_order_not_approved` | Open (decision recorded, code in review) | #109 (PR #111) merged; section 5.3 then uses the switch and count. |
| B4 | Schema authority. | (cleared) | **Decided 2026-11-12: Alembic only (D4).** | Recorded in [decisions](DECISIONS.md#release-and-pilot-operations). Code removed from preflight. Replit managed schema publishing stays off. |
| B5 | **Private access unverified:** Reserved VM private access, tester access and denial of anonymous users. | `private_staging_permissions_unverified` | Open | Operator readback recorded per the [pilot setup checklist](PILOT_SETUP_CHECKLIST.md) step 2. |
| B6 | **Privacy and end-to-end gates incomplete.** See the list below this table. | `privacy_and_end_to_end_release_gates_incomplete` | Open | Every item below evidenced in the [release checklist](RELEASE_CHECKLIST.md). |
| B7 | **Pilot QA and signoff (#49) not done.** | (not a preflight code; tracked by #49) | Open | #49, including the [live smoke test](LIVE_SMOKE_TEST.md) results. |

B6 covers these items. The last three are product gaps found on `main` at
`d6b2630`, not paperwork:

1. #46 Linux/PostgreSQL run and provider retention readback (LiveKit, Soniox,
   Anthropic), recorded per [privacy verification](PRIVACY_VERIFICATION.md).
2. #47 end-to-end suite (PR #104) merged.
3. **Privacy notice and acknowledgement approved.** The production client
   routes `/privacy` and `/setup/documents` to `PrivacyHoldView`
   (`client/src/App.tsx`), which states that interview access is on hold.
4. **Production student journey wired.** The integrated setup, CV review,
   device check and interview flow (`SetupJourney`) mounts only when
   `import.meta.env.DEV` is true in mock mode (`client/src/App.tsx`). A
   production build shows preview pages for CV review.
5. **Live report composition.** The production agent path
   (`run_bound_session` in `agent/matchwise_agent/bound_runtime.py`) creates
   the runtime without a `report_consumer`, so no report is generated in a real
   session. `EvaluationConsumer` in `agent/matchwise_agent/report_evaluation.py`
   exists but is not composed into that path.

Items 3 to 5 each need their own approved issue. Until they merge, the
[live smoke test](LIVE_SMOKE_TEST.md) records the affected steps as BLOCKED,
not failed.

## 2. Production target and current state

### 2.1 Production target (decided, D1)

Technical Specification 19.2 and 19.3 and decision D1:

- **Web API and front end** on one Replit **Reserved VM**, a single instance
  and a single process (`--workers 1`), because the ticket store is in memory.
  FastAPI serves `client/dist`. The start command never runs migrations (D4).
- **Agent** on **LiveKit Cloud** as a hosted agent, built from
  `agent/Dockerfile` with `core/`, `agent/` and `instruction-sets/`, deployed
  with the `lk` CLI. Separate `matchwise-dev` (test data only) and
  `matchwise-prod` (observability, recording, Egress and log drains off)
  projects.
- **Specialties:** production loads exactly `("internal-medicine",)` (D2).
- **Concurrency:** `MAX_CONCURRENT_INTERVIEWS=3` (D5).
- The #93 web-plus-worker bundle is a local development and testing tool only.
  `process_environment("worker", ...)` in `scripts/release/supervisor.py`
  refuses any `APP_ENV` other than `development`.

### 2.2 What exists today

- **No production agent runtime (B1).** `require_development_audio` in
  `agent/matchwise_agent/runtime.py` rejects any settings other than
  `APP_ENV=development`, `DEV_AUDIO_ENABLED=true`, `MOCK_MODE=false` and
  `AVATAR_MODE=none`. `serve()` in `agent/matchwise_agent/main.py` calls
  `server.run(devmode=True)`; `main()` rejects any command-line argument; the
  worker loads only `DEVELOPMENT_SPECIALTIES` (Internal Medicine). The same
  guard is called from `agent/matchwise_agent/bound_runtime.py`. Issue #106
  owns the change.
- **No agent image.** There is no `agent/Dockerfile` or `livekit.toml` on
  `main`. The #48 follow-up adds them after #106.
- **Web-only live profile.** `scripts.release.run --profile staging` builds one
  `uvicorn matchwise_web.main:app --workers 1` child bound to `0.0.0.0`,
  requires `APP_ENV=production`, `MOCK_MODE=false`, `DEV_AUDIO_ENABLED=false`
  and `AVATAR_MODE=none`, passes only the web secret allowlist, starts no agent
  and runs no migration. While section 1 has open codes it exits 2 before
  starting anything. `packaging/replit-staging.toml.example` is the reference
  Replit configuration.
- **The #93 private bundle** (`scripts/release/build.py`) contains the core,
  web and agent wheels, the built client, the confidential instruction packs
  and a manifest: source SHA, instruction version and scope, Alembic head,
  protocol versions, dependency lock hash and configuration version. The
  archive digest is in `SHA256SUMS`.

## 3. Platform and identity restrictions that actually apply

State these as they are; do not describe them as stronger controls.

- **GitHub (current plan, private repository).** `main` is not protected
  (OD-13). CODEOWNERS is recognized but does not enforce reviews. `required-ci`
  runs on every PR but does not block a merge. Human review and the human merge
  decision are the control. GitHub Pro is not required and is not assumed.
- **No deployment automation exists.** There is no release workflow, deployment
  credential in CI, webhook or automatic publish trigger, and #48 adds none.
  PR CI has no vendor or production secrets ([quality gates](QUALITY_GATES.md)).
- **Replit Publish is a manual action, not an approval gate.** Anyone with
  publish permission on the Repl can press it. Approval is the recorded owner
  decision in the release checklist, made before anyone presses it.
- **LiveKit Cloud deploys (`lk agent deploy`)** run with whatever CLI
  credentials the operator holds. Nothing in this repository restricts who can
  deploy; restrict it with LiveKit project membership (verify current roles).
- **Coding agents** (Codex, Claude Code) never hold production credentials,
  never publish and never deploy.

## 4. Hosting decision: Option A (D1, decided 2026-11-12)

**Decided by Taha on 2026-11-12: Option A.** The web API and built client run
on one Replit Reserved VM; the agent is a LiveKit Cloud hosted agent. This
matches Technical Specification 19.3, so no erratum is needed. Blocker B2 is
cleared and `hosting_target_unresolved` is removed from the preflight.

Consequences that remain open work:

- `agent/Dockerfile`, a build-context check and a LiveKit deploy procedure that
  records the deployed build against the reviewed SHA (#48 follow-up, after
  #106).
- Under Option A, LiveKit Cloud hosts the agent process. Applicant context and
  transcripts are held in that process's memory, and the confidential
  instruction packs are part of the uploaded build. This needs vendor and
  privacy review (B6); it is not approved by D1.
- Two deploy mechanisms (Replit Publish and `lk agent deploy`) must use the same
  reviewed SHA. Section 5 orders them.

The comparison that informed the decision is kept for the record:

| Concern | Option A: agent on LiveKit Cloud (chosen) | Option B: web and worker on one VM (rejected for production) |
| --- | --- | --- |
| Release coordination | Two deploy mechanisms and two artifacts from one SHA. Between the two deploys, new starts fail closed (section 5.1). Cloud builds have documented build-time and context-size limits ([LiveKit evidence](vendor/LIVEKIT.md)). | One artifact and one restart, but every release ends any active interview. |
| Latency and CPU sharing | Agent compute runs in LiveKit's infrastructure. Agent compute region, media routing and data region are configured separately. Hosted agents can cold-start. | Web work and live interviews share one VM's CPU and network. |
| Single point of failure | A web restart drops unstarted tickets but does not stop running agent jobs. | Any VM restart ends every active interview and loses all tickets and pending reports at once. |
| Scaling | The web stays one instance (in-memory tickets). Hosted concurrency follows the LiveKit plan (this account's tier needs readback). | Bounded by one VM. |
| Privacy | LiveKit hosts applicant context in memory and receives the packs in the build (needs review). | Replit would process applicant context; the registry lists Replit for web hosting only. |

## 5. Release and rollback order (OD-11, decided as D3)

**Decided by Taha on 2026-11-12 (D3).** OD-11 is resolved in
[open decisions](OPEN_DECISIONS.md). Blocker B3 stays open only because the
pause switch and in-progress count in step 1 and step 2 are not merged yet.

### 5.1 What the code does today

- **Version identity.** Each side computes `instructionVersion` from
  `instruction-sets/RELEASE` plus a content hash
  (`core/matchwise_core/instructions/loader.py`, spec 9.5). The private bundle
  manifest also records the schema revision, protocol versions
  (public 1, context 2, report 1), dependency lock and configuration version.
- **A version mismatch is caught at context fetch, not at the start request.**
  `POST /api/interview/start` stamps the web's instruction version on the
  reserved interview, creates the room and dispatch, and **returns success to
  the browser**; the browser joins the room. The mismatch is detected later,
  when the agent fetches the context: `consume()` in
  `web/matchwise_web/interview/service.py` compares the agent's version with the
  stamped one, records an analytics instruction event and returns `incompatible`
  (HTTP 409) **before** the ticket is taken, so no private context is released.
  The agent also rejects a mismatched envelope
  (`agent/matchwise_agent/web_client.py`), and the room controller rejects a
  context whose version differs from its loaded packs
  (`agent/matchwise_agent/room_controls.py`). Progress posts with a different
  version are rejected the same way.
- **What happens to that interview.** The agent's context fetch failed, so it
  never connects to the room and never posts an end. The interview stays
  `pending` with no progress. The next allowance transaction's reaper marks it
  `abandoned` once 180 s have passed since the reservation (`_reap` in
  `web/matchwise_web/allowance/store.py`); that is earlier than the ticket's
  600 s expiry (`TICKET_TTL_SECONDS`). It never progressed, so it was never
  counted and any held grant is released. The student is in a room where the
  interviewer never arrives; the exact browser state is to be confirmed in the
  [live smoke test](LIVE_SMOKE_TEST.md).
- **Tickets live in one process.** `TicketStore`
  (`web/matchwise_web/interview/tickets.py`) is process memory with capacity
  `MAX_CONCURRENT_INTERVIEWS` (1 to 5). A graceful web shutdown (`aclose()`)
  aborts outstanding tickets as `shutdown`, with a refund. A hard kill skips
  that cleanup and leaves them to the reaper.
- **Stale interviews.** An interview with no progress for 180 s is marked
  `abandoned`. On `main` this does not refund a counted interview; decision D6
  changes that (the refund issue). The agent keeps posting progress while the
  student is paused or disconnected, so a missing heartbeat means the agent or
  the web was lost.
- **Hard stop** is twice the target length from start (30 or 60 minutes). The
  agent then waits up to `REPORT_DELIVERY_TIMEOUT_SECONDS` (default 180 s) to
  hand over the report. Report ACK and lease state exist only in the agent
  process (`agent/matchwise_agent/report_delivery.py`); there is no resume.
- **Dispatch** targets `LIVEKIT_AGENT_NAME` and `LIVEKIT_AGENT_DEPLOYMENT` with
  restart policy `JRP_NEVER` (`web/matchwise_web/interview/livekit.py`), so a
  failed job is not restarted.
- **No admission pause and no live count on `main`.** `MAX_CONCURRENT_INTERVIEWS`
  cannot be set to 0. The admission-pause issue adds both.
- **Offline compatibility.** `compatible()` in `scripts/release/manifest.py`
  requires exact equality of instruction version and scope, schema revision,
  protocols, dependency lock and configuration version. `preflight --peer` and
  `rollback` use it.

### 5.2 Compatibility rule

A web and agent pair may admit sessions only when both come from the **same
reviewed Git SHA** and their manifests pass `compatible()`:

```sh
python -B -m scripts.release.preflight \
  --release WEB_RELEASE --expected-sha SHA \
  --peer AGENT_RELEASE --peer-sha SHA
```

What is enforced, and what is an operator rule:

- **Enforced in code:** `compatible()` requires equal instruction version and
  scope, schema revision, protocol versions, dependency lock and configuration
  version. At runtime only `instructionVersion` is enforced across the pair.
- **Operator rule, not enforced on `main`:** "same reviewed SHA". `compatible()`
  does not compare `git_sha`, and `preflight --peer` accepts a different
  `--peer-sha`. Two different SHAs with identical contracts would pass. The
  #48 follow-up makes `preflight --peer` refuse a `--peer-sha` that differs from
  `--expected-sha`; until then the release operator checks it by eye and records
  both SHAs in the [release checklist](RELEASE_CHECKLIST.md).
- Under Option A the agent artifact is a LiveKit build, which carries no
  manifest. The #48 follow-up records its image labels (Git SHA and
  instruction version) against the reviewed SHA.

### 5.3 Release order (D3)

Preconditions: every section 1 blocker cleared; both artifacts built from the
same reviewed SHA; archive checksum recorded independently; `preflight --peer`
passed; the previous known-good release recorded as the rollback target and
verified against its recorded checksum.

1. **Pause new starts.** An admin opens the admin dashboard's "Release
   admission" panel, chooses "Pause new interviews" and confirms. The pause is
   stored in PostgreSQL (`admission_state`), so it survives the web restart in
   step 5, and each change is logged without identities (`admission_changes`).
   New starts and reservations are refused with the fixed `paused` message
   ("Interviews are temporarily paused. Please try again later."); no
   interview row is created and no allowance or grant is used. Running
   interviews, report delivery and health checks continue. *Requires #109
   (PR #111).*
2. **Drain.** Wait until the panel's in-progress count reads **0 preparing,
   0 started**. The release operator can read the same numbers as JSON from
   `GET /api/admin/admission` with an admin session
   (`{"paused", "changedAt", "pending", "started", "capacity"}`; no
   identities). The longest possible wait is the longest hard stop
   (60 minutes) plus the report delivery timeout (180 s). Until #109 merges
   there is no supported switch or count: do not release.
3. **Schema (D4).** If `schema_revision` changes, run `alembic upgrade head` by
   hand against the target database while drained, then run the read-only
   `check_database` preflight. Never migrate during live sessions and never at
   process start. Replit managed schema publishing stays off.
4. **Deploy the agent** for the reviewed SHA with the
   [LiveKit deploy procedure](LIVEKIT_DEPLOY.md) (PR #110): stage the context,
   run `preflight --agent-build`, `lk agent deploy` with the `git_commit` and
   `instruction_version` attributes, then confirm with
   `lk agent versions --attribute ...` that the production version matches.
5. **Deploy the web** for the same SHA (Replit Publish of the web-only
   configuration). Its readiness is the go-live point; its restart purges any
   tickets created during the gap.
6. **Run the synthetic smoke** ([live smoke test](LIVE_SMOKE_TEST.md), the
   production subset) with synthetic accounts and made-up CVs only, and confirm
   no new instruction-mismatch analytics events since step 4.
7. **Reopen.** In the same panel choose "Reopen new interviews" and confirm,
   then check that `GET /api/admin/admission` reports `"paused": false`. The
   pause persists across the web restart in step 5, so admission stays closed
   until this step.

Agent before web: any start in the gap fails closed the same way in either
order (section 5.1). Making the web the last deploy gives one go-live moment
and clears gap tickets with a refund on graceful shutdown.

### 5.4 Rollback order (D3)

Rollback follows the same order: pause, drain, schema check, agent, web,
smoke, reopen.

1. The release owner decides, with the owner, whether to roll back (section 9).
   Record the reason, without content.
2. Verify the rollback target's archive against its independently recorded
   checksum and run `preflight --peer` for the target pair.
3. **Schema check first.** Rollback tooling refuses a target whose
   `schema_revision` differs (`compatible()`). If the bad release migrated the
   schema, stop: code rollback does not restore schema compatibility, and there
   is no automatic downgrade. Escalate to the owner for a reviewed plan.
4. Pause and drain (5.3 steps 1 and 2). **Never roll back with interviews in
   progress, except an owner-approved emergency rollback.** If the owner
   approves ending active interviews, record that decision; under D6 those
   interviews are refunded (system-side cause).
5. Redeploy the previous agent, then the previous web, then run the synthetic
   smoke and post-rollback checks, then reopen.

`scripts.release.rollback` rehearses only the offline pointer switch in a
temporary directory. It changes no deployed pointer and no database.

### 5.5 In-flight interviews

- Any restart of the process holding an interview ends it. There is no resume
  and no recovery of tickets, transcripts or undelivered reports (OD-05).
- **Not yet started (ticket only):** a graceful web shutdown aborts with a
  refund; a hard kill leaves them to the 180 s reaper. They were never counted.
- **Started:** an agent restart ends the interview without a report. Under D6
  the reaper refunds it (refund issue); on `main` it is not refunded.
- **Report not yet delivered:** lost with the agent process.
- **Rule (D3):** never release with interviews in progress, except an
  owner-approved emergency rollback. Affected students can be given another
  interview with the admin "Grant one more interview" tool (FR-60).

### 5.6 Single-instance limit

- The web must be **one process on one instance**: `--workers 1` (as in
  `scripts/release/run.py` and `smoke.py`), no autoscaling, one Reserved VM.
  A second process would not see the first one's tickets, and the agent's
  context fetch would fail with `context_unavailable`.
- A single VM is not a durable memory store. Every restart empties the ticket
  store, and every agent restart empties report-delivery state.
- Each agent job holds its own state, so more than one hosted agent replica is
  not ruled out by the ticket store. Hosted concurrency follows the LiveKit plan
  (verify the account's tier).

### 5.7 Code changes this order needs

| Change | Owner | Status |
| --- | --- | --- |
| Admission pause and in-progress count (steps 1, 2 and 7) | #109 (PR #111) | In review; B3 stays open until merged |
| Refunds for system-side failures (D6; reaper and report unavailable) | New issue (W6 of the 2026-11-12 request) | In progress |
| Production agent runtime (B1) | #106 (PR #108) | In review |
| `agent/Dockerfile`, build identity and LiveKit deploy procedure; `preflight --peer` same-SHA check | #48 follow-up (PR #110, stacked on PR #108) | In review |

## 6. Build, verify and reproduce artifacts

The exact commands are in [staging preparation](STAGING_PREPARATION.md). Summary:

```sh
SHA="$(git rev-parse HEAD)"
python -B -m scripts.release.build --sha "$SHA" --output "$PWD/generated-artifacts/candidate"
python -B -m scripts.release.preflight --release "$PWD/generated-artifacts/candidate/release" --expected-sha "$SHA"
python -B -m scripts.release.smoke --release "$PWD/generated-artifacts/candidate/release" --expected-sha "$SHA"
python -B -m scripts.release.preflight --release "$PWD/generated-artifacts/candidate/release" --expected-sha "$SHA" --staging   # exits 2 until section 1 is cleared
```

- **Toolchain:** Python 3.12, uv 0.13.7, Node 24.15.0, npm 11.12.1
  (`packaging/toolchain.json`). The build refuses any other version, a dirty
  tree, a SHA other than `HEAD` or an existing output directory.
- **Platform:** the release scripts target Linux. They use POSIX process groups
  (`os.killpg`), symlinks and `:`-separated `PYTHONPATH`. They do not run on
  Windows.
- **Fresh-clone reproducibility:** clone twice into empty directories, check out
  the same SHA detached, build each with the pinned tools into different output
  directories, and compare `sha256sum release.tar` and the two
  `release/manifest.json` files. Any difference fails the proof.
- **Browser artifact:** the build rejects source maps, YAML, `instruction-sets/`
  paths and long exact pack lines in `client/dist` (`check_public_assets`). The
  confidential packs ship only in the private `release.tar`.

## 7. Environments, secrets and required settings

- **Separate projects and secrets.** Development and production use separate
  LiveKit projects (`matchwise-dev`, `matchwise-prod`), separate databases and
  separate secret values, including session and hashing keys. Do not copy
  secrets between environments. Record presence and scope only, never values.
- **Per-process secrets.** Under D1 the web secrets live in Replit and the
  agent secrets live in LiveKit Cloud; neither process receives the other's.
  `process_environment()` in `scripts/release/supervisor.py` applies the web
  allowlist to the live web profile; unlisted variables are never inherited.
  The name-only inventory, split by process, is in the
  [pilot setup checklist](PILOT_SETUP_CHECKLIST.md) step 3.
- **Production safety settings.** `APP_ENV=production`, `MOCK_MODE=false`,
  `DEV_AUDIO_ENABLED=false`, an exact HTTPS `PUBLIC_ORIGIN`, and
  `MAX_CONCURRENT_INTERVIEWS=3` for the pilot (D5; the code allows 1 to 5).
  `AVATAR_MODE=none` until the avatar
  integration (#41) is approved. Production configuration already rejects mock
  mode, development audio and the debug and development surfaces; see the
  checklist for the tests.
- **Recording and observability.** Off for real students (FR-66, spec 10.3):
  per-session `record=False` in code and project observability off in
  `matchwise-prod`. The code-side controls are tested; the account readback is
  pending (#46).
- **Quotas to read back before a release** (public figures; this account is
  unverified): LiveKit Build plan 5 hosted sessions and 1,000 agent minutes per
  month, Ship 20 sessions; Soniox TTS default 3 concurrent streams, which is
  why D5 sets the pilot to 3 until Soniox confirms more in writing; Anthropic
  organization rate limits and
  spend cap. See [vendor evidence](vendor/README.md). Do not change plans or
  limits without owner approval.

## 8. Smoke checks

- **Offline, every build:** `scripts.release.smoke` verifies the payload and
  starts the packaged web with explicit mock settings and no credentials. It
  checks health, public configuration, unavailable auth, front-end routes and
  assets, denial of `instruction-sets/` and rejection of a foreign origin. It
  starts no worker and contacts no vendor.
- **Live synthetic smoke (separately authorized per environment):** run the
  [live smoke test](LIVE_SMOKE_TEST.md), first against `matchwise-dev` and the
  Replit development workspace, and later the production subset, with synthetic
  accounts and made-up CVs only. Running it needs explicit owner authorization
  for that environment and its vendor use. Record numbers only.

## 9. Operations ownership

Roles are proposed. The owner assigns people before the first release.

| Role | Responsibility | Assigned |
| --- | --- | --- |
| Release owner | Approves the SHA; accepts the checklist; decides on rollback (hosting and OD-11 are decided: D1, D3) | Pending owner assignment |
| Release operator | Builds, records checksums, publishes or deploys, runs smoke and rollback | Pending owner assignment |
| Secrets custodian | Provisions per-environment secrets; never shares values | Pending owner assignment |
| Vendor account admin | LiveKit, Soniox and Anthropic readback; quotas; no plan change without approval | Pending owner assignment |
| Pilot QA | #49 device and latency evidence and signoff | Per #49 |

Repository facts: `MuneebHoda` has admin access and `tahanasim11` has write
access; both are code owners (OD-12). Coding agents hold none of these roles.

## 10. Verification of this runbook

What #48 verified, and what it did not, is recorded in its pull request. The
Linux-only release scripts and the disposable PostgreSQL migration tests must be
replayed on Linux. A Windows workstation cannot run them.
