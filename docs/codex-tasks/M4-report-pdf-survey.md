# M4. Report, PDF and survey

## Goal

When an interview ends, the student sees "Preparing your report," then a summary-first feedback report within about 40 seconds (median), downloads it as a PDF that opens on iOS and Android, and can answer the optional survey. The report is never stored.

## Read first

- `AGENTS.md`, `docs/DECISIONS.md`
- PROMPT_ARCHITECTURE Sections 5 and 7
- PRD 7.5 and 7.7 (survey)
- Spec 4.1 (end sequence), 7.1 to 7.4, 13, 15
- `instruction-sets/core/evaluator.md`, `specialties/internal-medicine/evaluator.md`, `core/generic_anchors.yaml`, `specialties/internal-medicine/domains.yaml`

## Needs from Taha

Nothing new. Display flags (`SHOW_DOMAIN_SCORES`, `SHOW_WEIGHTED_AVERAGE`, `SHOW_GLOBAL_RATING`) stay on during testing.

## Verify before coding (record answers in docs/DECISIONS.md)

- Model ID for Claude Sonnet 5.5 and the structured-output method (forced tool use or structured outputs) in the current Anthropic SDK; `cache_control` with 1-hour TTL.
- Soniox word-level timestamps and disfluencies through the plugin (Spec 13), or confirm the VAD and transcript fallback.
- `@react-pdf/renderer` behavior on iOS Safari and Android Chrome (download versus open in a new tab).

## Scope

1. **End sequence in the agent** (Spec 4.1 step 5): closing line, close the avatar, request camera aggregates (`mw.getCameraMetrics`, wait up to 5 s; empty until M5), compute delivery metrics, generate the report, send on `mw.report`, post usage including drawn and asked item IDs, end the job. If the browser has left, discard the report and record `report_undelivered`.
2. **Evaluator:** warm the evaluator cache during wind-down; parallel ITEM calls (one per asked item) returning `ItemResult`; one SYNTHESIS call returning `ScoreSheet` and `Feedback`; each validated with one repair retry; a simplified report from what validated if repair fails, with an error event.
3. **Score math in code:** weighted average renormalized over assessed domains, half-point rounding, the global-consistency rule (gap over 1 point needs a justification, otherwise one repair retry). Measured delivery and camera numbers merged by code; the model writes only observations and tips.
4. **Delivery metrics** (`matchwise_core.metrics.delivery`, Spec 13): pace, filler words per minute, long pauses, answer length, response start; both the word-timestamp path and the fallback path; typed answers skipped; accent never measured.
5. **Client report view:** summary first (2 strongest domains with quotes, 2 weakest with fixes, model answer for the weakest item), competency cards, per-question cards with the STAR check, what worked, what to change, stronger-answer outline and an expandable full sample answer, "From your CV" boxes, flags as coaching, "Your questions for the program," delivery and camera panels, practice plan, disclaimer. Domain scores, weighted average and global rating shown or hidden per the `SHOW_*` settings.
6. **PDF** with `@react-pdf/renderer`, full transcript appendix, file name `Matchwise-Report-<Specialty>-<YYYY-MM-DD>.pdf`, large Download button, `beforeunload` warning until downloaded, `POST /api/interview/{id}/report-downloaded`.
7. **Partial report** for early or error endings, labeled "Partial interview."
8. **Survey** under the report (PRD FR-51) and the same willingness-to-pay questions on the Coming Soon page (FR-52, at most once per 30 days). No free text. Pilot message with `mtnasim@illinois.edu`.

## Out of scope

Camera analysis itself (M5), the admin dashboard (M6).

## Acceptance (automated)

- Schema validation and repair for `ItemResult`, `ScoreSheet` and `Feedback`, including the simplified-report fallback.
- Score math: renormalization when a domain is `NOT_ASSESSED`, half-point rounding, consistency rule.
- Delivery metrics on synthetic timings for both paths.
- Evaluator prompt order and caching blocks; evidence quotes 30 words or fewer.
- Report rendering tests in Vitest; PDF generation smoke test.
- Report content never reaches the database or logs (extend the M3 integration test).
- The full check command passes.

## How Taha checks it

1. Finish a test interview and time the report (target: about 40 s or less).
2. Read the report: summary first, quotes that match what you said, sample answers that use only your test CV and transcript (placeholders like "[your specific example]" where details are missing).
3. Download the PDF on a laptop, an iPhone and an Android phone, and open it.
4. Try to leave before downloading: the browser warns you.
5. End an interview early: you get a partial report.

## Summary to return

As in `AGENTS.md` Section 6, plus report timing (median and worst) and token cost per report.
