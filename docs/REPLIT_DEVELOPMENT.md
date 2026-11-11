# Replit development and restricted staging

## Authority and scope

[AGENTS.md](../AGENTS.md) is binding; [replit.md](../replit.md) is its Replit
entry point, not an override. Use [START_APPROVED_ISSUE](START_APPROVED_ISSUE.md).
This runbook implements the documentation scope of
[Issue #91](https://github.com/MuneebHoda/ShortCoat/issues/91).
The owner explicitly approved that scope in the Replit conversation on
2026-11-10. The issue's original backlog wording/label has not been rewritten.
Approval here excludes production deployment, vendor testing, credential
changes, migrations and other issues.

References: PRD FR-46/FR-47/FR-66 and privacy requirements; Technical
Specification §§9.5, 10.2–10.4, 16, 18–19; Prompt Architecture's code-owned
selection/output guards; OPEN_DECISIONS OD-03/OD-11/OD-13. These specifications
describe requirements, not evidence that deployment or vendor controls exist.
Their example migration/deployment commands are **not authorized by #91**.

No application behavior, protected files, workflows, dependencies or production
configuration are changed here. In particular, the throwaway demo is not the
normal-development baseline.

## 1. Intake and approval

Search GitHub issues (open **and** closed) and relevant PRs before proposing work:
`repo:MuneebHoda/ShortCoat is:issue <topic>`. Check scope and dependencies, not
just title matches. Issue #91 owns this work; #48 owns release implementation.

If no issue fits, show the owner a draft containing:

- Problem, requirements/FR references and measurable acceptance criteria.
- Allowed files and protected/prohibited paths.
- Tests, failure cases, privacy/security impact and new dependencies.
- Dependencies, release implications and stop conditions.

An issue draft is text for review, not permission to create an issue. Create it
only when authorized, and obtain separate implementation approval. An approved
implementation still cannot expand scope. Preserve the approval reference in the
PR; an owner can reconcile tracking labels without treating them as authorization.

Replit task acceptance, checkpoints, imported milestone plans and AI reviews do
not replace GitHub issues, CI or human approval. Do not automatically create
follow-up issues or execute queued tasks without their own approved issue.

## 2. Isolation and Git

Inspect status/history before any write. Never stash, discard, overwrite or merge
someone else's edits merely to get a clean tree. Preserve committed demo work on
its existing branch; preserve uncommitted files separately before proceeding.
Do not publish a demo branch as part of normal governance work.

Example for an approved new issue (replace placeholders):

```sh
git status --short
git branch --show-current
git rev-parse HEAD
git fetch origin main
git rev-parse origin/main
git worktree add -b agent/<issue>-<slug> <isolated-directory> origin/main
```

Use one isolated Replit task/worktree per approved issue, with explicit allowed
files and test instructions. One active approved issue per agent. Dependent
tasks wait for reviewed prerequisites; no two tasks share a mutable checkout.
Inspect task output before integration. A task's automatic checkpoint or local
merge facility must never bypass the GitHub draft-PR and owner-review steps.
Do not assume this workspace's task UI opens a GitHub PR or enforces a gate.

Keep credentials in the existing GitHub integration. Do not embed credentials in
remotes, copy tokens, invent PAT-based workarounds, or request broader access just
to bypass a denial. A clean issue branch must contain no demo commits/shortcuts.

## 3. Build, test, commit and review

Use the pinned Python 3.12 / uv 0.13.7 and Node 24.15.0 toolchain. Follow
[README Checks](../README.md#checks) and [QUALITY_GATES](QUALITY_GATES.md).
The unchanged `.github/workflows/ci.yml` is authoritative.

Local verification must use a sanitized child environment with no inherited
database URL, provider keys, auth secrets or live-audio flags. Prefer explicit
mock configuration and fake external adapters; do not start the LiveKit worker.
Do not read a real `.env`. Production-negative tests use synthetic settings.
Public package/audit registries and the authorized GitHub workflow are distinct
from live product-vendor tests.

Run applicable checks and retain exit codes. Standard CI includes:

- Python: locked workspace install, Ruff lint/format, mypy, full pytest coverage.
- Client: locked install, format, types, lint, Vitest coverage and production build.
- Governance: repository structure and PR metadata/linked-issue validation.
- Security: actionlint, offline zizmor, redacted Gitleaks and dependency audits.
- `required-ci`: every required job must succeed; missing/skipped/failed is not
  success. Do not replace the aggregate with a subset of convenient local checks.

Review the diff, including protected paths, then commit only intended files:

```sh
git diff --check
git diff --stat origin/main...HEAD
# git add only the approved paths; git commit with the issue reference
git push --set-upstream origin HEAD:refs/heads/agent/<issue>-<slug>
git rev-parse HEAD
```

Open a **draft** PR to main with the repository template and `Closes #<issue>`.
Include approval reference, files, requirements, tests and exits, privacy,
dependencies, limits and rollback implications. Verify that the GitHub PR head
SHA equals the pushed SHA; inspect Actions for that SHA and the matching PR run.
If a new commit is pushed, older green checks no longer establish readiness.
Leave the draft unmerged for independent human/code-owner review. Never approve
your own PR, enable auto-merge, force update or push directly to main.

The current metadata check verifies issue existence and PR sections, **not**
the owner's approval. Editable CI cannot protect itself from a malicious PR.
Owner review must check scope, diff and exact-SHA results.

## 4. What is actually verified

Observed on 2026-11-10 (America/Chicago); recheck before relying on permissions:

| Capability | Evidence / limit |
| --- | --- |
| Private GitHub repository | API reported `private=true`, default branch `main`. |
| GitHub authorization | Connected GitHub integration successfully read issues and PRs. Repository permissions reported pull/push/triage, not admin/maintain. No credentials printed or changed. |
| Latest baseline | Fetch succeeded; `origin/main` was `459f4139b8ebdb6c2e760f17f76a3e09f1a596d7`. |
| Preserved demo | Clean `demo/replit-2026-11-10` at `0cc1a91a7b1241c90b47ee8f42838c7a6ae40fc7`; no demo merge or cherry-pick. Existing ignored local assets remain separate. |
| Isolated implementation | `agent/91-replit-governance` created from that main SHA in a separate worktree. The live demo workflow was stopped, not repurposed as staging. |
| Main protection | Branch API reported `protected=false`; protection endpoint returned 404. No claim that the 404 alone distinguishes missing permission from absent configuration. Existing OD-13 documents the plan limitation. |
| GitHub environments | API returned zero configured environments; no enforced staging/production environment approval is claimed. |
| Publishing state | Replit deployment metadata reported not deployed, no successful build and no configured visibility. No publish was attempted. |
| Replit account entitlements | Current workspace's private-publishing entitlement, admin policies and billing limits were not exposed by these read-only observations. Administrator verification is required. |
| Deployment automation | No account-authorized publish/promotion API or immutable-SHA trigger was verified. Do not assume GitHub integration, Admin API or an external access token can deploy. |

The branch push, draft PR and exact-SHA CI results are recorded in the PR handoff
after execution, not inferred from available permissions.

Official Replit documentation consulted:

- [Git contributions](https://docs.replit.com/build/code/first-contribution)
  and [task system](https://docs.replit.com/core-concepts/agent/task-system)
  describe isolated work and PR-oriented collaboration. They do not prove a
  particular account's automatic task-to-PR mapping or merge controls.
- [Private publishing](https://docs.replit.com/features/publishing/private-deployments)
  describes password, workspace-only and invite-only access subject to plan and
  policy. A private repository does not make either preview or published URL private.
- [External access tokens](https://docs.replit.com/features/deployment-customization/external-access-tokens)
  concern access to a private published app, not evidence of a publishing trigger.
- [Admin API](https://docs.replit.com/teams/admin-api) is administrative tooling;
  no deployment authority for this account was demonstrated.
- [Publishing](https://docs.replit.com/features/publishing/overview) documents
  the human-operated Publish workflow; this is the fallback to verify with an
  administrator, not permission to use it now.
- [Publishing costs](https://docs.replit.com/billing/deployment-pricing) are
  usage-based and plan-dependent. No free staging, quota, upgrade or spend is
  assumed or authorized.

## 5. Restricted staging design — not provisioning

Sequence: isolated mock development → GitHub PR + exact-SHA CI → human review →
separately authorized restricted staging → authorized synthetic smoke checks →
separate human production approval. Staging success is not release approval.

Before any staging publish, an authorized operator must:

1. Verify workspace membership, private preview settings and available private
   publishing access in this account. Select the approved tester group. Test
   denial for anonymous/uninvited access, including API/static routes. Do not
   substitute app pilot-code login for the platform access boundary.
2. Establish a **separate staging project**, dedicated PostgreSQL database,
   distinct vendor projects and isolated secret configuration. Do not reuse the
   throwaway demo, development metadata database or production credentials.
   If any separation/access condition cannot be established, do not publish.
3. Choose an exact reviewed, CI-passing Git SHA. Build clean source at that SHA,
   not the current mutable Replit editor. Record web/worker artifact identifiers,
   schema revision, instruction version/hash, locked dependencies and non-secret
   configuration version. Confidential packs ship only to trusted server/worker.
4. Obtain the #48 compatibility/rollout plan: compatible web and worker versions,
   matching instruction/schema contracts, single web process/worker while
   handoff state is in memory, admission pause/drain and pending-session handling.
   Do not infer rollout order or migration compatibility. Migrations and actual
   build/start/deploy configuration remain #48 work, separately authorized.
5. Verify exact HTTPS `PUBLIC_ORIGIN` and correct worker `WEB_API_BASE_URL`,
   strict cookies/origin checks, normal pilot-code authentication and privacy
   hold. Mock/dev routes must fail closed in production. Do not reuse demo-only
   authorization or privacy exceptions, even in normal staging.
6. Have an authorized operator provision only the needed staging secrets after
   separate approval. Names below are an inventory, not a request to read values.
   No production/vendor secrets belong in PR CI or Agent task environments.

| Consumer | Names to review independently per environment |
| --- | --- |
| Web metadata/auth | `DATABASE_URL`, `SESSION_SECRET`, `EMAIL_HASH_SECRET`, `PILOT_CODE_SECRET`; policy settings `AUTH_MODE`, `PILOT_CODE_VERSION`, `PILOT_ALLOWED_EMAILS`, `ADMIN_EMAILS` |
| Web/worker service binding | `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, `AGENT_SHARED_SECRET`; `LIVEKIT_AGENT_NAME`, `LIVEKIT_AGENT_DEPLOYMENT`, `WEB_API_BASE_URL` |
| Approved model/speech consumers only | `ANTHROPIC_API_KEY`, `SONIOX_API_KEY`; setup/live/report provider/model selectors and Soniox model/voice selectors from `.env.example` |
| Optional integrations, only if separately enabled | `OPENAI_API_KEY`, `GEMINI_API_KEY`, `BOSTON_HEALTH_AI_API_KEY`, `BOSTON_HEALTH_AI_AVATAR_ID`, `RESEND_API_KEY`, `EMAIL_FROM` |
| Safety/non-secret configuration | `APP_ENV`, `MOCK_MODE`, `DEV_AUDIO_ENABLED`, `PUBLIC_ORIGIN`, `AVATAR_MODE`, `SETUP_PLANNER_ENABLED`, concurrency/allowance/hard-stop limits and report timeout from `.env.example` |

Inventory consumers against the actual release code; do not inject every key
into every process. Separate stage/prod values and identities, including session
and hashing keys. Do not copy existing Secrets across environments. Record only
presence/access scope, never values or connection strings.

## 6. Promotion, smoke checks and rollback handoff

Issue #48 owns deployable artifacts, automation and actual rollout/rollback;
its #37/#39/#46/#47 prerequisites and #49 pilot signoff remain independent.
No deployment workflow, webhook, release credential, Docker artifact or automatic
migration is introduced by #91.

Until a supported, account-authorized deployment trigger is verified, use an
explicit human-operated publish **only after separate approval**. Even then,
require a clean source tree at the reviewed SHA and record the resulting revision.
If the platform cannot demonstrate that source/artifact identity, promotion is
blocked; a Publish button is not a trustworthy approval or provenance gate.

Future approved smoke checklist:

- Platform access rejects uninvited users; health/config expose no secret data.
- Normal authentication and privacy hold work; production config rejects mock
  and development audio. Version mismatch, unauthorized context and unsafe origin
  fail closed. No confidential packs appear in client output.
- Synthetic-only vendor tests are a **separate** authorization: start, mic-only
  media, STT/TTS, interruption, end, evaluator/report ACK and ephemeral cleanup.
  Local mock tests do not certify these or vendor-side retention controls.
- No content recording/logging/persistence; confirm vendor retention evidence
  and privacy notice approval under #46, full E2E under #47 and pilot QA under #49.
- An operator approves compatibility, budgets, monitoring and the rollback
  target before allowing sessions.

For #48, specify the previous known-good web/worker SHA and artifact versions,
schema compatibility, admission pause/drain, ephemeral-session loss on restart,
who may revert, and post-rollback synthetic checks. Do not run an automatic
database downgrade or assume rolling back code restores schema compatibility.

## 7. First proof and remaining gates

The #91 proof uses the main-based source with synthetic/mock configuration only.
No live worker, database migration, vendor call or publication is part of it.
Run the existing governance and configuration-negative tests and a mock
FastAPI health/config check with an explicit configuration mapping. Record exact
commands, exit codes and results in the draft PR; report unavailable toolchain
checks honestly rather than silently substituting demo code.

Observed local proof for this documentation-only change:

| Command / check | Result |
| --- | --- |
| `python3.12 -m scripts.repo_checks` | Exit 0; existing governance intact. |
| `python3.12 -m pytest tests core/tests/test_shared_config.py web/tests/test_web_config.py agent/tests/test_agent_config.py web/tests/test_health.py -q` | Exit 0; 177 passed. |
| `python3.12 -m ruff check core web agent scripts tests` | Exit 0. |
| `python3.12 -m ruff format --check core web agent scripts tests` | Exit 0; 217 files already formatted. |
| `python3.12 -m mypy core web agent scripts tests` | Exit 0; 215 source files. |
| Explicit mock FastAPI `TestClient` health/config/auth probe | Exit 0; health/config 200; auth/me 503 as expected in mock mode. |
| `npm run format:check --prefix client`, `npm run typecheck --prefix client`, `npm run lint --prefix client` | Each exit 0, Node 24.15.0. |
| `npm run test:coverage --prefix client` | Vitest: 626 passed in 28 files. Subsequent browser phase failed to launch missing `/opt/google/chrome/chrome`; command timed out at 120 seconds. Not a full coverage-command pass. |
| `npm run build --prefix client` | Exit 0; production bundle check excluded development/synthetic media fixtures. |

Python commands used an `env -i` child with only `HOME`, `PATH` and a `PYTHONPATH`
placing this worktree's `core`, `web` and `agent` before cached dependencies.
Imports were checked to resolve to this main-based worktree, not the demo.
Existing lock-identical installed dependencies were reused without changing
manifests, secrets or the demo's code. Node commands likewise ran in a sanitized
child environment. No browser configuration was weakened to hide the local
Chrome limitation. The temporary browser test server was stopped.

The probe explicitly passed
`APP_ENV=development`, `MOCK_MODE=true`, `DEV_AUDIO_ENABLED=false`,
`AVATAR_MODE=none` as a mapping to `create_app`, without a database URL or keys.
No full local Python coverage, dependency audit or Git-history secret scan is
claimed; the unchanged authoritative Actions workflow supplies those gates.
The final PR handoff must report their actual outcomes for the pushed SHA.

Owner/admin decisions still required:

- Reconcile the issue's tracking status with the explicit approval, if desired.
- Review/approve the draft PR and decide merge; verify all exact-SHA CI jobs.
- Accept the documented human-review fallback or separately approve a supported
  main-protection/permission change. No plan upgrade or policy weakening here.
- Confirm actual private-publishing entitlement, tester access, workspace policy,
  separate staging resources, costs and a supported promotion mechanism.
- Separately approve #48 implementation and any staging/vendor/migration work;
  satisfy #46/#47/#49 and grant production approval independently.
