# Plan: getting the v2 engine to a synthetic pilot

**Starting point (main at `acaa4ff`, 2026-11-21):** v2 code is merged but switched
off. Every live interview runs v1. #146 and #147 are closed, but each only
delivered a document. The real work to finish them is in the drafts below.

| File | What it is |
| --- | --- |
| `01-APPROVAL-distress-wording.md` | Exact D1 to D6 wording and the six policy decisions for Taha to approve |
| `issue-A-distress-implementation.md` | Posted as #173: build the approved distress response |
| `issue-B-v2-engine-switch.md` | Posted as #174: a safe, default-v1 way to select v2, with rollback |
| `issue-C-live-speech-timing.md` | Posted as #175: measure real response speed, v1 first, then v2 |

## Order of work

```
Step 1  Taha signs approval sheet ───────────────┐
Step 2  Design reviews (in parallel):             │
          A: concern signal + paused message path │
          B: selection option (1 or 2)            │
          A: support banner wording               │
          Privacy determination                   │
                                                  ▼
Step 3  Build A  ───────────┐      Build B (can run alongside A, v2 stays off)
                            ▼              │
Step 4  A and B merged ◄────┴──────────────┘
                            │
Step 5  C2: v2 live synthetic runs (dev only)
                            │
Step 6  Owner sign-off for any pilot

C1 (v1 baseline timing) can run any time once authorized. It does not wait for A or B.
```

## Who does what

| Step | Owner | Output |
| --- | --- | --- |
| 1 | Taha | Signed approval sheet against `d2fdef6` |
| 2 | Muneeb (design), Taha (sign-off), named resource maintainer | Approved concern-signal design, selection option, resource record, privacy note |
| 3 | Agent or developer, one branch per issue | Draft PRs for A and B |
| 4 | Muneeb reviews, human merges | A and B on main, v2 still off by default |
| 5 | Authorized human operator | Evidence table in `docs/PILOT_QA_EVIDENCE.md` |
| 6 | Taha / owner | Written go or no-go |

## Biggest risks

1. **Concern signal design (Issue A).** The proposal calls this "unresolved and
   release-blocking." It may need a Director schema change, which touches protected
   prompt docs and needs its own approval. This is the step most likely to slip.
   The owner direction of 2026-11-23 (explicit first-person statements only, no
   inference) makes this much smaller, but it still needs a context check so that
   patient quotes and hypotheticals do not trigger it.
2. ~~**Regional resources.**~~ Removed by owner direction 2026-11-23: a general
   support banner replaces country-specific helplines, so there is no list to verify.
3. **Timing capture.** It is not yet confirmed that the current latency capture
   records the right moment (first published audio). C1 will show this early,
   which is a good reason to run C1 soon.

## Next actions

1. Taha reviews and signs `01-APPROVAL-distress-wording.md`.
2. Muneeb picks the selection option in Issue B.
3. Issues A, B and C are posted as #173, #174 and #175 (status:backlog).
