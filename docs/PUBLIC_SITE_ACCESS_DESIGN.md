# Public site and private interview access

**Proposal for [#237](https://github.com/MuneebHoda/ShortCoat/issues/237).**
The decision is whether to serve public information separately from the
interview application. This document authorizes no implementation, provisioning,
access change, admission change or release.

## What a visitor would see

Anyone can read the public homepage and privacy notice. An invited tester
chooses **Open ShortCoat**, passes the hosting platform's access check and signs
in with a pilot code. A staff member uses the same protected entry point and
chooses staff sign-in. Someone without an invitation can still read the public
site, but receives no interview application, API response or private asset.

Use two distinct HTTPS origins. The public site serves a small, separately
built set of static pages. The private application keeps the existing browser
client, API and single web process together. The hosted worker and release
operator need separate, noninteractive ways to reach that same application.

## Why a public launch switch would fail

The [web launcher](../scripts/release/run.py) supports local mocks, gated
staging and private synthetic testing. Its private flag records an operator
assertion. Setting it cannot restrict incoming requests. The [deployment
template](../packaging/replit-staging.toml.example) requires private access
first. The [current web server](../web/matchwise_web/spa.py) serves the same
client entry point on landing, interview and staff paths. Copying that build
to a public host would expose the application shell.

[Replit's access options](https://docs.replit.com/features/publishing/private-deployments)
describe protection for a published app and interactive sign-in for private
access. They do not establish that a particular plan can authenticate worker
and operator requests. **Prove those paths in isolation before any cutover.**
If they cannot coexist, stop for a separately reviewed hosting decision.

## Access rules to review

Apply [default denial and per-request authorization](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html)
at the hosting boundary and again in the application. The table describes
the proposed behavior. Route groups are illustrative, never wildcard grants.

| Caller | Permitted path and authority | Required boundary |
| --- | --- | --- |
| Public visitor | GET or HEAD on the public site's homepage, notice and explicit static asset list | No application bundle, sign-in form, API proxy, tracking, media access or private configuration. Unknown routes return 404 without a fallback. |
| Invited visitor before app sign-in | Private sign-in shell, reviewed assets, limited configuration, session check, code submission, logout and permitted anonymous events | Platform admission first. Preserve throttling, exact origin checks and generic failures. A platform login grants no ShortCoat role. |
| Student | Own setup, allowance, privacy, survey, interview and report flows | Check the current session, role and object ownership on each request. Retain privacy acknowledgement, allowance and admission checks. No staff operations. |
| Administrator | Staff dashboard and existing staff APIs | Derive staff rights on the server. A student session, deep link or client role flag cannot grant them. Preserve confirmation for admission changes. |
| Hosted worker | Only the five existing internal POST operations for context, progress, end, usage and events | Require verified service access and existing application authorization. No browser session, dashboard or unrestricted API access. |
| Release operator | Direct GET of private `/api/health` plus separately authorized worker version lookup | Read-only verification. No interview access, worker callback credential or admission authority through this path. |

### Browser and data boundaries

- Use a fixed top-level link to the protected origin. Send no query data,
  return URL, identity, referrer or token. The public site cannot embed the
  app, call its APIs or share its cookies. Keep the application's exact
  origin checks, [HTTP protections](HTTP_SECURITY.md) and narrowly permitted
  LiveKit HTTPS and WebSocket connections. Never enable wildcard CORS.
- Preserve [staff sign-in](../client/src/App.tsx) on the protected side.
  Today `/admin` also provides the staff login. Before protecting dashboard
  navigation, provide a staff entry on the protected sign-in page. Restore
  roles through [session verification](../web/matchwise_web/auth/routes.py).
  Check direct navigation, history and client-side transitions. The server
  must protect data even if a client skips navigation checks.
- Keep pre-sign-in event handling inside the protected app under its existing
  [metadata rules](../web/matchwise_web/analytics/routes.py). Do not join
  public page visits to private sessions. The FR-48 and FR-54 visitor counts
  would cover entry to the protected app only. Confirm that definition with
  the product owner before comparing funnel results across a cutover.
  Keep documents and reports in
  memory, publish microphone audio only and keep camera processing local.
- Prefer a fresh hostname for the static site. Reusing a former application
  hostname can send old [session and visitor cookies](../web/matchwise_web/auth/cookies.py)
  to the new host. Require reviewed cookie retirement and verified log
  suppression before reuse. Never forward cookies to the public service.

### Worker and release checks

Keep the worker's web base URL on the approved application origin. A candidate
access mechanism must authenticate the workload independently of user sign-in
and preserve the [existing bearer and request checks](../web/matchwise_web/interview/routes.py).
Reject browser traffic, duplicate credentials, invalid bindings and unlisted
methods. Never trust client-supplied identity headers. Route callbacks to the
same process that owns the ticket. The [worker client](../agent/matchwise_agent/web_client.py)
does not follow redirects. Never forward its credentials to a login page.

The [release verifier](../scripts/release/readback.py) makes a direct HTTPS
request without cookies or proxy login. Prove that an authorized operator
network path can return the exact healthy body and packaged revision while
an anonymous request to the same origin is denied. Reject redirects,
unverified worker identity and stale revisions. Test cache behavior separately
at each hop. A matching revision alone cannot prove a fresh response. If a new
client credential or a verifier change is needed, obtain separate approval.
Do not make health public to pass the check.

## Evidence required before rollout

Run these tests only in an approved isolated environment with fictional
accounts and synthetic inputs. Record status codes, counts, revisions and
pass/fail results. Check every hosting layer for body, query, header, cookie,
trace and cache retention. Keep credentials, identities and content out of
evidence. These are proposed tests, not recorded passes.

| Test | Expected result |
| --- | --- |
| Signed out of the platform or uninvited | Public pages load. On the private host, deny or intercept the root, health, config, a hashed asset and deep links before any application response. Repeat on default hosts, aliases, previews and direct origins. |
| Platform admitted, signed out of ShortCoat | The sign-in page loads. The session check returns 401. Only the limited pre-sign-in functions are available. Browser history cannot recover private data after logout. |
| Invited tester and staff member | Each can sign in and reach only authorized functions. Wrong role, foreign interview, revoked invitation, expired session and cross-origin write fail without protected actions or data disclosure. |
| Worker and operator | Legitimate callbacks reach the owning process. Wrong service identity, bad bearer, browser request and redirected call fail. Operator health and worker revision match the approved commit. Swapping service and operator identities fails. |
| Access failure during release | Verify that a separately authenticated admin can pause starts. If worker callbacks fail or the admin cannot confirm a pause and zero active interviews, halt the rollout and escalate. Never infer drain from a lost connection. |

## Decisions and recovery

1. The owner confirms the [PRD](PRD.md) name and domain clearance before a
   public launch, selects public and private hostnames, decides how existing
   links and cookies retire, and confirms eligible testers can pass both
   sign-ins. Approve any cost or infrastructure change separately.
2. The hosting and privacy reviewers document origin isolation, service
   identity, credential rotation, log exclusions, recording and retention
   controls. Require independent evidence under the [pilot checklist](PILOT_SETUP_CHECKLIST.md).
3. Keep the public site independently reversible. If the private service is
   unavailable, remove the entry link or show a notice. Never fall back to a
   public interview origin. A public page release does not admit testers.
4. For the protected application, keep the [release checklist](RELEASE_CHECKLIST.md),
   [runbook](RELEASE_RUNBOOK.md) and [verified handoff](RELEASE_HANDOFF.md).
   Require owner approval, a compatible recovery pair, confirmed admin pause,
   zero pending and started interviews, schema checks, worker before web and
   verification before owner-approved reopening. After a failed deployment,
   keep starts paused and confirm drain and rollback approval before restoring
   the pair in the same order. Never restore a public path to the private app.

This proposal preserves the private synthetic restriction. Production still
requires [review of current controls](RELEASE_CHECKLIST.md),
[live acceptance](LIVE_SMOKE_TEST.md) and owner sign-off.
The [FR-31 deferral](DECISIONS.md#fr-31-release-scope) leaves those checks in place.
