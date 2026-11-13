# Synthesis provider schema compatibility (#107)

## Status and authority

**Offline implementation; live acceptance is not established.** The owner reports
that full Synthesis was rejected for compiled grammar size even after PR #125
reduced its counted unions from 18 to 12. The standalone ItemResult request was
accepted. Numerical schema conformance alone did not establish compilation.

The owner explicitly approved ReportJudgments and deterministic assembly after
the read-only proposal. This continues #107's [conditional approval](https://github.com/MuneebHoda/ShortCoat/issues/107#issuecomment-6832153019)
without changing scoring, evidence checks, prompts or faculty instructions. It
does not authorize a live call. Both the five-case diagnostic and earlier
acceptance authorization are consumed. The planner (#102) is unchanged.

## Exact pinned schema and counts

Baseline main: `8adda7b1157fc54b8aa6d672135f982dd6f42627`. The implementation
reuses PR #126's guarded harness from `fc1e6271d82105be74e020021b6419ba62a148ce`.
That PR was closed unmerged; this focused PR targets main directly, includes the
existing harness, and excludes the five-case matrix changes.
The pinned SDK remains `anthropic==1.17.0`. Each provider request has one JSON
output schema and no strict tools. Counts expand local `$ref` per use, using the
existing conservative budget walker. Bytes are compact, sorted-key schema JSON,
not provider token counts or compiled grammar bytes.

| Schema | Optional parameters | Expanded unions | Unsupported features detected |
| --- | --- | --- | --- |
| Original full Synthesis, validation model only | 6 | 18 | none |
| Historical PR #125 Synthesis wire, removed | 6 | 12 | none |
| ReportJudgments, now sent | 5 | 8 | none |
| Standalone ItemResult, unchanged | 1 | 10 | none |
| Report warm-up, unchanged | 0 | 0 | none |
| Planner wire schema, unchanged | 0 | 10 | none |

The new schema is 6,849 bytes, with 13 reachable definitions, 16 expanded objects
and 49 expanded properties. The removed wire schema was 10,107 bytes, with 17
definitions, 23 objects and 80 properties. The new canonical schema SHA-256 is
`a0257f11f42b636442e954c6e9fbf46608378c0583a93b2189d57d3a340fcb11`.

The [official documentation](https://platform.claude.com/docs/en/build-with-claude/structured-outputs#schema-complexity-limits)
also describes internal limits involving optional fields, unions and nesting.
These measurements demonstrate structural reduction, not successful compilation.

## Assembly and invariant preservation

ITEM requests still use the original SDK-transformed ItemResult and original
validator. The final request uses `anthropic.transform_schema(ReportJudgments)`:
the existing ScoreSheet and a ReportLevelFeedback containing every Feedback field
except `items`. No ItemResult, STAR, per-item domain evidence or CV-opportunity
definition remains in this output grammar. Input item results remain untrusted
data in the existing synthesis prompt; they are not part of the output grammar.

`validate_synthesis_judgments` parses the compact response, inserts the validated
items in asked order, then calls the unchanged `ReportValidator.validate_synthesis`.
That parses the original Synthesis and performs the original score math, grounding,
domain coverage, item equality and completeness checks. No scores or narratives
are manufactured. Provider-supplied items fail the compact closed-object check.
Missing, duplicated or invalid retained items still fail final validation.

The supplied ItemResult, Feedback and Synthesis models, scoring, evidence checks,
prompts, delivery envelope and PDF contracts are unchanged. The obsolete
Synthesis-only adapter is removed; the provider uses its existing generic SDK
transformation for ReportJudgments. There are no extra calls or retries. Existing
deadlines, token caps, fallback/partial outcomes and privacy cleanup remain.
Every actual gateway schema remains covered by the existing budget audit; there
is no over-budget exception for the full validation-only Synthesis model.

## Verification and minimum future acceptance

Run the repository's full README Checks. Focused offline command:

```sh
uv run --all-packages --locked pytest -q core/tests/test_synthesis_wire_schema.py core/tests/test_structured_schema_budget.py core/tests/test_report_validation.py core/tests/test_report_scoring.py core/tests/test_report_evaluation.py tests/test_synthesis_acceptance.py
```

Existing tests use fake providers or MockTransport. The SDK/acceptance tests
forbid real HTTP. Tests compare the exact compact schema with the original minus
only the item subtree, preserve original negative controls and exercise the real
SDK -> assembly -> original model -> validator path. Exact-head checks belong in
the focused draft PR. No live acceptance result is claimed.

**Proposed minimum, requiring new explicit authorization:** one development
Anthropic request at the reviewed candidate SHA, using the production
`AnthropicProvider.complete` route with `schema=ReportJudgments`. Keep the pinned
report model/settings/API version, cap at 4096 output tokens, ten seconds, SDK
retries zero. Do not use the gateway's repair loop or repeat the five-case matrix
or successful ItemResult case.

Reuse PR #126's guarded harness, now targeting the compact response and production
assembly callback. It holds one validator-positive fictional report and item in
memory, without warm-up, repair or ItemResult requests. It validates the assembled
report with the original Synthesis and ReportValidator. It tests compilation and
assembly, not model scoring quality. See [SYNTHESIS_ACCEPTANCE.md](SYNTHESIS_ACCEPTANCE.md)
for the unchanged gates, sanitized output and cleanup rules.

Acceptance requires exactly one successful response and both original validators
passing. Timeout is inconclusive; 400, malformed/refused or truncated output is
not acceptance. Stop after that one request regardless of result. Any later
request needs separate authorization. This test does not certify full-report
latency, complete interview operation, delivery/PDF download or the CV planner.
