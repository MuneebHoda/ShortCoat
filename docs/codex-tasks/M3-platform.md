# M3. Platform: database, sign-in, allowance, setup, CV and hand-off

## Goal

The full student path works on the dev project: sign in with an email and personal code, see the privacy notice, pass the allowance check, complete setup (including CV and personal statement), review the CV profile, run the device check and start a real interview that the agent receives through the one-time context ticket. Nothing private is written anywhere.

## Read first

- `AGENTS.md`, `docs/DECISIONS.md`
- PRD Sections 6 and 7.1 to 7.4
- Spec 4.1, 4.8, 4.9, 5.3, 6, 8, 10, 11, 12, 16.1

## Needs from Taha

- Two or three made-up CVs and personal statements (PDF, DOCX and pasted text) for tests and dev sessions.
- Own email in `PILOT_ALLOWED_EMAILS` and `ADMIN_EMAILS` in `.env`, plus a local PostgreSQL `DATABASE_URL` (or Replit's).
- Final privacy-notice wording waits for vendor retention answers; use the PRD text for now, marked as provisional in the UI copy file.

## Verify before coding (record answers in docs/DECISIONS.md)

- FastAPI `UploadFile` spooling: how to read uploads into memory only and never spool to disk (Spec 8).
- LiveKit RPC and text streams in both the Python agent and `livekit-client` (Spec 6.3), and the text-input topic for typed answers (`lk.chat` or current name).
- LiveKit `room_finished` webhook setup and verification (Spec 11.3).
- Screen Wake Lock API support on iOS Safari and Android Chrome; adaptive stream and low-quality layer subscription (Spec 5.3).

## Scope

1. **Database:** SQLAlchemy models and Alembic migrations for `users`, `grants`, `interviews`, `events`, `surveys`, `login_tokens` (Spec 10.1). No content columns. `events.props` keys whitelisted per event type.
2. **Personal-code sign-in** (Spec 11.1): HMAC code, constant-time compare, rate limit 5 per 15 minutes per visitor and email hash, signed HttpOnly Secure SameSite=Lax cookie for 30 days, admin flag from `ADMIN_EMAILS`, one generic error message with the pilot contact. `scripts/generate_code.py`. Email-link sign-in built but off (`AUTH_MODE=email_link`).
3. **Allowance and concurrency** (Spec 11.3): one free interview per 30 days, grants, counting after 5 minutes from agent progress posts, refund on error, abandoned after 3 minutes without progress, one active interview per user, `MAX_CONCURRENT_INTERVIEWS` with the "All interviewers are busy" message that does not use the allowance. `GET /api/allowance`.
4. **Pages** (PRD Section 6): Landing, Sign in, Privacy notice, Setup, CV review, Device check, Interview, Coming Soon, Error. Responsive for phones, tablets and laptops. Setup includes specialty (coming-soon taps counted), styles, applicant type (US MD, US DO, IMG), program type, length, program tailoring toggle with notes, CV, optional personal statement (file or pasted text), optional confidence question and camera toggle.
5. **CV and personal statement** (Spec 8): memory only, 5 MB limit, magic bytes checked, `pypdf` and `python-docx`, document-block fallback for thin PDFs on Anthropic, setup planner, in-memory session store (TTL 30 minutes) holding the full text for the evaluator, profile returned to the browser for review and item removal.
6. **`POST /api/interview/start`:** allowance and concurrency checks, plan generation (M2 draw plus setup planner output), `interviews` row, one-time ticket store (TTL 10 minutes, single read), room, dispatch with `{interviewId, ticket}`, token. Remove the M1 dev endpoint.
7. **Internal API** (Spec 12.2) with `Authorization: Bearer AGENT_SHARED_SECRET`, unreachable with the session cookie. Agent fetches context once (retry 3 times), posts `started`, progress every 60 s, end, usage and events.
8. **Controls** (Spec 4.8, 6.3): RPCs `mw.pause`, `mw.resume`, `mw.mute`, `mw.unmute`, `mw.end`; `mw.status` every 5 s and on change; `mw.error`; typed-answer fallback marked `typed`. Validated with Pydantic and Zod.
9. **Reliability** (Spec 4.9): client reconnect, agent pause on disconnect and end after 2 minutes, `client-end` with `agent_lost`, auto-pause when the tab is hidden over 30 s.
10. **Phones:** data saver and Wi-Fi tip (Spec 5.3), Wake Lock, earphones tip.

## Out of scope

The report, camera analysis, the admin dashboard UI (the code generator script is enough for now).

## Acceptance (automated)

- Codes: generation, normalization, ambiguous characters excluded, version bump invalidates.
- Every allowance edge case: window open and closed, grant used and refunded, under 5 minutes not counted, error refund, abandoned, concurrency limit, one active interview per user.
- Ticket store: single use, TTL expiry.
- Internal API: rejects missing or wrong secret and rejects the session cookie.
- Integration test with a sample CV and transcript strings: none of their text appears in the database, on disk under the app's directories, or in captured logs.
- The client bundle contains no instruction-set text.
- The full check command passes.

## How Taha checks it

1. Generate a code for your email with the script, sign in on a laptop, complete setup with a test CV, remove one item on the review screen, pass the device check and run a short interview.
2. Use Pause, Resume, Mute, Captions and End. Lock the phone during an interview on a phone and confirm it pauses.
3. Try a wrong code and an uninvited email: one friendly message.
4. Start a second interview within 30 days: Coming Soon page appears.

## Summary to return

As in `AGENTS.md` Section 6.
