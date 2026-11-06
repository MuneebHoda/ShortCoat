# Setup planner gateway (#29)

`core/matchwise_core/llm/` supplies a purpose-selected, structured-output gateway
and implements #11's existing `Planner.plan(PlannerInput) -> PlannerOutput`.
`CvService` remains the sole ingestion, authentication, ownership and review
boundary. The original #29 implementation changed no endpoint, public schema,
store or #31 handoff schema; the approved #31 integration is described below.

## Configuration and execution

`SETUP_PLANNER_ENABLED=false` is the default, even with vendor credentials.
Explicit activation requires the server-only `ANTHROPIC_API_KEY`,
`LLM_SETUP_PROVIDER=anthropic` and `LLM_SETUP_MODEL=claude-haiku-5-5`.
The separate `LLM_REPORT_PROVIDER`/`LLM_REPORT_MODEL` selection is available to
future gateway callers; this issue supplies no report/evaluation orchestration.
Unsupported selections fail when invoked, without substituting a provider/model.
There is no production mock fallback. `MockProvider` requires explicit injection
in tests and is never selected from application configuration.

The existing **10-second** `CvService` planner timeout remains. The gateway also
uses one absolute deadline of at most 10 seconds across validation and both calls:
one initial generation and at most one schema/evidence repair. SDK retries are
zero. Transport failures, throttling, refusal and truncation fail immediately;
they do not trigger a new model or extend setup expiry. Cancellation propagates,
and application shutdown cancels CV work before closing its provider client.
Fixed gateway error codes are mapped through #11's existing sanitized HTTP errors.
Numeric usage, elapsed time and attempt counts stay separate from private content.

## Prompt, evidence and privacy

The loaded `core/setup_planner.md` is the first system block, verbatim. The next
block contains the validated `core/cv_question_templates.yaml` configuration,
as required by Prompt Architecture §2, followed by a static data/provenance
boundary for the existing output schema. Only extracted CV and statement text
enter a JSON user-data envelope;
roles, JSON/XML delimiters, control syntax and disclosure requests remain data.
`PlannerInput.configuration` carries explicitly supplied approved setup choices
and optional program context as untrusted JSON user data. They are not fabricated
or inferred. Legacy document-only parsing remains readable but cannot supply a
configured authenticated start. Development availability remains Internal
Medicine only through the existing pack loader.
Specialty question banks and evaluator instructions are not included in this
call. The supplied CV templates and red-flag protocol remain server/provider-only.

The original strict `PlannerOutput` validates bounded fields, identifiers,
references, dependencies and cycles. Additional validation redacts recognizable
names using the excluded-identifier inventory and independent document name
hints, including Unicode, initials and surname variants. Existing direct-contact
validators still apply. Source grounding is deliberately extractive and
conservative: unsupported paraphrases/claims fail for repair rather than becoming
facts. Complete evidence phrases preserve ordering/qualifiers; questions use
narrow neutral wrappers. This can reject harmless paraphrases or split records.
This is neither universal name recognition nor verification that the applicant's
source documents are true. Human review is still required.

Fact removal continues to use #11's immutable registry and transitive suppression
for the profile, talking points, questions, red flag and inferred context. Review
does not regenerate from original documents. Original evaluator inputs stay
separate from the filtered live projection and browser review response.
No content is written to SQL, files, temporary storage or browser storage.
Private SDK/transport diagnostics are suppressed while owned clients are open;
unrelated application logging continues. Errors/representations contain no bodies.
Cleanup drops owned references; it does not promise physical memory zeroization.

## Provider evidence and remaining handoff

The adapter uses the already locked `anthropic==1.17.0` and `httpx2==2.16.0`
directly; no package version was upgraded. SDK-level fake HTTP transports verify
`messages.create`, transformed JSON schema plus original-schema validation,
explicit model/thinking/effort, no sampling/tools, fixed API routing/header,
zero retries and static-only one-hour cache markers. Dynamic documents have no
cache marker; schemas contain no applicant facts. Markers do not prove cache hits.
See [verified Anthropic contracts](vendor/ANTHROPIC.md), especially **Setup/report
JSON**, **Retries and failures**, and **Privacy, pricing and account gates**.
No live request, account access, billing, geography, retention arrangement,
cache hit or latency claim was verified here. These remain gates before live use.

The approved #31 follow-up adds the session-bound claim adapter and separate
evaluator-original transfer described in [Interview flow](INTERVIEW_FLOW.md).
Its narrow planner DTO amendment carries the existing instruction contract's CV
question IDs/domains/probes and approved red-flag type. Every probe retains source
references and removal filtering; legacy metadata-free results cannot start a
configured interview. No faculty content or question-selection policy changes.
The #33 browser flow and #35 evaluator remain separate work.

## Verification

Use the locked commands in [README: Checks](../README.md#checks). Focused tests:

```sh
uv run --all-packages --locked pytest -q core/tests/test_llm_gateway.py core/tests/test_setup_planner.py core/tests/test_setup_validation.py web/tests/test_setup_planner_config.py web/tests/test_setup_gateway_http.py
```

All documents, identifiers, provider responses and recordings are synthetic.
The HTTP suite uses real #9 sessions on owned disposable PostgreSQL and the real
#11 parser/service/store. No inference occurs in tests or CI. Exact local counts
and the Actions run for the reviewed commit are recorded in the linked draft PR.

Historical #29 verification on 2026-11-05: the standard Python suite passed **1,854 tests**
(186 new), with **87%** shared coverage and 89 existing `/dev/null` configuration
warnings. Ruff lint/format, mypy (156 files), governance, actionlint, zizmor and
both locked dependency audits passed. Parser safeguards and protected sources
remain unchanged. That run included neither live inference nor the subsequent
#31 integration. Current #31 verification is recorded in [Interview flow](INTERVIEW_FLOW.md).
