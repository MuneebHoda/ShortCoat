# Matchwise: Prompt Architecture and Latency Plan

**Version:** 1.0 (Internal Medicine playbook)
**Last updated:** November 3, 2026 (one variable name aligned with the spec; see `DECISIONS.md`)
**Read with:** `TECHNICAL_SPEC.md` v2.0 (Sections 4, 7, 9, 15). Where they differ, this document wins for prompts, question selection and scoring.

**Source content:** *IM Residency Interview: Faculty Rater Playbook* (about 7,000 words, roughly 10,000 tokens). It has been converted into `instruction-sets/core/` (rules shared by all specialties) and `instruction-sets/specialties/internal-medicine/`.

**Confidentiality:** instruction sets, the question bank and the rubric are **server-side only**. They are never sent to the browser, included in the client bundle, returned by an API or shown to students. Students see only the questions they are asked and their own feedback.

---

## 1. The idea in one paragraph

No model ever reads the whole playbook. The playbook is split by who needs what:

- **Code** handles question selection, timing and score math.
- The **live interviewer** (fast model) gets a short, cached script plus only the questions chosen for this interview.
- A **setup planner** reads the CV and personal statement once, before the interview starts.
- A separate **evaluator** (stronger model) gets the full rubric only once, after the interview, together with the transcript, the full CV and the personal statement.

## 2. Who reads what

| Step | Model | Reads | Approx. size | Runs |
|---|---|---|---|---|
| Setup planner | Claude Haiku 5.5 (`LLM_SETUP_MODEL`) | `core/setup_planner.md`, `core/cv_question_templates.yaml`, CV text, personal statement, applicant type, program type, program notes | about 2,500 tokens of instructions plus the documents | Once, during setup |
| Question selection | **Code** | `pack.yaml`, `questions.yaml`, `core/optional_items.yaml`, `core/fit_bank.yaml`, the user's last drawn item IDs | n/a | Once, on "Start interview" |
| Live interviewer | Claude Haiku 5.5 (`LLM_LIVE_MODEL`) | **Block 1:** `core/interviewer.md` + IM `interviewer.md` (cached). **Block 2:** the session plan (cached). **Block 3:** the conversation. **Block 4:** the per-turn note | Block 1 about 2,000 tokens; Block 2 about 1,500 to 2,000; conversation grows to about 8,000 by minute 30 | Every turn |
| Output guard | **Code** | `core/blocked_phrases.yaml` | n/a | Every reply, before speech |
| Evaluator, ITEM mode | Claude Sonnet 5.5 (`LLM_REPORT_MODEL`) | `core/evaluator.md` + IM `evaluator.md` + `core/generic_anchors.yaml` + IM `domains.yaml` (cached), then one item's rubric markers, its transcript segment, the full CV and the personal statement | about 3,300 tokens static plus about 3,000 per item | Once per asked item, in parallel, at the end |
| Evaluator, SYNTHESIS mode | Claude Sonnet 5.5 | Same static block, then all item results, the full transcript, CV, personal statement, program notes, and delivery and camera numbers | about 3,300 static plus about 12,000 | Once, at the end |
| Score math | **Code** | `domains.yaml` | n/a | After synthesis |

The live interviewer never sees the strong and weak answer markers, the anchors or the weights. Those stay with the evaluator. This keeps the live prompt small and the rubric out of the conversation.

## 3. Building the interview plan (code)

Built on "Start interview," while the device check finishes.

1. **Fixed items** (always asked, phrased naturally):
   - Opener `COMM-1` ("Tell me about yourself").
   - Fit block `FIT-1` (why internal medicine) and `FIT-2` (why this program). `FIT-2` uses the `fit_bank.yaml` variants; with no program notes it becomes "What are you looking for in a program?"
   - `FIT-3` only if fit-block time remains.
   - `FIT-4` ("What questions do you have for me?") at the end.
2. **Random draw of 9** (asked word for word):
   1. **Required domains first,** in this order: PROF, TEAM, SELF, REAS, LEAD. One each, random within the domain.
   2. **Style filter:** the student's styles map to item types (traditional = G, behavioral = B, situational/ethics = S). If a required domain has no item of the chosen types, draw any type for that domain.
   3. **Fill** the remaining slots across COMM, PROF, TEAM, SELF, REAS and LEAD, weighted by domain weight, with at most 3 per domain. Chosen styles are preferred; other types are used only when no chosen-style item remains.
   4. **Optional slot:** with probability 0.5 (PROPOSED), the 9th slot is one optional item from `core/optional_items.yaml` (rapport, hidden information, perspective or healthcare system). Never more than one per interview. Blocked items are never drawn.
   5. **Repeat avoidance:** exclude item IDs drawn in the user's previous interview. If a domain runs out, allow repeats there.
   6. **Logging:** store the drawn item IDs on the interview record, linked to the hashed user ID. IDs only, no content.
3. **Application block** (from the setup planner):
   - 2 or 3 CV and personal-statement questions.
   - For IMG applicants with U.S. clinical experience, one of them is a U.S.-experience verification question.
   - At most one red-flag question, asked once in neutral wording.
4. **Ordering and time budgets** (from `pack.yaml`):

   | Target length | Open | Competency | Application | Fit | Applicant questions | Close |
   |---|---|---|---|---|---|---|
   | 30 min | 3 | 13 | 6 | 3 | 3 | 2 |
   | 15 min | 2 | 6 | 3 | 2 | 2 | |

   The competency block works through the 9 in priority order, so required domains come first. When the block's time is used, the interviewer moves on and unasked items are logged as `not_asked`. A 30-minute interview typically reaches 5 or 6 of the 9; a 15-minute interview reaches 2 or 3.
5. **Live plan:** the agent gets the plan with the strong and weak markers removed. Each item carries only:
   - its ID and block;
   - its delivery mode;
   - the stem (scripted items) or intent and suggested wording (natural items);
   - its probes (item probes, or the type defaults from `pack.yaml`);
   - for G items, the behavioral partner from `paired_followups` if the domain matches.

A reference implementation of the draw (tested on the IM bank) is in the appendix.

## 4. Live turns: hybrid delivery

### 4.1 What's scripted and what's natural

| Content | Delivery | How |
|---|---|---|
| The 9 drawn bank questions and their probes | **Scripted** | Pre-voiced at interview start with Soniox TTS (about 9 stems and about 15 to 20 probes) and kept in memory. Played instantly with `session.say(text, audio=...)` |
| Acknowledgments, hard-stop closing, pause and resume lines | **Scripted** | Pre-voiced from `acknowledgments.yaml` and `closing_lines.yaml` |
| Opener, why IM, why this program, applicant questions, CV and red-flag questions, transitions, replies to the student | **Natural** | Spoken by the live model in its own words |

### 4.2 Turn loop

1. LiveKit's turn detector decides the student has finished.
2. Code updates the interview state and sends a short per-turn note:
   - current item and next item;
   - follow-ups left (max 2);
   - minutes left in the block;
   - flags: acknowledgment just played, interrupted, typed.
3. An acknowledgment is played occasionally (Spec 4.5).
4. The live model replies, starting with a control line (`core/interviewer.md`):
   - `<<action=next_question; item=PROF-2>>` with an optional short transition: code plays the pre-voiced PROF-2 stem.
   - `<<action=probe; item=PROF-2; probe=1>>`: code plays pre-voiced probe 1.
   - `<<action=follow_up; item=FIT-1>>` + text: spoken via TTS (natural items, or generic neutral probes).
   - Other actions as listed in `core/interviewer.md`.
5. `llm_node` strips the control line, then the **output guard** checks the spoken text against `blocked_phrases.yaml`. On a match, regenerate once with a reminder. On a second match, play `default_transition` and move to the next item. Matches are counted only.
6. Code enforces the rules regardless of the model:
   - a third follow-up becomes `next_question`;
   - block time limits;
   - hard stop;
   - a red flag is asked at most once;
   - at most one optional item.

### 4.3 Live prompt blocks (cache order)

| Block | Content | Cache |
|---|---|---|
| 1 | `core/interviewer.md` + IM `interviewer.md` | 1-hour TTL, shared by every IM interview |
| 2 | Session plan: persona name, length and block budgets, applicant type, program type, `<program_notes>`, `<applicant_cv>` (the planner's short profile), `<personal_statement>` highlights, inferred context, and the plan items | Cached for the session (5-minute TTL, refreshed every turn) |
| 3 | Conversation so far | Automatic or last breakpoint |
| 4 | Per-turn note | Not cached |

## 5. End-of-interview evaluation (all at the end)

1. **Warm the cache.** During wind-down, send one tiny request containing only the evaluator static block, so the cache is already written when scoring starts.
2. **ITEM calls in parallel.** One per asked item, each returning an `ItemResult`:
   - domain evidence and scores (half-points, or `NOT_ASSESSED`);
   - item score;
   - STAR check;
   - answer summary;
   - what worked and what to change;
   - stronger-answer outline and full sample answer;
   - CV opportunities;
   - flags.
3. **SYNTHESIS call.** Takes all item results plus the full transcript and returns:
   - the score sheet: domain scores with 1 or 2 evidence quotes each, items asked, the global rating with justification if needed, and flags;
   - the feedback: summary (2 strongest and 2 weakest domains, model answer for the weakest item), applicant-question coaching, delivery and camera comments, flags as coaching, and three things to practice.
4. **Score math in code:**
   - weighted average renormalized over assessed domains;
   - rounding to half-points;
   - the global-consistency rule (a gap over 1 point needs a justification, otherwise one repair retry).
5. **Display flags** (app config): domain scores, weighted average and global rating are all on for testing. Decide what students see later.
6. Send the report to the browser, render it, make the PDF, then discard everything.

**Expected time:** about 20 to 40 seconds after the interview ends. The item calls run in parallel, and the synthesis call is the longest single step.

**Inputs that stay in memory only:** the full CV text and personal statement are kept in the agent's memory for the session and passed to the evaluator (PRD decision), then discarded.

## 6. Latency plan

| # | Technique | Effect |
|---|---|---|
| 1 | The live model never sees the playbook, only about 2,000 static tokens plus the session plan | Less to read per turn |
| 2 | Prompt caching: static and session blocks cached, conversation cached incrementally | Cached input is billed at a fraction of the normal rate and is faster to process. Check `cache_read_input_tokens` in logs |
| 3 | Prime the cache before the greeting (a tiny request with blocks 1 and 2 during the device check) | The first turn is as fast as later ones |
| 4 | Haiku 5.5 with reasoning off, replies capped at 1 to 3 sentences (about 120 output tokens) | Fast first token, short TTS |
| 5 | Hybrid delivery: pre-voiced bank questions and probes | Moving to the next bank question plays instantly, with no LLM speech and no TTS wait |
| 6 | All preparation done before the greeting: CV and personal-statement reading, CV questions, red flag, draw, pre-voicing | Nothing heavy happens mid-interview |
| 7 | LiveKit preemptive generation (`max_speech_duration` raised for long answers) and sentence-by-sentence TTS streaming | The reply starts while the student is finishing |
| 8 | The output guard is a local regex, not an LLM call | Safety at no added latency |
| 9 | Agent pre-warm: load instruction sets, VAD and turn detector at worker start. Agent region US East | No cold work per interview |
| 10 | Measure per turn: end of speech to first audio, LLM first token, TTS first audio, cache hit rate | Find and fix the slowest step |

**Targets:**

- Scripted next question: under 1 second after the turn ends.
- Natural reply: median 1.5 seconds or less.
- Report: 20 to 40 seconds.

## 7. Schemas (summary)

```
ItemResult:  itemId, itemScore (1 to 5 in 0.5 steps, or null if unscored),
             domainEvidence: [{ domain, score | NOT_ASSESSED, quotes[] }],
             star? { situationTask, action, result, reflection, iStatements, oneExample },   # B items
             answerSummary, whatWorked[], whatToChange[], strongerAnswerOutline[], sampleAnswer,
             cvOpportunities: [{ source: cv | personal_statement, ref, howToUse }],
             flags: [{ type: credibility | professionalism | safety, quote, coaching }]

ScoreSheet:  domains: [{ id, score | NOT_ASSESSED, quotes[1..2], itemsAsked[] }],
             global: { score, label, justification? },
             weightedAverage (computed by code), flags[]

Feedback:    summary: { strongest[2] { domain, quote, why }, weakest[2] { domain, fix },
                        modelAnswer { itemId, answer } },
             items[] (from ItemResults), applicantQuestions[] { question, strength, why, betterAlternative? },
             delivery[] { metric, observation, tip }, cameraPresence[]?, flagsCoaching[], practiceNext[3],
             transcriptionCaveat?
```

## 8. Decisions captured (October 29, 2026)

- **Random draw:** 9 items, asked as time allows; required domains first; repeats avoided only for the random draw (by item ID).
- **Fixed every interview:** tell me about yourself, why IM, why this program, questions for me. All phrased naturally.
- **CV questions:** 2 or 3, on top of the 9.
- **Red flag:** asked once, in neutral wording.
- **Applicant type:** US MD, US DO or IMG in setup.
- **Program type:** in setup. Everything else (tracks, region, mission) is inferred from the CV and personal statement.
- **Optional items:** all four categories allowed, at most 1 per interview.
- **Scoring display:** half-points. Domain scores and global rating shown during testing; the weighted average is available behind a flag.
- **Flags:** shown as coaching.
- **Role:** Dr. Morgan plays core faculty.
- **Uploads:** CV plus an optional personal statement. The evaluator gets the full CV text.
- **Feedback:** summary first, then full detail.
- **Scoring:** all at the end, with parallel calls.
- **Confidentiality:** the packs are never shared with students.

## 9. Open items for the team

1. Program-type weight adjustments: the playbook gives the direction but no numbers (`pack.yaml`, TODO).
2. Optional-item probability and category weights (`optional_items.yaml`, PROPOSED).
3. Two items set to `blocked` for the practice tool: COMM-5 (3 to 5 minutes is too long; a 2-minute version is OPT-RAP-1) and TEAM-5 (near-duplicate of TEAM-2). Unblock if you prefer.
4. The IMG verification item about differences between the U.S. system and the home country was reworded to "where you trained before," to stay clear of national-origin questions. Confirm.
5. The General Surgery playbook, to replace the drafts.

---

## Appendix: reference question draw (Python, tested on the IM bank)

```python
def draw_items(pack, bank, optional, weights, styles, last_ids, rng):
    rd = pack["random_draw"]
    types = {rd["styles_filter"][s] for s in styles}
    eligible = [q for q in bank if not q.get("fixed") and q.get("status") != "blocked"
                and q["id"] not in rd["exclude_ids"]]
    def pool(domain, used, allow_repeat=False, any_type=False):
        return [q for q in eligible if q["domain"] == domain and q["id"] not in used
                and (any_type or q["type"] in types) and (allow_repeat or q["id"] not in last_ids)]
    chosen, used = [], set()
    for dom in rd["required_domains"]:                                   # PROF, TEAM, SELF, REAS, LEAD
        for kw in ({}, {"any_type": True}, {"any_type": True, "allow_repeat": True}):
            c = pool(dom, used, **kw)
            if c:
                q = rng.choice(c); chosen.append(q); used.add(q["id"]); break
    slots = rd["count"] - len(chosen)
    use_optional = rng.random() < optional["selection"]["probability_included"]
    if use_optional:
        slots -= 1
    per_domain = {d: sum(q["domain"] == d for q in chosen) for d in weights}
    fill_domains = ["COMM", "PROF", "TEAM", "SELF", "REAS", "LEAD"]
    while slots > 0:
        open_doms = [d for d in fill_domains if per_domain[d] < rd["fill"]["max_per_domain"]]
        doms = [d for d in open_doms if pool(d, used)]                   # prefer chosen styles
        any_type = not doms
        if any_type:
            doms = [d for d in open_doms if pool(d, used, any_type=True)]
        if not doms:
            break
        d = rng.choices(doms, weights=[weights[x] for x in doms])[0]
        q = rng.choice(pool(d, used, any_type=any_type))
        chosen.append(q); used.add(q["id"]); per_domain[d] += 1; slots -= 1
    if use_optional:
        cats = optional["selection"]["category_weights"]
        cat = rng.choices(list(cats), weights=list(cats.values()))[0]
        c = [o for o in optional["items"] if o["category"] == cat
             and o.get("status") != "blocked" and o["id"] not in last_ids]
        chosen.append(rng.choice(c))
    return [q["id"] for q in chosen]      # priority order: required domains, fills, optional last
```
