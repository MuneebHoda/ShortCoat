# Integration registry

Bootstrap authorizes private GitHub repository services and local/CI tools. It
does not authorize optional services receiving private source, faculty material,
student content or credentials. Scaffold CI needs no vendor/production secrets.

| System | Purpose | Bootstrap boundary / access |
| --- | --- | --- |
| GitHub repository / Issues | Source and work tracking | Private personal `MuneebHoda/ShortCoat`; no organization or invitations. |
| GitHub Project | Private work tracking | Blocked by missing project token scope; not created. |
| Branch protection / CODEOWNERS | Review policy | Private-plan protection remains blocked. Base CODEOWNERS recognition is verified (`errors: []`); it names only `MuneebHoda`. Separate user `tahanasim11` has verified write access and can independently review; adding that account as code owner is pending merge. No approval has been received. |
| GitHub Actions | Checks and aggregate status | Read-only default token and inability to approve PRs verified; no vendor secrets or deployment. |
| Dependabot | Update PRs | One bot for supported uv, npm and Actions manifests; no auto-merge. Metadata exception never waives code/security checks. |
| Ruff / mypy / pytest | Python checks | Locked workspace, synthetic fixtures, local coverage. |
| TypeScript / ESLint / Vitest / Vite | Client checks | npm lockfile and local coverage. |
| Gitleaks / actionlint / zizmor | Secret and workflow checks | Local/CI tools with reviewed versions and upstream-verified artifacts. |
| Python / npm vulnerability audits | Dependency advisories | Dependency metadata sent to advisory services; no source or applicant content. Use actual lockfiles. |

## Optional integration backlog

These are options, not installed repository integrations. A separate approved
issue must name the owner, transmitted data, permissions, retention, costs and
removal procedure before connection.

| Integration | Purpose | Required authorization / review |
| --- | --- | --- |
| Codecov | Hosted coverage comparison | Private-source/coverage upload and repository access. Local coverage initially. |
| Mainplane | Worker coordination | Private workspaces, worker identities and least-privilege credentials. |
| Ponytail | Minimal-change guidance | Review instructions/hooks and execution access before repository installation. Session guidance is not an integration or security control. |
| Codex review / other AI PR review | Advisory review | Private-code model processing and App access; never independent human approval. |
| Promptfoo | Synthetic behavior regression | Review local/hosted mode; no real transcripts or confidential prompt upload without authorization. |
| OpenTelemetry / Sentry | Operational metadata | Approved allowlist, redaction tests, retention and destination access; no content bodies. |
| Replit | Web/API hosting | Separate deployment approval, private-source access, secrets and retention review. |
| LiveKit | Agent/media transport | Separate dev/prod projects, verified grants/recording controls and approved synthetic credentials. |
| Soniox / Boston Health AI / LLMs | Speech/avatar/inference | Verified contracts, written retention terms, costs and explicit connection approval; [B02](https://github.com/MuneebHoda/ShortCoat/issues/3). |

CodeRabbit is out of scope. Do not configure a competing dependency-update bot.
