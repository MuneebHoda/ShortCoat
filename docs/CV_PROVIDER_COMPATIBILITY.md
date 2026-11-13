# CV planner provider compatibility (#102)

## Status

The owner's five-case diagnostic is now consumed (2026-11-13): planner cases
(a)/(b) returned 400 `other_400`, trivial schema (c) and ItemResult (d) succeeded,
and Synthesis (e) returned 400 `other_400`. Do not repeat it. #107 adapts only
Synthesis's provider schema; see [the current report conformance candidate](SYNTHESIS_PROVIDER_COMPATIBILITY.md).
It removes the report budget exception but has no live acceptance yet. The
planner behavior and its unexplained rejection remain unchanged. The schema
counts and diagnostic procedure below document the historical #102 baseline,
not an authorization to run that procedure again.

**Planner unresolved.** Its exact rejection reason remains unknown. The merged
#103 candidate did not establish live planner compatibility, and #107 makes no
further planner behavior change. No new provider request is authorized here.

## Evidence so far

| Date | Request | Result |
| --- | --- | --- |
| 2026-11-11 | One authorized diagnostic, `main` planner schema (SDK transform) | HTTP 400, fixed category `schema_compilation_rejection`, 0.817 s |
| 2026-11-11 | One authorized acceptance request, this branch's all-required wire schema, SHA `64064e08c62354c11b95fdcfa93ac9e89c186b81` | HTTP 400, `schema_compilation_rejection`, 0.939 s, validation not reached |

The `schema_compilation_rejection` label came from a one-off diagnostic harness,
not repository code, and no provider message was retained. It is therefore not
known whether Anthropic returned the documented "Schema is too complex for
compilation" message or a different 400.

## Offline checks against the documented limits (2026-11-12)

Source: Anthropic structured outputs, "JSON Schema limitations" and "Feature
compatibility",
<https://platform.claude.com/docs/en/build-with-claude/structured-outputs>, read
2026-11-12. Limits across all strict schemas in one request: 24 optional
parameters; 16 parameters using `anyOf` or type arrays (nullable fields count).
Unsupported: numeric and string-length constraints, array bounds other than
`minItems` 0 or 1, `additionalProperties` other than false, external or recursive
`$ref`, complex regex. Documented incompatibilities: citations (400) and assistant
prefill; the deprecated `output_format` parameter is rejected without its beta
header. Exceeding the limits returns 400 "Schema is too complex for compilation."

Counts from the pinned SDK 1.17.0 `transform_schema`, with `$ref` expanded per use
(`core/tests/test_structured_schema_budget.py`):

| Schema sent through the gateway | Optional | Unions | Unsupported features |
| --- | --- | --- | --- |
| Setup `PlannerOutput`, SDK transform (`main`) | 16 | 10 | none |
| Setup `PlannerOutput`, this branch's wire schema | 0 | 10 | none |
| Report `_Warmup` | 0 | 0 | none |
| Report `ItemResult` | 1 | 10 | none |
| Report `Synthesis` | 6 | **18 (over 16)** | none |

Conclusions:

- The planner schema is within every documented explicit limit and uses no
  documented unsupported feature, both before and after this branch's change. The
  earlier hypothesis that optional fields add to the union count does not hold for
  the schema as sent: optional keys and nullable `anyOf` are separate nodes.
- The request is not a documented incompatible combination (no citations, no
  assistant prefill, `output_config.format` rather than `output_format`).
- Remaining candidates the docs do not settle: internal compiled-grammar limits;
  the request settings (`thinking`, `output_config.effort`, the one-hour cache
  TTL); and the pinned API version. The adapter sends `anthropic-version:
  2023-06-01`, while the current documentation examples use `2026-10-21`
  (recorded as OPEN in [Anthropic evidence](vendor/ANTHROPIC.md)).
- Separately, the original report `Synthesis` SDK schema is over the documented
  union limit. It was not changed under #102; its provider adaptation is tracked by
  [#107](https://github.com/MuneebHoda/ShortCoat/issues/107).

## Historical #103 changes

- `core/matchwise_core/llm/cv_wire_schema.py` (from the 2026-11-11 candidate) makes
  every planner property explicitly required on the wire. It is kept because the
  documentation recommends fewer optional parameters to reduce compilation cost,
  and the original `PlannerOutput` validation and provenance checks still decide
  every response. It is **not** the fix: the live acceptance request still failed.
- `core/tests/test_structured_schema_budget.py` runs the pinned SDK transformation
  on every schema the gateway sends, fails if any exceeds the documented limits or
  uses a documented unsupported feature. #103 originally pinned the one known
  exception (`Synthesis`); #107 removes that exception and checks its adapted
  provider schema under the same limits as every other schema. An
  AST check fails if a new schema is passed to the gateway without being covered.
- `scripts/diagnostics/structured_output_matrix.py` is the owner-approved live
  diagnostic below. It is never run by CI or by the application.

## Historical live diagnostic (authorization consumed; do not repeat)

The approved run allowed five requests, each exactly once, fictional input,
a 10-second deadline and `max_retries=0`. It has completed. The following is a
record of its procedure, not permission to execute it again.

| Case | Schema | Settings | What it tells us |
| --- | --- | --- | --- |
| a | Planner wire schema, exactly as the adapter sends it | Today's setup settings: `claude-haiku-5-5`, `thinking` disabled, `effort` low, one-hour cache TTL, API version 2023-06-01, `max_tokens` 4096 | Reproduces the failing request |
| b | Same planner schema | `thinking` explicitly disabled, `effort` unset, default cache TTL | Whether effort or the cache TTL is involved (thinking is already disabled for Haiku in (a)) |
| c | Trivial one-field schema | Exactly (a)'s settings | Whether anything structured fails with these settings, independent of the planner schema |
| d | Report `ItemResult` | Report settings: `claude-sonnet-5-5`, `thinking` `between_tools`, `effort` low, one-hour TTL | Whether the report path compiles |
| e | Report `Synthesis` | Same as (d) | Whether the over-limit report schema is rejected |

The report cases use a short synthetic system prompt and fictional evaluator input,
not the faculty instruction packs; system text does not change schema compilation.

**Environment:** a development machine or the Replit development workspace, at this
PR's head SHA, with the development Anthropic key in `ANTHROPIC_API_KEY`. No
database, LiveKit or Soniox access. Do not run it against the production workspace.

```bash
uv run --all-packages --locked python -B -m scripts.diagnostics.structured_output_matrix --i-confirm-one-run-of-five-requests
```

**Output:** exactly five JSON lines, one per case, each with `case`, `status`,
`duration_s` and `category`. Categories: `success`, `schema_too_complex`,
`unsupported_schema_feature`, `parameter_combination_rejected`,
`citations_incompatible`, `prefill_incompatible`, `deprecated_output_format`,
`other_400`, `timeout`, `other_error` (not a 400: authentication, rate limit,
server or connection). Provider messages and bodies are never printed.

**Abort conditions:** do not rerun. If the command prints anything other than five
JSON lines, or any line shows `other_error` with status 401 or 403, stop and
record it; that is a credential or access problem, not a schema result.

**Reading the results:**

- (c) fails too: the cause is the request settings or API version, not the schema.
- (c) succeeds, (a) fails, (b) succeeds: effort or the cache TTL combination.
- (c) succeeds, (a) and (b) fail with `schema_too_complex`: an internal grammar
  limit on the planner schema; the next step is a reviewed schema simplification.
- (e) fails and (d) succeeds: confirms the evaluator budget issue.
- A `timeout` means the request was not rejected within 10 s; earlier rejections
  arrived in under 1 s, so it suggests acceptance but does not prove it.

**Results to paste back (no content):**

| Case | Status | Duration s | Category |
| --- | --- | --- | --- |
| a | | | |
| b | | | |
| c | | | |
| d | | | |
| e | | | |

## Unchanged boundaries

No model or provider substitution, extra retries, extended deadline, SDK upgrade,
API-version change, authentication or admission change, logging change,
persistence, migration, deployment or runtime cutover. PR #101's fixed failure
classifications remain separate work.
