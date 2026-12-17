# Publish the website with interviews paused

Issue #253 covers one web release on the existing HTTPS origin. A visitor can
read the homepage and privacy notice. Invited students can sign in, see why
practice is unavailable and sign out. Invited staff can see aggregate charts,
check the lock and generate a code for an existing invitation. The staff entry
page contains no dashboard data.

The web process has no room, model or worker credentials. It registers no
document, practice, recording, report, survey, event or callback endpoints.
Allowance changes, CSV export and the admission switch are unavailable. Editing
the admission row or a feature flag cannot start an interview in this build.
This is a web release only. It does not certify the worker or clear any
[coordinated release checks](RELEASE_RUNBOOK.md).

## Before changing the live site

1. Obtain owner review for the named environment, invitations, web revision,
   recovery revision and cutover window. The operator must verify the site,
   database project and database role privately. Neither a database name nor
   the presence of a valid certificate identifies the intended project by itself.
2. Follow [independent evidence collection](RELEASE_HANDOFF.md#gather-independent-evidence)
   for **two distinct** reviewed, green main builds that both support
   `public-paused`. Verify all four digests per build and both clean installs
   with the pinned Python and uv versions. A local build or PR test alone cannot
   supply main evidence. Keep inputs and output outside the checkout.
3. For first adoption, an older private, synthetic, unstamped or interview-enabled
   deployment cannot be the public recovery target. If no previous paused build
   exists, first qualify a reviewed paused baseline through main CI, then qualify
   the forward revision. These are offline builds. No additional hosted app or
   worker is needed. Stop if either direction lacks independent evidence.
4. In a private release record, preserve the current artifact, VM commands,
   deployment ID, setting **references** and admission state. Record the worker
   identity separately and verify that no worker action is scheduled. Exclude
   values, credentials, user identifiers, requests and content. Keep the old
   artifact for investigation only if it cannot support this profile.
5. Run the following from the reviewed checkout. Use private paths and full SHAs.

```sh
.venv/bin/python -B -m scripts.release.handoff --public-paused \
  --candidate "$FORWARD" --checksums "$FORWARD_SUMS" --sha "$FORWARD_SHA" \
  --previous-candidate "$RECOVERY" --previous-checksums "$RECOVERY_SUMS" \
  --previous-sha "$RECOVERY_SHA" --output "$HANDOFF"
```

Each direction contains a web archive and its digest under `release-staging/`,
the manifest and a matching `replit-deployment.toml`. The tool checks both
candidate packages, runs the installed app against fictional settings and
rehearses the web switch on temporary paths. The offline rehearsal simulates
the database observation. Startup always requires the actual read-only checks.
No worker context is exported.

## Operator cutover

Publication and admission changes each require separate live authorization.
Where necessary use the existing authorized operator control to pause starts
on the old service. Ensure no other instance can reopen them. Drain pending
and started sessions fully. Stop if either count is unknown or nonzero. Do
not end sessions, modify rows, run migrations or enable an interview provider
as part of this procedure.

Use the existing VM on the approved origin. Select only the chosen direction's
`release-staging/` and exact generated deployment commands. Supply these
settings using protected configuration. Never put values in shell arguments,
repository files or public evidence.

- Set `APP_ENV=production`, `MOCK_MODE=false`, `DEV_AUDIO_ENABLED=false`,
  `AVATAR_MODE=none` and `AUTH_MODE=code`. Use the exact HTTPS `PUBLIC_ORIGIN`,
  without a path or trailing slash. Set `SHORTCOAT_PUBLIC_PAUSED_SHA` to the
  chosen full SHA. Remove conflicting public pins and the private pilot flag.
- Use a separate `SHORTCOAT_HEALTH_TOKEN` of 32 random bytes encoded as 64
  lowercase hexadecimal characters. Keep the credential in the private web
  and operator environments only. Maintain the existing session, email hash
  and invitation code secrets and code version. Verify at least one staff
  member and one student, with every staff address on the invitation list.
- Use the verified existing PostgreSQL `DATABASE_URL` with DNS host, database,
  user, password and `sslmode=verify-full`. Only `sslrootcert` and
  `channel_binding` are supported as additional options. Do not downgrade TLS.
  Confirm schema compatibility under the [database procedure](NEON_STAGING.md).
  The launcher and the web child each verify TLS, database name, installed
  schema revision, table columns, the paused singleton and zero in-flight
  interviews before serving. A failed check stops startup.
- Leave the hosted worker, vendor settings and observability untouched.
  Preserve the current plan, access policy and origin. Never run a second
  web instance to test this procedure.

## Readback and recovery

After the authorized web switch, run this read-only probe from the reviewed
checkout with the protected origin, health credential and matching paused pin.
Use the independently verified candidate and evidence for the direction served.

```sh
.venv/bin/python -B -m scripts.release.readback --public-paused \
  --origin "$HTTPS_ORIGIN" --sha "$SHA" \
  --candidate "$CANDIDATE" --checksums "$CHECKSUMS"
```

Require `paused_web_verified`. This checks anonymous denial, authenticated
health, revision, profile, frontend bytes, sign-in redirect and the pause
indicator. It does not call LiveKit. With approved fictional accounts verify
the public navigation, student lock, staff charts, role separation and logout
on the actual origin. Check the platform for content-free logging and caching,
the worker for an unchanged identity and admission for a continued pause.
Retain only the revision, timestamp and pass/fail results.

On a failed check, keep starts blocked. The authorized operator restores the
verified `rollback/` web archive, its VM commands and its own revision pin
together, then repeats readback with the recovery inputs. If recovery fails,
keep traffic closed and escalate to the owner. Never fall back to a different
access profile. Do not restore an earlier open admission setting.

To offer live practice, complete the separate [coordinated release](PUBLIC_PRODUCTION_ACCESS.md),
including worker identity, access and privacy verification, rollback and
explicit authorization to admit students. A successful paused readback grants
none of these approvals.
