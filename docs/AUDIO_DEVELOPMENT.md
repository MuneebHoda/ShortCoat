# Audio-only development runtime

Issue #28 adds SDK wiring and synthetic verification, following merged #4, #23
and #26. It does not implement the faculty interview brain or the browser media
adapter. No real credentials, inference requests, cloud deployment or live audio
test were used to verify this implementation.

## Installed and locked baseline

Python 3.12; exact runtime versions in `uv.lock`:

| Component | Version |
| --- | --- |
| LiveKit Agents | 1.8.10 |
| LiveKit RTC | 1.1.21 |
| LiveKit server API | 1.2.2 |
| Soniox, Anthropic and Silero LiveKit plugins | 1.8.10 each |
| Anthropic SDK | 1.17.0 |
| httpx2 / aiohttp | 2.16.0 / 3.14.5 |
| ONNX Runtime / OpenTelemetry API | 1.31.1 / 1.45.2 |

The exact installed signatures and released source were checked. See the
[vendor baseline](vendor/AUDIO_ONLY_READINESS.md), [dispatch reference](https://docs.livekit.io/agents/server/agent-dispatch/)
and [Haiku migration requirements](https://platform.claude.com/docs/en/models/haiku-5-5/migration-guide).
Metadata compatibility and fake requests do not prove authenticated vendor
interoperability or account entitlement.

## Runtime boundaries

- `agent/matchwise_agent/main.py` registers the configured agent name and matching
  development deployment through `AgentServer`. The worker listens on loopback;
  it has no console, recording or deployment command.
- `runtime.py` validates opaque dispatch metadata and room identity, disables all
  SDK recording/export options immediately, connects with audio-only subscription
  and waits for the assigned `student-<UUID>` participant. The session binds that
  identity, disables video input, enables audio output and the SDK caption stream,
  and disables typed room input for this development path.
- Soniox streams English STT with explicit `stt-rt-v6` (documented v5 is also
  accepted by settings), a 500 ms STT endpoint delay, and explicit `tts-rt-v2`
  speech with the configured documented voice. Audio is mono PCM16 at 24 kHz.
  The STT endpoint delay and Agents' dynamic 0.6–10 second turn policy are
  separate controls; no latency tuning success is claimed.
- The model receives only the exact M1 development prompt: “You are Dr. Morgan,
  a friendly practice interviewer. Ask one question at a time.” No instruction
  pack, rubric, CV or structured interview plan enters this runtime.
- Silero VAD, explicit cloud turn detector `v1` with local fallback disabled,
  adaptive interruptions, false-interruption recovery, preemptive generation up
  to 240 seconds and a 420-second user-turn limit use the verified SDK options.
  Product nudges, pauses, probe caps and hard stops belong to later issues.
- The runtime checks `SpeechHandle.exception()` after awaiting the greeting;
  awaiting alone does not surface a generation failure. It stays alive until
  close/error, then closes the session and all owned STT/LLM/TTS clients, including
  partial startup and cancellation paths. Cleanup failures produce fixed codes.
  The SDK owns VAD/detector stream teardown; those model objects have no `aclose`.

### Pinned SDK compatibility bridges

The SDK reads deployment, adaptive-inference credentials and the registration
override directly from environment variables. A narrow, restored environment
bridge supplies only validated settings and the verified LiveKit inference URL,
ignores unrelated hosted-worker/inference overrides, and prevents preloading the
unused local mini detector. The worker explicitly disables ambient HTTP proxy
routing, including the proxy inherited by the shared Soniox client. This is local
worker registration, not cloud deployment provisioning.

Agents 1.8.10 does not expose adaptive-detector failure through the session error
event. A deliberately pinned bridge checks
`session._activity._interruption_detector` and its enabled state, subscribes to
the actual detector's public error event, and ends the session on failure. Missing,
wrong or already degraded detector state fails startup. Recheck this private
attribute bridge when upgrading Agents; do not silently continue with VAD instead.

### Claude request and privacy controls

`live_llm.py` uses Haiku 5.5, a 300-token cap, disabled thinking/low effort, no
sampling parameters, and user-ending conversation copies. It repairs only the
provider request's trailing assistant prefill, leaving the original context
unchanged. The simple prompt uses the plugin's ephemeral cache; this is not the
future one-hour/static and five-minute/session faculty prompt contract.

The adapter owns its SDK HTTP client, uses explicit deadlines with SDK/framework
retries disabled, disables SDK telemetry, and sanitizes HTTP, streaming and close
failures. Default clients ignore ambient proxy routing and do not follow
redirects. Prewarming performs no ancillary model-list call. The adapter rejects
a nonempty `ANTHROPIC_CUSTOM_HEADERS` environment extension before constructing a
client, preventing unapproved authentication/header overrides. Tests through the
actual SDK assert the candidate `anthropic-version: 2023-06-01` header. Authenticated
compatibility of that header/model/account combination remains a live-test gate;
the SDK cannot be independently upgraded to 2.x under this plugin constraint.

All recording options are false before provider initialization and again at
session start. This covers the SDK's early crash-log upload fallback. SDK trace
export and ONNX telemetry are disabled. Raw SDK log records are discarded within
the application-owned worker/job process; fixed application errors still
propagate. The process setup guard remains active through SDK job teardown.
No transcript, audio, prompt, token, provider body or report is logged or written.

## Local development dispatch

Default `DEV_AUDIO_ENABLED=false` leaves `POST /api/dev/audio/start` unavailable.
Enabling it requires `APP_ENV=development` and `MOCK_MODE=false`; production or
mock combinations fail configuration. The explicit development web path needs
only LiveKit settings, and the agent needs LiveKit/Soniox/Anthropic settings.
Unused production authentication/context credentials are not required in this
path. Ordinary production settings and their required secrets are unchanged.

The endpoint requires a loopback peer and Host, same-origin Origin when present,
no forwarded headers, and an empty JSON object with JSON content type. Responses
use `Cache-Control: no-store`. There is no CORS relaxation or authenticated
student-workflow impersonation.

The adapter creates `mw-<UUID>` with a short empty timeout and three-participant
cap. It explicitly dispatches to `LIVEKIT_AGENT_NAME` and the same non-production
`LIVEKIT_AGENT_DEPLOYMENT` as the local worker; default is `shortcoat-dev`.
Dispatch metadata contains only the UUID, and automatic job restarts and API
failover are disabled. Failed starts attempt dispatch/room/client cleanup and
return fixed safe codes; cancellation propagates after cleanup.

The M1 response is exactly `{livekitUrl, participantToken}`. The JWT joins only
that room as `student-<UUID>`/`Applicant`, expires for joining after ten minutes,
and permits microphone publication, data and subscription. It has no camera,
screen, administration, agent-service or content metadata privileges. As required
by LiveKit's signing protocol, `iss` contains the public signing-key identifier;
the signing secret and all speech/LLM credentials remain server-side. Token
expiry limits joining, not session duration. Never copy a usable token into logs
or review artifacts. Production start/context tickets remain issue #31.

## Offline verification

Run from the repository root; these tests inject synthetic settings and clients,
not a developer's environment credentials:

```sh
uv sync --all-packages --group dev --locked
uv run --all-packages --locked pytest core/tests/test_development_audio.py agent/tests/test_audio_runtime.py agent/tests/test_live_llm.py agent/tests/test_audio_observability.py web/tests/test_web_development_audio.py -q
uv run --all-packages --locked pytest --cov --cov-report=term-missing --cov-report=xml
```

Tests execute real SDK JWT signing/verification/expiry, real Anthropic
serialization/SSE parsing through fake HTTP transports, an actual `AgentSession`
with a synthetic LLM turn, actual detector error events and actual `JobContext`
startup-failure cleanup with an exporter spy. Other room/provider/session events
are fakes. They do not prove working speech recognition, voice quality, cloud
model access or network audio playback.

`latency.py` projects only supported numeric message metrics into memory. The
completed worker emits a numeric-only JSON report: speech-end/first published
audio timestamps, LLM TTFT, TTS TTFB, output latency, end-to-first-audio latency,
and median/nearest-rank p90. SDK durations and timestamps are not mixed with an
unrelated local clock. First audio means availability at the published room
track, not proof a browser heard it.

The synthetic calculation fixture gives median **2.75 s** and p90 **4.5 s** from
ten artificial samples. These are calculation assertions, not performance
measurements. The 1.5 s / 3 s live targets have not been measured or achieved by
this verification.

## Separately authorized live synthetic check

Before using this path with real services, the owner must separately authorize
the exact synthetic run and any inference spend, and securely supply the dev
LiveKit URL/key/secret, Soniox key and documented voice, and Anthropic key.
Do not paste values into the PR or logs. Confirm account model/voice access,
regions, turn-model availability, retention/observability/Egress settings and
quotas/spend caps first. Soniox's published TTS concurrency does not establish
five-interview capacity. Verify the pinned Claude API/header combination and
measure actual speech/interruption behavior, median and p90 during that run.

Only after that separate authorization, export the required settings (the app
does not load `.env` files), then run the local worker:

```sh
APP_ENV=development DEV_AUDIO_ENABLED=true MOCK_MODE=false AVATAR_MODE=none \
  uv run --all-packages --locked python -m matchwise_agent.main
```

The matching local API must use the same explicit development settings and
credentials, bind loopback and ignore proxy headers/access-log URLs:

```sh
APP_ENV=development DEV_AUDIO_ENABLED=true MOCK_MODE=false \
  uv run --all-packages --locked uvicorn matchwise_web.main:app \
  --host 127.0.0.1 --port 8000 --no-proxy-headers --no-access-log
```

These commands were not used for live verification here. No cloud deployment,
LiveKit CLI installation, Boston plugin or Boston key is required by this code.
The existing UI stays a preview: #8 must add microphone-only publication/local
camera isolation, and #43 must add audio unlock, captions, state and control UI.
Their browser integration and real-device verification remain outstanding.
