# M0. Plan and scaffold

## Goal

A clean, working skeleton of the whole repository: the `uv` workspace (core, web, agent), a FastAPI app that serves a React shell, settings validation, lint, type checks, tests and the text check, all green. No product features yet.

## Read first

- `AGENTS.md` (all of it)
- `docs/PRD.md` (all of it, once)
- `docs/TECHNICAL_SPEC.md` (all of it, once; focus on Sections 1, 2, 3, 19)
- `docs/PROMPT_ARCHITECTURE.md` (all of it, once)
- `instruction-sets/README.md` and `instruction-sets/AGENTS.md`
- `docs/DECISIONS.md`

## Needs from Taha

Nothing beyond the cloned repo and the tools installed (Git, Python 3.12, `uv`, Node 24 LTS).

## Scope

1. **The plan itself.** In the ExecPlan, propose the folder layout, key modules and libraries, and any deviations from Spec 2 with reasons. Pick mypy or pyright and `make` or `poe` for the check command, and say why. Wait for approval.
2. **uv workspace** with `core/`, `web/`, `agent/` packages and a root `pyproject.toml` (Spec 2 layout). Python 3.12 pinned.
3. **FastAPI app** in `web/matchwise_web/main.py` with `GET /api/health` and `GET /api/config`. `/api/config` returns only public values: app and persona names, specialties with status (from `instruction-sets/specialties.yaml`, names and status only), styles, lengths and feature flags. Nothing else from `instruction-sets/`.
4. **Settings classes** (Pydantic settings) that validate every variable in Spec 3.1 (web) and Spec 3.2 (agent). A missing required variable fails at startup with a clear message naming it. `MOCK_MODE=true` relaxes the LiveKit and LLM keys for UI work.
5. **`.env.example`** with every variable from Spec 3.1 and 3.2, grouped and commented, placeholder values only.
6. **React app shell** in `client/` (Vite, TypeScript strict, Tailwind, React Router) with placeholder routes for the pages in Spec 6.4.
7. **FastAPI serves `client/dist`** for non-API routes.
8. **`.replit`** that builds the client and runs the web API (Spec 19.2), binding `0.0.0.0:$PORT`.
9. **Agent package** with an importable entrypoint stub and `agent/Dockerfile` that copies `core/` and `instruction-sets/` (Spec 2, 19.3). No LiveKit logic yet.
10. **Tooling:** Ruff (lint and format), the chosen type checker, ESLint, Prettier, pytest, Vitest.
11. **`scripts/check_text.py`:** scans tracked text files (`.md`, `.py`, `.ts`, `.tsx`, `.yaml`, `.yml`, `.json`, `.toml`, `.html`, `.css`) for the em dash character U+2014 and exits non-zero with file and line. It must allow the escaped form `\u2014` used as a regex inside `instruction-sets/core/blocked_phrases.yaml`, and skip `node_modules`, `.venv` and `dist`.
12. **One check command** that runs Python lint, format check, types, pytest, front-end lint, Prettier check, `tsc --noEmit`, Vitest, client build and `check_text.py`.
13. **`README.md`** (setup and commands so far) and the **Commands** section of `AGENTS.md`, filled in.
14. **`docs/DECISIONS.md`:** add the M0 decisions.

## Out of scope

LiveKit, LLM calls, the database, any product pages beyond placeholders.

## Acceptance (automated)

- The check command passes on a fresh clone after the install commands.
- `uv run uvicorn matchwise_web.main:app` (or the documented command) serves the React shell at `/` and JSON at `/api/health`.
- A test proves startup fails with a message naming the variable when a required setting is missing.
- A test proves `/api/config` contains no text from `questions.yaml`, `domains.yaml` or any `.md` file in `instruction-sets/`.
- `check_text.py` fails on a temporary file containing U+2014 and passes on the repo.

## How Taha checks it

1. Run the install commands and the check command from `AGENTS.md` Section 5. Everything is green.
2. Start the web API, open `http://localhost:5000` and see the shell; open `/api/health`.
3. Remove one required variable from `.env` and confirm the error names it.

## Summary to return

As in `AGENTS.md` Section 6, plus the final layout tree and the exact install and run commands.
