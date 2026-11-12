# ShortCoat: Replit Agent guidance

This file is subordinate to [AGENTS.md](AGENTS.md). It does not grant approval,
override protected paths, or create an access-control boundary. Follow
[Start an approved issue](docs/START_APPROVED_ISSUE.md) and the source precedence
there: PRD, Technical Specification, Prompt Architecture, decisions and
path-specific instructions. Stop on conflicts or missing contracts.

## Issue-first work

1. Search existing **GitHub issues, open and closed**, before proposing work.
   Reuse the appropriate issue; do not create duplicate product work.
2. If none fits, draft an issue for the owner's approval with requirements,
   scope, allowed/prohibited files, acceptance tests, dependencies, privacy impact
   and stop conditions. Do not submit it to GitHub without authorization.
3. Implementation requires explicit human approval of that issue and scope.
   A backlog item, editable label, Replit task status, checkpoint, or AI review
   is not approval. Record the approval reference in the PR.
4. Work on one approved issue in its own `agent/<number>-<slug>` branch and
   isolated task/worktree based on freshly fetched `origin/main`. Preserve
   existing changes. Do not let tasks edit a shared checkout, import demo
   shortcuts, or automatically integrate task output.
5. Before editing, state affected files, approach and tests. Seek separate
   approval for protected files, architecture changes or expanded scope.
6. Run applicable [README checks](README.md#checks), including behavior and
   failure-path tests for code changes. Never weaken a gate. After two failed
   repairs of the same error, stop with evidence.
7. Commit and push only the issue feature branch. Never push to `main`, force
   push, self-approve, enable auto-merge, merge, or deploy. Open a **draft PR**
   using the repository template and `Closes #<approved-issue>`.
8. Inspect GitHub Actions for the exact pushed commit. Every mandatory job and
   `required-ci` must pass; local checks and checkpoints are not substitutes.
   Hand off files, tests, SHA, PR, CI results, limitations and manual steps.
   Stop for human review and approval before any merge.

## Architecture and privacy

- Python 3.12 / uv workspace: `core/` shared contracts and instruction logic,
  `web/` FastAPI, `agent/` LiveKit worker; `client/` React/TypeScript/Vite.
  Use repository-pinned uv and Node versions from README/CI and locked packages.
- Use explicit types, Pydantic validation, pytest/Ruff/mypy and client
  formatting/type/lint/Vitest/build checks. Keep changes small and scoped.
- Synthetic mock data is the default for development verification. Real vendor
  tests, credential changes, migrations, paid resources and publishing each need
  separate explicit authorization. Starting the worker can contact vendors.
- Never inspect or print secret values. Keep secrets, confidential instruction
  packs and private content out of client bundles, Git, logs, issues and PRs.
  CVs, statements, plans, transcripts, audio/video and reports remain ephemeral;
  only approved metadata may persist. Do not alter auth, privacy holds, recording,
  safety limits, retention or protected files without their separate approval.
- Preserve instruction packs byte-for-byte; keep camera frames local and publish
  microphone audio only. Enforce output guards and authorization in code.

## Development is not release approval

Use [Replit development and restricted staging](docs/REPLIT_DEVELOPMENT.md).
The intended sequence is isolated development → GitHub draft PR and CI → human
review → separately approved restricted staging → authorized synthetic smoke
checks → separate human production approval.

Use separate staging and production projects, databases, vendor resources and
secret inventories. Promote an exact reviewed SHA, never arbitrary editor state.
Issue #91 documents governance and staging preparation only; Issue #48 owns
release packaging, deployment automation and rollback implementation.

Hosting is decided (D1 in [decisions](docs/DECISIONS.md#release-and-pilot-operations)):
a Replit Reserved VM runs only the web API and built client, as **one** uvicorn
process (`--workers 1`), with health at `/api/health`. The interview agent runs on
LiveKit Cloud, never on the VM. Never run migrations from the build or run
command: Alembic is the only schema authority and migrations run by hand while
drained (D4); keep Replit managed schema publishing off. The reference
configuration is `packaging/replit-staging.toml.example`. Starting a local agent
worker in a Replit workspace is a development tool only and can contact vendors.

Markdown and editable CI do not enforce permissions. Main-branch protection,
private staging entitlement and deployment-trigger access must be verified
independently. If a control is unavailable, report the manual gate or blocker;
never claim that a manual button or task status enforces human approval.
