# ShortCoat

Private engineering repository for Matchwise, a residency interview-practice product. The application foundation provides validated public configuration, a navigable React preview, same-origin serving, locked dependencies, and CI. Interview behavior, sign-in, uploads, scoring, vendor connections and deployment require separately approved issues.

## Sources and scope

Read [AGENTS.md](AGENTS.md), [PRD](docs/PRD.md), [Technical Specification](docs/TECHNICAL_SPEC.md), [Prompt Architecture](docs/PROMPT_ARCHITECTURE.md), and [open decisions](docs/OPEN_DECISIONS.md). The November 3 handover documents and confidential instruction packs were imported unchanged. The repository name is **ShortCoat**; product and Python package names remain Matchwise.

The imported `docs/codex-tasks/` are preserved planning references. Their prompts use a missing `.agent/PLANS.md`, obsolete numbered AGENTS sections, and a different branch convention. For implementation, use [Start an approved issue](docs/START_APPROVED_ISSUE.md), which follows the active one-issue workflow. Supplied agent execution settings have not been activated. The original extracted `matchwise/` folder is retained locally and ignored as a redundant source copy.

## Local development

Use Python 3.12, uv 0.13.7, and Node 24.15.0. No secrets or external accounts are needed for the explicit development mock configuration below. Install uv using its [official installation options](https://docs.astral.sh/uv/getting-started/installation/); do not pipe a remote installer into a shell.

```sh
uv sync --all-packages --group dev --locked
npm ci --prefix client --ignore-scripts
APP_ENV=development MOCK_MODE=true AVATAR_MODE=none \
  uv run --all-packages --locked uvicorn matchwise_web.main:app --reload --host 127.0.0.1 --port 8000
```

In a second terminal:

```sh
npm run dev --prefix client
```

Open `http://127.0.0.1:5173/` (or the URL Vite prints). Vite proxies `/api` and `/internal` to the local FastAPI server. The client reads only `/api/config`; the health endpoint is `http://127.0.0.1:8000/api/health`. Pages explicitly identify the preview and later features remain placeholders: no authentication, uploads, media capture, interview session, scoring or admin operations run.

For client-only development without a backend, open `http://127.0.0.1:5173/?mock=1`. This explicit development switch loads synthetic public configuration and shows a mock indicator. Errors from the real configuration API never trigger a mock fallback. Production builds exclude the fixture and ignore this switch.

To test the production-built client through FastAPI, build it and start the same development mock server:

```sh
npm run build --prefix client
APP_ENV=development MOCK_MODE=true AVATAR_MODE=none \
  uv run --all-packages --locked uvicorn matchwise_web.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/`. Direct navigation and reload work for `/sign-in`, `/privacy`, `/setup`, `/setup/documents`, `/setup/cv-review`, `/setup/device-check`, `/interview`, `/report`, `/coming-soon`, `/error` and `/admin`. This serves the production frontend bundle with explicitly mocked backend settings; it does not activate client fixtures or connect vendors. Without `client/dist`, UI routes return a safe 503; API routes remain available. See [client development notes](client/README.md) for the serving boundary.

The [audio-only development runtime](docs/AUDIO_DEVELOPMENT.md) adds the pinned
LiveKit/Soniox/Anthropic adapters and a default-off local dispatch endpoint. Its
tests run without vendor credentials. The preview above does not start it; real
service access and live synthetic audio testing require separate authorization.

The [interview flow integration](docs/INTERVIEW_FLOW.md) connects start/context
handoff, agent controls and the device/interview views through validated contracts.
Its synthetic tests compose the real orchestration with explicit external fakes.
Configured start now composes the real authenticated, transactional allowance and
reviewed setup services. Missing dependencies fail closed. The worker's development
gate and separate live-service/release verification remain in place.
The [pilot authentication foundation](docs/AUTHENTICATION.md) provides the verified
principal adapter and owner-approved durable per-session logout/revocation.
The preview does not invent applicant settings or activate those test fakes.
The [transactional allowance service](docs/ALLOWANCE.md) adds the authenticated
allowance read API, PostgreSQL reservations, exact active-time counting, refunds
and abandonment recovery, now used by the configured authenticated start path.
The [memory-only document boundary](docs/DOCUMENT_PARSING.md) validates optional
CVs/statements without upload spooling and provides session-bound setup ownership
and profile-removal provenance. The [setup planner gateway](docs/SETUP_PLANNER.md)
adds explicit, default-off provider wiring, source validation and bounded repair
behind that boundary. Missing planning never supplies a synthetic runtime profile;
the upload/review UI remains separate work. The configured interview handoff uses
the final reviewed projection and transfers evaluator originals separately.

The [metadata-only PostgreSQL foundation](docs/DATABASE.md) provides the six-table
SQLAlchemy/Alembic baseline, strict metadata inputs and disposable PostgreSQL
verification. Database tests require native PostgreSQL binaries or the documented
cached Docker image; application database settings are never used by the fixture.

For the redesigned setup/profile journey and an isolated, no-vendor localhost
demonstration, see [client setup integration](client/SETUP.md).

The [release runbook](docs/RELEASE_RUNBOOK.md) and [release checklist](docs/RELEASE_CHECKLIST.md)
describe coordinated web/agent packaging, the open release blockers, and the owner's
release and rollback order (D3, resolving OD-11). The [pilot setup checklist](docs/PILOT_SETUP_CHECKLIST.md)
and [live smoke test](docs/LIVE_SMOKE_TEST.md) list the provisioning readback and the
synthetic live test. The project is not release-ready, and no deployment is authorized.

## Checks

Run from the repository root:

```sh
uv run --all-packages --locked ruff check core web agent scripts tests
uv run --all-packages --locked ruff format --check core web agent scripts tests
uv run --all-packages --locked mypy core web agent scripts tests
uv run --all-packages --locked pytest --cov --cov-report=term-missing --cov-report=xml
uv run --all-packages --locked python -m scripts.repo_checks
npm run format:check --prefix client
npm run typecheck --prefix client
npm run lint --prefix client
npm run test:coverage --prefix client
npm run build --prefix client
uv audit --locked
npm audit --prefix client --package-lock-only --audit-level=low
```

Pytest discovers tests under `core/`, `web/`, `agent/`, and root `tests/`. Bare `--cov` uses the shared `pyproject.toml` coverage sources: `matchwise_core`, `matchwise_web`, `matchwise_agent`, and `scripts`.

Formatting: `uv run --all-packages --locked ruff format core web agent scripts tests` and `npm run format --prefix client`. Never reformat `instruction-sets/`.

Workflow and credential checks (Linux x86_64 or macOS arm64):

```sh
bash scripts/install_ci_tools.sh /tmp/shortcoat-tools
/tmp/shortcoat-tools/actionlint
uv run --all-packages --locked zizmor --offline --pedantic .github/workflows
/tmp/shortcoat-tools/gitleaks git --redact --no-banner --log-opts=--all .
```

The installer downloads pinned upstream archives and verifies SHA-256 before extraction. See [upstream validation](docs/UPSTREAM_VALIDATION.md). Audit commands contact public vulnerability registries with dependency identifiers; they do not upload source or applicant content. Coverage stays local or in the CI job; these commands do not upload coverage to a hosted service. Current observed integration activity, including CodeRabbit, is recorded in the [integration registry](docs/INTEGRATION_REGISTRY.md).

The frontend lock overrides `minimatch` to `11.0.4` because the lint tooling otherwise selects an affected version ([upstream advisory](https://github.com/advisories/GHSA-g3hv-75wg-m249)). Remove this override when upstream dependencies resolve to a patched version, then rerun the frontend checks and audit.

## Contribution workflow

Use the [approved-issue guide and copyable prompt](docs/START_APPROVED_ISSUE.md).

1. Have a human explicitly approve one scoped issue. `status:ready` records that decision; an editable label is not independent authorization.
2. Create `agent/<issue-number>-<description>` from `main`; read the issue, relevant sources and path-specific instructions.
3. Implement within scope, add behavioral and failure-path tests, and run applicable checks. Stop after two unsuccessful repairs of the same error.
4. Open a draft PR using the template and link its issue. CI reruns on code and PR-description changes.
5. An independent eligible human reviews before a human merges. Agents never approve, merge or deploy.

A human merged [bootstrap PR #13](https://github.com/MuneebHoda/ShortCoat/pull/13), closing [issue #1](https://github.com/MuneebHoda/ShortCoat/issues/1). `main` now includes the handover sources, unchanged packs, application scaffolds, workflows, templates, Dependabot and supporting documentation. The approved corrections are tracked in [follow-up issue #21](https://github.com/MuneebHoda/ShortCoat/issues/21) on `agent/21-bootstrap-corrections`; they are submitted separately for human review and merge.

See the [initial backlog](docs/INITIAL_BACKLOG.md), [quality gates](docs/QUALITY_GATES.md), [operating model](docs/ENGINEERING_OPERATING_MODEL.md), and [integration registry](docs/INTEGRATION_REGISTRY.md).

## Current operating decision and enforcement limits

Keep `MuneebHoda/ShortCoat` private and continue on the current GitHub plan. Pro activation is not a prerequisite for this phase. CI runs automatically on PR updates; humans approve issues, review scope and decide whether to merge after checking the exact commit and its CI results. Labels, Markdown instructions, and editable repository checks are not independent authorization boundaries.

Squash-only merging, automatic merged-branch deletion, disabled auto-merge, and read-only Actions defaults are active. `main` remains unprotected on the current plan, so GitHub does not enforce the requested review and status-check requirements. A PR can change the workflow/scripts judging it; human review must account for that limitation. No custom authorization service is added.

PR #13 is merged. GitHub recognizes CODEOWNERS on `main`, which names verified collaborators `MuneebHoda` and `tahanasim11`. The latter has write access and can independently review owner-authored changes. No review approval is claimed for the new follow-up PR; it must remain unmerged for human review.

Private Project creation remains unavailable to the current token without the `project` scope. It is separate from approved issue implementation; existing Issues and labels provide tracking. Integration settings are preserved. The observed CodeRabbit check differs from the original out-of-scope documentation; see the [integration registry](docs/INTEGRATION_REGISTRY.md).

See [setup status](docs/SETUP_STATUS.md) for observed local/remote results and remaining limitations. Merge and deployment decisions remain with authorized humans.
