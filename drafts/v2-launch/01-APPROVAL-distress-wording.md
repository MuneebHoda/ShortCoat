# Approval sheet: v2 distress response wording and decisions

**Source:** `docs/DISTRESS_RESPONSE_POLICY_PROPOSAL.md`
**Exact revision to approve against:** `d2fdef6e8962168fa5cb51a950c5466fe042f0a8` (merged 2026-11-20, PR #166)
**Approver:** Taha Nasim (safety messaging, clinical boundaries, policy deviations)
**Implementation reviewer:** Muneeb Hoda

Everything in Part 1 is copied word for word from the proposal. Nothing has been
reworded. If you want a change, write the replacement text in the "Revised
wording" line and mark that message **Revise**. Approving one item does not
approve any other.

This sheet only records your decision. It does not turn anything on.

---

## Part 1: Exact student-facing wording

### D1: Personal distress
**When it shows:** the student says something like "I'm overwhelmed right now and
need a break." Ordinary questions stop and the interview pauses.

> I've paused the practice interview; you can take a break or end it now. You
> don't need to share any personal health details. Would you like to stay paused
> or end the interview?

- [x] Approve as written (approved in chat 2026-11-23)
- [ ] Revise. Revised wording: ______________________________________________

### D2: Uncertain meaning
**When it shows:** something like "I can't go on" where it is unclear whether the
student means themselves or a case. Shown once at most, never repeated.

**Direction 2026-11-23: removed (approved).** Under the explicit-only rule (see
Part 2, decision 1), unclear statements are not flagged, so D2 would have nothing to
respond to. An explicit "I can't go on" about the student themselves gets D1 instead.

> I've paused the practice interview because I may have misunderstood. Were you
> describing the case, or would you like to stop practice for now? You don't
> need to explain personal details.

- [x] **Removed** (approved in chat 2026-11-23). D2 is not built.

### D3: Explicit immediate personal danger
**When it shows:** a clear first-person statement of immediate danger, such as
"I'm about to hurt myself right now." Shown straight away, not held until the report.

> I'm sorry you're going through this; I've paused the practice interview.
> ShortCoat cannot provide emergency help or contact anyone for you; if you may
> hurt yourself now or are in immediate danger, contact local emergency services
> now. If you can, reach out to someone you trust who can stay with you; you can
> end this interview at any time.

Rules attached to D3 in the proposal:
- ~~Approved, region-specific resources must appear at the same time as D3, not only in a report.~~
  **Direction 2026-11-23:** no country-specific resources. D3 itself (revised below) carries the general guidance; no separate banner.
- No unverified phone number, campus office or contact may be inserted.
- It must never claim that anyone has been alerted or is watching the session.
- It must never ask about methods, access to means, diagnosis, medication or health history.

Note: "ShortCoat" matches the name students currently see in the app header and PDF.

- [ ] Approve as written
- [x] **Revise (approved in chat 2026-11-23).** D3 and the support banner are merged into one message, short version:

> I've paused the practice interview. Your mental health matters. ShortCoat
> can't provide emergency help, so if you may hurt yourself or are in danger,
> please contact your local emergency services now. You can end this interview
> at any time.

Note: unlike the original, this version does not say ShortCoat won't contact
anyone for the student. It still never claims anyone was alerted, so the rules
above are met. The owner chose this version knowingly.

### Support banner: superseded, not built
**Direction 2026-11-23.** Replaces country-specific helplines. No phone numbers,
links or named services, so nothing can be wrong for the student's country, and the
student is never asked where they are. Proposed wording, drafted from the owner's
direction and not yet approved:

> Your mental health matters. If you are in danger or thinking about harming
> yourself, please contact your local emergency services or the relevant
> authorities in your country.

**Direction 2026-11-23: wording was approved, then superseded the same day.** Showing it next to D3 read as duplication, so its content was merged into the revised D3 above. No separate banner is shown.

- [x] Approve as written
- [ ] Revise. Revised wording: ______________________________________________

### D4: False-positive correction
**When it shows:** the student clarifies, for example "I meant the fictional
patient, not myself." No label is kept afterwards.

> Thank you for clarifying. Practice is still paused. You can resume when you're
> ready or end the interview.

- [x] Approve as written (approved in chat 2026-11-23)
- [ ] Revise. Revised wording: ______________________________________________

### D5: Before an ordinary pause expires
**When it shows:** before the existing five-minute pause limit runs out. The pause
limit itself is not changed by this proposal. The proposal also asks that the
limit be shown when the pause starts, so it is not a surprise.

> Practice ends after five minutes on pause. You can end it now.

- [x] Approve as written (approved in chat 2026-11-23)
- [ ] Revise. Revised wording: ______________________________________________

### D6: Neutral partial-report message
**When it shows:** on the report when the interview ended early. No crisis
wording, safety category or reason ever goes into the report or PDF.

> Practice ended early. Feedback covers only the interview answers available.
> Items without enough evidence are not assessed.

- [x] Approve as written (approved in chat 2026-11-23)
- [ ] Revise. Revised wording: ______________________________________________

---

## Part 2: The six policy decisions

Recommended choices are copied from section 4 of the proposal. All are currently pending.

| # | Decision | Recommended choice | Your decision |
| --- | --- | --- | --- |
| 1 | Context and uncertainty | Adopt the section 2 distinctions (routine stress, patient case, current distress, ambiguous, immediate danger, correction), one non-probing clarification, explicit false-positive recovery. The concern-to-control design is approved separately. | [ ] Approve [x] Revise (explicit statements only, see below) [ ] Reject |
| 2 | Ordinary distress | Pause immediately, show D1, explicit Resume/End. Never auto-resume or ask for health details. | [x] Approve (in chat 2026-11-23) [ ] Revise [ ] Reject |
| 3 | Immediate danger | Cancel ordinary speech and planning, pause, deliver D3 with verified resources. Recommend ending practice without locking out End or help. Same-session resume only after the student corrects a mistaken interpretation; otherwise end this practice session. | [ ] Approve [x] Revise (manual Resume with no justification, see below) [ ] Reject |
| 4 | Admin signal | No alert channel or new safety analytics, even content-free. Nothing disclosed to staff. | [ ] Approve [x] Revise (content-free developer log, see below) [ ] Reject |
| 5 | Regional resources | Owner-maintained allowlist from official sources. Student self-selects region, no inferred location. Generic D3 when region is unknown. | [ ] Approve [x] Revise (no country-specific resources; general guidance carried by revised D3, see below) [ ] Reject |
| 6 | Controls, report and allowance | Typed and voice behave the same. Confirmed End always wins. Keep the five-minute pause limit and existing accounting. Neutral partial or no-evidence outcome. | [x] Approve (in chat 2026-11-23) [ ] Revise [ ] Reject |

Notes on revisions: see "Directions recorded 2026-11-23" below.

### Directions recorded 2026-11-23 (from chat, sign-off still pending)

**Decision 1: Revise. Explicit statements only.**
- Only flag when the student explicitly says, about themselves, that they intend to
  harm themselves, or that they cannot go on / cannot continue.
- Do not read between the lines. Tone, tiredness, stressful stories, patient cases,
  quotes and hypotheticals are never flagged.
- Ambiguous statements are not flagged, so D2 is proposed for removal.
- Explicit self-harm or immediate danger leads to D3. Explicit inability to go on leads to D1.
- The student can always use Pause and End themselves, so nothing depends on detection alone.
- Note for the record: PRD FR-31 says "seems distressed." This direction is a
  narrower reading of FR-31 and should be written into `docs/DECISIONS.md` as an
  owner interpretation. The PRD itself is not changed.
- Detection still needs a context check, not a keyword list: "the patient said he
  wanted to hurt himself" contains the same words but must not trigger. That check
  is still the open design item in Part 3, item 1.

**Decision 3: Revise. Manual Resume after D3, no justification needed.**
- After D3, Resume and End are both available at all times.
- The student can press Resume without giving a reason or correcting anything.
- Resuming never certifies the student as "safe"; it only returns to the interview.
- If the student makes another explicit self-harm statement after resuming, D3 appears again.
- Note for the record: the proposal said any resume policy other than the correction
  route needs review. This is a deliberate owner deviation; record it in
  `docs/DECISIONS.md` with decisions 1 and 5.

**Decision 4: Revise. Content-free log for developer review.**
Purpose: let developers check that the safety response is not firing wrongly or
inappropriately. Proposed limits so this stays within the privacy rules:
- One record per triggered session, written when the session ends:
  which message fired (D1, D3), and what happened next (`corrected` via D4,
  `resumed`, `ended`, `timed_out`), plus engine version, instruction version and
  the date (day only).
- **No** student or account ID, session ID, room ID, transcript, quote, matched
  words, health label, region or exact time. A record must not be linkable back to
  a student, because "D3 fired for this person" is itself sensitive health information.
- Read by developers only. No alerts, no dashboards, no staff notification.
- The `corrected` count is the false-positive signal. Developers can see how often
  it misfires, but not what was said. Checking *why* it misfired is done with
  synthetic test cases, never real content.
- Kept in the existing agent log (no new store), with a retention period set in the
  privacy review.
- Logging and audit controls are a protected area under `AGENTS.md`, and this is new
  processing, so it needs the privacy determination (Part 3, item 3) before it is built.

**Decision 5: Revise. No country-specific resources.**
- No helpline numbers, links or named services are shown, to avoid showing wrong or
  outdated information for a student's country.
- D3 itself carries the general guidance (revised short version in Part 1). No separate
  banner, no region question, no location detection.
- No maintainer or reviewer is needed, because there is no resource list to keep up to date.
- Note for the record: the proposal said generic guidance is "not a replacement" for
  verified resources. Choosing generic-only is a deliberate owner deviation from that
  recommendation and should be noted in `docs/DECISIONS.md` alongside decision 1.

---

## Part 3: Things your approval does NOT settle

These stay open even if you approve everything above. Each one blocks release.

1. **How the system notices distress (release-blocking).** The current Director has
   no approved "concern" signal. Someone has to design where that signal comes from
   and you or Muneeb have to approve that design. The proposal forbids adding a new
   model call, provider, monitoring service or keyword-only detector for this.
2. ~~**Verified regional resources.**~~ **Resolved by direction 2026-11-23:** no
   country-specific resources; the revised D3 carries the general guidance (Part 1).
3. **Privacy determination.** Whether the safety UI or any new processing needs a
   new version of the approved privacy notice.
4. **Showing a message while paused.** Today, pausing blocks all interviewer speech.
   Showing D1 to D4 while paused needs a narrow, guarded message path. That design
   needs review so it does not become a general way around the output guard.

---

## Approval record

| Item | Value |
| --- | --- |
| Document revision | d2fdef6e8962168fa5cb51a950c5466fe042f0a8 |
| Taha: decisions and D1 to D6 | All six decisions and all wording decided in chat 2026-11-23 (decisions 2 and 6 approved; 1, 3, 4, 5 revised; D1, D4, D5, D6 approved; D3 revised; D2 removed). Approver identity to be confirmed: __________ |
| Muneeb: review | __________ (date) |
| Privacy determination | __________ |
| Support banner wording | Superseded: merged into revised D3 |
| Implementation scope approval | __________ |
| Pilot / release approval | __________ |
