# Same-host synthetic pilot access

Review draft for #243. No live deployment, private access attestation, secret
provisioning or admission change is authorized by this document. Only fictional
accounts and synthetic material may be used. The staging and production
acceptance gates still apply.

## What changes

The proposed `public-synthetic` launch profile serves the packaged homepage
and the existing application on the same HTTPS hostname. The existing
`synthetic` profile still requires private ingress. Unlike the
[separate-origin proposal](PUBLIC_SITE_ACCESS_DESIGN.md), this design relies on
the application to control requests. The host can receive existing cookies on
public pages. A sign-in document and the browser bundle are publicly readable.
They must contain no private configuration, faculty content or personal records.
Opening the static pages does not start a session or emit application events.

| Caller | Available operations |
| --- | --- |
| Visitor | GET or HEAD on the public pages and reviewed assets. Student and staff sign-in shells, public configuration, session check, code login, logout and existing permitted pre-login events. |
| Student | The server checks the current session, invitation and role on direct student page requests. The existing APIs enforce owner, role, origin, notice, allowance and admission checks independently. |
| Staff | The staff entry also serves the signed-out login view. Data and tools require server-verified staff rights. A student cannot open the staff document. Staff cannot enter student documents. |
| Worker | Only the five existing internal POST operations. Each still verifies the service bearer and request binding. Browser context and the health credential are rejected. |
| Release operator | One authenticated GET of `/api/health` with a dedicated credential. Worker verification still uses the separate hosted worker tool. |

Unlisted methods and paths are denied. Only the configured host is accepted.
Forwarded headers never select it. Redirects for missing or revoked student
sessions lead to a fixed sign-in path without a return URL. Client-side
navigation can reuse a loaded shell, so every data request still needs its
own authorization.

## Configuration for an isolated rehearsal

Use the existing locked web bundle and single-process launcher. Select
`--profile public-synthetic` only after separate review. Never claim private
ingress for a public host. Keep the private profile setting unset for this
profile. The same production-safe mode checks apply, with code login and
synthetic student and staff lists restricted to the existing test domains.
At least one invited address must be a staff member and one must be a student.
Verify both accounts work and the staff account can reach admission controls.
The [offline handoff](RELEASE_HANDOFF.md#prepare-the-two-directions) requires
`--public-synthetic` for this host. Both generated references must select the
guarded profile. The default private-only references are ineligible.

- Pin `PUBLIC_ORIGIN` to the reviewed bare lowercase HTTPS DNS origin, with no
  port, path or trailing slash. Verify that the platform's homepage deployment
  check forwards the original `Host` header. If the proxy rewrites it, stop
  and review the host configuration. Keep host validation enabled. Test aliases
  and the direct origin.
- Pin `SHORTCOAT_PUBLIC_SYNTHETIC_SHA` to the full reviewed commit. Both the
  launcher and web child verify it. A matching setting does not prove approval.
  For rollback, independently re-pin the web and verifier environments to the
  reviewed recovery SHA and confirm the same approved origin.
- An authorized operator must provision an independent random 32-byte
  `SHORTCOAT_HEALTH_TOKEN` encoded as 64 lowercase hexadecimal characters.
  Supply it to the web process and designated verifier through protected
  environment settings only. Keep it out of arguments, URLs, cookies, logs,
  client assets and the worker. Revoke and replace it on disclosure.
- For this profile only, add `--public-synthetic` to the
  [release readback](RELEASE_HANDOFF.md) invocation. Supply the same pinned
  settings independently to the verifier. Origin or revision mismatches stop
  the check before any credential is sent. No redirects or proxy login are
  supported. The verifier first requires an anonymous 401 without a revision,
  then a credentialed response with both the public profile and revision
  headers. Unflagged readback does not send any credential.

## Required release evidence

Before any rollout, review the exact commit and target, host TLS and header
behavior, secret handling, traffic limits, cache isolation, platform analytics,
log exclusions, recording and retention. Prove the homepage and sign-in links
work while signed out, verify role and revoked-session denials, and exercise
authorized student, staff, worker and operator paths with synthetic fixtures.
Check that anonymous health, wrong-role requests, browser requests to worker
routes and stale revisions fail. Record only statuses, counts and revisions.
A passing local check cannot establish these properties at the host.

Follow the [release runbook](RELEASE_RUNBOOK.md) and
[verified handoff](RELEASE_HANDOFF.md). Preserve a compatible, independently
verified recovery pair eligible for the target access rules. Require admin
pause and zero pending and started interviews before deployment, worker first,
then web and authenticated checks before any separately approved reopening.
If checks fail, keep starts paused and follow the reviewed recovery plan.
Never roll a private-only build back onto a public host or expose health to
work around a failed check.
