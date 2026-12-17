# Public site with invited student access

Review draft for #247. The existing HTTPS origin serves the homepage, privacy
notice and application together. The site can be publicly reachable while
interviews require an invitation. This change does not authorize enrollment,
publishing, a live interview or opening admission.

For the earlier web-only stage, see [public access with interviews paused](PUBLIC_PAUSED_ACCESS.md).
The worker and student interview access described below require a separate release.

## Who can enter

| Caller | Access |
| --- | --- |
| Visitor | Read the homepage and privacy notice, open either sign-in screen and use the existing pre-login endpoints. No registration. Direct student links redirect to sign-in. |
| Invited student | Sign in with the personal code, then use student pages. The server still checks session, role, ownership, notice, allowance and admission. Student sessions cannot open the staff page or dashboard data. |
| Invited staff | Sign in through the staff entry to access dashboard data and authorized operations. Staff sessions cannot open student pages. |
| Worker | Existing authenticated internal operations only. The health credential grants no worker access. |
| Release operator | Read protected health with the dedicated probe credential. Verify the hosted worker separately. |

The staff sign-in document at `/admin` contains no dashboard records. The
same server-side rules apply to direct links and data requests. Removing an
invitation takes effect when the server loads the updated settings. A revoked
session cannot be restored by replaying its cookie.

## Profile selection

The default handoff remains private. The [public synthetic profile](PUBLIC_SYNTHETIC_ACCESS.md)
accepts fictional accounts only. The separate `public-production` profile
accepts the configured invitations with the same normalization and code
verification used at sign-in. No domain grants automatic access.

For a future authorized release, keep these settings in the operator's
protected environment. Never put values in source, commands or issue comments.

- Use the approved exact HTTPS `PUBLIC_ORIGIN`, production web settings and
  code authentication. Keep mocks and development audio off and avatar mode
  set to none. Keep health, worker, session and application secrets separate.
- Set `PILOT_ALLOWED_EMAILS` to the invited accounts and `ADMIN_EMAILS` to
  the invited staff subset. Both lists must parse, with at least one invited
  staff member and one distinct student. Keep the existing code delivery
  process. Do not include identities in a release record.
- Set `SHORTCOAT_PUBLIC_PRODUCTION_SHA` to the full approved revision for
  the selected direction. Leave both synthetic settings
  `SHORTCOAT_PUBLIC_SYNTHETIC_SHA` and `SHORTCOAT_PRIVATE_SYNTHETIC` unset.
  Use a dedicated `SHORTCOAT_HEALTH_TOKEN` bound to the approved origin
  and revision by the launcher and verification tool.

## Release and recovery

The [runbook](RELEASE_RUNBOOK.md) and #191 still govern activation. Resolve
the hosted worker, restricted staging access and privacy and end-to-end checks
with private evidence, including the work tracked in #175. The
[FR-31 deferral](DECISIONS.md#fr-31-release-scope) removes the #173 launch
dependency only. The handoff, launcher and web child refuse production
until a reviewed change clears the remaining blockers. No runtime setting
clears them. Use fictional accounts and disposable infrastructure throughout review.

1. Obtain independent main build evidence for both directions under the
   [handoff procedure](RELEASE_HANDOFF.md). Both packages must be able to
   launch `public-production` on the same approved origin. A test-only build
   would reject the invited accounts. A private-only build lacks the public
   entry controls. Neither is a recovery option. Stop for an owner-reviewed
   first-release recovery plan if no compatible verified pair exists.
2. Once authorized, select `--public-production` for handoff. Each direction
   must pass the isolated package check with fictional settings, its own
   revision, the guarded entry points and the production access header.
   A failed check leaves no usable handoff. The rehearsal opens no admissions.
3. The designated operator follows the approved pause, drain, worker-first
   release and verification procedure. Use `--public-production` on readback
   with the direction's own pin and worker identity. Anonymous health must
   return 401 without revision or access headers. The authenticated response
   must match the revision and `X-ShortCoat-Access: public-production`. The
   active worker must match the build and instruction version.
4. Keep admissions paused if verification fails. Follow the approved recovery
   procedure and repeat the same checks for the recovery pair. Opening
   interviews requires independent live acceptance and owner authorization.
   Passing local tests or verifying versions alone cannot establish readiness.
