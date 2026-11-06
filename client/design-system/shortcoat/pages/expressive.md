# Expressive blue landing and guided cards

The owner approved this refinement under issue #72 and draft PR #73 after
reviewing the compact baseline at `9c6b2ec`. The direction remains blue/white
with system typography and the abstract Dr. Morgan identity. Existing short-page
budgets, public privacy hold and development-only interview demo remain in force.

## Visual direction

Public homepage screenshots retrieved through Firecrawl informed the direction:
[Speak](https://www.speak.com/) for expressive blue and conversation emphasis,
[Screen Studio](https://screen.studio/) for a dominant product demonstration,
and [Typeform](https://www.typeform.com/) for confident hierarchy and interactive
cards. These are composition references; the implementation uses original CSS
and SVG, existing fonts and no external assets or dependencies.

The installed UI/UX Pro Max search initially returned an unrelated music palette.
A narrowed professional-education query supported system sans-serif typography,
navy/blue contrast and restrained feedback. ShortCoat's approved palette takes
precedence over catalogue fonts, animation libraries and generic page templates.

The active fictional scene has the largest visual presence inside the navy
studio. A larger voice identity and layered conversation cards lead; mode,
scene and playback controls remain accessible secondary actions. The existing
Prepare → Practise → Reflect strip and readiness/privacy footer stay concise.

## Interaction and setup

**Explore the sample** focuses the studio and starts the selected style from
Prompt through one typed `startPreview()` presentation action. The hero and local
controls share the existing playback state and timer. An offscreen request waits
for visibility; manual controls, style changes, page hiding and reduced motion
cancel a pending start. Hidden/offscreen playback pauses and never resumes by
itself. Three four-second scenes stop after one sequence. Reduced motion keeps
manual scenes available. No sound, capture, uploads, telemetry or live AI is used.

Background → Format → Personalise remains explicit, with task-led headings and
native inputs inside clear selection cards. Completed panels remain editable;
Continue still validates. **Your practice session** shows selected duration,
specialty, styles and tailoring state, omitting unanswered optional values.
Mobile details expand through the existing disclosure. Static preview and
connected demo keep their distinct choices and availability labels.

Existing setup/interview controllers, public APIs, backend ownership, document
lifecycle, reviewed removals, start handoff and media transport remain unchanged.
Internal Medicine is the only runtime specialty. The static Surgery preview is
isolated. No vendor activation, reports, deployment or #12 implementation occurs.

## Verification and evidence

The default-text budgets remain: landing at most 1,200px at 1440×900 and 2,000px
at 375×812 for every style/scene; preference actions within 800px at 1280×800 and
1,218px at 375×812. Enlarged text, optional fields, errors and profiles grow
naturally. Controls retain 44px targets, readable mobile text and whole labels.

The PR records exact observed local/CI results and before/after screenshots.
Synthetic Chrome verification does not establish live-service or hardware
readiness. Human review and merge remain required.

Observed layout verification on 2026-11-06:

| View                                                  | Largest measured result |  Budget |
| ----------------------------------------------------- | ----------------------: | ------: |
| Public landing, 1440×900, all nine scenes             |                 1,053px | 1,200px |
| Public landing, 375×812, all nine scenes              |                 1,887px | 2,000px |
| Labelled `/?mock=1` preview, 375×812, all nine scenes |                 1,940px | 2,000px |
| Preference action bottom, 1280×800, all panels        |                   667px |   800px |
| Preference action bottom, 375×812, all panels         |                   972px | 1,218px |

Verification found a too-light select border (2.74:1), corrected with the existing
control-border token (4.56:1). The actual development-preview banner also exposed
35px of excess mobile height; repeated copy and surrounding gaps were tightened
without reducing text, controls or the enlarged voice/card composition. The new
selected-style test asserts the complete chip list, including its visible checks,
and verifies that removed styles disappear.

Final local `npm run test:coverage --prefix client`: **497 tests in 21 Vitest
files and all 79 synthetic Chrome browser tests passed**, with 91.67% statement
and 94.25% line coverage. The new hero boundary test pauses Playwright's clock
after loading, preserving exact 3,999ms + 1ms assertions; it also passed three
consecutive focused runs. Targeted Python SPA/governance tests: **117 passed**.
TypeScript, ESLint, Prettier, production build/fixture exclusion, repository
checks, Actionlint, offline Zizmor and locked Python/npm audits passed. The
existing JavaScript chunk warning remains (about 877 kB uncompressed).

[Current screenshots and numeric measurements](../expressive/) contain only
fixed fictional examples. [Compact baseline screenshots](../compact/) remain
unchanged for comparison. PR #73 links exact-commit remote CI separately from
these local results. The PR stays draft and unmerged for independent human review.
