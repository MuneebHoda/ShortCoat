# Compact landing and setup

This owner-approved baseline at commit `9c6b2ec` stays under issue #72 and draft PR #73. It keeps
the blue/white brand and navy studio while reducing repeated messaging and the
amount of scrolling. Existing API, ownership, privacy and interview contracts
remain unchanged; no dependencies or external assets are added.

The subsequent [expressive blue refinement](expressive.md) retains these budgets
and contracts while changing the visual emphasis, primary preview action and
preference presentation. Measurements and screenshots below describe the compact
baseline, not the later refinement.

## Composition

The landing pairs one strong headline and a two-line introduction with a compact
interactive studio. Its badge, title and AI identity share a header. All three
styles, three scenes, timed/manual controls and synthetic labels remain. A short
Prepare → Practise → Reflect strip replaces the two long editorial sections.
Pilot status, privacy links and AI limits stay visible in a compact footer.

Setup retains Background → Format → Personalise. The task heading and section
progress are concise; applicant type and duration use native radio segments,
styles use readable choice cards, and the longer program-type choices remain a
native select. Completed sections support backward jumps without losing choices;
forward navigation still validates styles. The concise session summary expands
on mobile. Future specialties use a disclosure only in the static preview;
General Surgery remains unavailable at runtime.

No existing document/review, expiry, cancellation, removal propagation or final
start handoff is reimplemented. The public privacy hold and development-only
connected demo remain distinct.

## Measured acceptance

At default text size:

| View                        | Budget                                                               |
| --------------------------- | -------------------------------------------------------------------- |
| Public landing at 1440×900  | Hero and sample controls in the first viewport; full page ≤1,200px   |
| Public landing at 375×812   | Full page ≤2,000px for every style/scene                             |
| Connected setup at 1280×800 | Each initial preference panel and its primary action in the viewport |
| Connected setup at 375×812  | Each initial primary action within 1.5 viewport heights              |

These limits do not apply to enlarged text, expanded optional fields, validation
messages or long reviewed profiles. Content must grow naturally without clipping,
nested scrolling or smaller touch targets. Controls stay at least 44px and mobile
body/input text remains readable. Tests check all nine public style/scene states,
keyboard/focus, retained choices, disclosures, invalid styles, reduced motion,
200% text, privacy boundaries and the existing integrated journey. At enlarged
text sizes both progress collections wrap whole labels into additional rows;
browser Range assertions reject fragmented words.

## Evidence

Before screenshots are preserved at commit
[915cadb](https://github.com/MuneebHoda/ShortCoat/tree/915cadb30a980f0b1285ff88e89a489135d252aa/client/design-system/shortcoat/studio):
landing 2,057px desktop / 3,575px mobile; initial connected setup 1,155px desktop.
The compact public landing measures 959px in its initial desktop scene and 1,797px
on mobile. Across all nine style/scene combinations the largest pages are 975px
at 1440×900 and 1,918px at 375×812. Desktop hero actions and sample controls remain
inside the first viewport. Initial connected Background setup fits an 800px page,
with its primary action ending at 700px.

The [screenshots and numeric measurements](../compact/) contain only fixed
fictional examples. Before/after comparisons and exact-commit CI are linked from
PR #73. Synthetic browser evidence does not establish live voice, real hardware
or pilot readiness.

At default text size the connected preference actions end at these document
positions (pixels, rounded):

| Panel       | 1280×800 desktop | 375×812 mobile |
| ----------- | ---------------: | -------------: |
| Background  |              700 |            816 |
| Format      |              692 |            994 |
| Personalise |              582 |            701 |

Observed local checks for this refinement: 486 Vitest tests and 76 synthetic
Chrome Playwright tests; targeted Python SPA/governance regressions 117 passed.
TypeScript, ESLint, Prettier, production build and development-fixture exclusion,
repository checks, Actionlint and offline Zizmor passed. Python and npm lockfile
audits found no known vulnerabilities. The existing large JavaScript chunk
warning remains (about 876 kB uncompressed). Full Python verification also runs
in the exact-commit CI linked from the PR; targeted local results are separate.
