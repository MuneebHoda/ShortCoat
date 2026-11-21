# CV planner provider compatibility (#102)

## Status

The owner approved retaining the compact planner/compiler and switching only its
provider transport to ordinary JSON text on 2026-11-20. The adapter sends
`CompactPlannerOutput` through the established `PlannerOutput`/`ReportJudgments`
text path: no `output_config.format`, with the original aliased Pydantic JSON
schema in a static cached system block requiring exactly one JSON object without
Markdown or commentary. All local schema constraints remain authoritative.

The owner reports that the final strict-schema diagnostic on
`bf435eaeb05f0a135adc1ea76bd74f8c66ed0493` returned HTTP 400, category `other_400`,
in 0.609 seconds, with one request, validation not reached and cleanup passed.
The precise cause remains unknown. Strict-schema experimentation for this issue
has ended; no new diagnostic or live request was made for this transport change.

**Live acceptance remains unresolved.** Earlier HTTP 200 responses used JSON text,
but their JSON/provenance failures do not establish acceptance of the compact
contract. HTTP 200 alone is insufficient. Do not repeat the consumed diagnostics.

## Current contract and verification boundary

The owner approved contract reconciliation after reporting HTTP 200 in 4.578 seconds
at `21ebbb43dfb898f440130c3cc175a36cbaf93564` followed by JSON parsing failure.
That failure does not prove that instruction contradictions caused it. The approved
change aligns the faculty setup block, application instructions, schema and validators;
it is not another schema/provider experiment. Only `core/setup_planner.md` in the
protected instruction pack is clarified. Template YAML, specialty packs, clinical
wording, scoring rubrics and all other faculty files remain unchanged. The loader's
existing content hash reflects this clarification; no release bump is made.

The private JSON response contains:

- `outcome`: `ready` or `insufficientEvidence`;
- extracted `cvProfile` records without IDs and hook `textAt`/`whyAt` selections;
- `inferredContext`: qualified inference kinds with explicit base-fact evidence;
- `cvQuestions`: template selectors, exact placeholder bindings, evidence and
  one or two approved probe selectors, with each probe's own evidence;
- `redFlag`: exactly `null` when absent, otherwise one type/bindings/evidence object;
- `excludedIdentifiers`: the existing identifier inventory.

All keys are required. Optional text still uses `""`; counts use `[]` or `[number]`,
including `[0]` for an explicit zero. A ready plan requires 2–3 distinct supported
questions and 3–6 supported hooks. Thin documents can honestly return fewer under
`insufficientEvidence`, which fails through the existing invalid-profile path and
cannot become a ready configured interview. There is no quota filling or second
request. No-document bypass and post-review removal behavior are unchanged.

The trusted blocks are the approved faculty setup instructions, the unchanged CV
catalog plus existing specialty general-probe defaults, and the application transport
contract. The adapter appends the original aliased compact schema as its fourth
cached block. Applicant documents/configuration remain exclusively JSON user data.
Faculty requirements govern semantics; application instructions/schema encode them.
They do not rely on block order to override contradictory requirements.

Selectors are exact zero-based paths such as
`/cvProfile/experiences/0/highlights/0`. Only existing nonempty text leaves can be
selected, excluding identifiers, category, counts, whole objects and configuration.
Hooks select base leaves only; questions/probes/red flags may explicitly select
materialized hook text/why. Every binding must belong to that passage's own evidence.
Unknown templates/probes, duplicate selections/questions/probes and invalid bindings
fail closed. No model-proposed wording, scoring domains, IDs or dependency edges are
accepted. Python renders supplied template/probe wording and derives catalog scoring,
preserving unscored templates. Templates without probes and IMG verification use an
explicit selection from existing general neutral defaults. IMG verification requires
an explicit U.S. clinical role and site evidence from that same role. Patient-story
evidence must occur in the personal statement; path wording requires selected U.S.
rotation evidence so removal also suppresses that question. Multiple research items retain the faculty's non-first-item selection rule.

Python assigns `edu_0`, `exp_0`, `award_0`, `gap_0`, `hook_0` and `cvq_0` IDs by original
array position and constructs exactly one dependency per hook from selected owners.
Research/skill/interest IDs retain their existing conventions. Context is a readable,
qualified interpretation quoting its complete evidence basis and inviting confirmation
only in fit follow-ups; it is not a new scored fact. Unknown or unsupported context
selections fail rather than becoming arbitrary prose. Fixed context forms never invent
a city, specialty, commitment or motivation. Conservative template/type eligibility
checks reject ambiguous or negated assertions; they are not a semantic truth classifier.

The expanded result passes the original profile/provenance/privacy validators and
source grounding (including complete phrases, qualifiers, same-record support and
explicit counts). Only wording constructed by the compiler from approved static
language and validated selections uses the deterministic rendering path; historical
free-prose PlannerOutput still uses the exact-phrase guard. Valid references alone do
not authorize arbitrary text. Server-only template-origin metadata lets validation
and handoff preserve catalog scoring, including explicitly unscored questions.

Public review responses remain profile/fact-inventory only. Removal uses the original
validated snapshot, never renumbering filtered arrays; dependencies and fragments are
suppressed transitively. Original uploads remain separate evaluator inputs. No new
persistence, logging, frontend exposure or evaluator/scoring policy is introduced.

Setup uses **one provider call total**, with SDK retries zero and validation repair
disabled for this caller. Its ten-second deadline includes compilation/validation,
and the 4,096-token cap, Haiku model, API version, effort, thinking and cache settings
are unchanged. Other gateway callers retain their existing repair behavior. Report
requests and historical direct `PlannerOutput` diagnostics retain their old paths.

Offline tests cover exact JSON-text request/schema-guide contents, deterministic expansion,
invalid selections, grounding/qualifiers, identifier redaction, deadlines, privacy,
removal cascades and HTTP ownership/cancellation. Serialized byte reduction depends
on content: short phrases save little because path selectors have fixed overhead;
realistic multi-clause fixtures require at least 30% reduction against the equivalent
expanded JSON. This is neither an output-token measurement nor a latency result.

After review, propose one separately authorized live acceptance transaction at the
exact reviewed SHA in an isolated nonproduction process:

1. Use one authenticated `POST /api/cv/parse` with fictional combined CV/statement
   content and valid setup configuration. Include enough distinct supported facts
   for three hooks and two questions with probes, an explicit zero publications
   count, an absent presentations count, no red flag (`null`), a meaningful qualified
   service/career inference and shared evidence for a removal check.
2. Permit exactly one Haiku request, zero SDK retries and no validation repair,
   under the existing ten-second absolute deadline and 4,096-token cap. Verify the
   ordinary text request and static compact schema guide in memory. Require `ready`,
   valid JSON, successful compilation and full local validation; record only
   approved status, safe timing/token/count metadata and the reviewed SHA.
3. Require a non-null profile that passes strict JSON parsing (including duplicate
   keys), compact compilation and all original grounding/provenance/privacy/metadata
   validation. Verify canonical IDs and absent-versus-zero count handling in memory.
4. Review and remove the shared supporting fact without another provider request.
   Verify stable snapshot IDs, dependent hook/question/probe/context suppression,
   evaluator originals and cleanup using the existing private review/service flow.
   Do not start an interview or retain documents, model output or raw diagnostics.

Stop on any provider error, invalid JSON, timeout, truncation, unsupported evidence,
missing metadata, privacy failure or removal mismatch. Do not retry, switch to a
strict schema/full-profile request, invent support or weaken validation. Report the
safe failure metadata for review. This procedure is proposed only: no live call,
new diagnostic script, deployment, migration or merge is authorized by this document.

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

| Historical strict schema | Optional | Unions | Unsupported features |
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
  every planner property explicitly required on the wire. It remains for the
  consumed diagnostic and historical tests, but the runtime adapter no longer
  uses it. It did not fix the failed live acceptance request.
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
| a | Historical #103 planner wire schema | Historical setup settings: `claude-haiku-5-5`, `thinking` disabled, `effort` low, one-hour cache TTL, API version 2023-06-01, `max_tokens` 4096 | Reproduces the historical failing request |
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
persistence, migration or deployment. PR #101's fixed failure
classifications remain separate work.

## Approved partial review (#148)

The model-facing compact schema stays a guide for one JSON-text request. Python
computes COMPLETE/PARTIAL; model readiness is advisory. The existing strict
`PlannerOutput`, grounding, provenance, identifier/contact and runtime metadata
checks remain mandatory for COMPLETE. Partial review uses the same provenance
checks with the existing review-profile shape, without the readiness minimums.

The private allowlist defaults omitted/null collections, optional text and count
sentinels only. Unknown counts remain unknown; zero requires explicit grounded
`[0]`. `redFlag: null` remains explicit absence; omitted/malformed flag content is
unresolved and blocks completeness. Identifier inventory and the profile envelope
remain required. Nonstandard JSON constants, duplicate keys and malformed JSON
fail without repair. Unsupported records are excluded atomically; derived units
with invalid evidence are excluded, not rewritten. If no trustworthy facts
survive, no reviewable setup is stored.

The compiler binds evidence in the original returned-position namespace before
pruning. Surviving facts receive canonical snapshot IDs once; removals retain that
registry and suppress transitive dependencies. No unknown selection can select
an item shifted into its former array position. Public review adds outcome,
readiness and fixed notice codes, never private selectors or faculty wording.
Post-removal readiness is server enforced, including hook/question counts and IMG
verification. Partial uploads never automatically become no-document interviews.
Privacy, memory-only lifetime/cleanup, evaluator originals, scoring, provider
settings, one request, zero SDK retries, no repair, ten seconds and 4096 output
tokens are unchanged. The public API/client contract must ship together after
human review. No live result is established by mocked/offline acceptance.
