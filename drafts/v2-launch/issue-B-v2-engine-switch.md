# DRAFT ISSUE B

**Title:** [v2][HIGH RISK] Add a trusted, default-v1 conversation engine selection with rollback

**Labels:** `type:agent-task`, `component:agent`, `priority:P1`, `risk:high`, `status:backlog`

> #147 was closed by PR #167, which only added a test plan
> (`docs/PILOT_SETUP_CHECKLIST.md`, section "Issue 147: offline feature-gate
> preparation"). No switch exists. Today `room_controls.py:55` and
> `interview.py:1657` build the coordinator without a version, so every live
> interview runs v1.

---

### Design decision needed before coding

The checklist requires that the selection source, trusted authorization, validation
and rollout boundary be defined and approved first. Two options:

| | Option 1: worker-level agent setting (recommended for the first synthetic pilot) | Option 2: per-session choice by the web API |
| --- | --- | --- |
| How | One non-secret agent setting read once at worker start. Every new session on that worker uses it. | The trusted web API decides per session and sends it inside the server-built context envelope the agent already validates. |
| Rollback | Change the setting and restart the worker. New sessions get v1. Running sessions keep their engine. | Change the server rule. Next sessions get v1. |
| Production guard | Refuse to start with v2 when `app_env` is `production` unless a separately approved release change lifts that. | Same, enforced on the server. |
| Size | Small. Agent only: `config.py`, `room_controls.py`, `bound_runtime.py` and tests. | Larger. Touches web API and internal API authorization, which are protected paths. |
| Good for | A dev-only synthetic pilot. | A later pilot with chosen student cohorts. |

Either way: browser, room or client metadata can never choose the engine, and a
setting being on is not the same as a human safety approval. The approval record
stays separate.

Chosen option: __________ Approved by: __________ Date: __________

### Requirement reference

- `AGENTS.md`: "In explicitly enabled and owner-approved v2, code creates eligible shortlists and validates..."
- `docs/DECISIONS.md` 2026-11-20 entries: v1 remains the default; v2 is opt-in.
- `docs/PILOT_SETUP_CHECKLIST.md`, "Issue 147: offline feature-gate preparation", proposed test table.
- PRD FR-15 to FR-32 (as cited by #147).

### Acceptance criteria

- [ ] Missing selection (today's launch) uses v1.
- [ ] Explicit v1 keeps current behavior with one coordinator and one state instance.
- [ ] Unknown or malformed selection never silently turns on v2. It fails with a fixed configuration error (or the documented v1 fallback, whichever the design approves).
- [ ] Unauthorized v2, including production without separate approval, cannot start. No provider fallback, no weakened auth.
- [ ] Approved synthetic v2 selection creates exactly one v2 coordinator with validated shortlists and the correct Director input binding.
- [ ] Untrusted client, room or version metadata cannot override the selection.
- [ ] Missing prerequisites or invalid shortlists leave no half-started v2 session, no content leak and no stray provider call.
- [ ] Resume and reconnect keep the session's original engine and state.
- [ ] Rollback to v1: new sessions use v1; no engine change mid-session.
- [ ] Only a non-content engine/version indicator is added for observability. No new analytics subsystem.
- [ ] Privacy guards, evidence attribution, cleanup and control tests pass for both engines.

### Allowed scope (Option 1)

- `agent/matchwise_agent/config.py`, `room_controls.py`, `bound_runtime.py`
- Their existing tests, for example `agent/tests/test_agent_config.py`, `agent/tests/test_bound_runtime.py`
- Release allowlists or shared settings only if the approved design needs them, with that scope approved separately.

### Prohibited changes

- Changing the default away from v1.
- Enabling v2 in production or in any deployed environment.
- `client/**`, `web/**` (unless Option 2 is approved in a separate scoped issue), `instruction-sets/**`, `.github/**`, deployment configuration, secrets.
- Any "magic approval flag" or treating an environment variable as human safety approval.
- Weakening or skipping existing tests.

### Required verification

```
uv run --all-packages --locked ruff check core web agent scripts tests
uv run --all-packages --locked ruff format --check core web agent scripts tests
uv run --all-packages --locked mypy core web agent scripts tests
uv run --all-packages --locked pytest --cov --cov-report=term-missing
```
All exact-head CI jobs green. Offline only. No live provider calls.

### Dependencies and approval

1. Selection design approved (table above).
2. Taha's approval of the #146 policy (approval sheet). The checklist says the switch stays a plan until that prerequisite and the launch contract are approved.
3. Issue A merged before **any** v2 session runs outside offline tests, including the synthetic pilot's V2-SAFETY case.

Creating this issue does not approve the work.

### Stop conditions

Stop and report if: the selection design is not approved; the work needs web API or authorization changes under Option 1; a protected path is needed; or the same error fails two repair attempts. Draft PR only. No agent merge or deploy.

- [x] This issue contains no credentials or real applicant material.
