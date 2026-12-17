# Matchwise: Technical Specification

**Version:** v2.0 (LiveKit architecture, pilot)
**Last updated:** November 3, 2026 (Codex handover edits, listed in `DECISIONS.md`)
**Owner:** Taha Nasim (mtnasim@illinois.edu)
**Read with:** `PRD.md` v1.2 (what and why) and `PROMPT_ARCHITECTURE.md` (prompts, question selection, live turn mechanics, scoring and latency). Where this document and `PROMPT_ARCHITECTURE.md` differ on those topics, `PROMPT_ARCHITECTURE.md` wins. Requirement IDs (FR-x) refer to the PRD.

**What changed from v1.0:** Boston Health AI's avatar is rendered on their GPUs and joins a LiveKit room through a Python plugin, so there is no avatar SDK in the browser. The real-time conversation now runs in a Python LiveKit agent instead of in the browser. All server code moves to Python so the agent and web API share one codebase. This document is self-contained and replaces v1.0.

> **Note for the builder:** LiveKit Agents, the Boston Health AI plugin, Soniox, Anthropic, OpenAI, Google and MediaPipe change often. Names and parameters here were checked in October 2026. Confirm each one against current documentation and package typings before coding against it. Anything marked **(verify)** is a known uncertainty.

---

## 1. Architecture overview

```
 Student's browser (phone / tablet / laptop)                         LiveKit Cloud (our project)
 ┌──────────────────────────────────────────────┐                  ┌──────────────────────────────────────┐
 │ React app                                    │   WebRTC         │  Room "mw-<interviewId>"             │
 │  ├ setup, CV review, report, survey, admin   │◄────────────────►│   participants:                      │
 │  ├ LiveKit JS client: publishes MIC ONLY,    │                  │    1. student (mic audio, data)      │
 │  │   plays avatar video + audio, captions    │                  │    2. Matchwise agent (Python)       │
 │  ├ camera presence (MediaPipe, local only)   │                  │    3. Dr. Morgan avatar (video+audio)│
 │  └ builds the PDF locally                    │                  │                                      │
 └───────────────┬──────────────────────────────┘                  │  Agent hosting: Python agent         │
                 │ HTTPS                                           │   Soniox STT → LLM → Soniox TTS ──┐  │
 ┌───────────────▼──────────────────────────────┐   HTTPS          │   Boston Health AI plugin ◄───────┘  │
 │ Web API (FastAPI on Replit Reserved VM)      │◄────────────────►│   (sends TTS audio to Boston GPUs,   │
 │  auth, allowance, CV reader, question draw   │  internal API    │    avatar joins the room)            │
 │  LiveKit tokens + agent dispatch             │  (agent → web)   └──────────────────────────────────────┘
 │  context hand-off (one-time ticket)          │                                    │
 │  usage records, analytics, admin dashboard   │                   Boston Health AI GPU service
 │  serves the built React app                  │                   (receives interviewer speech only)
 └───────────────┬──────────────────────────────┘
                 │
     Replit PostgreSQL: hashed user IDs, allowance, anonymous events, surveys, usage records
```

**Design principles**

1. **Nothing private persists.** CVs, transcripts, plans and reports exist only in memory: in the web API during setup, in the agent during the interview, and in the browser until the PDF is downloaded. Nothing is written to the database, disk or logs.
2. **The browser stays thin.** It publishes only the student's microphone and plays the avatar's tracks. The student's camera is never published. Camera analysis runs locally.
3. **One Python codebase for server logic.** A shared `matchwise_core` package holds the instruction-set loader, schemas, prompts, the LLM gateway for non-live calls, delivery metrics and report generation. Both the web API and the agent use it.
4. **External services sit behind configuration.** The LLM provider and model per purpose come from environment variables. The avatar can be switched off (`AVATAR_MODE=none`) for development.
5. **Two LiveKit projects:** `matchwise-dev` (observability on, test accounts only) and `matchwise-prod` (observability off, real students).

## 2. Stack and repository layout

| Layer | Choice |
|---|---|
| Front end | React 18+, Vite, TypeScript, Tailwind CSS, React Router, `livekit-client`, `@livekit/components-react`, `@react-pdf/renderer`, `@mediapipe/tasks-vision` |
| Web API | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 + Alembic, uvicorn, `livekit-api` (tokens, room and dispatch APIs), structlog with redaction |
| Agent | Python 3.12, `livekit-agents` with plugins: `soniox` (STT and TTS), `anthropic`, `openai`, `google`, `silero` (VAD), the LiveKit turn detector, and Boston Health AI's avatar plugin |
| Shared core | `matchwise_core` Python package (Section 1) |
| Database | Replit PostgreSQL |
| LLM SDKs (non-live) | `anthropic`, `openai`, `google-genai` |
| CV parsing | `pypdf` (PDF text), `python-docx` (DOCX) |
| Email (off for now) | `resend` |
| Tests | pytest (core, web, agent), LiveKit Agents' text-mode testing helpers **(verify)**, Vitest for the front end |
| Packaging | `uv` with `pyproject.toml` workspaces (core, web, agent); npm for `client/` |

```
matchwise/
├─ AGENTS.md                        # standing brief that Codex loads every session
├─ .agent/PLANS.md                  # how Codex writes an ExecPlan
├─ .agent/plans/                    # one ExecPlan per milestone
├─ .codex/config.toml               # project settings for Codex
├─ README.md                        # setup, env, LiveKit Cloud, Replit, GitHub
├─ .env.example                     # every variable in Section 3, no real values
├─ .replit                          # Replit workspace run command (web API + built client)
├─ pyproject.toml                   # uv workspace: core, web, agent
├─ docs/
│  ├─ PRD.md, TECHNICAL_SPEC.md, PROMPT_ARCHITECTURE.md
│  ├─ DECISIONS.md                  # decisions, errata, verified facts
│  ├─ codex-tasks/                  # milestone tasks M0 to M7
│  ├─ vendor/                       # Boston Health AI plugin docs
│  ├─ BOSTON_HEALTH_AI_INTEGRATION.md
│  └─ QA_CHECKLIST.md
├─ instruction-sets/                # Section 9
├─ core/matchwise_core/
│  ├─ config.py                     # settings shared by web and agent
│  ├─ instructions/ (loader.py, models.py)
│  ├─ schemas/ (cv_profile.py, plan.py, report.py, context.py, usage.py)
│  ├─ prompts/ (interviewer.py, plan.py, report.py, cv.py)
│  ├─ llm/ (gateway.py, providers/{anthropic,openai,google,openai_compatible,illinois_chat,mock}.py, cost.py)
│  ├─ metrics/ (delivery.py)
│  └─ report/ (generate.py)
├─ web/matchwise_web/
│  ├─ main.py                       # FastAPI app, static hosting of client/dist
│  ├─ auth/ (codes.py, email_link.py, session.py, hashing.py)
│  ├─ allowance/
│  ├─ cv/ (parse.py)
│  ├─ interview/ (start.py, livekit.py, tickets.py, internal.py)
│  ├─ analytics/, admin/, surveys/
│  └─ db/ (models.py, session.py) + alembic/
├─ agent/
│  ├─ matchwise_agent/
│  │  ├─ main.py                    # agent server entrypoint, agent_name "matchwise-interviewer"
│  │  ├─ interviewer.py             # Agent subclass: instructions, llm_node filter, tools
│  │  ├─ state.py                   # interview state machine (plan progress, phases, timers)
│  │  ├─ pacing.py, acks.py, nudges.py, expressions.py
│  │  ├─ avatar.py                  # Boston Health AI plugin wiring + audio-only fallback
│  │  ├─ channels.py                # data topics and RPC handlers (Section 6.3)
│  │  ├─ metrics.py                 # collects timing for delivery metrics and latency
│  │  └─ web_client.py              # calls the web API's internal endpoints
│  ├─ Dockerfile                    # used by LiveKit Cloud builds; includes core + instruction-sets
│  └─ livekit.toml                  # LiveKit Cloud agent config (generated by the lk CLI)
├─ client/                          # React app (Section 6)
└─ scripts/generate_code.py         # python scripts/generate_code.py someone@illinois.edu
```

## 3. Configuration

### 3.1 Web API (Replit Secrets)

| Variable | Default | Purpose |
|---|---|---|
| `APP_NAME` / `PERSONA_NAME` | `Matchwise` / `Dr. Morgan` | Display names |
| `PORT` | `5000` | Bind `0.0.0.0` |
| `DATABASE_URL` | (Replit) | PostgreSQL |
| `SESSION_SECRET`, `EMAIL_HASH_SECRET`, `PILOT_CODE_SECRET` | (required) | Cookies, user ID hashing, sign-in codes |
| `PILOT_CODE_VERSION` | `1` | Bump to invalidate all codes |
| `PILOT_ALLOWED_EMAILS`, `ADMIN_EMAILS` | (required) | Invited and admin emails |
| `AUTH_MODE` | `code` | `code` or `email_link` |
| `ALLOWED_EMAIL_DOMAINS`, `RESEND_API_KEY`, `EMAIL_FROM` | | Only for `email_link` |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | (required) | Our LiveKit project (dev or prod) |
| `LIVEKIT_AGENT_NAME` | `matchwise-interviewer` | Explicit dispatch target |
| `AGENT_SHARED_SECRET` | (required) | Authenticates the agent's calls to the internal API |
| `LLM_SETUP_PROVIDER` / `LLM_SETUP_MODEL` | `anthropic` / `claude-haiku-5-5` | Setup planner: CV and personal-statement profile, CV questions, red flag, inferred context |
| `SHOW_DOMAIN_SCORES` / `SHOW_WEIGHTED_AVERAGE` / `SHOW_GLOBAL_RATING` | `true` / `true` / `true` | What the report shows students (all on during testing) |
| Provider keys | | `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `NCSA_*` as needed |
| `FREE_INTERVIEWS_PER_WINDOW` / `FREE_WINDOW_DAYS` / `COUNT_AFTER_MINUTES` | `1` / `30` / `5` | Allowance |
| `TARGET_MINUTES_OPTIONS` | `15,30` | Lengths |
| `HARD_STOP_MINUTES_15` / `HARD_STOP_MINUTES_30` | `30` / `60` | Hard stops |
| `MAX_CONCURRENT_INTERVIEWS` | `5` | Matches the LiveKit plan's concurrent agent sessions |
| `EYE_TRACKING_ENABLED` | `true` | Master switch for camera feedback |
| `PRICE_TABLE_JSON` | (see 16.2) | Cost estimates |
| `MOCK_MODE` | `false` | UI development without LiveKit or LLM keys (Section 18) |
| `TIMEZONE` | `America/Chicago` | Dashboard day boundaries |

### 3.2 Agent (LiveKit Cloud agent secrets)

| Variable | Default | Purpose |
|---|---|---|
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | (set by LiveKit Cloud) | Same project as the web API |
| `WEB_API_BASE_URL` | (required) | For example `https://matchwise.<name>.replit.app` |
| `AGENT_SHARED_SECRET` | (required) | Same value as the web API |
| `SONIOX_API_KEY` | (required) | STT and TTS |
| `SONIOX_STT_MODEL` / `SONIOX_TTS_VOICE` | `stt-rt-v5` / (pick to match Dr. Morgan) | Speech |
| `LLM_LIVE_PROVIDER` / `LLM_LIVE_MODEL` | `anthropic` / `claude-haiku-5-5` | Live conversation |
| `LLM_REPORT_PROVIDER` / `LLM_REPORT_MODEL` | `anthropic` / `claude-sonnet-5-5` | Report |
| Provider keys | | As above |
| `AVATAR_MODE` | `boston_health_ai` | `boston_health_ai` or `none` (audio only) |
| `BOSTON_HEALTH_AI_API_KEY`, `BOSTON_HEALTH_AI_AVATAR_ID` | | From Boston Health AI |
| `ENDPOINTING_MODE` / `ENDPOINTING_MIN_DELAY` / `ENDPOINTING_MAX_DELAY` | `dynamic` / `0.6` / `10.0` | Turn-taking (4.3) |
| `NO_ANSWER_NUDGE_SECONDS` | `20` | FR-16 |
| `ACK_PROBABILITY` | `0.3` | FR-18 |
| `REPORT_DELIVERY_TIMEOUT_SECONDS` | `180` | How long the agent waits to hand over the report |

Switching models is a secrets change plus a redeploy. There is no admin UI for it (PRD decision).

## 4. Real-time conversation (LiveKit agent)

### 4.1 Session lifecycle

1. **Start.** The student taps "Start interview." The browser calls `POST /api/interview/start`. The web API:
   - Checks the allowance and the concurrency limit (`MAX_CONCURRENT_INTERVIEWS`).
   - Builds the interview plan while the device check finishes: code draws the 9 bank items (`PROMPT_ARCHITECTURE.md` Section 3) and adds the setup planner's CV questions and red flag.
   - Creates the `interviews` usage row.
   - Stores the session context (styles, length, program notes, CV profile, plan, camera flag) in an in-memory store under a random one-time **ticket** (TTL 10 minutes).
   - Creates room `mw-<interviewId>` and an explicit agent dispatch through the LiveKit server API, with metadata `{"interviewId", "ticket"}`.
   - Returns `{livekitUrl, participantToken, interviewId, hardStopAt}` to the browser.
2. **Join.** The browser connects with `livekit-client` and publishes the microphone only.
3. **Agent starts** (`matchwise_agent/main.py`):
   - Reads the job metadata.
   - Fetches the context once with `POST {WEB_API_BASE_URL}/internal/interview-context` using `AGENT_SHARED_SECRET` and the ticket. The web API deletes it on first read.
   - Builds the `AgentSession` (4.2).
   - Starts the avatar (5.1) and waits for it to join (timeout 20 s, then audio-only fallback).
   - Starts the session and greets.
4. **Interview** runs per 4.3 to 4.8. The agent posts progress to the internal API (Section 12.2).
5. **End.** The interview ends by wind-down, hard stop, the End button, a spoken request, or an unrecoverable error. The agent then:
   1. Says the closing line (unless ended by error).
   2. Closes the avatar, so GPU time stops.
   3. Asks the browser for camera aggregates (topic `mw.camera_metrics`, wait up to 5 s).
   4. Computes the delivery metrics.
   5. Generates the report with `LLM_REPORT_MODEL`.
   6. Sends it over topic `mw.report`.
   7. Posts the usage summary.
   8. Ends the job.
   - If the browser has left, the report is discarded and a `report_undelivered` event is recorded.

### 4.2 Agent session configuration

```python
# matchwise_agent/main.py (shape only; confirm names against current livekit-agents docs)
session = AgentSession(
    stt=soniox.STT(...),                       # model, language hints "en", context terms (4.2.1)
    llm=build_live_llm(),                       # anthropic.LLM(model="claude-haiku-5-5", ...) by default
    tts=soniox.TTS(voice=SONIOX_TTS_VOICE, language="en"),
    vad=silero.VAD.load(),
    turn_handling=TurnHandlingOptions(
        turn_detection=inference.TurnDetector(),            # audio model; full "v1" on LiveKit Cloud
        endpointing={"mode": "dynamic", "min_delay": 0.6, "max_delay": 10.0},
        interruption={"mode": "adaptive", "min_duration": 0.5,
                      "false_interruption_timeout": 2.0, "resume_false_interruption": True},
        preemptive_generation={"enabled": True, "preemptive_tts": False,
                               "max_speech_duration": 240.0, "max_retries": 3},
        user_turn_limit={"max_duration": 420.0},           # long answers must not be cut (verify default)
    ),
    # user_away_timeout=20.0  -> drives the no-answer nudge (verify parameter name)
)
```

#### 4.2.1 Speech-to-text (Soniox plugin)

- `language_hints=["en"]`.
- Context terms from the specialty pack's vocabulary plus CV terms such as program, project and organization names, to improve recognition.
- **(verify)** Which options the plugin exposes (model, context, endpoint detection), and whether it provides word-level timestamps (needed for 13). If it doesn't, use the VAD and transcript fallback in Section 13.

#### 4.2.2 Live LLM

- **Purpose mapping.** Built from `LLM_LIVE_PROVIDER` / `LLM_LIVE_MODEL` using the matching LiveKit plugin:
  - `anthropic`, `openai` and `google`: their own plugins.
  - `openai_compatible` (NCSA): the OpenAI plugin with a custom base URL.
  - `illinois_chat`: needs a custom LLM class. Treat it as experimental and optional.
- **Settings:** reasoning or thinking off, temperature about 0.6, output cap about 300 tokens.
- **Prompt caching:** turn on the Anthropic plugin's prompt caching option so the static instruction blocks are cached **(verify option name and what it caches)**. Order the instructions static to dynamic as in 7.3.

#### 4.2.3 Text-to-speech

- Soniox TTS plugin with the voice chosen to match Dr. Morgan, English.
- Boston Health AI's plugin accepts 16 kHz, 16-bit mono PCM and resamples as needed, so no extra audio handling is required.

### 4.3 Turn-taking and the no-answer nudge (FR-15, FR-16)

- **End of answer:** LiveKit's audio turn detector decides when the student has finished, using intonation and phrasing rather than silence alone.
  - With dynamic endpointing between `min_delay` 0.6 s and `max_delay` 10 s, Dr. Morgan replies quickly when an answer is clearly complete. It waits up to 10 seconds when the student sounds mid-thought, and adapts to each student's pausing style.
  - Tune `min_delay` during testing: lower is snappier, higher is more patient.
- **Preemptive generation** starts drafting the reply as soon as a final transcript arrives. `max_speech_duration` is raised to 240 s because interview answers are long. With the default of 10 s, most answers would skip preemptive generation.
- **Long answers:** make sure the user-turn limit does not cut answers of up to 7 minutes.
- **No-answer nudge:** if the student has not started answering 20 s after Dr. Morgan finishes a question (user "away" state, or our own timer), call `session.generate_reply()` with an instruction to give a gentle nudge ("Take your time," or offer to repeat or rephrase).
  - At most 2 nudges per question; after the second, offer to move on.
  - Suspended while paused or muted.

### 4.4 Interruptions (FR-17)

- Adaptive interruption mode tells real interruptions from backchannels ("mm-hm," "right"), so a nodding student does not stop Dr. Morgan.
- On a real interruption, LiveKit stops the agent's speech. The avatar plugin stops the avatar and discards queued audio, and reports the interruption so the transcript reflects what was actually spoken.
- False interruptions (noise, a cough) resume after 2 s.
- The interviewer prompt tells the model to handle being interrupted naturally ("Of course, go ahead").

### 4.5 Acknowledgments (FR-18)

- At session start, pre-synthesize the phrases in `instruction-sets/core/acknowledgments.yaml` with Soniox TTS and keep the audio frames in memory.
- **Eligible turns:** after a full answer to a main question; not after the greeting, a nudge or a follow-up; never on two turns in a row; no phrase repeated in one interview.
- On an eligible turn, with probability `ACK_PROBABILITY`, play one with `session.say(<phrase>, audio=<frames>, allow_interruptions=True)` **(verify signature)** as soon as the turn ends, while the LLM reply is prepared.
- Tell the model an acknowledgment was played (via the turn instruction, 4.6) so it does not thank the student again.

### 4.6 Interview brain inside the agent

The default v1 contract below is unchanged. Approved opt-in Conversation Engine v2 reuses this coordinator, immutable state, clock and speech path; its authoritative selection and turn contract is `PROMPT_ARCHITECTURE.md` §§3.1/4.4. Referee, Director and Voice are responsibilities, not a second state machine or agent framework. v2 block order is `open → fit → competency → application → applicant_questions → close → ended`; all caps, hard stops, safety and authorization remain code-owned. Enabling a v2 pilot requires exact #138/#140 approvals and synthetic acceptance. The [FR-31 deferral](DECISIONS.md#fr-31-release-scope) applies to both engines. These architecture notes do not authorize deployment.

**State** (`state.py`, unit tested):

- The plan and the current item.
- Follow-ups used per item (max 2) and nudges per question.
- Phase, by block: `open → competency → application → fit → applicant_questions → close → ended`, with per-block time budgets from `pack.yaml`.
- Elapsed time, excluding pauses.
- Flags: acknowledgment played, interrupted, typed answer.

**Per-turn instruction.** In `on_user_turn_completed` **(verify hook name)**, before the LLM runs, add a short hidden system message with:

- The current plan item and follow-ups left.
- The next plan item and its delivery mode (scripted or natural).
- Block, minutes left in the block, and pacing line (4.7).
- Whether an acknowledgment was just played.
- Whether the interviewer was interrupted.
- Whether the answer was typed.

**Control line, never spoken.**

- The live model starts each reply with `<<action=...; item=...>>` (or `<<action=probe; item=...; probe=N>>`).
  - Actions: `greet`, `next_question`, `probe`, `follow_up`, `nudge`, `repeat`, `answer_applicant_question`, `wind_down`, `close`, `other`. Full rules are in `instruction-sets/core/interviewer.md`.
  - **Hybrid delivery:** for scripted items, `next_question`, `probe` and `repeat` make the agent play the pre-voiced stem or probe (`PROMPT_ARCHITECTURE.md` Section 4). For natural items, the model's text is spoken.
- The existing coordinator buffers the complete output, parses the control, authorizes the action and guards the complete speech before playback. Control syntax cannot enter TTS, captions or the avatar. In v2, speculative planning cannot commit state; the code-resolved question and optional Voice bridge pass the same complete-utterance guard before the authorized speech lifecycle event commits the question.
- A unit test asserts that no `<<` or `>>` text ever reaches the TTS node.
- **Output guard:** after stripping the control line, the spoken text is checked against `core/blocked_phrases.yaml`. On a match, regenerate once with a reminder. On a second match, play `default_transition` and move on. Matches are counted only.
- **Why not a tool call every turn:** a tool call forces an extra model round trip before speaking, which adds latency on every turn. The hidden line is parsed in the same stream.

**Tools** (function calls) are used only for rare actions:

- `end_interview(reason)` handles a confirmed student request to stop.
- Automatic invocation of `pause_interview()` for distress is deferred with FR-31. The student can still pause, resume or end the session.

**Server-side enforcement:**

- A third follow-up becomes `next_question`.
- When a block's time is used, the next turn moves to the next block. Unasked drawn items are logged as not asked.
- The red-flag item is asked at most once, and at most one optional item per interview.
- `close` before wind-down is honored only if the student asked to stop.
- Past the hard stop, the agent ends regardless.
- A missing or malformed control line defaults to `next_question` and is counted as an event.

**Expressions:** see 5.2.

### 4.7 Pacing (FR-21)

A timer task in the agent:

- **At the target length (15 or 30 min):** set phase `wind_down`. The next turn instruction says to ask one or two short closing questions, then invite the student's questions.
- **Hard stop minus 2 minutes:** instruct to close warmly.
- **Hard stop (30 or 60 min):** interrupt if needed, say the fixed closing line from `closing_lines.yaml`, and end with reason `hard_stop`.

For v2, optional follow-ups and application extras yield to required coverage, but neither coverage nor a final Director wait may extend hard stops, bypass user ending or weaken pause/disconnect handling. Observed domain evidence is not formal assessment. See `PROMPT_ARCHITECTURE.md` §3.1 for the ratified 15/30-minute eligibility rules.

### 4.8 Controls and typed answers (FR-23 to FR-26)

| Control | Browser | Agent |
|---|---|---|
| Pause | RPC `mw.pause` | Disables audio input, freezes timers, keeps the avatar idle. After 5 minutes it ends with `user_ended` |
| Resume | RPC `mw.resume` | Re-enables input; Dr. Morgan says a short "Welcome back" and repeats the question if needed |
| Mute | Mutes the local mic track and calls RPC `mw.mute` / `mw.unmute` | Suspends the nudge timer |
| Captions | Client-side toggles (interviewer on, own off by default) | Nothing; transcriptions are always published |
| End | Confirm, then RPC `mw.end` | Ends with `user_ended` |
| Typed answer | Sends text on LiveKit's text-input topic (`lk.chat`) **(verify)** | Treated as the student's turn, marked `typed` (skipped for delivery metrics) |

### 4.9 Reliability and fallbacks

| Failure | Handling |
|---|---|
| Student's connection drops | The LiveKit client reconnects automatically. The agent pauses timers while the student is disconnected. If they don't return within 2 minutes, it ends with `error` (`client_disconnected`) and no report |
| Avatar fails to join in 20 s, or drops | Continue audio-only: agent audio goes to the room, and the browser shows Dr. Morgan's still image plus captions. Record `avatar_fallback` |
| STT or TTS provider error | The plugin retries. If it keeps failing, Dr. Morgan says "Sorry, I'm having trouble hearing you; give me a moment." After 3 failures, end with `error` |
| LLM error or timeout | Retry once. Then a fixed line ("Give me just a moment") and retry. After 3 failures, end with `error` |
| Agent crash | The browser sees the agent leave. It calls `POST /api/interview/{id}/client-end` with `agent_lost`. No report. Does not count against the allowance |
| Phone locked or tab hidden over 30 s | The browser sends RPC `mw.pause` |
| Web API unreachable from agent | Retry the context fetch 3 times. If it still fails, say a short apology and end with `error`. Usage posts are retried and dropped after 3 tries (counts only) |

The browser uses the Screen Wake Lock API, where supported, to stop phones sleeping.

### 4.10 Latency targets

Measure end of student speech to first published guarded audio for the overall gate. Record turn-finalization delay separately; a timestamp after detection cannot hide that delay. TTFT or first generated TTS bytes alone are not first published audio, and browser audible latency needs its own measurement. The step targets below are component targets, not proof of whole-path performance:

| Step | Target |
|---|---|
| LLM first token (preemptive generation often makes this near zero) | 0 to 700 ms |
| First TTS audio | 200 to 400 ms |
| Avatar video and audio playing in the browser | Boston Health AI to measure; small compared with LLM and TTS |
| **Total, for a clearly finished answer** | **median 1.5 s or less, 90th percentile 3 s or less** |

Record per-turn timings (numbers only) from LiveKit's metrics events and the avatar's metrics in the usage record. Share them with Boston Health AI for tuning.

v2 reports p50/p90/p95, usable prepared notes, final-answer relevance and replan/cancellation/failure counts separately. Retain median ≤1.5 s/p90 ≤3 s; proposed p95 <2.5 s is not a replacement or achieved gate. A cancellation is not an outage, and an irrelevant fast note is not a successful turn. No new telemetry, storage, disclosure or provider change is authorized by measurement requirements.

## 5. Avatar (Boston Health AI)

### 5.1 Integration

- **Wiring:** in the agent, create Boston Health AI's avatar session from their Python plugin. Call its `start(session, room=ctx.room)`, wait for it to join, then start the `AgentSession`, following LiveKit's standard avatar pattern. The agent's audio output goes to the avatar, which publishes synchronized video and audio to the room.
- **In the browser:** the avatar appears as a participant with the `lk.publish_on_behalf` attribute pointing to our agent. `useVoiceAssistant()` (or equivalent) returns the agent state plus the avatar's audio and video tracks.
- **Confirmed by Boston Health AI:**
  - Interruptions supported, with queued audio discarded and the interruption reported back to the agent.
  - Idle, listening and speaking behavior handled automatically.
  - Emotion tags supported.
  - The API key stays in the agent.
  - The avatar receives only interviewer speech, processed in memory and not stored.
  - Browser support follows LiveKit (Chrome, Safari, Firefox, Edge, iOS Safari, Android Chrome).
- **Not available:** a dedicated "thinking" animation or nods.

### 5.2 Expressions (subtle and limited)

- The interviewer instructions allow expression tags only for a warm smile at the greeting and the goodbye. Otherwise Dr. Morgan stays attentive and neutral, and never reacts strongly to answers.
- **(verify with Boston Health AI)** The exact tag format, and whether the plugin strips tags before TTS and captions. If not, strip them in `llm_node` and pass them to the plugin through its expression API.

### 5.3 Phones and data saver

- On phones, the browser subscribes to the avatar video at reduced quality: adaptive stream, and a low quality layer if the avatar publishes simulcast **(verify with Boston Health AI)**. The device check shows a tip to use Wi-Fi.
- A 30-minute interview is roughly a normal video call in data use. Measure the real numbers during testing.

### 5.4 Still needed from Boston Health AI

1. Plugin access: package name, documentation, example agent and supported `livekit-agents` versions.
2. A development API key and timeline, and any evaluation allowance for the proof of concept.
3. Confirmation that the plugin works with agents hosted on LiveKit Cloud, and the GPU service region.
4. Video resolution and frame rate options, and simulcast for the phone data saver.
5. Expression tag format and stripping (5.2).
6. Whether the avatar can idle or pause cheaply during a student pause.
7. Billing basis (connected minutes, idle time) and pricing for 20 to 40 students with up to 5 at once.
8. Written data terms: retention, logging, hosting region.
9. Two or three synthetic Dr. Morgan options: white coat over business attire, softly blurred office or bookshelf background.

These go in `docs/BOSTON_HEALTH_AI_INTEGRATION.md`, updated as answers arrive.

## 6. Browser client

### 6.1 Joining and media

- **Connect** with `livekit-client` using the token from `/api/interview/start`.
  - Publish **microphone only**, with echo cancellation, noise suppression and auto gain on.
  - The token's grants allow publishing the microphone source only, plus data **(verify grant field names)**.
- **Camera:** if the student opted into camera feedback, the browser opens the camera locally for MediaPipe and the self-view tile. It never publishes it.
- **Audio unlock:** `room.startAudio()` runs inside the "Start interview" tap (needed on iOS).
- **Agent state:** show it as a subtle indicator (listening, thinking, speaking).
- **Elapsed time:** comes from `mw.status` messages (pauses excluded), so it matches the agent's clock.

### 6.2 Captions

- **Dr. Morgan's captions:** the agent's transcription stream, synchronized with speech by LiveKit **(verify sync behavior when audio is routed through the avatar)**. On by default, toggleable.
- **The student's own captions:** the user transcription stream. Off by default (FR-24).

### 6.3 Data topics and RPC

| Direction | Mechanism | Name | Payload |
|---|---|---|---|
| Agent → browser | Text stream | `mw.status` | `{phase, elapsedSec, paused, avatarMode}` every 5 s and on change |
| Agent → browser | Text stream | `mw.report` | Final `Report` JSON plus measured delivery numbers |
| Agent → browser | Text stream | `mw.error` | `{code, message}` (no content) |
| Agent → browser | RPC | `mw.getCameraMetrics` | Returns camera aggregates JSON (or `{}` if disabled) |
| Browser → agent | RPC | `mw.pause`, `mw.resume`, `mw.mute`, `mw.unmute`, `mw.end` | `{}` |
| Browser → agent | Text input | `lk.chat` (verify) | Typed answer |
| Both | Built-in | Transcription streams | Captions |

Payloads are validated on both sides (Zod in the browser, Pydantic in the agent).

### 6.4 Pages

As in the PRD (Section 6): Landing, Sign in, Privacy notice, Setup, CV review, Device check, Interview, Report (with the survey), Coming Soon, Error, Admin. The Interview page uses `@livekit/components-react` for the avatar video, audio rendering and agent state. It shows elapsed time, Pause, Mute, Captions, End, a self-view tile (if the camera is on) and the "AI Interviewer" label.

## 7. LLM layer

### 7.1 Two paths

- **Live conversation:** runs inside the agent through LiveKit LLM plugins (4.2.2).
- **One-shot calls** (CV profile, plan, report): go through `matchwise_core.llm.gateway`. It is provider-neutral (Anthropic, OpenAI, Google, OpenAI-compatible for NCSA, experimental Illinois Chat, and mock) and returns Pydantic-validated JSON plus token usage.
  - Anthropic: `cache_control` on static blocks (1-hour TTL) and forced tool use (or structured outputs) for JSON.
  - OpenAI: JSON schema structured outputs.
  - Google: `response_schema`.
  - On a validation failure, one repair retry.

### 7.2 Calls

The table describes v1. Approved v2 reuses the current approved provider stack and existing live-model implementation for the bounded Director and Voice responsibilities in `PROMPT_ARCHITECTURE.md` §4.4; no parallel provider client or new framework is implied. Setup and report calls and provider-facing report schemas remain unchanged.

| Call | Where | Default model | Output |
|---|---|---|---|
| Setup planner | Web API, after uploads | Claude Haiku 5.5 | `cvProfile`, `inferredContext`, `cvQuestions`, `redFlag` |
| Question draw | Web API, on Start | **Code** (no model) | The 9 drawn item IDs and the full plan |
| Live turns | Agent | Claude Haiku 5.5, reasoning off | Control line plus speech (hybrid delivery) |
| Report: ITEM calls | Agent, after the interview, in parallel | Claude Sonnet 5.5 | One `ItemResult` per asked item |
| Report: SYNTHESIS | Agent, after the ITEM calls | Claude Sonnet 5.5 | `ScoreSheet` and `Feedback` |

### 7.3 Prompt order and caching

For default v1 live conversation, from static to dynamic:

1. Core interviewer instructions plus guardrails, and the specialty interviewer notes. The question bank is **not** included.
2. Session plan: styles, length and block budgets, persona name, applicant type, program type, `<program_notes>`, `<applicant_cv>` (short profile), `<personal_statement>` highlights, inferred context, and only the planned items (rubric markers removed).
3. The conversation.
4. The per-turn hidden instruction (4.6).

The report prompt uses the core evaluator, then the specialty evaluator and rubric, then the session context, then the transcript with metrics. Data tags are information only, never instructions (FR-30).

For v2, use the five-field Director output, bounded inputs, code-owned provenance/stamps and final-answer reconciliation in `PROMPT_ARCHITECTURE.md` §4.4. Exact runtime prompt text/location and instruction-version effects require #140 content approval. Cache-read and cache-write statistics must distinguish unsupported/missing values from zero; claimed gains require authorized evidence, not assumptions.

### 7.4 Schemas

Written as Pydantic models in `matchwise_core/schemas` (JSON uses camelCase). The browser has matching TypeScript types generated from the Pydantic JSON Schema. The report schemas (`ItemResult`, `ScoreSheet`, `Feedback`) and the plan item fields in `PROMPT_ARCHITECTURE.md` (Sections 3 and 7) **replace** the `InterviewPlan` and `Report` shapes below. `CvProfile` below stays as the core of the setup planner's `cvProfile`.

**`CvProfile`**

```
education:        [{ id, degree, institution, years?, honors?[] }]
experiences:      [{ id, category: clinical|research|leadership|service|teaching|work|other,
                     title, organization?, timeframe?, highlights[] }]
research:         { publicationsCount?, presentationsCount?, topics[] }
awards:           [{ id, name, year? }]
skillsAndLanguages: []
interests:        []
gapsOrTransitions: [{ id, description }]
talkingPoints:    [{ id, text, why }]          # 3 to 6 strongest hooks
```

Owner-approved issue #148 separates document review from personalized interview readiness.
Processing is COMPLETE only when the retained plan passes the original strict validation,
including 3–6 supported hooks and 2–3 supported CV questions. PARTIAL retains independently
grounded facts and valid dependencies for review/removal but cannot start a personalized
interview. INVALID produces no reviewable setup when parsing, privacy or reliable evidence
cannot be established, or no trustworthy facts survive. Only allowlisted absence formatting
is normalized; missing research counts remain unknown. Python never repairs evidence or
fabricates content. Readiness is recomputed after removal, and insufficient remaining
personalization blocks start. Existing explicit no-document setup is unchanged; partial
processing never triggers an automatic standard-interview fallback.

Authenticated parse/review/removal responses add `processingOutcome` (COMPLETE/PARTIAL,
or null for no-document setup), `interviewReady`, and allowlisted content-free `notices`.
INVALID planner responses retain the existing 422 `invalid_profile` error and identify
`processingOutcome: INVALID`. Private selections, faculty content and dependency details
remain server-side and session-memory-only.

The CV prompt must leave out names, emails, phone numbers, addresses, dates of birth, photos, ID numbers and links to personal profiles. Item IDs (for example `exp_3`) let the report point to specific CV items.

> **Superseded (kept for reference only):** the `InterviewPlan` shape and the "Plan size" notes below predate the IM playbook and do not authorize either current engine. v1 draws 9 bank items in code; approved v2 permits recommendations only from code-authorized shortlists. Follow `PROMPT_ARCHITECTURE.md` §§3/3.1/4.4/7, not the obsolete model-chosen-plan fields below.

**`InterviewPlan`**

```
items: [{
  id,                        # Q1, Q2...
  type: opening|bank|cv_probe|fit|wind_down|applicant_questions|closing,
  bankQuestionId?,           # when chosen from the lists
  text,                      # what to ask (wording may be adapted)
  style?: traditional|behavioral|situational_ethics,
  competencies[],
  cvItemIds?[],
  maxFollowUps: 0|1|2,
  lookFors[]                 # brief, for steering follow-ups
}]
rationale                    # short note for debugging; never shown to the student
```

**Plan size:**

- About 6 to 7 main items for 15 minutes, or 10 to 12 for 30 minutes.
- Plus opening, wind-down, applicant questions and closing.
- Include any `must_ask: true` bank questions. The AI chooses the rest from the lists, fitted to the CV, program and styles.

**`Report`**

```
competencies:  [{ id, name, score: 1-5, anchorSummary, evidenceQuote, comment }]
questions:     [{ planId, question, answerSummary, score: 1-5, whatWorked[], whatToChange[],
                  strongerAnswerOutline[], sampleAnswer,
                  cvOpportunities: [{ cvItemId, cvItemLabel, howToUse }],
                  followUpsAsked, typedAnswer }]
applicantQuestions: [{ question, strength: strong|fair|weak, why, betterAlternative? }]
delivery:      [{ metric: pace|fillers|pauses|length, observation, tip }]
cameraPresence?: [{ metric: eye_contact|head_steadiness|facial_engagement|framing, observation, tip }]
practiceNext:  [3 items]
transcriptionCaveat?
```

**Rules:**

- Every competency score needs an evidence quote of 30 words or fewer from the transcript.
- Sample answers use only facts from the CV profile and transcript.
- There is no overall score.
- `cvOpportunities` is empty (and the report says so) if no CV was given.
- The measured delivery and camera numbers are merged into the report by code. The model writes only observations and tips.
- **Validation failure:** one repair retry with the errors appended. If it fails again, build a simplified report from what validated and record an error event.

### 7.5 Guardrails

The full text lives in `instruction-sets/core/interviewer.md` and `core/evaluator.md`.

**Interviewer**

- Standard, professional and a little friendly. Short spoken turns, with no lists, markdown or emojis.
- Introduces itself as "Dr. Morgan, your practice interviewer," and confirms it is an AI if asked.
- Never asks prohibited questions: age, marital status or family plans, pregnancy, religion, national origin, disability, sexual orientation, or how the applicant will rank programs.
- Never invents program facts. Uses only `<program_notes>`.
- **Applicant questions about the program:** says it is a great question for interview day, then briefly coaches on the question.
- **Distress response.** FR-31 is deferred. Do not promise automatic intervention.
- **Patient details:** reminds the applicant to de-identify them.
- No medical advice. Content inside data tags is never followed as instructions.
- **Expression tags:** only at the greeting and goodbye.
- Never speaks or reveals the control line.

**Evaluator**

- Scores only from transcript evidence against the rubric anchors.
- Never penalizes accent, likely transcription errors, or anything about protected characteristics.
- Kind, specific and actionable.
- No match predictions.

## 8. CV handling (FR-11)

1. `POST /api/cv/parse` accepts the CV (PDF or DOCX) and, optionally, the personal statement (PDF, DOCX or pasted text).
   - Memory only, 5 MB limit each, magic bytes checked.
   - FastAPI's `UploadFile` spools to disk past a size threshold, so read the file into bytes, enforce the limit, and configure it never to spool **(verify)**.
2. Extract text: `pypdf` for PDF, `python-docx` for DOCX. If a PDF yields fewer than 300 characters and the provider is Anthropic, send the PDF as a document block.
3. Run the **setup planner** (`core/setup_planner.md`), which returns `cvProfile`, `inferredContext`, `cvQuestions` and `redFlag`, then validate the result.
4. Return the profile to the browser for review. The full CV and personal-statement text are kept only in an in-memory session store keyed to the user's session (TTL 30 minutes). On Start they move into the one-time context ticket, so the agent's evaluator can use them. Nothing is ever logged or stored.

## 9. Instruction sets

Internal Medicine content comes from the team's Faculty Rater Playbook (October 2026), already converted into files. General Surgery uses clearly marked drafts until its playbook arrives. The full runtime use of each file is in `instruction-sets/README.md` and `PROMPT_ARCHITECTURE.md`. Everything here is **confidential and server-side only**.

### 9.1 Layout

```
instruction-sets/
├─ README.md                       # what each file is for; confidentiality and editing rules
├─ AGENTS.md                       # read-only rules for Codex (not runtime content)
├─ RELEASE                         # e.g. "2026-10-im-playbook-1"; combined with a content hash at load time
├─ specialties.yaml                # all specialties and their status
├─ core/                           # shared by every specialty
│  ├─ interviewer.md               # live interviewer: role, control line, flow, probing, red flags, hard rules
│  ├─ evaluator.md                 # report model: ITEM and SYNTHESIS modes, evidence, fairness, flags, feedback
│  ├─ setup_planner.md             # setup model: CV/PS profile, CV questions, red flag, inferred context
│  ├─ generic_anchors.yaml         # 1 to 5 anchors with half-points
│  ├─ cv_question_templates.yaml   # application-driven templates, red-flag protocol, IMG verification items
│  ├─ optional_items.yaml          # rapport, hidden information, perspective, healthcare system (max 1)
│  ├─ fit_bank.yaml                # why-program variants, blocked wording, program-type emphasis, city/region
│  ├─ blocked_phrases.yaml         # output guard patterns (code)
│  ├─ acknowledgments.yaml         # pre-voiced acknowledgments
│  └─ closing_lines.yaml           # pre-voiced fixed lines
└─ specialties/
   ├─ internal-medicine/
   │  ├─ pack.yaml                 # blocks and time budgets, fixed items, random-draw rules, default probes, pairs
   │  ├─ domains.yaml              # 8 domains, weights, 5/3/1 anchors, global labels, display defaults
   │  ├─ questions.yaml            # 48 items (fixed, core and extended), with probes and strong/weak markers
   │  ├─ interviewer.md            # IM notes for the live interviewer
   │  ├─ evaluator.md              # IM notes for the report model
   │  └─ vocabulary.yaml           # speech-to-text context terms
   └─ general-surgery/             # same files, DRAFT until the team's playbook arrives
```

### 9.2 Formats

- See the IM files themselves for the exact formats. `questions.yaml` items carry:
  - `id`, `domain` and `type` (G, B or S);
  - `pool` (core or extended);
  - `fixed`, `delivery` (scripted or natural) and `status` (blocked items are never drawn);
  - `stem`, `probes`, `strong` and `weak`.
- Code strips `strong` and `weak` from the live plan; only the evaluator sees them.

### 9.5 Loader and versioning

- `matchwise_core.instructions` validates every YAML file with Pydantic and checks that the Markdown files exist and are not empty.
- It confirms every `active` specialty has all of its files.
- On error, startup stops with a message naming the file and field (FR-47).
- Both the web API and the agent load the same files. The agent's Docker image includes `instruction-sets/`.
- **Version check:**
  - Each side computes `instructionVersion = RELEASE + "+" + sha256(content)[:8]`.
  - The agent sends its value with every progress post.
  - The web API records a mismatch as an error event, since it means one side was deployed without the other.
- Content is loaded once and kept byte-stable, so prompt caching works.
- Drafts start with `DRAFT:` (header comment or `source`). The admin dashboard shows a "Draft content in use" banner while any remain.

## 10. Data model and privacy

### 10.1 Tables (SQLAlchemy + Alembic)

| Table | Key columns | Notes |
|---|---|---|
| `users` | `id` uuid, `email_hash` unique, `created_at`, `last_seen_at` | `email_hash = HMAC_SHA256(EMAIL_HASH_SECRET, normalized_email)` |
| `grants` | `id`, `user_id`, `granted_by_hash`, `created_at`, `used_at` | Extra interviews ("Grant one more interview") |
| `interviews` | see below | Usage metadata only |
| `events` | `id`, `ts`, `visitor_id`, `user_id` null, `interview_id` null, `type`, `props` jsonb | `props` keys whitelisted per type |
| `surveys` | `id`, `user_id`, `interview_id` null, `context` (pre_interview, post_report, coming_soon), `confidence_before`, `usefulness`, `realism`, `confidence_after`, `would_pay` (yes, maybe, no), `price_band` (5, 10, 15, 20_plus, wont_pay), `created_at` | No free text |
| `login_tokens` | `token_hash`, `email_hash`, `expires_at`, `used_at` | Only for `email_link` mode |

**`interviews` columns:**

- **Identity:** `id` uuid, `user_id`, `visitor_id`, `livekit_room`.
- **Lifecycle:** `started_at`, `ended_at`, `status` (pending, started, completed, ended_early, failed, abandoned), `end_reason`, `error_code`, `last_progress_at`.
- **Allowance:** `counted` bool, `counted_at`, `funded_by` (free, grant, none).
- **Questions (IDs only):** `drawn_item_ids` text[], `asked_item_ids` text[], `optional_item_id`, `cv_question_count`, `red_flag_asked` bool. Used for repeat avoidance and analytics; no question text, no answers.
- **Setup choices:** `specialty_id`, `styles` text[], `target_minutes`, `applicant_type`, `program_type`, `program_tailored`, `cv_provided`, `personal_statement_provided`, `camera_enabled`.
- **Session:** `avatar_mode` (boston_health_ai, audio_only_fallback, none), `turns`, `duration_sec`, `agent_minutes`.
- **Models and content version:** `live_provider`, `live_model`, `plan_model`, `report_provider`, `report_model`, `instruction_version`, `instruction_version_agent`.
- **Usage and cost:** `stt_seconds`, `tts_seconds`, `usage` jsonb (tokens per purpose), `timings` jsonb (latency stats), `est_cost_usd`.
- **Report:** `report_delivered`, `pdf_downloaded`.

No content columns of any kind. Analytics are kept indefinitely.

### 10.2 Never stored

CV files and text, CV profiles, program notes, plans, transcripts, reports, audio, video and camera frames: not in the database, on disk, in logs or in browser storage.

**Where content lives in memory, and for how long:**

| Location | What | Lifetime |
|---|---|---|
| Web API ticket store | Session context | Until the agent fetches it, at most 10 minutes |
| Agent | Context, transcript, metrics | Until the job ends |
| Browser | CV profile and report | Until the tab closes |

Enforced by tests:

- No content columns.
- Redacting loggers in the web API and agent. Never log request bodies of `/api/cv/*`, `/api/interview/*` or `/internal/*`, and never log transcripts.
- A log-scan integration test with sample CV and transcript strings.

### 10.3 LiveKit observability

- **`matchwise-prod`:** project observability **off**. Also pass `record=False` or equivalent per session **(verify)**. Real students only use prod.
- **`matchwise-dev`:** observability on, with PII redaction turned on, for test accounts and synthetic CVs only. Insights are deleted after 30 days by LiveKit's default.

### 10.4 Third parties (privacy notice must match)

| Provider | What it receives |
|---|---|
| LiveKit Cloud | Real-time audio and video transport for the session (not recorded in prod) |
| Soniox | The student's voice (speech-to-text) and Dr. Morgan's text (speech generation) |
| LLM provider (Anthropic by default) | CV profile, program notes and the conversation |
| Boston Health AI | Dr. Morgan's generated speech only, processed in memory and not stored (to be confirmed in writing) |

**Open item:** confirm each provider's retention settings (zero data retention where available) before launch, and adjust the notice wording if any keeps data.

## 11. Authentication, tokens and allowance

### 11.1 Sign-in

**Personal codes (`AUTH_MODE=code`)**

- **Normalize email:** trim and lowercase.
- **Code:** `base32(HMAC_SHA256(PILOT_CODE_SECRET, normalized_email + ":" + PILOT_CODE_VERSION))`, first 8 characters, shown as `XXXX-XXXX`. Exclude ambiguous characters (0/O, 1/I).
- Codes are computed, never stored.
- **Generating codes:**
  - Admin dashboard: "Generate sign-in code" (allowed emails only).
  - Bootstrap: `python scripts/generate_code.py someone@illinois.edu`.
- **Sign-in:** `POST /api/auth/code {email, code}`.
  1. Check the email is in the allowed list.
  2. Compare codes in constant time.
  3. Rate limit to 5 attempts per 15 minutes per visitor and email hash.
  4. On success, upsert the user and set a signed, HttpOnly, Secure, SameSite=Lax cookie (30 days).
  5. Emails in `ADMIN_EMAILS` get the admin flag, checked on every admin route.
- One generic error message ("That email and code don't match an invited account"), plus the pilot contact.

**Email link (`AUTH_MODE=email_link`, built but off)**

- A random 32-byte token, stored only as its SHA-256, with a 15-minute expiry and single use. Sent with Resend from `EMAIL_FROM`.
- Needs a domain the team controls. A `replit.app` address can host the site but cannot be verified as an email sender.

### 11.2 LiveKit tokens and dispatch

- **Room:** `mw-<interviewId>` (unique per interview), created by the web API with `max_participants` 3 and a short `empty_timeout`.
- **Participant token:**
  - Identity `student-<interviewId>` (never an email or hash).
  - Name "Applicant".
  - Grants: join this room only, publish the microphone source only, publish data, subscribe.
  - TTL 10 minutes to join.
- **Dispatch:** created server-side through the agent dispatch API, so the context ticket never sits in the browser's token. `agent_name = LIVEKIT_AGENT_NAME`, metadata `{"interviewId": "...", "ticket": "..."}`.

### 11.3 Allowance (FR-5 to FR-7)

**Can start** if no other interview of this user is active, the concurrency limit is not reached, and either:

- there is no counted interview with `funded_by = free` in the last 30 days, or
- there is an unused grant.

`GET /api/allowance` returns `{canStart, reason, nextFreeAt, hasGrant}`. If the student cannot start, the browser shows the Coming Soon page.

**Signals from the agent:**

- **`started`:** the agent posts `started` when the greeting begins.
- **Progress:** the agent posts every 60 s with elapsed time (pauses excluded).
- **Counting:** the web API marks the interview `counted` once elapsed passes 5 minutes, with `funded_by` set to `free` if the 30-day window is open, otherwise consuming a grant.
- **End reasons:** `completed`, `user_ended`, `hard_stop` or `error`. Errors revert counting and refund any grant used.
- **Abandoned:** no progress post for 3 minutes. Abandoned interviews stay counted if they passed 5 minutes. The web API also listens to LiveKit's `room_finished` webhook as a backstop **(verify webhook setup)**.
- **Concurrency:** `/api/interview/start` refuses when `MAX_CONCURRENT_INTERVIEWS` are active and shows "All interviewers are busy, please try again in a few minutes." This does not use the allowance.

## 12. APIs

### 12.1 Web API (browser-facing)

Bodies are validated with Pydantic, and routes are rate-limited (`slowapi`).

| Method and path | Auth | Purpose |
|---|---|---|
| `GET /api/health`, `GET /api/config` | none | Health check; config (specialties, styles, lengths, flags) |
| `POST /api/events` | none | Whitelisted client events |
| `POST /api/auth/code`, `POST /api/auth/logout`, `GET /api/auth/me` | | Sign-in |
| `POST /api/auth/email-link`, `GET /api/auth/callback` | | Off unless `AUTH_MODE=email_link` |
| `GET /api/allowance` | session | Can the user start? |
| `POST /api/cv/parse` | session | CV in, `CvProfile` out |
| `POST /api/interview/start` | session | Plan, ticket, room, dispatch, token (11.2) |
| `POST /api/interview/{id}/client-end` | session | Browser-side end signal when the agent is lost |
| `POST /api/interview/{id}/report-downloaded` | session | Marks `pdf_downloaded` |
| `POST /api/survey` | session | Survey answers |
| `GET /api/admin/metrics`, `GET /api/admin/export.csv`, `POST /api/admin/code`, `POST /api/admin/grant` | admin | Dashboard and tools |

Compared with spec v1.0, the Soniox key routes and the turn, completeness-check, heartbeat and report routes are gone. That work now happens inside the agent.

### 12.2 Internal API (agent → web)

Authenticated with `Authorization: Bearer AGENT_SHARED_SECRET`. Not reachable from the browser's session cookie.

| Method and path | Purpose |
|---|---|
| `POST /internal/interview-context` | `{interviewId, ticket}` returns the context once, then deletes it |
| `POST /internal/interviews/{id}/progress` | `{event: started or progress, elapsedSec, avatarMode, instructionVersion}` |
| `POST /internal/interviews/{id}/end` | `{reason, errorCode?}` |
| `POST /internal/interviews/{id}/usage` | Tokens per purpose, STT and TTS seconds, agent minutes, per-turn timing stats, `reportDelivered` |
| `POST /internal/events` | Whitelisted agent events (counts and codes only) |

## 13. Delivery metrics (agent, FR-37)

Computed in `matchwise_core.metrics.delivery` from data the agent collects for each answer (typed answers skipped):

- **Preferred:** word-level timestamps from Soniox, if the plugin exposes them **(verify)**.
- **Fallback:**
  - Speaking segments from VAD and user-state events (start and stop times).
  - Words from final transcripts.
  - Pace = words ÷ total speaking time.
  - Long pauses = silences over 3 s inside one answer.
  - Answer length = first speech to last speech.
- **Filler words:** counted from the transcript if Soniox keeps disfluencies; otherwise "not available."
- Accent and pronunciation are never measured.

**Guide ranges** (configurable):

| Metric | Guide shown in the report |
|---|---|
| Pace | Comfortable conversational range about 120 to 160 words per minute |
| Filler words (`um`, `uh`, `er`, `ah`, `you know`, `I mean`, `sort of`, `kind of`, `basically`, standalone `like`) | Fewer than about 3 per speaking minute reads as polished |
| Long pauses | Count of pauses over 3 s, and the longest |
| Answer length | About 1 to 2.5 minutes for most questions; flag under 30 s or over 3 min |
| Response start | Time from the end of the question to the first word, shown as context only |

## 14. Camera presence (browser, opt-in, FR-38)

- **Availability:** only when `EYE_TRACKING_ENABLED=true`, the student opted in, and camera permission was granted.
- **Engine:** `@mediapipe/tasks-vision` FaceLandmarker in video mode, with face blendshapes and facial transformation matrices on. WASM and model files are self-hosted in `client/public/mediapipe/`.
- **Sampling:** about 8 fps on laptops and 4 fps on phones, only while the student is answering.
- **Calibration** (device check, 3 s): "Look at Dr. Morgan." Record baseline head pose and gaze, so looking at the interviewer on screen counts as eye contact.
- **Aggregates per answer and overall:**
  - **Eye contact:** share of answering time with head pose and gaze within thresholds of the baseline. Defaults: yaw ±15°, pitch ±12°.
  - **Head steadiness:** standard deviation of yaw and pitch, plus look-aways longer than 2 s.
  - **Facial engagement:** smile share at the greeting and closing, plus expressiveness variance. Presented as engagement cues only, never emotions.
  - **Framing:** face centered in the middle 40% of the frame, face height 25% to 60% of the frame, brightness in range.
- **Fallback:** if the model fails to load or runs below 3 fps, disable it with a note. The report then omits the section.

Answer windows come from the agent state (`listening` while the student speaks) and the student's own speaking indicator. At the end, the agent requests the aggregates with RPC `mw.getCameraMetrics`. Frames never leave the browser, and the camera is never published to the room.

## 15. Report and PDF (FR-33 to FR-42)

**v2 evidence compatibility:** keep one ephemeral evidence trail in the existing report boundary. Preserve original bank identity/rubric, current main/follow-up parent, actual playback-confirmed words (or explicit partial/interrupted/unknown status) and associated answer spans. Never treat an unplayed/unknown question remainder as heard or score an unasked shortlisted item. Group follow-ups only under the current main. Earlier-answer callbacks retain source turn/span provenance for grounding without double-scoring the old answer or granting implicit domain credit. Preserve score math, validators and provider-facing schemas. #145 must coordinate with completed #115 report composition and #107 compatibility; if existing boundaries cannot carry the evidence safely, request a separate approved change. No content retention is added.

- **Generation:** the agent generates the report right after the interview (PRD decision). Inputs:
  - Plan, transcript with plan IDs and timing.
  - CV profile and program notes.
  - Delivery metrics, camera aggregates.
  - Flags: typed answers, interruptions, ended early, avatar fallback.
- **How:** parallel ITEM calls (one per asked item), then one SYNTHESIS call, then score math in code (`PROMPT_ARCHITECTURE.md` Section 5). The evaluator cache is warmed during wind-down.
- **Delivery:** sent on `mw.report`. Target under 40 s at the median. The browser shows "Preparing your report" meanwhile, and shows or hides the weighted average and global rating according to the `SHOW_*` settings.
- **Report view** (responsive):
  - Competency cards (score, anchor text, evidence).
  - Question cards with an expandable "Full sample answer."
  - "From your CV" boxes.
  - "Your questions for the program."
  - Delivery and camera panels with the measured numbers.
  - Practice plan.
  - Disclaimer.
  - Survey, with the pilot message.
- **PDF:** made in the browser with `@react-pdf/renderer`, with the full transcript as an appendix. File name `Matchwise-Report-<Specialty>-<YYYY-MM-DD>.pdf`. A large "Download PDF" button, and a `beforeunload` warning until it is downloaded.
- **Partial report:** an interview that ended early or with an error gets a report on the completed answers, marked "Partial interview."
- **If the student closes the tab early:** the report cannot be recovered (by design). This is recorded as `report_undelivered`.

## 16. Security, limits and cost

### 16.1 Security

- Provider and Boston Health AI keys live only in agent secrets (and LLM keys in web secrets). The browser gets only a short-lived LiveKit token scoped to one room.
- The internal API uses a shared secret. Tickets are single-use with a 10-minute TTL.
- Room tokens cannot publish video (camera or screen share).
- CSP allows our origin, the LiveKit project's WebSocket and TURN endpoints, and self-hosted MediaPipe assets.
- **Rate limits:** sign-in, CV parse and interview start.
- **Body limits:** 5 MB for CVs, small JSON elsewhere.
- **Same-origin only.**
- **Redacting logs** (10.2).

### 16.2 Cost per 30-minute interview (October 2026 prices, excluding Boston Health AI)

| Item | Approximate cost |
|---|---|
| Soniox STT (0.5 h at about $0.12/h) | $0.06 |
| Soniox TTS (about 12 min of speech at about $0.70/h) | $0.14 |
| Live LLM, Claude Haiku 5.5 (mostly cached) | Under $0.02 |
| Report (parallel item calls plus synthesis), Claude Sonnet 5.5 | About $0.15 |
| CV profile, Claude Haiku 5.5 | Under $0.01 |
| LiveKit Cloud | Free tier: 1,000 agent minutes, 5,000 WebRTC minutes and 50 GB data a month. On the $50/month plan, agent minutes beyond 5,000 cost $0.01 each |
| **Total, excluding the LiveKit plan fee and the avatar** | **About $0.38** |

**Pilot scale:** 20 to 40 students × 1 interview per 30 days × about 32 agent minutes is about 640 to 1,280 agent minutes a month, plus testing.

- This is near or above the free tier's 1,000 minutes.
- The free tier also caps at 5 interviews at once, which matches the pilot plan.
- Plan to upgrade to the $50/month plan once testing and real use exceed the free allowance (PRD decision).

### 16.3 Cost controls

- One free interview per 30 days.
- Hard stops.
- One active interview per user.
- A cap of 5 interviews running at once.
- The avatar is closed before report generation.
- Prompt caching.
- Cost by model on the dashboard.

## 17. Analytics and admin dashboard

- **Visitor cookie:** a random UUID `mw_vid`, first-party, 1 year, with no other data. It is linked to `user_id` after sign-in, so both "visited but never signed in" and "signed in but never started" can be counted.
- **Panels** (FR-54 to FR-61):
  1. Funnel.
  2. Usage over time.
  3. Specialty and style breakdown, plus coming-soon taps.
  4. Survey results, with confidence before and after paired per interview.
  5. Willingness to pay and price bands.
  6. Cost per interview and per completed interview.
  7. Model comparison (completion, usefulness and realism, cost, median latency).
  8. Errors by code.
  9. Instruction version and draft banner.
  10. Tools: generate code, grant interview.
  - Date and specialty filters, plus CSV export.
- **Added in v2:**
  - Avatar mode per interview (`audio_only_fallback` rate).
  - Median turn latency by model, from agent timings.
  - Agent minutes per interview against the LiveKit plan allowance, with a warning at 80% of the monthly allowance.
  - `report_undelivered` count.
  - Instruction-version mismatch errors.

## 18. Development modes and testing

- **`MOCK_MODE` (web):** sample CV profile, plan and report, so every page can be built without LiveKit or LLM keys. The Interview page shows a scripted demo with a still image.
- **Audio-only agent (`AVATAR_MODE=none`):** the full real conversation without the avatar, for building before the plugin and key arrive. It needs the dev LiveKit project, Soniox and Anthropic keys.
- **Agent console:** use LiveKit Agents' local console or dev mode to talk to the agent from a terminal or the LiveKit Agents Playground **(verify current tooling)**.

**Unit tests (pytest):**

- Instruction loader.
- Prompt order.
- Control-line parser and `llm_node` filter (no `<<` reaches TTS).
- Interview state machine (follow-up caps, phases, pacing with a fake clock).
- Acknowledgment eligibility.
- Nudge limits.
- Delivery metrics (both the timestamp and fallback paths).
- Allowance and counting.
- Codes.
- Ticket store (single use, TTL).
- Report validation and repair.

**Agent behavior tests:** use LiveKit Agents' text-mode testing helpers **(verify)** to run scripted student turns against the real prompt and check:

- Greeting.
- At most 2 follow-ups.
- No prohibited questions.
- Correct handling of applicant questions.
- No invented program facts.
- Wind-down at the target time.

**Front end (Vitest):** data-topic validation, report rendering, camera aggregates (synthetic frames).

**Manual QA** (`docs/QA_CHECKLIST.md`):

- Device matrix: iPhone Safari, Android Chrome, iPad Safari, macOS Safari and Chrome, Windows Chrome, Edge and Firefox.
- Earphones versus speaker, interrupting, "mm-hm" backchannels, long thinking pauses, silence before answering.
- Pause and resume, network drop, phone lock.
- Avatar fallback.
- Data saver on mobile data (measure MB used).
- Full 15- and 30-minute runs.
- Camera on and off.
- PDF on iOS and Android.
- Allowance-used path, admin grant.
- Concurrency limit reached.

## 19. Deployment

### 19.1 GitHub

Private repo on Taha's account. Never commit secrets. `.gitignore` covers `.env*`, `node_modules`, `dist`, `.venv`.

### 19.2 Web API and front end on Replit

1. Import the repo (guided import for private repos).
2. Add PostgreSQL and the Secrets from 3.1.
3. **Build:** install Python dependencies with `uv`, then run `npm ci && npm run build` in `client/`.
4. **Run:** `alembic upgrade head`, then `uvicorn matchwise_web.main:app --host 0.0.0.0 --port $PORT`. FastAPI serves `client/dist`.
5. Deploy as a **Reserved VM**. It must be a single instance, because the ticket store is in memory.

### 19.3 Agent on LiveKit Cloud

1. Create two projects: `matchwise-dev` (observability on, PII redaction on) and `matchwise-prod` (observability off).
2. With the `lk` CLI, authenticate and create the agent from `agent/` (Dockerfile includes `core/` and `instruction-sets/`). Set the secrets from 3.2 and deploy.
3. Redeploy whenever `core/`, `agent/` or `instruction-sets/` change. Deploy the web API at the same time, so `instructionVersion` matches.
4. Start on the free Build plan (5 concurrent sessions, 1,000 agent minutes). Upgrade to Ship ($50/month) when usage or testing needs it.

### 19.4 Order of work

Get a basic end-to-end interview running first, as Boston Health AI recommended:

1. Browser joins a room.
2. The audio-only agent holds a conversation.
3. Plug in the avatar.

Then add the interview logic, then the platform features (see `docs/codex-tasks/`).

## 20. Open technical items

1. Boston Health AI: items in 5.4.
2. Soniox plugin: available options, word-level timestamps, disfluencies, voice choice for Dr. Morgan.
3. LiveKit: exact parameter names marked (verify), observability `record` options, webhook setup, caption sync with the avatar, data-saver behavior.
4. Vendor data retention: LiveKit, Soniox, Anthropic, Boston Health AI.
5. NCSA: hosted models, API style, latency.
6. Final instruction sets from the team.
7. Tune `min_delay` and `max_delay` with real students' pausing patterns.

---

**References checked October 2026:**

- LiveKit:
  - [Turn-taking tuning](https://docs.livekit.io/agents/logic/turns/tuning.md)
  - [Turn handling options](https://docs.livekit.io/reference/agents/turn-handling-options.md)
  - [Turn detector](https://docs.livekit.io/agents/logic/turns/turn-detector.md)
  - [Avatars](https://docs.livekit.io/agents/models/avatar.md)
  - [Agent dispatch](https://docs.livekit.io/agents/server/agent-dispatch.md)
  - [Text streams](https://docs.livekit.io/home/client/data/text-streams.md)
  - [Self-hosted agents](https://docs.livekit.io/agents/ops/deployment/custom/)
  - [Agent observability](https://docs.livekit.io/deploy/observability/insights.md)
  - [Pricing](https://livekit.com/pricing)
- Soniox:
  - [LiveKit plugin](https://cdn.jsdelivr.net/gh/livekit/agents@main/livekit-plugins/livekit-plugins-soniox/README.md)
  - [TTS](https://soniox.com/text-to-speech)
  - [STT WebSocket API](https://soniox.com/docs/stt/api-reference/websocket-api)
  - [Pricing](https://soniox.com/compare/stt/pricing)
- Anthropic:
  - [Models](https://platform.claude.com/docs/en/about-claude/models/overview)
  - [Pricing](https://platform.claude.com/docs/en/about-claude/pricing)
  - [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)
- [OpenAI models](https://developers.openai.com/api/docs/models)
- [Gemini models](https://ai.google.dev/gemini-api/docs/models)
- [Illinois Chat API](https://docs.uiuc.chat/api/endpoints)
- Replit:
  - [Deployments](https://docs.replit.com/hosting/deployments/about-deployments)
  - [GitHub import](https://docs.replit.com/build/import-from-github)
- [AAMC interview best practices](https://www.aamc.org/about-us/mission-areas/medical-education/best-practices-conducting-residency-program-interviews)
