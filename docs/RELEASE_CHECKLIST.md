# Release checklist and record (#48)

Copy this checklist into the release's tracking issue for each candidate. Fill
it with identifiers, hashes, links and yes/no results only. Never paste
secrets, connection strings, applicant content, transcripts, reports or
faculty pack text.

**This checklist does not claim release readiness.** At the #48 baseline every
blocker in [runbook section 1](RELEASE_RUNBOOK.md#1-release-blockers) is open,
and the pilot QA and signoff items owned by #49 are pending. A completed
checklist is evidence for the owner's decision, not the decision itself.

## A. Release record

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
| Agent artifact identity (LiveKit build or image digest under option A; same bundle under option B) | Not available until runbook B1 and B2 are resolved |
| Hosting option approved by the owner (runbook section 4) | Pending owner decision |
| OD-11 procedure approved by the owner (runbook section 5) | Pending owner decision |
| Rollback target: previous known-good SHA and archive SHA-256 | None yet; there is no known-good deployed release |
| Target environment and the owner's explicit authorization for it | |
| Release owner / operator (runbook section 9) | |

## B. Artifact checks (every candidate)

- [ ] Built from a clean checkout of the reviewed SHA with the pinned toolchain
      (`scripts.release.build`).
- [ ] Fresh-clone reproducibility: two independent builds produce identical
      `release.tar` SHA-256 and manifests (runbook section 6).
- [ ] `scripts.release.preflight` passes integrity for the candidate.
- [ ] `preflight --peer` passes for the web and agent artifacts of this release.
- [ ] `scripts.release.smoke` passes (offline, mock settings, no worker).
- [ ] `scripts.release.rollback` rehearsal passes against the recorded rollback
      target, when one exists.
- [ ] `preflight --staging` reports no blockers. **At the #48 baseline it exits 2.**
- [ ] Disposable migration and downgrade rehearsal passes on Linux with
      PostgreSQL: `pytest tests/test_release_database.py`.

## C. Configuration and privacy evidence (link, do not copy)

| Area | Evidence | Status at #48 baseline |
| --- | --- | --- |
| Production rejects mock and development-audio modes and exposes no debug or development surface | `web/tests/test_http_security.py` (`test_production_rejects_mock_and_development_audio_modes`, `test_production_exposes_no_debug_schema_or_development_surface`), `core/tests/test_shared_config.py::test_production_mock_mode_is_rejected`, `web/tests/test_web_development_audio.py::test_disabled_and_production_routes_are_unavailable_before_body_validation` | On `main`; CI |
| Agent production guards remain in place | `tests/test_release_manifest.py::test_original_worker_production_and_loopback_guards_remain`, `agent/tests/test_audio_runtime.py::test_runtime_refuses_non_development_or_mock_settings_before_provider_construction`, `agent/tests/test_agent_config.py::test_production_agent_disallows_insecure_urls` | On `main`; CI |
| Release blockers keep staging closed | `tests/test_release_manifest.py::test_staging_blockers_name_every_unresolved_release_decision` | Added by #48 |
| Version and protocol mismatch refuse release or rollback | `tests/test_release_manifest.py::test_rollback_rejects_incompatible_contracts` | On `main`; CI |
| Cross-layer privacy regression gate | [Privacy verification (#46)](PRIVACY_VERIFICATION.md) | Merged; Linux/PostgreSQL run and provider readback **pending** |
| Synthetic end-to-end journey and failure suite | #47, [PR #104](https://github.com/MuneebHoda/ShortCoat/pull/104) (`docs/E2E_VERIFICATION.md` on that branch) | **Open draft; not merged** |
| HTTP security and production-mode safeguards | [HTTP security (#37)](HTTP_SECURITY.md) | Merged |
| Report delivery and PDF | [Report delivery (#39)](REPORT_DELIVERY.md), [client reports (#44, #97)](../client/REPORTS.md) | Merged |
| Vendor interfaces, retention and quotas | [LiveKit](vendor/LIVEKIT.md), [Soniox](vendor/SONIOX.md), [Anthropic](vendor/ANTHROPIC.md), [audio-only readiness](vendor/AUDIO_ONLY_READINESS.md), [Boston Health AI](BOSTON_HEALTH_AI_INTEGRATION.md) | Documentation evidence only; **account readback pending** (OD-07, OD-08) |
| LiveKit production project: observability off, no recording, Egress or log drain | Account readback per [privacy verification](PRIVACY_VERIFICATION.md#evidence-boundaries-and-remaining-acceptance-work) | **Pending** |
| Private access: anonymous and uninvited users denied | Operator readback per [Replit development](REPLIT_DEVELOPMENT.md) section 5 | **Pending** |

## D. Release procedure (only after section A is complete and the owner authorizes this environment)

- [ ] Maintenance window announced; drain confirmed (runbook 5.3).
- [ ] Schema applied through the approved schema authority, if changed; read-only
      `check_database` passes.
- [ ] Agent deployed, then web (or the single bundle restarted under option B).
- [ ] Live synthetic smoke passed, separately authorized
      ([Replit development](REPLIT_DEVELOPMENT.md) section 6).
- [ ] No new instruction-mismatch analytics events since the deploy.
- [ ] Owner confirms reopening.

## E. Pending pilot QA and signoff (owned by #49, not by #48)

These are not satisfied by any #48 artifact:

- [ ] Device matrix from Technical Specification 18 (iPhone Safari, Android
      Chrome, iPad Safari, macOS Safari and Chrome, Windows Chrome, Edge and
      Firefox), including earphones versus speaker, interruptions, pauses,
      network drop and phone lock.
- [ ] Latency against PRD 8 (median 1.5 s, p90 3 s) and report time (median
      40 s), measured with real providers in a separately authorized synthetic run.
- [ ] Five simultaneous interviews against actual vendor quotas.
- [ ] Data saver on mobile data, PDF on iOS and Android, allowance-used path and
      admin grant, concurrency limit reached.
- [ ] Full 15-minute and 30-minute runs.
- [ ] `docs/QA_CHECKLIST.md` (not supplied; OD-03) or its #49 replacement.
- [ ] Pilot release signoff by the owner.
