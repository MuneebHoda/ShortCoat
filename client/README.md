# Client development

From the repository root, follow [local development](../README.md#local-development).
The React application uses React Router in declarative mode. `App` owns the shared
layout and route placeholders; `config/client.ts` validates the public
`/api/config` response before rendering. Source files and fixtures contain only
synthetic public configuration; never embed applicant data or instruction-pack
content in them.

Vite development serves on `127.0.0.1:5173` and proxies `/api` and `/internal` to
`127.0.0.1:8000`. Add `?mock=1` explicitly to use synthetic public configuration
without a backend. The indicator stays visible while navigating. Failed HTTP
requests do not select mock mode.

The [interactive landing studio](design-system/shortcoat/pages/landing.md) is a
public, presentation-only sample with manual scenes and optional 12-second
playback. It is available in production without importing development fixtures,
requests no microphone or applicant input, and makes no additional service calls.
**Explore the sample** stays on the landing page; pilot sign-in remains separate.
ShortCoat is the default public name; explicit `APP_NAME` overrides remain valid.

`npm run build --prefix client` creates `client/dist` and verifies that the
development fixture is absent from emitted JavaScript. In this build, `?mock=1`
has no effect: the client always requests `/api/config`. The server may still
explicitly supply its development mock flag; the UI displays it.

FastAPI serves only the documented UI routes, validated hashed assets, and the
explicit favicon from the built frontend. Unknown API/internal paths remain JSON
errors. Missing or unsafe frontend artifacts produce a safe 503 on UI routes
without disabling the API. Source files, maps, hidden files, instruction packs
and arbitrary repository paths are not frontend assets. No deployment or hosting
configuration is included here.

The normal pilot journey remains at its privacy hold. The approved #33
[setup integration and synthetic localhost demo](SETUP.md) provide upload/review
contracts and the existing start handoff; live services, reports and admin
operations retain their separate gates. Internal
Medicine is the only available development specialty; General Surgery remains
unavailable for runtime interviews.

Issue #7 adds the isolated synthetic form at `/setup`: specialty, interview
styles, 15/30-minute duration and optional confidence. The owner approved both
Internal Medicine and General Surgery as selectable **preview choices** here;
this does not change `/api/config` or runtime availability. All three styles
start selected; confidence starts unanswered. Preview submission validates local
choices without calling an API, starting an interview or persisting anything.
Leaving the route clears the form. The existing CV-review preview link is
independent navigation and transfers no choices.

The [guided practice studio](design-system/shortcoat/pages/practice-studio.md)
adds Background → Format → Personalise preferences, a session summary, grouped
review and an immersive audio-only interview presentation. For the complete
fixed-fictional demo open `http://127.0.0.1:5173/setup?demo=1`: continue through the
three preference panels, use the sample statement or skip documents, review,
then start the simulated interview. **Type your answer** opens its optional
composer. Exit practice asks before clearing the session. This demo records no
speech and uses no live services. The public privacy hold remains in effect.
The [compact refinement](design-system/shortcoat/pages/compact.md) keeps the
landing short and preference actions near the fields. On mobile, use **Show
session details** to expand the summary; future static-preview specialties are
under **More specialties (coming soon)**.
The [expressive blue refinement](design-system/shortcoat/pages/expressive.md)
makes **Explore the sample** start the fictional preview directly and presents
preferences as guided choice cards with a responsive **Your practice session**
summary. Reduced-motion visitors retain manual sample controls.
The [fluid 3D follow-up](design-system/shortcoat/pages/fluid.md) adds a lazy,
procedural Three.js voice sculpture and open layouts throughout the journey.
Use Rotate/Ripple/Reset on the landing or Motion in the header; the preference
stays in memory only. Graphics failure, reduced motion and forced colors keep
the static SVG and ordinary HTML controls. Interview activity remains driven
by the existing controller, never audio analysis.

See the [setup design foundation](design-system/shortcoat/MASTER.md) for the
UI/UX Pro Max workflow, tokens, motion, accessibility and desktop/mobile images.

The [pilot access experience](ACCESS.md) adds the landing, existing cookie-based
sign-in/logout and server allowance states. **Privacy acknowledgement is blocked:**
the owner confirmed there is no approved final notice or acknowledgement contract.
Authenticated progression stops at `/privacy`; no provisional consent, storage
record or pilot-start bypass is supplied. The synthetic setup preview remains
independent of this held pilot flow.

The [media adapter](MEDIA.md) provides microphone publication and local-camera
isolation for issue #43 to consume. The preview pages do not invoke it. Run
`npm run test:coverage --prefix client` for unit coverage followed by synthetic
Playwright tests; both also run in the existing client CI job. Google Chrome must
already be installed. Tests use fake devices and never join a vendor room.
