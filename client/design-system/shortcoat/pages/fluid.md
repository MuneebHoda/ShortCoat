# Fluid 3D voice experience

Owner-approved issue #74 follows merged #73. This override replaces the enclosing
cobalt landing panel, nested preference cards and CSS-only voice identity with an
open blue/white composition and an original procedural sculpture. Earlier design
pages and screenshots remain historical evidence.

## Presentation and interactions

The shared form is a softly rippling cobalt surface with two reflective ribbons.
Landing supports pointer orientation, drag rotation, a bounded tap ripple and
native Rotate/Ripple/Reset buttons. HTML conversation text, choices and controls
never move with the sculpture. The existing three styles, nine scenes and
12-second playback remain. Motion off cancels playback and pending starts;
turning it back on does not resume the sample.

The application-level Motion preference is held in React memory across routes,
never browser storage. System reduced-motion and forced-colors settings take
precedence. Static SVG remains usable and rotatable without graphics. Access
screens use only the static identity. Preferences/device/interview use one
renderer per route; only landing has playground controls. The interview dock is
now in normal flow above the stage and sticky at the top, with focus scroll
margins, so it does not initially cover mobile captions.

## Rendering, dependency and privacy boundary

Three.js **0.187.0** and matching development typings are locked. Registry metadata,
installed types and renderer shader-error behavior were inspected. The renderer
is dynamically imported only when the presence is visible and enabled. A fixed
procedural environment supplies reflections; no textures/models/fonts or remote
services are loaded. The renderer receives only activity enums and numeric
presentation state, never documents, captions, identifiers or answers.

The SVG stays visible until the first successful frame. Unsupported WebGL,
module/initialization errors, shader errors, later resize failures and context
loss fall back safely. Hidden/offscreen rendering stops; motion off and unmount
dispose the renderer, environment, geometry, materials, observers and listeners.
Frame scheduling is bounded to 60fps desktop/30fps mobile with pixel-ratio caps
1.5/1.25. This follows Three.js guidance on [on-demand rendering](https://threejs.org/manual/pages/rendering-on-demand.html)
and [resource cleanup](https://threejs.org/manual/pages/cleanup.html).

Initial application code stays independent of the graphics chunk. The production
build emits 884.14 kB (245.80 kB gzip) initial JavaScript and a separate 547.60 kB
(135.64 kB gzip) graphics chunk; the previous initial bundle was 877.21 kB
(243.35 kB gzip). Existing chunk-size warnings are not
suppressed. No public API, controller, auth/allowance, privacy gate, faculty content,
media transport or dependency security rule changed. Synthetic fixtures remain
excluded from production. Live interviews, privacy approval, reports and #12 stay
behind their existing gates.

## Observed verification

Evidence is in [fluid/](../fluid/); all content is fictional. All nine labelled
landing states measured at most **1,139px desktop / 1,932px mobile**, within
1,200/2,000px limits. Preference action bottoms are at most **776px at 1280px** and
**877px at 375px**; the 320px layout reaches 1,182px. Controls retain 44px targets,
native semantics, visible focus and natural 200% text growth.

Two-second headless Chrome windows observed **59.96fps desktop / 29.98fps mobile
emulation**, and zero frames/draw calls while offscreen or Motion was off.
[Performance metadata](../fluid/performance.json) records the exact method and
conditions. These are draw-submission observations on the local Mac, not GPU
completion timing or physical-phone/Safari certification. Before/after rotation
images demonstrate actual geometry movement without capturing speech.

Unit tests exercise allocation/cleanup, shader and resize failure, first-frame
readiness, pending imports, motion preferences and sample cancellation. Browser
coverage exercises real WebGL, context loss, keyboard/touch alternatives,
route ownership, forced colors, privacy and the retained full journey. Final
local and exact-commit CI results are recorded in the draft PR. The final local
run passed **524 unit tests / 23 files and 87 browser tests**, with **91.26%
statement / 93.64% line coverage**. TypeScript, ESLint, formatting, build and
fixture exclusion passed. The targeted SPA/governance Python run passed **117
tests**. Repository checks, Actionlint, offline Zizmor, locked Python/npm audits
and the redacted secret scan passed. Full Python verification runs separately
in CI.

Verification repaired an enlarged native-choice overflow, a first-frame fallback
gap, and runtime resize/shader failure cleanup. The existing setup privacy test
now waits for first-party graphics bootstrap before retaining its zero-request
interaction assertion; new browser tests also police lazy asset origin/type.
Dock geometry assertions now check content below the top-sticky dock at every
viewport, including the focused enlarged-text composer. No budgets, security
checks or privacy assertions were removed.

The first remote run passed Python/governance/dependency/security jobs but hit
four browser-test deadlines. Software-rendered Chrome reproduced the fake-clock
GPU cost locally. Timeline tests now exercise the supported SVG capability path
with motion and real sample timers still enabled; dedicated tests retain real
WebGL. Layout checks batch browser geometry reads while checking every control.
The seven-context route test has a scoped 45-second graphics budget and additionally
requires every retired GPU context to report context loss. Other browser tests
retain their 20-second budget; layout, privacy and timing assertions remain.

Focused tests also demonstrated a batched-visibility bug: five new cases failed
when the first observer entry was used. Both the sample and sculpture now use
the newest target notification, retaining pending-start cancellation and no
automatic playback resumption. All 43 focused tests passed after that repair.
Full-page screenshots are kept in visual checks, separate from frozen-clock
timeline checks; screenshot-induced pauses were not established by diagnostics.
The final software-rendered focused run passed all five tests; the subsequent
complete frontend run passed all 524 unit and 87 browser tests (1.6 minutes for
the browser suite).

Review locally at `http://127.0.0.1:5173/?mock=1` or follow the fixed-fictional
journey at `http://127.0.0.1:5173/setup?demo=1`. Neither activates live services.
