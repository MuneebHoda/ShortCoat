# ShortCoat setup design foundation

Issue #7 establishes a small, reusable visual direction through the synthetic
setup form. This guide describes the implemented page; it does not authorize a
redesign of other routes or define a new component framework.

## Direction

Quiet editorial typography, warm paper and deep medical teal. Sections use rules
and whitespace; bordered surfaces indicate interactive choices. One dark summary
panel provides contrast. Selected controls use a checked indicator and a stronger
border as well as color. No decorative illustration, gradients or external fonts.

The installed `ui-ux-pro-max` workflow was run with:

```sh
python3 ~/.agents/skills/ui-ux-pro-max/scripts/search.py "medical education editorial minimal" --design-system -p ShortCoat -f markdown
python3 ~/.agents/skills/ui-ux-pro-max/scripts/search.py "education productivity minimal" --design-system -p ShortCoat -f markdown
python3 ~/.agents/skills/ui-ux-pro-max/scripts/search.py "accessible form state" --stack react
python3 ~/.agents/skills/ui-ux-pro-max/scripts/search.py "error summary validation" --domain ux -n 3
```

The relevant recommendations were Accessible & Ethical / Flat Design: semantic
controls, strong contrast, visible focus, restrained transitions, local React
state and accessible test queries. The generated marketing-page structures and
remote-font suggestions did not fit this form. The implementation instead
extends the existing client palette and system font stack. This document records
the reviewed adaptations rather than saving unverified generated recommendations.

## Tokens and type

Tokens live under `.setup-experience` in `src/setup/setup.css`, allowing later
approved frontend work to reuse them without changing unrelated pages today.

| Role                   | Value                                                        |
| ---------------------- | ------------------------------------------------------------ |
| Ink / summary surface  | `--setup-ink: #173e3b`                                       |
| Secondary text         | `--setup-muted: #52665d`                                     |
| Focus / section number | `--setup-accent: #9b5525`                                    |
| Control surface        | `--setup-paper: #fffef9`                                     |
| Selected surface       | `--setup-selected: #eaf1e8`                                  |
| Error text / surface   | `#942d29` / `#fff0eb`                                        |
| Spacing scale          | 8, 16, 24, 32, 48 px                                         |
| Control / panel radius | 4 px                                                         |
| Display type           | Local Georgia / Times New Roman; fluid 2.2–3.6 rem           |
| Body / controls        | Existing system sans-serif; normal weight with selective 600 |

Normal text and focus colors retain readable contrast. Native radio/checkbox
semantics provide keyboard interaction; CSS enhances their appearance. Forced
colors restores native input appearance. Selection never depends on color alone.

## Layout and motion

Desktop uses a flexible form column beside a compact summary. Below 900 px the
summary follows the form. At narrow phone widths the specialty choices stack;
duration and confidence remain compact groups. There are no sticky controls.
Setup-only header rules allow navigation to wrap when text is enlarged.

Press feedback lasts 120 ms, selection color/border changes 180 ms, and entry,
dependent notices and number acknowledgments 280 ms. Motion uses opacity and
small transforms, never layout dimensions or an animation-end event for behavior.
`prefers-reduced-motion` removes transitions and animations, including inputs.

## Interaction and scope

All three interview styles start selected as required by PRD §6. Internal
Medicine and 15 minutes are initial UI choices, not specification-mandated
defaults. Confidence starts unanswered and can be cleared after selection.
An invalid submit announces the linked style error and focuses the first style;
a valid submit focuses the summary after layout commits.

The static synthetic choices are separate from `PublicConfig` and `StartRequest`.
The owner explicitly approved selectable General Surgery for this preview; its
conditional notice explains that interview content is coming soon. Runtime
availability remains Internal Medicine only. No uploaded material, applicant
details, vendor content or live interview functionality is introduced.

The form uses component state only. Preview submission checks the choices and
shows a local acknowledgment. The independent CV-review preview link preserves
existing navigation but transfers no form state. Leaving the route clears choices.
Uploads/review integration, the interview screen and reporting remain with their
own approved issues.

## Verification and screenshots

`SetupForm.test.tsx` and the scoped App tests cover defaults, style validation,
optional confidence, unavailable specialties, local-only behavior and remount
reset. `tests/browser/setup.spec.ts` checks native keyboard interaction, focus,
reduced motion, phone/tablet/desktop/landscape reflow, enlarged text and browser
privacy boundaries. The PR records observed results for its exact commit.

Desktop and mobile screenshots in this directory show synthetic configuration
only. No applicant data or credentials were used.

- [Desktop layout](setup-desktop.png)
- [Mobile layout](setup-mobile.png)
