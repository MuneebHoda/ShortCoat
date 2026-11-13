# Synthesis provider schema compatibility (#107)

## Status and authority

**Offline conformance candidate; live acceptance is not established.** The owner
reported the consumed five-request diagnostic on 2026-11-13:

| Case | Result |
| --- | --- |
| a: planner | HTTP 400, `other_400` |
| b: planner, simplified settings | HTTP 400, `other_400` |
| c: trivial schema | HTTP 200, success |
| d: ItemResult | HTTP 200, success |
| e: Synthesis | HTTP 400, `other_400` |

This meets Taha Nasim's [2026-11-12 conditional approval](https://github.com/MuneebHoda/ShortCoat/issues/107#issuecomment-6832153019)
for #107. The original issue body/label predates that approval. The owner's
current instruction authorizes this scoped implementation, not another provider
request. Neither `other_400` nor the offline counts identify the actual rejection
message. The five-request authorization is consumed and must not be repeated.

The planner's rejection remains unexplained. #102 and its request/wire-schema
behavior are unchanged by this work. Standalone ItemResult already succeeded
and is not adapted.

## Exact pinned schema and counts

Baseline: `anthropic==1.17.0`, `anthropic.transform_schema(Synthesis)`, from main
`d35c1248a4703fdeb10b240e8d465f103292c9f2`. Counts use the existing conservative
budget walker, expanding each local `$ref` per use; the API documentation does
not specify whether references count once or per use. There is one JSON output
schema and no strict tools in each request.

| Schema actually sent | Optional parameters | Expanded unions | Unsupported features detected |
| --- | --- | --- | --- |
| Synthesis, before | 6 | 18 | none |
| Synthesis, adapted | 6 | 12 | none |
| Standalone ItemResult, unchanged | 1 | 10 | none |
| Report warm-up, unchanged | 0 | 0 | none |
| Planner wire schema, unchanged | 0 | 10 | none |

The [official structured-output documentation](https://platform.claude.com/docs/en/build-with-claude/structured-outputs#schema-complexity-limits),
read 2026-11-13, limits optional parameters to 24 and union parameters to 16
across a request's strict schemas. Type arrays count as unions too. Primitive
enums may contain booleans and null. Further internal grammar-size limits can
reject schemas that meet the explicit counts. These public limits do not expose
the provider's exact compiled grammar or prove the reason for case e's 400.

The 18 baseline union paths (array paths count their element schema once):

| Synthesis path | Count |
| --- | --- |
| `scoreSheet.domains[].score` | 1 |
| `scoreSheet.global` and its `justification` | 2 |
| `scoreSheet.weightedAverage` | 1 |
| `feedback.summary.modelAnswer` | 1 |
| `feedback.items[].itemScore` | 1 |
| `feedback.items[].domainEvidence[].score` | 1 |
| `feedback.items[].star` | 1 |
| `feedback.items[].star.{situationTask,action,result,reflection,iStatements,oneExample}` | 6 |
| `feedback.items[].sampleAnswer` | 1 |
| `feedback.applicantQuestions[].betterAlternative` | 1 |
| `feedback.cameraPresence` | 1 |
| `feedback.transcriptionCaveat` | 1 |

Six optional parameters are within the explicit limit. The pinned SDK moves
unsupported numeric/string/array bounds into descriptions; the existing checker
finds no other unsupported construct in its transformed Synthesis schema.
Those descriptions do not replace application validation.

## Narrow adaptation and invariant preservation

`core/matchwise_core/llm/synthesis_wire_schema.py` starts with the pinned SDK's
fresh transformed Synthesis schema. Only the six nullable boolean fields in
`$defs.StarCheck` change:

```json
{"anyOf": [{"type": "boolean"}, {"type": "null"}]}
```

becomes:

```json
{"enum": [true, false, null]}
```

Both expressions permit exactly the same three JSON values. Keys, field
presence, defaults, references, titles, descriptions and closed-object rules
are retained. A changed STAR field type fails closed rather than being silently
rewritten. The SDK transport test verifies the exact request schema after
serialization, not just the helper's return value.

Only `schema is Synthesis` selects this adapter. No response conversion, new
DTO, prompt amendment or evaluator call is needed. Standalone ItemResult uses
the original SDK transform byte-for-structure; planner routing is unchanged.

The original `Synthesis`, `StarCheck`, score types, `ReportValidator`, report
math and evaluator prompts remain authoritative and unchanged. The fake HTTP
integration exercises ITEM -> SYNTHESIS -> original model -> evidence validation.
Negative responses still fail half-point/range/type, NOT_ASSESSED, evidence,
item-identity, closed-object, required-field and JSON parsing checks. The
gateway keeps exactly its existing one validation repair; an HTTP 400 gets no
repair or retry. No deadline, token cap, model, SDK/API version, content handling
or persistence policy changes.

The known over-budget exception is deleted. Every actual gateway schema must
pass the same limit/feature checks, including Synthesis. A regression also pins
the baseline at 18 and adapted form at 12 and proves that reversing only the six
boolean expressions recovers the complete original schema.

## Verification and minimum future acceptance

Run the repository's full README Checks. Focused offline command:

```sh
uv run --all-packages --locked pytest -q core/tests/test_synthesis_wire_schema.py core/tests/test_structured_schema_budget.py core/tests/test_llm_gateway.py core/tests/test_report_validation.py core/tests/test_report_evaluation.py core/tests/test_cv_wire_schema.py
```

New transport tests use `httpx2.MockTransport` and prohibit the real HTTP
transport. No live calls occur in this change. Exact commands, exits and CI for
the candidate SHA are recorded in the draft PR. It must remain unmerged for
independent review; live acceptance is a separate open criterion.

**Proposed minimum, requiring new explicit authorization:** one development
Anthropic request at the reviewed candidate SHA, using the production
`AnthropicProvider.complete` route with `schema=Synthesis` and the new exact
wire schema. Keep the pinned report model/settings/API version, cap at 4096
output tokens, ten seconds, SDK retries zero. Do not use the gateway's repair
loop and do not repeat the five-case matrix or successful ItemResult case.

Use a tiny, already validator-positive fictional report with one asked item,
one answer and its evidence, and synthetic instructions only. A direct
round-trip of that known report tests schema compilation without claiming model
scoring quality. Validate the returned raw JSON with original Synthesis and
ReportValidator once, in memory. Close the client and discard content on every
exit. Record only HTTP status/fixed category, duration, request count and
validation pass/fail, never keys, body, prompt, transcript or report text.

Acceptance requires exactly one successful response and both original
validators passing. Timeout is inconclusive; 400 is failure; malformed/refused
or truncated output is not acceptance. Stop after that one request regardless
of result. Any later request needs separate authorization. This small test
would not certify full-report latency, output length, live interview behavior
or the still-rejected CV planner.
