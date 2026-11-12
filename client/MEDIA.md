# Browser media boundary

Issue #8 supplies reusable media primitives. It does not connect a room, request
tokens, start an interview, render the interview screen or calculate camera
metrics. The existing preview never requests a microphone or camera.

## Public API

Import factories and safe error types from `src/media/index.ts`:

| Controller                                   | Operations                                                                                                                                      |
| -------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| `createMicrophoneController(connectedRoom)`  | `startMicrophone(event)`, `replaceMicrophone(event)`, `setMuted(boolean)`, `stopMicrophone()`, `dispose()`, `snapshot()`, `subscribe(listener)` |
| `createLocalCameraPreview({featureEnabled})` | `enable(videoElement, event)`, `disable()`, `dispose()`, `snapshot()`, `subscribe(listener)`                                                    |

Microphone operations return promises. Camera disable/dispose are synchronous and
report release failures through the snapshot. Snapshots are frozen, contain only
status/error/mute metadata, and expose no track, stream, room, device label or
media content. Subscribers let later UI code observe hardware/disconnect changes.
Use `MediaError.code`; do not log raw browser/SDK errors.

Acquisition methods require a trusted native **click** event. A keyboard-activated
native button also produces this event. Where `navigator.userActivation` exists,
transient activation must still be active. Other browsers retain the native
trusted-event check. Constructors, reconnect events and unmute never acquire
devices. Programmatic clicks and generic change events cannot request permission.

## Microphone publication

The microphone controller accepts only a connected room port and owns its capture
and publication. Its public API accepts no arbitrary track or source. It requests
audio with echo cancellation, noise suppression, auto gain control and one
channel, with `video:false`. Unexpected video, screen-like, multiple or ended
tracks are rejected and stopped.

The verified LiveKit client is pinned to **2.23.0**. A stable, user-provided
`LocalAudioTrack` is published with source **Microphone**, preconnect buffering
disabled and stop-on-mute disabled. No combined device convenience API,
`getDisplayMedia`, camera publisher or `MediaRecorder` is used. Muting controls
the existing track; replacing a device swaps its track without creating another
publication and releases the previous capture.

One owner per room prevents independent controllers from publishing overlapping
microphones. Repeated starts share the pending acquisition. The SDK owns room
republication during reconnect; the controller does not publish again from a
reconnected callback. It fails safely if its expected publication is missing.
Hardware-ended tracks and room disconnects stop/release owned media.

Stop/dispose invalidate pending acquisition. Known tracks stop immediately, and
late permission results are stopped without publication. Browsers provide no
API to dismiss an unanswered `getUserMedia` prompt. Cleanup does not wait for
that permission result; an in-flight SDK publication is compensated when it
settles, retaining ownership until unpublication is certain. Failed cleanup is
observable through a fixed code rather than a private SDK error.

During a full SDK reconnect, stop/dispose stop physical tracks immediately but
their promises wait for `Reconnected` or `Disconnected` before the final
unpublication. On interview teardown, initiate room disconnection alongside
controller disposal; do not await disposal before initiating that disconnect.

## Local camera

Camera feedback starts off even when globally available. Pass only the validated
public configuration flag `features.eyeTrackingEnabled` as `featureEnabled`;
the factory defaults false. A separate trusted opt-in click is also required.
Permission denial leaves the microphone independent.

The camera module has no room or publisher reference. It requests exactly one
live camera video track with `audio:false`, attaches it only to a muted,
`playsInline` local video element and returns no stream/track. It has no network,
storage, canvas, recording, frame-processing or MediaPipe API. Off/dispose clear
the preview, remove listeners, stop tracks and invalidate late results. Failed
release handles can be retried explicitly; there is no background retry loop.

This is the application's publication boundary, not a JavaScript sandbox.
Other code holding a room or DOM preview must not bypass it. Issue #28's signed
microphone-only grants are an independent server-side boundary; these tests use
fake rooms and do not claim a live SFU enforcement test.

## Integration with issue #43

Create one controller per interview room and dispose it when that lifecycle
ends. Connect the room before the explicit microphone action; a long token or
connection await can outlive transient browser activation. For React, pass
`event.nativeEvent` from a native button's `onClick`. Use `try/await/catch` so
both immediate gesture errors and asynchronous capture errors reach the UI.
Call `room.startAudio()` within the user gesture when adding remote audio.

Use mute/unmute for temporary microphone control, stop for release, and a fresh
click for a replacement/retry. Unsubscribe view callbacks and dispose both
controllers on teardown; discard disposed instances. Agent pause/mute RPCs,
captions, typed fallback and remote audio rendering remain #43/#38 work. Issue
#42 adds the approved local camera analysis in `src/camera/` (see
[camera feedback](CAMERA.md)); it reads frames from the preview's local element
and publishes nothing. No authentication or token issuance is duplicated.

## Synthetic verification

```sh
npm ci --prefix client --ignore-scripts
npm run typecheck --prefix client
npm run lint --prefix client
npm run format:check --prefix client
npm test --prefix client
npm run test:browser --prefix client
npm run test:coverage --prefix client
npm run build --prefix client
npm audit --prefix client --package-lock-only --audit-level=low
```

`test:coverage` runs Vitest coverage and then the browser suite, including in the
existing client CI job. Playwright **1.64.1** uses installed Google Chrome's
synthetic-device flag, fresh nonpersistent contexts and fake room publication.
Trace, video and screenshots are disabled. There are no real vendor accounts,
credentials, room connections or physical device captures in these tests.

The separate `tests/browser/` HTML harness contains active recording, frame,
storage and network tripwires, with deliberate negative controls. Tests inspect
only track lifecycle and publication kind/source/count metadata. The harness is
not a product route or build entry; the production build checks that its marker
and the configuration fixture are absent. FastAPI's existing serving allowlist
does not serve test source paths.

LiveKit's published declarations reference two development-only packages, so
strict checking also pins `@livekit/throws-transformer` **0.1.8** and
`@types/sdp-transform` **2.15.0**. No compiler transformer is enabled. A narrow
`glob` **14.0.2** override under the helper avoids
[GHSA-3g3m-2fjr-6pw4](https://github.com/advisories/GHSA-3g3m-2fjr-6pw4).
Revisit that override when the helper resolves a patched release itself.

Live microphone/audio interoperability, browser-to-agent transport, phone/Safari
and Firefox device behavior remain separate authorized verification. This issue
does not claim a working live browser interview or measured audio latency.
