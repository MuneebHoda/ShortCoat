# Release runbook: coordinated web and agent releases (#48)

**Status: not release-ready. Nothing in this document authorizes a deployment.**
Owner approval to implement #48 was relayed to the coding agent on 2026-11-11.
That approval covers packaging, compatibility checks and this documentation. It
does not authorize publication, staging provisioning, account or plan changes,
spending, migrations against a shared database, or access to production
secrets. Each of those still needs explicit owner authorization for the named
environment. Pilot QA and the release signoff belong to #49.

This runbook builds on the offline packaging from #93
([staging preparation](STAGING_PREPARATION.md)) and the Replit governance from
#91 ([Replit development](REPLIT_DEVELOPMENT.md)). It does not repeat their
detail. The per-release record and evidence links are in the
[release checklist](RELEASE_CHECKLIST.md).

Where this document states what the code does, it cites the file. Where it
proposes something the owner has not decided, the heading says so.

## 1. Release blockers

Every row must be cleared, with recorded evidence, before any staging or
production session. The staging preflight
(`python -B -m scripts.release.preflight ... --staging`) and the staging runner
(`scripts.release.run --profile staging`) report these fixed codes and exit 2.
Do not edit the list to get a release through; clear the underlying decision.

| # | Blocker | Preflight code | Cleared by |
| --- | --- | --- | --- |
| B1 | **No production agent runtime exists.** The worker refuses to start outside development (section 2.2). No packaging under #48 can change that. | `production_worker_enablement_not_approved` | Follow-up issue "Production-ready LiveKit agent runtime" (to be filed), implemented and merged under its own approval. |
| B2 | **Hosting conflict:** Technical Specification 19.3 (agent on LiveKit Cloud) versus #93 packaging (one Reserved VM running web and worker). See section 4. | `hosting_target_unresolved` | Owner decision recorded by the owner in `docs/DECISIONS.md` (not edited by #48). |
| B3 | **Rollout and rollback order (OD-11) not approved.** Section 5 is a proposal only. It also needs code changes that are out of scope for #48 (section 5.7). | `rollout_order_not_approved` | Owner decision on OD-11, plus any approved code issues it requires. |
| B4 | **Schema authority unresolved:** Replit managed schema publishing versus Alembic history. | `managed_schema_and_alembic_ownership_unresolved` | Owner decision, per [staging preparation](STAGING_PREPARATION.md#database-ownership-and-disposable-verification). |
| B5 | **Private access unverified:** private publishing entitlement, tester access and denial of anonymous access. | `private_staging_permissions_unverified` | Operator readback per [Replit development](REPLIT_DEVELOPMENT.md) section 5. |
| B6 | **Privacy and end-to-end gates incomplete:** #46 Linux/PostgreSQL run and provider readback pending; #47 (PR #104) is an open draft. | `privacy_and_end_to_end_release_gates_incomplete` | Evidence listed in the [release checklist](RELEASE_CHECKLIST.md). |
| B7 | **Pilot QA and signoff (#49) not done.** | (not a preflight code; tracked by #49) | #49. |

## 2. Production target and current state

### 2.1 Production target (authoritative)

Technical Specification 19.2 and 19.3 and `docs/DECISIONS.md` (2026-11-03,
"Settled product decisions") define the production target:

- **Web API and front end** on a Replit **Reserved VM**, a single instance,
  because the ticket store is in memory. FastAPI serves `client/dist`.
- **Agent** on **LiveKit Cloud**, built from a Dockerfile in `agent/` that
  includes `core/` and `instruction-sets/`, deployed with the `lk` CLI.
  Separate `matchwise-dev` (observability on, test data only) and
  `matchwise-prod` (observability off) projects. Spec 19.3 step 3: redeploy the
  web API at the same time as the agent so `instructionVersion` matches.

### 2.2 What exists today

- **No production agent runtime (B1).** `require_development_audio` in
  `agent/matchwise_agent/runtime.py` rejects any settings other than
  `APP_ENV=development`, `DEV_AUDIO_ENABLED=true`, `MOCK_MODE=false` and
  `AVATAR_MODE=none`. `serve()` in `agent/matchwise_agent/main.py` calls
  `server.run(devmode=True)`; `main()` rejects any command-line argument; the
  worker loads only `DEVELOPMENT_SPECIALTIES` (Internal Medicine). The same guard
  is called from `agent/matchwise_agent/bound_runtime.py`.
- **No agent image.** There is no `agent/Dockerfile` or `livekit.toml`. #48 does
  not add one: an image whose entry point cannot run in production would be
  unverifiable, and adding it would pre-empt the hosting decision (B2). It
  belongs after B1 and B2 are resolved.
- **The #93 private bundle** (`scripts/release/build.py`) contains the core, web
  and agent wheels, the built client, the confidential instruction packs and a
  manifest. That manifest is the current record of the agent's inputs:
  source SHA, instruction version and scope, Alembic head, protocol versions,
  dependency lock hash and configuration version. The archive digest is in
  `SHA256SUMS`.

### 2.3 Current development/staging setup (#93; not the production target)

#93 packages one bundle for **one Replit Reserved VM running one web process and
one bound worker** (`packaging/replit-staging.toml.example`, reference only).
Only the localhost `mock-web` profile runs. The `staging` profile exits 2 with
the blockers in section 1. This setup is for development and staging
preparation only. It does not decide the production hosting model.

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

## 4. Hosting conflict: spec 19.3 vs #93 packaging (pending owner decision)

**Release blocker B2.** Both options are stated neutrally. Neither is selected.
Facts are cited; items marked (verify) have not been confirmed for this account.

- **Option A, spec 19.3:** web on a Replit Reserved VM; agent on LiveKit Cloud
  (hosted agent built from `agent/Dockerfile`).
- **Option B, #93 packaging:** one Replit Reserved VM runs the web process and a
  self-hosted bound worker from the same bundle; LiveKit Cloud still provides
  rooms, media and dispatch.

| Concern | Option A: agent on LiveKit Cloud | Option B: web and worker on one VM |
| --- | --- | --- |
| Release coordination and OD-11 | Two deploy mechanisms (Replit Publish and `lk agent deploy`) and two artifacts that must come from one SHA. Between the two deploys, new starts fail closed with `incompatible` (section 5.1). Needs an ordered procedure (OD-11) and a recorded link from the reviewed SHA to the LiveKit build. Cloud builds have a 10-minute build and 1 GB context limit ([LiveKit evidence](vendor/LIVEKIT.md)). | One artifact, one SHA, one restart: web and worker switch together, so there is no mismatch window. Every release restarts both, which ends any active interview (section 5.5). OD-11 reduces to "drain, restart, verify". |
| Latency and CPU sharing | Agent compute runs in LiveKit's infrastructure, separate from the web process. Agent compute region, media routing and data region are configured separately ([LiveKit evidence](vendor/LIVEKIT.md)). Hosted Build-plan agents may cold-start with a 10 to 20 second join delay. | Web work (CV parsing, setup planning, HTTP) and up to five live interviews share one VM's CPU and network. The VM's distance to LiveKit's media region and to Soniox and Anthropic adds to every turn. Neither has been measured against the 1.5 s median / 3 s p90 target (PRD 8); #49 measures. |
| Single point of failure | A web restart drops unstarted tickets but does not stop running agent jobs; agent usage posts are retried then dropped (spec 4.9). An agent redeploy's effect on running jobs is unverified (verify whether LiveKit drains them). | Any VM or process restart ends every active interview and loses all in-memory tickets and pending report deliveries at once. #93's supervisor stops both processes if either exits, by design. |
| Scaling | The web stays one instance either way (in-memory tickets). Hosted agent concurrency follows the LiveKit plan: Build 5 sessions, Ship 20 (published; this account's tier needs readback). | Bounded by one VM size and one worker process. `MAX_CONCURRENT_INTERVIEWS` is capped at 5 in `web/matchwise_web/config.py`. Growing past the pilot means a bigger VM or revisiting this choice. |
| Cost | LiveKit plan (Build free, then Ship $50/month per the spec and pricing evidence) plus a Reserved VM sized for the web only. Hosted agent minutes count against the plan. | One Reserved VM sized for web plus worker CPU (not costed; needs a Replit quote). Self-hosted agents still use LiveKit rooms; turn and interruption models for self-hosted use have separate quotas, fallback and possible charges ([LiveKit evidence](vendor/LIVEKIT.md)). |
| Privacy and vendor evidence | Applicant context and transcripts are held in LiveKit-hosted agent processes, and the confidential instruction packs are uploaded to LiveKit's build. Needs production project readback (#46). | Applicant context and transcripts are processed on the Replit VM. The [integration registry](INTEGRATION_REGISTRY.md) lists Replit for web/API hosting only; agent processing there would need a registry update and retention review. |

Whichever option is chosen, the release still needs B1 (production agent runtime)
and an approved OD-11 procedure. Option A also needs `agent/Dockerfile` and a
LiveKit Cloud deploy procedure. Option B also needs an approved web-plus-worker
start command in place of the failing `staging` profile, and a spec erratum,
because spec 19.3 is authoritative today.

## 5. Proposed API/agent rollout and rollback order (OD-11, pending owner decision)

**Proposal only. Release blocker B3.** OD-11 stays open in
[open decisions](OPEN_DECISIONS.md) and is not recorded in
[decisions](DECISIONS.md) until the owner approves it. Everything here is based
on the code at the #48 baseline; anything that would need a code change is
listed in section 5.7 as out of scope for #48.

### 5.1 What the code does today

- **Version identity.** Each side computes `instructionVersion` from
  `instruction-sets/RELEASE` plus a content hash
  (`core/matchwise_core/instructions/loader.py`, spec 9.5). The private bundle
  manifest also records the schema revision, protocol versions
  (public 1, context 2, report 1), dependency lock and configuration version.
- **Mismatch fails closed at start.** The web stamps its instruction version on
  the interview when the start is reserved. When the agent fetches the context,
  `consume()` in `web/matchwise_web/interview/service.py` compares the agent's
  version with the stamped one. On mismatch it records an analytics instruction
  event and returns `incompatible` (HTTP 409) **before** the ticket is taken, so
  no private context is released. The agent also rejects a mismatched envelope
  (`agent/matchwise_agent/web_client.py`), and the room controller rejects a
  context whose version differs from its loaded packs
  (`agent/matchwise_agent/room_controls.py`). Progress posts with a different
  version are rejected the same way.
- **What the student sees.** The start fails. The unconsumed ticket expires
  after `TICKET_TTL_SECONDS` (600 s, `core/matchwise_core/interview_contracts.py`)
  and expiry aborts the interview as `context_expired`, which refunds the
  allowance (`abort()` in `web/matchwise_web/allowance/store.py`).
- **Tickets live in one process.** `TicketStore`
  (`web/matchwise_web/interview/tickets.py`) is process memory with capacity
  `MAX_CONCURRENT_INTERVIEWS` (1 to 5). A graceful web shutdown (`aclose()`)
  aborts outstanding tickets as `shutdown`, with a refund. A hard kill skips that
  cleanup.
- **Stale interviews are reaped without refund.** An interview with no progress
  for 180 s is marked `abandoned` with `refund=False` (`_reap` in
  `web/matchwise_web/allowance/store.py`). This covers an agent that stops
  without posting an end.
- **Hard stop** is twice the target length from start (30 or 60 minutes,
  `web/matchwise_web/interview/service.py`). The agent then waits up to
  `REPORT_DELIVERY_TIMEOUT_SECONDS` (default 180 s) to hand over the report.
  Report ACK and lease state exist only in the agent process
  (`agent/matchwise_agent/report_delivery.py`); there is no resume (OD-05).
- **Dispatch** targets `LIVEKIT_AGENT_NAME` and `LIVEKIT_AGENT_DEPLOYMENT` with
  restart policy `JRP_NEVER` (`web/matchwise_web/interview/livekit.py`), so a
  failed job is not restarted.
- **No admission pause and no live count.** There is no maintenance switch, and
  `MAX_CONCURRENT_INTERVIEWS` cannot be set to 0. No endpoint reports interviews
  in progress; the admin dashboard shows aggregates.
- **Offline compatibility.** `compatible()` in `scripts/release/manifest.py`
  requires exact equality of instruction version and scope, schema revision,
  protocols, dependency lock and configuration version. `preflight --peer` and
  `rollback` use it.

**Observation for the owner (not fixed here):** spec 4.9 says an agent crash
"does not count against the allowance", but the current reaper marks such an
interview `abandoned` without a refund, and the browser's `client-end` call does
not change the allowance. Any restart of the agent during live interviews would
therefore charge the affected students. This has not been verified end to end.

### 5.2 Compatibility rule (proposed)

A web and agent pair may admit sessions only when both come from the **same
reviewed Git SHA** and their manifests pass `compatible()`:

```sh
python -B -m scripts.release.preflight \
  --release WEB_RELEASE --expected-sha SHA \
  --peer AGENT_RELEASE --peer-sha SHA
```

At runtime only `instructionVersion` is enforced across the pair. The schema
revision, protocol versions and dependency lock are enforced offline by the
preflight, so skipping it is not allowed. Under option A the agent artifact is
a LiveKit build, which has no manifest yet; recording that build's identity
against the SHA is part of the Dockerfile work after B1 and B2.

### 5.3 Release order (proposed)

Preconditions: blockers B1 to B7 cleared; both artifacts built from the same
reviewed SHA; archive checksum recorded independently; `preflight --peer`
passed; the previous known-good release recorded as the rollback target and
verified against its recorded checksum.

1. **Announce a maintenance window** to pilot testers. (A real admission pause
   needs code; see 5.7.)
2. **Drain.** Wait until no interview is in progress. An operator with approved
   read-only database access can count metadata only:
   `SELECT count(*) FROM interviews WHERE status IN ('pending', 'started')`.
   Without that access, wait at least the longest hard stop (60 minutes) plus
   the report delivery timeout (180 s) after the last possible start.
3. **Schema.** If `schema_revision` changes, apply it through the approved
   schema authority (B4) while drained, then run the read-only
   `check_database` preflight. Never migrate during live sessions.
4. **Agent first.** Deploy the agent (option A) for the new SHA.
5. **Web last.** Deploy the web. Its restart purges any tickets created during
   the gap. Its readiness is the single go-live point. Under option B, steps 4
   and 5 are one restart of the shared bundle.
6. **Verify** with the separately authorized synthetic smoke (section 8), and
   confirm no new instruction-mismatch analytics events since the deploy.
7. **Reopen** the window.

Why agent first and web last: either order produces the same fail-closed
mismatch for any start in the gap. Making the web the last step gives one clear
go-live moment and clears gap tickets with a refund on graceful shutdown. A
possible zero-gap variant would run the new agent under a distinct
`LIVEKIT_AGENT_DEPLOYMENT` and then switch the web to it. That depends on
LiveKit deployment-routing semantics that have not been verified, so it is not
proposed as the default.

### 5.4 Rollback order (proposed)

Use the same order as a release: **agent first, web last**, with the same drain
and verification steps.

1. The release operator decides, with the owner, whether to roll back (section
   9). Record the reason, without content.
2. Verify the rollback target's archive against its independently recorded
   checksum and run `preflight --peer` for the target pair.
3. **Schema check first.** Rollback tooling refuses a target whose
   `schema_revision` differs (`compatible()`). If the bad release migrated the
   schema, stop: code rollback does not restore schema compatibility, and there
   is no automatic downgrade. Escalate to the owner for a reviewed plan.
4. Drain (5.3 step 2). If the release is actively harmful, the owner may accept
   ending active interviews instead; record that decision.
5. Redeploy the previous agent, then the previous web, then run the synthetic
   smoke and post-rollback checks.

`scripts.release.rollback` rehearses only the offline pointer switch in a
temporary directory. It changes no deployed pointer and no database.

### 5.5 In-flight interviews (proposed handling)

- Any restart of the process holding an interview ends it. There is no resume
  and no recovery of tickets, transcripts or undelivered reports (OD-05).
- **Not yet started (ticket only):** a graceful web shutdown aborts with a
  refund; a hard kill leaves them to the 180 s reaper, without a refund.
- **Started:** an agent restart ends the interview without a report. With the
  current reaper it is not refunded (see the observation in 5.1).
- **Report not yet delivered:** lost with the agent process.
- **Proposed rule:** never release with interviews in progress, except an
  owner-approved emergency rollback. Affected students can be given another
  interview with the existing admin "Grant one more interview" tool (FR-60).

### 5.6 Single-instance limit

- The web must be **one process on one instance**: `--workers 1` (as in
  `scripts/release/run.py` and `smoke.py`), no autoscaling, one Reserved VM.
  A second process would not see the first one's tickets, and the agent's
  context fetch would fail with `context_unavailable`.
- A single VM is not a durable memory store. Every restart empties the ticket
  store, and every agent restart empties report-delivery state.
- Each agent job holds its own state, so more than one agent worker is not
  ruled out by the ticket store. #93 runs exactly one bound worker. Hosted
  concurrency under option A follows the LiveKit plan (verify).

### 5.7 Code changes this proposal would need (out of scope for #48)

- An **admission pause** that stops new starts while health and in-progress
  sessions continue.
- An **operator view of in-progress interviews** (status counts only), unless
  read-only SQL access is approved instead.
- **Refund semantics on agent loss**, to reconcile spec 4.9 with the reaper.
- The **production agent runtime** (B1) and, for option A, `agent/Dockerfile`
  with a recorded build identity.

Each needs its own approved issue.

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
- **Per-process secrets.** `process_environment()` in
  `scripts/release/supervisor.py` gives the web and the worker separate
  allowlists. Unlisted variables are never inherited. The full inventory is in
  [Replit development](REPLIT_DEVELOPMENT.md) section 5.
- **Production safety settings.** `APP_ENV=production`, `MOCK_MODE=false`,
  `DEV_AUDIO_ENABLED=false`, an exact HTTPS `PUBLIC_ORIGIN`, and
  `MAX_CONCURRENT_INTERVIEWS` of 5 or fewer. `AVATAR_MODE=none` until the avatar
  integration (#41) is approved. Production configuration already rejects mock
  mode, development audio and the debug and development surfaces; see the
  checklist for the tests.
- **Recording and observability.** Off for real students (FR-66, spec 10.3):
  per-session `record=False` in code and project observability off in
  `matchwise-prod`. The code-side controls are tested; the account readback is
  pending (#46).
- **Quotas to read back before a release** (public figures; this account is
  unverified): LiveKit Build plan 5 hosted sessions and 1,000 agent minutes per
  month, Ship 20 sessions; Soniox TTS default 3 concurrent streams, which does
  not cover 5 simultaneous interviews; Anthropic organization rate limits and
  spend cap. See [vendor evidence](vendor/README.md). Do not change plans or
  limits without owner approval.

## 8. Smoke checks

- **Offline, every build:** `scripts.release.smoke` verifies the payload and
  starts the packaged web with explicit mock settings and no credentials. It
  checks health, public configuration, unavailable auth, front-end routes and
  assets, denial of `instruction-sets/` and rejection of a foreign origin. It
  starts no worker and contacts no vendor.
- **Live synthetic smoke (separately authorized per environment):** use the
  checklist in [Replit development](REPLIT_DEVELOPMENT.md) section 6, with
  synthetic accounts and made-up CVs only. Running it needs explicit owner
  authorization for that environment and its vendor use.

## 9. Operations ownership

Roles are proposed. The owner assigns people before the first release.

| Role | Responsibility | Assigned |
| --- | --- | --- |
| Release owner | Approves the SHA, the hosting option and OD-11; accepts the checklist; decides on rollback | Pending owner assignment |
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
