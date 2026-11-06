# Interview flow integration

PR #60 supplied the shared #31/#38/#43 foundation. The approved #31 follow-up
composes those existing components with real authentication, allowance and reviewed
setup services. It preserves the controller, selector, state machine and browser
views. Internal Medicine remains the only available development specialty.

## What can run

The web start/handoff service, agent controls and browser interview views compose
through validated contracts. Tests inject identity, allowance, LiveKit and model
providers explicitly. The default application constructs the real interview service
when authentication, PostgreSQL allowance, LiveKit and the agent service secret
are configured. Missing dependencies remain unavailable; no test fake is a runtime
fallback. Imports/startup do not connect to vendors or migrate a database.

| Dependency | Integration evidence | Remaining gate |
| --- | --- | --- |
| #4/#5/#6/#34 | Real loader, selector, state machine and guarded speech coordinator | Live speech performance remains unmeasured |
| #8/#23/#26/#28 | Existing media owner, settings, routes and pinned SDK adapters | Real account/device/vendor verification |
| #9 | Pilot-code/durable-session foundation, verified principal adapter and session-bound setup composition; see [authentication](AUTHENTICATION.md) | Separately authorized deployment |
| #10/#27 | Real PostgreSQL allowance adapter, read API, races for reservations and refunds, and #31 integration; see [allowance](ALLOWANCE.md) | Live room backstop verification |
| #11/#29 | Real parser/planner, configured setup, session-bound reviewed projection and one-time transfer | #33 browser setup/review flow; separately approved live inference |
| #35/#39 | In-memory terminal snapshot and fake report consumer | Evaluation, report transport and acknowledgement implementation |
| #40 | Strict numeric/code-only usage/event handlers and fake sink | Analytics persistence |

The configured composition has synthetic end-to-end verification; it is not a live
release. Coordinated deployment/rollback policy remains OD-11. The worker's existing
development-only audio gate is preserved. No production activation is claimed.

## Contract ownership

- `core/matchwise_core/interview_contracts.py` owns the shared Python envelopes.
  `client/src/interview/protocol.ts` validates their public subset. Both consume
  the same synthetic fixtures in `client/tests/fixtures/interview_protocol.json`.
- #31 owns `web/matchwise_web/interview/` and the service-authenticated agent
  `web_client.py`. Identity, accounting and reviewed setup are injected ports;
  their business policies remain with #9, #10 and #11/#29.
- #38 owns `InterviewRuntime`, the pinned room adapter and bound-session entry
  point. It delegates interview policy and active-time accounting to #6/#34.
- #43 owns the HTTP/LiveKit browser adapters, view controller and device/interview
  views. An approved `StartRequest` must be supplied by the setup caller; the
  existing setup preview does not invent applicant details.

## Start and private handoff

`POST /api/interview/start` authenticates the owner, reserves through #10's port,
selects IDs in code and transfers approved live context into a bounded ticket
store. The browser receives only connection credentials, opaque interview ID,
bound student/agent identities, schema version and estimated wall-clock hard stop.
Only agent status supplies authoritative elapsed time.

Room and identities are `mw-<interviewId>`, `student-<interviewId>` and
`agent-<interviewId>`. The server dispatch contains only `{interviewId,ticket}`.
The pinned job acceptance API assigns the agent identity. Before destructive
consumption, the web service checks its service credential and actual
dispatch/job/room/agent binding, then exact schema and instruction versions.

Setup ownership/expiry is the setup port's contract (30-minute maximum); tickets
expire after 10 minutes. Consumption is atomic and single-use. A lost consumed
response is never replayed: the agent posts a trusted failure, capacity/refund
handling goes through the allowance port, and another start requires a fresh
ticket. Browser `client-end` is an observation, never refund authority.

The optional `configuration` field on the existing `/api/cv/parse` accepts the
approved setup choices: specialty, applicant/program types, styles, target length,
and optional program name/notes. It is a JSON object in JSON requests or a bounded
JSON text part in multipart requests. It never changes the trusted prompt/model.
No second parsing endpoint or upload/review UI is introduced.

Successful delivery of the review response marks that snapshot as presented.
Authenticated Start selecting that setup confirms its current post-removal
projection. Failed review delivery cannot be claimed. Missing legacy configuration
or question/probe/type metadata fails closed; it is not reconstructed from prose.
Start revalidates the originating login session before reservation, claim and final
handoff. A different login for the same user cannot inherit the setup. Logout
immediately discards that session's pending private tickets and schedules bounded
accounting cleanup; it does not cancel an already-consumed active interview.

The setup claim closes in the Start task once the existing ticket store owns the
snapshot. Only `OwnedSetup.live()` supplies profile, questions, probes, red flag
and inferred context. Original extracted CV/statement text moves in a separate
`EvaluatorInputs` field, never `LiveContext` or the browser response. No removed
fact is regenerated. The private context request/response is **schema 2**; browser,
control and lifecycle messages stay **schema 1**. Old private-schema agents are
rejected before ticket consumption. Instruction-pack version matching still applies.

Each original text retains #11's 512-KiB UTF-8 bound. The live envelope retains its
256-KiB cap. The private wire cap is derived as `256 KiB + 12 × 512 KiB + 64 KiB`
to accommodate both originals with worst-case JSON escaping and framing; nothing
is truncated. On the agent, originals are held separately until bounded completion,
then move into the existing terminal lease. Without a report consumer they are
disposed; this issue implements no evaluator or report delivery.

Failed/cancelled delivery of Start or consumed context clears response bytes and
uses the existing trusted abort/error path to release reservations and rooms.
A lost response observed only by the agent still uses `context_lost`, without
replaying context. Session checks after delayed job binding prevent stale private
delivery. Cleanup-only maintenance continues ticket expiry if new starts have
been disabled by a metadata cleanup failure.

The normal worker uses the existing bound runtime when both `WEB_API_BASE_URL`
and `AGENT_SHARED_SECRET` are configured. A partial pair fails closed. The original
development probe requires explicit development audio mode with both absent and
cannot accept an authenticated ticket job. No new runtime mode or live service is
installed. Usage/events are validated then discarded by an explicitly nonpersistent
sink; #40 remains responsible for analytics persistence.

Approved fact removal can leave exactly one supported CV question. The owner
separately approved the narrow input-validator exception accepting zero through
three remaining questions. Initial configured planning still requires two or
three; post-review removal never invents or silently drops a surviving question.
Transitions, timers, probe/nudge limits and funding rules remain unchanged.

## Live protocol

All wire envelopes reject unknown fields and invalid values; JSON parsing rejects
duplicate keys and oversized input. Resource bounds are 2 KiB for control RPCs,
4 KiB for status/error messages, 4,000 characters / 16 KiB for typed answer text,
32 KiB for a final caption and 256 KiB for the live-context envelope. The separate
evaluator originals use the private wire bound described above. These are message
bounds, not new interview timing or allowance policies.

`mw.pause`, `mw.resume`, `mw.mute`, `mw.unmute` and `mw.end` use RPC. Schema 1 adds
opaque request IDs and an expected authority revision to the documented intent.
End requires the UI confirmation flag. Acknowledgements contain current status.
Duplicate request IDs cannot apply a second action; stale commands fail safely.
Authority comes from the transport caller, never a participant field in JSON.

`mw.status` retains phase, elapsed time, paused and avatar mode, adding bound
interview/version/sequence/revision, mute/connectivity/activity and terminal reason.
It is sent to the student on changes and every five seconds. Reconnect receives
fresh status; missed streams are not replayed. `mw.error` uses fixed content-free
codes/messages. Trusted web progress continues every 60 seconds during a permitted
pause/disconnect, with active elapsed time unchanged.

Provider recovery is enabled only for the integrated entry point; the existing
development audio probe keeps its behavior. The pinned STT/TTS SDK owns at most
three attempts per operation for retryable errors. Nonretryable errors fail closed
earlier. Streaming TTS does not retry after audio has been emitted; prevoiced
retries discard frames from superseded request IDs. Model SDK
retries stay disabled: the coordinator caps collection at three calls total,
including any output-guard regeneration, and uses the pack's approved waiting
line before the final provider retry. Exhaustion uses the approved technical
trouble line when playback is possible, then #6's terminal failure transition.
Cancellation and End bypass retries. Synthetic SDK tests verify those bounds;
actual vendor recovery remains an independent QA gate.

Typed answers use plain `lk.chat` text with version, interview, request, revision
and typed attributes. One custom authorized handler receives it; SDK default text
input is disabled. Typed provenance survives the in-memory transcript boundary.
The browser distinguishes successful transport send from confirmed agent response.

SDK caption output is disabled in the integrated path. One `lk.transcription`
publisher sends approved delivered text after playback, using SDK final-segment
attributes and application speaker/typed attribution. Both speakers' captions
arrive from the bound agent. The browser authenticates that sender before reading
content, renders plain text, and keeps only current utterances in memory.
Interviewer captions default on; student captions default off. This final-utterance
strategy favors safe delivered text; live word-level synchronization remains a QA
gate. Camera remains disabled and only microphone audio is published.

Leaving the interview view disposes local microphone capture, connection and
caption memory; it does not invent an End or refund signal. A pending Start is
cancelled when its view is left. The pinned browser SDK cannot cancel an incoming
text stream independently through its public reader API. Rejected, oversized or
incomplete streams therefore close the local transport and show a fixed failure;
the existing agent disconnect policy remains authoritative. Local microphone
cleanup starts immediately even if room disconnect stalls.

## Ending and verification limits

Interview ending cancels active work and disables input. An optional consumer can
own a terminal snapshot for #35/#39. The existing 180-second handover limit starts
when that consumer explicitly begins delivery; it is not an invented generation
deadline. Completion, delivery timeout or shutdown disposes the lease. Without a
report consumer, content is disposed promptly and the UI says feedback is unavailable.

The composed Python journey uses real ASGI routes, context consumption, selector,
state machine, speech guard and control logic with fake external providers. Browser
tests exercise the actual views and existing microphone controller with synthetic
room/media sources and the same wire fixtures. These are contract/integration
tests, not a live browser-to-cloud interview. The separate #10 suite proves
allowance concurrency with independent disposable PostgreSQL connections.

No live credentials, applicant data, paid inference, deployment or report service
is used. The existing model adapter's basic cache behavior and full-output safety
buffering remain; real latency, caption alignment and provider recovery still need
separately authorized synthetic device/vendor verification.

The #31 follow-up's final local verification on 2026-11-05 passed **1,962 Python
tests** (108 warnings), with **87%** shared branch/line coverage. This includes
19 real-composition PostgreSQL cases, the original allowance concurrency suite,
authenticated setup/removal/expiry cases and private-response cancellation tests.
Ruff lint/format, mypy (164 source files), repository governance, actionlint,
zizmor and both locked dependency audits passed. Frontend format/types/lint,
231 unit tests, 18 browser tests and the production build passed. No live inference
or deployment was performed. The draft PR records the pushed commit and separate
GitHub Actions evidence; local results do not substitute for remote CI.
