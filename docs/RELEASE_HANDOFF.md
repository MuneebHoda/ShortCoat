# Private release handoff

Use this after a successful [main CI run](https://github.com/MuneebHoda/ShortCoat/actions/workflows/ci.yml).
This prepares files and verifies versions. Only the release owner can authorize
publication, a real rollback or reopening interviews. Keep the [release
checklist](RELEASE_CHECKLIST.md) and [runbook](RELEASE_RUNBOOK.md) in force.

## Gather independent evidence

For each of the reviewed candidate and the previous known-good release, verify
the canonical repository, push to main, full 40-character SHA, green required
checks and successful release-candidate job. Record the SHA and the four
checksum lines from the job summary in a private operator record. The checksum
file must contain those four lines in order, with a final newline. Keep it
separate from the packages. Never substitute the package's own checksum file.
The command checks the bytes against the supplied record. It cannot authenticate
who made that record or determine whether a run was approved.

On a public repository the runner discards the packages. Rebuild in a private,
clean checkout of each exact SHA using the same OS and toolchain, including
the Python patch version. Use distinct private directories outside the repo.
For each checkout, set SHA and DEST for that revision and run

```sh
uv sync --all-packages --group dev --locked
.venv/bin/python -B -m scripts.release.candidate --sha "$SHA" --output "$DEST"
```

Stop if the reproduced hashes differ. Never upload these directories to public
storage, source control or issue comments. Both releases must include stamped
web wheels, matching worker inputs and compatible manifests. A legacy release
with no revision header cannot be certified. If no compatible rollback release
exists, stop for an owner-reviewed recovery plan. The compatibility check also
refuses changed dependency lock digests, including development-only changes.

## Prepare the two directions

Run the following in the reviewed checkout using the two candidate directories,
independently recorded SHAs and checksum files, and a new private output path.

```sh
.venv/bin/python -B -m scripts.release.handoff \
  --candidate "$NEW" --sha "$NEW_SHA" --checksums "$NEW_EVIDENCE" \
  --previous-candidate "$OLD" --previous-sha "$OLD_SHA" --previous-checksums "$OLD_EVIDENCE" \
  --output "$HANDOFF"
```

The tool checks both packages, compares their manifests and tests both packaged
web apps with mocks while switching temporary pointers in worker-first order.
No worker runs during this offline check. The output appears only on success.
Each of `forward/` and `rollback/` has a web-only `release-staging/`, pinned
`replit-deployment.toml` reference for the existing **private synthetic** profile,
a separate `worker-context/` for LiveKit and the two identity files. Never put
the worker directory or the full handoff in the web workspace. Keep each
verified bundle immutable and recheck its evidence before use.

## Verify a human-operated release

The staging blockers and independent approvals in the runbook still apply.
Do not publish from this command. Follow the documented pause, drain, schema
check, worker, web and smoke sequence for either direction. Keep admissions
paused while verifying. Use the exact approved HTTPS origin and an existing
LiveKit configuration file containing the agent ID and project subdomain.
Set DIRECTION to `forward` or `rollback` and SHA to the corresponding reviewed
commit. Run with the authenticated LiveKit CLI on the operator's machine.

```sh
.venv/bin/python -B -m scripts.release.readback \
  --sha "$SHA" --origin "$HTTPS_ORIGIN" --lk-config "$LK_CONFIG_FILE" \
  --agent-build "$HANDOFF/$DIRECTION/agent-build.json"
```

The read-only check requires a healthy web response with the exact stamped
revision and a single active, current, available worker version with matching
commit and instruction identity. A login redirect, missing revision, stale
worker or unavailable service fails verification. Keep private ingress enabled.
Use an approved access path. A pass does not establish session registration,
privacy acceptance, schema readiness or a successful live interview. Finish the
authorized [smoke checks](LIVE_SMOKE_TEST.md) before the owner decides to reopen.
