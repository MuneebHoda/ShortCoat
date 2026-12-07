import { useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ConnectionState,
  type LocalAudioTrack,
  type TrackPublishOptions,
} from "livekit-client";

import { createMicrophoneController } from "../../src/media";
import type { MicrophoneRoomPort } from "../../src/media/microphone";
import { createInterviewController } from "../../src/interview/controller";
import { DeviceCheckView, InterviewView } from "../../src/interview/views";
import type { InterviewStatus } from "../../src/interview/protocol";
import { FakeInterviewTransport, startResponse } from "../fixtures/interview";
import "../../src/style.css";

const marker = "SHORTCOAT_INTERVIEW_BROWSER_FIXTURE";
const violations: string[] = [];
const captures: { audio: boolean; video: boolean }[] = [];
const tracks: MediaStreamTrack[] = [];
const publications: { kind: string; source: TrackPublishOptions["source"] }[] =
  [];
let denyMicrophone = false;
let startDelayMs = 0;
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
if (navigator.serviceWorker)
  navigator.serviceWorker.register = () => blocked("service-worker");
const originalCapture = navigator.mediaDevices.getUserMedia.bind(
  navigator.mediaDevices,
);
navigator.mediaDevices.getUserMedia = async (constraints) => {
  captures.push({ audio: !!constraints?.audio, video: !!constraints?.video });
  if (constraints?.video) return blocked("camera");
  if (denyMicrophone)
    throw new DOMException("Synthetic permission denial", "NotAllowedError");
  const stream = await originalCapture(constraints);
  tracks.push(...stream.getTracks());
  return stream;
};
Object.defineProperty(navigator.mediaDevices, "getDisplayMedia", {
  value: () => blocked("screen"),
});

const microphone = createMicrophoneController(mediaRoom);
const transport = new FakeInterviewTransport(microphone);
const controller = createInterviewController({
  startClient: {
    async start() {
      transport.operations.push("http-start-fake");
      if (startDelayMs)
        await new Promise((resolve) => setTimeout(resolve, startDelayMs));
      return startResponse;
    },
  },
  transportFactory: () => transport,
});

export function Harness() {
  const [started, setStarted] = useState(false);
  return (
    <div className="main-content">
      {started ? (
        <InterviewView
          controller={controller}
          onBack={() => {
            void controller.dispose();
            setStarted(false);
          }}
        />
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
  delayStart(ms: number) {
    startDelayMs = ms;
  },
  denyMicrophone(value: boolean) {
    denyMicrophone = value;
  },
  status(patch: Partial<InterviewStatus>) {
    transport.status(patch);
  },
  caption(
    text: string,
    speaker: "interviewer" | "student" = "interviewer",
    typed = false,
  ) {
    transport.caption(text, speaker, undefined, typed);
  },
  forgedCaption(text: string) {
    transport.message("lk.transcription", text, "forged-participant");
  },
  lostAck(value: boolean) {
    transport.lostAck = value;
  },
  hangControl(value: boolean) {
    transport.hangControl = value;
  },
  reconnect() {
    transport.emit({ kind: "reconnecting" });
    transport.emit({ kind: "reconnected" });
  },
  snapshot() {
    return {
      controls: transport.controls,
      typed: transport.typed,
      operations: transport.operations,
      captures,
      publications,
      violations,
      allTracksStopped: tracks.every((track) => track.readyState === "ended"),
      state: controller.snapshot(),
    };
  },
  dispose: () => controller.dispose(),
};
declare global {
  interface Window {
    interviewHarness: typeof harness;
  }
}
window.interviewHarness = harness;
createRoot(document.getElementById("root")!).render(<Harness />);
