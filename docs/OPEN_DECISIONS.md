# Open decisions and source gaps

The private repository is **MuneebHoda/ShortCoat**. The bootstrap request overrides
older recommendations to create an organization or invite maintainers. No
organization, paid subscription, collaborator invitation, deployment or optional
external integration was created by the bootstrap agent. The later follow-up
observed CodeRabbit activity and preserves its current settings, as recorded in
[INTEGRATION_REGISTRY.md](INTEGRATION_REGISTRY.md). The user approved importing the newly supplied
handover documents and preserving the core/Internal Medicine packs unchanged.
The imported specifications retain their historical Matchwise working name, and
internal `matchwise_*` Python package names remain unchanged.

On 2026-11-06 the owner explicitly selected **ShortCoat** as the visitor-facing
product name while approving the interactive landing-page plan, implemented in
[#70](https://github.com/MuneebHoda/ShortCoat/issues/70). The default public
`appName`, HTML metadata and development display name follow that decision;
explicit `APP_NAME` configuration overrides remain supported. This branding
decision does not establish trademark or domain availability and does not change
the protected specifications or instruction packs.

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
| OD-01 | Owner approved the supplied selection defaults and bounded exhaustion behavior for development; see decisions 2 and 7 below. Final student score visibility and later calibration remain deferred. | [#5](https://github.com/MuneebHoda/ShortCoat/issues/5), [#12](https://github.com/MuneebHoda/ShortCoat/issues/12), [#34](https://github.com/MuneebHoda/ShortCoat/issues/34). |
| OD-02 | Owner approved IM-only availability for the first development interview. General Surgery remains unavailable/coming soon until authorized content exists; strict validation and unchanged packs remain required. See decision 1. | [#4](https://github.com/MuneebHoda/ShortCoat/issues/4), [#7](https://github.com/MuneebHoda/ShortCoat/issues/7), [#23](https://github.com/MuneebHoda/ShortCoat/issues/23); content remains [#24](https://github.com/MuneebHoda/ShortCoat/issues/24). |
| OD-03 | The handover supplies the instruction README, Boston integration notes and milestone tasks replacing BUILD_PROMPT. NEXT_STEPS and QA_CHECKLIST remain unavailable; no unverified statement about an existing cloud project or completed QA is assumed. | [B01](https://github.com/MuneebHoda/ShortCoat/issues/2)/[B02](https://github.com/MuneebHoda/ShortCoat/issues/3) and future deployment/QA issue. |
| OD-04 | Resolved precedence: supplied Prompt Architecture controls code selection, scripted delivery and score math/display during testing. Technical Spec §7.4 legacy examples are superseded; do not implement them. Owner-approved gap resolutions are recorded below. | [#5](https://github.com/MuneebHoda/ShortCoat/issues/5), [#12](https://github.com/MuneebHoda/ShortCoat/issues/12), [#34](https://github.com/MuneebHoda/ShortCoat/issues/34). |
| OD-05 | Owner approved evidence/state-dependent partial reports and sparse results; see decision 7. Lost agent state cannot be recovered, and no content persistence is authorized. | [#6](https://github.com/MuneebHoda/ShortCoat/issues/6), [#12](https://github.com/MuneebHoda/ShortCoat/issues/12), [#35](https://github.com/MuneebHoda/ShortCoat/issues/35), [#39](https://github.com/MuneebHoda/ShortCoat/issues/39), [#44](https://github.com/MuneebHoda/ShortCoat/issues/44). |
| OD-06 | Boston avatar SDK/version/terms remain unverified. The [updated vendor question list](BOSTON_HEALTH_AI_INTEGRATION.md) distinguishes handover statements from public evidence; no package or method is invented. Keep `AVATAR_MODE=none`, independent of the pending avatar. | [#3](https://github.com/MuneebHoda/ShortCoat/issues/3) evidence; [#41](https://github.com/MuneebHoda/ShortCoat/issues/41) future integration; FR-62–65. |
| OD-07 | Public interfaces, release constraints and prices were checked on 2026-11-03; see [audio readiness](vendor/AUDIO_ONLY_READINESS.md), [LiveKit](vendor/LIVEKIT.md), [Soniox](vendor/SONIOX.md) and [Anthropic](vendor/ANTHROPIC.md). Exact model IDs exist, but explicit speech defaults and Claude request/cache/role adapters are required. Account access, region/retention/quotas, filler preservation and measured live behavior remain unverified; Soniox's public TTS concurrency of three does not establish five-interview capacity. | [#23](https://github.com/MuneebHoda/ShortCoat/issues/23)/[#26](https://github.com/MuneebHoda/ShortCoat/issues/26)/[#28](https://github.com/MuneebHoda/ShortCoat/issues/28) can use documented contracts/fakes when separately approved; [#3](https://github.com/MuneebHoda/ShortCoat/issues/3)/[#48](https://github.com/MuneebHoda/ShortCoat/issues/48)/[#49](https://github.com/MuneebHoda/ShortCoat/issues/49) retain evidence/live/release gates. |
| OD-08 | Owner approved truthful pseudonymous, content-free metadata wording and the existing indefinite metadata retention; see decision 8. Vendor retention/observability evidence remains unresolved under #3 before affected live use and pilot readiness. | [#3](https://github.com/MuneebHoda/ShortCoat/issues/3), [#27](https://github.com/MuneebHoda/ShortCoat/issues/27), [#30](https://github.com/MuneebHoda/ShortCoat/issues/30), [#40](https://github.com/MuneebHoda/ShortCoat/issues/40), [#46](https://github.com/MuneebHoda/ShortCoat/issues/46). |
| OD-09 | Owner approved separate memory lifetimes and live-only CV-removal propagation; see decisions 5 and 8. Proving no upload spooling and enforcing cleanup remain implementation gates, not verified facts. | [#11](https://github.com/MuneebHoda/ShortCoat/issues/11), [#29](https://github.com/MuneebHoda/ShortCoat/issues/29), [#33](https://github.com/MuneebHoda/ShortCoat/issues/33), [#35](https://github.com/MuneebHoda/ShortCoat/issues/35), [#39](https://github.com/MuneebHoda/ShortCoat/issues/39). |
| OD-10 | Owner approved the exact personal-code alphabet/mapping; see decision 6. Logout/session-revocation semantics remain a scoped blocker before authentication implementation. | [#9](https://github.com/MuneebHoda/ShortCoat/issues/9) and dependent authenticated features. |
| OD-11 | **Resolved 2026-11-12 by Taha (decision D3 in [DECISIONS](DECISIONS.md#release-and-pilot-operations)).** Release and rollback order: pause new starts, drain, apply schema changes if any (Alembic, by hand, D4), deploy the agent, deploy the web, run the synthetic smoke, reopen. No release with interviews in progress except an owner-approved emergency rollback. The in-memory ticket store still requires one web instance. | The procedure is in the [release runbook](RELEASE_RUNBOOK.md) section 5. Admission pause and in-progress counts merged in #111. The obsolete implementation blocker is removed in PR #117; hosted deployment, private access and privacy/end-to-end verification still block staging. |
| OD-12 | `MuneebHoda` has admin access and `tahanasim11` has write permission. Both are now in base-branch CODEOWNERS after the owner merged PR #13. | Independent review is available. Follow-up [PR #22](https://github.com/MuneebHoda/ShortCoat/pull/22) is merged; further PRs require human review and a human merge decision. The author cannot self-approve. |
| OD-13 | The owner has decided to continue privately on the current plan. `main.protected` is false; branch protection and required-review enforcement are unavailable. CODEOWNERS recognition does not activate those protections. | Known limitation for [follow-up #21](https://github.com/MuneebHoda/ShortCoat/issues/21), not a blocker to approved work. CI runs automatically; humans approve scope and decide merges. No plan change is required or authorized. |
| OD-14 | Private Project creation is blocked by missing token project scope. | Human runs `gh auth refresh -h github.com -s project`; then create and verify a private Project. |
| OD-15 | Separately authorize any optional service receiving private source, faculty content or credentials. | [INTEGRATION_REGISTRY.md](INTEGRATION_REGISTRY.md). |

Resolve each item through evidence and a scoped approved issue. Passing scaffold
CI neither resolves product contracts nor proves production readiness.

## Owner-approved issue #2 decisions (2026-11-03)

The owner replied **"Approved"** to the prioritized decision review and its
deferrals for [issue #2](https://github.com/MuneebHoda/ShortCoat/issues/2).
This section records those outcomes for downstream scoped work. It does not
approve another implementation issue, vendor access, spending or deployment.
The protected specifications, imported milestone prompts and confidential packs
remain unchanged. The resolutions below address the identified source conflicts;
they do not verify vendor contracts or claim that the product is implemented.

### 1. General Surgery availability

**Sources:** [PRD](PRD.md), FR-8 and FR-43–47;
[Technical Spec](TECHNICAL_SPEC.md), §§9 and 9.5; OD-02 above.
The sources assume selectable Surgery drafts, but no Surgery pack was supplied.

Enable Internal Medicine only for the first development interview. Show General
Surgery as unavailable/coming soon until authorized content exists. Implement the
approved availability configuration without editing the supplied registry or
waiving validation for any enabled specialty. Waiting for approved material or
separately authorizing faculty draft work remain alternatives; fabricating content
is not permitted. This unblocks #4/#7/#23; #24 owns the deferred content.

### 2. Selection defaults and exhausted pools

**Sources:** [Prompt Architecture](PROMPT_ARCHITECTURE.md), §3 steps 2.1–2.5,
§9 and the reference-draw appendix; [Decisions](DECISIONS.md),
**Team decisions still open (defaults in place)**, items 1–4.

Use the supplied default program/domain weights, optional-item probability 0.5
and category weights, existing blocked-item statuses and existing IMG wording for
development. Filter empty optional categories and renormalize the supplied weights
over eligible categories; if none remain, fill the slot with a regular bank item.
Apply the documented repeat-exhaustion fallback. If nine eligible, distinct items
still cannot be drawn, fail before starting rather than return a short draw or
include blocked items. Distinct means no duplicate item within one interview;
the approved exhaustion fallback may reuse a previous interview's item.

This resolves the proposed settings and empty-pool gap for #5/#34 without changing
faculty content. Waiting for faculty recalibration was the alternative. Later
calibration and final student score visibility remain deferred. The supplied
testing display settings continue to apply to #12.

### 3. Closing, active time and heartbeats

**Sources:** [Technical Spec](TECHNICAL_SPEC.md), §§4.1, 4.6–4.9 and 11.3;
[Prompt Architecture](PROMPT_ARCHITECTURE.md), §3 time budgets.
The normal closing phase conflicts with the rule rejecting close before wind-down;
a fixed `hardStopAt` also needs to remain consistent with paused timers.

Allow code-authorized normal completion when the planned closing phase is reached.
Target-time wind-down handles unfinished interviews. Target and hard-stop timers
use active elapsed time, excluding pauses and disconnected time as specified;
pause and reconnect limits use wall time. Treat a displayed wall-clock deadline as
an estimate that changes with pauses; agent status is authoritative. Continue
progress heartbeats while paused/disconnected with unchanged active elapsed time,
so a permitted pause does not trigger the three-minute abandonment rule.

This is the contract for #6 and relevant #10/#31/#38/#43 wiring. Requiring every
normal completion to wait for target-time wind-down was rejected. Existing caps,
technical-error refunds and trusted counting authority remain required; this does
not authorize refunds based solely on browser claims or change abandonment policy.

### 4. Single-use context and a lost response

**Sources:** [Technical Spec](TECHNICAL_SPEC.md), §4.1 step 3 and §12.2
(delete on first read), versus §4.9 (context-fetch retries).

Keep the ticket single-use. If a response is lost after consumption, fail the
start, release capacity, charge nothing and require a fresh start/ticket. A retry
cannot recover a consumed/expired ticket. Do not introduce a private-context replay
cache or durable queue. A bounded claim/acknowledgement design was the alternative;
it is not approved here. This resolves the handoff gap for #31 and related #38
failure handling without broadening content retention.

### 5. CV profile removal

**Sources:** [PRD](PRD.md), §6 step 5 and FR-12;
[Technical Spec](TECHNICAL_SPEC.md), §8 steps 3–4;
[Prompt Architecture](PROMPT_ARCHITECTURE.md), §§2 and 5.
The planner creates derived fields before profile review, while the evaluator
explicitly receives the original uploads.

Removing a reviewed fact suppresses it from the live interview context and all
derived live questions, red flags and inferred context. The review UI must clearly
explain that the report evaluator still receives the original uploads. Removing
only the displayed item while retaining a derived live question is invalid.
Excluding facts from evaluation too would require a separately approved
source-filtering contract. #11/#29/#33 and #35 input routing must honor this
distinction. Optional uploads can wait until after the first audio interview.

### 6. Personal-code encoding and deferred session details

**Sources:** [Technical Spec](TECHNICAL_SPEC.md), §11.1; OD-10 above;
[#9](https://github.com/MuneebHoda/ShortCoat/issues/9), acceptance criteria.

Use the 32-symbol alphabet `ABCDEFGHJKLMNPQRSTUVWXYZ23456789`. Map successive
five-bit groups of the existing HMAC digest, most-significant bit first, to that
alphabet; take the first eight symbols and display `XXXX-XXXX`. Accept
case-insensitive input with the display hyphen removed; reject other symbols
instead of guessing aliases. Email normalization stays trim/lowercase. Standard
Base32 retaining ambiguous characters was the alternative.

Retain the specified secure, signed 30-day cookie properties, rate limits and
current server-side allowlist/admin checks. **Logout and session-revocation
semantics remain unresolved and block #9 before implementation.** Code-encoding
approval does not resolve those contracts. Email-link mode remains disabled.

### 7. Partial reports, sparse evidence and delivery

**Sources:** [PRD](PRD.md), §8 Reliability, FR-35a and FR-42;
[Technical Spec](TECHNICAL_SPEC.md), §§3.2, 4.9 and 15;
[Prompt Architecture](PROMPT_ARCHITECTURE.md), §7.
Unconditional partial-report wording conflicts with no-report failure paths, and
fixed summary sizes are unsupported for sparse sessions.

Generate partial feedback only from completed answers still available in agent
memory, marked as a partial interview. No completed answers means an explicit
insufficient-evidence message. Lost agent state means no recoverable report; a
closed tab cannot recover content. Permit fewer than two supported strong/weak
entries and nullable unsupported scores/model answers; use not-assessed results
instead of fabricated evidence or filler. Preserve the existing 180-second report
handover bound, bounded acknowledgement/retry/cleanup and the explicit PDF-download
button. The browser may hold a received report in memory until departure.

Unconditional report recovery was rejected because it would require unavailable
state or persistence. Exact transport/envelope implementation remains #39;
this approval does not introduce an ACK wire schema or a new generation deadline.
This unblocks the policy decisions for #12/#35/#39/#44 and relevant failure
transitions. Final student score visibility remains deferred; testing flags apply.

### 8. Privacy wording and memory lifetimes

**Sources:** [PRD](PRD.md), §6 step 3 and FR-48–53;
[Technical Spec](TECHNICAL_SPEC.md), §§8, 10.1–10.4 and 17.
Linked visitor IDs and stable user hashes are pseudonymous; the pre-start store
and browser lifetime also need to be distinguished from ticket transfer/download.

Describe the existing design as **pseudonymous, content-free usage metadata**.
Retain the already-specified indefinite metadata retention. Removing identity
linkage to make analytics anonymous was the alternative and is not selected.
Use separate maximum memory lifetimes: setup context 30 minutes; context ticket
10 minutes; agent content through bounded completion/job end; browser content
until departure. Move/delete superseded copies on transfer and clear on
cancellation/expiry. No content persistence or logging is authorized.

#11/#27/#30/#39/#40/#46 must apply these decisions. Upload no-spooling tests,
cleanup enforcement and vendor retention/production observability evidence remain
unverified implementation/release gates. #3 owns vendor evidence; no zero-retention
claim or handover model/API name becomes verified through this approval.

### Deferred camera contract

**Sources:** [Technical Spec](TECHNICAL_SPEC.md), §4.1 versus §§6.3 and 14.
Use the existing `mw.getCameraMetrics` RPC rather than a second camera-metrics
topic. Keep camera disabled for the initial audio milestone. The answer-only
versus greeting/closing sampling decision was resolved by the owner on
2026-11-12 (sample throughout the interview; see [decisions](DECISIONS.md#camera-presence-42)
and [camera feedback](../client/CAMERA.md)). #39 can use the specified empty response when camera
feedback is disabled. Camera remains local and optional.

## Approved order toward the first audio interview

This sequence uses existing issues, one separately approved implementation issue
at a time. Approval of the sequence is not approval to start those issues.

1. Record these #2 outcomes and retain the explicit blockers above.
2. Resolve the audio subset of [#3](https://github.com/MuneebHoda/ShortCoat/issues/3):
   LiveKit, Soniox and the live-model interfaces, identifiers and applicable data
   terms. Track pending Boston evidence without blocking the verified audio path.
3. [#4](https://github.com/MuneebHoda/ShortCoat/issues/4), then
   [#23](https://github.com/MuneebHoda/ShortCoat/issues/23): validate IM packs and
   add mode-aware settings/public configuration.
4. [#28](https://github.com/MuneebHoda/ShortCoat/issues/28): establish a spoken
   development conversation with `AVATAR_MODE=none`. Start with fakes; a live
   synthetic run needs separate credentials/use authorization. No deployment is
   implied.
5. [#5](https://github.com/MuneebHoda/ShortCoat/issues/5),
   [#6](https://github.com/MuneebHoda/ShortCoat/issues/6), then
   [#34](https://github.com/MuneebHoda/ShortCoat/issues/34): selection, deterministic
   lifecycle and guarded speech produce the structured IM audio interview.
6. Browser access uses [#8](https://github.com/MuneebHoda/ShortCoat/issues/8),
   [#26](https://github.com/MuneebHoda/ShortCoat/issues/26) and
   [#43](https://github.com/MuneebHoda/ShortCoat/issues/43). An initial development
   page can be a scoped first portion of #43; leave its full acceptance criteria
   open until authenticated lifecycle/controls in #31/#38 are ready.

General Surgery (#24), Boston avatar (#41), camera (#42), reports and admin do not
delay the first development audio milestone. Authentication and reports remain
necessary for the complete student journey. Audio-only development is already
settled in [Decisions](DECISIONS.md), **Settled product decisions (summary; details
in the PRD and PROMPT_ARCHITECTURE)**, and [Technical Spec](TECHNICAL_SPEC.md),
§§18–19.4; the legacy AI-selected plan is already superseded by Prompt Architecture.
