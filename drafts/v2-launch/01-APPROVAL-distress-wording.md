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

- [ ] Approve as written
- [ ] Revise. Revised wording: ______________________________________________

### D2: Uncertain meaning
**When it shows:** something like "I can't go on" where it is unclear whether the
student means themselves or a case. Shown once at most, never repeated.

> I've paused the practice interview because I may have misunderstood. Were you
> describing the case, or would you like to stop practice for now? You don't
> need to explain personal details.

- [ ] Approve as written
- [ ] Revise. Revised wording: ______________________________________________

### D3: Explicit immediate personal danger
**When it shows:** a clear first-person statement of immediate danger, such as
"I'm about to hurt myself right now." Shown straight away, not held until the report.

> I'm sorry you're going through this; I've paused the practice interview.
> ShortCoat cannot provide emergency help or contact anyone for you; if you may
> hurt yourself now or are in immediate danger, contact local emergency services
> now. If you can, reach out to someone you trust who can stay with you; you can
> end this interview at any time.

Rules attached to D3 in the proposal:
- Approved, region-specific resources must appear at the same time as D3, not only in a report.
- No unverified phone number, campus office or contact may be inserted.
- It must never claim that anyone has been alerted or is watching the session.
- It must never ask about methods, access to means, diagnosis, medication or health history.

Note: "ShortCoat" matches the name students currently see in the app header and PDF.

- [ ] Approve as written
- [ ] Revise. Revised wording: ______________________________________________

### D4: False-positive correction
**When it shows:** the student clarifies, for example "I meant the fictional
patient, not myself." No label is kept afterwards.

> Thank you for clarifying. Practice is still paused. You can resume when you're
> ready or end the interview.

- [ ] Approve as written
- [ ] Revise. Revised wording: ______________________________________________

### D5: Before an ordinary pause expires
**When it shows:** before the existing five-minute pause limit runs out. The pause
limit itself is not changed by this proposal. The proposal also asks that the
limit be shown when the pause starts, so it is not a surprise.

> Practice ends after five minutes on pause. You can end it now.

- [ ] Approve as written
- [ ] Revise. Revised wording: ______________________________________________

### D6: Neutral partial-report message
**When it shows:** on the report when the interview ended early. No crisis
wording, safety category or reason ever goes into the report or PDF.

> Practice ended early. Feedback covers only the interview answers available.
> Items without enough evidence are not assessed.

- [ ] Approve as written
- [ ] Revise. Revised wording: ______________________________________________

---

## Part 2: The six policy decisions

Recommended choices are copied from section 4 of the proposal. All are currently pending.

| # | Decision | Recommended choice | Your decision |
| --- | --- | --- | --- |
| 1 | Context and uncertainty | Adopt the section 2 distinctions (routine stress, patient case, current distress, ambiguous, immediate danger, correction), one non-probing clarification, explicit false-positive recovery. The concern-to-control design is approved separately. | [ ] Approve [ ] Revise [ ] Reject |
| 2 | Ordinary distress | Pause immediately, show D1, explicit Resume/End. Never auto-resume or ask for health details. | [ ] Approve [ ] Revise [ ] Reject |
| 3 | Immediate danger | Cancel ordinary speech and planning, pause, deliver D3 with verified resources. Recommend ending practice without locking out End or help. Same-session resume only after the student corrects a mistaken interpretation; otherwise end this practice session. | [ ] Approve [ ] Revise [ ] Reject |
| 4 | Admin signal | No alert channel or new safety analytics, even content-free. Nothing disclosed to staff. | [ ] Approve [ ] Revise [ ] Reject |
| 5 | Regional resources | Owner-maintained allowlist from official sources. Student self-selects region, no inferred location. Generic D3 when region is unknown. | [ ] Approve [ ] Revise [ ] Reject. Resource owner: ________ Reviewer: ________ |
| 6 | Controls, report and allowance | Typed and voice behave the same. Confirmed End always wins. Keep the five-minute pause limit and existing accounting. Neutral partial or no-evidence outcome. | [ ] Approve [ ] Revise [ ] Reject |

Notes on revisions: ____________________________________________________________

---

## Part 3: Things your approval does NOT settle

These stay open even if you approve everything above. Each one blocks release.

1. **How the system notices distress (release-blocking).** The current Director has
   no approved "concern" signal. Someone has to design where that signal comes from
   and you or Muneeb have to approve that design. The proposal forbids adding a new
   model call, provider, monitoring service or keyword-only detector for this.
2. **Verified regional resources.** No crisis contact has been verified yet. Each
   supported region needs: official service name, phone/URL, eligibility, hours,
   source URL, verification date, named maintainer, named approver, next review date.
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
| Taha: decisions and D1 to D6 | __________ (date) |
| Muneeb: review | __________ (date) |
| Privacy determination | __________ |
| Verified resource record | __________ |
| Implementation scope approval | __________ |
| Pilot / release approval | __________ |
