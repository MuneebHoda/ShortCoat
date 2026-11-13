# Live smoke test (synthetic, voice-only Internal Medicine)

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
