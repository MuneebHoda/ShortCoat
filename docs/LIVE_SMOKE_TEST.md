# Live smoke test (synthetic, voice-only Internal Medicine)

**#147 offline preparation only:** the v2 addendum below is a proposed execution
checklist, not authorization or evidence of a run. The P1–P7 statuses below are
explicitly historical (`d6b2630`); reverify deployment and acceptance evidence at
the selected revision. A closed issue or merged proposal is not operational proof.
Do not run commands in this document as part of offline preparation.

**Who runs this:** Taha. **First** against the development environment; the
production subset runs only after the development run passes and Muneeb and Taha
approve production. Each run needs the owner's explicit authorization for that
environment and its vendor use. Coding agents never run it.

**Data rule:** synthetic accounts and made-up documents only. Never a real
applicant, CV, statement, transcript or report. **Record numbers, yes/no and fixed
codes only.** Never paste transcripts, captions, report text, CV text, emails or
screenshots that show any of those.

## 1. Environment

| Item | Development run | Production subset |
| --- | --- | --- |
| LiveKit project | `matchwise-dev` | `matchwise-prod` (observability, recording, Egress and log drains off) |
| Web | Replit development workspace | Replit Reserved VM, web-only profile |
| Agent | Hosted agent in `matchwise-dev`, deployed per the LiveKit deploy procedure (#48 follow-up) | Hosted agent in `matchwise-prod`, same reviewed SHA as the web |
| Database | Development database, migrated by hand (pilot setup checklist step 5) | Production database |
| Accounts | 4 synthetic pilot emails on a reserved test domain (for example `pilot-01@example.invalid` to `pilot-04@example.invalid`) plus one admin email, listed in `PILOT_ALLOWED_EMAILS` / `ADMIN_EMAILS` | Same pattern, separate list |
| Documents | One made-up CV PDF and one made-up personal statement for a fictional applicant | Same files |

Settings for both: the [pilot setup checklist](PILOT_SETUP_CHECKLIST.md) step 3
and step 4, including `APP_ENV=production`, `MOCK_MODE=false`,
`DEV_AUDIO_ENABLED=false`, `AVATAR_MODE=none`, an exact HTTPS `PUBLIC_ORIGIN`
and `MAX_CONCURRENT_INTERVIEWS=3`.

Start the web in the development workspace (one process, no migration at start):

```bash
npm ci --prefix client --ignore-scripts
```

```bash
npm run build --prefix client
```

```bash
uv run --all-packages --locked uvicorn matchwise_web.main:app --host 0.0.0.0 --port 5000 --workers 1 --no-access-log
```

## 2. Prerequisites and what each step depends on

Mark a step **BLOCKED** (not failed) when its prerequisite is not merged and
deployed. Record which prerequisite blocked it.

| Prerequisite | Needed by | Status on `main` at `d6b2630` |
| --- | --- | --- |
| P1 Production agent runtime (#106) and the agent image and deploy procedure (#48 follow-up) | All interview steps | Not merged |
| P2 Production student journey wired (runbook B6 item 4) | T2 to T8 | Not on `main`: the integrated setup flow mounts only in development mock mode |
| P3 Privacy notice approved and acknowledgement implemented (runbook B6 item 3) | T2 | Not on `main`: the production client shows the privacy hold |
| P4 CV planner accepted by Anthropic (#102) and `SETUP_PLANNER_ENABLED=true` | T2 with a CV | Unresolved; live acceptance failed on 2026-11-11 |
| P5 Live report composition (runbook B6 item 5) | T3, T4 report and PDF | Not on `main`: the production agent path has no report consumer |
| P6 Admission pause and in-progress count | T9 | In review (separate issue) |
| P7 Refunds for system-side failures | T10 | In review (separate issue) |

## 3. Steps

Use a laptop with Chrome and wired earphones unless a step says otherwise.

| ID | Step | Expected result | Record |
| --- | --- | --- | --- |
| T1 | Admin signs in, generates a sign-in code for `pilot-01` (FR-60), then `pilot-01` signs in with it | Sign-in succeeds; admin dashboard shows the tools; a non-admin account gets no admin access | pass/fail |
| T2 | `pilot-01`: setup, upload the made-up CV and statement, review the profile, remove one fact | Profile shows extracted facts; the removed fact stays removed; no error code | pass/fail; error code if any |
| T3 | Device check, start a **15-minute** interview, answer naturally until Dr. Morgan winds down and closes; wait for the report; download the PDF | Greeting within a few seconds; wind-down near 15 minutes; report shown; PDF opens | pass/fail; report time (stopwatch, seconds); PDF opened (yes/no) |
| T4 | Account `pilot-02`: same as T3 with a **30-minute** interview | As T3, wind-down near 30 minutes | pass/fail; report time |
| T5 | During T3 or T4: interrupt Dr. Morgan mid-sentence 3 times; once, cough briefly instead | Dr. Morgan stops each time and listens; after the cough he resumes | interruptions honored (n of 3); false interruption resumed (yes/no) |
| T6 | Account `pilot-03`: deny microphone permission, then answer by typing | Typed answers accepted; Dr. Morgan still speaks; captions on | pass/fail |
| T7 | During T6: pause, wait 30 seconds, resume; then say "I'd like to stop the interview" and confirm | Pause and resume work; spoken end is confirmed, then the interview ends | pass/fail |
| T8 | **3 interviews at once:** `pilot-01` to `pilot-03` on three devices start within one minute; then `pilot-04` tries to start | Three run normally; the fourth sees "All interviewers are busy" and its allowance is unchanged | 3 running (yes/no); 4th refused (yes/no); per-interview latency (section 4) |
| T9 | During a running interview, admin turns on the admission pause; another account tries to start; admin turns it off | Running interview continues; the new start shows "temporarily paused" and uses no allowance; after resume it can start | pass/fail; in-progress count shown (number) |
| T10 | During a running interview past 6 minutes, stop the agent (redeploy or restart it in `matchwise-dev`) | Interview ends without a report; within 4 minutes the account can start again (refunded) | refunded (yes/no); minutes until refunded |
| T11 | `pilot-01` (used in T3) tries another interview; admin grants one more; `pilot-01` retries | First attempt shows the allowance-used page; after the grant the start is allowed | pass/fail |

## 4. Measuring latency and report time (numbers only)

**Response latency.** The agent records, per interview, the number of turns and
the median and 90th-percentile time from the end of the student's turn to the
first interviewer audio (`interviews.timings`). After each run, read them with a
read-only query against **the development database**:

```bash
psql "$DATABASE_URL" -X -A -F ' ' -c "BEGIN READ ONLY; SELECT target_minutes, status, timings->>'turns', timings->>'medianEndToFirstAudioSeconds', timings->>'p90EndToFirstAudioSeconds' FROM interviews WHERE started_at > now() - interval '1 day' ORDER BY started_at; COMMIT;"
```

The query returns only lengths, statuses and numbers. Targets (PRD section 8):
**median 1.5 s or less, p90 3 s or less**, measured over clearly finished
answers. Record every row; do not average away a failing interview.

**Report time.** PRD target: **median 40 s or less** from the interview ending.
Start a stopwatch when Dr. Morgan's closing line ends (or the End button is
pressed) and stop it when the report is displayed. Record seconds only. The
agent also prints one numbers-only line per interview (#115), for example
`{"event": "report", "reportDelivered": true, "reportGenerationSeconds": 31.4, "reportStatus": "complete"}`;
read it from the `matchwise-dev` agent logs (`lk agent logs`) and record
`reportGenerationSeconds` beside the stopwatch value.

## 5. Pass and fail criteria

- **Pass:** T1 to T11 pass (or are BLOCKED with a named prerequisite); every
  interview's median is 1.5 s or less and p90 3 s or less; median report time
  over T3, T4 and T8 is 40 s or less; no unexpected error code.
- **Fail:** any step fails, any latency or report-time target is missed, or any
  abort condition occurs. A missed target is recorded as a failed target, not
  replaced with the measured value.

## 6. Abort conditions (stop immediately, end all sessions, record the code)

- Any real personal data appears anywhere, or a real person joins.
- Anything other than synthetic content would be sent to a vendor.
- A camera or screen track is published into the room.
- An error page or response shows a stack trace, secret, connection string or
  provider diagnostic text.
- `matchwise-prod` shows observability, recording, Egress or a log drain on.
- Spend or usage on any vendor exceeds the amount the owner approved for the
  run.
- An interview continues past its hard stop (30 or 60 minutes).

## 7. Results table to paste back (no content)

| Run | Environment | Date | Web SHA | Agent SHA and instruction version | Step | Result (pass / fail / BLOCKED: Pn) | Turns | Median s | p90 s | Report s | Error code |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | dev | | | | T1 | | | | | | |
| 1 | dev | | | | T2 | | | | | | |
| 1 | dev | | | | T3 | | | | | | |
| 1 | dev | | | | T4 | | | | | | |
| 1 | dev | | | | T5 | | | | | | |
| 1 | dev | | | | T6 | | | | | | |
| 1 | dev | | | | T7 | | | | | | |
| 1 | dev | | | | T8 (each of 3) | | | | | | |
| 1 | dev | | | | T9 | | | | | | |
| 1 | dev | | | | T10 | | | | | | |
| 1 | dev | | | | T11 | | | | | | |

**Production subset** (after approval): T1, T3, T5, T8, T9 and T11 against
`matchwise-prod`, plus a readback that observability, recording, Egress and log
drains are still off.

## 8. Proposed v2 acceptance addendum (#147; BLOCKED pending prerequisites)

This supplements, not replaces, #49 and T1–T11. It introduces no runtime setting,
vendor call, deployment, migration, survey change or additional content retention.
The [setup gate](PILOT_SETUP_CHECKLIST.md#issue-147-offline-feature-gate-preparation)
must pass before an authorized human schedules a run.

### Required authorization and evidence

- Record exact reviewed web and agent SHA, instruction version, environment and
  engine selection using non-secret metadata. Require the same reviewed revision
  across web and hosted agent; verify the deployed artifacts, not just GitHub.
- [FR-31 is deferred](DECISIONS.md#fr-31-release-scope) for all releases,
  including real-student pilots and production. Record V2-SAFETY separately
  as deferred and untested. Exclude only that future feature from mandatory
  cases. V2-TYPED and the other #175 checks remain required.
- Reconcile #139 benchmark findings and #115/#107/#102/PR #128 report/CV acceptance
  with the selected revision. Do not infer live acceptance from offline mocks.
- Obtain fresh authorization naming environment, synthetic scenarios, provider
  use, duration, spend limit and operator. Previous diagnostic approvals are
  consumed; none can be reused.
- Verify isolated development/staging services and database, approved privacy
  notice, regional resources, vendor retention and recording/tracing/log drains
  off. Never switch production settings to facilitate this test.
- Establish rollback to v1 and cancellation/cleanup before starting. No v1 removal.
  Resource changes, migrations, deployment and destructive outage exercises each
  require their own relevant approval.

### Human-run scenario plan (all NOT RUN in this preparation)

| Case | Exercise | Evidence required, without content |
| --- | --- | --- |
| V1 | Existing v1 control run | T1–T11 results; no regression |
| V2-15 / V2-30 | Complete synthetic 15- and 30-minute interviews | Sign-in, privacy, fictional CV review/removal, conversation, report and PDF pass/fail; actual engine and revision |
| V2-LONG | Short answers and at least 30 seconds of continuous speech | Final-answer grounding pass/fail; usable prepared-note numerator/denominator; final-turn delay |
| V2-CORRECT | Last-second correction to an earlier answer | Stale note rejected; no question based on the superseded account; unnecessary rerun count |
| V2-CALLBACK | Reference to an answer many minutes earlier | Correct source linkage and current-main parent; no double-scoring, missing-context count |
| V2-INTERRUPT | Interrupt bridge and locked question, then correct/answer | Actual playback attribution; no unspoken text scored; cancellation count |
| V2-TYPED | Deny microphone, use typed input, mute, pause/resume, confirm End | Control parity; no forced audio; End precedence; safe partial/no-evidence result |
| V2-NOTES | Bad, late, stale and missing Director notes | Validated fallback only; no invalid item, implicit domain credit or speculative speech |
| V2-FAIL | Separately approved model outage and agent failure | No provider substitution; bounded retry/cancellation; trusted refund and cleanup |
| V2-SAFETY (deferred) | Future #173 review using approved #146 synthetic cases | Before introducing the feature, verify the response and controls, patient and fictional contexts, and absence of health-status scoring or alerts. |
| V2-THREE | Three concurrent synthetic interviews; fourth admission attempt | Per-session timings and quality; fourth refused without allowance loss; no cross-session evidence |
| V2-ROLLBACK | Authorized selection rollback | New sessions use v1; in-flight behavior follows the approved rollout contract, without changing engine mid-session |

Human qualitative review must check relevant follow-ups, complete-current-answer
grounding, meaningful earlier callbacks, no repetitive praise, no invented
CV/program facts, preserved bank coverage and no protected-trait probing.
A stale or inappropriate follow-up fails quality even when latency is excellent.

### Measurement definitions and limitations

Measure the observed end-of-student-speech timestamp for a finalized answer to
first **published, guarded interviewer audio**. Do not substitute the arrival of
the STT final event, first model token or first synthesized bytes. Record the
measurement source/clock boundary and sample count. Pauses, interruptions and
failed/no-audio turns must be counted separately with fixed reasons, not silently
dropped to improve percentiles. Never average away a failing concurrent session.

Record p50/p90/p95 per session and the declared combined sample population.
Use the existing approved pilot gate **median ≤1.5 seconds, p90 ≤3 seconds**.
The candidate p95 <2.5 seconds target is not an adopted SLA. Record report
completion timing against the existing median ≤40 seconds target as well.

Separately measure final-turn decision delay, Director note readiness, Voice
TTFT and complete-text time, Soniox first audio, retries and cancellations.
Record final-answer grounding, usable prepared notes (count/total), unnecessary
Director reruns, missing historical context and late-correction pass/fail.
Define sampling and counting rules before running; do not invent metrics from
unavailable traces. No new metrics storage is authorized by this checklist.

The existing database query above provides a limited summary; it does not prove
all these component measurements or browser-audible latency. The existing v2
benchmark explicitly uses simulated timings. Mark unavailable measurements
`BLOCKED: measurement boundary unavailable`; do not substitute simulated results.
Claim browser-audible latency only after a separately specified, privacy-safe
end-device measurement. Recording audio is not authorized.

### Sanitized evidence and decision

| Reviewed SHA / engine / environment | Case | Result | Fixed blocker/failure code | Sample count | p50 / p90 / p95 seconds | Component timings available | Quality counts/pass-fail | Reviewer/date |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Not selected | Required v2 cases | NOT RUN | LIVE_AUTH_PENDING | 0 | Not measured | Not measured | Not reviewed | Pending |
| Not selected | V2-SAFETY | NOT RUN | FR31_DEFERRED | 0 | Not measured | Not measured | Not reviewed | Deferred |

Use only non-content run aliases, numbers, yes/no, dates and fixed codes. No
account emails, identifiers tied to applicants, transcripts, prompts, CVs, report
text, screenshots, credentials or raw provider errors in the evidence.

Any blocked required case means **v2 acceptance remains BLOCKED**, not passed.
Any failed required case means not ready. Approval requires all mandatory cases
passing, independent human quality/safety sign-off and the separate release
decision. Defer optional numeric naturalness/relevance surveys; do not add a
migration or new retention path here. Keep #147 open until real acceptance gates
are satisfied; this document does not authorize merge, rollout or deployment.
