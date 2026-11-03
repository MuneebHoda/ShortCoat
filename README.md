# ShortCoat

Private engineering repository for Matchwise, a residency interview-practice product. This bootstrap provides a health API, a small React client, locked dependencies, and CI. Interview behavior, sign-in, uploads, scoring, vendor connections and deployment require separately approved issues.

## Sources and scope

Read [AGENTS.md](AGENTS.md), [PRD](docs/PRD.md), [Technical Specification](docs/TECHNICAL_SPEC.md), [Prompt Architecture](docs/PROMPT_ARCHITECTURE.md), and [open decisions](docs/OPEN_DECISIONS.md). The November 3 handover documents and confidential instruction packs were imported unchanged. The repository name is **ShortCoat**; product and Python package names remain Matchwise.

The imported `docs/codex-tasks/` describe future milestones. They do not approve product implementation or replace the shared one-issue workflow. Supplied agent execution settings have not been activated. The original extracted `matchwise/` folder is retained locally and ignored as a redundant source copy.

## Local development

Use Python 3.12, uv 0.13.7, and Node 24.15.0. No secrets or external accounts are needed to run the scaffold. Install uv using its [official installation options](https://docs.astral.sh/uv/getting-started/installation/); do not pipe a remote installer into a shell.

```sh
uv sync --all-packages --group dev --locked
npm ci --prefix client --ignore-scripts
uv run --all-packages --locked uvicorn matchwise_web.main:app --reload --host 127.0.0.1 --port 8000
```

In a second terminal:

```sh
npm run dev --prefix client
```

The health endpoint is `http://127.0.0.1:8000/api/health` and returns `{"status":"ok"}`. Vite prints its local client URL. Core and agent packages are empty boundaries, with no agent process yet. The client is a placeholder, with no media, storage or API integration.

## Checks

Run from the repository root:

```sh
uv run --all-packages --locked ruff check core web agent scripts tests
uv run --all-packages --locked ruff format --check core web agent scripts tests
uv run --all-packages --locked mypy core web agent scripts tests
uv run --all-packages --locked pytest --cov=matchwise_web --cov=scripts --cov-report=term-missing --cov-report=xml
uv run --all-packages --locked python -m scripts.repo_checks
npm run format:check --prefix client
npm run typecheck --prefix client
npm run lint --prefix client
npm run test:coverage --prefix client
npm run build --prefix client
uv audit --locked
npm audit --prefix client --package-lock-only --audit-level=low
```

Formatting: `uv run --all-packages --locked ruff format core web agent scripts tests` and `npm run format --prefix client`. Never reformat `instruction-sets/`.

Workflow and credential checks (Linux x86_64 or macOS arm64):

```sh
bash scripts/install_ci_tools.sh /tmp/shortcoat-tools
/tmp/shortcoat-tools/actionlint
uv run --all-packages --locked zizmor --offline --pedantic .github/workflows
/tmp/shortcoat-tools/gitleaks git --redact --no-banner --log-opts=--all .
```

The installer downloads pinned upstream archives and verifies SHA-256 before extraction. See [upstream validation](docs/UPSTREAM_VALIDATION.md). Audit commands contact public vulnerability registries with dependency identifiers; they do not upload source or applicant content. Coverage stays local or in the CI job; Codecov and other optional integrations are not connected.

The frontend lock overrides `minimatch` to `11.0.4` because the lint tooling otherwise selects an affected version ([upstream advisory](https://github.com/advisories/GHSA-g3hv-75wg-m249)). Remove this override when upstream dependencies resolve to a patched version, then rerun the frontend checks and audit.

## Contribution workflow

1. Have a human approve one scoped issue and mark it `status:ready`.
2. Create `agent/<issue-number>-<description>` from `main`; read the issue, relevant sources and path-specific instructions.
3. Implement within scope, add behavioral and failure-path tests, and run applicable checks. Stop after two unsuccessful repairs of the same error.
4. Open a draft PR using the template and link its issue. CI reruns on code and PR-description changes.
5. An independent eligible human reviews before a human merges. Agents never approve, merge or deploy.

[Bootstrap issue #1](https://github.com/MuneebHoda/ShortCoat/issues/1) and [draft PR #13](https://github.com/MuneebHoda/ShortCoat/pull/13) are the sole bootstrap exception: its setup branch is `chore/repository-bootstrap`. The one-time initial `main` commit contains original specs, shared agent instructions, SECURITY, CODEOWNERS, ignore rules and the baseline README. Updated handover sources, packs, application scaffolds, workflows, templates and supporting documentation remain in the setup PR until human merge.

See the [initial backlog](docs/INITIAL_BACKLOG.md), [quality gates](docs/QUALITY_GATES.md), [operating model](docs/ENGINEERING_OPERATING_MODEL.md), and [integration registry](docs/INTEGRATION_REGISTRY.md).

## Current enforcement limits

GitHub verified this repository private under `MuneebHoda`. Squash-only merge, automatic merged-branch deletion, disabled auto-merge, and read-only Actions defaults are active. GitHub rejected private branch protection with an upgrade-to-Pro requirement. `main` is currently unprotected. GitHub recognizes CODEOWNERS on the base branch without errors; required code-owner review is not enforced. The PR adds the verified write-access collaborator `tahanasim11` as a code owner, effective after merge.

The setup PR is authored by `MuneebHoda`. A later access readback found `tahanasim11` with write permission, so another eligible reviewer account is now available. No review has been submitted. The base branch still names only the author as code owner, so the new code-owner entry takes effect after this PR is merged. The bootstrap did not invite anyone or purchase a plan.

Project creation is blocked by missing token scope. An account owner can run `gh auth refresh -h github.com -s project`, then create a **private** Project with Backlog, Ready, In progress, In review, Blocked and Done. Until then, backlog labels and linked issues carry tracking status.

CI executes proposed workflow and script changes from the PR. Its checks and the Markdown policies cannot independently prevent a PR from weakening its own checks. Protected owner review, and eventually an independently managed required workflow if supported, are necessary enforcement boundaries. See [setup status](docs/SETUP_STATUS.md) for verified results and remaining actions.
