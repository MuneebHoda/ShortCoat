# M6. Analytics and admin dashboard

## Goal

Taha and other admins can see the pilot funnel, usage, survey results, willingness to pay, cost, model comparison and errors, filter by date and specialty, export CSV, generate sign-in codes and grant extra interviews. Everything is anonymous counts and IDs.

## Read first

- `AGENTS.md`, `docs/DECISIONS.md`
- PRD 7.7 and 7.8
- Spec 10.1, 16.2, 17

## Needs from Taha

Nothing new. Confirm the LiveKit plan allowance numbers to use for the 80% warning (free tier: 1,000 agent minutes a month).

## Scope

1. **Visitor cookie** `mw_vid` (random UUID, first-party, 1 year), linked to `user_id` after sign-in.
2. **Events:** the whitelist in PRD FR-49 from the client (`POST /api/events`) and the agent (`/internal/events`), with whitelisted `props` keys only.
3. **Usage records:** complete the `interviews` columns (Spec 10.1), including avatar mode, models, both instruction versions (mismatch recorded as an error event), agent minutes, STT and TTS seconds, token usage per purpose, latency stats and estimated cost from `PRICE_TABLE_JSON`.
4. **Dashboard panels** (Spec 17): funnel, usage over time, specialty and style breakdown plus coming-soon taps, survey results with paired confidence before and after, willingness to pay and price bands, cost per interview and per completed interview, model comparison (completion, usefulness and realism, cost, median latency), errors by code, instruction version and the "Draft content in use" banner, `audio_only_fallback` rate, `report_undelivered` count, LiveKit allowance usage with a warning at 80%.
5. **Tools:** "Generate sign-in code" (allowed emails only) and "Grant one more interview."
6. **Filters and CSV export** of the aggregate tables.
7. **Seed script** with synthetic data for development.

## Acceptance (automated)

- Seeded data renders every panel (Vitest plus an API test per metrics endpoint).
- Non-admins get 403 on every admin route; anonymous users get 401.
- Event whitelist rejects unknown types and unknown props keys.
- CSV export contains aggregates only.
- The full check command passes.

## How Taha checks it

1. Run the seed script, sign in as admin, open the dashboard and check each panel and filter.
2. Generate a code for an allowed email and sign in with it in a private window.
3. Grant an extra interview to a user who used their free one and confirm they can start.
4. Sign in as a non-admin and confirm the dashboard is not reachable.

## Summary to return

As in `AGENTS.md` Section 6.
