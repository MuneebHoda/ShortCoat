# AGENTS.md: instruction-sets/ (read-only content)

Everything in this folder is the team's confidential interview content: the interviewer and evaluator instructions, the question bank, the rubric and the fixed lines. It is server-side only (root AGENTS.md, rule 3).

- **Do not edit, reformat, re-indent, re-quote or "fix" any existing file here.** That includes YAML style, comments, wording and IDs. Item IDs are logged per interview and repeat avoidance depends on them.
- **The only allowed change** is adding `specialties/general-surgery/` draft files in M2, in the same format as `specialties/internal-medicine/`, with every file clearly marked `DRAFT:` (header comment or `source`).
- **Bump `RELEASE` only when Taha asks.**
- **If something looks wrong or missing** (a schema mismatch, a typo, a rule that conflicts with the docs), do not change the file. Write it in the current ExecPlan under Questions for Taha, and adapt the loader or code around it only if Taha agrees.
- **Loader:** this `AGENTS.md` and `README.md` are not runtime content. Exclude both when computing the instruction content hash (`instructionVersion`, Spec 9.5) and when validating files.
- **Never** import these files into `client/`, return them from an API, send them on a data topic, or log their text.
