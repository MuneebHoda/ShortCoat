import { useCallback, useSyncExternalStore } from "react";

import type { CameraPresence, CameraPresenceSnapshot } from "./presence";
import "./camera.css";

function useCamera(camera: CameraPresence): CameraPresenceSnapshot {
  return useSyncExternalStore(
    camera.subscribe,
    camera.snapshot,
    camera.snapshot,
  );
}

const unavailableText: Record<string, string> = {
  denied:
    "Camera permission was not granted, so camera feedback is off for this interview. Your interview continues normally.",
  camera:
    "Your camera could not be started, so camera feedback is off for this interview. Your interview continues normally.",
  model:
    "Camera feedback could not load on this device, so it is off for this interview. Your interview continues normally.",
  low_fps:
    "This device could not analyze the camera quickly enough, so camera feedback is off for this interview. Your interview continues normally.",
  calibration:
    "Camera feedback was not calibrated, so it is off for this interview. Your interview continues normally.",
};

function SelfView({ camera }: { camera: CameraPresence }) {
  const mount = useCallback(
    (node: HTMLDivElement | null) => camera.mount(node),
    [camera],
  );
  return <div className="camera-self-view" ref={mount} />;
}

/** Device check: opt-in, permission, calibration. It never blocks Start. */
export function CameraDeviceCheck({ camera }: { camera: CameraPresence }) {
  const state = useCamera(camera);
  return (
    <div className="device-check-card camera-check" aria-live="polite">
      <span className="device-number" aria-hidden="true">
        03
      </span>
      <h2>Camera feedback (optional)</h2>
      <p>
        Your camera is analyzed only inside this browser to give presence tips
        such as eye contact, steadiness and framing. Video never leaves your
        device, and these tips are never part of your interview score.
      </p>
      {state.status !== "unavailable" && state.status !== "off" && (
        <SelfView camera={camera} />
      )}
      {state.status === "off" && (
        <button
          className="button button-outline"
          type="button"
          onClick={(event) => void camera.enable(event.nativeEvent)}
        >
          Turn on camera
        </button>
      )}
      {state.status === "starting" && (
        <p role="status">Preparing camera feedback…</p>
      )}
      {state.status === "ready" && !state.calibrated && (
        <>
          <p>
            Look at the middle of your screen, where Dr. Morgan appears, then
            select Calibrate. It takes three seconds.
          </p>
          {state.calibrationFailed && (
            <p role="alert">
              We could not see your face clearly. Center your face in the view
              and try again.
            </p>
          )}
          <button
            className="button button-outline"
            type="button"
            onClick={() => void camera.calibrate()}
          >
            Calibrate
          </button>
        </>
      )}
      {state.status === "calibrating" && (
        <p role="status">
          Calibrating. Keep looking at the middle of your screen.
        </p>
      )}
      {state.status === "ready" && state.calibrated && (
        <p role="status">Camera feedback is ready.</p>
      )}
      {state.status === "unavailable" && state.reason && (
        <p role="status">{unavailableText[state.reason]}</p>
      )}
    </div>
  );
}

/** Interview room: the local self-view tile and a plain status line. */
export function CameraInterviewTile({ camera }: { camera: CameraPresence }) {
  const state = useCamera(camera);
  if (state.status === "off" || state.status === "disposed") return null;
  return (
    <div className="camera-interview-tile">
      {["running", "ready"].includes(state.status) && (
        <SelfView camera={camera} />
      )}
      <p className="camera-interview-status" role="status">
        {state.status === "running"
          ? `Camera feedback on${state.fps !== null ? ` · ${state.fps} frames per second` : ""}. Video stays on this device.`
          : state.status === "paused"
            ? "Camera feedback paused. Your camera is off."
            : state.status === "finished"
              ? "Camera feedback finished. Your camera is off."
              : state.status === "unavailable" && state.reason
                ? unavailableText[state.reason]
                : "Camera feedback is starting."}
      </p>
    </div>
  );
}
