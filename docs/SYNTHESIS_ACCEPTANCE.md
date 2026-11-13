# One-request development acceptance (#107)

This is a preparation-only harness. Its existence, a passing fake-transport test,
and a confirmation flag are not live authorization. Obtain fresh explicit owner
approval for one execution at the reviewed harness commit. Never repeat the
consumed five-case matrix.

The owner reports that the earlier PR #126 invocation also returned HTTP 400.
Its authorization is consumed too. That invocation predates the compact response.
The current implementation is verified offline only and does not authorize a
replacement request.

The owner also reports a compiled-grammar rejection of compact ReportJudgments.
PR #127 now uses ordinary JSON text for that type only. The model schema is a
static text format guide, not `output_config.format`; other call paths remain
strict. This preparation does not claim the new mode has been accepted live.

The harness calls `AnthropicProvider.complete(schema=ReportJudgments)` directly,
therefore exercising the report-only JSON text path. It never uses Gateway,
its repair path, the evaluator's warm-up, or an ItemResult provider request.
The fixture is one fictional asked item, answer, validated item, and tiny report.
It reads no instruction packs, database, student documents, or application logs.
The fixture passes the original Synthesis model and ReportValidator in memory.
The returned compact response passes the production `validate_synthesis_judgments`
callback, which inserts the previously validated ItemResult and runs both original
validators on the complete assembled Synthesis. This is schema acceptance, not
scoring QA. HTTP 200 without a complete validated report is failure.
Provider-supplied `feedback.items` is rejected, never overwritten.

## Preconditions

- Main baseline: `8adda7b1157fc54b8aa6d672135f982dd6f42627`.
- The compact implementation reuses the guarded harness from closed, unmerged
  PR #126 at `fc1e6271d82105be74e020021b6419ba62a148ce`. This PR targets main
  directly and does not depend on reopening #126 or changing the five-case matrix.
- Review the `agent/107-report-judgments` commit and its exact-head CI. Use that
  reviewed JSON-text revision, not an older strict-output harness.
- Use the development Replit **Shell**, not the preview console or deployment.
- Existing development environment must provide `APP_ENV=development`,
  `LLM_REPORT_PROVIDER=anthropic`, `LLM_REPORT_MODEL=claude-sonnet-5-5`, and
  the authorized development `ANTHROPIC_API_KEY`. Do not print their values,
  paste credentials, change secrets, or source an unreviewed `.env` file.
- `ANTHROPIC_CUSTOM_HEADERS` must be absent/empty.
- Python 3.12 and uv with the repository's unchanged lockfile.
- Never use production credentials or run this in a production deployment.
- Confirm this harness invocation has not already consumed its new authorization.
  The flag is an acknowledgement, not a durable cross-process one-use lock.

## Command — only after separate live approval

```sh
cd /home/runner/workspace/.local/worktrees/synthesis-acceptance
git rev-parse HEAD
uv run --all-packages --locked python -B \
  -m scripts.diagnostics.synthesis_acceptance \
  --i-confirm-one-synthesis-request
```

Check that the printed SHA is the approved harness revision before entering the
uv command. Do not change the preview checkout. uv may print dependency setup
messages; the diagnostic itself prints exactly one JSON line. Copy only that
line. Do not redirect provider content, turn on SDK debug logs, or paste raw errors.

Expected output shape (duration below is illustrative, not a measured result):

```json
{"http_status":200,"category":"success","duration_s":2.5,"request_count":1,"validation_pass":true}
```

Limits: one transport attempt, SDK retries zero, no repair requests, 4096 maximum
output tokens, ten-second absolute operation deadline. Existing provider Sonnet
thinking, low effort, one-hour cache TTL and API version remain unchanged.
The client is closed on success, rejection, timeout, or validation failure.
Response status and count are observed by a transport wrapper; bodies/headers
are never emitted or persisted. For a 400, the wrapper tees at most 16 KiB of
raw error bytes in memory while passing every byte unchanged through the existing
provider response-size cap. Gzip and both HTTPX deflate variants are decoded
locally with a separate 16 KiB expansion cap; other encodings fail explicitly.
After the stream completes it classifies the JSON
error envelope and clears its buffer; interruption and close also clear it.
Only a fixed category survives. Headers and request IDs are never classified.
The wrapper prohibits a second attempt before transmission.

`http_status: 0` means no response status was received, not an HTTP status.
Other fixed categories include the existing provider error codes,
`validation_failed`, `prerequisite_failed`, `cleanup_failed`, and `other_error`.
HTTP 200 alone is insufficient: refusal, truncation, malformed JSON, invalid
evidence or scores all fail. Timeout is inconclusive. Exit 0 means acceptance;
exit 1 means unsuccessful/inconclusive; exit 2 means prerequisites refused with
zero requests. Stop after every outcome; another invocation needs new approval.

## Where diagnostic detail was lost

Inspection uses the installed, locked `anthropic==1.17.0` source:

1. SDK `_base_client.BaseClient._make_status_error_from_response` parses the
   response JSON and passes the **full envelope** to `_client.AsyncAnthropic.
   _make_status_error`. `BadRequestError.body` retains that envelope. It is not
   unwrapped to the inner `error` object. For non-JSON responses the body is a
   string. The SDK exception's formatted message includes raw response content;
   never print it, stringify it for a fallback, or log its traceback.
2. The old matrix `_error_message` read only `body.error.message`. Missing,
   non-string or differently shaped details became an empty string. Its
   `classify_rejection` returned `other_400` for both empty and unrecognized
   messages. The current shared classifier distinguishes these outcomes. The
   five-case requests/settings are unchanged and must not be rerun.
3. `AnthropicProvider.complete` deliberately maps an SDK 400 to sanitized
   `GatewayError("configuration")`, dropping the body/message before raising.
   This application privacy boundary is unchanged.
4. The old acceptance transport retained only status/count. Its error handler
   overwrote every 400 with `http_400`, so neither recognized reasons nor missing
   details could reach the output. The diagnostic-only stream observer now
   classifies before that application sanitization.

The old `other_400` / `http_400` results cannot retrospectively distinguish an
unknown message from unavailable details. No raw historical error is available
from those results, and none is requested or reconstructed here.

## Sanitized 400 categories

Only compile-time allowlisted codes can leave `anthropic_errors.py`:

| Category | Evidence / next review |
| --- | --- |
| `schema_too_complex` | Message mentions schema and "too complex"; review documented and internal grammar budgets. |
| `unsupported_schema_feature`, `invalid_schema` | Schema plus a recognized rejection phrase; review the exact pinned wire schema offline. |
| `citations_incompatible`, `prefill_incompatible`, `deprecated_output_format` | A named incompatibility plus a rejection phrase; review serialized request compatibility. |
| `thinking_rejected`, `effort_rejected`, `cache_control_rejected`, `api_version_rejected`, `max_tokens_rejected`, `output_config_rejected`, `model_rejected` | A known request parameter plus a rejection phrase; review that setting's documented compatibility. |
| `error_details_missing` | Empty body, missing error envelope, missing/non-string/blank `error.message`; the provider supplied no usable message at the expected location. |
| `error_message_unrecognized` | A nonempty message was present but matched no allowlisted pattern. Do not infer schema complexity or another cause. |
| `error_body_unreadable` | Non-JSON/invalid encoding or JSON decode failure; no raw-text fallback or substring guessing. |
| `error_body_too_large` | The diagnostic's 16 KiB observation limit was exceeded; the prefix is discarded without classification. |
| `error_body_incomplete` | Status 400 arrived but the body stream did not finish; a partial message is never classified. |
| `error_encoding_unsupported` | An encoding outside identity/gzip/deflate prevented local classification; no raw header value is emitted. |

These are conservative local pattern matches, not a provider-certified taxonomy
or proof of a root cause. Matching is case-insensitive with token boundaries;
parameter mention alone is insufficient. Priority is schema complexity, named
incompatibilities/schema failures, then known request parameters in fixed order.
No arbitrary message, parameter name, schema path, number, request ID, error type
or excerpt is copied to output. Unrecognized messages stay unrecognized until a
reviewed, privacy-safe diagnostic refinement is justified. Do not obtain raw
errors or add broad matches to force a recognized category.

The next separately authorized request will therefore establish either a
recognized sanitized failure family, absent/unusable details, or the explicit
need for further diagnostic review. This change does not identify why the
previous requests failed, prove live acceptance, or authorize another repair.

## Offline verification

```sh
uv run --all-packages --locked pytest -q tests/test_anthropic_diagnostic_errors.py \
  tests/test_synthesis_acceptance.py tests/test_structured_output_matrix.py \
  core/tests/test_synthesis_wire_schema.py \
  core/tests/test_structured_schema_budget.py core/tests/test_report_validation.py
```

The new tests prohibit real HTTP. They verify exact schema/model/settings,
negative score/evidence validation, HTTP error/no-retry behavior, refusal,
truncation, malformed output, deadline cleanup and CLI refusal.
Mock 400s also pin the SDK's full-envelope behavior, the exact allowlisted
categories, missing versus unknown details, malformed/oversized/interrupted
streams, byte/header preservation, buffer cleanup and absence of synthetic
message/key/header canaries in emitted output or logs. Compressed-error tests
also enforce the decoded-size cap and the existing provider response limit.
No live acceptance result is claimed. CV planner acceptance, complete
CV-to-PDF delivery, live interview operation and deployment remain outside scope.
