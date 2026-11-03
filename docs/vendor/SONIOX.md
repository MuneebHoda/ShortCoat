# Soniox verification

Verified **2026-11-03** for issue #3, using public documentation and static inspection
of the released Python wheel. No vendor package was installed or executed, no
account was connected, and no audio/text was sent to Soniox. Status labels are
defined in [README](README.md).

## Recommended baseline and discrepancies

Recommend `livekit-plugins-soniox==1.8.10` with `livekit-agents==1.8.10` on Python
3.12. The [version-specific PyPI metadata](https://pypi.org/pypi/livekit-plugins-soniox/1.8.10/json)
declares Python `>=3.10` and Agents `>=1.8.10`; pinning the matching release avoids
an unbounded upgrade. The inspected wheel SHA-256 is
`c27cf441ad8b34d68fb0181c531bf69185ee0f170f96e742ca1e9fc456e5bf10`.
The [released wheel](https://files.pythonhosted.org/packages/d8/ac/0e4850e832bfb5650651a7d0916b1295482399be53c0f96e173636de1fe5/livekit_plugins_soniox-1.8.10-py3-none-any.whl)
is the authority for the source facts below; it was read as a ZIP, not imported.

Use explicit models in future approved implementation: recommend `stt-rt-v6` and
`tts-rt-v2`. The [STT catalog](https://docs.soniox.com/stt/models) released v6 on
2026-11-03 and documents compatibility with the v5 API; v5 is deprecated and
will automatically route to v6 after 2026-12-15. The wheel still defaults to v5.
More seriously, its `tts.py` constants default to `tts-rt-v1-preview`/`Maya`, while
the [TTS catalog](https://docs.soniox.com/tts/models) marks v2 active and v1 retired.
Do not rely on those package defaults or stale constructor docstrings. This is a
recommendation for #23/#28, not a change to protected configuration/specifications.

## Evidence matrix

Every row was checked on **2026-11-03**. `1.8.10` means the released plugin files
`__init__.py`, `stt.py` or `tts.py`; API catalog/terms rows are current web contracts.

| Requirement | Verified interface/behavior | Version and primary source | Status | Implementation consequence |
| --- | --- | --- | --- | --- |
| STT and TTS support | Exports `STT`, `STTOptions`, `ContextObject` and `TTS`; both use streaming WebSockets. | 1.8.10 [metadata](https://pypi.org/pypi/livekit-plugins-soniox/1.8.10/json), [Soniox integration](https://docs.soniox.com/integrations/livekit) | DOC | No substitute speech vendor or custom TTS adapter is needed for the first audio path. |
| STT construction | `STT(*, api_key=None, base_url=..., http_session=None, params=None)`; transcription settings belong in `STTOptions`, not top-level `STT` kwargs. | 1.8.10 `stt.py`; [guide](https://docs.soniox.com/integrations/livekit/stt) | DOC | Use `params=STTOptions(model=..., language_hints=["en"], context=...)`; keep the key agent-side. |
| Vocabulary/context | `ContextObject` has `general`, `text`, `terms`, `translation_terms`; `STTOptions.context` accepts it or text. | 1.8.10 `stt.py`; [context](https://docs.soniox.com/stt/concepts/context) | DOC | Supply only approved vocabulary/context; do not send full uploads merely to improve recognition. |
| Input audio and endpointing | Plugin sends mono 16 kHz `pcm_s16le` by default. `max_endpoint_delay_ms` range is 500–3000; wheel default is 2000, while the web integration guide says 500. | 1.8.10 `stt.py`; [guide](https://docs.soniox.com/integrations/livekit/stt) | DOC | Configure explicitly and test interaction with Agents turn handling; Soniox's STT endpoint delay is distinct from the session's 0.6–10 s turn policy. |
| Models | `STTOptions.model` and `TTS.model` are strings. Active API models are `stt-rt-v6` and `tts-rt-v2`; the pinned plugin can pass explicit IDs. V6-only agent-text/echo features are not exposed by this plugin's options. | 1.8.10; [STT catalog](https://docs.soniox.com/stt/models), [TTS catalog](https://docs.soniox.com/tts/models) | DOC / ACCOUNT | Basic v6 compatibility is documented, not live-tested. Verify model entitlement in a later authorized synthetic run; do not assume new v6 features are wired. |
| Word timing and delivery metrics | Raw STT tokens can contain `start_ms`/`end_ms`. The plugin accumulates tokens and emits chunk-level `SpeechData.start_time`/`end_time`; it declares `aligned_transcript="chunk"`, not a per-word array. | 1.8.10 `_TokenAccumulator`; [STT response](https://docs.soniox.com/api-reference/stt/websocket-api) | DOC | Use Technical Spec §13's existing VAD/final-transcript fallback for pace, pauses and answer length. Do not claim word-level timing survives the stock adapter. |
| Fillers/disfluencies | No inspected plugin option or official API guarantee establishes preservation of every filler; raw transcription quality is model-dependent. | 1.8.10 `STTOptions`; [real-time transcription](https://docs.soniox.com/stt/rt/real-time-transcription) | OPEN | Mark filler counts unavailable unless an approved synthetic test establishes a supported measurement. Never infer accent quality. |
| TTS construction/voices | `TTS(*, model=..., language=..., voice=..., audio_format=..., sample_rate=..., bitrate=None, speed=1.0, reduce_silence=False, ..., websocket_url=..., tokenizer=..., stream_idle_timeout=5.0)`. Docs name `Adrian` and `Daniel`; wheel examples use `Maya`. | 1.8.10 `tts.py`; [TTS guide](https://docs.soniox.com/integrations/livekit/tts), [voices](https://docs.soniox.com/tts/concepts/voices) | DOC / ACCOUNT | Explicitly select v2 and a documented, later-auditioned voice; the full available voice catalog requires Console/API readback. No cloning is required or authorized. |
| Streaming output/cancellation | Plugin uses persistent WebSocket streams, buffers complete sentences, finalizes idle streams after 5 s and rotates at sentence boundaries after 90 s. Cancellation sends a stream cancel while retaining the connection. Default output is mono 24 kHz PCM16; `update_options` supports model/language/voice/speed changes. | 1.8.10 `tts.py`; [TTS guide](https://docs.soniox.com/integrations/livekit/tts) | DOC | Streaming exists, but first-audio/interruption latency must be measured. Audio-only does not require Boston's proposed 16 kHz input format; avatar routing/resampling waits for #41. |
| TTS alignment | Soniox offers character timestamps, but the inspected plugin has no `return_timestamps` option or timestamp-to-caption implementation. | 1.8.10 `tts.py`; [timestamps](https://docs.soniox.com/tts/rt/timestamps) | DOC / OPEN | Use the verified Agents caption path initially; exact heard-word alignment during interruptions needs a synthetic test, not an assumption about raw Soniox features. |
| Errors/retries | Plugin converts provider errors to Agents API errors and reconnects dropped STT sockets; errors can carry response bodies/messages. APIs identify invalid/auth/model errors, 429 limits and transient 5xx failures. | 1.8.10 `stt.py`/`tts.py`; [STT recovery](https://docs.soniox.com/stt/rt/error-handling), [API errors](https://docs.soniox.com/api-reference/errors) | DOC | Bound SDK plus application retries together under the approved lifecycle. Sanitize error logs to codes; never dump provider exception bodies or raw context. |

## Privacy, operating limits and pricing

All rows checked **2026-11-03**. Public statements do not prove ShortCoat's account
configuration or production privacy compliance.

| Requirement | Verified behavior | Version/source | Status | Implementation consequence |
| --- | --- | --- | --- | --- |
| Data flow/retention | STT receives student audio and configured context; TTS receives interviewer text and generates audio. Soniox documents no training, no audio/transcript retention for streaming, minimal metadata logs, and 30-day deletion for stored Async API data. | Current [security/privacy](https://docs.soniox.com/security-and-privacy), [usage logs](https://docs.soniox.com/guides/usage-logs) | DOC / ACCOUNT | Use streaming only. Confirm contractual scope for TTS input text/generated audio and operational metadata lifetime; no end-to-end zero-retention claim is established. Do not use Async/files/voice-cloning storage. |
| Regions | US, EU, Japan and India endpoints are documented; regional access must be approved and the project/key/domain must match. System/billing metadata can be processed outside the chosen region. | Current [data residency](https://docs.soniox.com/data-residency) | DOC / ACCOUNT | US default endpoints are `stt-rt.soniox.com` and `tts-rt.soniox.com`. Read back actual project region before live use; no setting was changed here. |
| STT quotas | Published defaults: 100 requests/minute, 10 concurrent streams, 300-minute maximum stream; account/project caps can differ. | Current [STT limits](https://docs.soniox.com/stt/rt/limits-and-quotas), [concurrency](https://docs.soniox.com/console/concurrency-limits) | DOC / ACCOUNT | A 60-minute hard stop fits the stream cap. Verify both account/project quotas, including reconnect overlap; do not infer entitlement from the public defaults. |
| TTS quotas | Published defaults: 100 requests/minute, 3 concurrent streams, 5 streams per connection, 2-minute output per stream. Connection quota also applies. | Current [TTS limits](https://docs.soniox.com/tts/rt/limits-and-quotas), [Console limits](https://docs.soniox.com/console/limits) | DOC / ACCOUNT | Default concurrency does not establish capacity for five simultaneous interviews or parallel pre-voicing. Budget pre-voicing/connections and request any needed limit increase separately; no cost/setting change is authorized. |
| Pricing | Real-time STT: $2/M input-audio tokens, $4/M input-text and output-text tokens; approximately $0.12/audio hour. TTS: $4/M input-text and $21.50/M output-audio tokens; approximately $0.70/generated hour. | Current [pricing](https://soniox.com/pricing) | DOC / ACCOUNT | Hourly figures are estimates, not flat charges. Context/output tokens and actual generated duration affect cost; confirm account pricing/limits before authorized use. |

## Implementation handoff

#23 can validate explicit model/voice/region settings using fakes and reject missing
live credentials without printing values. #28 can implement the documented
streaming adapters and the existing metrics fallback against pinned source and
synthetic events. The plugin constructor/default discrepancies must be covered in
adapter tests. An authorized live synthetic test still needs account model/voice
availability, region/quotas, retention readback, cancellation/caption checks and
measured latency. Soniox documentation supports beginning audio-only development;
it does not establish five-user capacity or readiness for real student data.
