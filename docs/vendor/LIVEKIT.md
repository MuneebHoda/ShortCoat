# LiveKit integration reference

Verified **2026-11-03** for issue #3. `DOC` means official documentation or
released package source was inspected; `ACCOUNT` needs later project readback;
`OPEN` needs a decision or test. No package was installed, account connected,
credential used, session run or deployment created. These are implementation
contracts and a proposed baseline, not a claim of a working integration.

## Dependency baseline

| Package | Proposed exact version | Published compatibility evidence | Checked / status |
| --- | --- | --- | --- |
| Python Agents | `livekit-agents==1.8.10` | [PyPI release metadata](https://pypi.org/pypi/livekit-agents/1.8.10/json): Python `>=3.10,<3.15`; supports repository Python 3.12; requires `livekit==1.1.21`, `livekit-api>=1.2.0,<2` and `livekit-protocol>=1.1.29,<2`. | 2026-11-03 / DOC |
| Python RTC | `livekit==1.1.21` | [Release metadata](https://pypi.org/pypi/livekit/1.1.21/json); use the Agents-pinned RTC version, not independently latest `1.2.0`. | 2026-11-03 / DOC |
| Server API | `livekit-api==1.2.2` | [Release metadata](https://pypi.org/pypi/livekit-api/1.2.2/json): Python `>=3.9`; fits Agents' declared range. | 2026-11-03 / DOC |
| Plugins | `livekit-plugins-silero==1.8.10`; Soniox/Anthropic `1.8.10` | [Silero metadata](https://pypi.org/pypi/livekit-plugins-silero/1.8.10/json); each declares Agents `>=1.8.10`. Provider-specific dependencies are in [Soniox](SONIOX.md) and [Anthropic](ANTHROPIC.md). | 2026-11-03 / DOC |
| Browser SDK | `livekit-client==2.23.0` | [Published npm manifest](https://registry.npmjs.org/livekit-client/2.23.0). Browser runtime needs WebRTC and a secure origin for microphone access; no Node engine restriction is declared. | 2026-11-03 / DOC |
| React components, if used | `@livekit/components-react==2.9.24` | [npm manifest](https://registry.npmjs.org/@livekit%2fcomponents-react/2.9.24): Node `>=18`, React/React DOM `>=18`, client `^2.20.1`; compatible by metadata with repository Node 24.15.0/React 19.3.1 and client 2.23.0. | 2026-11-03 / DOC |
| CLI, for later authorized development | `livekit-cli v2.19.3` | [Official stable release](https://github.com/livekit/livekit-cli/releases/tag/v2.19.3), published 2026-11-03. Not installed or executed here. | 2026-11-03 / DOC |

This selects stable 1.x Agents rather than the published 2.0 beta. Lock the complete
dependency graph in the later implementation issue and run import/build tests;
metadata compatibility alone is not a resolved installation or browser test.
The cloud audio turn detector is built into Agents; the separate
`livekit-plugins-turn-detector` text-model plugin is not required for that route.

## Interface evidence matrix

Versions below are the releases above; documentation pages may move ahead of them.
The exact released source was checked in the [Agents wheel][agents-wheel],
[server API wheel][api-wheel], [RTC release][rtc-release] and [browser source
archive][client-archive].

| Requirement | Verified interface / behavior | Supported version and source | Checked / status | Implementation consequence |
| --- | --- | --- | --- | --- |
| Room creation, Spec §11.2 | `api.LiveKitAPI().room.create_room(api.CreateRoomRequest(name=..., empty_timeout=..., max_participants=...))`. | API 1.2.2 [RoomService](https://docs.livekit.io/reference/python/livekit/api/room_service.html), [released source][api-wheel] | 2026-11-03 / DOC | #28 can create a unique bounded room server-side; do not include content in metadata or enable Egress. |
| Explicit agent dispatch | `lkapi.agent_dispatch.create_dispatch(api.CreateAgentDispatchRequest(agent_name=..., room=..., metadata=...))`; `AgentServer` registers `@server.rtc_session(agent_name=...)`. | API 1.2.2 / Agents 1.8.10 [dispatch guide](https://docs.livekit.io/agents/server/agent-dispatch/) | 2026-11-03 / DOC | #28 uses matching dispatch names. Only opaque interview/ticket identifiers belong in dispatch metadata. |
| Room-finished webhook backstop, Spec §11.3 | `api.WebhookReceiver(api.TokenVerifier(api_key, api_secret)).receive(body: str, auth_token: str) -> WebhookEvent` verifies the signed JWT and SHA-256 of the raw body. `event == "room_finished"` means the room closed; delivery is retried but not guaranteed. | API 1.2.2 [released source][api-wheel], [webhook events](https://docs.livekit.io/intro/basics/rooms-participants-tracks/webhooks-events/) | 2026-11-03 / DOC + ACCOUNT | Later #10/#31 handlers must preserve the raw POST body, validate before parsing/trusting events, and handle duplicate/delayed/missing delivery. Webhook URL/signing-key configuration and a live delivery test remain unverified; no webhook was configured here. |
| Student token / mic-only grants | `api.AccessToken(...).with_identity(...).with_name(...).with_ttl(timedelta(minutes=10)).with_grants(api.VideoGrants(room_join=True, room=..., can_publish=True, can_publish_sources=["microphone"], can_publish_data=True, can_subscribe=True)).to_jwt()`. Sources are strings. | API 1.2.2 [API types](https://docs.livekit.io/reference/python/livekit/api/), [released source][api-wheel] | 2026-11-03 / DOC | #28 must omit service/admin/record grants and test camera/screen denial. Short token lifetime is a join limit, not the interview timer. |
| Browser microphone and audio unlock | `await room.connect(url, token)`; `await room.localParticipant.setMicrophoneEnabled(true)`; `await room.startAudio()` within the student's gesture. | Client 2.23.0 [Room](https://docs.livekit.io/reference/client-sdk-js/classes/Room.html), [LocalParticipant](https://docs.livekit.io/reference/client-sdk-js/classes/LocalParticipant.html), [source][client-archive] | 2026-11-03 / DOC | #8/#28 use microphone only. Never call camera/screen publication for the local feedback camera; permission, autoplay and real-device tests remain later. |
| Session and media routing | `AgentSession(stt=..., llm=..., tts=..., vad=..., turn_handling=..., user_away_timeout=20)`; `await session.start(agent=..., room=ctx.room, room_options=room_io.RoomOptions(participant_identity=..., video_input=False), record=False)`. | Agents 1.8.10 [session guide](https://docs.livekit.io/agents/logic/sessions/), [source][agents-wheel] | 2026-11-03 / DOC | #28 can wire direct plugin objects and audio output. Bind to the intended student; default first-participant linking is insufficient as an application authorization rule. |
| End-of-turn and endpointing | `TurnHandlingOptions(turn_detection=inference.TurnDetector(), endpointing={"mode":"dynamic", "min_delay":0.6, "max_delay":10.0})`. Python units are seconds. | Agents 1.8.10 [turn options](https://docs.livekit.io/reference/agents/turn-handling-options/), [source][agents-wheel] | 2026-11-03 / DOC | Preserves requested timing. Hosted/dev mode selects cloud `v1`; other modes default to local `v1-mini`; the detector can fall back locally. Verify selected mode and latency in the later synthetic run. |
| Interruptions and preemptive generation | `interruption={"mode":"adaptive", "min_duration":0.5, "false_interruption_timeout":2.0, "resume_false_interruption":True}`; `preemptive_generation={"enabled":True, "preemptive_tts":False, "max_speech_duration":240.0, "max_retries":3}`. | Agents 1.8.10 [turn options](https://docs.livekit.io/reference/agents/turn-handling-options/), [source][agents-wheel] | 2026-11-03 / DOC | These handover keys exist. Adaptive availability/allowance and actual backchannel behavior still need access/testing; speculative LLM requests can increase token use. |
| Long turns and no-answer nudges | `user_turn_limit={"max_duration":420.0}` is supported; default limits are disabled. `user_away_timeout` defaults to 15 seconds and emits an away state. | Agents 1.8.10 [released source][agents-wheel], [events](https://docs.livekit.io/reference/agents/events/) | 2026-11-03 / DOC | #6/#38 must implement the 20-second, twice-per-question nudge and pause/mute suspension. The SDK away state alone does not enforce those product rules; user-turn duration accumulates until agent speech. |
| Hybrid speech and prompt hooks | `session.say(text, *, audio=..., allow_interruptions=...)`; `session.generate_reply(user_input=..., instructions=...)`; `Agent.on_user_turn_completed(turn_ctx, new_message)` and `Agent.llm_node(chat_ctx, tools, model_settings)` exist. | Agents 1.8.10 [released source][agents-wheel], [pipeline nodes](https://docs.livekit.io/agents/logic/nodes/) | 2026-11-03 / DOC | #34 can filter control lines and play in-memory pre-voiced audio. Speech/caption correctness, cancellation and guards require tests; signatures are not an implemented content policy. |
| Captions and typed input | Agents publishes transcription text streams on `lk.transcription`; linked participant text on `lk.chat` is accepted by default. `RoomOptions(text_input=False)` / `text_output=False` disable the corresponding paths. | Agents 1.8.10 / client 2.23.0 [text and transcriptions](https://docs.livekit.io/agents/multimodality/text/) | 2026-11-03 / DOC | #43 can show interviewer captions on/student captions off. Typed provenance and delivery-metric exclusion are application work. Interruption-truncated caption behavior and Soniox alignment need synthetic tests; avatar caption sync remains open. |
| Application text streams | Python `await room.local_participant.send_text(text, topic=..., destination_identities=[...])`; JS `room.localParticipant.sendText(text,{topic,...})`; receivers register `register_text_stream_handler` / `registerTextStreamHandler`. Streams are not persisted and late joiners cannot replay them. | RTC 1.1.21 / client 2.23.0 [text streams](https://docs.livekit.io/transport/data/text-streams/) | 2026-11-03 / DOC | Supports `mw.status`, `mw.error`, `mw.report`; #39 still needs size/schema limits, recipient validation, acknowledgement, reconnect/timeout and cleanup. Streaming does not provide durable delivery. |
| RPC controls / optional camera aggregates | Python `room.local_participant.register_rpc_method(name)` and `perform_rpc(destination_identity=..., method=..., payload=..., response_timeout=...)`; JS `room.registerRpcMethod(...)` and `room.localParticipant.performRpc(...)`. | RTC 1.1.21 / client 2.23.0 [RPC](https://docs.livekit.io/transport/data/rpc/), [browser source][client-archive] | 2026-11-03 / DOC | Validate caller identity/payload and handle errors/timeouts in #38/#43. JS participant registration is deprecated. Keep report delivery on text streams; conservative RPC-v1 payload ceiling is 15,360 bytes. |
| Numeric usage and latency | `session_usage_updated` / `session.usage` expose per-model totals; `ChatMessage.metrics` exposes turn timings. Per-plugin `metrics_collected` remains supported; the session-level equivalent is deprecated. | Agents 1.8.10 [data hooks](https://docs.livekit.io/testing/observability/data/), [released source][agents-wheel] | 2026-11-03 / DOC | #28/#40 should project approved numeric fields only; do not serialize chat messages, session reports or raw events into logs/database. End-to-first-audio measurement still needs a synthetic run. |
| Development and deployment | Prefer `lk agent console`, `lk agent dev` and `lk agent start`; SDK `cli.run_app(server)` still supports legacy commands but is deprecated. Console simulates a room. Cloud builds need glibc Linux, CA certificates, unprivileged user, locked dependencies, fixed start command; 10-minute build / 1-GB context ceilings. | CLI 2.19.3 [stable release](https://github.com/livekit/livekit-cli/releases/tag/v2.19.3) / Agents 1.8.10 [CLI guide](https://docs.livekit.io/reference/developer-tools/livekit-cli/agent/), [build requirements](https://docs.livekit.io/deploy/agents/builds/) | 2026-11-03 / DOC | Local console is an initial audio path, but provider calls still need separately authorized credentials/use. Do not pass `--record`. Cloud deployment remains #48/#49 and is not required to begin implementation. |

## Privacy, regions and operating limits

| Requirement | Verified policy/control | Version / primary source | Checked / status | Remaining implementation or account gate |
| --- | --- | --- | --- | --- |
| Data received | LiveKit transports microphone audio, data streams and room metadata; hosted agents also hold the context/transcript in process. Cloud turn/interruption models can process audio. Direct Soniox/Anthropic plugins send to those vendors separately. | Current service [architecture](https://docs.livekit.io/agents/), [inference routing](https://docs.livekit.io/agents/models/inference/) | 2026-11-03 / DOC | Allow no applicant content in metadata, logs or deployment artifacts; verify all processors' applicable terms. |
| Recording / observability | `AgentSession.start(record=False)` disables session audio/transcript/trace/log uploads. Project Agent observability off also prevents these uploads. Enabled observability has 30-day retention. | Agents 1.8.10 / current service [record options](https://docs.livekit.io/reference/agents/session-recording-options/), [retention](https://docs.livekit.io/deploy/admin/quotas-and-limits/#retention-window) | 2026-11-03 / DOC + ACCOUNT | Require production project readback and per-session false; ordinary runtime/build logs and independent Egress/log drains need separate review. No production privacy compliance is claimed. |
| Inference privacy | Official documentation states LiveKit Inference ZDR by default; it explicitly distinguishes observability and direct-provider plugins. | Current service [Inference privacy](https://docs.livekit.io/agents/models/inference/#zero-data-retention) | 2026-11-03 / DOC + ACCOUNT | This is not evidence that direct Soniox/Anthropic requests or enabled session observability are ZDR. Confirm the exact selected route and terms before live use. |
| Region / residency | Agent compute region, media routing and project data region are separate. Project data region is fixed at creation; choosing agent `us-east` alone does not pin all data. | Current service [agent deployment regions](https://docs.livekit.io/deploy/admin/regions/agent-deployment/) | 2026-11-03 / DOC + ACCOUNT | Existing project's region/settings are uninspected. Verify compute, data, media and provider endpoints before any residency claim. |
| Quotas / prices | Build $0: 5 hosted agent sessions, 1,000 hosted agent minutes, 5,000 WebRTC minutes and 50 GB downstream/month. The official pricing table publishes Ship at $50/month with 20 concurrent hosted agent sessions, 5,000 included agent minutes then $0.01/min. Build allowance exhaustion rejects further usage. | Current service [pricing table](https://livekit.com/pricing.md), [quotas](https://docs.livekit.io/deploy/admin/quotas-and-limits/) | 2026-11-03 / DOC + ACCOUNT | Published Ship concurrency is verified; this project's actual tier/limits/remaining allowance still need readback. Do not upgrade automatically. Separate providers bill separately; inference concurrency is a separate limit. |
| Turn models / cold start | Cloud-hosted agents receive turn/interruption models within hosted-session limits. Self-hosted use has separate development quotas, fallback and potential charges. Build hosted agents may cold-start with 10–20-second join delay. | Current service [turn quotas and cold starts](https://docs.livekit.io/deploy/admin/quotas-and-limits/) | 2026-11-03 / DOC + ACCOUNT | Verify mode/allowance before a live run; do not equate local agent execution with no vendor use or assume warm-start latency. |

## Readiness for #23, #26 and #28

- **#23:** configuration types can use the verified signatures/mode split; do not
  demand unused Boston credentials for `AVATAR_MODE=none`. Actual keys, regions,
  quota and observability values remain account facts requiring authorized readback.
- **#26:** routing/mock-mode/same-origin UI can proceed without accounts. The client
  baseline supports the later media and stream adapters; peer metadata does not
  replace frontend build, browser-permission or microphone-isolation tests.
- **#28:** room/dispatch/grant/session interfaces are sufficiently documented to
  implement against fakes. Dependency resolution/import checks and provider model/
  voice decisions in the companion references must pass before real wiring. A live
  synthetic audio smoke needs authorized keys, verified account settings/terms and
  measured speech/interruption behavior; none was performed here. Boston is not
  part of this audio route.

Static verification downloaded official distribution archives into a disposable
temporary directory and checked PyPI SHA-256 / npm archive SHA-1 against registry
metadata before reading source. Agents 1.8.10 was published 2026-10-28; API 1.2.2
on 2026-10-16. This is more current than the search-indexed 1.8.9 listing. Runtime
imports, network interoperability, authenticated account settings and deployments
remain untested.

[agents-wheel]: https://files.pythonhosted.org/packages/54/76/de290b589e369b5c659e145864dc36d01cd35f6b59833980ce2524eacbec/livekit_agents-1.8.10-py3-none-any.whl
[api-wheel]: https://files.pythonhosted.org/packages/50/39/d103c5314fb508832a5abc92b8b3394cb50f79cd07aac350bf5a6e7c9c3a/livekit_api-1.2.2-py3-none-any.whl
[rtc-release]: https://pypi.org/pypi/livekit/1.1.21/json
[client-archive]: https://registry.npmjs.org/livekit-client/-/livekit-client-2.23.0.tgz
