# DRAFT ISSUE C

**Title:** [QA] Measure live end-of-speech to first published audio on the synthetic LiveKit path (v1 baseline, then v2)

**Labels:** `type:agent-task`, `component:agent`, `priority:P1`, `status:backlog`

> This is mainly a **human-run** measurement task. An authorized operator runs it.
> No code change is expected. The only file edits are recording results in the docs.

---

### Why

`docs/PILOT_QA_EVIDENCE.md` lists "Real latency/report/mobile-data/cost/concurrency"
as **NOT MEASURED**, and notes that published-audio and browser-audible timing
still need real measurements. The offline benchmark from #139 is simulated, not live.

### Requirement reference

- PRD section 8: Dr. Morgan starts speaking within **1.5 s (median)** and **3 s (90th percentile)** after a clearly finished answer; report ready within **40 s (median)**.
- `docs/LIVE_SMOKE_TEST.md` section 4 and "Measurement definitions and limitations".
- `docs/PILOT_QA_EVIDENCE.md`, go/no-go gates.
- The p95 < 2.5 s figure is a candidate only, not an adopted target.

### Plan

**Phase C1: v1 baseline (can start once authorized, does not need A or B)**
Run T1 to T11 from `LIVE_SMOKE_TEST.md`, including T8 (three interviews at once,
fourth refused). This also confirms whether `interviews.timings` actually collects
usable samples on real speech, which is currently unverified.

**Phase C2: v2 (after Issues A and B are merged)**
Run V1 control plus V2-15, V2-30, V2-LONG, V2-CORRECT, V2-CALLBACK, V2-INTERRUPT,
V2-TYPED, V2-NOTES, V2-FAIL (only if separately approved), V2-SAFETY, V2-THREE and
V2-ROLLBACK from the human-run scenario plan in `LIVE_SMOKE_TEST.md`.

### Acceptance criteria

- [ ] Sampling and counting rules written down **before** the first run.
- [ ] Measured from end of student speech to first **published, guarded** interviewer audio. Not STT final event, first model token or first synthesized bytes.
- [ ] p50, p90 and p95 recorded per session and for the declared combined sample, with sample counts and the clock source.
- [ ] Pauses, interruptions and failed or no-audio turns counted separately with fixed reasons, not dropped.
- [ ] No failing concurrent session averaged away.
- [ ] Results compared to median ≤ 1.5 s and p90 ≤ 3 s, and report median ≤ 40 s, without shifting the targets.
- [ ] Where available without new storage: final-turn delay, Director note readiness, Voice time to first token and full text, Soniox first audio, retries and cancellations. Anything not available is marked NOT AVAILABLE, not estimated.
- [ ] Browser-audible latency only claimed if measured explicitly.
- [ ] For v2: final-answer grounding, usable prepared notes (count/total), unnecessary Director reruns, missing earlier context and late-correction pass/fail. A stale follow-up fails quality even if it was fast.
- [ ] Results recorded in `docs/PILOT_QA_EVIDENCE.md` with the exact revision tested and the engine used.

### Allowed scope

- `docs/PILOT_QA_EVIDENCE.md` and the results area of `docs/LIVE_SMOKE_TEST.md` only.
- Live runs only by an authorized human, on the development LiveKit project, with fictional applicants and recording, tracing and log drains **off**.

### Prohibited changes

- Any production environment or production settings.
- Real students or real applicant material.
- Turning on recording or tracing, changing vendor or retention settings.
- DB migrations or new metrics storage.
- Code changes. If the existing latency capture does not match the measurement definition, stop and open a separate scoped tooling issue.

### Required verification

The completed evidence table, reviewed by a second person, with every gap labelled.

### Dependencies and approval

1. Fresh written authorization naming: environment, synthetic scenarios, provider use, duration, spend limit and operator. Earlier diagnostic approvals cannot be reused.
2. Isolated dev/staging services and database confirmed, privacy notice approved, vendor retention checked.
3. Rollback to v1 and cleanup confirmed before starting.
4. Phase C2 only: Issues A and B merged, and V2-SAFETY uses Taha-approved synthetic cases.

Creating this issue does not approve the work.

### Stop conditions

Stop if: the measured value does not match the definition; samples are missing; any privacy setting is not confirmed off; a run would need production; or costs approach the authorized limit.

- [x] This issue contains no credentials or real applicant material.
