# Report delivery protocol (#39)

This is the transport contract between a validated report producer (the agent)
and the intended browser. Report generation (#35) and rendering/PDF (#44) are
separate; both consume this contract. Sources: PRD FR-33–42, FR-49–50 and §8;
Technical Spec §§3.2, 4.1, 6.3, 10.2 and 15;
[OPEN_DECISIONS](OPEN_DECISIONS.md) decisions 7 and 8 (OD-05, OD-09) and the
deferred camera contract.

## Messages

| Direction | Mechanism | Name | Payload |
|---|---|---|---|
| Agent → student only | Text stream | `mw.report` | `ReportEnvelope` JSON, attributes `mw.schemaVersion`, `mw.interviewId`, `mw.deliveryId` |
| Browser → agent | RPC | `mw.reportAck` | `ReportAck`; the reply is `ReportAckResult` |

Shared definitions: `core/matchwise_core/report/delivery.py` (Pydantic) and
`client/src/interview/report.ts` (TypeScript). Both are checked against
`client/tests/fixtures/report_protocol.json`.

### `ReportEnvelope` (schema version 1, at most 2 MiB)

- `interviewId`, `deliveryId` (UUID4). One delivery ID per produced report; resends reuse it.
- `status`: `complete`, `partial`, `insufficient_evidence`, `validation_failed` or `unavailable`,
  following the approved OD-05 states and #12's `ReportOutcome`.
- `report`: #12 `Synthesis` (score sheet and feedback) for `complete`/`partial`, otherwise `null`.
- `items`: revalidated `ItemResult`s, only for the `validation_failed` fallback.
- `delivery`: #25 `DeliveryMetrics` measured by code, or `null`.
- `transcript`: the finalized in-memory turns for the PDF appendix (`id`, `speaker`,
  `itemId`, `typed`, `text`). IDs are positional `turn_<n>` over the agent's history,
  and evidence quotes reference them by `segmentId`.

Rejected on both sides: unknown or duplicate keys, a status/report mismatch, loose
items outside the fallback, any content with `unavailable`, duplicate segment or item
IDs, a typed interviewer turn, and any quote whose `segmentId` is not a student segment
in the same envelope. The producer has already checked quote grounding; the wire only
proves that the evidence belongs to this envelope.

The envelope has no field for rubrics, anchors, prompts, banks, private markers,
original documents, source facts or program notes. Camera aggregates stay on the
approved `mw.getCameraMetrics` RPC. They are omitted while camera feedback is disabled.

### Acknowledgement

The browser acknowledges only after validating the whole envelope and checking that
the sender is the bound agent identity and that the attributes match the body. The
agent authenticates the RPC caller as `student-<interviewId>` before reading the
payload, then checks the interview ID. Result codes:

- `accepted`: first acknowledgement of the active delivery. The report counts as delivered.
- `duplicate`: a repeated acknowledgement of an active or delivered report. No change.
- `stale`: an unknown delivery ID. It never completes another delivery.
- `ended`: the delivery finished undelivered (late acknowledgement). It is not counted.

## Agent lifecycle

`ReportDelivery.deliver(envelope, lease)`:

1. Calls `lease.begin_delivery()`, which starts the approved 180 s handover ceiling.
2. While the student identity is in the room, sends the envelope and waits up to
   15 s for the acknowledgement, at most 4 sends. These are implementation bounds
   inside the approved ceiling. A failed send counts as an attempt.
3. While the student is absent, sends nothing and waits within the same ceiling. A
   reconnect resumes sending.
4. Ends on acknowledgement (`delivered`), or on an exhausted budget or the ceiling
   (`undelivered`). Cancellation ends it without an outcome.

On every exit, the serialized report is dropped and the lease is disposed. Only the
content-free outcome (`delivered`/`undelivered`) goes to the optional sink, which
records `reportDelivered` or a `report_undelivered` event. Sending bytes is never
delivery. `LiveKitControlTransport` provides `send_report`, `student_present` and
`bind_report_ack`; the RPC is unregistered when the transport closes.

## Browser lifecycle

`createReportReceiver(transport, binding)` listens to `mw.report` (2 MiB and 30 s read
limits in the transport). It retains one validated, frozen envelope, emits it once,
re-acknowledges a resent copy without re-emitting, ignores any different delivery and
never acknowledges invalid input. `dispose()` clears it on logout, departure or
teardown. Nothing is written to storage, URLs, logs, telemetry or uploads. The
interview controller ignores `mw.report`.

## Live wiring (#115)

`agent/matchwise_agent/report_pipeline.py` (`LiveReportStep`) is the report
consumer of every bound runtime, development and production. At each ending it
runs the #35 evaluator (concurrency 6, absolute deadline 120 s after the ending,
per-call ceilings ITEM 30 s and SYNTHESIS 60 s), builds the envelope and delivers
it with `ReportDelivery` and `mw.reportAck`. `run_bound_session` keeps the job
and room alive until the step finishes (at most 120 s + 180 s + 30 s), so the
session closing after the closing line no longer cancels the report.

- Nothing produced (evaluator or provider failure, or an envelope over the size
  bound): the content-free `unavailable` envelope is delivered and the
  authenticated `report_unavailable` event is posted first (refund, #113).
- A produced report that is not acknowledged: `report_undelivered` is posted;
  the interview stays counted. The usage post carries `reportDelivered` and the
  report token counts (numbers only).
- A student who stayed disconnected for two minutes (`client_disconnected`): no
  evaluation and no envelope (Technical Specification 4.9).
- Camera numbers are not passed to the evaluator (decision of 2026-11-12); the
  browser shows its own camera totals (#42).
- Delivery numbers (#120): `agent/matchwise_agent/delivery_timing.py` keeps only
  speaking intervals, prompt end times, suspensions and word counts, and the
  envelope's `delivery` field carries `compute_delivery_metrics` for the report's
  own answers. Fillers are reported unavailable.
- The agent prints one numbers-only line per interview with the generation time.

The report evaluator and its provider client are created only at the ending and
closed when the step ends, fails or is cancelled.
