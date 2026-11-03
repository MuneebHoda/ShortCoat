# Codex milestone tasks

Matchwise is built in eight milestones. Run each one in its **own Codex thread**, in order. Each task file says what to build, what Taha needs to have ready, how to verify, and how Taha checks it by hand.

| Milestone | File | Needs from Taha first |
|---|---|---|
| M0 Plan and scaffold | `M0-plan-and-scaffold.md` | Repo cloned, tools installed |
| M1 End-to-end skeleton | `M1-end-to-end-skeleton.md` | LiveKit dev keys, Soniox key, Anthropic key in `.env`; `lk cloud auth` done |
| M2 Interview brain | `M2-interview-brain.md` | Nothing new |
| M3 Platform | `M3-platform.md` | Made-up test CVs; own email in the allowed and admin lists |
| M4 Report, PDF and survey | `M4-report-pdf-survey.md` | Nothing new |
| M5 Camera presence | `M5-camera-presence.md` | A laptop and a phone with cameras |
| M6 Analytics and admin | `M6-analytics-admin.md` | Nothing new |
| M7 Hardening and production | `M7-hardening-production.md` | Production LiveKit project, Replit Reserved VM, vendor answers |

The Boston Health AI avatar is wired in whenever the plugin and key arrive (see M1, "Avatar"). Until then everything runs audio-only.

## Prompt to start a milestone

Replace `M1` and the file name.

```
Start milestone M1 (End-to-end skeleton).

1. Read AGENTS.md, .agent/PLANS.md and docs/codex-tasks/M1-end-to-end-skeleton.md in full, then every doc the task file lists under "Read first".
2. Write the ExecPlan at .agent/plans/M1-end-to-end-skeleton.md, following .agent/PLANS.md exactly. List any deviations from the docs with reasons, and your questions for me with a proposed default for each.
3. Stop. Do not change code until I approve the plan.
```

## Prompt to approve and implement

```
Approved (with these answers: ...). Implement the ExecPlan at .agent/plans/M1-end-to-end-skeleton.md.
Keep Progress, Surprises and Discoveries, and the Decision Log current as you go. Run the full check command after each step that changes code. When every acceptance item passes, commit on branch m1-end-to-end-skeleton and give me the milestone summary described in AGENTS.md Section 6.
```

## Prompt to resume in a new thread

```
Resume the ExecPlan at .agent/plans/M2-interview-brain.md. Read AGENTS.md and the plan in full, check the repo state against the plan's Progress section, then continue from the first unfinished item.
```

## Prompt to review before merging

Use `/review` against `main`, or:

```
Review the changes on this branch against main. Check every hard rule in AGENTS.md Section 3, every acceptance item in docs/codex-tasks/M1-end-to-end-skeleton.md, and look for bugs, missing tests and any content that could be stored or logged. List findings by severity. Do not change code yet.
```
