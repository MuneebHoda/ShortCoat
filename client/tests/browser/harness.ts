import type {
  LocalAudioTrack,
  RoomEvent as MediaRoomEventType,
  TrackPublishOptions,
} from "livekit-client";
import type { MicrophoneRoomPort } from "../../src/media/microphone";

const marker = "SHORTCOAT_MEDIA_BROWSER_FIXTURE";
const privateCanary = "SYNTHETIC_PRIVATE_PUBLICATION_DETAIL";
const captures: { audio: boolean; video: boolean }[] = [];
const tracks: MediaStreamTrack[] = [];
const attempts: { kind: string; source: TrackPublishOptions["source"] }[] = [];
const violations: string[] = [];
const violationSources: string[] = [];
const errors: string[] = [];
let publications = 0;
let unpublications = 0;
let replacements = 0;
let failPublication = false;
let deferCapture = false;
let releaseCapture: (() => void) | undefined;
let nextCapture: "normal" | "video" | "display-audio" = "normal";

function block(kind: string, source = kind): never {
  violations.push(kind);
  violationSources.push(source);
  throw new Error(`Synthetic privacy guard: ${kind}`);
}

// Active tripwires prove that the adapter cannot quietly add capture/storage/upload paths.
window.fetch = () => block("network", "fetch");
XMLHttpRequest.prototype.send = () => block("network", "xhr");
Object.defineProperty(navigator, "sendBeacon", {
  value: () => block("network", "beacon"),
});
for (const name of ["WebSocket", "RTCPeerConnection"]) {
  Object.defineProperty(window, name, {
    value: class {
      constructor() {
        block("network", name);
      }
    },
  });
}
for (const name of [
  "MediaRecorder",
  "ImageCapture",
  "MediaStreamTrackProcessor",
]) {
  Object.defineProperty(window, name, {
    value: class {
      constructor() {
        block(name === "MediaRecorder" ? "recording" : "capture");
      }
    },
  });
}
HTMLCanvasElement.prototype.getContext = () => block("capture");
HTMLCanvasElement.prototype.toBlob = () => block("capture");
HTMLCanvasElement.prototype.toDataURL = () => block("capture");
Object.defineProperty(HTMLVideoElement.prototype, "captureStream", {
  value: () => block("capture"),
});
Storage.prototype.setItem = () => block("storage");
for (const name of ["localStorage", "sessionStorage"] as const) {
  const storage = window[name];
  const guarded = new Proxy(storage, {
    set: () => block("storage"),
    defineProperty: () => block("storage"),
    get: (target, property) => {
      const value: unknown = Reflect.get(target, property, target);
      return typeof value === "function" ? value.bind(target) : value;
    },
  });
  Object.defineProperty(window, name, { get: () => guarded });
}
const cookie = Object.getOwnPropertyDescriptor(Document.prototype, "cookie");
Object.defineProperty(Document.prototype, "cookie", {
  configurable: true,
  get() {
    return cookie?.get?.call(this) as string | undefined;
  },
  set: () => block("storage"),
});
IDBFactory.prototype.open = () => block("storage");
if (typeof CacheStorage !== "undefined") {
  CacheStorage.prototype.open = () => block("storage");
}
if (navigator.serviceWorker) {
  navigator.serviceWorker.register = () => block("network", "service-worker");
}
Object.defineProperty(navigator.mediaDevices, "getDisplayMedia", {
  value: () => block("screen-capture"),
});

const originalCapture = navigator.mediaDevices.getUserMedia.bind(
  navigator.mediaDevices,
);
navigator.mediaDevices.getUserMedia = async (constraints) => {
  captures.push({ audio: !!constraints?.audio, video: !!constraints?.video });
  const mode = nextCapture;
  nextCapture = "normal";
  const stream = await originalCapture(
    mode === "video" ? { audio: false, video: true } : constraints,
  );
  for (const track of stream.getTracks()) {
    tracks.push(track);
    if (mode === "display-audio") {
      const settings = track.getSettings.bind(track);
      Object.defineProperty(track, "getSettings", {
        value: () => ({ ...settings(), displaySurface: "monitor" }),
      });
    }
  }
  if (deferCapture) {
    await new Promise<void>((resolve) => {
      releaseCapture = resolve;
    });
  }
  return stream;
};

// Runtime imports follow the guards, so accidental module-time capture is observable.
const { ConnectionState, RoomEvent, Track } = await import("livekit-client");
const { createLocalCameraPreview } = await import("../../src/media/camera");
const { MediaError } = await import("../../src/media/errors");
const { createMicrophoneController } =
  await import("../../src/media/microphone");

type MediaRoomEvent =
  | MediaRoomEventType.Reconnecting
  | MediaRoomEventType.Reconnected
  | MediaRoomEventType.Disconnected;

class FakeRoom implements MicrophoneRoomPort {
  state = ConnectionState.Connected;
  publication: { track: LocalAudioTrack } | undefined;
  listeners = new Map<MediaRoomEvent, Set<() => void>>();
  localParticipant = {
    publishTrack: async (
      track: LocalAudioTrack,
      options: TrackPublishOptions,
    ) => {
      attempts.push({
        kind: track.mediaStreamTrack.kind,
        source: options.source,
      });
      if (
        track.mediaStreamTrack.kind !== "audio" ||
        options.source !== Track.Source.Microphone
      ) {
        block("prohibited-publication");
      }
      if (failPublication) throw new Error(privateCanary);
      // The SDK's real replaceTrack implementation needs a sender, but this fake sends no bytes.
      track.sender = {
        transport: { state: "connected" },
        replaceTrack: async () => {
          replacements++;
        },
      } as unknown as RTCRtpSender;
      this.publication = { track };
      publications++;
    },
    unpublishTrack: async (
      track: LocalAudioTrack,
      stopOnUnpublish: boolean,
    ) => {
      unpublications++;
      if (this.publication?.track === track) this.publication = undefined;
      if (stopOnUnpublish) track.stop();
      track.sender = undefined;
    },
    getTrackPublication: (
      source: NonNullable<TrackPublishOptions["source"]>,
    ) => (source === Track.Source.Microphone ? this.publication : undefined),
  };

  on(event: MediaRoomEvent, handler: () => void): this {
    const listeners = this.listeners.get(event) ?? new Set<() => void>();
    listeners.add(handler);
    this.listeners.set(event, listeners);
    return this;
  }

  off(event: MediaRoomEvent, handler: () => void): this {
    this.listeners.get(event)?.delete(handler);
    return this;
  }

  emit(event: MediaRoomEvent): void {
    this.state =
      event === RoomEvent.Reconnecting
        ? ConnectionState.Reconnecting
        : event === RoomEvent.Disconnected
          ? ConnectionState.Disconnected
          : ConnectionState.Connected;
    for (const handler of this.listeners.get(event) ?? []) handler();
  }
}

const room = new FakeRoom();
const microphone = createMicrophoneController(room);
const camera = createLocalCameraPreview({ featureEnabled: true });
const previewElement = document.getElementById("preview");
if (!(previewElement instanceof HTMLVideoElement))
  throw new Error("Missing fixture preview");
const preview: HTMLVideoElement = previewElement;
const output = document.getElementById("status");
if (!output) throw new Error("Missing fixture status");

function render(): void {
  output!.textContent = `${microphone.snapshot().status}/${camera.snapshot().status}`;
}
microphone.subscribe(render);
camera.subscribe(render);
render();

function bind(
  id: string,
  operation: (event: Event) => void | Promise<void>,
): void {
  const button = document.getElementById(id);
  if (!button) throw new Error("Missing fixture button");
  button.addEventListener("click", (event) => {
    Promise.resolve()
      .then(() => operation(event))
      .catch((error: unknown) => {
        errors.push(
          error instanceof MediaError ? error.code : "unexpected-error",
        );
      });
  });
}

bind("start-mic", (event) => microphone.startMicrophone(event));
bind("replace-mic", (event) => microphone.replaceMicrophone(event));
bind("mute-mic", () => microphone.setMuted(true));
bind("unmute-mic", () => microphone.setMuted(false));
bind("stop-mic", () => microphone.stopMicrophone());
bind("enable-camera", (event) => camera.enable(preview, event));
bind("disable-camera", () => camera.disable());
bind("dispose", async () => {
  camera.dispose();
  await microphone.dispose();
});
window.addEventListener("pagehide", () => {
  camera.dispose();
  void microphone.dispose();
});

function snapshot() {
  return {
    marker,
    microphone: microphone.snapshot(),
    camera: camera.snapshot(),
    captures: [...captures],
    attempts: [...attempts],
    publications,
    unpublications,
    replacements,
    errors: [...errors],
    violations: [...violations],
    violationSources: [...violationSources],
    tracks: tracks.map((track) => ({
      kind: track.kind,
      state: track.readyState,
      enabled: track.enabled,
    })),
    previewAttached: preview.srcObject !== null,
    activePublication: !!room.publication,
    subscriptions: [...room.listeners.values()].reduce(
      (count, listeners) => count + listeners.size,
      0,
    ),
  };
}

export type HarnessSnapshot = ReturnType<typeof snapshot>;

const controls = {
  snapshot,
  setCaptureMode(mode: typeof nextCapture) {
    nextCapture = mode;
  },
  setPublicationFailure(value: boolean) {
    failPublication = value;
  },
  deferNextCapture() {
    deferCapture = true;
  },
  releaseCapture() {
    deferCapture = false;
    releaseCapture?.();
    releaseCapture = undefined;
  },
  emit(event: "reconnecting" | "reconnected" | "disconnected") {
    room.emit(
      event === "reconnecting"
        ? RoomEvent.Reconnecting
        : event === "reconnected"
          ? RoomEvent.Reconnected
          : RoomEvent.Disconnected,
    );
  },
  endMicrophoneHardware() {
    const track = room.publication?.track.mediaStreamTrack;
    track?.stop();
    track?.dispatchEvent(new Event("ended"));
  },
  endCameraHardware() {
    const stream = preview.srcObject;
    if (stream instanceof MediaStream) {
      for (const track of stream.getTracks()) {
        track.stop();
        track.dispatchEvent(new Event("ended"));
      }
    }
  },
  attemptPublication(
    method: "publishTrack" | "publishCamera" | "publishScreen",
  ) {
    try {
      Reflect.apply(Reflect.get(microphone, method), microphone, []);
    } catch {
      return "blocked";
    }
    return "allowed";
  },
  async attemptUntrustedStart() {
    try {
      await microphone.startMicrophone(new MouseEvent("click"));
      return "allowed";
    } catch (error: unknown) {
      return error instanceof MediaError ? error.code : "unexpected-error";
    }
  },
  requestSameOriginImage() {
    const image = new Image();
    image.src = "/src/media/synthetic-upload";
  },
  exerciseGuard(
    kind:
      | "network"
      | "storage"
      | "capture"
      | "recording"
      | "cookie"
      | "storage-assignment"
      | "indexeddb"
      | "cache",
  ) {
    const before = violations.length;
    try {
      if (kind === "network")
        void fetch("https://synthetic-unapproved.invalid/upload");
      if (kind === "storage") localStorage.setItem("synthetic", "synthetic");
      if (kind === "capture") document.createElement("canvas").getContext("2d");
      if (kind === "recording") Reflect.construct(MediaRecorder, []);
      if (kind === "cookie") document.cookie = "synthetic=synthetic";
      if (kind === "storage-assignment") localStorage.synthetic = "synthetic";
      if (kind === "indexeddb") indexedDB.open("synthetic");
      if (kind === "cache") void caches.open("synthetic");
    } catch {
      // Only the counted tripwire proves the negative control worked.
    }
    return violations.slice(before);
  },
};

declare global {
  interface Window {
    mediaHarness: typeof controls;
  }
}
window.mediaHarness = controls;
