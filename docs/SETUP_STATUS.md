# Bootstrap verification

Repository: [MuneebHoda/ShortCoat](https://github.com/MuneebHoda/ShortCoat), verified private on November 3, 2026. [Issue #1](https://github.com/MuneebHoda/ShortCoat/issues/1) is the only approved implementation task. [Draft setup PR #13](https://github.com/MuneebHoda/ShortCoat/pull/13) remains unmerged.

## Changes on main and in the PR

Initial main commit `363da84ff3dbf155442ca6bca4ef3efccbbb4d1a` contains the original supplied PRD/Technical Spec, shared AGENTS/CLAUDE instructions, SECURITY, CODEOWNERS, ignore rules and baseline README. Its complete tree and history passed Gitleaks before the first push. No subsequent changes were pushed directly to main.

The setup branch contains the user-approved revised handover documents, unchanged instruction packs, the three-package Python workspace and React client, lockfiles, tests, CI, issue forms, PR template, Dependabot, backlog and supporting documentation. Thirty-five imported handover/content files were compared byte for byte with their source. The original extracted source folder is retained locally and ignored.

## Protection readback

| Protection or setting | Status | Evidence / remaining action |
| --- | --- | --- |
| Private visibility and personal owner | verified active | GitHub readback confirms owner `MuneebHoda`, `private=true`, and `visibility=private`. |
| Squash merging only | verified active | Squash enabled; merge commits and rebase merging disabled. |
| Delete merged branches | verified active | `delete_branch_on_merge=true`. |
| Auto-merge disabled | verified active | `allow_auto_merge=false`. |
| Read-only default Actions token | verified active | `default_workflow_permissions=read`; workflow approval permission false. |
| PRs required on main | blocked | Protection API returned HTTP 403 requiring GitHub Pro for this private repository; branch readback `protected=false`. |
| Required aggregate CI gate | blocked | Workflow is in the PR; selecting `required-ci` as a merge requirement requires supported branch protection. |
| One independent approval and code-owner review | blocked | Only collaborator is owner/PR author `MuneebHoda`; an author cannot independently approve their own PR. Plan protection also unavailable. |
| Stale approval dismissal and last-push approval | blocked | Included in attempted policy; GitHub rejected the protection request. |
| Resolved review conversations | blocked | Included in attempted policy; same plan block. |
| No force pushes, branch deletion, admin/agent bypass | blocked | Attempted `allow_force_pushes=false`, `allow_deletions=false`, `enforce_admins=true`; no rule became active. |
| CODEOWNERS file | verified active | Exists on main with the verified admin username covering all files and sensitive paths. |
| GitHub CODEOWNERS recognition/enforcement | blocked | Errors endpoint returned HTTP 404; recognition could not be verified. Do not equate file presence with enforcement. |
| CI workflow, issue forms, PR template, Dependabot | pending merge | Validated setup-branch files; default-branch activation awaits human merge. |
| Private Project | blocked | Current token lacks project scope; no Project was created. |

Official GitHub documentation describes [private branch-protection plan availability](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches). The repository was kept private; no paid plan or collaborator invitation was initiated.

The intended protection requires `required-ci` from the GitHub Actions app, strict up-to-date checks, one code-owner approval, stale-approval dismissal, last-push approval, resolved conversations, and admin enforcement, with force pushes and deletion disabled. Do not claim this policy is active until a future API readback confirms it.

## Verification

Local checks passed: locked uv/npm installs, Ruff lint/format, mypy, 32 Python tests (3 API plus 29 governance), three Vitest tests, frontend lint/format/types/build, Gitleaks, actionlint, zizmor, and Python/npm dependency audits. Coverage is collected without a threshold; tiny scaffold coverage is not product assurance. The upstream Starlette TestClient emits a deprecation warning; checks pass.

[GitHub Actions run 41677179332](https://github.com/MuneebHoda/ShortCoat/actions/runs/41677179332) completed successfully for implementation commit `7639d317b8fa62e43ac291d61dea4b69f1e1ac85`. All six jobs passed: python, client, governance, security, dependencies and required-ci. No required job was skipped. The PR metadata step resolved issue #1 through GitHub, and the Linux tool downloads passed checksum verification. The final documentation/PR-metadata update triggers another run; its result is available in the [PR checks](https://github.com/MuneebHoda/ShortCoat/pull/13/checks).

## Required human actions

- Decide whether to upgrade to GitHub Pro separately, then apply and read back the intended main protection. Do not make the repository public to enable it.
- Separately authorize another eligible human reviewer and code owner; the current owner-authored PR cannot receive independent approval from its author.
- For Project creation, run `gh auth refresh -h github.com -s project`. Create a private Project, verify visibility, and use Backlog, Ready, In progress, In review, Blocked, Done. Add [the initial backlog](INITIAL_BACKLOG.md); product issues remain unapproved.
- Review the draft setup PR and resolve the governance limitations before relying on enforcement. Merging and deployment remain human decisions.

A PR can change the workflow/scripts that evaluate it. CODEOWNERS and Markdown policy cannot prevent that alone; supported branch protections and independent owner review are needed. No vendor secrets, applicant material, optional code-sharing integration, production deployment or product implementation was introduced.
