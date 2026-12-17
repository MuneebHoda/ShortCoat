# Decisions, errata and verified facts

Lasting decisions and every resolved **(verify)** item go here, newest first within each section. Codex adds entries as it works; Taha's decisions are marked "Taha."

Entry format: `YYYY-MM-DD | decision or fact | why or source (link) | who`

## Conversation Engine v2 architecture and prompt approval (#138/#140)

### FR-31 release scope

- 2026-12-17 | Defer FR-31 (#173) for all releases, including real-student pilots and production. Automatic distress detection, a resulting pause and the offer to end are outside current release acceptance. The feature remains open and unimplemented. Its design, clinical review and privacy review are required before introducing it. Keep student controls, output guards, independent release safety and privacy review, [#175](https://github.com/MuneebHoda/ShortCoat/issues/175) and owner sign-off. This supersedes only the #146/#173 launch dependency in #191 and the earlier decisions below. | [#249](https://github.com/MuneebHoda/ShortCoat/issues/249) | Owner direction in Codex

### Earlier decisions

Recorded 2026-11-20 under #138. Muneeb Hoda relayed in chat on 2026-11-20: "Taha approved the reviewed #138 and #140 changes." This records Taha Nasim's approval as relayed by Muneeb; it is not an independently observed GitHub comment from Taha. The reviewed architecture/source wording is recorded here; implementation, integration and merge approvals remain issue-specific.

- 2026-12-01 | V2 is the intended production conversation engine. Select it explicitly at hosted worker startup with APP_ENV=production, AGENT_RUN_MODE=production and CONVERSATION_ENGINE=v2. V1 remains the startup default and engine rollback. This supersedes the production configuration refusal recorded on 2026-11-23. Production activation requires #173 safety acceptance, #175 live acceptance, privacy review and coordinated release sign-off | Owner authorization in Codex, [#191](https://github.com/MuneebHoda/ShortCoat/issues/191) | Muneeb
- 2026-11-23 | v2 does not use the student's prior-interview question history. The agent receives no previous question IDs, so v2 shortlists treat every eligible bank question as fresh, and questions asked in a v2 session are not added to history. Repeating a question in a later interview is acceptable because interviews should feel natural. This supersedes the 2026-11-20 prior-interview repeat rule for v2 only; v1 random-draw repeat avoidance (FR-68) is unchanged. #177 is closed as not planned. `docs/PRD.md` FR-67 (v2 authorization paragraphs) and `docs/PROMPT_ARCHITECTURE.md` section 3.1 are updated to match, with owner approval for the protected-doc edit given in the same session | Owner direction in a Claude Code session, superseding the #177 plan in PR #178 | Taha and Muneeb
- 2026-11-23 | #146/#173 safety work is paused. It is a **recommendation, not a blocker** for development: v2 may run in development and staging, including live synthetic sessions with fictional applicants, before #173 is built. Missing safety behavior should be flagged in run notes and PRs, but it does not stop work. It remains **required** before any real-student pilot or production use, and the production refusal of v2 in `agent/matchwise_agent/config.py` stays in place. This narrows the 2026-11-20 entry below and the #174/#175 dependency text to pilot and production only | Owner direction in a Claude Code session | Taha and Muneeb
- 2026-11-23 | Questions asked in a v2 session are not added to the student's question history; history stays the v1 random draw (`drawn_item_ids`). Repeating a question in a later interview is acceptable because interviews should feel natural. The 2026-11-20 repeat rule still applies to the history that is recorded | Owner direction during #174/#177 review (PR #178) | Taha
- 2026-11-20 | v1 remains the default. Opt-in v2 keeps one coordinator, state machine and speech path: code Referee authorizes actions, background Director recommends from authorized choices, Voice supplies only a brief optional bridge before the exact code-resolved question | Reviewed #138 decision package; approval relayed in chat | Taha, relayed by Muneeb
- 2026-11-20 | v2 order is opener, two fit items, competency, application, applicant questions, close. Keep existing budgets/hard stops. Thirty minutes seeks PROF/TEAM/SELF/REAS/LEAD; 15 minutes uses PROF/TEAM/SELF with target three and minimum two distinct mains where time permits. Optional follow-ups/application extras yield first; student ending and hard stops win | Reviewed #138 decisions A1/A2 | Taha, relayed by Muneeb
- 2026-11-20 | v2 prior-interview repeats may be restored only to reach two shortlisted candidates, never to pad two fresh candidates to three; current-session repeats and blocked IDs stay excluded. Bridge-only audio does not establish an asked/scored question, and unknown interruption alignment remains unknown until the approved speech/evidence contract resolves it | Reviewed #138 A2 and speech/evidence recommendations | Taha, relayed by Muneeb
- 2026-11-20 | Preserve two probes/follow-ups per main with no implicit-domain exemption; observed evidence does not grant assessed coverage. Scored bank mains use canonical or individually owner-approved alternate wording. Complete bridge plus question is guarded before audio; v1 prepared audio remains unchanged | Reviewed #138 decisions A3/A4/A8/A11 | Taha, relayed by Muneeb
- 2026-11-20 | Director output remains exactly `move,item,cv,hook,ask`; code owns stamps, provenance and final-answer reconciliation. Initial bounds: current answer 16,000 characters, two recent exchanges 4,000 total, one older source excerpt 500, eight approved fact highlights 1,500 total, full rendered input 32,000. Incomplete current-answer context disables answer-dependent hooks/follow-ups. A changed final answer invalidates a prepared note; one final decision has a 1.0-second total deadline, then an authorized non-assumptive fallback | Reviewed #138 interface/context/turn recommendations; exact prompts owned by #140 | Taha, relayed by Muneeb
- 2026-11-20 | Preserve median ≤1.5 s/p90 ≤3 s end-of-speech to first published guarded audio acceptance. p95 <2.5 s remains a proposed additional target, not a replacement or achieved result. No provider, model, storage, retention, allowance, score-math or deployment change follows from this architecture approval | Reviewed #138 decisions A10/A12 | Taha, relayed by Muneeb
- 2026-11-20 | #146 safety policy/control/message approval remains required before pilot. FR-31 pause/offer-end remains authoritative; this approval does not authorize a crisis classifier, alert channel or delayed-resources-only response. #115/#107 report work and PR #128 setup work remain separately owned | Reviewed #138 safety/dependency boundary | Taha, relayed by Muneeb

## Camera presence (#42)

Recorded 2026-11-12 under #42. Approval: Taha Nasim (`tahanasim11`, product owner), 2026-11-12, issue #42 comment and the coordinated pilot plan approval. Details in [camera feedback](../client/CAMERA.md).

- 2026-11-12 | Sampling: when the student turns camera feedback on, the camera is analyzed in the browser throughout the interview (greeting, while Dr. Morgan speaks, answers and closing), not only during answers. Per-answer and whole-interview totals are reported, including greeting and closing smile share. Resolves the answer-only versus greeting/closing question in Technical Specification 14 | Issue #42 owner comment | Taha
- 2026-11-12 | What the report shows: eye contact and greeting/closing smile as presence measures (share of time), plus steadiness and framing tips. Presence cues only, never emotion or personality judgments, never part of any score (FR-38). The browser shows its own totals; ReportEnvelope v1 is unchanged | Issue #42 owner comment; plan Q1 | Taha
- 2026-11-12 | Only the approved numeric totals leave the browser, only over `mw.getCameraMetrics` to the bound agent. Video is never published. The camera never blocks starting or finishing an interview; model-load, permission, calibration and low-frame-rate failures show an explicit unavailable state | Issue #42 owner comment | Taha
- 2026-11-12 | Thresholds are **provisional** and tuned during pilot QA (#49): yaw ±15°, pitch ±12°, gaze offset 0.35, look-away over 2 s, smile score 0.5, centered in the middle 40%, face height 25% to 60%, mean luma 0.25 to 0.85, minimum 3 fps over 10 s; tip limits in client/CAMERA.md | Plan Q3 | Taha
- 2026-11-12 | MediaPipe runs in a dedicated module worker that receives the same narrow worker-only `'wasm-unsafe-eval'` CSP exception as the PDF worker (#97); `.wasm` and `.task` are served only as hashed build assets. No page-wide WebAssembly permission | Plan Q2 | Taha
- 2026-11-12 | `EYE_TRACKING_ENABLED` is passed to the live web process (web allowlist in `scripts/release/supervisor.py`) | Plan Q5 | Taha
- 2026-11-12 | MediaPipe pinned to 0.10.35 because every 1.x release contains a usage logger that posts to `odml.pa.googleapis.com`; the build fails if any built file names that host | Verified in the package sources | Claude Code (for review)
## Production student journey (#114)

Recorded 2026-11-12 under #114. Approval: Taha Nasim (`tahanasim11`, product owner), 2026-11-12, issue #114 ("Owner decisions for this issue") and the coordinated pilot plan approval (Q7). Notice text: [privacy notice](PRIVACY_NOTICE.md).

- 2026-11-12 | Privacy notice version 1 approved verbatim. Acknowledgement is required once per notice version; a new version prompts again. Only the account, the notice version and the acknowledgement time are stored (`privacy_acknowledgements`, migration `0006_privacy_and_specialty_taps`). Setup creation (`/api/cv/parse`) and interview start refuse with a fixed `privacy_acknowledgement_required` code until the current version is accepted | Issue #114 | Taha
- 2026-11-12 | Interview lengths: 15 and 30 minutes | Issue #114 | Taha
- 2026-11-12 | Specialties: Internal Medicine is the only selectable specialty. General Surgery, Family Medicine, Pediatrics, Pediatric Neurology (Child Neurology), Psychiatry and PM&R are shown as "Coming soon" and each tap is counted | Issue #114 | Taha
- 2026-11-12 | A coming-soon tap records which specialty was tapped, as one value from the fixed list `general-surgery`, `family-medicine`, `pediatrics`, `pediatric-neurology`, `psychiatry`, `pmr`. No free text. The browser, the API contract and a database check all refuse any other value; the admin dashboard shows taps per specialty (taps recorded before this change show as "unattributed") | Plan Q7 (changed default); PRD section 9 | Taha
- 2026-11-12 | Devices: phones, tablets and laptops. The device check has a speaker tone, a local microphone level test (never published, recorded or sent; stops after 10 seconds, on Stop and when the page is left) and, on touch devices, the earphones/Wi-Fi tip | Issue #114 | Taha
- 2026-11-12 | The camera feedback toggle is shown, off by default, only when the global camera setting is on; the camera feature itself is #42 | Issue #114 | Taha
- 2026-11-12 | `setup_started` is sent by the production setup once per page load (the dashboard counts distinct visitors). The development and mock-mode previews send nothing for setup | Funnel step in PRD section 9; implementation detail | Claude Code (for review)

## Release and pilot operations

- 2026-11-12 | Restricted staging uses dedicated externally managed PostgreSQL, preserving D4's Alembic-only schema authority. It must not reuse the demo database. This choice does not authorize provisioning, spending, credential changes or migrations | Owner selected "External PostgreSQL (recommended)" during the Replit pipeline migration | Taha

Recorded 2026-11-12 under #48 (PR #105). Approval: Taha Nasim (`tahanasim11`, product owner), 2026-11-12, in the coordinated "next issues and voice-only production readiness" request. These entries record decisions only. Each code change they need has its own approved issue.

- 2026-11-12 | D1 hosting (runbook blocker B2): Option A. The web API and built client run as a single instance on one Replit Reserved VM. The agent is a LiveKit Cloud hosted agent built from `agent/Dockerfile` and deployed with the `lk` CLI. Separate `matchwise-dev` and `matchwise-prod` LiveKit projects. The #93 single-VM web-plus-worker bundle is a local development and testing tool only, never a production path | Matches Technical Specification 19.3, so no erratum is needed; [release runbook](RELEASE_RUNBOOK.md) section 4 | Taha
- 2026-11-12 | D2 production specialties: Internal Medicine only. The production allowlist is exactly `("internal-medicine",)`. General Surgery stays unavailable until #24 delivers an owner-approved pack | PRD FR-45; OD-02; #24 | Taha
- 2026-11-12 | D3 release and rollback order (resolves OD-11): pause new starts, drain, apply schema changes if any, deploy the agent, deploy the web, run the synthetic smoke, reopen. Rollback follows the same order. Never release with interviews in progress, except an owner-approved emergency rollback. An admin-only admission pause and an in-progress count are built under a separate approved issue | [Release runbook](RELEASE_RUNBOOK.md) section 5; OD-11 | Taha
- 2026-11-12 | D4 schema authority (runbook blocker B4): Alembic only. The repository's Alembic history is the single source of truth. Replit managed schema publishing stays off. Migrations run by hand, only while drained | [Staging preparation](STAGING_PREPARATION.md#database-ownership-and-disposable-verification) | Taha
- 2026-11-12 | D4 supersedes the run command in Technical Specification 19.2 step 4 ("`alembic upgrade head`, then `uvicorn ...`"): the web start command never runs migrations, and `alembic upgrade head` is a manual release step taken only while drained. The specification text is protected and unchanged | D4 above | Taha
- 2026-11-12 | D5 concurrency: `MAX_CONCURRENT_INTERVIEWS=3` for the pilot. It stays at 3 until Soniox confirms higher concurrent streaming capacity in writing (its published TTS default is 3). The code bounds of 1 to 5 stay unchanged | [Soniox evidence](vendor/SONIOX.md) | Taha
- 2026-11-12 | D6 refunds: an interview that ends because of a system-side cause (agent crash or loss, a deploy or restart, a hard kill, a provider failure) is refunded, following Technical Specification 4.9. An interview that the student ends or abandons uses up their allowance. When no report can be produced because the evaluator or its provider failed, the interview is refunded on the agent's server-side signal; it counts as used only when a report was produced and the student left before receiving it. A browser claim alone never triggers a refund (OPEN_DECISIONS, decision 3) | Technical Specification 4.9; PRD FR-6 | Taha
- 2026-11-12 | D6 supersedes Technical Specification 11.3's sentence "Abandoned interviews stay counted if they passed 5 minutes." The agent keeps posting progress while the student is paused or disconnected (OPEN_DECISIONS, decision 3), so a missing heartbeat means a system-side loss and the reaper refunds it. A student who stays disconnected for more than 2 minutes is still ended by the agent as `client_disconnected`, which keeps its existing technical-error refund. The specification text is protected and unchanged | D6 above | Taha

## Live report step (#115)

Recorded 2026-11-12 under #115. Approval: Taha Nasim (`tahanasim11`, product owner), 2026-11-12, issue #115 and the plan approval in chat (Q1, Q4, Q5, Q6, Q8).

- 2026-11-12 | Pilot report display: `SHOW_DOMAIN_SCORES=false`, `SHOW_WEIGHTED_AVERAGE=true`, `SHOW_GLOBAL_RATING=true`. The rating is labeled "How a faculty rater might rank this interview" with a fixed line that it is not a prediction of match results. Also shown: the coaching summary, per-question detail and three things to practice | Issue #115 | Taha
- 2026-11-12 | Report failures: `report_unavailable` (evaluator or provider failure, nothing produced) is refunded through the #113 signal; `report_undelivered` (a produced report the student did not acknowledge) keeps the interview counted | Issue #115; D6 | Taha
- 2026-11-12 | Report generation bounds: ITEM concurrency 6 and an absolute deadline 120 s after the interview ends. Per-call ceilings, each covering the request and its one repair: setup 10 s (unchanged), report ITEM 30 s, report SYNTHESIS 60 s, never past the absolute deadline. No extra retries | Plan Q4 | Taha
- 2026-11-12 | Camera numbers never reach domain scoring, the weighted average or the global rating. Because the protected Prompt Architecture places scoring and camera comments in one SYNTHESIS request, the agent passes **no** camera input to the evaluator (camera input is optional there); the browser shows its own measured totals and tips (#42). A test with a negative control proves the scores are identical with and without camera input | Plan Q1 condition | Taha (implementation choice by Claude Code, for confirmation)
- 2026-11-12 | Report generation time is recorded as a number only: the agent prints one numbers-only JSON line per interview (`reportGenerationSeconds`, `reportStatus`, `reportDelivered`), like the existing latency report. Storing it in `interviews.timings` would need a migration of that column's check constraint, which #115 does not include | Plan Q6, adjusted | Claude Code (for confirmation)
- 2026-11-12 | `SHOW_DOMAIN_SCORES`, `SHOW_WEIGHTED_AVERAGE` and `SHOW_GLOBAL_RATING` are passed to the live web process (web allowlist in `scripts/release/supervisor.py`) | Plan Q5 | Taha

## Delivery metrics in the live agent (#120)

Recorded 2026-11-12 under #120. Approval: Taha Nasim (`tahanasim11`, product owner), 2026-11-12, in chat ("F3 (delivery metrics): approved ... Record timings and counts only, no content. Mark fillers unavailable if Soniox doesn't provide them through the plugin.").

- 2026-11-12 | The agent collects per answer only numbers: speaking intervals from the SDK's `user_state_changed` events, when the interviewer's turn stopped playing (`agent_state_changed`), pause and disconnect intervals, and a word count taken when the turn is finalized (the text is not kept). The existing `compute_delivery_metrics` turns them into pace, long pauses, answer length and response start (fallback path of Technical Specification 13, `vad_segments`) | Issue #120 | Taha
- 2026-11-12 | Filler words are reported unavailable. Disfluency preservation through the pinned Soniox plugin is not verified here, and the core function marks fillers unavailable until an operational rule is approved | Issue #120 | Taha
- 2026-11-12 | Only answers in the report's own completed segments are measured, and spoken timing is dropped for an item that was answered by typing, so delivery numbers can never make the evaluator reject a report. A failing collector leaves the report without delivery numbers | Implementation choice | Claude Code (for review)

## Build process

- 2026-11-03 | The app is built with OpenAI Codex instead of Claude Code. `AGENTS.md` replaces `CLAUDE.md`; `docs/codex-tasks/M0` to `M7` replace `BUILD_PROMPT.md`; each milestone starts with an ExecPlan in `.agent/plans/` | Codex access is provided through Taha's job | Taha
- 2026-11-03 | Runtime models are unchanged: Claude Haiku 5.5 (live, setup) and Claude Sonnet 5.5 (report) through the Anthropic API, behind a provider-neutral layer | Product decision in PRD Section 4 | Taha
- 2026-11-03 | Node 24 LTS for `client/` tooling (an earlier checklist said Node 20, which reached end of life in April 2026) | Node.js release schedule | Handover
- 2026-11-03 | The existing LiveKit Cloud project "Residency Mock IV Platform" serves as `matchwise-dev`. A separate `matchwise-prod` project (observability off) is created before real students use the app | NEXT_STEPS checklist and Spec 1, 19.3 | Handover; Taha to confirm

## Settled product decisions (summary; details in the PRD and PROMPT_ARCHITECTURE)

- Avatar: Boston Health AI, rendered on their GPUs, joined to our LiveKit room by their Python plugin. Audio-only until the plugin and key arrive.
- Agent on LiveKit Cloud (free tier first, $50/month plan when needed); web API on a Replit Reserved VM; PostgreSQL; React front end; all server code in Python.
- Turn-taking: LiveKit end-of-turn detection, dynamic endpointing 0.6 to 10 s; adaptive interruptions; occasional pre-voiced acknowledgments.
- Expressions: warm smile at greeting and goodbye only.
- Phones: data saver plus a Wi-Fi tip.
- LiveKit recording and observability on in dev (test data only), off in production.
- Report generated by the agent right after the interview, sent to the browser, then forgotten.
- Interview design (IM): fixed opener and fit questions, 9 code-drawn bank items asked as time allows, 2 or 3 CV questions, at most one red flag asked once, at most one optional item, hybrid scripted and natural delivery, half-point scoring with domain scores and global rating shown during testing.
- Pilot: 20 to 40 invited M4s, up to 5 interviews at once, one free interview per 30 days.

## Errata fixed in the docs for the Codex handover (2026-11-03)

- `PROMPT_ARCHITECTURE.md` Section 2 named the setup model variable `LLM_CV_MODEL`; the spec's configuration uses `LLM_SETUP_PROVIDER` / `LLM_SETUP_MODEL`. Aligned to the spec.
- `TECHNICAL_SPEC.md` 4.7 referred to `closing-lines.yaml`; the file is `closing_lines.yaml`. Fixed.
- `TECHNICAL_SPEC.md` 7.4: the old `InterviewPlan` shape and "Plan size" notes (the AI chooses questions, 6 to 7 main items) conflict with the code-drawn plan of 9 items. Marked as superseded by PROMPT_ARCHITECTURE Sections 3 and 7.
- `TECHNICAL_SPEC.md` Section 2 and 9.1: repository tree updated for `AGENTS.md`, `.agent/`, `.codex/`, `docs/DECISIONS.md`, `docs/codex-tasks/`, `docs/vendor/` and `instruction-sets/AGENTS.md`. 19.4 now points to `docs/codex-tasks/`.
- `PRD.md`: companion docs line and "Built with" row updated for Codex. No requirement changed.
- `instruction-sets/`: no content changed. `instruction-sets/AGENTS.md` added (read-only rules for Codex); the loader must exclude it and `README.md` from validation and from the content hash.

## Team decisions still open (defaults in place)

From PROMPT_ARCHITECTURE Section 9:

1. Program-type weight adjustments (`pack.yaml`, TODO). Default weights apply.
2. Optional-item probability (0.5) and category weights (`optional_items.yaml`, PROPOSED).
3. COMM-5 and TEAM-5 blocked for the practice tool.
4. IMG verification item reworded to "where you trained before." Confirm.
5. General Surgery playbook to replace the drafts.

Also open: which of `SHOW_DOMAIN_SCORES`, `SHOW_WEIGHTED_AVERAGE` and `SHOW_GLOBAL_RATING` students see after testing.

## Verify log

Every **(verify)** item in the spec, resolved by Codex with live documentation. Fill in the answer, the source link and the date checked.

| Spec | Item | Answer | Source and date |
|---|---|---|---|
| 2, 18 | LiveKit Agents text-mode testing helpers | | |
| 4.2 | `AgentSession` and turn-handling option names (turn detector, endpointing, interruption, preemptive generation, user-turn limit) | | |
| 4.2 | User-away timeout parameter for the no-answer nudge | | |
| 4.2.1 | Soniox STT plugin options; word-level timestamps | | |
| 4.2.2 | Anthropic plugin prompt caching option and what it caches | | |
| 4.5 | `session.say(text, audio=..., allow_interruptions=...)` signature | | |
| 4.6 | Pre-LLM user-turn hook name (`on_user_turn_completed`) and `llm_node` override | | |
| 4.8, 6.3 | Text-input topic for typed answers (`lk.chat`) | | |
| 5.2 | Expression tag format and whether the plugin strips tags | | |
| 5.3 | Simulcast or low-quality layer for the avatar video on phones | | |
| 6.1 | Participant token grant fields for microphone-only publish | | |
| 6.2 | Caption sync when audio is routed through the avatar | | |
| 8 | FastAPI `UploadFile` spooling and memory-only reads | | |
| 10.3 | Per-session `record=False` (or equivalent) and project observability settings | | |
| 11.3 | `room_finished` webhook setup | | |
| 13 | Soniox disfluencies (filler words) through the plugin | Not verified; fillers are reported unavailable (#120) | Owner decision 2026-11-12 (#120) |
| 18 | Agent console and dev-mode tooling | | |
| n/a | Exact model IDs for Claude Haiku 5.5 and Claude Sonnet 5.5 | | |
