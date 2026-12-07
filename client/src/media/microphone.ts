import {
  ConnectionState,
  LocalAudioTrack,
  RoomEvent,
  Track,
  type TrackPublishOptions,
} from "livekit-client";

import { getMediaDevices, stopStream } from "./capture";
import { MediaError, type MediaErrorCode } from "./errors";
import { requireUserGesture } from "./gesture";

type MicrophoneRoomEvent =
  RoomEvent.Reconnecting | RoomEvent.Reconnected | RoomEvent.Disconnected;

export interface MicrophoneRoomPort {
  readonly state: ConnectionState;
  readonly localParticipant: {
    publishTrack(
      track: LocalAudioTrack,
      options: TrackPublishOptions,
    ): Promise<unknown>;
    unpublishTrack(
      track: LocalAudioTrack,
      stopOnUnpublish: boolean,
    ): Promise<unknown>;
    getTrackPublication(
      source: Track.Source,
    ): { readonly track?: unknown } | undefined;
  };
  on(event: MicrophoneRoomEvent, listener: () => void): unknown;
  off(event: MicrophoneRoomEvent, listener: () => void): unknown;
}

export type MicrophoneStatus =
  | "idle"
  | "requesting"
  | "publishing"
  | "active"
  | "reconnecting"
  | "error"
  | "disposed";

export type MicrophoneSnapshot = Readonly<{
  status: MicrophoneStatus;
  muted: boolean;
  error: MediaErrorCode | null;
}>;

export interface MicrophoneController {
  snapshot(): MicrophoneSnapshot;
  subscribe(listener: () => void): () => void;
  startMicrophone(event: Event, connected?: Promise<void>): Promise<void>;
  replaceMicrophone(event: Event): Promise<void>;
  setMuted(muted: boolean): Promise<void>;
  stopMicrophone(): Promise<void>;
  dispose(): Promise<void>;
}

const microphoneConstraints: MediaStreamConstraints = {
  audio: {
    echoCancellation: true,
    noiseSuppression: true,
    autoGainControl: true,
    channelCount: 1,
  },
  video: false,
};
const publicationOptions: TrackPublishOptions = {
  source: Track.Source.Microphone,
  preConnectBuffer: false,
  stopMicTrackOnMute: false,
};

const owners = new WeakMap<MicrophoneRoomPort, symbol>();

type OwnedMicrophone = {
  stream: MediaStream;
  raw: MediaStreamTrack;
  local: LocalAudioTrack;
  removeEnded: () => void;
  operation: Promise<void>;
  release?: Promise<void>;
  incoming?: MediaStreamTrack;
};

function validateCapture(stream: MediaStream): MediaStreamTrack {
  try {
    const tracks = stream.getTracks();
    const track = tracks[0];
    if (
      tracks.length !== 1 ||
      track.kind !== "audio" ||
      track.readyState !== "live" ||
      "displaySurface" in track.getSettings()
    ) {
      throw new MediaError("invalid_microphone");
    }
    return track;
  } catch {
    throw new MediaError("invalid_microphone");
  }
}

function captureError(error: unknown): MediaErrorCode {
  if (error instanceof MediaError) return error.code;
  if (
    error !== null &&
    typeof error === "object" &&
    "name" in error &&
    (error.name === "NotAllowedError" || error.name === "SecurityError")
  ) {
    return "microphone_denied";
  }
  return "microphone_unavailable";
}

export function createMicrophoneController(
  room: MicrophoneRoomPort,
): MicrophoneController {
  const owner = Symbol("microphone owner");
  const listeners = new Set<() => void>();
  let state: MicrophoneSnapshot = Object.freeze({
    status: "idle",
    muted: false,
    error: null,
  });
  let current: OwnedMicrophone | undefined;
  let generation = 0;
  let disposed = false;
  let startOperation: Promise<void> | undefined;
  let cancelJoinCapture: (() => void) | undefined;
  let replacementOperation: Promise<void> | undefined;
  let disposal: Promise<void> | undefined;

  function update(
    status: MicrophoneStatus,
    error: MediaErrorCode | null = null,
    muted = state.muted,
  ): void {
    state = Object.freeze({
      status: disposed ? "disposed" : status,
      error,
      muted,
    });
    for (const listener of listeners) {
      try {
        listener();
      } catch {
        // A failed view observer must never prevent release of local media.
        listeners.delete(listener);
      }
    }
  }

  function releaseOwner(): void {
    if (owners.get(room) === owner) owners.delete(room);
  }

  function cancelled(epoch: number): boolean {
    return disposed || epoch !== generation || owners.get(room) !== owner;
  }

  function stopKnown(resource: OwnedMicrophone): boolean {
    resource.removeEnded();
    let stopped = stopStream(resource.stream);
    if (resource.incoming) {
      try {
        resource.incoming.stop();
      } catch {
        stopped = false;
      }
    }
    try {
      resource.local.stop();
    } catch {
      stopped = false;
    }
    return stopped;
  }

  function waitForReconnect(signal?: AbortSignal): Promise<void> {
    if (room.state !== ConnectionState.Reconnecting || signal?.aborted)
      return Promise.resolve();
    return new Promise<void>((resolve) => {
      const settled = () => {
        room.off(RoomEvent.Reconnected, settled);
        room.off(RoomEvent.Disconnected, settled);
        signal?.removeEventListener("abort", settled);
        resolve();
      };
      room.on(RoomEvent.Reconnected, settled);
      room.on(RoomEvent.Disconnected, settled);
      signal?.addEventListener("abort", settled, { once: true });
      if (room.state !== ConnectionState.Reconnecting) settled();
    });
  }

  function release(resource: OwnedMicrophone): Promise<void> {
    if (resource.release) return resource.release;
    const initiallyStopped = stopKnown(resource);
    const pending = resource.operation;
    const operation = (async () => {
      await pending;
      // The SDK may still republish this wrapper while reconnecting. Stop capture
      // now, but finish unpublication only after that automatic operation settles.
      await waitForReconnect();
      let released = stopKnown(resource) && initiallyStopped;
      try {
        await room.localParticipant.unpublishTrack(resource.local, true);
      } catch {
        released = false;
      }
      if (!released) throw new MediaError("release_failed");
      if (current === resource) current = undefined;
      releaseOwner();
    })();
    resource.release = operation;
    operation.catch(() => {
      // Retain ownership after uncertain unpublication; an explicit stop can retry.
      if (resource.release === operation) resource.release = undefined;
    });
    return operation;
  }

  function invalidate(): number {
    cancelJoinCapture?.();
    startOperation = undefined;
    replacementOperation = undefined;
    return ++generation;
  }

  function failAndRelease(code: MediaErrorCode): void {
    invalidate();
    update("error", code);
    if (!current) {
      releaseOwner();
      return;
    }
    void release(current).catch(() => update("error", "release_failed"));
  }

  function observeEnded(resource: OwnedMicrophone): void {
    const raw = resource.raw;
    const onEnded = () => {
      if (current === resource && resource.raw === raw && !resource.release) {
        failAndRelease("microphone_ended");
      }
    };
    raw.addEventListener("ended", onEnded);
    resource.removeEnded = () => raw.removeEventListener("ended", onEnded);
  }

  function reserve(beforeConnection = false): void {
    if (!beforeConnection && room.state !== ConnectionState.Connected) {
      throw new MediaError("room_disconnected");
    }
    if (owners.has(room) && owners.get(room) !== owner) {
      throw new MediaError("microphone_in_use");
    }
    const publication = room.localParticipant.getTrackPublication(
      Track.Source.Microphone,
    );
    if (publication && publication.track !== current?.local) {
      throw new MediaError("microphone_in_use");
    }
    owners.set(room, owner);
  }

  function captureForJoin(
    permission: Promise<MediaStream>,
    connected: Promise<boolean>,
  ): Promise<MediaStream> {
    // Permission and authenticated connection settle independently. A browser
    // can grant the original request even after the student has left.
    return new Promise((resolve, reject) => {
      let waiting = true;
      let held: MediaStream | undefined;
      const reconnect = new AbortController();
      const fail = (error: unknown) => {
        if (!waiting) return;
        waiting = false;
        reconnect.abort();
        cancelJoinCapture = undefined;
        reject(
          held && !stopStream(held) ? new MediaError("release_failed") : error,
        );
      };
      cancelJoinCapture = () => fail(new MediaError("cancelled"));
      const capture = permission.then((stream) => {
        if (!waiting) {
          stopStream(stream);
          return;
        }
        held = stream;
        validateCapture(stream);
      });
      const ready = connected.then((ok) => {
        if (!ok) throw new MediaError("room_disconnected");
      });
      void Promise.all([capture, ready]).then(async () => {
        if (waiting && room.state === ConnectionState.Reconnecting) {
          await waitForReconnect(reconnect.signal);
        }
        if (!waiting || !held) return;
        waiting = false;
        cancelJoinCapture = undefined;
        resolve(held);
      }, fail);
    });
  }

  async function acquire(
    epoch: number,
    connected?: Promise<boolean>,
  ): Promise<void> {
    let stream: MediaStream | undefined;
    let resource: OwnedMicrophone | undefined;
    let phase: "capture" | "publication" = "capture";
    try {
      update("requesting");
      if (cancelled(epoch)) throw new MediaError("cancelled");
      const permission = getMediaDevices().getUserMedia(microphoneConstraints);
      stream = connected
        ? await captureForJoin(permission, connected)
        : await permission;
      if (cancelled(epoch)) throw new MediaError("cancelled");
      reserve();
      const raw = validateCapture(stream);
      phase = "publication";
      const local = new LocalAudioTrack(
        raw,
        microphoneConstraints.audio as MediaTrackConstraints,
        true,
      );
      local.source = Track.Source.Microphone;
      let settled!: () => void;
      resource = {
        stream,
        raw,
        local,
        removeEnded: () => undefined,
        operation: new Promise<void>((resolve) => {
          settled = resolve;
        }),
      };
      current = resource;
      stream = undefined;
      observeEnded(resource);
      try {
        if (state.muted) await local.mute();
        update("publishing");
        if (cancelled(epoch)) throw new MediaError("cancelled");
        await room.localParticipant.publishTrack(local, publicationOptions);
      } finally {
        settled();
      }
      if (cancelled(epoch)) throw new MediaError("cancelled");
      if (resource.raw.readyState !== "live") {
        throw new MediaError("microphone_ended");
      }
      update(
        room.state === ConnectionState.Reconnecting ? "reconnecting" : "active",
      );
    } catch (error) {
      let code =
        error instanceof MediaError
          ? error.code
          : phase === "capture"
            ? captureError(error)
            : "publication_failed";
      if (resource) {
        try {
          await release(resource);
        } catch {
          code = "release_failed";
        }
      } else {
        if (stream && !stopStream(stream)) code = "release_failed";
        if (!current && epoch === generation) releaseOwner();
      }
      if (!disposed && epoch === generation) update("error", code);
      throw new MediaError(code);
    }
  }

  function startMicrophone(
    event: Event,
    connected?: Promise<void>,
  ): Promise<void> {
    const ready = connected?.then(
      () => true,
      () => false,
    );
    requireUserGesture(event);
    if (disposed) return Promise.reject(new MediaError("disposed"));
    if (startOperation) return startOperation;
    if (current) {
      if (current.release) return Promise.reject(new MediaError("cancelled"));
      if (current.raw.readyState === "live") return Promise.resolve();
      failAndRelease("microphone_ended");
      return Promise.reject(new MediaError("microphone_ended"));
    }
    try {
      reserve(ready !== undefined);
    } catch (error) {
      const code =
        error instanceof MediaError ? error.code : "publication_failed";
      update("error", code);
      return Promise.reject(new MediaError(code));
    }
    const epoch = ++generation;
    const operation = acquire(epoch, ready);
    startOperation = operation;
    const clear = () => {
      if (startOperation === operation) startOperation = undefined;
    };
    operation.then(clear, clear);
    return operation;
  }

  async function replace(
    resource: OwnedMicrophone,
    epoch: number,
  ): Promise<void> {
    let candidate: MediaStream | undefined;
    let settled: (() => void) | undefined;
    let phase: "capture" | "replacement" = "capture";
    try {
      candidate = await getMediaDevices().getUserMedia(microphoneConstraints);
      if (cancelled(epoch) || resource.release) {
        throw new MediaError("cancelled");
      }
      const raw = validateCapture(candidate);
      phase = "replacement";
      raw.enabled = !state.muted;
      resource.incoming = raw;
      resource.operation = new Promise<void>((resolve) => {
        settled = resolve;
      });
      try {
        await resource.local.replaceTrack(raw, { userProvidedTrack: true });
        if (cancelled(epoch) || resource.release) {
          throw new MediaError("cancelled");
        }
        validateCapture(candidate);
        resource.removeEnded();
        const previous = resource.stream;
        resource.stream = candidate;
        resource.raw = raw;
        resource.incoming = undefined;
        candidate = undefined;
        observeEnded(resource);
        if (!stopStream(previous)) throw new MediaError("release_failed");
        if (state.muted) await resource.local.mute();
      } finally {
        settled?.();
        settled = undefined;
        resource.incoming = undefined;
      }
      update(
        room.state === ConnectionState.Reconnecting ? "reconnecting" : "active",
      );
    } catch (error) {
      let code =
        error instanceof MediaError
          ? error.code
          : phase === "capture"
            ? captureError(error)
            : "replacement_failed";
      if (candidate && !stopStream(candidate)) code = "release_failed";
      settled?.();
      try {
        await release(resource);
      } catch {
        code = "release_failed";
      }
      if (!disposed && epoch === generation) update("error", code);
      throw new MediaError(code);
    }
  }

  function replaceMicrophone(event: Event): Promise<void> {
    requireUserGesture(event);
    if (disposed) return Promise.reject(new MediaError("disposed"));
    if (!current) return startMicrophone(event);
    if (replacementOperation) return replacementOperation;
    if (startOperation || current.release) {
      return Promise.reject(new MediaError("cancelled"));
    }
    if (room.state !== ConnectionState.Connected) {
      return Promise.reject(new MediaError("room_disconnected"));
    }
    const operation = replace(current, generation);
    replacementOperation = operation;
    const clear = () => {
      if (replacementOperation === operation) replacementOperation = undefined;
    };
    operation.then(clear, clear);
    return operation;
  }

  async function setMuted(muted: boolean): Promise<void> {
    if (disposed) throw new MediaError("disposed");
    const resource = current;
    const epoch = generation;
    update(state.status, state.error, muted);
    if (!resource) return;
    if (cancelled(epoch) || current !== resource)
      throw new MediaError("cancelled");
    if (resource.release) throw new MediaError("cancelled");
    if (resource.raw.readyState !== "live") {
      failAndRelease("microphone_ended");
      throw new MediaError("microphone_ended");
    }
    if (muted) {
      resource.raw.enabled = false;
      if (resource.incoming) resource.incoming.enabled = false;
    }
    try {
      if (muted) await resource.local.mute();
      else await resource.local.unmute();
    } catch {
      resource.raw.enabled = false;
      if (cancelled(epoch) || current !== resource) {
        throw new MediaError("cancelled");
      }
      failAndRelease("publication_failed");
      throw new MediaError("publication_failed");
    }
  }

  async function stopMicrophone(): Promise<void> {
    const epoch = invalidate();
    const resource = current;
    if (!resource) {
      releaseOwner();
      update("idle");
      return;
    }
    try {
      await release(resource);
    } catch {
      if (epoch === generation) update("error", "release_failed");
      throw new MediaError("release_failed");
    }
    if (epoch === generation) update("idle");
  }

  const onReconnecting = () => {
    if (current && !current.release) update("reconnecting", state.error);
  };
  const onReconnected = () => {
    if (!current || current.release || startOperation) return;
    const publication = room.localParticipant.getTrackPublication(
      Track.Source.Microphone,
    );
    if (
      current.raw.readyState !== "live" ||
      publication?.track !== current.local
    ) {
      failAndRelease("publication_failed");
      return;
    }
    update("active");
  };
  const onDisconnected = () => failAndRelease("room_disconnected");
  room.on(RoomEvent.Reconnecting, onReconnecting);
  room.on(RoomEvent.Reconnected, onReconnected);
  room.on(RoomEvent.Disconnected, onDisconnected);

  function dispose(): Promise<void> {
    if (disposal) return disposal;
    disposed = true;
    room.off(RoomEvent.Reconnecting, onReconnecting);
    room.off(RoomEvent.Reconnected, onReconnected);
    room.off(RoomEvent.Disconnected, onDisconnected);
    disposal = stopMicrophone();
    listeners.clear();
    return disposal;
  }

  return Object.freeze({
    snapshot: () => state,
    subscribe: (listener: () => void) => {
      if (!disposed) listeners.add(listener);
      return () => listeners.delete(listener);
    },
    startMicrophone,
    replaceMicrophone,
    setMuted,
    stopMicrophone,
    dispose,
  });
}
