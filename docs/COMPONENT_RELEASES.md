# Frontend, backend and worker releases

This procedure builds and rehearses a change. It cannot publish or authorize
access. Keep the [runbook](RELEASE_RUNBOOK.md), [checklist](RELEASE_CHECKLIST.md)
and launch gates in force. Only the release owner can authorize a live change.
Use private storage and fictional data for rehearsal. Never put packages, host
details, configurations or credentials in a ticket, source tree or public log.

## What changes on a green main push

All five required CI jobs and their aggregate still run. Pull requests cannot
package a release. On a canonical main push, `scripts/release/routing.py`
compares both ends of the entire push, including deletions and moves.

| Inputs | Main builds | Later publication target |
| --- | --- | --- |
| Only recognized documentation or tests | None | None |
| Isolated UI or public page | Frontend distribution and asset checks | Replit web app with the verified API |
| Isolated backend implementation | Python package and installer payload | Replit web app with the verified UI |
| Isolated interview worker implementation | Hosted worker build context | Worker only |
| Mixed, shared, unknown, missing history or first build | All three and the coordinated candidate | Coordinated procedure |

The allowlist is deliberately narrow. The privacy notice, API boundary,
authorization, shared core, instructions, locks, schema and deployment tooling
take the coordinated path. A failed plan or build is never release evidence.
The backend includes the inactive agent wheel required by the existing
installer. Only the separately built hosted worker context can change the
running worker. No component job uploads packages. The coordinated job keeps
its existing private-only artifact rules.

The UI and API share one server and origin. Either change requires a web
republish under the existing access profile. A UI update reuses the verified
API wheels, manifest identity and health revision. An API update reuses the
exact UI files. Neither requires publishing a worker. The UI identity comes
from served bytes, so a health header alone cannot prove the UI changed.

## Gather private evidence

1. Verify each run independently in the canonical repository. Require a main
   push, the reviewed full SHA, green required checks and a successful run
   including all selected jobs. From each corresponding component job summary
   or verified log record the run ID, job ID and single
   `component-sha256 <commit> <component> <metadata-sha256>` line. Keep older
   evidence for the two components being reused. A PR run is insufficient.
2. Use a private directory outside the checkout with `umask 077`. For each
   component, use a clean checkout at its exact commit with the pinned tools
   and locked workspace. Set `STORE` to an absolute private path, `SHA` to that
   commit and `NAME` to `frontend`, `backend` or `worker`. Reproduce the package
   twice in separate checkouts and stores. Require identical bytes and compare
   both metadata digests against the independent job record.

```sh
uv sync --all-packages --group dev --locked --python 3.12.12
.venv/bin/python -B -m scripts.release.components \
  --component "$NAME" --sha "$SHA" --output "$STORE/$SHA/$NAME"
```

3. Keep only `component.json` and `component.tar` in each component directory.
   The pinned metadata binds the component name, commit, archive digest and
   source trees. Keep reviewed selections separately, outside the store and
   output directories. Use the following shape with full lowercase hex values
   from CI. Never derive trusted pins from downloaded files. These commands
   validate bytes against operator evidence. They cannot authenticate a run
   or decide whether the operator approved it.

```json
{
  "profile": "public-synthetic",
  "frontend": {"sha": "<40 hex>", "metadata_sha256": "<64 hex>"},
  "backend": {"sha": "<40 hex>", "metadata_sha256": "<64 hex>"},
  "worker": {"sha": "<40 hex>", "metadata_sha256": "<64 hex>"}
}
```

## Establish a baseline

Start with a successful coordinated push that also produced all three
component digests. The previous unstamped app cannot establish this baseline.
Use the [coordinated handoff](RELEASE_HANDOFF.md) and its independent four-line
checksum record. All three selection SHAs must match that commit. Run the
following from the reviewed checkout with the selection in `CURRENT`.

```sh
.venv/bin/python -B -m scripts.release.promotion baseline \
  --store "$STORE" --selection "$CURRENT" --checksums "$EVIDENCE"
```

This recomposes the web archive, manifest, worker context archive and build
identity and verifies all four hashes. Stop on any mismatch. First adoption
still requires a separately approved coordinated rollout, a verified recovery
plan and successful live readback. Repeat baseline verification after any
coordinated change. If there is no verified baseline, only an offline
rehearsal with fictional settings is possible.

## Rehearse one change

Copy the current approved selection to `TARGET`. Replace just the changed
component's SHA and digest. Use the same guarded profile in both directions.
Use a new private path for `HANDOFF`. Production preparation fails while
any staging blocker remains, including for worker-only changes. Never switch
a real release to the synthetic profile to avoid a blocker.

```sh
.venv/bin/python -B -m scripts.release.promotion prepare \
  --store "$STORE" --current "$CURRENT" --target "$TARGET" \
  --component "$NAME" --output "$HANDOFF"
```

Both selections must reconstruct a committed combination of sources. The new
commit must have the exact same shared contract and unchanged implementation
trees as the retained components. The tool checks the schema, protocols,
instruction scope and version, dependency lock and toolchain. A skipped change
to a different component can therefore block preparation. Apply approved
changes in order or return to a coordinated build. Never edit metadata to fit.

The tool checks both guarded packages with fictional settings and exercises
the rollback using disposable pointers and mock web checks. No hosted worker
runs. On success `forward/` and `rollback/` each contain a selection record
and only the affected deployment target.

- For a UI or API change, keep only `release-staging/` and the reviewed
  `replit-deployment.toml` reference for that web direction. The archive is
  sealed with a new file manifest and verified after extraction. Follow the
  runbook for installing and verifying the web package. Keep the worker fixed.
- For a worker change, use only `worker-context/` and the matching
  `agent-build.json` for that direction. Keep the web deployment fixed.
  Bind the hosted worker attributes to that file's `git_sha` and
  `instruction_version` in each direction. Preserve the worker build,
  identity and drain checks.

**Admission boundary.** The coordinated `preflight --peer`,
`preflight --agent-build` and `readback` commands require matching web and
worker commits. Use `promotion prepare` and `promotion verify` for independent
evidence. They cannot waive `preflight --staging` or the admission rule in
[runbook section 5.2](RELEASE_RUNBOOK.md#52-compatibility-rule). A UI update
can retain a matching API and worker pair. If an API or worker update would
leave a mixed pair, stop before a live rollout and use a coordinated release
for real interviews until an owner-approved admission policy covers that pair.

## Verify and recover

Use the approved operator environment and existing [readback credential
requirements](RELEASE_HANDOFF.md). Independently bind the origin and the
profile-specific revision variable to the selected **backend** SHA. Keep the
worker config outside the package. Use the reviewed selection outside the
handoff for `SELECTION`. Run before any change with `CURRENT`, after an
authorized update with `TARGET`, and after recovery with `CURRENT`.

```sh
.venv/bin/python -B -m scripts.release.promotion verify \
  --store "$STORE" --selection "$SELECTION" --origin "$ORIGIN" \
  --lk-config "$LK_CONFIG"
```

The command verifies all local inputs first. It checks anonymous health denial
and authenticated API revision and profile, compares anonymous HTTPS responses
for the public pages, sign-in shell and all served assets with the pinned UI,
then checks the active hosted worker commit and instruction version. The
public icon is served at the favicon route. The duplicate SPA icon is covered
by archive integrity only. The check never sends the health token to UI routes.

Use the existing approval, pause and drain procedure before any live change.
Keep admissions paused on failure. Under the approved recovery plan restore
only the affected target from `rollback/`, then verify all three components
again. Stop and escalate on any drift, including an unexpected change to a
retained target. Record the new selection as current only after the full live
checklist and owner signoff. Keep the prior packages and evidence for recovery.
