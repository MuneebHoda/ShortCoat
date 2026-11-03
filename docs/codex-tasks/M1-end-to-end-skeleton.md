# M1. End-to-end skeleton (the first real conversation)

## Goal

Taha opens a dev page on a laptop or a phone and holds a natural spoken conversation with an audio-only Dr. Morgan through LiveKit, with captions, working interruptions and measured latency. This is the priority Boston Health AI recommended: get a basic interview running end to end before anything else.

## Read first

- `AGENTS.md`, `docs/DECISIONS.md`
- Spec 1, 4.1 to 4.4, 4.10, 5, 6.1, 6.2, 11.2, 18 (agent console), 19.3
- `docs/BOSTON_HEALTH_AI_INTEGRATION.md` and anything in `docs/vendor/`

## Needs from Taha

- In `.env`: `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` for the dev project, `SONIOX_API_KEY`, `ANTHROPIC_API_KEY`.
- The LiveKit CLI installed and signed in (`lk cloud auth`) to the dev project. The free plan allows one deployed agent, so the Agent Builder test agent must be deleted first.
- Approval before the first deploy to LiveKit Cloud.

## Verify before coding (record answers in docs/DECISIONS.md)

Use live web search and the installed packages' typings:

- Current `livekit-agents` version, `AgentSession` constructor, and the turn-handling options in Spec 4.2: turn detector class, endpointing mode and delays, adaptive interruption options, preemptive generation options, user-turn limit, user-away timeout.
- Soniox plugin for LiveKit: STT and TTS class names and options, model name, voices, context terms, word-level timestamps, whether disfluencies are kept.
- Anthropic plugin for LiveKit: model ID for Claude Haiku 5.5, how to turn reasoning off, temperature and max tokens, prompt caching option.
- Agent dispatch API and participant token grants (microphone-only publish, data publish, subscribe).
- `livekit-client` and `@livekit/components-react`: agent state, transcription streams, `room.startAudio()`.
- How to deploy an agent to LiveKit Cloud with the `lk` CLI, and the `livekit.toml` it generates.

## Scope

1. **Web API (temporary, dev only):** an endpoint guarded by a dev flag that creates room `mw-<uuid>`, creates an explicit dispatch to `LIVEKIT_AGENT_NAME` (`matchwise-interviewer`), and returns `{livekitUrl, participantToken}` with a token that can publish the microphone only, plus data (Spec 11.2). Removed in M3.
2. **Client dev page:** joins the room, publishes the mic with echo cancellation, noise suppression and auto gain, plays the agent's audio (and the avatar's video once available), shows agent state (listening, thinking, speaking) and live captions for Dr. Morgan (on) and the student (off by default). `room.startAudio()` runs inside the start button tap (iOS).
3. **Agent** (`agent/matchwise_agent/main.py`), with `agent_name` `matchwise-interviewer` and explicit dispatch:
   - `AgentSession` with Soniox STT (`language_hints=["en"]`), Claude Haiku 5.5 through the Anthropic plugin with reasoning off, Soniox TTS, Silero VAD.
   - Turn detector with endpointing mode `dynamic`, `min_delay` 0.6, `max_delay` 10.0, from settings.
   - Adaptive interruptions (`min_duration` 0.5, false-interruption timeout 2.0, resume on false interruption).
   - Preemptive generation on, with `max_speech_duration` raised to 240 s; user-turn limit high enough for 7-minute answers.
   - Placeholder prompt: "You are Dr. Morgan, a friendly practice interviewer. Ask one question at a time."
   - Per-turn latency collected from LiveKit metrics events: end of speech to first agent audio, LLM first token, TTS first audio. Numbers only.
4. **Avatar:** `AVATAR_MODE=none` first. All avatar code sits behind one function in `agent/matchwise_agent/avatar.py`. When Taha provides the Boston Health AI plugin docs (in `docs/vendor/`) and key, wire it per Spec 5.1: start the avatar, wait for it to join, then start the session, with audio-only fallback after 20 s. Do not guess its API.
5. **Deploy** the agent to the dev LiveKit Cloud project with the `lk` CLI (after Taha approves). The web API can run locally.
6. **Docs:** update `README.md` (how to run the dev page and the agent locally and on LiveKit Cloud), `AGENTS.md` Commands, `docs/DECISIONS.md`, `docs/BOSTON_HEALTH_AI_INTEGRATION.md`.

## Out of scope

Instruction sets, the interview plan, sign-in, the database, the report.

## Acceptance (automated)

- Unit tests for token grants (mic-only publish, no camera or screen share), room naming and dispatch metadata, using mocked LiveKit API clients.
- A smoke test (or LiveKit Agents' text-mode test helpers, if available) proving the agent session starts and replies to a typed turn with the mock LLM.
- The full check command passes.

## How Taha checks it

1. Open the dev page on a laptop, tap Start, and talk with Dr. Morgan for a few minutes.
2. Repeat on a phone (earphones and Wi-Fi).
3. Interrupt Dr. Morgan mid-sentence: it stops and listens. Say "mm-hm" while it talks: it keeps going.
4. Pause for several seconds mid-answer: it waits. Finish an answer clearly: it replies quickly.
5. Captions show for Dr. Morgan; student captions can be turned on.
6. Codex reports the median and 90th-percentile latency from end of speech to first agent audio (targets: 1.5 s and 3 s).
7. Once the plugin is wired: Dr. Morgan's video appears and lip-syncs; with the avatar disabled, audio-only fallback works.

## Summary to return

As in `AGENTS.md` Section 6, plus measured latency numbers and the dev page URL.
