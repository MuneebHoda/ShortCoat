# Quality gates

The merged bootstrap supplies these checks on `main`. Approved [follow-up issue
#21](https://github.com/MuneebHoda/ShortCoat/issues/21) corrects Python discovery
and coverage in its separate PR. Implementation, actual run results and GitHub
enforcement are separate facts: consult the PR run and setup handover.
A local pass or valid YAML does not prove a passing Actions run or active branch
protection. The repository stays private on the current plan: CI runs automatically,
while issue approval, scope review and the merge decision remain human-reviewed.
Pro activation is not a prerequisite for this phase.

| Bootstrap gate | Required behavior |
| --- | --- |
| Python | Frozen uv workspace install; Ruff lint/format; mypy; pytest discovers tests across core, web, agent and root governance tests. Shared coverage includes all three packages plus scripts. Missing manifests or failed tests fail. |
| Client | Locked npm install; TypeScript, ESLint, Vitest coverage and production build. Missing manifests or tests fail. |
| Secrets | Gitleaks history scan with redacted output. No credentials or real applicant content. |
| Workflows | actionlint syntax/expression checks and zizmor security checks; verified full-SHA Action pins. |
| Dependencies | Audit Python resolved by `uv.lock` and JavaScript in `client/package-lock.json`; unsupported formats must not silently skip. |
| Governance | Required files, issue forms and PR metadata; relevant metadata changes rerun validation. |
| Aggregate | Stable `required-ci` passes only when every required job succeeds; skipped, missing, cancelled or failed required jobs fail. |

PR jobs use read-only token permissions, bounded runtimes and cancellation of
superseded runs, with no vendor/production secrets. Do not use
`continue-on-error`, manifest-existence skips, blanket security exclusions or
privileged execution of untrusted PR code to obtain green CI.

Dependabot may use a narrow metadata exception for the verified bot actor and
permitted dependency paths. Build, test, audit, secret and workflow checks still
apply. Human PRs retain issue, purpose, specification, tests, privacy, risk and
contribution metadata.

## Later feature gates

These are requirements for future approved issues, not implemented scaffold
coverage.

| Feature | Required verification |
| --- | --- |
| Instruction packs | Exact schemas, stable hashes and no frontend/API disclosure. |
| Selection / agent | Seeded draws; fake-clock phases, interruptions, caps, pauses and hard stops; control/output text guarded before speech. |
| Auth / allowance / tickets | Failure, replay, expiry, concurrent-start, refund and authorization tests. |
| CV / personal statements | Size/type/malformed input; prove no disk/database/log persistence; untrusted text remains data. |
| Reports | Evidence and unsupported-fact checks, half-point/not-assessed rules and approved partial behavior; no persistence or match claims. |
| Browser media | Playwright synthetic media, mic-only publication, local camera isolation, permissions, keyboard and captions. |
| Deployment | Synthetic vendor/device tests, metadata-only observability, matching instruction versions, retention signoff and rollback; separate release authorization. |

## Coverage and enforcement limits

The standard local and CI Python test command is:

```sh
uv run --all-packages --locked pytest --cov --cov-report=term-missing --cov-report=xml
```

`pyproject.toml` supplies test discovery and coverage sources for `matchwise_core`,
`matchwise_web`, `matchwise_agent`, and `scripts`; command-line source overrides
must not narrow them. Disposable regression fixtures prove failing tests in
`core/` and `agent/` are collected and make the standard invocation fail.

Collect Python and Vitest coverage now. No meaningful product threshold is
claimed for a health endpoint and minimal client. Establish reviewed thresholds
as substantive code develops. Privacy/prohibited-behavior tests remain mandatory
regardless of percentages. Hosted coverage requires separate authorization.

CODEOWNERS covers workflows/enforcement scripts, but a PR can propose changes to
the checks judging it. On the current plan, `main` is unprotected and these checks
do not enforce the human approval or merge decision. An editable issue label is
tracking metadata, not an independent security boundary. Humans review approved
scope, the submitted diff and CI results for the exact commit before merging.

GitHub recognizes CODEOWNERS on `main` with both verified collaborators,
`MuneebHoda` and `tahanasim11`. The latter has write access and can independently
review owner-authored changes. No review approval is claimed for the follow-up
PR. AI review is advisory. Use [Start an approved issue](START_APPROVED_ISSUE.md)
for the active workflow; imported milestone prompts remain unchanged planning
references.
