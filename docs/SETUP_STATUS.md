# Bootstrap verification

Repository: [MuneebHoda/ShortCoat](https://github.com/MuneebHoda/ShortCoat), verified
private on November 3, 2026. The owner merged [bootstrap PR #13](https://github.com/MuneebHoda/ShortCoat/pull/13)
and closed issue #1 during this follow-up. The user's authorized fallback is
[issue #21](https://github.com/MuneebHoda/ShortCoat/issues/21) on
`agent/21-bootstrap-corrections`, with [follow-up PR #22](https://github.com/MuneebHoda/ShortCoat/pull/22) left unmerged for human review.

## Changes on main and in the follow-up

Initial main commit `363da84ff3dbf155442ca6bca4ef3efccbbb4d1a` contains the original supplied PRD/Technical Spec, shared AGENTS/CLAUDE instructions, SECURITY, CODEOWNERS, ignore rules and baseline README. Its complete tree and history passed Gitleaks before the first push. No subsequent changes were pushed directly to main.

Main now contains the user-approved revised handover documents, unchanged instruction packs, the three-package Python workspace and React client, lockfiles, tests, CI, issue forms, PR template, Dependabot, backlog and supporting documentation through the human merge `f0563bcd093d25503f6a2e30aa0c3dcdb0847ef7`. The follow-up branch contains only the corrections described below. Thirty-five imported handover/content files were compared byte for byte with their source. The original extracted source folder is retained locally and ignored.

## Current operating decision

The owner authorized continuing privately on the current GitHub plan. CI runs
automatically. Issue approval, scope review and the merge decision remain
human-reviewed in this phase. Main is unprotected; this known limitation does
not make Pro activation a prerequisite for approved work. Labels are editable
tracking metadata, not independent authorization. No plan, visibility, ownership
or integration setting is changed by this follow-up.

PR #13 was fetched open, unmerged and ready for review at
`c157b8a709f0681c3baf7279b61c7f56f1d160e4`; the local branch had no edits or
remote divergence. The owner then merged it at 17:15:16 UTC (11:15:16 a.m. Central). The agent did
not alter its review status or description, and continued through the explicitly
authorized follow-up issue/branch. The GitHub check list now includes `CodeRabbit` from App `coderabbitai`,
contrary to the original out-of-scope documentation. See the corrected
[integration registry](INTEGRATION_REGISTRY.md); no App configuration was changed.

## Protection readback

| Protection or setting | Status | Evidence / remaining action |
| --- | --- | --- |
| Private visibility and personal owner | verified active | GitHub readback confirms owner `MuneebHoda`, `private=true`, and `visibility=private`. |
| Squash merging only | verified active | Squash enabled; merge commits and rebase merging disabled. |
| Delete merged branches | verified active | `delete_branch_on_merge=true`. |
| Auto-merge disabled | verified active | `allow_auto_merge=false`. |
| Read-only default Actions token | verified active | `default_workflow_permissions=read`; workflow approval permission false. |
| PRs required on main | unavailable | Protection API returned HTTP 403 requiring GitHub Pro for this private repository; branch readback `protected=false`. |
| Required aggregate CI enforcement | unavailable | CI runs automatically; this plan does not enforce `required-ci` as a merge requirement. |
| Independent human review | manual | Existing collaborator `tahanasim11` has verified write access and can review the follow-up. The author cannot self-approve. |
| Required code-owner review | unavailable | Plan protection remains unavailable; CODEOWNERS now names both verified owners, but does not enforce review alone. |
| Stale approval dismissal and last-push approval | unavailable | Included in attempted policy; GitHub rejected the protection request. |
| Resolved review conversations | unavailable | Included in attempted policy; same plan block. |
| No force pushes, branch deletion, admin/agent bypass | unavailable | Attempted `allow_force_pushes=false`, `allow_deletions=false`, `enforce_admins=true`; no rule became active. |
| CODEOWNERS file and recognition | verified active | Exists on main, covers sensitive paths, and GitHub now returns `errors: []`. |
| Additional code owner | verified active | The human merge of PR #13 added existing write-access collaborator `tahanasim11` to main. |
| CI workflow, issue forms, PR template, Dependabot | verified active | Present on main after PR #13 merged; Dependabot branches/checks were observed. |
| Private Project | unavailable | Current token lacks project scope; no Project was created. |

Official GitHub documentation describes [private branch-protection plan availability](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches). The repository was kept private; the bootstrap initiated no paid plan or collaborator invitation. A later readback detected the already-added reviewer account.

Automatic CI and human review remain the current controls. GitHub does not enforce required PRs/checks, approvals, conversation resolution, stale-approval dismissal, or force-push/deletion restrictions on main. An editable workflow can change its own checks. These limits are documented rather than replaced with a custom authorization service or label-based security boundary.

## Earlier bootstrap verification

Local checks passed: locked uv/npm installs, Ruff lint/format, mypy, 32 Python tests (3 API plus 29 governance), three Vitest tests, frontend lint/format/types/build, Gitleaks, actionlint, zizmor, and Python/npm dependency audits. Coverage is collected without a threshold; tiny scaffold coverage is not product assurance. The upstream Starlette TestClient emits a deprecation warning; checks pass.

[GitHub Actions run 41677179332](https://github.com/MuneebHoda/ShortCoat/actions/runs/41677179332) completed successfully for implementation commit `7639d317b8fa62e43ac291d61dea4b69f1e1ac85`. All six jobs passed: python, client, governance, security, dependencies and required-ci. No required job was skipped. The PR metadata step resolved issue #1 through GitHub, and the Linux tool downloads passed checksum verification. The prior final bootstrap run [41677795541](https://github.com/MuneebHoda/ShortCoat/actions/runs/41677795541) also passed at `c157b8a709f0681c3baf7279b61c7f56f1d160e4`. These are historical results; follow-up evidence is recorded separately below.

## Bootstrap follow-up corrections

Python discovery now searches `core`, `web`, `agent` and root `tests`. The standard
command uses bare `--cov`, preserving the single coverage source list in
`pyproject.toml`: `core/matchwise_core`, `web/matchwise_web`,
`agent/matchwise_agent`, and `scripts`. Directory sources also measure files that
have not been imported, including the existing empty package markers.
No coverage threshold or artificial product test was added. Disposable fixtures
insert deliberate package-local failures in the previously excluded core/agent
locations and verify collection plus failure of the standard invocation.

[Start an approved issue](START_APPROVED_ISSUE.md) provides the working guide and
copyable prompt. Imported milestone documents, authoritative specs and instruction
packs remain unchanged. Their missing plan-file references, obsolete numbered
sections and old branch convention are explained by the new guide.

### Follow-up local results

The documented Python checks passed with uv 0.13.7 and Python 3.12.13: locked
workspace sync, Ruff lint and format, mypy (12 files), the standard pytest command
(34 passed), repository checks, actionlint and offline/pedantic zizmor. Coverage
lists all four configured source trees; empty package markers contain zero
statements and are not evidence of implemented product behavior. No dependency
or coverage threshold changed. The existing Starlette deprecation warning remains.

The existing local `.venv` failed to import its editable web package. A generated
`.pth` metadata repair did not resolve it, so verification used a clean temporary
environment with `UV_PROJECT_ENVIRONMENT=/tmp/shortcoat-followup-venv` and
`UV_CACHE_DIR=/tmp/shortcoat-uv-cache`, without a tracked-code workaround. The uv
0.13.7 macOS archive was checked against both its official release digest and
published checksum before execution. CI uses its own clean environment.

| Disposable fixture | Observed standard invocation | Old-config control |
| --- | --- | --- |
| `core/tests/test_synthetic_failure.py` | 2 collected, 1 failed / 1 passed, exit 1; failing node ID verified. | Nested command exits 0 and the regression test fails. |
| `agent/tests/test_synthetic_failure.py` | 2 collected, 1 failed / 1 passed, exit 1; failing node ID verified. | Nested command exits 0 and the regression test fails. |

Each fixture includes a passing root governance test so pytest's empty-collection
fallback cannot hide the original omission. The copied real configuration is
used without explicit test paths. Guide links/headings and unchanged imported
sources were checked.

### Follow-up remote results

[GitHub Actions run 41683176667](https://github.com/MuneebHoda/ShortCoat/actions/runs/41683176667)
passed for correction commit `cfbbef14e55eaf3d5b1a6c7d1cfdbf8dd62d1f33`. All six
jobs ran successfully: python, client, governance, security, dependencies and
required-ci. None was skipped. This is separate from the local results above;
the unchanged frontend and dependency checks also passed remotely.

The evidence-only documentation commit triggers CI again. Its exact-head result
is available in [PR #22 checks](https://github.com/MuneebHoda/ShortCoat/pull/22/checks)
and is verified at handoff. The original PR #13 remains closed and unmodified.

## Human handoff

- Continue on the current private plan. Review issue scope and changes, verify CI for the exact proposed commit, and make the merge decision manually. No plan upgrade is required.
- Have an eligible independent human review the follow-up PR. `tahanasim11` has write access and is now a code owner on main; the author cannot approve their own PR.
- For Project creation, run `gh auth refresh -h github.com -s project`. Create a private Project, verify visibility, and use Backlog, Ready, In progress, In review, Blocked, Done. Add [the initial backlog](INITIAL_BACKLOG.md); product issues remain unapproved.
- Leave this PR unmerged until human review. The documented enforcement limitation is accepted for this phase; deployment still requires separate authorization.

A PR can change the workflow/scripts that evaluate it. CODEOWNERS and Markdown policy cannot prevent that alone; humans must review scope and enforcement changes. This follow-up adds no dependency, applicant material, vendor integration, production deployment or product behavior, and preserves existing integration settings.
