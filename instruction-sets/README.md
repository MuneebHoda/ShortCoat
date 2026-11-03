# Matchwise instruction sets

**CONFIDENTIAL.** These files are the interviewer's script, the question bank and the scoring rubric. They are server-side only:

- Never ship them to the browser or include them in the client bundle.
- Never return them from any API.
- Never show them to students.

Students see only the questions they are asked and their own feedback.

Source for the Internal Medicine content: *IM Residency Interview: Faculty Rater Playbook* (Matchwise team, October 2026). Generic rater rules, guardrails and CV-question templates from the playbook live in `core/`, so other specialties reuse them.

## How the files are used at runtime

| File | Read by | When | In the live prompt? |
|---|---|---|---|
| `core/interviewer.md` + `specialties/<id>/interviewer.md` | Live interviewer model | Every turn (cached) | Yes, static block |
| `specialties/<id>/questions.yaml`, `core/optional_items.yaml`, `core/fit_bank.yaml` | **Code** (question selection) | Interview start | Only the selected items, inside the session plan |
| `specialties/<id>/pack.yaml` | **Code** | Interview start | No (time budgets, selection rule, default probes) |
| `core/setup_planner.md`, `core/cv_question_templates.yaml` | Setup model | Once, during setup | No (setup call only) |
| `core/evaluator.md` + `specialties/<id>/evaluator.md` + `core/generic_anchors.yaml` + `specialties/<id>/domains.yaml` | Report model | Once, after the interview (cached across the parallel report calls) | No |
| `core/blocked_phrases.yaml` | **Code** (output guard) | Every interviewer reply, before speech | No |
| `core/acknowledgments.yaml`, `core/closing_lines.yaml` | **Code** (pre-voiced audio) | Interview start | No |
| `specialties/<id>/vocabulary.yaml` | **Code** (speech-to-text context) | Interview start | No |

## Editing rules

- Keep IDs stable. Item IDs are logged per interview, and repeat avoidance depends on them.
- After any edit, bump `RELEASE`. Then redeploy the web app and the agent together, so both report the same `instructionVersion`.
- Items whose `status` is `blocked` are never drawn.
- Anything marked `PROPOSED` or `TODO` needs a team decision before the pilot.
- No em dashes in any text the interviewer may speak or the report may show.
