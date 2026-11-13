# One-request development acceptance (#107)

This is a preparation-only harness. Its existence, a passing fake-transport test,
and a confirmation flag are not live authorization. Obtain fresh explicit owner
approval for one execution at the reviewed harness commit. Never repeat the
consumed five-case matrix.

The harness calls `AnthropicProvider.complete(schema=Synthesis)` directly,
therefore exercising PR #125's corrected wire schema. It never uses Gateway,
its repair path, the evaluator's warm-up, or an ItemResult provider request.
The fixture is one fictional asked item, answer, validated item, and tiny report.
It reads no instruction packs, database, student documents, or application logs.
Both the fixture and successful returned JSON must pass the original Synthesis
model and ReportValidator in memory. This is schema acceptance, not scoring QA.

## Preconditions

- Main schema baseline: `8adda7b1157fc54b8aa6d672135f982dd6f42627`.
- Review the separate `agent/107-synthesis-acceptance` harness commit and CI.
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
are not recorded. The wrapper prohibits a second attempt before transmission.

`http_status: 0` means no response status was received, not an HTTP status.
`http_400` records a rejection without claiming its underlying reason.
Other fixed categories include the existing provider error codes,
`validation_failed`, `prerequisite_failed`, `cleanup_failed`, and `other_error`.
HTTP 200 alone is insufficient: refusal, truncation, malformed JSON, invalid
evidence or scores all fail. Timeout is inconclusive. Exit 0 means acceptance;
exit 1 means unsuccessful/inconclusive; exit 2 means prerequisites refused with
zero requests. Stop after every outcome; another invocation needs new approval.

## Offline verification

```sh
uv run --all-packages --locked pytest -q tests/test_synthesis_acceptance.py \
  core/tests/test_synthesis_wire_schema.py \
  core/tests/test_structured_schema_budget.py core/tests/test_report_validation.py
```

The new tests prohibit real HTTP. They verify exact schema/model/settings,
negative score/evidence validation, HTTP error/no-retry behavior, refusal,
truncation, malformed output, deadline cleanup and CLI refusal.
No live acceptance result is claimed. CV planner acceptance, complete
CV-to-PDF delivery, live interview operation and deployment remain outside scope.
