# ReportJudgments JSON text and validation (#107)

## Status and authority

**Offline verified; live acceptance remains unverified.** The owner reports that
both full Synthesis and compact ReportJudgments were rejected because Anthropic's
compiled grammar was too large. The owner authorized a report-only JSON text
alternative on PR #127 and stopped further strict-schema rewrites and diagnostic
expansion. No live request is authorized by this implementation.

The ITEM stage and deterministic assembly from PR #127 remain. No changes are
made to the CV planner, other provider calls, model, SDK, API version, faculty
instructions, scoring, original validators, delivery or PDF.

## Narrow provider behavior

The pinned SDK remains `anthropic==1.17.0`. Its OutputConfigParam makes `format`
optional, independently of `effort`. The existing adapter already returns one
text completion to the gateway's validator; no second provider or orchestration
layer is needed.

Only `schema is ReportJudgments` omits `output_config.format`. That request uses
`output_config={"effort":"low"}`, with no legacy output_format or strict tools.
Original evaluator system blocks remain unchanged. One additional static system
block asks for a bare JSON object and contains the original
`ReportJudgments.model_json_schema(by_alias=True)` as a text format guide. There
is no SDK schema transformation, and no strict output schema is sent for
compilation on this path.

The added block contains model structure only, never student content. It uses
the same existing one-hour static-cache TTL. The original static prefix, input
data, thinking mode, token caps, API header and request/response bounds remain.
The guide is included in the existing request-size check. Response guards still
require normal completion and a single text block; refusals, truncation and
unexpected content shapes remain failures.

PlannerOutput, ItemResult, warm-up and all other schema types retain their
existing strict output configuration. Existing SDK tests verify the exact ITEM
and warm-up schemas and unchanged system blocks; planner and generic-provider
regressions remain. The budget inventory covers the three actual strict schemas
and explicitly accounts for ReportJudgments as the only JSON-text type. It does
not add an over-budget strict-schema exception.

## Validation, assembly and bounded repair

The response is parsed as JSON without stripping fences, extracting substrings
or accepting surrounding commentary. The unchanged ReportJudgments model remains
authoritative. The existing assembly callback inserts the previously validated
ItemResults in asked order, then invokes the unchanged original Synthesis model,
ReportValidator and deterministic score math. Provider-supplied items remain
forbidden; missing, duplicate or tampered retained items remain invalid.

A malformed or semantically invalid text completion can use only the gateway's
existing single validation repair, within the same absolute deadline. Both
attempts use the same static guide and unchanged input/repair envelope. Two
invalid responses never become a complete report; the existing fallback retains
only independently validated items. HTTP errors, refusal, truncation, timeout and
cancellation retain their existing fail-closed behavior. No retries or deadlines
are added.

There is no provider-side shape guarantee for this text path. Real output may
fail JSON, scoring, evidence or narrative checks even after repair. This is an
open live acceptance risk, not permission to relax a validator.

## Offline checks and next acceptance

Reuse the existing SDK, gateway, report validation/evaluation, score, budget,
agent delivery and PDF tests, then run the full README checks. Regression tests
exercise valid text -> assembly -> original validation, malformed/invalid first
responses repaired once, two-invalid exhaustion, fenced/prose rejection, and
unchanged strict calls. No diagnostic scripts or classifier expansion are added.

PR #127 reuses the guarded harness from closed PR #126. The existing harness
already calls ReportJudgments and the production assembly callback, so it now
exercises JSON text automatically. Its code and one-request gates are unchanged;
see [SYNTHESIS_ACCEPTANCE.md](SYNTHESIS_ACCEPTANCE.md).

**The next live acceptance requires separate explicit authorization at the exact
reviewed SHA.** Use one fictional ReportJudgments request, the pinned model and
settings, 4096 output tokens, ten seconds, zero SDK retries, no warm-up, ITEM
request, gateway repair or repeat of the consumed diagnostic. Keep content in
memory and emit only the existing status/category/duration/count/validation fields.

HTTP 200 alone is not acceptance. Require normal completion, exactly one request,
a valid ReportJudgments response, deterministic assembly and a complete report
accepted by the original Synthesis and ReportValidator. Invalid JSON, scores,
evidence, refusal or truncation fail; timeout is inconclusive. Stop after every
outcome. This verifies a validated synthetic report response, not model scoring
quality or a complete interview-to-PDF journey.
