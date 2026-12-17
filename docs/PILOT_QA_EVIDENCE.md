# Pilot QA evidence — #49

## Candidate and conclusion

Code reviewed: main `686cc87e4d5e1952b77ee642274d7c77de67ad12`.
This is an offline investigation, not a service audit.
No credentials, Neon, LiveKit, Anthropic or production configuration were accessed.
No live interview, device matrix or hosted rollout/rollback was executed.

**NO-GO for pilot release. #49 is not complete.** Passing repository tests cannot
replace missing manual/device, provider, timing, recovery and owner evidence.
Use [QA_CHECKLIST.md](QA_CHECKLIST.md) as the requirements-derived checklist.

## Code-path findings and confidence

| Area | Verified code/test boundary | Remaining gap |
| --- | --- | --- |
| Browser journey | `client/tests/browser/e2e-journey.spec.ts`, synthetic API and room, real UI/PDF components | Not a real authenticated production-entry LiveKit journey |
| Browser matrix | `client/playwright.config.ts`: headless Chrome, fake media, one worker, no trace/video/screenshots | Safari/Firefox/Edge and physical mobile/audio/network/phone-lock QA not established |
| Accounting | `tests/test_e2e_boundaries.py` composes real routes, sessions and disposable PostgreSQL with fake dispatch/model/speech; refund tests cover trusted server paths | Actual cloud loss/reaper/refund timing not measured |
| Speech evidence | `speech.py` uses SDK playback evidence; v2 does not credit unknown partial playback | Published-audio and browser-audible timing still require real measurements |
| Latency | `latency.py` projects SDK assistant message metrics, ignores missing/invalid e2e metrics, calculates median and nearest-rank p90; `usage.py` passes the summary to metadata | Availability of usable samples on live manually driven speech is unverified; no browser audibility proof; simulated benchmark is not live |
| Delivery metrics | `delivery_timing.py` keeps word counts/timing, not text; `report_pipeline.py` supplies item-level eligibility | Confirmed v2 answer-level eligibility mismatch, Q49-01 below |
| Report | `report_pipeline.py` wires original evaluator context and delivery; generation duration is assigned before awaiting delivery; separate browser/PDF tests | Generation duration alone is not terminal-to-visible-report timing or PDF end-to-end acceptance |
| Release | `scripts/release/preflight.py` checks integrity/compatibility and explicitly retains hosted-worker, private-access and privacy/end-to-end staging blockers | Unit rollback rehearsal is not hosted rollout/rollback; one-process assumptions need deployment verification |
| Optional modes | Camera/media/worker and fallback test suites exist | Actual enabled release configuration and physical-device/provider behavior not verified |
| Safety/engine | v1 remains default; #146 is a policy proposal; #147 is offline preparation | Launch selection still requires approval. The [FR-31 deferral](DECISIONS.md#fr-31-release-scope) supersedes the original distress-response dependency. |

Historical requirement/readiness documents contain dated statuses. They were not
treated as current service observations. Existing decisions supersede older
concurrency language: D5 remains three, not five. No new target was substituted.

## Q49-01: reproduced v2 delivery-metric evidence mismatch

**Observed:** mocked main plus interrupted follow-up gives **one** eligible
evaluator answer and **two** delivery-metric answers for the same main item.
Zero live requests; original application code unchanged.

Trace:
1. Coordinator records the user's finalized turn under the current, already-asked
   main item even when its follow-up has unknown playback.
2. `_v2_segments()` correctly excludes that answer from evaluator evidence.
3. `LiveReportStep.consume()` reduces eligible answer segments to item IDs and
   typed flags before asking the timing collector for metrics.
4. `DeliveryTimingCollector.metrics()` filters by item, not the specific eligible
   answer/turn. Both answers share that item, so both survive the filter.

This establishes an input mismatch, not a measured change to any particular final
score. It was reproduced for v2; no claim is made that every v1 case is affected.
The existing timing test excludes different *items*, not an excluded answer on
the same item. All-green tests therefore do not disprove this finding.

Smallest proposed repair: preserve stable answer/turn eligibility through the
existing timing interface, exclude the same answers as the evaluator, and add a
same-item interrupted-follow-up regression. Do not change score math, validators,
retention or provider schemas. **Production changes are outside #49's allowed QA
scope and need a separately approved scope/issue. No repair implemented here.**

### Offline reproduction

Run only in a disposable checkout with the locked development dependencies.
Uses existing synthetic test facilities and a temporary local directory, no DB
or provider. The command prints only fixed case names and counts.

```bash
PYTHONPATH=.:agent/tests:web/tests uv run --all-packages --locked python -B - <<'PY'
import asyncio
import tempfile
from pathlib import Path
from test_report_evaluation_adapter import _v2_snapshot
from matchwise_agent.report_evaluation import context_from_snapshot
from matchwise_agent.delivery_timing import DeliveryTimingCollector

async def check():
    with tempfile.TemporaryDirectory() as directory:
        snapshot, prompts = await _v2_snapshot(Path(directory), interrupted=True)
        context = context_from_snapshot(snapshot, prompts)
        now = [0.0]
        collector = DeliveryTimingCollector(lambda: now[0])
        for turn in snapshot.history:
            if not turn.text:
                continue
            now[0] += 1
            if turn.role == "assistant":
                collector.agent_state("speaking", "listening")
            else:
                collector.user_state("speaking")
                now[0] += 2
                collector.user_state("listening")
                now[0] += 1
                collector.turn(turn)
        metrics = collector.metrics(
            {segment.item_id: segment.typed for segment in context.completed_segments()}
        )
        assert metrics is not None
        expected = len(context.completed_segments("PROF-1"))
        observed = sum(answer.item_id == "PROF-1" for answer in metrics.answers)
        print({"case": "interrupted_followup_delivery_eligibility",
               "evaluator_answers": expected, "delivery_metric_answers": observed,
               "live_requests": 0})

asyncio.run(check())
PY
```

At the reviewed base: `evaluator_answers=1`, `delivery_metric_answers=2`.
The underlying replay uses the same item/typed eligibility dictionary produced by
the live report step, with mocked clock/speech; it is not a cloud-session test.
Do not “fix” this evidence by widening the evaluator's eligibility.

## Verification record

Local full Python regression suite: **3,622 passed**, 741 warnings, 216.80 seconds.
Ruff, formatting, strict mypy (274 source files), repository checks and diff checks
passed. Exact-head hosted CI is recorded in the draft PR. Existing privacy
reporters and CI jobs remain unchanged. CI output is not live-service evidence.

Suggested reproducible offline commands, with locked dependencies and the
repository's configured synthetic/disposable fixtures:

```bash
uv run --all-packages --locked ruff check core web agent scripts tests
uv run --all-packages --locked ruff format --check core web agent scripts tests
uv run --all-packages --locked mypy core web agent scripts tests
uv run --all-packages --locked python -B scripts/repo_checks.py
uv run --all-packages --locked pytest --cov --cov-report=term-missing --cov-report=xml
npm --prefix client run typecheck
npm --prefix client run lint
npm --prefix client run build
npm --prefix client run test:coverage
```

Install dependencies only according to the repository toolchain procedure.
Browser coverage includes its privacy reporter; do not bypass it, enable recording,
or replace fake media with a real applicant device for these commands.

## Go/no-go gates and next actions

| Gate | Current evidence status | Necessary next action |
| --- | --- | --- |
| Application evidence integrity | Q49-01 reproduced for v2 | Approve focused answer-level timing repair and regression |
| Physical browser/device matrix | NOT RUN | Authorize operator, devices and fictional scenarios; execute all selected combinations |
| Real latency/report/mobile-data/cost/concurrency | NOT MEASURED | Approve bounded live measurement plan; preserve numeric targets and sample definitions |
| Provider settings/privacy/geography/quotas | NOT VERIFIED in this investigation | Authorized private account readback against #3 and approved notice |
| Hosted build/deploy/rollback/schema/instructions | NOT REHEARSED | Separately authorize #48 procedure on isolated staging |
| Optional camera/avatar | Scope not confirmed | Owner selects release modes; test enabled modes and disabled/fallback paths |
| v2 safety/activation | Proposal/preparation only | Complete authorized acceptance under #175. Automatic distress pauses are deferred. |
| Final specialty/score flags/partial reports/support/name/domain | No new sign-off collected | Owner records exact candidate decisions and unresolved risks |
| Real-student launch | NOT AUTHORIZED | Separate explicit owner action after mandatory gates pass |

Optional/deferred: avatar and camera if expressly excluded from the approved
audio-only release; new naturalness survey; provider changes; v2 if the owner
selects a v1-only candidate. Do not defer privacy, real device testing, required
measurements, recovery evidence or owner sign-off merely to close this issue.
