# Ephemeral reports and PDF export (#44)

The interview controller binds #39's `createReportReceiver` before connecting the
transport. After an authoritative interview end, the room keeps its focused
**Thank you for practicing.** acknowledgement and shows **Preparing your report**
beneath it, then the validated report. Reception and ACK remain active after audio
ends. The report route has no recovery mechanism; leaving the interview route
clears that interview's report. The public pilot privacy hold remains in place.
The worker/evaluator producer is not activated by this client change.

`src/report/controller.ts` owns one frozen envelope, preparation/invalid/terminal
states and per-delivery view/download event deduplication. Resent deliveries are
re-acknowledged through #39 without re-emitting a report. Invalid envelopes are
never acknowledged. Retrying a failed interview connection replaces the failed
receiver, so the new connection can deliver and acknowledge its report.
Sparse, partial, insufficient-evidence, validation-failed and
unavailable envelopes keep their approved meanings. Connection loss does not
invent a generation deadline or fabricate report content.

`model.ts` projects only public fields into the same section model used by HTML
and PDF. Domain cards and item domain evidence honor `showDomainScores`; the
weighted average and global rating use their own flags. Question scores remain
part of FR-34; there is no separate question-score flag. Unsupported evidence,
STAR checks and empty summary lists remain explicitly not assessed. Model
comments are not presented as measured numbers. Camera coaching is optional and
requires both the display flag and supplied public camera comments; camera
numeric aggregates have no report-envelope field and are not invented here.
Rubric anchors, banks, source documents and internal CV references are absent.

**Download PDF** first prepares a PDF inside an isolated browser worker. A ready
download link requires a second explicit user gesture, preserving mobile
download/open behavior after asynchronous generation. **Open PDF in a new tab**
provides a browser Save/Share fallback. The filename is
`Matchwise-Report-<Specialty>-<YYYY-MM-DD>.pdf`, using setup metadata and the
browser's local date. The full finalized transcript is the PDF appendix.

The `beforeunload` warning is installed until a download is requested. Browser
support and user activation determine whether it appears. `pdf_downloaded` means
that the user activated the ready PDF download link, not independently verified
OS-level saving. `report_viewed` follows rendering. Both use #40's existing
`/api/events` shape with only a UUID event ID, event type, interview ID and empty
props. They never contain report text, filenames, source content or URLs.
Development fakes do not send these events to the API.

Logout, session expiry, route departure and `pagehide` clear receiver ownership,
terminate pending PDF workers and revoke PDF blob URLs. This prevents restoration
from a browser back/forward cache. Report and transcript content never enter
browser storage, analytics, application uploads or logs. Exporting the PDF is the
student's explicit durable copy. Physical memory zeroization is not claimed.

The only new runtime package is `@react-pdf/renderer` 4.9.0. `pdfjs-dist` and
`@types/fontkit` are test/type dependencies. `patch-package` applies declaration-only
corrections to the renderer and its primitive enum before typecheck/build; CI's
`npm ci --ignore-scripts` is preserved. No runtime vendor code or compiler checks
are bypassed. The bundled Noto Sans regular font is SIL OFL 1.1; its source is
the official [Noto font repository](https://github.com/notofonts/noto-fonts/tree/main/hinted/ttf/NotoSans).
Noto Emoji's static monochrome fallback is pinned to the
[official historical revision](https://github.com/googlefonts/noto-emoji/tree/9a5261d871451f9b5183c93483cbd68ed916b1e9/fonts)
(git blob `19b7badf4afe64dae28cd64fc506b95291bb8b03`) with its OFL license.
Fonts are embedded in the worker and decoded locally without font requests;
the production asset server does not serve `.ttf` files. The build check rejects
external TTF outputs. Noto Sans covers Latin, Greek and
Cyrillic; unsupported glyphs fail export visibly instead of silently dropping
transcript characters. The screen retains the original Unicode text. Additional
writing-system coverage requires reviewed fonts.

## Production PDF worker policy

The separately owner-approved #97 corrects the #44 WebAssembly/CSP conflict.
Only an existing, validated flat build asset named `pdf.worker-<hash>.js`
receives `script-src 'self' 'wasm-unsafe-eval'`. The static route marks the
request only after its normal file/symlink checks; the middleware applies the
exception only to a successful response and only to the startup-computed CSP.
Missing assets, pages, APIs, ordinary scripts and the pre-startup fail-closed
policy retain their existing restrictions. Request headers cannot select it.
All other response directives remain unchanged. This trusts deployment build
assets, not uploaded files; it is not a general-purpose WASM hosting route.

The renderer's Yoga dependency requires WebAssembly compilation in its worker.
A network-loaded worker uses its own response policy. This does not enable
JavaScript string evaluation (`unsafe-eval`), inline scripts, external script
origins or WASM compilation in the main page. No policy-wide exception, new
network source, renderer replacement or retention change is needed.

Before review, run the composed check below after the normal production build:

```sh
cd client
npm run build
uv run --all-packages --locked node tests/browser/report-production.mjs
```

Use the repository's pinned Node/Python/uv tools. Chrome is the default;
`CHROMIUM_EXECUTABLE` may select an installed Chromium for local verification.
The check starts a loopback-only FastAPI asset server with production settings
containing synthetic credentials, never the authenticated application or a
vendor worker. It exercises the actual built PDF worker and existing asset
routes/header middleware, parses the transcript from the resulting in-memory
PDF, tests ordinary versus PDF worker policies, blocks JS evaluation/external
scripts/external fetch, and checks content-free logs/network/storage/build files.
Temporary copied assets are removed and browser/server processes are closed.
No database or vendor connection is opened.

This composed command is a **manual pre-review check**, not an automatically
discovered CI test. Existing CI discovers the Python response-policy tests and
the browser report/download/cleanup tests. Those Vite browser tests alone are
not production-header proof. A combined CI environment requires separately
approved workflow work; no protected workflow was changed.

This resolves the tested worker compatibility defect, not all #46 privacy
assurance, mobile QA, vendor retention verification or release approval.
An already cached immutable worker response can retain the old CSP. Any approved
staging/release verification must obtain a fresh response (for example, a fresh
browser profile or cleared asset cache); this server change does not update
previously cached headers. Automated rollout/cache invalidation remains #48.

## Verification

Run the root README's client checks. `src/report/*.test.*` covers schema/view
projection, score flags, sparse outcomes, safe literal text, real PDF parsing and
pagination, special characters, unsupported glyphs, duplicate ACK/events, export
failure/cancellation and cleanup. The App regression verifies that even a failed
logout clears report ownership. `tests/browser/report.spec.ts` uses only fictional
reports and a fake transport; it verifies a real PDF download and parses its full
transcript, checks a narrow viewport, blocks content persistence/I/O and verifies
reload/teardown. It does not join a vendor room or use applicant data.

Actual device QA remains manual and is **not claimed by desktop Chrome tests**:

| Device             | Required manual check                                                                                                                                                     | Result  |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------- |
| iPhone/iPad Safari | Prepare a long synthetic report, tap Download PDF, open it and Save to Files/Share; verify final transcript and filename. Test backgrounding and leaving before download. | Not run |
| Android Chrome     | Prepare, download and open the PDF from Downloads; verify filename, final transcript, pinch zoom and Share. Test returning after tab teardown.                            | Not run |

Also verify the normal and partial report on each device with camera metrics
absent, empty optional sections and special characters. Exercise Save/Share
cancellation; the UI must not assert successful saving. Real worker-producer
wiring and any live-service smoke test retain their separate approval gates.
