# Bootstrap upstream validation

Checked on November 3, 2026 for issue #1. The extracted starter did not include its advertised `.github` workflow files; this PR supplies validated configuration instead. The authoritative product documents and faculty packs are not tool-installation sources.

## Action pins

Resolved GitHub Git References and Git Tags API responses, then read the pinned action definition. Each workflow uses a full commit SHA; release comments allow Dependabot to follow the correct major line.

| Action | Verified commit | Upstream |
| --- | --- | --- |
| `actions/checkout` v4 | `11d5960a326750d5838078e36cf38b85af677262` | [Commit](https://github.com/actions/checkout/commit/11d5960a326750d5838078e36cf38b85af677262) |
| `actions/setup-node` v4 | `49933ea5288caeca8642d1e84afbd3f7d6820020` | [Commit](https://github.com/actions/setup-node/commit/49933ea5288caeca8642d1e84afbd3f7d6820020) |
| `astral-sh/setup-uv` v6 | `d0cc045d04ccac9d8b7881df0226f9e82c39688e` | [Commit and action inputs](https://github.com/astral-sh/setup-uv/blob/d0cc045d04ccac9d8b7881df0226f9e82c39688e/action.yml) |

The setup-uv v6 reference is an annotated tag; the commit above is its resolved target, not the tag object. It supports explicit `version`, `checksum`, `python-version`, and cache controls. Cache writes are disabled. Checkout does not persist credentials.

## Binary verification

`bash scripts/install_ci_tools.sh /tmp/shortcoat-tools` downloads release archives to that directory, checks pinned SHA256 values before extracting only the executable, and fails on download/checksum/platform errors. Tests exercise rejection of a corrupted archive. Linux values came from both official asset digests and release checksum files; macOS archives were downloaded and checked against both before execution.

| Archive | SHA256 |
| --- | --- |
| Gitleaks 8.30.1 Linux x64 | `551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb` |
| Gitleaks 8.30.1 macOS arm64 | `b40ab0ae55c505963e365f271a8d3846efbc170aa17f2607f13df610a9aeb6a5` |
| actionlint 1.7.12 Linux amd64 | `8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8` |
| actionlint 1.7.12 macOS arm64 | `aba9ced2dee8d27fecca3dc7feb1a7f9a52caefa1eb46f3271ea66b6e0e6953f` |
| uv 0.13.7 Linux x86_64 GNU | `c5221ff41b7892bfc223543883600125f6a47fe845093e0f5bdff4f359196d83` |

Sources: [Gitleaks release](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1), [actionlint release](https://github.com/rhysd/actionlint/releases/tag/v1.7.12), [uv release](https://github.com/astral-sh/uv/releases/tag/0.13.7). Node 24.15.0 is explicit in CI; setup-node retrieves the official release. Python is pinned to the 3.12 family, with patch updates permitted. Python and JavaScript packages are locked with registry hashes/integrities in `uv.lock` and `client/package-lock.json`.

## Commands and configuration

- [GitHub issue-form syntax](https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests/syntax-for-issue-forms): form name/description/body, unique IDs, textarea required validations, and checkbox option validation match the official syntax. `scripts/repo_checks.py` validates the subset used here; it is not a replacement for GitHub's renderer. Forms activate from the default branch after merge.
- [Supported Dependabot ecosystems](https://docs.github.com/en/code-security/reference/supply-chain-security/supported-ecosystems-and-repositories): `uv`, `npm`, and `github-actions` are supported. This repository uses one updater. No auto-merge is configured.
- [uv command reference](https://docs.astral.sh/uv/reference/cli/): `uv audit --locked` audits the lockfile and includes dependency groups by default. No vulnerabilities are ignored. JavaScript uses `npm audit --package-lock-only --audit-level=low`.
- Gitleaks CLI help confirms `git --redact --no-banner --log-opts=--all .`. Full Git history is fetched in the security job; secret text is redacted.
- actionlint validates workflow expressions and Actions syntax. Ruff covers the Python implementation and test directories (`core web agent scripts tests`), preserving supplied Markdown specifications and their illustrative code blocks byte-for-byte. Locked zizmor runs offline with pedantic checks; it requires no additional GitHub token or hosted service.

## PR metadata policy

Every normal PR needs all template sections populated and a closing reference to an accessible repository issue. The read-only token verifies that the reference is an issue rather than another PR. PR text is parsed as data and never interpolated into shell code or printed. `edited`, `synchronize`, `opened`, `reopened`, and `ready_for_review` events rerun validation.

A narrowly scoped exception accepts standard Dependabot descriptions only when the PR author and event sender both match GitHub's verified `dependabot[bot]` identity (ID 49699333, type Bot), the branch is a same-repository `dependabot/` branch, and every changed path is a listed Python/npm manifest or lockfile. Changes to workflows, policy, application code, and mixed PRs require normal metadata. Human edits/synchronizations on a dependency PR must provide complete metadata. All CI, CODEOWNERS and human review requirements still apply. GitHub Actions dependency PRs require a human to complete the template because workflows are protected governance code.

## Enforcement limits

`required-ci` runs with `always()` and fails if any of the five required jobs is absent, cancelled, skipped, or unsuccessful. Missing manifests fail both their tool commands and the governance check. Unit tests cover these failures. No `continue-on-error`, conditional app jobs, or vendor credentials are used.

These checks execute repository code from the proposed PR. A PR can change its own workflow/checker/tests; Markdown and successful CI do not prevent changes to the checks themselves. The owner has chosen to remain private on the current plan, with automatic CI and human issue approval, scope review and merge decisions. Branch protection remains unenforced, and upgrading the plan is not a prerequisite. Editable labels are not independent authorization. PR CI has only read access, with `issues: read` limited to the governance job.
