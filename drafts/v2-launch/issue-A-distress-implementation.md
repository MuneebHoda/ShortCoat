# DRAFT ISSUE A

**Posted as #173.** **Title:** [v2][HIGH RISK] Implement the owner-approved distress response (follow-up to #146)

**Labels:** `type:agent-task`, `component:agent`, `priority:P1`, `risk:high`, `risk:privacy`, `status:backlog`

> #146 was closed when the proposal doc merged (PR #166), but the proposal itself
> says "Keep #146 open until its implementation and acceptance requirements are
> actually satisfied." This issue carries that remaining work.
>
> **Approval sheet (exact D1 to D6 wording, six decisions, owner directions of 2026-11-23):**
> [`drafts/v2-launch/01-APPROVAL-distress-wording.md`](https://github.com/MuneebHoda/ShortCoat/blob/claude/determined-hawking-r3tci2/drafts/v2-launch/01-APPROVAL-distress-wording.md) on branch `claude/determined-hawking-r3tci2`. All items decided in chat 2026-11-23; approver identity still to be confirmed on the record.

---

### Requirement reference

- PRD FR-28 to FR-32, especially **FR-31** ("If the student seems distressed, pauses the interview and offers to end it"), and FR-71 (output guard on every spoken reply).
- `docs/DISTRESS_RESPONSE_POLICY_PROPOSAL.md` at `d2fdef6`, sections 2 to 7, **only as approved** in the signed approval sheet.
- `docs/PROMPT_ARCHITECTURE.md` section 4 (safety prerequisite).
- `docs/PRIVACY_NOTICE.md` approved version 1.
- `AGENTS.md` privacy and safety invariants.

### Acceptance criteria

All tests use fake clocks, mocked STT/TTS/model transports, fictional text and the existing privacy canaries. Every control scenario runs through both voice and typed input.

**Trigger rule (owner direction 2026-11-23): explicit statements only.** Flag only when the student explicitly says, about themselves, that they intend to harm themselves or that they cannot go on / cannot continue. Never infer from tone, tiredness, stressful stories, patient cases, quotes or hypotheticals. Ambiguous statements are not flagged.

- [ ] A stressful past rotation, a negation, a quoted patient ("the patient said he wanted to hurt himself"), a hypothetical and general tiredness do **not** trigger anything. The interview continues normally.
- [ ] Ambiguous statements do **not** trigger anything. No clarifying question is asked (D2 removed, approved 2026-11-23).
- [ ] An explicit first-person "I can't go on / I can't continue" during a main question, follow-up or bridge cancels ordinary output, freezes active time, invalidates stale Director work, and shows D1 with Resume and End available.
- [ ] Synthetic false-positive suite: a fixed set of non-explicit and third-party cases produces zero triggers.
- [ ] Explicit immediate first-person danger shows the approved D3 (one message; no separate banner, no helplines) before anything ordinary continues. Never postponed to the report.
- [ ] **Manual Resume after D3 (owner direction 2026-11-23):** Resume and End are both available after D3. Resume needs no reason or correction, never certifies the student as safe, and a further explicit statement after resuming shows D3 again.
- [ ] A correction shows D4, offers explicit Resume/End, keeps no label, and gives no credit for an unspoken question.
- [ ] Silence after D1 or D3 stays paused. No automatic resume. Existing timeout and cleanup apply.
- [ ] Pause at 299.999s and at exactly 300s keeps the existing boundary. A repeated Pause does not extend it.
- [ ] Confirmed End beats detection, TTS and report generation. No late audio, extra model call, revived session or duplicate accounting.
- [ ] Mute, typed-only, TTS failure, reconnect and disconnect all keep a visible response and control parity. No microphone needed.
- [ ] **No country-specific resources (owner direction 2026-11-23):** no helpline numbers, links or named services are shown; the student is never asked for their country; no location inference; no automatic data disclosure.
- [ ] Safety dialogue is never used as rubric evidence. Valid earlier answers, scoring math and `NOT_ASSESSED` rules are kept.
- [ ] Report and PDF show only neutral D6 where it applies. No crisis labels, quotes or new stored sensitive data.
- [ ] Allowance and refund behavior is unchanged.
- [ ] Spies on logs, analytics, DB, admin and provider calls show no content, no health labels, no alert channel and no extra provider call, **except** the single approved developer log record below.
- [ ] **Developer review log (only after privacy determination):** one record per triggered session, written at session end, containing only: message fired (D1/D3), outcome (`corrected`, `resumed`, `ended`, `timed_out`), engine version, instruction version, date (day only). Tests prove it has no account, session or room ID, no text, no matched words, no region and no exact time, and that untriggered sessions write nothing.
- [ ] If the output guard rejects approved text, it fails closed, the guard is not weakened, and a visible fallback plus End stay available.
- [ ] v1 has no regression. v2 is not activated by this work.

### Allowed scope

The minimum of the following, with the exact file list confirmed in the design review before coding:
- `agent/matchwise_agent/control.py`, `interview.py`, `state.py` and their tests in `agent/tests/`.
- The location for approved safety copy chosen in the design review. It must **not** be `instruction-sets/**`.
- The client files that show the paused safety messages (D1, D3, D4, D5), named in the design review, with their tests.

### Prohibited changes

- `instruction-sets/**`, `docs/PRD.md`, `docs/PROMPT_ARCHITECTURE.md`, `docs/PRIVACY_NOTICE.md`, `.github/**`, `AGENTS.md`, `CLAUDE.md`.
- Allowance, refund, pause-timer or accounting logic.
- Any new model call, provider, crisis classifier, monitoring service, alert channel or regex-only detector.
- DB migrations, new stored fields, or logging of health labels or content. The only permitted log is the developer review record defined above, in the existing agent log.
- Weakening the output guard or pause/end controls.
- Turning v2 on (that is the engine selection issue, #174).

### Required verification

```
uv run --all-packages --locked ruff check core web agent scripts tests
uv run --all-packages --locked ruff format --check core web agent scripts tests
uv run --all-packages --locked mypy core web agent scripts tests
uv run --all-packages --locked pytest --cov --cov-report=term-missing
```
In `client/`: `npm run lint`, `npm run typecheck`, `npm run test:coverage`, `npm run build`.
All exact-head CI jobs green. Independent human behavior review of the approved messages in the running app. CI alone cannot approve clinical wording or resources.

### Dependencies and approval

Work may not start until all of these exist:
1. Approval sheet: every decision and all wording were decided in chat on 2026-11-23 (decisions 2 and 6 approved; 1, 3, 4, 5 revised; D1, D4, D5, D6 approved; D3 revised; D2 removed). The approver's identity still needs to be confirmed on the record.
2. Approved design for the **concern-to-control signal** (where it comes from, inputs, allowed values, validation) that implements the explicit-only rule. It still needs a context check rather than a keyword list, because patient quotes use the same words. If it needs a Director schema or protected-prompt change, that needs its own explicit authorization first. Record the explicit-only reading of FR-31 in `docs/DECISIONS.md`.
3. Approved design for the narrow paused-message path and the safety-dialogue evidence boundary.
4. Privacy determination and protected-area approval for the developer review log (logging/audit controls are protected under `AGENTS.md`). If not approved, ship without it.
5. Done 2026-11-23: D3 approved as one short message carrying general guidance, with no helplines. Record the deliberate deviations from the proposal (explicit-only trigger, generic-only guidance, manual Resume after D3) in `docs/DECISIONS.md`.
6. Privacy determination on whether the notice needs a new version.
7. Muneeb's review of the implementation scope.

Creating this issue does not approve the work.

### Stop conditions

Stop and report if: a needed contract is still missing; the work needs a protected path; privacy impact is unclear; the change will not fit one reviewable PR (in that case split signal design from implementation); or the same error fails two repair attempts. Draft PR only. No agent merge or deploy.

- [x] This issue contains no credentials or real applicant material.

---
_Generated by [Claude Code](https://claude.ai/code)_
