import { useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ConnectionState,
  type LocalAudioTrack,
  type TrackPublishOptions,
} from "livekit-client";

import { createCameraPresence } from "../../src/camera/presence";
import type {
  WorkerReply,
  WorkerRequest,
} from "../../src/camera/worker-protocol";
import { createMicrophoneController } from "../../src/media";
import type { MicrophoneRoomPort } from "../../src/media/microphone";
import { createInterviewController } from "../../src/interview/controller";
import { DeviceCheckView, InterviewView } from "../../src/interview/views";
import type { InterviewStatus } from "../../src/interview/protocol";
import { FakeInterviewTransport, startResponse } from "../fixtures/interview";
import "../../src/style.css";

// Synthetic camera isolation fixture (#42). The real MediaPipe worker, model and
// Chromium's synthetic camera run; no person or applicant image is involved.
const marker = "SHORTCOAT_CAMERA_BROWSER_FIXTURE";
const violations: string[] = [];
const captures: { audio: boolean; video: boolean }[] = [];
const videoTracks: MediaStreamTrack[] = [];
const publications: { kind: string; source: TrackPublishOptions["source"] }[] =
  [];
const workerStats = { created: 0, terminated: 0, samples: 0 };
const search = new URLSearchParams(window.location.search);
// Chromium's synthetic camera shows no face. In "face" mode the real worker and
// model are still created, loaded and terminated, and the real camera runs, but
// the harness answers each frame itself with a fixed synthetic sample (closing
// the frame), so the running, pause and end paths do not depend on how fast the
// test machine's CPU runs the model. Real-model analysis of real frames is the
// "no face" test's job.
const syntheticFace = search.get("face") === "1";
const syntheticSample = {
  found: true,
  yaw: 0,
  pitch: 0,
  gazeH: 0,
  gazeV: 0,
  smile: 0.6,
  centerX: 0.5,
  centerY: 0.5,
  height: 0.4,
  brightness: 0.5,
};
const denyCamera = search.get("deny") === "1";
let currentTrack: LocalAudioTrack | undefined;
const mediaListeners = new Map<string, Set<() => void>>();
const mediaRoom: MicrophoneRoomPort = {
  state: ConnectionState.Connected,
  localParticipant: {
    async publishTrack(track, options) {
      publications.push({ kind: track.kind, source: options.source });
      currentTrack = track;
    },
    async unpublishTrack(track) {
      if (currentTrack === track) currentTrack = undefined;
    },
    getTrackPublication() {
      return currentTrack ? { track: currentTrack } : undefined;
    },
  },
  on(event, listener) {
    const set = mediaListeners.get(event) ?? new Set();
    set.add(listener);
    mediaListeners.set(event, set);
  },
  off(event, listener) {
    mediaListeners.get(event)?.delete(listener);
  },
};

function blocked(kind: string): never {
  violations.push(kind);
  throw new Error("Synthetic privacy boundary.");
}
window.fetch = () => blocked("fetch");
XMLHttpRequest.prototype.send = () => blocked("xhr");
Object.defineProperty(navigator, "sendBeacon", {
  value: () => blocked("beacon"),
});
for (const name of [
  "WebSocket",
  "RTCPeerConnection",
  "MediaRecorder",
  "ImageCapture",
]) {
  Object.defineProperty(window, name, {
    value: class {
      constructor() {
        blocked(name);
      }
    },
  });
}
Storage.prototype.setItem = () => blocked("storage");
IDBFactory.prototype.open = () => blocked("indexeddb");
if (typeof CacheStorage !== "undefined")
  CacheStorage.prototype.open = () => blocked("cache");
HTMLCanvasElement.prototype.toBlob = () => blocked("canvas-export");
HTMLCanvasElement.prototype.toDataURL = () => blocked("canvas-export");
const originalCapture = navigator.mediaDevices.getUserMedia.bind(
  navigator.mediaDevices,
);
navigator.mediaDevices.getUserMedia = async (constraints) => {
  captures.push({ audio: !!constraints?.audio, video: !!constraints?.video });
  if (constraints?.video && denyCamera)
    throw new DOMException("Synthetic permission denial", "NotAllowedError");
  const stream = await originalCapture(constraints);
  if (constraints?.video) videoTracks.push(...stream.getVideoTracks());
  return stream;
};
Object.defineProperty(navigator.mediaDevices, "getDisplayMedia", {
  value: () => blocked("screen"),
});

function worker() {
  const real = new Worker(
    new URL("../../src/camera/camera.worker.ts", import.meta.url),
    { type: "module" },
  );
  workerStats.created += 1;
  const wrapper = {
    onmessage: null as ((event: MessageEvent<WorkerReply>) => void) | null,
    onerror: null as ((event: Event) => void) | null,
    postMessage: (message: WorkerRequest, transfer?: Transferable[]) => {
      if (syntheticFace && message.type === "frame") {
        message.bitmap.close();
        workerStats.samples += 1;
        queueMicrotask(() =>
          wrapper.onmessage?.({
            data: { type: "sample", sample: syntheticSample },
          } as MessageEvent<WorkerReply>),
        );
        return;
      }
      real.postMessage(message, transfer ?? []);
    },
    terminate() {
      workerStats.terminated += 1;
      real.terminate();
    },
  };
  real.onmessage = (event: MessageEvent<WorkerReply>) => {
    if (event.data.type === "sample") workerStats.samples += 1;
    wrapper.onmessage?.(event);
  };
  real.onerror = (event) => wrapper.onerror?.(event);
  return wrapper;
}

const camera = createCameraPresence({
  featureEnabled: true,
  worker,
  // In "face" mode, cheap synthetic frames keep the lifecycle independent of how
  // fast the machine decodes the camera stream; the no-face test covers real
  // frame capture from the camera and real-model analysis.
  // Slow or busy CI machines can sample below the 3 fps product minimum, which
  // correctly turns feedback off; that rule is covered by the unit tests, so the
  // lifecycle test disables only that cutoff.
  ...(syntheticFace
    ? {
        frame: () => createImageBitmap(new ImageData(2, 2)),
        minimumFps: 0,
      }
    : {}),
});
const microphone = createMicrophoneController(mediaRoom);
const transport = new FakeInterviewTransport(microphone);
const controller = createInterviewController({
  startClient: {
    async start() {
      return startResponse;
    },
  },
  transportFactory: () => transport,
  camera,
});

export function Harness() {
  const [started, setStarted] = useState(false);
  return (
    <div className="main-content">
      {started ? (
        <InterviewView controller={controller} onBack={() => undefined} />
      ) : (
        <DeviceCheckView
          controller={controller}
          onStarted={() => setStarted(true)}
          onPreview={() => setStarted(true)}
        />
      )}
    </div>
  );
}

const harness = {
  marker,
  status(patch: Partial<InterviewStatus>) {
    transport.status(patch);
  },
  studentCaption(id: string) {
    transport.caption("Synthetic answer.", "student", id);
  },
  /** What the agent would receive from mw.getCameraMetrics. */
  agentRequest() {
    return transport.cameraReply?.() ?? null;
  },
  snapshot() {
    return {
      camera: camera.snapshot(),
      captures,
      publications,
      violations,
      worker: { ...workerStats },
      videoTracksEnded: videoTracks.every(
        (track) => track.readyState === "ended",
      ),
      videoTracks: videoTracks.length,
      selfViews: document.querySelectorAll("video").length,
    };
  },
  dispose: () => controller.dispose(),
};
declare global {
  interface Window {
    cameraHarness: typeof harness;
  }
}
window.cameraHarness = harness;
createRoot(document.getElementById("root")!).render(<Harness />);
