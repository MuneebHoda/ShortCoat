# AGENTS.md: instruction-sets/ (read-only content)

Everything in this folder is the team's confidential interview content: the interviewer and evaluator instructions, the question bank, the rubric and the fixed lines. It is server-side only (root AGENTS.md, rule 3).

- **Do not edit, reformat, re-indent, re-quote or "fix" any existing file here.** That includes YAML style, comments, wording and IDs. Item IDs are logged per interview and repeat avoidance depends on them.
- **Allowed additions** are `specialties/general-surgery/` draft files in M2, in the same format as `specialties/internal-medicine/`, with every file clearly marked `DRAFT:` (header comment or `source`).
- **Approved #140 exception:** add only `core/director_v2.md` and `core/voice_v2.md` using the exact owner-approved v2 wording. Taha's approval of the text, placement, this policy exception and existing loader/hash support was relayed by Muneeb in chat on 2026-11-20. Existing faculty content remains byte for byte unchanged. Load and hash both files through the existing instruction loader; do not create a parallel registry or wire them into v1. Later edits still require separate owner approval.
- **Bump `RELEASE` only when Taha asks.**
- **If something looks wrong or missing** (a schema mismatch, a typo, a rule that conflicts with the docs), do not change the file. Write it in the current ExecPlan under Questions for Taha, and adapt the loader or code around it only if Taha agrees.
- **Loader:** this `AGENTS.md` and `README.md` are not runtime content. Exclude both when computing the instruction content hash (`instructionVersion`, Spec 9.5) and when validating files.
- **Never** import these files into `client/`, return them from an API, send them on a data topic, or log their text.
