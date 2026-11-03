# Boston Health AI integration

**Contact:** Dr. Hassan Khan Niazi
**Status (2026-11-03):** architecture agreed; plugin access and a test key requested; the app is built audio-only (`AVATAR_MODE=none`) until they arrive.

Codex: use only what is confirmed here or in `docs/vendor/`. Keep all avatar wiring behind one function in `agent/matchwise_agent/avatar.py`. Update this file whenever something is confirmed or tested.

## Confirmed by Boston Health AI (Spec 5.1)

| Item | What they confirmed |
|---|---|
| Rendering | On their GPUs; the avatar joins our LiveKit room through their Python plugin |
| Wiring pattern | Create their avatar session, call its start with our session and room, wait for it to join, then start the `AgentSession` (LiveKit's standard avatar pattern) |
| Audio input | Accepts 16 kHz, 16-bit mono PCM and resamples as needed |
| Interruptions | Supported; queued audio discarded; the interruption is reported back to the agent |
| Idle, listening, speaking | Handled automatically |
| Emotion tags | Supported (format to be confirmed) |
| API key | Stays in the agent |
| Data | Receives only interviewer speech, processed in memory and not stored (written terms pending) |
| Browsers | Follows LiveKit support (Chrome, Safari, Firefox, Edge, iOS Safari, Android Chrome) |
| Not available | A dedicated "thinking" animation or nods |

## Open items (Spec 5.4)

| # | Item | Status | Notes |
|---|---|---|---|
| 1 | Plugin package, docs, example agent, supported `livekit-agents` versions | Requested | Put docs in `docs/vendor/` |
| 2 | Development API key, timeline, evaluation allowance | Requested | |
| 3 | Works with agents hosted on LiveKit Cloud; GPU service region | Open | |
| 4 | Video resolution and frame rate options; simulcast for the phone data saver | Open | |
| 5 | Expression tag format; whether tags are stripped before TTS and captions | Open | Until known, strip in `llm_node` |
| 6 | Cheap idle or pause during a student pause | Open | |
| 7 | Billing basis and pricing for 20 to 40 students, up to 5 at once | Open | They asked for our numbers first |
| 8 | Written data terms: retention, logging, hosting region | Open | Needed for the privacy notice |
| 9 | Two or three synthetic Dr. Morgan options (white coat over business attire, softly blurred office background) | Open | |

## Test log

Record each integration test here: date, plugin version, what was tested, measured latency, issues.
