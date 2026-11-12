# Preserved source and first CV repair

Owner request: “Preserve Working Fixes, Repair CV Processing, and Migrate Safely
to Main”, November 11, 2026. This document records the first scoped issue, not
completion of the transition or authorization to enable the pilot.

## Recovery and unchanged runtime

Local references, deliberately not pushed:

- `recovery/demo-before-main-transition-20261111`:
  `3cab9b5bfa23c1216a282d05ea64c614522144cf`.
- `recovery/local-main-before-transition-20261111`:
  `73998fce8c89a47bdad64cc7037544dc0cb7072d`.

The original demo remains checked out in the workspace root. It was clean before
preservation. The existing `.replit` runs `bash scripts/run_replit.sh`, selecting
the demo launcher, built FastAPI client on port 5000 and local bound worker.
No process was restarted, package installed into its interpreter, build replaced,
secret changed or existing database mutated. The observed schema revision is
`0004_partial_usage`. The deployment service reports no published deployment.
The running frontend asset is `index-Jtqd_23E.js`; this is a build observation,
not an immutable release manifest.

The separate investigation checkout starts from fetched main
`7149ed61163f68eba29e251948ed48f665baf9f4`. Never reset the local branch named main.
Recovery references preserve source, not a database, secret inventory or complete
runtime artifact. No live rollback has been performed or claimed.

## CV evidence and limit

The active interpreter can import the web parser and PDF/DOCX dependencies under
`-I`. The main-side extraction code is unchanged from that runtime. The 338-test
offline baseline covers extraction, ingestion, authenticated HTTP on owned
PostgreSQL, review and fake-gateway validation. It passed before changes.

Eight new cases reproduced a specific defect: disabled planning, timeout,
invalid structured output and provider failures all collapsed to unavailable.
The correction preserves fixed classifications through service, HTTP and client.
It does not establish which failure caused the owner's original upload, and does
not repair or replace provider behavior. No live planner request was authorized
or made. No deadline, grounding rule, upload limit, authentication or logging
policy changed.

The active upload entry uses the actual SetupJourney/createSetupClient; its
request uses same-origin credentials and sends configuration plus the selected
files to `/api/cv/parse`. This is source inspection, not observation of the
owner's browser request or a replay of their document.

## Remaining transition and approval boundaries

Keep main's report/PDF, survey, release and governance implementations. Do not
merge the demo branch. Its acknowledgement, framing exception, hard-coded
invitation and development worker exemption are excluded from normal runtime.
Report composition and dispatch-projection compatibility require separate scoped
work; deferred speech preparation is optional and not part of this repair.

Before pilot admission, the owner must approve notice wording/version, permitted
acknowledgement metadata and lifetime, re-acknowledgement and server enforcement,
supported by verified provider retention facts. Existing privacy holds remain.
Normal setup and report/survey composition, legitimate worker enablement,
release-profile preparation, combined PDF/privacy regressions and full E2E
verification remain outstanding. PRs #98/#99 are separate dependencies, not merged
into this branch. No staging blockers have been removed.

## Cutover and rollback checklist — not executed

1. Review and merge each approved feature PR; require exact-head CI.
2. Build fresh artifacts from the resulting reviewed main SHA using
   `scripts.release.build`; do not use the demo's mutable dist or interpreter.
3. Install/check those artifacts only in a dedicated candidate environment.
   Resolve every still-valid staging preflight blocker; do not bypass exit 2.
4. Verify the complete synthetic journey, security headers, cleanup, survey
   ownership and permitted metadata. Live providers require bounded approval.
5. Record artifact checksums, schema/instruction/protocol compatibility and the
   known-good rollback target. Rehearse candidate rollback using test resources.
6. Obtain explicit runtime-switch approval before changing `.replit` or stopping
   the demo. Account for loss of in-memory setup, tickets and reports on restart.
7. On an approved rollback, restore the verified prior source/artifact and launch
   selection without changing secrets or downgrading a shared database; verify
   health and separately authorized functional checks.

DEMO_BUILD can leave the active runtime only after normal admission, setup,
worker/evaluation/report composition and release readiness are verified without
demo switches, followed by the owner's separate cutover approval.
