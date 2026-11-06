# ShortCoat landing page

This page-specific direction extends [MASTER.md](../MASTER.md). The owner approved
the premium product-led blue/white direction, interactive studio, public ShortCoat
name and primary **Explore the sample** action on 2026-11-06. Issue #70 follows
merged #33/PR #69; it does not reopen the interview or privacy contracts.

## Message and composition

**Find your voice before interview day.** The page presents residency interview
practice, personalisation and useful reflection. An asymmetric hero pairs a large
ink/blue headline with a compact navy studio and shared abstract voice identity.
One short Prepare → Practise → Reflect strip follows, with honest AI limits and
pilot-status copy in the compact footer. Pilot sign-in remains a secondary route.

Use system typography, existing semantic blue/slate tokens, native controls and
inline SVG. Scoped `access/landing.css` owns this page's presentation; access,
setup and interview layouts keep their existing contracts. No remote font,
illustration, animation dependency, testimonial or institutional endorsement is
introduced. The existing favicon is aligned with the blue/S identity.

## Studio behaviour

The public presentation component is distinct from the development-only full
interview demo. Traditional, Behavioral and Situational/Ethics modes each contain
fixed fictional Prompt → Example response → Reflection scenes. Reflection is
labelled illustrative coaching, not an assessment. Samples are not faculty
questions, model output or a score; they contain no applicant information.

The primary **Explore the sample** button uses the studio's typed, presentation-only
`startPreview()` action to focus the sample and start the selected style at Prompt.
An offscreen start waits for visibility; hiding the page, changing style or using
manual controls cancels that pending intent. Scene buttons and Next/Back work
without animation. Play advances through three four-second scenes and stops;
Pause interrupts, Replay starts a fresh sequence, and selecting a style resets
and pauses. The abstract voice identity animates during explicit playback. Hidden/offscreen views
pause without automatic resumption. Reduced motion retains manual navigation and
disables timed playback. Timers and listeners are released on unmount.

State is component-local and ephemeral. The studio accepts no uploads or answer
input and requests no media, storage, telemetry, vendor or API operation. Initial
application configuration/session checks still use the existing shared shell.
Normal pilot sign-in and the privacy hold are unchanged. The full synthetic
setup demo remains an explicit development-only secondary link.

## Branding and verification

The default public appName, metadata, loading label, example configuration and
development preview use ShortCoat. Explicit APP_NAME overrides remain valid.
Internal `matchwise_*` package names and imported protected specifications remain
unchanged; the branding decision is recorded in OPEN_DECISIONS.

The UI/UX Pro Max design-system query `residency interview interactive storytelling`
with variance 6, motion 4 and density 3 supported the existing blue/slate minimal
direction. Remote fonts and GSAP snippets were not adopted. Focused React cleanup
and reduced-motion guidance informed the component and its tests.

Verification covers manual/timed controls, rapid interruptions, hidden/offscreen
pause, cleanup, keyboard focus and status announcements, contrast, 320–1440px
widths and 200% text. Browser tripwires reject additional capture, storage,
beacon, socket and fetch operations after shell initialization. Production builds
must exclude the separate development configuration and interview fixtures.

Current synthetic screenshots and exact observed check/CI results are linked in
the issue's draft PR. Public previews do not establish live voice readiness or
the unfinished report pipeline.

Historical issue #70 local checks on 2026-11-06: **459 client unit tests and 63 Chrome browser
tests passed** (90.73% statements, 93.46% lines); **2,046 Python tests passed**
(88% coverage). Types, lint, formatting, production fixture exclusion, governance,
locked dependency audits and offline Zizmor passed. The existing large-bundle
warning remains. Remote CI evidence is reported separately for the pushed commit.

| View                 | Screenshot                                         |
| -------------------- | -------------------------------------------------- |
| Desktop hero         | [Image](../landing/landing-desktop.png)            |
| Desktop reflection   | [Image](../landing/landing-reflection-desktop.png) |
| Mobile               | [Image](../landing/landing-mobile.png)             |
| Enlarged mobile text | [Image](../landing/landing-enlarged-mobile.png)    |

The owner-approved [compact refinement](compact.md) under #72/PR #73 supersedes
the earlier spacing and long story sections. The subsequent
[expressive blue refinement](expressive.md) gives the active conversation greater
visual emphasis and connects the primary action directly to playback. Its current
evidence is separate from the historical images and results above.
