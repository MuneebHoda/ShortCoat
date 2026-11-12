import {
  ConnectionState,
  type LocalAudioTrack,
  type TrackPublishOptions,
} from "livekit-client";

import type { MicrophoneRoomPort } from "../../src/media/microphone";

/*
 * Browser-side privacy tripwires for the #47 journey harness. Imported first,
 * so they are installed before any application module evaluates. HTTP stays
 * real because the Playwright test owns the API; every other sink records a
 * violation and throws.
 */
export const violations: string[] = [];
export const captures: { audio: boolean; video: boolean }[] = [];
export const tracks: MediaStreamTrack[] = [];
export const publications: {
  kind: string;
  source: TrackPublishOptions["source"];
}[] = [];

function blocked(kind: string): never {
  violations.push(kind);
  throw new Error("Synthetic journey privacy boundary.");
}

Storage.prototype.setItem = () => blocked("storage");
IDBFactory.prototype.open = () => blocked("indexeddb");
if (typeof CacheStorage !== "undefined")
  CacheStorage.prototype.open = () => blocked("cache");
Object.defineProperty(navigator, "sendBeacon", {
  value: () => blocked("beacon"),
});
// The application opens no socket. The only one allowed is the dev server's
// own `vite-hmr` client socket, which development CSS modules load and which
// connects asynchronously. Production has no such client; any other socket,
// including one for the interview room, is a violation.
const NativeSocket = window.WebSocket;
Object.defineProperty(window, "WebSocket", {
  value: class extends NativeSocket {
    constructor(url: string | URL, protocols?: string | string[]) {
      if (
        new URL(String(url), location.href).host !== location.host ||
        protocols !== "vite-hmr"
      )
        blocked("WebSocket");
      super(url, protocols);
    }
  },
});
for (const name of ["RTCPeerConnection", "MediaRecorder", "ImageCapture"]) {
  Object.defineProperty(window, name, {
    value: class {
      constructor() {
        blocked(name);
      }
    },
  });
}
if (navigator.serviceWorker)
  navigator.serviceWorker.register = () => blocked("service-worker");
Object.defineProperty(navigator.mediaDevices, "getDisplayMedia", {
  value: () => blocked("screen"),
});
const nativeCapture = navigator.mediaDevices.getUserMedia.bind(
  navigator.mediaDevices,
);
navigator.mediaDevices.getUserMedia = async (constraints) => {
  captures.push({ audio: !!constraints?.audio, video: !!constraints?.video });
  // The journey is audio-only: camera opt-in is not part of the App flow yet.
  if (constraints?.video) return blocked("camera");
  const stream = await nativeCapture(constraints);
  tracks.push(...stream.getTracks());
  return stream;
};

/** Records what the real microphone controller asks the room to publish. */
export function recordingRoom(): MicrophoneRoomPort {
  let current: LocalAudioTrack | undefined;
  return {
    state: ConnectionState.Connected,
    localParticipant: {
      async publishTrack(track, options) {
        publications.push({ kind: track.kind, source: options.source });
        current = track;
      },
      async unpublishTrack(track) {
        if (current === track) current = undefined;
      },
      getTrackPublication() {
        return current ? { track: current } : undefined;
      },
    },
    on() {},
    off() {},
  };
}
