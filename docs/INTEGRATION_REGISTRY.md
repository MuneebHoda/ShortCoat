# Integration registry

Bootstrap authorizes private GitHub repository services and local/CI tools. It
does not authorize optional services receiving private source, faculty material,
student content or credentials. Scaffold CI needs no vendor/production secrets.

| System | Purpose | Bootstrap boundary / access |
| --- | --- | --- |
| GitHub repository / Issues | Source and work tracking | Private personal `MuneebHoda/ShortCoat`; no organization or invitations. |
| GitHub Project | Private work tracking | Blocked by missing project token scope; not created. |
| Branch protection / CODEOWNERS | Review policy | The repository remains private on its current plan, without branch-protection enforcement. Main now contains verified owners `MuneebHoda` and `tahanasim11` after PR #13 was merged. Human scope/review/merge decisions remain required by policy. |
| GitHub Actions | Checks and aggregate status | Read-only default token and inability to approve PRs verified; no vendor secrets or deployment. |
| Dependabot | Update PRs | Active on main after PR #13 merged. One bot for supported uv, npm and Actions manifests; no auto-merge. Metadata exception never waives code/security checks. |
| Ruff / mypy / pytest | Python checks | Locked workspace, synthetic fixtures, local coverage. |
| TypeScript / ESLint / Vitest / Vite | Client checks | npm lockfile and local coverage. |
| Gitleaks / actionlint / zizmor | Secret and workflow checks | Local/CI tools with reviewed versions and upstream-verified artifacts. |
| Python / npm vulnerability audits | Dependency advisories | Dependency metadata sent to advisory services; no source or applicant content. Use actual lockfiles. |
| CodeRabbit (observed) | Advisory PR check and generated summary | On November 3, 2026, PR #13 has a successful `CodeRabbit` check from App `coderabbitai` and generated description content. This differs from the original out-of-scope documentation. This follow-up preserves the integration and does not change or independently verify its installation permissions. It is not human approval. |

The owner has chosen the current private plan with automatic CI and human issue
approval, scope review and merge decisions. Branch protection is not enforced;
upgrading the plan is not a prerequisite. Issue labels are tracking metadata,
not independent authorization. No integration settings are changed by this
follow-up.

## Optional integration backlog

These entries are optional proposals, distinct from the CodeRabbit activity
observed above. A separate approved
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
| LiveKit | Agent/media transport and, under decision D1 (2026-11-12), **hosting of the interview agent process** | Separate dev/prod projects, verified grants/recording controls and approved synthetic credentials. Under D1, LiveKit Cloud builds and runs the agent image: the build context it receives contains the confidential instruction packs (`instruction-sets/`), and the running agent holds applicant context, CV-derived profile, transcript and report in process memory during each interview. Agent secrets (Soniox, Anthropic, shared secret) are stored in LiveKit's secrets management. **Flagged for vendor and privacy review; not approved.** Needs: LiveKit's terms for hosted agent processes and build artifacts (retention of uploaded build contexts, images, logs), production project readback (observability, recording, Egress, log drains off) and an accurate privacy notice. See [LiveKit deploy procedure](LIVEKIT_DEPLOY.md) and [privacy verification](PRIVACY_VERIFICATION.md). |
| Soniox / Boston Health AI / LLMs | Speech/avatar/inference | Verified contracts, written retention terms, costs and explicit connection approval; [B02](https://github.com/MuneebHoda/ShortCoat/issues/3). |

CodeRabbit configuration remains outside this follow-up's scope. Preserve its
existing settings. Do not configure a competing dependency-update bot.
