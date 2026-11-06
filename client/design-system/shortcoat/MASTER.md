# ShortCoat interface foundation

Issue #33 replaces the earlier paper/serif direction with the owner's approved
clean, focused interface across landing, access, setup and interview screens.

Issue #70 adds the approved [interactive landing override](pages/landing.md),
including the public ShortCoat name and presentation-only interview studio.

Issue #72 adds the approved [guided setup and cinematic studio](pages/practice-studio.md),
with a shared abstract voice identity and a focused practice shell.
The subsequent approved [compact refinement](pages/compact.md) reduces repeated
landing/setup content and adds measured page-length and action-position checks.
The approved [expressive blue refinement](pages/expressive.md) strengthens the
conversation preview and guided choices while retaining those size limits.
Issue #74 adds the approved [fluid 3D override](pages/fluid.md), including the
lazy Three.js sculpture, in-memory motion control and open layouts.

## Direction and tokens

System sans-serif typography, white setup surfaces, slate text and blue
primary actions lead into a deep navy interview studio. Compact headers, visible progress and direct task labels put
setup and interview controls first. Use React/native controls and CSS, with the approved isolated Three.js renderer;
no new component framework, external assets/fonts or runtime services.

| Role                 | Value                                                   |
| -------------------- | ------------------------------------------------------- |
| Main text            | `#0f172a`                                               |
| Secondary text       | `#475569`                                               |
| Primary action       | `#2563eb`                                               |
| Background / surface | `#f8fafc` / `#ffffff`                                   |
| Border               | `#cbd5e1`                                               |
| Error                | `#b91c1c`                                               |
| Typeface             | Local system sans-serif                                 |
| Controls             | At least 44 px targets, visible focus, native semantics |

Shared tokens live in `src/style.css`; setup-specific styles use the same palette.
Selection uses a native checked indicator as well as color. Error text and labels
remain visible. Reduced motion and forced colors retain functional feedback.

## Journey

Landing has one primary action. Preferences → optional documents → profile review
→ device check leads to the existing interview workspace. Optional tailoring is
progressively disclosed. Profile facts have explicit removal controls. Start,
pause, mute, captions and end remain prominent, with recoverable failure states.
Narrow layouts stack columns and wrap actions instead of hiding controls.

The isolated static #7 form keeps its original local-only behavior and selectable
Surgery preview choice; the integrated runtime setup permits Internal Medicine
only. Public privacy approval and live provider readiness are separate gates.
See [setup integration](../../SETUP.md) for the development demonstration.

## Design workflow and evidence

The installed UI/UX Pro Max workflow was queried for task-focused interview
onboarding. Its broad result suggested an irrelevant dark marketing/testimonial
layout; a narrowed `minimalism simplicity clean light --domain style` query
supported the approved clean direction. No invented testimonials or remote font
imports were used. Existing controls and accessibility behavior were retained.

Test coverage includes keyboard/focus, responsive reflow, enlarged text, reduced
motion, authentic access states and synthetic interview controls. The PR records
observed commands and screenshots. The original `setup-desktop.png` and
`setup-mobile.png` are historical #7 images; historical #33 screenshots are in
`journey/`; #72 studio evidence is in `studio/`.
