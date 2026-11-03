# First audio-only interview: implementation handoff

**Verified 2026-11-03, issue #3.** ShortCoat is ready to begin scoped development
against documented interfaces and fakes. A real spoken session is still gated on
the explicit adapter/configuration work and authorized account checks below.
No live integration or pilot readiness is claimed. Keep `AVATAR_MODE=none`;
Boston's missing plugin is not a dependency of this audio path.

The source requirements remain [PRD](../PRD.md), [Technical Spec](../TECHNICAL_SPEC.md)
and [Prompt Architecture](../PROMPT_ARCHITECTURE.md). The owner approved issue #2's
decisions, now merged in [PR #50](https://github.com/MuneebHoda/ShortCoat/pull/50).
PR #22 and its approved-issue guide are also merged. This branch was updated onto
main `c41b5de224d043cd9efc1b7b04166f33cbab2285`, preserving the merged #2 record
while updating only the relevant vendor entries. No subsequent implementation
issue is started here.

## Evidence and recommended baseline

The [status legend](README.md#evidence-status) distinguishes documentation/source
verification from account readback and execution. The following exact candidate
versions are supported by published metadata and inspected release source, not
installed in this repository. Re-resolve and lock them in the approved
implementation issue; do not independently upgrade their constrained dependencies.

| Component | Candidate baseline | Official source / checked date | Status / consequence |
| --- | --- | --- | --- |
| Python agent and plugins | `livekit-agents==1.8.10`; `livekit-plugins-soniox==1.8.10`, `livekit-plugins-anthropic==1.8.10`, `livekit-plugins-silero==1.8.10` | [Agents metadata](https://pypi.org/pypi/livekit-agents/1.8.10/json); provider metadata in [LiveKit](LIVEKIT.md), [Soniox](SONIOX.md), [Anthropic](ANTHROPIC.md); 2026-11-03 | DOC. Matching stable releases; Python 3.12 supported. No separate text turn-detector plugin is required for `inference.TurnDetector()`. |
| RTC and server API | Agents requires `livekit==1.1.21`; recommend `livekit-api==1.2.2` | [RTC metadata](https://pypi.org/pypi/livekit/1.1.21/json), [API metadata](https://pypi.org/pypi/livekit-api/1.2.2/json); 2026-11-03 | DOC. Latest RTC is not the Agents pin. Lock transitive protocol/inference packages through the resolver. |
| Anthropic SDK | `anthropic==1.17.0` | [SDK metadata](https://pypi.org/pypi/anthropic/1.17.0/json); 2026-11-03 | DOC. Plugin requires `<2`; latest SDK 2.4.0 cannot be combined with this plugin. API/model behavior still needs adapter tests and live verification. |
| Browser | `livekit-client==2.23.0`; optional `@livekit/components-react==2.9.24` | [Client manifest](https://registry.npmjs.org/livekit-client/2.23.0), [components manifest](https://registry.npmjs.org/@livekit%2fcomponents-react/2.9.24); 2026-11-03 | DOC. Peer/engine ranges fit current React 19.3.1 and Node 24.15.0; build/browser behavior remains untested. #26 itself need not introduce media dependencies. |

A metadata-only, wheel-only `uv pip compile` check with uv 0.13.7/Python 3.12
succeeded for Linux x86_64 and macOS arm64 with these Python candidates plus the
existing web pins (`fastapi==0.162.0`, `pydantic==2.14.2`, `uvicorn==0.54.0`).
It resolved RTC 1.1.21, protocol 1.1.29 and local-inference 0.2.7. No package was
installed, imported or executed; resolver success is not a runtime smoke test.
The Linux resolution emitted an upstream version-specifier normalization warning
and exited successfully. Temporary outputs are not repository lockfiles.

Reproduce the compatibility check with `uv pip compile --no-config --no-sources
--only-binary :all: --python-version 3.12 --python-platform <platform>` and the exact
Python candidates above plus the three existing web pins. Use
`x86_64-unknown-linux-gnu` or `aarch64-apple-darwin` and a disposable output file;
do not install packages or change the current lockfile as part of this research.

## Readiness by existing implementation issue

All rows checked **2026-11-03**; the linked provider matrices supply the exact
versioned signatures, source URLs and remaining limits.

| Issue / requirement | Verified contract | Remaining work or gate | Status / consequence |
| --- | --- | --- | --- |
| [#23](https://github.com/MuneebHoda/ShortCoat/issues/23): settings/public config | Mode-aware direct STT/TTS/LLM objects and public choices have documented interfaces; none mode needs no Boston credentials | #4 pack validation and the approved IM-only availability decision remain dependencies. Validate explicit model/voice/region settings and keep keys/provider internals out of `/api/config` | DOC; ready for separately approved fake/config work. Actual account values are ACCOUNT |
| [#26](https://github.com/MuneebHoda/ShortCoat/issues/26): routing/mock/same-origin shell | Existing React/Node stack and published client peer ranges are compatible by metadata | Build routing/mock mode without keys. Microphone, grants, controls and interview UX belong to #8/#28/#43; no unauthenticated production start route | DOC; ready for separately approved local implementation without live services |
| [#28](https://github.com/MuneebHoda/ShortCoat/issues/28): room/dispatch/tokens | `LiveKitAPI` room/explicit dispatch APIs and microphone-only source grants exist in API 1.2.2 | Unique room, opaque dispatch metadata, intended-participant binding, expiry/denied-camera tests, dispatch failure cleanup | DOC; ready against fakes, with exact signatures in [LiveKit](LIVEKIT.md) |
| #28: audio session/turns | `AgentSession`, `TurnHandlingOptions`, `inference.TurnDetector`, direct Soniox STT/TTS, streaming speech and captions exist | Configure models explicitly; implement the request/role/cancellation guards below, bound provider/framework retries and add synthetic assertions | DOC / OPEN adapter verification; a stock constructor is not the complete application contract |
| #28: measurement/privacy | Numeric usage/turn hooks and per-session `record=False` exist | Project observability, providers, region/quotas/retention and allowed development data need readback; measure median/p90 audio latency and interruptions only in a separately authorized synthetic run | ACCOUNT; no live run or privacy signoff performed |

## Configuration and adapter consequences

- **Speech models:** the stock Soniox wheel defaults to deprecated STT v5 and a
  retired TTS preview. Recommend explicit `stt-rt-v6` (documented v5-compatible)
  and `tts-rt-v2` for the future approved baseline. This does not change the
  protected handover default. `Adrian`/`Daniel` are documented voice examples;
  final voice/access requires later readback/audition. Set the STT endpoint delay
  explicitly: the wheel says 2000 ms while the integration guide says 500 ms.
  Neither value proves the application's latency target.
- **Live model:** retain `claude-haiku-5-5`. The constructor alone leaves adaptive
  thinking on; explicitly wire the documented `chat(..., extra_kwargs=...)` path
  to disable thinking. Omit handover sampling overrides. Both 5.5 models require
  user-ending conversation shapes; the plugin's compatibility list omits them.
  Fake request assertions must cover greeting, interrupted and control turns;
  an accepted model string is not complete protocol compatibility.
- **Caching:** the stock live plugin applies five-minute cache markers; it does
  not expose Prompt Architecture's separate one-hour static/five-minute session
  blocks. Preserve that requirement and verify a deliberate adapter in the
  relevant implementation issue. Public feature support is not a measured cache
  hit or privacy approval for this organization.
- **Metrics/captions:** stock Soniox emits chunk timing, not an exposed per-word
  array. Use the existing VAD/final-transcript metrics fallback and mark fillers
  unavailable until supported. Caption alignment and interruption truncation need
  synthetic tests. Keep typed answers tagged and out of delivery metrics.
- **Non-live work:** setup/report JSON uses the separate Messages structured-
  output gateway. Sonnet 5.5 does not support the handover's forced-tool JSON
  guarantee. That gateway belongs to #29/#35 and is not required for basic audio.

## Account and privacy gates before live use

| Provider | Later authorized confirmation | Why it matters |
| --- | --- | --- |
| LiveKit | Project identity, Build/paid tier, remaining minutes, compute/data/media regions, turn-model allowance, observability/recording/log-drain/Egress settings | Public Build capacity supports five hosted agents but does not prove this account's entitlement, available quota or production privacy. Local execution can still use chargeable cloud services. |
| Soniox | Region, streaming model/voice access, STT/TTS retention scope, logs, actual concurrent/rate limits and spend controls | Published TTS concurrency is three; it does not establish five-interview capacity, especially with parallel pre-voicing. Requesting more capacity is a separate owner action. |
| Anthropic | Model access, SDK/API-version behavior, organization/workspace limits and spend cap, geography, retention/ZDR arrangement and feature eligibility | Standard retention and temporary prompt/schema caches prevent an unqualified zero-retention promise. Verify thinking, message roles, usage/cache fields and latency with synthetic inputs. |
| Boston | None for audio-only; full question list remains [here](../BOSTON_HEALTH_AI_INTEGRATION.md#open-items-spec-54) | Keep none mode free of plugin imports, unused keys and avatar startup waits. Avatar integration remains #41. |

The application continues to require memory-only content, synthetic development
data, local-only camera and server-only faculty packs. Vendor controls are
separate: public documentation does not establish their activation or a deletion
guarantee. No live credential/use, purchase, deployment or next-issue implementation
is authorized by this reference. Each subsequent issue still follows
[Start an approved issue](../START_APPROVED_ISSUE.md).
