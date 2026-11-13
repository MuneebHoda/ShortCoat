# Camera presence feedback (#42)

Optional camera feedback measured entirely in the student's browser. It gives
presence cues (eye contact, greeting and closing smile share, steadiness and
framing). It is never an emotion or personality judgment, never part of any
score (FR-38), and never blocks starting or finishing an interview.

Sources: PRD FR-14 and FR-38; Technical Specification 6.1, 6.3, 14 and 16.1;
owner decisions of 2026-11-12 in [decisions](../docs/DECISIONS.md#camera-presence-42).

## When it runs

All three are required:

1. The global setting `EYE_TRACKING_ENABLED` (public config `eyeTrackingEnabled`).
2. The per-interview opt-in in setup, off by default.
3. Camera permission, requested by a tap on "Turn on camera" in the device check.

Calibration (3 seconds, "look at the middle of your screen") records a baseline
head pose and gaze, so looking at Dr. Morgan counts as eye contact. Without a
successful calibration, camera feedback is off for that interview.

Sampling runs **throughout the interview**: greeting, while Dr. Morgan speaks,
answers and closing (owner decision; this resolves the answer-only versus
greeting/closing question in Technical Specification 14). About 8 analyzed frames
per second on laptops and 4 on phones (coarse pointer and a small screen).

## Privacy boundary

- The camera track is attached only to one local, muted self-view element. The
  camera module has no room or publisher. LiveKit grants and the client publish
  the microphone only; the browser tests prove no video or screen publication.
- Frames are copied to an `ImageBitmap`, transferred to a dedicated worker,
  reduced to ten numbers and closed at once. No frame, image, landmark,
  blendshape or per-sample history is kept. Only running totals remain.
- The worker can reach only the application's origin: its own `fetch` guard
  refuses any other origin before sending, and its response CSP allows only
  `'self'` and the LiveKit origins in `connect-src`.
- Only the totals below leave the browser, and only as the reply to the bound
  agent's `mw.getCameraMetrics` RPC (`client/src/interview/transport.ts`). Any
  other caller gets a fixed error. A disabled or unavailable camera answers `{}`.
- Pause, end and leave stop the camera track and terminate the worker. Pause and
  end keep only the numeric totals; leave clears them too.
- Nothing is written to storage, URLs, logs or analytics.

## Wire contract (`mw.getCameraMetrics`, schema version 1)

Shared definitions: `core/matchwise_core/camera_metrics.py` (Pydantic) and
`client/src/camera/metrics.ts` (TypeScript), both checked against
`client/tests/fixtures/camera_metrics.json`. At most 15,000 bytes (LiveKit's RPC
payload limit); answer entries are dropped from the end to fit.

| Field                | Meaning                                                                                           |
| -------------------- | ------------------------------------------------------------------------------------------------- |
| `overall`            | Totals for the whole interview                                                                    |
| `greetingSmileShare` | Share of face-found greeting samples with a smile, or null                                        |
| `closingSmileShare`  | Same for the closing phase, or null                                                               |
| `answers[]`          | Totals per answer window, keyed by the student's final caption `segmentId` (`mw-<n>`), at most 64 |

Each totals object: `sampledSeconds`, `samples`, `faceFoundShare`,
`eyeContactShare`, `yawSdDegrees`, `pitchSdDegrees`, `lookAways`,
`centeredShare`, `faceSizeOkShare`, `faceTooSmallShare`, `faceTooLargeShare`,
`lightingOkShare`. Face-found, eye-contact and lighting shares are over all
samples (no visible face is not eye contact); head-pose spread and framing use
face-found samples and are null when no face was found.

Answer windows follow the agent's `listening` activity. The student's final
caption for that turn labels the most recent window; a silent window (for
example during a nudge) stays unlabeled and counts only toward `overall`.

## Report

The browser shows its own totals in a "Camera presence" section of the report
and PDF (ReportEnvelope v1 is unchanged). The agent may pass the same numbers to
the evaluator only to shape the camera presence tips; they never reach domain
scoring, the weighted average or the global rating (#115).

## Provisional thresholds

Owner decision 2026-11-12: **provisional**, tuned during pilot QA (#49).

| Measure                   | Rule                                                                                                                |
| ------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| Eye contact               | Face found, yaw within ±15° and pitch within ±12° of the baseline, and each gaze offset within 0.35 of the baseline |
| Look-away                 | A run of non-eye-contact time longer than 2 s counts once                                                           |
| Smile                     | Mean of `mouthSmileLeft` and `mouthSmileRight` at least 0.5                                                         |
| Centered                  | Face box center within the middle 40% of the frame on both axes                                                     |
| Face size                 | Face box height 25% to 60% of the frame                                                                             |
| Lighting                  | Mean luma of a 32×24 thumbnail between 0.25 and 0.85                                                                |
| Low frame rate            | Below 3 analyzed frames per second over 10 s turns feedback off                                                     |
| Steadiness tip            | Yaw or pitch standard deviation above 8°, or more than 1 look-away per minute                                       |
| Framing and lighting tips | Face found below 80%, centered below 80%, too small or too large above 20%, lit below 80%                           |

## Runtime and model provenance

| Item          | Value                                                                                                                                                                                                                                                                                                     |
| ------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Library       | `@mediapipe/tasks-vision` **0.10.35**, npm, Apache-2.0, integrity `sha512-HOvadwVRE6JC+45nyYhmnywnr5h/J8KZvOeUNVOG9q/0875pZgItznFB9bRTvLc264YSJqiZ1NsIpCStJw/egg==`                                                                                                                                       |
| Loader        | `vision_wasm_module_internal.js`, SHA-256 `1f1d6215324a1fe62f6742d49a3db911170987ca18ad8c1b75f1a1c82acf2b44`                                                                                                                                                                                              |
| WASM binary   | `vision_wasm_module_internal.wasm`, SHA-256 `617b8e0248dbd27e9d7ece4218004eae4cefb499196d1bb4fa0e3fef21708756`                                                                                                                                                                                            |
| Model         | `client/src/camera/assets/face_landmarker.task` (float16, version 1), from `https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task`, SHA-256 `64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff`                                   |
| Model license | Apache License 2.0, stated in Google's "Model Card MediaPipe Face Mesh V2" and "Model Card Blendshape V2" (storage.googleapis.com/mediapipe-assets, read 2026-11-12). Both cards state the outputs "do not provide facial recognition or identification and do not store any unique face representation". |

**Why 0.10.35 and not 1.x.** Every 1.x release checked (1.0.0, 1.1.1, 1.2.2,
1.2.3) contains a built-in usage logger that POSTs task statistics to
`https://odml.pa.googleapis.com/v1/log` every 60 seconds and when a task closes.
0.10.35 (April 2026) has no such code. A third-party call from the camera feature
would contradict the approved privacy notice, so the pin stays at 0.10.35 until a
release without that logger is reviewed. `scripts/check-production-build.mjs`
fails the build if any built file names that endpoint or a model/script CDN, or if
any MediaPipe asset differs from the checksums above.

**API verification.** Google's web guide (ai.google.dev) was not reachable from
the build environment (network policy). The API was verified against Google's
own published sources: the package's `vision.d.ts`, the MediaPipe source file
`mediapipe/tasks/web/vision/face_landmarker/face_landmarker_options.d.ts` on
GitHub, and the two model cards above (blendshape names `eyeLookIn/Out/Up/Down`
`Left/Right` and `mouthSmileLeft/Right`). FaceLandmarker runs in `VIDEO` mode,
CPU delegate, one face, with blendshapes and facial transformation matrices.
The transformation matrix is read column-major (`MatrixData` default layout).

## Verification

```sh
npm run test --prefix client -- src/camera src/interview
npm run build --prefix client
cd client && npx playwright test camera.spec.ts
```

The browser test runs the real worker, wasm and model on Chromium's synthetic
camera. Because that camera shows no face, its "face" mode replaces only the
per-frame result with a fixed synthetic sample to exercise running, pause,
resume and end. No person or applicant image is used anywhere.

Measured analysis rate (numbers only):

| Environment                                                     | Target | Measured |
| --------------------------------------------------------------- | ------ | -------- |
| Headless Chrome, Linux container, synthetic camera (2026-11-12) | 8 fps  | 5.6 fps  |
| Laptop (Taha, `matchwise-dev`)                                  | 8 fps  | pending  |
| Phone (Taha, `matchwise-dev`)                                   | 4 fps  | pending  |
