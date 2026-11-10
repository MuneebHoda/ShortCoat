# Evidence-backed report validation (#12)

This server-only package implements validation and deterministic math for
`ItemResult`, `ScoreSheet` and `Feedback` from
[Prompt Architecture §7](../../../docs/PROMPT_ARCHITECTURE.md). It does not
generate evaluations, dispatch models, change report transport, render reports,
compute speech metrics or persist content.

## Inputs and ownership

`ReportContext` contains immutable, bounded, private inputs: asked-item metadata,
completed/incomplete student and interviewer segments, the existing validated
`Domains` configuration, optional original `EvaluatorInputs`, and explicitly
authorized source facts. It is not a browser/wire model. Future #35 owns adapting
agent history and original documents into these inputs.

Evidence quotes use `{segmentId, text}` internally. Each quote must literally
occur on word boundaries in that item's completed student segment. Matching
text in a different segment, another answer or an interviewer turn is insufficient.
Final domain and summary quotes must also appear in the already validated item
evidence. Unknown/duplicate identifiers and changed item results fail validation.

`SourceFact(source, ref, text)` must match complete clauses of the corresponding
original CV or personal statement. Personal-statement-only opportunities remain
valid; absent documents cannot supply facts. Only these authorized facts enter
document grounding. Reviewed live-profile removals do not redefine evaluator
originals; the approved removal/routing policy remains unchanged.

Source-dependent factual prose is conservatively extractive: complete source
clauses preserve qualifiers and word order. Unsupported paraphrases fail for
repair. Coaching may additionally use a bounded vocabulary of abstract imperative
advice, without asserting new experiences or unsupported absence judgments.
Generated prose referring to accent/protected traits, match predictions or a real
faculty evaluation is rejected. This can reject harmless wording. It does not
verify whether applicant statements are true or establish the substantive
correctness of a rubric judgment. #35 must apply the approved evaluator/rubric;
quote presence is not a general semantic-entailment proof.

Measured delivery/camera comments require explicit, completed-segment support.
Delivery support cannot reference typed segments, including mixed typed/spoken
answers. Typed content can still support ordinary communication competencies;
it cannot support `COMM_DELIVERY`. #25/#42 own producing measurements; this
package never infers them or activates capture.

## Scoring decisions

Approved sources remain [PRD FR-33–42](../../../docs/PRD.md),
[Technical Specification §15](../../../docs/TECHNICAL_SPEC.md), controlling Prompt
Architecture §§5/7 and [OD-05](../../../docs/OPEN_DECISIONS.md).

The owner explicitly clarified the remaining details in the issue #12 working
conversation on 2026-11-09:

- Exact weighted midpoints round upward: `3.25 → 3.5`.
- Global ratings use the pack's five integer-labelled categories, with exact
  configured labels. No fractional global-label mapping is invented.
- STAR's six named checklist fields are boolean-or-null; null means unsupported.

Item/domain scores use 1–5 in half-point steps, or the specified null/
`NOT_ASSESSED` values. Code computes the weighted average from final assessed
domain scores, renormalizing only their supplied weights and rounding once.
No assessed domains means null; assessed domains with zero total weight fail.
A provided average must agree with code. A global/rounded-average gap exceeding
one point needs a supported justification. Unsupported globals may be null.
No arithmetic reduction of item scores into final domain judgments is invented.
Testing display flags remain supplied configuration; final student visibility
is still a separate decision. Nothing here changes display settings.

## API and bounded failure handling

- `ReportValidator(context).validate_item(raw)` returns an immutable `ItemResult`.
- `validate_synthesis(raw, validated_items)` returns a private `ReportOutcome`.
  It preserves validated item results and computes the score sheet in code.
- Use these callbacks with the existing `Gateway.generate(purpose="report", …)`
  and `ItemResult`/`Synthesis` schema. Its original single repair, two total
  attempts and shared absolute deadline remain unchanged; add no outer retry loop.
- After exhausted invalid output, `fallback(validated_items)` retains only
  independently revalidated items. Status is `validation_failed`, never a
  completed assessment; no invalid synthesis, scores or filler is salvaged.

OD-05 is state-dependent: retained completed answers can produce a partial report
when the host marks the interview partial. No completed answers produce
`insufficient_evidence`; lost state produces `unavailable`, without recoverable
report content. Check availability before generation in #35. Fewer than two
supported strongest/weakest entries and null unsupported model answers/scores are
permitted. Cancellation remains cancellation, not fallback success.

There is no I/O, logging, global content cache or provider call in this package.
Parsed output is bounded to 512 KiB; private source inputs and per-request indexes
have separate bounds. Representations and public failures omit content and discard
private arguments from their own failure frames. Owners must release the context,
validator and outcomes at job completion; this does not promise physical memory
zeroization. Browser delivery, acknowledgement/cleanup, PDF and storage boundaries
remain #39/#44 and the existing approved lifetimes.

## Synthetic verification

From the repository root, with the locked workspace installed:

```sh
uv run --all-packages --locked pytest core/tests/test_report_context.py core/tests/test_report_gateway.py core/tests/test_report_references.py core/tests/test_report_scoring.py core/tests/test_report_validation.py
uv run --all-packages --locked pytest --cov --cov-report=term-missing --cov-report=xml
```

Tests use fictional domains, labels, answers, documents and providers. No actual
faculty content, applicant data or live inference is used. The PR records exact
local checks, coverage and GitHub Actions evidence separately.
