# M7. Hardening and production

## Goal

Matchwise is secure, documented and deployed: the web API on a Replit Reserved VM, the agent on the production LiveKit project with observability off, and a complete avatar interview with report and PDF working on a laptop and a phone against production.

## Read first

- `AGENTS.md`, `docs/DECISIONS.md`
- Spec 10.3, 16, 18, 19, 20
- `docs/BOSTON_HEALTH_AI_INTEGRATION.md`

## Needs from Taha

- The production LiveKit project (`matchwise-prod`) with observability off, its keys, and approval for every production deploy.
- Replit access for a Reserved VM (single instance), PostgreSQL and Secrets.
- Vendor data-retention answers and the final privacy-notice wording, or a decision to launch the soft test with the provisional wording.
- The team's final Internal Medicine and General Surgery instruction sets, if ready (General Surgery may stay draft for a soft launch; the dashboard banner will show it).

## Verify before coding (record answers in docs/DECISIONS.md)

- How to turn off recording and observability per project and per session on LiveKit Cloud (Spec 10.3).
- Replit Reserved VM deployment settings for a FastAPI app with a built client, and private GitHub import.
- Current LiveKit Cloud plan limits (concurrent sessions, agent minutes) to match `MAX_CONCURRENT_INTERVIEWS`.

## Scope

1. **Security** (Spec 16.1): CSP (our origin, the LiveKit project's WebSocket and TURN endpoints, self-hosted MediaPipe), rate limits on sign-in, CV parse and interview start, body limits, same-origin only, redacting loggers, and a log-scan test with sample CV and transcript strings across web and agent.
2. **Docs:**
   - `docs/QA_CHECKLIST.md` (Spec 18 manual QA list).
   - `docs/BOSTON_HEALTH_AI_INTEGRATION.md` brought up to date.
   - `docs/DECISIONS.md` complete.
3. **`README.md`:** local setup, every environment variable, mock mode and audio-only mode, how to replace instruction sets and bump `RELEASE`, codes and grants, deploying the agent to `matchwise-prod` with the `lk` CLI, Replit import with PostgreSQL, Secrets and a single-instance Reserved VM, and keeping web and agent deployments in step (`instructionVersion`).
4. **Production checks:** observability off in `matchwise-prod`; `MAX_CONCURRENT_INTERVIEWS` matches the plan; no dev-only routes reachable; `.env.example` complete.
5. **Deploy** (with Taha's approval at each step) and run a full interview on production.

## Acceptance (automated)

- Log-scan test passes for web and agent.
- CSP and rate-limit tests.
- A test that dev-only routes are absent when the production flag is set.
- The full check command passes.

## How Taha checks it

1. Work through `docs/QA_CHECKLIST.md` on the device matrix (iPhone Safari, Android Chrome, iPad Safari, macOS Safari and Chrome, Windows Chrome, Edge and Firefox).
2. Run full 15- and 30-minute interviews on production with the avatar; check the report, the PDF and the dashboard.
3. Confirm in the LiveKit Cloud console that observability is off for production.
4. Ask a colleague to redeploy from the README alone, or walk through it yourself on a fresh clone.

## Final report to Taha

What is done; what is still open (Boston Health AI items, NCSA, vendor retention); measured latencies; cost per interview from usage records; data used per interview on a phone.
