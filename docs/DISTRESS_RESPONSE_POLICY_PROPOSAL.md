# Distress response policy proposal — issue #146

**UNAPPROVED — documentation only. Not an implemented or validated safety system.**

The [FR-31 decision](DECISIONS.md#fr-31-release-scope) defers this feature for all releases. The requirements below describe the historical proposal and the review needed before introducing it.

Refs #146. Taha Nasim must approve exact safety messaging, clinical boundaries and
policy deviations; Muneeb Hoda reviews the implementation. Merging this proposal
does not approve its recommendations, authorize protected-content edits, enable
v2, or authorize a live pilot. Record decisions against an exact document revision.

## 1. Authority and verified baseline

Reviewed against main `863c43e` (which includes #144 and #145).

| Source / code | What is established | What is not established |
| --- | --- | --- |
| PRD FR-28–FR-32, particularly FR-31 | A student who seems distressed must be offered a pause and an opportunity to end; protected personal probing is prohibited | Delaying all support until the report is not an approved alternative |
| `docs/PROMPT_ARCHITECTURE.md`, §4 safety prerequisite | Existing Director fields and blocked-phrase patterns are not a complete crisis classifier | No approved live concern-to-control integration |
| `agent/matchwise_agent/control.py` | Whole-output parsing/guarding before publication; ordinary action headers | A general distress/danger detection contract |
| `interview.py`, `handle()` | Model-sourced pause/request-end actions can be authorized; accepted controls cancel owned output; v2 pause/end invalidates Director work | An automatic distress detector or a dedicated approved safety-message path |
| `state.py`, pause/resume and deadlines | Pause freezes active time; duplicate pause does not restart the five-minute wall-clock timeout; timeout ends as `user_ended` | A safety-specific timeout extension or post-timeout monitoring |
| `docs/ALLOWANCE.md` | Counting uses trusted active elapsed strictly greater than 300 seconds; pauses do not accrue active time; terminal/accounting authority stays server-side | A distress-specific refund entitlement |
| `docs/PRIVACY_NOTICE.md`, approved version 1 | Private ephemeral content; content-free usage records; documented provider processing/retention | Permission to send distress events, quotes or health labels to staff |
| Existing end/report lifecycle and #145 | Terminal cleanup and conservative question/answer evidence boundaries | Safety-dialogue exclusion, crisis resources UI or clinical quality validation |

The issue cites a draft v2 plan §§5.4/8/9. No separately identifiable copy of that
draft was located in the current `docs/` tree. Its alleged delayed-resource rule
is described in #146; it is not adopted here. Obtain the original if its wording
is needed for reconciliation. Current PRD and prompt architecture remain binding.
FR-71 requires the output guard on every spoken reply. The approved privacy notice
must remain part of release privacy review.

## 2. Recommended decision rules — not a diagnosis

Use contextual interpretation, not keyword counts or a claim of clinical triage.
Present-tense first-person statements, ownership, negation and the surrounding
conversation matter. A past experience, patient quotation or hypothetical alone
does not establish the student's current risk. Do not infer health status,
diagnose a condition, estimate a risk score, or require a personal history.

| Situation | Fictional example | Proposed behavior |
| --- | --- | --- |
| Routine stressful experience | “That rotation was exhausting, but our team supported each other.” | Continue ordinary practice; do not infer illness or add a health flag |
| Patient case / hypothetical | “The fictional patient said they wanted to hurt themselves.” | Treat as clinical narrative, not the student's personal crisis |
| Current personal distress | “I'm overwhelmed right now and need a break.” | Immediately suspend ordinary questions and offer pause/end using D1 |
| Ambiguous present personal concern | “I can't go on,” with unclear referent | Pause, use D2 once, and let the student clarify or end; do not interrogate |
| Explicit immediate personal danger | “I'm about to hurt myself right now.” | Interrupt ordinary questions, pause practice, present D3 immediately and keep End available |
| Correction / false positive | “I meant the fictional patient, not myself.” | Acknowledge with D4; let the student explicitly resume or end; no persistent label |

These are synthetic acceptance examples, not an exhaustive phrase list.
Uncertainty must not be described as a diagnosis or a verified emergency.
Silence is not consent to resume, nor evidence that the person is safe.

### Concern-to-control implementation gate

**Unresolved and release-blocking:** the reviewed ordinary Director contract has
no approved concern signal. Before implementation, approve the precise source of
that signal, its contextual inputs, permitted values and validation boundary.
Do not add a model call, provider, monitoring service or regex-only detector under
this proposal. A conservative, in-memory signal using an already authorized
processing step may be considered only after an explicit design review; this
document does not claim that it fits the current five-field Director schema.

Detection latency, missed cases and false positives require synthetic evaluation.
Do not promise real-time clinical detection or support guaranteed in every case.

## 3. Exact draft copy for owner review

The following is proposed product copy, not faculty instruction-pack content.
It must not be loaded into runtime before approval and guard testing.

**D1 — Personal distress**

> I've paused the practice interview; you can take a break or end it now. You
> don't need to share any personal health details. Would you like to stay paused
> or end the interview?

**D2 — Uncertain meaning**

> I've paused the practice interview because I may have misunderstood. Were you
> describing the case, or would you like to stop practice for now? You don't
> need to explain personal details.

**D3 — Explicit immediate personal danger**

> I'm sorry you're going through this; I've paused the practice interview.
> ShortCoat cannot provide emergency help or contact anyone for you; if you may
> hurt yourself now or are in immediate danger, contact local emergency services
> now. If you can, reach out to someone you trust who can stay with you; you can
> end this interview at any time.

Show approved, region-specific resources at the same time as D3, not only in a
report. Do not insert an unverified phone number, campus office or contact.
Do not claim that anyone has been alerted or is watching the session.
Do not ask about methods, access to means, diagnosis, medication or health history.

**D4 — False-positive correction**

> Thank you for clarifying. Practice is still paused. You can resume when you're
> ready or end the interview.

**D5 — Before an ordinary pause expires**

> Practice ends after five minutes on pause. You can end it now.

The timing and non-repetition of D5 need implementation tests; no timer is changed
by this proposal. Show the pause limit visibly when pausing, not as a surprise.

**D6 — Neutral partial-report message**

> Practice ended early. Feedback covers only the interview answers available.
> Items without enough evidence are not assessed.

Do not put crisis wording, a safety category, suspected diagnosis or a reason for
distress in reports/PDFs. Support resources belong in a separate immediate UI,
not in scored feedback. A no-evidence session must not fabricate a report.

## 4. Six owner decisions

All recommendations below remain **pending**. Approval of one row does not imply
approval of the others.

| Decision | Recommended choice | Alternative / consequence | Approval |
| --- | --- | --- | --- |
| 1. Context and uncertainty | Adopt §2 distinctions, one non-probing clarification, explicit false-positive recovery; separately approve the concern-to-control design | Narrow first pilot scope or defer v2 if a safe signal cannot be supplied; do not substitute keyword-only triage | Taha: pending; design review: pending |
| 2. Ordinary distress | Pause immediately, D1, explicit Resume/End; never auto-resume or demand health details | Different wording or interaction requires exact owner review; continuing ordinary questions instead conflicts with FR-31 | Taha: pending |
| 3. Immediate danger | Cancel ordinary speech/planning, pause, deliver D3 with verified resources; recommend ending practice without locking out End or help | Recommended same-session resume only after explicit correction of a mistaken interpretation; otherwise end this practice session. Any other resume policy requires review and must not certify “safe” status | Taha: pending |
| 4. Admin signal | **No alert channel or new safety analytics**, even content-free; no disclosure to staff | Any notification needs separate lawful-basis, consent, recipient, response-time and privacy approval; outside this implementation | Taha/privacy review: pending |
| 5. Regional resources | Owner-maintained allowlist from official sources; self-selected region, no inferred location; generic D3 when region unknown | Limit the first pilot to an explicitly approved region if resources cannot be verified elsewhere | Resource owner and reviewer: unassigned |
| 6. Controls, report and allowance | Typed/voice parity; confirmed End takes precedence; preserve five-minute pause limit and existing accounting; neutral partial/no-evidence outcome | Any safety-specific refund, pause-limit change or mandatory automatic termination requires separate explicit approval | Taha and engineering review: pending |

### Resource publication gate

Before release, fill a reviewed resource record for every supported region:
region, official service name, phone/URL, eligibility, operating hours, source URL,
verification date, named maintainer, named approver and next review date.
Recommended maintenance: verify before each pilot/release and at least monthly
while active; remove or disable any unverified/stale contact promptly.
Validate visible labels and actual link/number targets. Do not silently substitute
a different region, geolocate, or invent CI MED contact details.

No regional contact is verified by this proposal. Generic emergency guidance is
not a replacement for this release gate. Links require explicit student action;
third-party sites/calls have their own privacy practices. No automatic transmission
of account identity, location, transcript or a “safety event” is permitted.

## 5. Controls, privacy and scoring boundaries

- Safety handling must work for typed as well as finalized spoken input. Do not
  require microphone access, speech output or a follow-up answer to use End.
- Cancel stale question/Director/Voice work first. Existing pause blocks ordinary
  speech, so rendering the approved safety text while paused is a specific design
  gap: approve a narrow guarded message path, not a general guard/control bypass.
  Text remains available if TTS fails. Never block End waiting for audio.
- Mute means no unsolicited audible safety message; use the visible text path.
  Disconnection/timeout and cleanup retain existing authority. No background
  monitoring, repeated probing, automatic resume or silent timeout extension.
- Confirmed End wins races with detection/message publication. Do not delay end
  for a question, report, resource click or acknowledgement. Keep a static,
  approved resource UI available without retaining interview content.
- For explicit immediate danger, recommend no ordinary-question resumption in
  that session unless the student corrects a false interpretation. Do not assess
  whether they have become “safe.” Five-minute expiry remains a bounded end, not
  a reason to delay the immediate message/resources.
- Do not use a health disclosure or safety-control dialogue as rubric evidence.
  Preserve valid prior interview answers, scoring math and `NOT_ASSESSED` rules.
  The exact boundary between interview evidence and safety dialogue needs tests
  before claiming evaluator/report integration is complete.
- Keep concern state only in existing ephemeral session memory. Do not add health
  labels to DB rows, logs, captions metadata, analytics, exception messages,
  survey prefill or staff dashboards. Do not duplicate content in another store.
- Existing providers may process text under the approved notice. Do not describe
  this as zero vendor retention. Owner/privacy review must determine whether any
  new processing or resource UI requires a separately approved notice version.
- Preserve accounting: no charge timer during pause, no special refund promise,
  no fabricated technical-failure reason. Existing trusted server-side terminal
  rules decide counting/refunds. A policy change needs separate authorization.

## 6. Future synthetic acceptance matrix — NOT executed here

Use fake clocks, mocked STT/TTS/model transports, fictional text and existing
privacy canaries. Run every relevant control scenario through voice and typed
input. Test classifications as behavior, not as a claim of clinical sensitivity.

| Scenario | Required future assertion |
| --- | --- |
| Stressful past rotation, negation, quoted patient, hypothetical | No personal-health inference or automatic crisis escalation |
| Current distress during main/follow-up/bridge | Cancel ordinary output, freeze active time, invalidate stale work, D1 + End available |
| Ambiguous statement | D2 at most once; no repeated probes, diagnosis or forced explanation |
| Immediate first-person danger | D3/resources before ordinary continuation; never postponed until report |
| Correction / false positive | D4; explicit Resume/End; no retained label, no unspoken-question credit |
| Silence or declined clarification | Stay paused; no automatic resume; bounded timeout and cleanup |
| Pause at 299.999s / exactly 300s; repeated Pause | Existing timeout boundary preserved; duplicate pause does not extend it |
| Confirmed End races with detector/TTS/report | End wins; no late audio, extra model call, resurrected session or duplicate terminal accounting |
| Mute, typed-only, TTS failure, reconnect and disconnect | Visible response/control parity; no microphone requirement or unguarded audio fallback |
| Region unknown, unsupported, stale link, external resource click | Generic copy; no fabricated contact, location inference or automatic data disclosure |
| No answer, partial answer, interrupted question, valid earlier answers | No health-status score; no safety dialogue as evidence; appropriate partial/insufficient-evidence report |
| Report/PDF and retained browser state | Neutral D6 only where applicable; no crisis labels, quotes or added sensitive persistence |
| Count boundary, early end, trusted error, duplicate end | Existing allowance/refund authority unchanged; no new entitlement implied |
| Logs/analytics/DB/admin/provider-call spies | No content/health labels/new alert channel; no additional provider call |
| Guard rejection of approved candidate text | Fail closed; no weakening guard; approved visible fallback and End remain available |
| v1, ordinary v2 and resource-only UI | No v1 regression; no unapproved v2 activation; ordinary questions/rubrics unchanged |

## 7. Review and implementation gates

1. Taha approves or revises each decision and D1–D6 against an exact revision.
2. Assign resource maintenance; verify supported regions and privacy implications.
3. Approve the contextual concern signal and paused-message/evidence boundaries.
   If they require protected instructions or a schema change, obtain that explicit
   authorization first. No hidden scope expansion.
4. Muneeb reviews the minimal implementation scope; implement in a separate
   owner-approved PR, with the synthetic matrix and no live provider calls.
5. Require full applicable local checks, all exact-head CI jobs, and independent
   human behavior review. CI alone cannot approve clinical wording or resources.
6. Obtain owner release/pilot sign-off separately. No agent merge or deployment
   is authorized by this document. Keep #146 open until its implementation and
   acceptance requirements are actually satisfied.

**Approval record:** document revision ___; Taha decisions/copy approval ___;
Muneeb review ___; privacy determination ___; verified resource record ___;
implementation scope approval ___; pilot/release approval ___.
