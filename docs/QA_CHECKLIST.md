# Pilot QA checklist — #49

**Requirements-derived replacement, not recovered handover evidence.**
The original QA checklist was unavailable (OD-03). This checklist is derived from
PRD §§8–12, Technical Specification §§4.10/10.3–10.4/16–20, the current Prompt
Architecture, OPEN_DECISIONS and owner decisions D1–D6. Existing source precedence
applies. It supplements #47, #48 and #147 rather than claiming those are complete.

No checked box means “implemented somewhere.” Check a box only with evidence at
the reviewed release SHA. `NOT RUN`, `BLOCKED`, `FAIL` and `PASS` are distinct.
No mandatory blocked case may be counted as passing. CI cannot prove manual QA.
This document authorizes no vendor request, deployment, migration or recruitment.

## 1. Candidate and authorization

- [ ] Record reviewed full SHA, instruction version and schema head; verify both
  deployed web and agent artifacts match, not merely their repository branches.
- [ ] Owner records engine, Internal Medicine content approval, release geography,
  supported browsers/devices, avatar/camera settings and report display flags.
- [ ] Identify the authorized operator and independent reviewer, environment,
  fictional fixtures, vendor/spend/time limits and permission for outage drills.
- [ ] Verify separate staging database and projects, private access, exact origin,
  runtime secret presence and account settings through approved private readback.
  Never put credentials, account email lists or connection strings in QA evidence.
- [ ] Reconcile #2/#3/#21/#46/#37/#47/#48 dependencies using implementation AND
  operational evidence. Closed issue status alone is insufficient.
- [ ] For v2, verify the authorized selection path and the student's pause,
  resume and end controls. [Automatic distress pauses](DECISIONS.md#fr-31-release-scope)
  are deferred for all releases.
- [ ] Preserve v1 as default. Optional modes are tested only if explicitly in the
  candidate release; record owner-approved exclusions, not assumed exemptions.

## 2. Physical-device/browser matrix

Record actual hardware model, OS version, full browser version, network class,
input/output device, date and operator for each row. Pin “latest” at execution
time. Desktop Chromium, emulated viewports and simulated media do not satisfy
Safari/iOS/Android or physical audio tests.

| Physical platform | Browser coverage | 15-min | 30-min | Earphones / speaker | Controls / recovery / PDF |
| --- | --- | --- | --- | --- | --- |
| Windows laptop | Chrome, Edge, Firefox, each separately | NOT RUN | NOT RUN | NOT RUN | NOT RUN |
| macOS laptop | Safari, Chrome, Edge, Firefox, each separately | NOT RUN | NOT RUN | NOT RUN | NOT RUN |
| iPhone | Safari; other supported browsers declared by owner | NOT RUN | NOT RUN | NOT RUN | NOT RUN |
| iPad | Safari; other supported browsers declared by owner | NOT RUN | NOT RUN | NOT RUN | NOT RUN |
| Android phone | Chrome; Edge/Firefox if included in supported scope | NOT RUN | NOT RUN | NOT RUN | NOT RUN |
| Android tablet | Chrome; Edge/Firefox if included in supported scope | NOT RUN | NOT RUN | NOT RUN | NOT RUN |

Explicitly resolve the broad PRD browser promise before limiting support.
Unsupported platform/browser combinations require a recorded scope decision;
do not silently reduce the matrix to Chrome.

For each supported combination:
- [ ] Sign-in failure/success, privacy refusal/acceptance and reload isolation.
- [ ] Fictional CV upload, grounded profile, removal and no cross-account leakage.
- [ ] Complete 15/30-minute interview, report delivery/ACK and PDF opening locally.
- [ ] Short/long answers, thinking silence, backchannels, cough and deliberate
  interruption. Verify no unspoken question or late caption is treated as heard.
- [ ] Typed-only microphone denial, mute, pause/resume, keyboard and caption use.
- [ ] Phone lock/background/foreground and network loss/reconnect; include bounds
  before/at timeout, stale status, late report and duplicate ACK.
- [ ] User-confirmed End, partial/insufficient-evidence report, and unrecoverable
  state loss. Do not promise a partial report when its evidence no longer exists.
- [ ] Allowance used, authorized extra grant, busy admission and admission pause.
- [ ] Report/PDF disappear on navigation/sign-out; no content recovery on reload.
- [ ] Screen-reader/manual accessibility review; automated labels/contrast alone
  are not assistive-technology acceptance.

## 3. Actual measurements

Keep only numeric samples, fixed codes, synthetic run aliases and version metadata.
No screenshots containing content, HAR bodies, recordings, prompts, CVs, report
text, student identifiers or raw provider errors.

| Measure | Boundary / recording | Acceptance |
| --- | --- | --- |
| Conversation latency | Observed end of speech to first published guarded audio; declare clock/event source and missing samples | Median ≤1.5s, nearest-rank p90 ≤3s |
| Browser audible latency | Separate end-device measurement, only if explicitly claimed | Do not relabel SDK audio availability as audibility |
| Report readiness | Terminal event to report visible and usable; separately record evaluator generation and delivery | Median ≤40s |
| Mobile data | OS/device byte counters before/after; duration, MiB, MiB/min, network and selected modes | Owner-approved budget needed; PRD supplies no numeric data cap |
| Cost | Actual synthetic usage counters and dated approved vendor rates; separate speech/AI, LiveKit and any avatar charges | Compare with PRD “about $0.38 per 30 min” speech/AI baseline; owner reviews deviations |
| Concurrency | Three simultaneous complete synthetic sessions and fourth-start refusal | D5 cap 3; do not raise to PRD's older 5 without written capacity approval |

Predeclare sample population and count. Include individual sessions and concurrent
sessions, failed/no-audio turns, cancellations, timeouts and exclusion reasons.
Do not average away a failed device or silently exclude slow turns. Record
small-sample limitations; no invented minimum sample size or acceptance threshold.
Do not use simulated benchmark values as actual measurements.

For v2 additionally use the #147 checklist for note usefulness, late corrections,
earlier context, final-answer grounding, component timing and optional p95.
The candidate p95 <2.5s is not an adopted replacement for median/p90.

## 4. Optional modes and privacy

- [ ] Disabled avatar/camera paths work without publishing camera/screen tracks.
- [ ] If avatar enabled, verify actual join, ~20s fallback, mid-call loss, still
  image/captions/audio continuation and phone data-saver behavior.
- [ ] If camera enabled, verify browser-only computation, permission denial,
  device failure, worker disposal and only approved summary numbers leaving it.
- [ ] Read back LiveKit observability/recording/Egress/log drains, regions and
  quotas; Soniox retention/capacity; Anthropic retention/workspace/rate limits;
  avatar vendor terms only when enabled. Distinguish account facts from public docs.
- [ ] Privacy notice matches the exact selected providers and processing. Obtain
  owner approval for any changed notice version; preserve acknowledgement rules.
- [ ] No content in server/browser logs, analytics, storage, DB or error output.
  Use synthetic canaries and existing fail-closed privacy reporters; do not weaken
  them to obtain traces.

## 5. Release/recovery rehearsal — separate operator authorization

- [ ] Use #48's reviewed build/manifests and exact web/agent/instruction/schema
  compatibility checks; production credentials never enter PR CI or agent tools.
- [ ] Validate single web process/instance for in-memory ticket ownership.
- [ ] Pause admissions, drain, perform any separately approved migration, deploy
  agent then web, smoke-test, reopen in the approved order.
- [ ] Rehearse rollback to a compatible previous candidate with admissions closed.
  Do not assume reverse schema migration is safe; use the approved compatibility
  procedure and preserve database data.
- [ ] Exercise authorized agent/provider outage, recovery, capacity release and
  trusted refund; a browser claim must not award a refund.
- [ ] Verify no in-flight interview is sacrificed except an explicitly approved
  emergency procedure; record stop/recovery decisions as fixed codes.

Offline manifest/rollback tests verify tooling, not an actual hosted rehearsal.
See `scripts/release/preflight.py`: its staging blockers must not be suppressed.

## 6. Owner decision and evidence record

Owner decisions required: final specialty pack, score-display flags, partial-report
behavior, participant/support ownership, supported device/mode scope, residual
risks, working name/domain clearance before public launch, and release approval.
No domain purchase, invitations or external messages are authorized here.

Use [PILOT_QA_EVIDENCE.md](PILOT_QA_EVIDENCE.md) to record:

| Candidate | Criterion/device | State | Evidence link / numeric counts | Fixed blocker | Operator/reviewer/date |
| --- | --- | --- | --- | --- | --- |
| Reviewed full SHA | One row per required case | PASS / FAIL / BLOCKED / NOT RUN | No content | Explicit when unmet | Required |

**GO** requires all mandatory evidence, privacy/contract approvals and owner
sign-off. Otherwise **NO-GO**, with named blockers and the smallest next actions.
Even GO is not permission to publish or invite students: those need a separate
explicit owner action. Keep #49 open until its actual acceptance is complete.
