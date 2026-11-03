# Boston Health AI integration

**Contact:** Dr. Hassan Khan Niazi
**Review date:** 2026-11-03. **Readiness:** avatar integration is blocked on the
plugin contract and written operating terms. Build the first interview audio-only
with `AVATAR_MODE=none`; this research does not claim an implemented interview.

The existing handover reports the statements below from Boston Health AI.
They are **STATEMENT**, not independently verified SDK interfaces or account
settings. No plugin package, versioned reference, example agent or written avatar
data agreement has been supplied in `docs/vendor/`. Public-source review did not
establish those contracts. See the [evidence legend](vendor/README.md).

## Reported vendor statements (Technical Spec §5.1)

| Item | What they confirmed |
|---|---|
| Rendering | On their GPUs; the avatar joins our LiveKit room through their Python plugin |
| Wiring pattern | An avatar session starts alongside the agent and joins its room; the exact class, method signatures and startup ordering remain unverified |
| Audio input | Accepts 16 kHz, 16-bit mono PCM and resamples as needed |
| Interruptions | Supported; queued audio discarded; the interruption is reported back to the agent |
| Idle, listening, speaking | Handled automatically |
| Emotion tags | Supported (format to be confirmed) |
| API key | Stays in the agent |
| Data | Receives only interviewer speech, processed in memory and not stored (written terms pending) |
| Browsers | Follows LiveKit support (Chrome, Safari, Firefox, Edge, iOS Safari, Android Chrome) |
| Not available | A dedicated "thinking" animation or nods |

## Evidence matrix

| Requirement | Evidence / interface | Version | Source | Checked | Status | Implementation consequence |
| --- | --- | --- | --- | --- | --- | --- |
| Plugin and startup | Supplied architecture describes a Python plugin; no import path, constructor, start/close signature or compatibility range is established | Unknown | [Technical Spec §5.1](TECHNICAL_SPEC.md#51-integration) | 2026-11-03 | STATEMENT / OPEN | Do not create an adapter from the illustrative wiring pattern; keep #41 blocked |
| Audio and interruption | 16 kHz, 16-bit mono PCM and queued-audio cancellation are reported, without a versioned contract | Unknown | [Technical Spec §5.1](TECHNICAL_SPEC.md#51-integration) | 2026-11-03 | STATEMENT | Need conversion, backpressure, cancellation and actually-spoken transcript behavior before integration |
| Avatar fallback | Application requires audio-only after a failed join/drop; its approximately 20-second join ceiling is a product rule | Application requirement | [PRD FR-63](PRD.md#79-avatar) | 2026-11-03 | OPEN vendor interface | #28 uses direct agent audio with no Boston import, key or startup wait when mode is none |
| Expressions, captions and quality | Emotion tags and browser support are reported; exact tag grammar, stripping, caption synchronization and simulcast APIs are missing | Unknown | [Technical Spec §§5.1–5.4](TECHNICAL_SPEC.md#5-avatar-boston-health-ai) | 2026-11-03 | STATEMENT / OPEN | Do not guess expression syntax or route tags to speech/captions |
| Public product information | Official site describes clinical avatars but supplies no usable versioned LiveKit plugin contract in the reviewed pages | Public site | [Boston Health AI](https://bostonhealth.ai/) | 2026-11-03 | DOC / OPEN | A public demonstration is not SDK compatibility or integration evidence; no demo was started |
| Privacy scope | Public privacy policy permits technical interaction data and describes model improvement; Hami terms discuss session recording/training and unspecified necessary retention | Policy 2026-04-13; terms 2026-07-23 | [Privacy](https://bostonhealth.ai/privacy-policy), [Hami terms §§5.2/5.5](https://bostonhealth.ai/terms-conditions) | 2026-11-03 | DOC / OPEN avatar terms | These concern Hami/services and do not establish the proposed avatar agreement or zero retention; obtain written avatar-specific terms |
| Region, billing and capacity | No avatar-specific region, price, quota or five-session guarantee established by supplied/public evidence | Unknown | [Technical Spec §5.4](TECHNICAL_SPEC.md#54-still-needed-from-boston-health-ai) | 2026-11-03 | OPEN / ACCOUNT | Do not infer a free trial, region or price; no account or commercial action authorized |

The intended avatar receives generated interviewer speech only, never a direct
student microphone, CV or transcript feed. Generated speech can still contain
student-derived information and must be treated as session content. The reported
memory-only processing needs a written agreement; public general policy neither
proves nor disproves a separate negotiated avatar commitment.

## Open items (Spec 5.4)

| # | Item | Status | Notes |
|---|---|---|---|
| 1 | Package/index URL, release version, Python/OS requirements, exact LiveKit Agents/RTC compatibility, API reference and minimal example | Requested; missing | Include constructor, start/ready/error/close, async lifecycle, timeout/cancellation and cleanup behavior |
| 2 | Development access, timeline and evaluation allowance | Requested; unverified | Access must be separately authorized; do not create an account, acquire a key or assume free capacity |
| 3 | LiveKit Cloud hosting compatibility and GPU/network region | Open | Confirm data residency, subprocess/resource requirements and permitted room/token grants |
| 4 | Audio formats, sample rates, framing, streaming/backpressure and interruption callbacks | Open beyond handover statement | Verify conversion from the selected Soniox TTS output, queued-audio cancellation and actual-spoken transcript boundaries |
| 5 | Expression format, stripping, caption timing, video resolution/fps and simulcast/data saver | Open | Supply exact APIs and event payloads; no guessed tags or second audio route |
| 6 | Pause/idle and failure behavior | Open | Confirm idle billing, reconnect, audio-output handoff, resource release and fallback without duplicate speech |
| 7 | Billing basis, public/negotiated prices, quotas and concurrent capacity | Open | Model 20–40 pilot users, up to five simultaneous sessions; no purchase or capacity promise is authorized |
| 8 | Written avatar-specific data terms | Open | Cover payloads, recordings/logs, transient queues, retention/deletion, training, subprocessors, regions and any account controls/readback |
| 9 | Synthetic Dr. Morgan options | Open | Two or three options, white coat/business attire and softly blurred background; no new artwork or vendor request sent here |
| 10 | Metrics and operational acceptance | Open | Event schema, first-audio/video latency, timeout handling, cancellation and phone/caption tests; synthetic live validation requires later authorization |

## Test log

No plugin was installed or executed, no avatar service API was called, and no
credentials/account settings were inspected. Public documentation review is not an
integration test. A later approved #41 test log must record date, package versions,
synthetic inputs, measured latency, cancellation/caption/fallback results and
remaining issues without storing content.
