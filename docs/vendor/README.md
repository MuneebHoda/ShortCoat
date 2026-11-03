# Vendor integration evidence

Verified on **2026-11-03** for approved
[#3](https://github.com/MuneebHoda/ShortCoat/issues/3). Start with the
[audio-only readiness assessment](AUDIO_ONLY_READINESS.md), then the focused
[LiveKit](LIVEKIT.md), [Soniox](SONIOX.md) and [Anthropic](ANTHROPIC.md)
references. [Boston Health AI](../BOSTON_HEALTH_AI_INTEGRATION.md) remains a
separate pending avatar contract and does not block audio-only development.

## Evidence status

| Status | Meaning |
| --- | --- |
| DOC | Official documentation, published package metadata or released SDK source inspected. This verifies the documented interface, not execution or this project's account settings. |
| ACCOUNT | A documented control, quota, entitlement or region needs later authorized account readback and, where relevant, a synthetic live test. |
| STATEMENT | Supplied vendor/handover statement, identified as such; not independent SDK or contractual verification. |
| OPEN | Exact interface, decision, access, evidence or compatibility remains missing. Only affected integration work is blocked. |

Evidence rows identify requirement, interface, version, URL, date, status and
implementation consequence. Registry metadata/published artifacts take precedence
over stale search snippets for release versions; rolling documentation is dated
and compared with the chosen artifact. Recommended pins are a future baseline,
not changes to the repository's manifests or lockfiles.

## Verification boundary

Research used public documentation, registries and static source inspection.
No package was installed, no SDK/inference call executed, no account connected or
read back, and no key, paid service, deployment or setting change was used.
Artifact/metadata checks and any dependency-resolution check are distinct from
import tests, real audio latency, provider availability and account confirmation.
No private repository content or confidential packs were sent to vendors.

For later Boston materials, retain the package/release reference, supported
LiveKit versions, exact lifecycle/audio/expression/caption APIs, example agent and
dated vendor answers. Keep unknowns in its existing question list. Never put keys,
applicant content or captured session payloads in this folder.
