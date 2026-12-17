# Private release handoff

Use this after a successful [main CI run](https://github.com/MuneebHoda/ShortCoat/actions/workflows/ci.yml).
This prepares files and verifies versions. Only the release owner can authorize
publication, a real rollback or reopening interviews. Keep the [release
checklist](RELEASE_CHECKLIST.md) and [runbook](RELEASE_RUNBOOK.md) in force.

These commands cover the coordinated candidate. For an isolated UI, API or
worker change, follow [component releases](COMPONENT_RELEASES.md). First
prove that the three packages reproduce a verified coordinated baseline.
The commands below continue to require the same web and worker revision.

For a website with **all interviews locked**, use the separate
[paused web procedure](PUBLIC_PAUSED_ACCESS.md). Its handoff and readback
require `--public-paused` and never select or certify a worker.

## Gather independent evidence

For each of the reviewed candidate and the previous known-good release, verify
the canonical repository, push to main, full 40-character SHA, green required
checks and successful release-candidate job. Record the SHA, run, job ID and four
checksum lines from the job summary or the verified job log in a private
operator record. The checksum file must contain those four lines in order,
with a final newline. Keep it separate from the packages. Never substitute
the package's own checksum file.
The command checks the bytes against the supplied record. It cannot authenticate
who made that record or determine whether a run was approved.

To retrieve the same evidence using GitHub CLI, first inspect the run. Confirm
the workflow is CI, the event is a push to main, the head SHA is the reviewed
commit, and both required-ci and release-candidate succeeded. Use the numeric
release-candidate job ID from that run. Set SHA to the reviewed full commit.

```bash
gh run view "$RUN_ID" --repo MuneebHoda/ShortCoat \
  --json workflowName,event,headBranch,headSha,conclusion,jobs
set -o pipefail
gh run view --repo MuneebHoda/ShortCoat --job "$JOB_ID" --log --exit-status |
  sed -n "s/^.*release-sha256 $SHA //p"
```

Stop on any CLI error, missing record or duplicate. Save only the four lines
for `agent-build.json`, `manifest.json`, `release.tar` and `worker-context.tar`,
in that order. Older runs without the log marker still require the original
job summary. A local rebuild alone cannot establish what CI built.

On a public repository the runner discards the packages. Rebuild in a private,
clean checkout of each exact SHA using the same OS and toolchain, including
the Python patch version. Use distinct private directories outside the repo.
Set SHA and DEST for each revision. Set RELEASE_PYTHON to the exact CPython
version from that run. New builds use 3.12.12 on Ubuntu 24.04.

```sh
uv sync --all-packages --group dev --locked --python "$RELEASE_PYTHON"
.venv/bin/python -B -m scripts.release.candidate --sha "$SHA" --output "$DEST"
```

Check the target interpreter against `tools.python` in **both** verified
manifests and test each installation in isolation before pausing interviews.
The rollback rehearsal checks application compatibility, but the installer
also requires the exact Python patch. Stop if either build cannot install.

Stop if the reproduced hashes differ. Never upload these directories to public
storage, source control or issue comments. Both releases must include stamped
web wheels, matching worker inputs and compatible manifests. A legacy release
with no revision header cannot be certified. If no compatible rollback release
exists, stop for an owner-reviewed recovery plan. The compatibility check also
refuses changed dependency lock digests, including development-only changes.

## Prepare the two directions

Run the following in the reviewed checkout using the two candidate directories,
independently recorded SHAs and checksum files, and a new private output path.
The default selects the **private synthetic** profile for both directions.
For a [same-host synthetic pilot](PUBLIC_SYNTHETIC_ACCESS.md), append
`--public-synthetic` to the handoff command. No host or credentials are needed
for this offline rehearsal.

For [invited production access](PUBLIC_PRODUCTION_ACCESS.md), select
`--public-production` on **both** handoff and readback. Both directions
must support that same profile. Only one public option may be selected.
Production handoff remains blocked pending the reviewed release checks.

```sh
.venv/bin/python -B -m scripts.release.handoff \
  --candidate "$NEW" --sha "$NEW_SHA" --checksums "$NEW_EVIDENCE" \
  --previous-candidate "$OLD" --previous-sha "$OLD_SHA" --previous-checksums "$OLD_EVIDENCE" \
  --output "$HANDOFF"
```

The tool checks both packages, compares their manifests and tests both packaged
web apps with mocks while switching temporary pointers in worker-first order.
No worker runs during this offline check. The output appears only on success.
Each of `forward/` and `rollback/` has a web-only `release-staging/`, a
`replit-deployment.toml` VM reference pinned to that direction's SHA,
a separate `worker-context/` for LiveKit and the two identity files. Never put
the worker directory or the full handoff in the web workspace. Keep each
verified bundle immutable and recheck its evidence before use.

With `--public-synthetic`, both references select `--profile public-synthetic`
and pin the same exact Python version. Verify the target Python and `uv`
versions against both manifests. The prior release must independently support
the guarded profile. Stop if it is private-only, lacks verified evidence or
requires a different Python patch or installer. The tool checks the launcher
of each extracted package and uses fictional requests for the homepage, login
entries, private routes, host restrictions and anonymous and authenticated
health checks. These checks require no database or provider calls and cannot
verify the hosting proxy.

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

For a public synthetic handoff, also append `--public-synthetic` to **readback**.
Verify the [protected settings](PUBLIC_SYNTHETIC_ACCESS.md#configuration-for-an-isolated-rehearsal)
for the selected direction. A rollback needs its own revision pin and its own
worker identity file. The web probe credential grants no worker access.

The read-only check requires a healthy web response with the exact stamped
revision and a single active, current, available worker version with matching
commit and instruction identity. A login redirect, missing revision, stale
worker or unavailable service fails verification. The default profile
requires private ingress throughout.
Use an approved access path. A pass does not establish session registration,
privacy acceptance, schema readiness or a successful live interview. Finish the
authorized [smoke checks](LIVE_SMOKE_TEST.md) before the owner decides to reopen.
