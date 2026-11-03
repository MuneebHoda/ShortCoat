# Initial backlog

[Bootstrap #1](https://github.com/MuneebHoda/ShortCoat/issues/1) is closed after
the owner merged PR #13. [Follow-up #21](https://github.com/MuneebHoda/ShortCoat/issues/21)
is the approved correction task on `agent/21-bootstrap-corrections`. Product
implementation still requires one explicitly approved issue per
`agent/<issue-number>-<short-description>` branch/worktree.

All issues below are **Backlog and unapproved**. Completing a dependency does not
authorize the next issue.

| ID | Independently reviewable outcome | Requirements | Dependencies |
| --- | --- | --- | --- |
| [B01](https://github.com/MuneebHoda/ShortCoat/issues/2) | Resolve remaining source decisions and contract gaps | FR-19, 33–35b, 43–47, 67–71 | Supplied handover; remaining owner decisions and missing Surgery pack. |
| [B02](https://github.com/MuneebHoda/ShortCoat/issues/3) | Document supported vendor interfaces and retention | FR-15–17, 24–25, 37, 62–66 | Official evidence and written answers; no runtime connection. |
| [B03](https://github.com/MuneebHoda/ShortCoat/issues/4) | Validate instruction packs and compute their version | FR-43–47 | Supplied read-only packs; [B01](https://github.com/MuneebHoda/ShortCoat/issues/2) decisions that affect validation. |
| [B04](https://github.com/MuneebHoda/ShortCoat/issues/5) | Implement deterministic bank-question selection | FR-67–68 | [B03](https://github.com/MuneebHoda/ShortCoat/issues/4); [B01](https://github.com/MuneebHoda/ShortCoat/issues/2) approval of proposed selection settings. |
| [B05](https://github.com/MuneebHoda/ShortCoat/issues/6) | Implement interview state transitions with a fake clock | FR-16, 19–21, 23, 26, 69 | Supplied Prompt Architecture; approved state-machine scope. |
| [B06](https://github.com/MuneebHoda/ShortCoat/issues/7) | Build the synthetic interview setup form | FR-8–9, 13; PRD §6 | Merged bootstrap and explicit approval. |
| [B07](https://github.com/MuneebHoda/ShortCoat/issues/8) | Prove microphone-only publication and local-camera isolation | FR-14, 23–25, 38 | [B02](https://github.com/MuneebHoda/ShortCoat/issues/3) client contract; synthetic media. |
| [B08](https://github.com/MuneebHoda/ShortCoat/issues/9) | Implement pilot-code sign-in and session boundary | FR-1–4, 60 | OD-10 resolved; high-risk owner approval. |
| [B09](https://github.com/MuneebHoda/ShortCoat/issues/10) | Implement allowance accounting with concurrency tests | FR-5–7, 50 | [B08](https://github.com/MuneebHoda/ShortCoat/issues/9) identity contract; high-risk owner approval. |
| [B10](https://github.com/MuneebHoda/ShortCoat/issues/11) | Implement memory-only CV and personal-statement parsing | FR-10–12, 30 | Supplied setup schema, OD-09 and high-risk owner approval. |
| [B11](https://github.com/MuneebHoda/ShortCoat/issues/12) | Validate evidence-backed report output | FR-33–42 | Supplied report schemas, [B01](https://github.com/MuneebHoda/ShortCoat/issues/2) display decisions and OD-05. |

Each issue specifies acceptance criteria, allowed/prohibited paths, verification,
dependencies and stop conditions. None permits production credentials, real
applicant data, deployment or weakening governance to pass CI.

Recommended next implementation: **[B06](https://github.com/MuneebHoda/ShortCoat/issues/7), the synthetic setup form**, after human
approval. It needs no invented prompt or vendor contract. Human-led
decision and contract work for [B01](https://github.com/MuneebHoda/ShortCoat/issues/2)/[B02](https://github.com/MuneebHoda/ShortCoat/issues/3) can proceed independently.

The supplied `docs/codex-tasks/` milestones are reference plans, not additional
approved issues. Their wider implementation/configuration requests do not
override `AGENTS.md` or this scoped backlog. Core/IM content stays unchanged;
General Surgery and unresolved vendor contracts remain blockers where needed.

The intended private Project has statuses Backlog → Ready → In progress → In
review → Blocked → Done. Creation is blocked by missing GitHub token project
scope; no Project is claimed to exist. Labels and status are tracking metadata,
not substitutes for explicit approval or access controls.
