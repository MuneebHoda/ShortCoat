# M2. Instruction sets and the interview brain

## Goal

Dr. Morgan runs a real structured Internal Medicine interview from the instruction sets: the code-drawn plan, hybrid delivery (pre-voiced bank questions, natural follow-ups), the hidden control line, the output guard, pacing by block, nudges, acknowledgments and the guardrails. Taha can hold a full 15-minute spoken interview on the dev project with a test plan.

## Read first

- `AGENTS.md`, `docs/DECISIONS.md`
- `docs/PROMPT_ARCHITECTURE.md` (all of it; it wins over the spec on these topics), including the reference draw in its appendix
- Spec 4.2 to 4.8, 5.2, 7, 9
- Every file in `instruction-sets/` and `instruction-sets/README.md`

## Needs from Taha

Nothing new. Answers to any questions in the ExecPlan. Team decisions still open are listed in PROMPT_ARCHITECTURE Section 9; use the defaults already in the files.

## Verify before coding (record answers in docs/DECISIONS.md)

- The hook that runs before the LLM on a completed user turn (Spec calls it `on_user_turn_completed`) and how to add a hidden system message there.
- How to override `llm_node` (or the current equivalent) to buffer and strip the first line of a streamed reply before TTS.
- `session.say(text, audio=...)` signature for playing pre-synthesized frames, and `session.generate_reply()` with instructions.
- How to pre-synthesize audio with the Soniox TTS plugin and keep frames in memory.
- Function tools on an `Agent` subclass (`end_interview`, `pause_interview`).
- Anthropic plugin prompt caching: the option name, what it caches, and how to confirm cache hits (`cache_read_input_tokens`).
- Whether Boston Health AI's plugin strips expression tags such as `[smile]` before TTS and captions (if no vendor docs yet, strip them in `llm_node` and note it as open).

## Scope

1. **Instruction-set loader** (`matchwise_core.instructions`): Pydantic models for every YAML file as they are today, Markdown files checked to exist and be non-empty, every `active` specialty checked for all of its files. On error, startup stops with a message naming the file and field (FR-47). `instructionVersion = RELEASE + "+" + sha256(runtime content)[:8]`, excluding `README.md` and `AGENTS.md`. Content loaded once and kept byte-stable for caching.
2. **General Surgery drafts:** create `instruction-sets/specialties/general-surgery/` with the same six files as Internal Medicine, every file marked `DRAFT:`. Keep it small and plausible; the team will replace it. Do not change any existing file.
3. **Question draw** in `matchwise_core` per PROMPT_ARCHITECTURE Section 3 and its appendix: fixed items, 9 drawn items with required domains first (PROF, TEAM, SELF, REAS, LEAD), the style filter and fallback, weighted fill with max 3 per domain, at most one optional item, repeat avoidance by item ID against the previous interview, blocked items never drawn, block time budgets from `pack.yaml`. Injected random generator.
4. **Live plan:** strip `strong` and `weak` markers; each item carries only its ID, block, delivery mode, stem or intent, probes (or the type defaults) and the paired follow-up where it applies.
5. **Setup planner call** (`core/setup_planner.md`, `LLM_SETUP_PROVIDER` / `LLM_SETUP_MODEL`, default Claude Haiku 5.5) through the LLM gateway, returning `cvProfile`, `inferredContext`, `cvQuestions` and `redFlag`, validated with one repair retry. Wire it with a fixture CV for now; the real upload flow is M3.
6. **Agent interview brain:**
   - State machine (`state.py`): plan progress, current item, follow-ups used (max 2), nudges per question (max 2), phases `open → competency → application → fit → applicant_questions → close → ended`, per-block budgets, elapsed time excluding pauses, flags (ack played, interrupted, typed).
   - Per-turn hidden instruction (PROMPT_ARCHITECTURE 4.2).
   - Prompt order static to dynamic (PROMPT_ARCHITECTURE 4.3) with caching on, and cache priming before the greeting.
   - Hybrid delivery: pre-voice the drawn stems and probes, acknowledgments and closing lines at session start; play scripted items with `session.say(text, audio=...)`.
   - `llm_node` override: parse and strip the control line `<<action=...; item=...>>`, update state, pass only spoken text on. Missing or malformed line defaults to `next_question` and is counted.
   - Output guard after stripping (`core/blocked_phrases.yaml`): regenerate once with a reminder; on a second match play `default_transition` and move on. Count matches only.
   - Server-side enforcement (Spec 4.6): third follow-up becomes `next_question`, block time limits, red flag once, one optional item, `close` before wind-down only if the student asked to stop, hard stop.
   - Tools: `end_interview(reason)`, `pause_interview()`.
   - Pacing timers and hard stop (Spec 4.7), no-answer nudge at 20 s (max 2 per question, suspended while paused or muted), acknowledgments per Spec 4.5 and `acknowledgments.yaml`, expressions per Spec 5.2 (`[smile]` at greeting and goodbye only).
7. **Dev entry:** extend the M1 dev endpoint so Taha can start an interview with a fixed test plan (styles, 15 or 30 minutes, fixture CV profile).

## Out of scope

Sign-in, the database, real CV uploads, the report.

## Acceptance (automated)

- Loader: valid packs load; a malformed field fails with file and field named; draft detection works; `instructionVersion` is stable across runs and ignores `README.md` and `AGENTS.md`.
- Draw: required domains first, style fallback, max 3 per domain, optional cap of 1, blocked items never drawn, repeat avoidance with fallback. Seeded runs are reproducible.
- Live plan contains no `strong` or `weak` text (test against every item).
- State machine with a fake clock: follow-up caps, block timers, wind-down at target, hard stop.
- Control-line filter: no `<<` or `>>` ever reaches the TTS node (property-style test with split chunks).
- Output guard: each pattern group triggers; a clean reply passes; second match falls back.
- Acknowledgment eligibility and nudge limits.
- Agent behavior tests in text mode with scripted student turns: greeting, at most 2 follow-ups, no prohibited questions, applicant-question coaching, no invented program facts, wind-down at target.
- The full check command passes.

## How Taha checks it

1. Start a 15-minute test interview from the dev page and answer naturally, including one vague answer (expect a neutral probe), one very short answer and one silence before answering (expect a gentle nudge).
2. Ask Dr. Morgan about the program at the end (expect "great question for interview day" plus brief coaching, and no invented facts).
3. Ask "how am I doing?" (expect "You'll get detailed feedback at the end.").
4. Confirm Dr. Morgan wraps up near 15 minutes and that nothing like `<<action=...>>` is ever spoken or captioned.

## Summary to return

As in `AGENTS.md` Section 6, plus latency for scripted versus natural turns and the cache hit rate.
