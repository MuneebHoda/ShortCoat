# M5. Camera presence (opt-in, browser only)

## Goal

Students who opt in get camera presence cues in their report (eye contact, head steadiness, facial engagement, framing), computed entirely in their browser. The camera is never published to the room and no image ever leaves the device.

## Read first

- `AGENTS.md`, `docs/DECISIONS.md`
- PRD FR-14 and FR-38
- Spec 6.1, 14, 16.1 (CSP)

## Needs from Taha

A laptop and a phone with cameras for the manual check.

## Verify before coding (record answers in docs/DECISIONS.md)

- Current `@mediapipe/tasks-vision` FaceLandmarker API in video mode, blendshapes and facial transformation matrices, and which WASM and model files to self-host.
- Frame-rate measurement and throttling on mobile browsers.

## Scope

1. Only when `EYE_TRACKING_ENABLED=true`, the student opted in, and camera permission was granted.
2. FaceLandmarker in video mode with self-hosted assets in `client/public/mediapipe/` (CSP allows only our origin for them).
3. Calibration in the device check (3 s, "Look at Dr. Morgan") for baseline head pose and gaze.
4. Sampling about 8 fps on laptops and 4 fps on phones, only while the student is answering (answer windows from agent state and the student's speaking indicator).
5. Aggregates per answer and overall, with the default thresholds in Spec 14 (yaw within 15 degrees, pitch within 12 degrees, look-aways over 2 s, framing and brightness checks). Engagement cues only, never emotions or personality.
6. RPC handler `mw.getCameraMetrics` returns the aggregates (or `{}` when disabled); the agent merges them into the report (M4 path).
7. Fallback: if the model fails to load or runs below 3 fps, disable with a note and omit the report section.
8. Self-view tile on the Interview page when the camera is on.

## Acceptance (automated)

- Vitest unit tests for aggregates using synthetic landmark and pose sequences (eye contact share, steadiness, look-aways, framing).
- A test that the LiveKit token grants cannot publish camera or screen share (from M1) still passes.
- The full check command passes.

## How Taha checks it

1. Run an interview with camera feedback on, on a laptop and on a phone. Look away a few times on purpose.
2. In the browser's developer tools (Network and WebRTC internals on a laptop), confirm no video track is published and no images are uploaded.
3. Confirm the report's camera section reflects what you did, in neutral presence language.

## Summary to return

As in `AGENTS.md` Section 6, plus measured fps on each device.
