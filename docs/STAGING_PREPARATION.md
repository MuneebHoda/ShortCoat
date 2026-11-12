# Offline release packaging and staging preflight

This is the owner-approved preparatory subset in Issue #93, not completion of
#48 or permission to publish. `AGENTS.md` and `docs/START_APPROVED_ISSUE.md` remain
authoritative. PR #92 was an unmerged draft at audit time; no demo commits are
used. Protected application, auth, privacy, instruction and CI files are unchanged.

## Implemented and deliberately unavailable

Implemented: committed-source packaging, pinned tool checks, three application
wheels plus locked runtime requirements, built frontend, private server-side
packs, deterministic private archive/manifest, payload integrity and conservative
compatibility checks, explicit interpreter installation, localhost mock startup,
fail-together process supervision, packaged-web smoke checks, read-only PostgreSQL
preflight, disposable migration tests and an offline rollback rehearsal.

**Not implemented or authorized:** live worker enablement, staging provisioning,
public/private publication, account settings, production schema changes, new
deployment CI credentials or an automatic publish trigger. The staging preflight
and runner deliberately return exit **2** until separately reviewed gates are
resolved. They do not substitute `APP_ENV=development` for production.

## Audit and exact boundaries

- The baseline is main `459f4139b8ebdb6c2e760f17f76a3e09f1a596d7`.
  #48 depends on #46/#47, which remain open. Other listed prerequisites were
  closed at audit time. #49 remains a separate pilot gate.
- `agent/matchwise_agent/bound_runtime.py` calls the development-only guard in
  `runtime.py`. Production HTTP loopback is rejected in `config.py`.
  The worker cannot currently be made production-ready by packaging alone.
- `web/matchwise_web/interview/tickets.py` is process-local; report ACK/lease
  state in `agent/matchwise_agent/report_delivery.py` is also ephemeral. A VM
  does not make either state durable. No autoscaling or multiple web workers.
- `web/matchwise_web/main.py` already serves `client/dist`; that implementation
  is packaged, not replaced. `client/scripts/check-production-build.mjs` is reused.
- Alembic's `web/matchwise_web/db/migrations/env.py` requires an explicit owned
  connection. Observed managed development revision: `0004_partial_usage`.
  No existing database was migrated by this work.
- The default Replit executables observed were Python 3.12.12, uv 0.13.4,
  Node 24.22.1 and npm 11.19.1. Default PATH is therefore insufficient.
  Required uv 0.13.7 and Node 24.15.0 were available in local tool caches.
  npm 11.12.1 is the version bundled in the official Node v24.15.0 source
  (`https://github.com/nodejs/node/blob/v24.15.0/deps/npm/package.json`).
  It is now explicitly recorded in `client/package.json` and
  `packaging/toolchain.json`; no dependency versions were upgraded.

## Build from a clean, known revision

Use the repository's README dependency setup and checks. Use Python 3.12 with
the workspace packages available and uv 0.13.7, Node 24.15.0, npm 11.12.1 on PATH.
The build refuses a wrong tool version, dirty tracked files, a non-HEAD SHA or
an existing output directory. It always exports committed source via `git archive`;
untracked files and local secrets cannot become build inputs.

```sh
SHA="$(git rev-parse HEAD)"
python -B -m scripts.release.build \
  --sha "$SHA" --output "$PWD/generated-artifacts/candidate"
python -B -m scripts.release.preflight \
  --release "$PWD/generated-artifacts/candidate/release" --expected-sha "$SHA"
python -B -m scripts.release.smoke \
  --release "$PWD/generated-artifacts/candidate/release" --expected-sha "$SHA"
```

Build steps: clean committed snapshot → `npm ci --ignore-scripts` → existing
production build/fixture exclusion check → private-source/frontend check →
`uv build --all-packages --wheel` using the selected Python → locked, hashed,
non-development dependency export → explicit payload copy → manifest → normalized tar.
Build subprocesses inherit only PATH/HOME and fixed tooling settings, not
application secrets or vendor flags. They may contact public package registries;
they never start a product worker or contact product vendors.

Outputs are ignored by Git and deployment:

- `release.tar`: **private server artifact**, never a public download, client
  asset, Library asset or public CI artifact. It contains confidential packs.
- `SHA256SUMS`: archive integrity checksum, to record with the reviewed SHA.
- `release/manifest.json`: source SHA/epoch, actual tool versions, locked
  dependency versions/hash, instruction version/scope, Alembic head, public/
  context/report protocols, configuration version and per-file SHA-256 hashes.
- `release/wheels/`: core, web and worker wheels; `client/dist/` only contains
  browser assets. Both services share this coordinated private release bundle.
- `runtime-requirements.txt`: pinned hashed third-party runtime requirements.

The instruction loader validates the already-approved Internal Medicine
development subset explicitly; the manifest records that scope. This is not
evidence of all-specialty or production readiness. No source pack is modified.
The added frontend check detects pack paths, YAML/source maps and long exact
private-source lines, and the existing fixture guard still runs. These are
regressions, not a replacement for #46's cross-layer privacy assurance.

### Reproducibility proof

Create two **detached, clean** temporary checkouts of the same SHA using Git,
with the same exact toolchain and dependencies. Run the build command separately
in each, with different output directories. Compare `release.tar` SHA-256 and
manifest hashes; fail the proof if they differ. `SOURCE_DATE_EPOCH` is the commit
timestamp, and tar order, ownership, modes and timestamps are normalized.
Do not compare arbitrary editor state or reuse a previous `client/dist`.

The manifest is an integrity record, **not a signature or an authorization
service**. A malicious actor able to replace both a payload and its manifest
can recompute hashes. Verify an independently recorded approved archive checksum
and SHA before extracting/installing; #48 owns release provenance/attestation.

## Install and start without hidden activation

On a separately approved, dedicated runtime, first validate the downloaded
archive against its independently trusted checksum. Never install an untrusted
archive merely because its adjacent checksum agrees.

Use the target's actual managed Python interpreter, not a PYTHONPATH workaround.
The isolated document parser ignores PYTHONPATH. After verifying the archive:

```sh
# Initial bootstrap of the pinned runtime dependencies, into the selected interpreter:
uv pip install --python /approved/python --require-hashes \
  -r /approved/release/runtime-requirements.txt
cd /approved/release
/approved/python -B -m scripts.release.install \
  --release "$PWD" --expected-sha REVIEWED_SHA --python /approved/python
/approved/python -B -m scripts.release.run \
  --release "$PWD" --expected-sha REVIEWED_SHA --profile mock-web --port 8000
```

The Python installer needs the pinned runtime dependencies (including Pydantic)
available first so it can validate the manifest. It verifies interpreter/uv
versions and payloads, then installs the wheels with `--no-deps --reinstall`.
Reinstallation is essential: all workspace distributions currently have version
0.1.0, so comparing package version strings alone cannot prove the installed SHA.
The runner checks installed package bytes against the wheels before starting.
Do not install into the preserved demo's interpreter during rehearsal.

`mock-web` starts **one localhost-only Uvicorn process**, without a database URL,
auth secrets or worker. It is an explicitly named offline test profile, not
live staging. A separate profile cannot accidentally inherit those mock settings.
The supervisor propagates TERM/INT, stops siblings on any child exit, enforces
readiness and shutdown deadlines, kills remaining process groups and never
restarts indefinitely. Child content logs are not forwarded.

The live topology is decided (D1 in [decisions](DECISIONS.md#release-and-pilot-operations)):
one Reserved VM runs **one web process only**; the agent is a LiveKit Cloud hosted
agent. The bundled web-plus-worker arrangement from #93 is a local development
and testing tool only, and `process_environment("worker", ...)` refuses any
`APP_ENV` other than `development`. `packaging/replit-staging.toml.example` is the
web-only reference configuration, not applied workspace configuration. Its run
command uses the live web profile (`--profile staging`: one `uvicorn --workers 1`,
no migration, no agent), which exits 2 while
[the release runbook](RELEASE_RUNBOOK.md) section 1 has open blocker codes.
Do not activate it or substitute the mock profile for live staging.
Web and worker environment allowlists are separate; only explicitly supplied
values reach either process. The future owner-approved release must reconcile
all required settings with that release's actual code before enabling sessions.

## Offline smoke and compatibility

The smoke command verifies the payload, extracts the built wheels into disposable
test space, and starts the packaged web code with explicit mock settings and no
inherited credentials. It checks health, public configuration, unavailable auth,
frontend routes/assets, denied instruction-pack access and rejected foreign
origins, then shuts down. This extraction is a test technique, not a deployment
install method. No worker, browser media, real account or vendor call is involved.

```sh
python -B -m scripts.release.preflight \
  --release CURRENT --expected-sha CURRENT_SHA \
  --peer WORKER_RELEASE --peer-sha CURRENT_SHA
# The peer must be built from the same reviewed SHA; a different --peer-sha now
# fails (peer_sha_mismatch). Under decision D1 the agent is a LiveKit build: check
# its staged identity with --agent-build (docs/LIVEKIT_DEPLOY.md, step 4).
python -B -m scripts.release.preflight \
  --release CURRENT --expected-sha CURRENT_SHA --staging
# Expected exit 2 and fixed blockers; never reinterpret this as ready.
```

Mismatch checks cover instruction scope/version, schema revision, public/private
context/report protocols, dependency lock and configuration version. Production
worker and HTTP-loopback guards are tested unchanged. This does not establish a
new production-worker contract.

## Database ownership and disposable verification

`check_database(connection, revision)` in `scripts/release/preflight.py` accepts
an explicitly supplied idle PostgreSQL connection. It starts a read-only
transaction, checks exactly one Alembic revision and expected table column names,
then finishes without migration, stamping or repair. A revision match is not a
complete database equivalence proof: provider-managed objects and broader drift
remain part of the release contract.

```sh
python -m pytest tests/test_release_database.py -q
```

These tests reuse the existing fixture that owns a temporary PostgreSQL cluster/
database and never reads application database settings. They apply the existing
reviewed migrations, check readiness, downgrade the **empty disposable database**,
upgrade again, and detect drift without repairing it. No data-preserving downgrade
of a populated database is claimed.

Replit documents managed schema application during Publish:
`https://docs.replit.com/features/data-and-storage/publish-database-changes`.
An external PostgreSQL database is outside that mechanism. The current app is
unpublished, so no production schema mode or staging connection was inferred.
There is no verified contract that schema publishing updates Alembic history
rows. **Do not run both systems independently.** For a managed database, do not
add Alembic DDL to build/start hooks. Before staging, an owner must approve and
verify one schema authority plus Alembic-version compatibility. The preflight
must fail on unknown/mismatched state rather than stamp it to pass.

## Offline rollback rehearsal

```sh
python -B -m scripts.release.rollback \
  --current CURRENT --current-sha CURRENT_SHA \
  --target PREVIOUS --target-sha PREVIOUS_SHA
```

Both artifacts are verified independently. Compatibility must match before
anything starts. In an owned temporary directory, the rehearsal starts/checks
the current artifact, atomically switches a temporary pointer to the previous
artifact, then starts/checks it. It changes no deployed pointer or database.
Unit tests also exercise two synthetic candidate revisions and incompatible
schema/protocol/instruction targets.

There is no known-good deployed release yet. Future real rollback requires #48's
approved previous artifact, schema compatibility, admission stop/drain, operator,
and post-rollback checks. Restart loses in-memory tickets/reports; no resumption
or transparent recovery is promised. Never automatically downgrade a live database.

## GitHub promotion and remaining approvals

The existing PR CI stays authoritative and unchanged: exact-SHA Python, client,
governance, security, dependency checks and `required-ci`, followed by independent
human review/merge. New tests are picked up by the existing discovery rules.
After a human merge, build the exact selected merge SHA and record its artifact
hashes. This issue creates no release event trigger, artifact uploader, webhook
or deployment credential.

Replit metadata reports this project unpublished. Public documentation describes
Reserved VM and private access options; it does not prove this company's account
entitlement. No supported account-authorized automated publishing mechanism has
been demonstrated. A human-operated Publish procedure remains the fallback:
verify private access and billing permissions, select the exact approved artifact,
verify checksum/manifest and schema authority, obtain publish approval, then
publish and run separately authorized smoke checks. Do not perform those steps
under this preparatory approval.

Before a real staging session: owner approval of production-worker and loopback
contracts; private tester access; one-instance/process settings; dedicated stage
database and credentials; managed-schema decision; #46/#47 readiness evidence;
version alignment; budget; explicit vendor and publication authorization.
#49 and separate production approval still follow. The demo remains preserved
and the previously paused live rehearsal remains paused.
