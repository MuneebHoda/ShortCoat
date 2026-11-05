# Interview flow integration

Issues #31, #38 and #43 have one owner-approved integration branch. This is an
exception for this task; the normal one-approved-issue workflow still applies.
The implementation builds on merged #6 and #34, and keeps Internal Medicine as
the only available development specialty.

## What can run

The web start/handoff service, agent controls and browser interview views compose
through validated contracts. Tests inject identity, allowance, LiveKit and model
providers explicitly. The default application cannot start an authenticated
interview: it returns a safe unavailable response until its required services are
provided. Test fakes are not runtime fallbacks.

| Dependency | Integration evidence | Remaining gate |
| --- | --- | --- |
| #4/#5/#6/#34 | Real loader, selector, state machine and guarded speech coordinator | Live speech performance remains unmeasured |
| #8/#23/#26/#28 | Existing media owner, settings, routes and pinned SDK adapters | Real account/device/vendor verification |
| #9 | Pilot-code/durable-session foundation and verified principal adapter; see [authentication](AUTHENTICATION.md) | Remaining allowance/setup composition and separately authorized deployment |
| #10/#27 | Real PostgreSQL allowance adapter, read API, races for reservations and refunds, and #31 integration; see [allowance](ALLOWANCE.md) | Reviewed setup composition and live room backstop verification |
| #11/#29 | Real no-upload path and reviewed-snapshot handoff boundary | Parser, planner and provenance proof that removed facts cannot return |
| #35/#39 | In-memory terminal snapshot and fake report consumer | Evaluation, report transport and acknowledgement implementation |
| #40 | Strict numeric/code-only usage/event handlers and fake sink | Analytics persistence |

The incomplete production and CV criteria keep #31 open. Integration against
these interfaces does not establish production transaction safety or resolve
authentication policy. Coordinated deployment/rollback policy remains OD-11.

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

## Live protocol

All wire envelopes reject unknown fields and invalid values; JSON parsing rejects
duplicate keys and oversized input. Resource bounds are 2 KiB for control RPCs,
4 KiB for status/error messages, 4,000 characters / 16 KiB for typed answer text,
32 KiB for a final caption and 256 KiB for private context handoff. These are
message bounds, not new interview timing or allowance policies.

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
