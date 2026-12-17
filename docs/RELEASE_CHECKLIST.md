# Release checklist and record (#48)

Copy this checklist into the release's tracking issue for each candidate. Fill
it with identifiers, hashes, links and yes/no results only. Never paste
secrets, connection strings, applicant content, transcripts, reports or
faculty pack text.

**V2 is the production release target.** [Runbook section 1](RELEASE_RUNBOOK.md#1-release-blockers)
tracks the remaining deployment, privacy and acceptance gates. The owner
reviews the completed record to authorize release.

Companion documents:

- [Pilot setup checklist](PILOT_SETUP_CHECKLIST.md): provisioning steps and the
  readback evidence for each (Replit, secrets by process, PostgreSQL and the
  manual migration, LiveKit, Soniox, Anthropic, privacy notice).
- [Live smoke test](LIVE_SMOKE_TEST.md): the synthetic live test, first against
  `matchwise-dev`, then the production subset; latency and report time as
  numbers only.
- [Owner decisions D1 to D6](DECISIONS.md#release-and-pilot-operations).

## A. Release record

[FR-31 is deferred](DECISIONS.md#fr-31-release-scope) for all releases. Do not
report automatic distress pauses as implemented or tested. Student controls
and review of the features being released remain required.

| Field | Value |
| --- | --- |
| Reviewed Git SHA (40 characters) | |
| Merged PR and passing `required-ci` run for that SHA | |
| `release.tar` SHA-256, recorded outside the artifact (for example in this issue, by a human) | |
| Manifest: `instruction_version` / `instruction_scope` | |
| Manifest: `schema_revision` (Alembic head) | |
| Manifest: public / context / report protocol | |
| Manifest: `configuration_version` and `dependency_lock` | |
| Manifest: tool versions (python, uv, node, npm) | |
| Agent artifact identity under Option A: `agent-build.json` from `scripts.release.agent_image stage` (Git SHA, `instruction_version`, `context_sha256`), `preflight --agent-build` result, and the LiveKit version ID whose `git_commit` and `instruction_version` attributes match ([LiveKit deploy](LIVEKIT_DEPLOY.md) steps 4 and 7) | Available after #106 (PR #108) and PR #110 |
| Web and agent built from the **same** reviewed SHA (record both; runbook 5.2) | |
| Worker engine and rollback readback | V2 selected for release. Record V2 and V1 synthetic session indicators. |
| Safety and privacy acceptance for the features being released | |
| Isolated real-provider acceptance and timings (#175) | |
| Hosting option (runbook section 4) | **Option A, decided by Taha 2026-11-12 (D1)** |
| Release and rollback order (runbook section 5) | **Decided by Taha 2026-11-12 (D3, resolves OD-11)**; pause and count code pending |
| Schema authority | **Alembic only, decided by Taha 2026-11-12 (D4)**; Replit managed schema publishing off |
| Pilot concurrency | `MAX_CONCURRENT_INTERVIEWS=3` (D5) |
| Rollback target: previous known-good SHA and archive SHA-256 | None yet; there is no known-good deployed release |
| Target environment and the owner's explicit authorization for it | |
| Release owner / operator (runbook section 9) | |

## B. Artifact checks (every candidate)

For [component releases](COMPONENT_RELEASES.md), retain the coordinated
baseline record and attach the three independent pins, both rehearsal results
and all three readbacks privately. Mixed revisions require the component
checks for each direction. These checks cannot waive the same-SHA admission
rule for the API and worker. All staging, privacy and live requirements apply.

- [ ] Built from a clean checkout of the reviewed SHA with the pinned toolchain
      (`scripts.release.build`).
- [ ] Fresh-clone reproducibility: two independent builds produce identical
      `release.tar` SHA-256 and manifests (runbook section 6).
- [ ] `scripts.release.preflight` passes integrity for the candidate.
- [ ] `preflight --agent-build` passes for the web and hosted worker context.
- [ ] `scripts.release.smoke` passes (offline, mock settings, no worker).
- [ ] `scripts.release.rollback` rehearsal passes against the recorded rollback
      target, when one exists.
- [ ] `preflight --staging` reports no blockers. **It exits 2 while B1, B5 or
      B6 is open.**
- [ ] Disposable migration and downgrade rehearsal passes on Linux with
      PostgreSQL: `pytest tests/test_release_database.py`.

## C. Configuration and privacy evidence (link, do not copy)

| Area | Evidence | Status at #48 baseline |
| --- | --- | --- |
| Production rejects mock and development-audio modes and exposes no debug or development surface | `web/tests/test_http_security.py` (`test_production_rejects_mock_and_development_audio_modes`, `test_production_exposes_no_debug_schema_or_development_surface`), `core/tests/test_shared_config.py::test_production_mock_mode_is_rejected`, `web/tests/test_web_development_audio.py::test_disabled_and_production_routes_are_unavailable_before_body_validation` | On `main`; CI |
| Agent production guards remain in place | `tests/test_release_manifest.py::test_original_worker_production_and_loopback_guards_remain`, `agent/tests/test_audio_runtime.py::test_runtime_refuses_non_development_or_mock_settings_before_provider_construction`, `agent/tests/test_agent_config.py::test_production_agent_disallows_insecure_urls` | On `main`; CI |
| Release blockers keep staging closed | `tests/test_release_manifest.py::test_staging_blockers_name_every_unresolved_release_decision`, `::test_recorded_owner_decisions_clear_only_their_own_blockers` | Added by #48 |
| Live web profile is one process, no migration, no agent; unsafe settings refused | `tests/test_release_manifest.py::test_live_web_profile_is_one_uvicorn_worker_without_migrations_or_agent`, `::test_live_web_profile_refuses_unsafe_settings`, `::test_replit_reference_configuration_is_web_only_without_migrations` | Added by #48 |
| Bundled worker is development-only (D1) | `tests/test_release_manifest.py::test_bundled_worker_environment_is_development_only` | Added by #48 |
| Production student journey, privacy acknowledgement and live report composition | #114 and #115 bound runtime and report pipeline tests | Merged. Hosted acceptance pending. |
| Provisioning readback (Replit, secrets, database, LiveKit, Soniox, Anthropic, privacy notice) | [Pilot setup checklist](PILOT_SETUP_CHECKLIST.md) step 10 table | **Pending** |
| Version and protocol mismatch refuse release or rollback | `tests/test_release_manifest.py::test_rollback_rejects_incompatible_contracts` | On `main`; CI |
| Cross-layer privacy regression gate | [Privacy verification (#46)](PRIVACY_VERIFICATION.md) | Merged; Linux/PostgreSQL run and provider readback **pending** |
| Synthetic end-to-end journey and failure suite | #47, [PR #104](https://github.com/MuneebHoda/ShortCoat/pull/104) (`docs/E2E_VERIFICATION.md` on that branch) | **Open draft; not merged** |
| HTTP security and production-mode safeguards | [HTTP security (#37)](HTTP_SECURITY.md) | Merged |
| Report delivery and PDF | [Report delivery (#39)](REPORT_DELIVERY.md), [client reports (#44, #97)](../client/REPORTS.md) | Merged |
| Vendor interfaces, retention and quotas | [LiveKit](vendor/LIVEKIT.md), [Soniox](vendor/SONIOX.md), [Anthropic](vendor/ANTHROPIC.md), [audio-only readiness](vendor/AUDIO_ONLY_READINESS.md), [Boston Health AI](BOSTON_HEALTH_AI_INTEGRATION.md) | Documentation evidence only; **account readback pending** (OD-07, OD-08) |
| LiveKit production project: observability off, no recording, Egress or log drain | Account readback per [privacy verification](PRIVACY_VERIFICATION.md#evidence-boundaries-and-remaining-acceptance-work) | **Pending** |
| Private access: anonymous and uninvited users denied | Operator readback per [Replit development](REPLIT_DEVELOPMENT.md) section 5 | **Pending** |

## D. Release procedure (only after section A is complete and the owner authorizes this environment)

Order D3 (runbook 5.3); rollback uses the same order (runbook 5.4).

- [ ] Admission pause on (admin dashboard "Release admission"); a test start
      shows "Interviews are temporarily paused. Please try again later." (#109)
- [ ] Drain: `GET /api/admin/admission` reads `"pending": 0, "started": 0`.
- [ ] Schema applied by hand with Alembic while drained, if changed; read-only
      `check_database` passes ([pilot setup checklist](PILOT_SETUP_CHECKLIST.md)
      step 5).
- [ ] Agent staged and deployed for the reviewed SHA; `preflight --agent-build`
      passed; `lk agent versions --attribute git_commit=SHA --attribute
      instruction_version=V` shows the production version.
- [ ] Web deployed for the same SHA (web-only profile).
- [ ] [Live smoke test](LIVE_SMOKE_TEST.md) production subset passed, separately
      authorized; results table attached.
- [ ] No new instruction-mismatch analytics events since the agent deploy.
- [ ] Owner confirms reopening; admission pause off; `GET /api/admin/admission`
      reads `"paused": false`.

## E. Pending pilot QA and signoff (owned by #49, not by #48)

These are not satisfied by any #48 artifact:

- [ ] Device matrix from Technical Specification 18 (iPhone Safari, Android
      Chrome, iPad Safari, macOS Safari and Chrome, Windows Chrome, Edge and
      Firefox), including earphones versus speaker, interruptions, pauses,
      network drop and phone lock.
- [ ] Latency against PRD 8 (median 1.5 s, p90 3 s) and report time (median
      40 s), measured with real providers in a separately authorized synthetic run
      ([live smoke test](LIVE_SMOKE_TEST.md) section 4).
- [ ] Three simultaneous interviews (D5) against actual vendor quotas; five only
      after Soniox confirms the capacity in writing.
- [ ] Data saver on mobile data, PDF on iOS and Android, allowance-used path and
      admin grant, concurrency limit reached.
- [ ] Full 15-minute and 30-minute runs.
- [ ] `docs/QA_CHECKLIST.md` (not supplied; OD-03) or its #49 replacement.
- [ ] Pilot release signoff by the owner.
