# Open decisions and source gaps

The private repository is **MuneebHoda/ShortCoat**. The bootstrap request overrides
older recommendations to create an organization or invite maintainers. No
organization, paid subscription, collaborator invitation, deployment or optional
external integration was created by the bootstrap agent. The later follow-up
observed CodeRabbit activity and preserves its current settings, as recorded in
[INTEGRATION_REGISTRY.md](INTEGRATION_REGISTRY.md). The user approved importing the newly supplied
handover documents and preserving the core/Internal Medicine packs unchanged. Their Matchwise product name and
Python package names remain unchanged.
Repository naming does not decide public branding, trademarks or domains.

The current operating decision is to stay private on the current plan, with
automatic CI and human issue approval, scope review and merge decisions. Pro
activation is not a prerequisite. Labels record state but cannot independently
authorize work. Start approved work using [the issue guide](START_APPROVED_ISSUE.md).

The handover now supplies `PROMPT_ARCHITECTURE.md`, `DECISIONS.md`, milestone task
documents, vendor notes and core/Internal Medicine packs. Those are no longer
missing-source blockers. Milestone tasks are unapproved planning material subject
to the root one-issue workflow; their broader scopes do not authorize work. The
nested execution configuration and competing agent policy are not activated.

Remaining gaps block the affected features, **not repository bootstrap**. Work is
tracked in [INITIAL_BACKLOG.md](INITIAL_BACKLOG.md). Backlog is not approval.

| ID | Decision or missing evidence | Affected work |
| --- | --- | --- |
| OD-01 | Prompt Architecture is supplied and controlling for prompts, selection, scoring, live turns and latency. Review its remaining proposed/default team decisions before affected implementation: program-type weights, optional selection settings, blocked items, IMG wording and final score display. | [B01](https://github.com/MuneebHoda/ShortCoat/issues/2); affected settings in [B04](https://github.com/MuneebHoda/ShortCoat/issues/5)/[B11](https://github.com/MuneebHoda/ShortCoat/issues/12). |
| OD-02 | Core/Internal Medicine packs are supplied and must remain byte-for-byte unchanged. General Surgery content is absent; obtain authorized material or a separately approved draft task before treating it as a runtime-ready specialty. | [B01](https://github.com/MuneebHoda/ShortCoat/issues/2), [B03](https://github.com/MuneebHoda/ShortCoat/issues/4); FR-43–47. |
| OD-03 | The handover supplies the instruction README, Boston integration notes and milestone tasks replacing BUILD_PROMPT. NEXT_STEPS and QA_CHECKLIST remain unavailable; no unverified statement about an existing cloud project or completed QA is assumed. | [B01](https://github.com/MuneebHoda/ShortCoat/issues/2)/[B02](https://github.com/MuneebHoda/ShortCoat/issues/3) and future deployment/QA issue. |
| OD-04 | Resolved precedence: supplied Prompt Architecture controls code selection, scripted delivery and score math/display during testing. Technical Spec §7.4 legacy examples are superseded; do not implement them. Remaining proposed defaults still need owner review. | [B01](https://github.com/MuneebHoda/ShortCoat/issues/2), [B04](https://github.com/MuneebHoda/ShortCoat/issues/5), [B11](https://github.com/MuneebHoda/ShortCoat/issues/12). |
| OD-05 | PRD §8 promises partial reports when interviews cannot continue; Technical Spec §4.9 says disconnect and agent-crash paths deliver no report. Decide supported failure cases. | [B01](https://github.com/MuneebHoda/ShortCoat/issues/2), [B05](https://github.com/MuneebHoda/ShortCoat/issues/6), [B11](https://github.com/MuneebHoda/ShortCoat/issues/12). |
| OD-06 | Verify Boston Health AI package access, compatible LiveKit versions, audio handoff, expression syntax, regions, quality controls, availability, pricing and written retention terms. No plugin contract is assumed. | [B02](https://github.com/MuneebHoda/ShortCoat/issues/3); FR-62–65. |
| OD-07 | Verify Soniox STT/TTS, timings/disfluencies and voice; LiveKit grants, captions, audio, text input, observability and webhook APIs; model identifiers and prices. | [B02](https://github.com/MuneebHoda/ShortCoat/issues/3), [B07](https://github.com/MuneebHoda/ShortCoat/issues/8); FR-15–17, 24–25, 37, 66. |
| OD-08 | Approve privacy language and retention commitments. Technical Spec §17 links visitor IDs and stable user hashes: this is pseudonymous, not unlinked anonymous analytics. | [B01](https://github.com/MuneebHoda/ShortCoat/issues/2)/[B02](https://github.com/MuneebHoda/ShortCoat/issues/3); FR-3, 48–53, 66. |
| OD-09 | Prove uploads cannot spool to disk. Reconcile §8’s 30-minute pre-start store with §10.2’s lifetime table, browser cleanup, logs and host/vendor retention. | [B10](https://github.com/MuneebHoda/ShortCoat/issues/11); FR-11–12, 30, 42. |
| OD-10 | Define the personal-code alphabet/mapping. Technical Spec §11.1 combines base32 and ambiguous-character exclusion without specifying the transformation. | [B08](https://github.com/MuneebHoda/ShortCoat/issues/9); FR-1–4. |
| OD-11 | Define coordinated API/agent rollout and rollback with matching `instructionVersion` and schemas. The in-memory ticket store limits scaling. | Future separately approved deployment issue. |
| OD-12 | `MuneebHoda` has admin access and `tahanasim11` has write permission. Both are now in base-branch CODEOWNERS after the owner merged PR #13. | Independent review is available. Humans review follow-up #21 and decide its merge; the author cannot self-approve. |
| OD-13 | The owner has decided to continue privately on the current plan. `main.protected` is false; branch protection and required-review enforcement are unavailable. CODEOWNERS recognition does not activate those protections. | Known limitation for [follow-up #21](https://github.com/MuneebHoda/ShortCoat/issues/21), not a blocker to approved work. CI runs automatically; humans approve scope and decide merges. No plan change is required or authorized. |
| OD-14 | Private Project creation is blocked by missing token project scope. | Human runs `gh auth refresh -h github.com -s project`; then create and verify a private Project. |
| OD-15 | Separately authorize any optional service receiving private source, faculty content or credentials. | [INTEGRATION_REGISTRY.md](INTEGRATION_REGISTRY.md). |

Resolve each item through evidence and a scoped approved issue. Passing scaffold
CI neither resolves product contracts nor proves production readiness.
