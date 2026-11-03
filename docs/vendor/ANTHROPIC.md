# Anthropic integration evidence

Verified **2026-11-03** against official documentation and SHA-256-checked release
source. Status meanings are in [the vendor index](README.md). No credentials,
authenticated model query, inference request or runtime integration test was used.

## Recommended candidate baseline

Use `livekit-plugins-anthropic==1.8.10` with `livekit-agents==1.8.10` and
`anthropic==1.17.0` on Python 3.12. The plugin declares `anthropic>=1.8,<2` and
`livekit-agents>=1.8.10`; SDK 1.17.0 requires Python >=3.10. The current latest
SDK, 2.4.0, is outside that plugin constraint. This is a source/metadata-compatible
candidate, not a tested live stack; resolve and lock the complete future workspace
before implementation. [Plugin metadata](https://pypi.org/pypi/livekit-plugins-anthropic/1.8.10/json),
[SDK metadata](https://pypi.org/pypi/anthropic/1.17.0/json),
[SDK release](https://github.com/anthropics/anthropic-sdk-python/releases/tag/v1.17.0).

The SDK 1.17.0 source defaults to API version `2023-06-01`; SDK 2.x defaults to
`2026-10-21`, with breaking request/type changes. Do not upgrade the SDK alone or
copy new-major examples without checking the pinned source.
[Official migration guide](https://platform.claude.com/docs/en/api/migration-2026-10-21).

SDK 1.17.0 contains both 5.5 model types and `output_config`, but the public sources
inspected do not explicitly certify that complete combination with API version
`2023-06-01`. **OPEN:** verify model, thinking and structured-output request behavior
under that exact API header in a later authorized synthetic run. Dependency
resolution and accepted SDK parameters alone do not establish live protocol
compatibility. [API versioning](https://platform.claude.com/docs/en/api/versioning).

## Evidence matrix

All rows were verified on **2026-11-03**. Versions below identify inspected code or
the current public API contract; ACCOUNT items still require later authorized
readback and a synthetic smoke test.

| Requirement | Verified interface or behavior | Version | Source URL | Date | Status | Implementation consequence |
| --- | --- | --- | --- | --- | --- | --- |
| Exact models | `claude-haiku-5-5` and `claude-sonnet-5-5` are published Claude API IDs. Both support text/image input and text output, a 1M-token context and up to 128K output tokens. | Current model catalog | [Catalog](https://platform.claude.com/docs/en/models/overview) | 2026-11-03 | DOC; ACCOUNT availability | Keep the specified purpose models; do not substitute. A catalog entry does not prove this project's key, billing or quota can use it. |
| Live conversation | `livekit.plugins.anthropic.LLM(model=..., max_tokens=..., caching=..., client=..., timeout=..., max_retries=...)`; `model` accepts a string even though the bundled Literal/default lists older models. Default `max_tokens` is 1024. | Plugin 1.8.10 | [Release metadata/source archive](https://pypi.org/pypi/livekit-plugins-anthropic/1.8.10/json); [guide](https://docs.livekit.io/agents/models/llm/anthropic/) | 2026-11-03 | DOC | Set model and application output cap explicitly. The plugin streams Messages events and is separate from the non-live setup/report gateway. |
| Thinking and latency | Haiku 5.5 thinks adaptively by default; `thinking={"type":"disabled"}` is accepted at effort `high` or below. Sonnet 5.5 rejects `disabled`; `between_tools` turns off up-front thinking at supported effort. | Models 5.5; plugin 1.8.10 | [Thinking](https://platform.claude.com/docs/en/build-with-claude/thinking); [plugin source archive](https://pypi.org/pypi/livekit-plugins-anthropic/1.8.10/json) | 2026-11-03 | DOC; OPEN adapter wiring | The plugin constructor exposes no thinking/default-extra-kwargs option. Its `chat(..., extra_kwargs=...)` forwards these fields. #28 needs an explicit call-site/LLM-node adapter and fake-request assertions; a standard constructor leaves thinking on. Do not assume the latency target is met. |
| Sampling | Both 5.5 migration guides require omitting `temperature`, `top_p` and `top_k`. The plugin still accepts sampling arguments and forwards them through `extra_body`. | Models 5.5; plugin 1.8.10 | [Haiku migration](https://platform.claude.com/docs/en/models/haiku-5-5/migration-guide); [Sonnet migration](https://platform.claude.com/docs/en/models/sonnet-5-5/migration-guide) | 2026-11-03 | DOC | Do not copy the handover's temperature ~0.6 into a 5.5 request. Omit sampling arguments; treat rejection as a configuration error, not a provider substitution. |
| Assistant prefill | Both 5.5 models require requests to end with a user turn instead of an assistant prefill. The plugin's trailing-user compatibility list names only Sonnet/Opus 4.6. | Models 5.5; plugin 1.8.10 | [Haiku migration](https://platform.claude.com/docs/en/models/haiku-5-5/migration-guide); [Sonnet migration](https://platform.claude.com/docs/en/models/sonnet-5-5/migration-guide); [plugin source archive](https://pypi.org/pypi/livekit-plugins-anthropic/1.8.10/json) | 2026-11-03 | DOC; OPEN call-shape adapter | Assert valid final-message roles for greeting, interruption recovery and tool/control paths in #28/#34. The model string being accepted does not prove every generated conversation shape works. |
| Setup/report JSON | `AsyncAnthropic().messages.create(..., output_config={"format":{"type":"json_schema","schema":...}})`; `messages.parse(..., output_format=PydanticType)` transforms/validates a model and returns `parsed_output`. | SDK 1.17.0; Messages API | [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs); [pinned SDK](https://github.com/anthropics/anthropic-sdk-python/blob/v1.17.0/src/anthropic/resources/messages/messages.py) | 2026-11-03 | DOC | #29/#35 use this non-live gateway, with original-schema/evidence validation and bounded repair. Handle refusal, truncation and schema-complexity errors. A valid JSON shape does not prove valid interview evidence. |
| Forced tools | Sonnet 5.5 rejects forced `tool_choice` (`any`/specific tool). Plugin 1.8.10 downgrades a forced choice to `auto` with a warning. Ordinary automatic tools remain supported. | Sonnet 5.5; plugin 1.8.10 | [Model changes](https://platform.claude.com/docs/en/models/sonnet-5-5/whats-new-sonnet-5-5); [plugin source archive](https://pypi.org/pypi/livekit-plugins-anthropic/1.8.10/json) | 2026-11-03 | DOC | Do not use the handover's forced-tool fallback as a Sonnet JSON guarantee. Use the structured-output interface; keep rare live controls authorized/enforced by code. |
| Live prompt caching | `LLM(caching="ephemeral")` adds default-TTL cache markers to the last system/tool block and selected recent chat messages. It has no public per-block/one-hour TTL constructor parameter. | Plugin 1.8.10 | [plugin source archive](https://pypi.org/pypi/livekit-plugins-anthropic/1.8.10/json) | 2026-11-03 | DOC; OPEN mixed-TTL adapter | Its built-in behavior does not implement Prompt Architecture §4.3's separate one-hour static/five-minute session blocks. Preserve that requirement and verify a deliberate adapter before claiming caching complete. |
| Direct caching and usage | Messages accepts `cache_control={"type":"ephemeral","ttl":"1h"}` or block markers; default TTL is five minutes. Longer-TTL blocks precede shorter ones. 5.5 cache minimum is 512 tokens. Usage separates input/output/cache-write/cache-read counts. | Messages API; SDK 1.17.0 | [Caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) | 2026-11-03 | DOC | The separate gateway can construct explicit blocks. Keep content out of telemetry; record numeric usage. Plugin completion usage exposes cache creation/read counts but not a complete per-TTL billing breakdown. |
| Retries and failures | Plugin vendor-client retries default to zero because framework connection options own retries. Direct SDK defaults are two retries and a ten-minute timeout. | Plugin 1.8.10; SDK 1.17.0 | [plugin source archive](https://pypi.org/pypi/livekit-plugins-anthropic/1.8.10/json); [SDK constants](https://github.com/anthropics/anthropic-sdk-python/blob/v1.17.0/src/anthropic/_constants.py) | 2026-11-03 | DOC | Set explicit request/deadline/retry budgets in later adapters so nested retries cannot exceed application limits. Test 400, authorization, 429, overload, timeout, refusal and truncated output with fakes. |
| Quotas | Limits are organization/workspace/model RPM, input TPM and output TPM, not an interview-concurrency entitlement. Published Start-tier limits for each 5.5 model are 4,000 RPM / 2M ITPM / 400k OTPM; Evaluation accounts can be lower. | Current public tiers | [Rate limits](https://platform.claude.com/docs/en/api/rate-limits) | 2026-11-03 | DOC; ACCOUNT actual limits | Later readback must confirm tier, spend cap and limits. Respect `retry-after` when present; a spend-cap 429 may have none and cannot be repaired by retries. Five simultaneous interviews is an application cap, not verified vendor capacity. |

## Privacy, pricing and account gates

| Requirement | Documented behavior / data received | Version | Source URL | Date | Status | Consequence |
| --- | --- | --- | --- | --- | --- | --- |
| Data flow | Planned live calls contain selected interviewer instructions/questions, profile/program context and conversation. Setup/report calls contain the authorized CV/statement, transcript and evaluator content defined by Prompt Architecture §2. | Application source contracts | [Prompt Architecture](../PROMPT_ARCHITECTURE.md); [Technical Spec §10.4](../TECHNICAL_SPEC.md#104-third-parties-privacy-notice-must-match) | 2026-11-03 | DOC design; no live verification | These are confidential third-party inputs. No raw voice/video is needed by this text LLM path; never place applicant content in schemas, metadata, logs or support tickets. |
| Retention and logging | Standard commercial API inputs/outputs are deleted within 30 days, with contractual, misuse/legal and other documented exceptions. ZDR is an approved organization arrangement; classifier results and exceptions can remain. | Current commercial API terms | [Standard retention](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data); [ZDR scope/readback](https://privacy.claude.com/en/articles/8956058-i-have-a-zero-data-retention-agreement-with-anthropic-what-products-does-it-apply-to) | 2026-11-03 | DOC; ACCOUNT agreement/settings | No project ZDR has been confirmed. Read the applicable organization/workspace privacy settings and written terms before real students; do not describe public eligibility as activation. |
| Cache/schema retention | Prompt-cache KV representations/hashes remain in memory for the TTL and are deleted after expiry, not immediately; there is no manual cache-clear API. Structured-output grammars cache the JSON schema for up to 24 hours since last use. | Messages API | [Cache retention](https://platform.claude.com/docs/en/build-with-claude/prompt-caching#data-retention); [Feature eligibility](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention) | 2026-11-03 | DOC; ACCOUNT applicable policy | Local memory cleanup does not purge vendor caches. Keep schemas generic, without applicant facts, enum values or confidential prompts. Caching's ZDR eligibility is not zero processing/storage duration. |
| Region | `inference_geo="us"` or `"global"`; workspace defaults/restrictions govern omissions. Workspace storage geo is US; inference and storage controls differ. US-only requests cost 1.1× across token categories. | Messages API, models 4.6+ | [Data residency](https://platform.claude.com/docs/en/manage-claude/data-residency) | 2026-11-03 | DOC; ACCOUNT current geography | No location setting was read or changed. Later adapters must preserve the approved geography; the plugin requires explicit extra-kwargs wiring for per-request geography. |
| Prices | USD per million tokens: Sonnet 5.5 input/output $2/$10, five-minute/one-hour cache writes $2.50/$4, reads $0.10. Haiku 5.5 at ≤100k input tokens: $0.10/$0.50, writes $0.125/$0.20, reads $0.01; over 100k: $0.50/$2.50, writes $0.625/$1, reads $0.05. | Current first-party standard pricing | [Official pricing](https://platform.claude.com/docs/en/about-claude/pricing) | 2026-11-03 | DOC; ACCOUNT billing | Recalculate estimates from measured usage, prompt-length tier and geography. The handover's interview total is not a verified bill or budget authorization. |

## Readiness and later verification

#23 can validate the documented model IDs and purpose settings without credentials.
#28 can build the Haiku audio adapter against fakes using the compatible baseline,
with explicit thinking/sampling request checks. The mixed-TTL cache contract still
requires adapter work; full 5.5 conversation/tool/prefill behavior needs regression
tests and an authorized synthetic service run. The plugin's prefill compatibility
list names only 4.6 models, so do not infer all 5.5 conversation shapes are covered
by a successful import. #29/#35 have a documented structured-output route but are
separate implementation issues.

Before live use, an authorized owner must verify model access, account funding and
limits, retention arrangement, workspace/inference geography, log/tracing settings
and measured latency. No account was connected and none of these readbacks was
performed here.

## Reproducible static verification

Public PyPI JSON metadata and source distributions were retrieved without
installing or executing vendor packages. Archive SHA-256 values were checked
against registry metadata, then `llm.py`, cache utilities, SDK Messages signatures,
model types and retry/API-version constants were read:

- Plugin 1.8.10 archive SHA-256:
  `137b13931799da8c7519d6b783eb51682e8abfedba2af7d4b7cb10e5fa1e591e`.
- SDK 1.17.0 archive SHA-256:
  `dcf77a74dde89a9fd12405fca798b012725a107f7c9488454234a74e275c2163`.

No assertion above is a claim that an authenticated request, prompt cache hit,
structured-output response or latency benchmark succeeded.
