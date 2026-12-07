import {
  afterEach,
  beforeEach,
  describe,
  expect,
  expectTypeOf,
  it,
  vi,
} from "vitest";
import {
  ConnectionState,
  RoomEvent,
  Track,
  type LocalAudioTrack,
  type Room,
} from "livekit-client";

import {
  createMicrophoneController,
  type MicrophoneRoomPort,
} from "./microphone";

const PRIVATE = "SYNTHETIC_PRIVATE_DEVICE_ERROR";

class FakeTrack extends EventTarget {
  readyState: MediaStreamTrackState = "live";
  enabled = true;
  stop = vi.fn(() => {
    this.readyState = "ended";
  });
  getSettings = vi.fn<() => MediaTrackSettings>(() => ({}));

  constructor(readonly kind: "audio" | "video" = "audio") {
    super();
  }

  end(): void {
    this.readyState = "ended";
    this.dispatchEvent(new Event("ended"));
  }

  native(): MediaStreamTrack {
    return this as unknown as MediaStreamTrack;
  }
}

const { FakeLocalAudioTrack } = vi.hoisted(() => ({
  FakeLocalAudioTrack: class {
    source = "unknown";
    isMuted = false;
    readonly kind = "audio";
    replaceFailure = false;
    muteFailure = false;
    stopFailure = false;
    replaceWait: Promise<void> | undefined;
    muteWait: Promise<void> | undefined;
    replaced: Array<{ track: MediaStreamTrack; options: unknown }> = [];
    replacementEnabledAtEntry: boolean[] = [];

    constructor(
      public mediaStreamTrack: MediaStreamTrack,
      readonly constraints: MediaTrackConstraints,
      readonly isUserProvided: boolean,
    ) {}

    async mute(): Promise<this> {
      await this.muteWait;
      if (this.muteFailure) throw new Error("SYNTHETIC_PRIVATE_DEVICE_ERROR");
      this.isMuted = true;
      this.mediaStreamTrack.enabled = false;
      return this;
    }

    async unmute(): Promise<this> {
      await this.muteWait;
      if (this.muteFailure) throw new Error("SYNTHETIC_PRIVATE_DEVICE_ERROR");
      this.isMuted = false;
      this.mediaStreamTrack.enabled = true;
      return this;
    }

    async replaceTrack(
      track: MediaStreamTrack,
      options: unknown,
    ): Promise<this> {
      this.replaced.push({ track, options });
      this.replacementEnabledAtEntry.push(track.enabled);
      await this.replaceWait;
      if (this.replaceFailure)
        throw new Error("SYNTHETIC_PRIVATE_DEVICE_ERROR");
      this.mediaStreamTrack = track;
      track.enabled = !this.isMuted;
      return this;
    }

    stop(): void {
      if (this.stopFailure) throw new Error("SYNTHETIC_PRIVATE_DEVICE_ERROR");
      this.mediaStreamTrack.stop();
    }
  },
}));

vi.mock("livekit-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("livekit-client")>()),
  LocalAudioTrack: FakeLocalAudioTrack,
}));

function stream(...tracks: FakeTrack[]): MediaStream {
  return {
    getTracks: () => tracks.map((track) => track.native()),
  } as unknown as MediaStream;
}

function click(): Event {
  // Unit-only browser-event simulation; Playwright uses real trusted button clicks.
  return new Proxy(new MouseEvent("click"), {
    get(target, property) {
      if (property === "isTrusted") return true;
      return Reflect.get(target, property, target);
    },
  });
}

function deferred<T>() {
  let resolve!: (value: T | PromiseLike<T>) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}

class FakeRoom implements MicrophoneRoomPort {
  state = ConnectionState.Connected;
  readonly handlers = new Map<string, Set<() => void>>();
  publication: LocalAudioTrack | undefined;
  publicationFailure = false;
  unpublicationFailure = false;
  publishWait: ReturnType<typeof deferred<void>> | undefined;
  readonly published: LocalAudioTrack[] = [];
  readonly options: unknown[] = [];
  readonly unpublished: LocalAudioTrack[] = [];

  readonly localParticipant = {
    publishTrack: vi.fn(async (track: LocalAudioTrack, options: unknown) => {
      this.published.push(track);
      this.options.push(options);
      await this.publishWait?.promise;
      if (this.publicationFailure) throw new Error(PRIVATE);
      this.publication = track;
    }),
    unpublishTrack: vi.fn(async (track: LocalAudioTrack, stop: boolean) => {
      this.unpublished.push(track);
      if (this.unpublicationFailure) throw new Error(PRIVATE);
      if (stop) track.stop();
      if (this.publication === track) this.publication = undefined;
    }),
    getTrackPublication: vi.fn((source: Track.Source) =>
      source === Track.Source.Microphone && this.publication
        ? { track: this.publication }
        : undefined,
    ),
  };

  on(event: RoomEvent, listener: () => void): this {
    const handlers = this.handlers.get(event) ?? new Set();
    handlers.add(listener);
    this.handlers.set(event, handlers);
    return this;
  }

  off(event: RoomEvent, listener: () => void): this {
    this.handlers.get(event)?.delete(listener);
    return this;
  }

  emit(event: RoomEvent): void {
    for (const listener of this.handlers.get(event) ?? []) listener();
  }

  local(): InstanceType<typeof FakeLocalAudioTrack> {
    return this.published[0] as unknown as InstanceType<
      typeof FakeLocalAudioTrack
    >;
  }
}

let getUserMedia: ReturnType<
  typeof vi.fn<(constraints: MediaStreamConstraints) => Promise<MediaStream>>
>;

beforeEach(() => {
  getUserMedia = vi.fn();
  vi.stubGlobal("navigator", {
    mediaDevices: { getUserMedia },
    userActivation: { isActive: true },
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("microphone-only publication", () => {
  it("does not capture on creation, reconnect or an untrusted call", async () => {
    expectTypeOf<Room>().toExtend<MicrophoneRoomPort>();
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    room.emit(RoomEvent.Reconnecting);
    room.emit(RoomEvent.Reconnected);
    expect(media.snapshot()).toEqual({
      status: "idle",
      muted: false,
      error: null,
    });
    expect(() => media.startMicrophone(new MouseEvent("click"))).toThrow(
      "user_gesture_required",
    );
    expect(getUserMedia).not.toHaveBeenCalled();
    await media.dispose();
  });

  it("publishes exactly one owned audio track with explicit microphone options", async () => {
    const raw = new FakeTrack();
    getUserMedia.mockResolvedValue(stream(raw));
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    await media.startMicrophone(click());
    expect(getUserMedia).toHaveBeenCalledExactlyOnceWith({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        channelCount: 1,
      },
      video: false,
    });
    expect(room.published).toHaveLength(1);
    expect(room.local().isUserProvided).toBe(true);
    expect(room.local().source).toBe(Track.Source.Microphone);
    expect(room.local().mediaStreamTrack).toBe(raw.native());
    expect(room.options).toEqual([
      {
        source: Track.Source.Microphone,
        preConnectBuffer: false,
        stopMicTrackOnMute: false,
      },
    ]);
    expect(media.snapshot()).toEqual({
      status: "active",
      muted: false,
      error: null,
    });
    expect(Object.isFrozen(media.snapshot())).toBe(true);
    expect(Object.keys(media)).not.toContain("publishTrack");
    expect(Object.keys(media)).not.toContain("setCameraEnabled");
    expect(Object.keys(media.snapshot())).toEqual(["status", "error", "muted"]);
    await media.dispose();
    expect(raw.readyState).toBe("ended");
  });

  it.each(["video", "mixed", "screen", "empty", "stopped"])(
    "rejects a prohibited or invalid %s capture before publication",
    async (type) => {
      const audio = new FakeTrack();
      const video = new FakeTrack("video");
      if (type === "screen")
        audio.getSettings.mockReturnValue({ displaySurface: "monitor" });
      if (type === "stopped") audio.stop();
      const tracks =
        type === "video"
          ? [video]
          : type === "mixed"
            ? [audio, video]
            : type === "empty"
              ? []
              : [audio];
      getUserMedia.mockResolvedValue(stream(...tracks));
      const room = new FakeRoom();
      const media = createMicrophoneController(room);
      await expect(media.startMicrophone(click())).rejects.toMatchObject({
        code: "invalid_microphone",
      });
      expect(room.published).toHaveLength(0);
      expect(tracks.every((track) => track.readyState === "ended")).toBe(true);
      expect(media.snapshot().error).toBe("invalid_microphone");
      await media.dispose();
    },
  );

  it("prevents callers using missing camera/screen/generic publication paths", () => {
    const media = createMicrophoneController(new FakeRoom());
    const unsafe = media as unknown as Record<
      string,
      (track: FakeTrack) => unknown
    >;
    for (const method of [
      "publishTrack",
      "publishCamera",
      "publishScreenShare",
      "setScreenShareEnabled",
    ]) {
      expect(() => unsafe[method](new FakeTrack("video"))).toThrow(TypeError);
    }
    expect(getUserMedia).not.toHaveBeenCalled();
  });
});

describe("microphone ownership and lifecycle", () => {
  it.each(["permission-first", "connection-first"])(
    "captures on the click and publishes after authenticated connection (%s)",
    async (order) => {
      const permission = deferred<MediaStream>();
      const joined = deferred<void>();
      const raw = new FakeTrack();
      getUserMedia.mockReturnValue(permission.promise);
      const room = new FakeRoom();
      room.state = ConnectionState.Disconnected;
      const media = createMicrophoneController(room);
      const starting = media.startMicrophone(click(), joined.promise);
      expect(getUserMedia).toHaveBeenCalledTimes(1);
      vi.stubGlobal("navigator", { userActivation: { isActive: false } });
      if (order === "permission-first") {
        permission.resolve(stream(raw));
        await Promise.resolve();
        expect(room.published).toHaveLength(0);
        room.state = ConnectionState.Connected;
        joined.resolve();
      } else {
        room.state = ConnectionState.Connected;
        joined.resolve();
        await Promise.resolve();
        expect(room.published).toHaveLength(0);
        permission.resolve(stream(raw));
      }
      await starting;
      expect(room.published).toHaveLength(1);
      expect(media.snapshot().status).toBe("active");
      await media.dispose();
    },
  );

  it.each(["permission-first", "permission-late"])(
    "releases owned capture when a pending authenticated join fails (%s)",
    async (order) => {
      const permission = deferred<MediaStream>();
      const joined = deferred<void>();
      const raw = new FakeTrack();
      getUserMedia.mockReturnValue(permission.promise);
      const room = new FakeRoom();
      const media = createMicrophoneController(room);
      const failed = expect(
        media.startMicrophone(click(), joined.promise),
      ).rejects.toMatchObject({
        code: "room_disconnected",
      });
      if (order === "permission-first") permission.resolve(stream(raw));
      joined.reject(new Error(PRIVATE));
      await failed;
      if (order === "permission-late") permission.resolve(stream(raw));
      await Promise.resolve();
      expect(raw.readyState).toBe("ended");
      expect(room.published).toHaveLength(0);
      await media.dispose();
    },
  );

  it("stops a held capture before a cancelled connection settles", async () => {
    const raw = new FakeTrack();
    getUserMedia.mockResolvedValue(stream(raw));
    const joined = deferred<void>();
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    const failed = expect(
      media.startMicrophone(click(), joined.promise),
    ).rejects.toMatchObject({
      code: "cancelled",
    });
    await Promise.resolve();
    await media.dispose();
    await failed;
    expect(raw.readyState).toBe("ended");
    joined.resolve();
    await Promise.resolve();
    expect(room.published).toHaveLength(0);
  });

  it("keeps a late permission local during reconnect and publishes it once", async () => {
    const raw = new FakeTrack();
    const permission = deferred<MediaStream>();
    getUserMedia.mockReturnValue(permission.promise);
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    const start = media.startMicrophone(click(), Promise.resolve());
    room.state = ConnectionState.Reconnecting;
    room.emit(RoomEvent.Reconnecting);
    permission.resolve(stream(raw));
    await vi.waitFor(() =>
      expect(room.handlers.get(RoomEvent.Reconnected)?.size).toBe(2),
    );
    expect(room.published).toHaveLength(0);
    room.state = ConnectionState.Connected;
    room.emit(RoomEvent.Reconnected);
    await start;
    expect(room.published).toHaveLength(1);
    expect(getUserMedia).toHaveBeenCalledTimes(1);
    await media.dispose();
    expect(
      [...room.handlers.values()].every((handlers) => handlers.size === 0),
    ).toBe(true);
  });

  it("reports refused permission before a slow connection completes", async () => {
    const joined = deferred<void>();
    const room = new FakeRoom();
    room.state = ConnectionState.Disconnected;
    const media = createMicrophoneController(room);
    getUserMedia.mockRejectedValue(
      new DOMException(PRIVATE, "NotAllowedError"),
    );
    await expect(
      media.startMicrophone(click(), joined.promise),
    ).rejects.toMatchObject({
      code: "microphone_denied",
    });
    expect(media.snapshot().error).toBe("microphone_denied");
    joined.resolve();
    await media.dispose();
    expect(room.published).toHaveLength(0);
  });

  it("shares duplicate starts and rejects a competing controller before capture", async () => {
    const capture = deferred<MediaStream>();
    const raw = new FakeTrack();
    getUserMedia.mockReturnValue(capture.promise);
    const room = new FakeRoom();
    const first = createMicrophoneController(room);
    const second = createMicrophoneController(room);
    const start = first.startMicrophone(click());
    expect(first.startMicrophone(click())).toBe(start);
    await expect(second.startMicrophone(click())).rejects.toMatchObject({
      code: "microphone_in_use",
    });
    expect(getUserMedia).toHaveBeenCalledTimes(1);
    capture.resolve(stream(raw));
    await start;
    await first.startMicrophone(click());
    expect(room.published).toHaveLength(1);
    await first.dispose();
    getUserMedia.mockResolvedValue(stream(new FakeTrack()));
    await second.startMicrophone(click());
    expect(room.published).toHaveLength(2);
    await second.dispose();
  });

  it("does not take over a preexisting external microphone publication", async () => {
    const room = new FakeRoom();
    room.publication = {} as LocalAudioTrack;
    const media = createMicrophoneController(room);
    await expect(media.startMicrophone(click())).rejects.toMatchObject({
      code: "microphone_in_use",
    });
    expect(getUserMedia).not.toHaveBeenCalled();
    await media.dispose();
    expect(room.unpublished).toHaveLength(0);
  });

  it("does not acquire while disconnected and preserves the SDK's reconnect publication", async () => {
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    room.state = ConnectionState.Disconnected;
    await expect(media.startMicrophone(click())).rejects.toMatchObject({
      code: "room_disconnected",
    });
    expect(getUserMedia).not.toHaveBeenCalled();
    room.state = ConnectionState.Connected;
    getUserMedia.mockResolvedValue(stream(new FakeTrack()));
    await media.startMicrophone(click());
    room.state = ConnectionState.Reconnecting;
    room.emit(RoomEvent.Reconnecting);
    expect(media.snapshot().status).toBe("reconnecting");
    await media.startMicrophone(click());
    room.state = ConnectionState.Connected;
    room.emit(RoomEvent.Reconnected);
    expect(media.snapshot().status).toBe("active");
    expect(room.published).toHaveLength(1);
    expect(getUserMedia).toHaveBeenCalledTimes(1);
    await media.dispose();
  });

  it("fails closed if the SDK loses the microphone during reconnect", async () => {
    const raw = new FakeTrack();
    getUserMedia.mockResolvedValue(stream(raw));
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    await media.startMicrophone(click());
    room.emit(RoomEvent.Reconnecting);
    room.publication = undefined;
    room.emit(RoomEvent.Reconnected);
    await vi.waitFor(() => expect(room.unpublished).toHaveLength(1));
    expect(media.snapshot().error).toBe("publication_failed");
    expect(raw.readyState).toBe("ended");
    expect(room.published).toHaveLength(1);
    await media.dispose();
  });

  it("replaces an owned microphone without a second publication and preserves mute", async () => {
    const old = new FakeTrack();
    const next = new FakeTrack();
    getUserMedia
      .mockResolvedValueOnce(stream(old))
      .mockResolvedValueOnce(stream(next));
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    await media.startMicrophone(click());
    await media.setMuted(true);
    await media.replaceMicrophone(click());
    expect(room.published).toHaveLength(1);
    expect(old.readyState).toBe("ended");
    expect(next.readyState).toBe("live");
    expect(next.enabled).toBe(false);
    expect(room.local().replaced).toEqual([
      { track: next.native(), options: { userProvidedTrack: true } },
    ]);
    await media.setMuted(false);
    expect(next.enabled).toBe(true);
    expect(getUserMedia).toHaveBeenCalledTimes(2);
    await media.dispose();
    expect(next.readyState).toBe("ended");
  });

  it("shares concurrent replacements and releases both captures on replacement failure", async () => {
    const old = new FakeTrack();
    const next = new FakeTrack();
    const capture = deferred<MediaStream>();
    getUserMedia
      .mockResolvedValueOnce(stream(old))
      .mockReturnValueOnce(capture.promise);
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    await media.startMicrophone(click());
    room.local().replaceFailure = true;
    const replacing = media.replaceMicrophone(click());
    expect(media.replaceMicrophone(click())).toBe(replacing);
    const failure = expect(replacing).rejects.toMatchObject({
      code: "replacement_failed",
    });
    capture.resolve(stream(next));
    await failure;
    expect([old, next].every((track) => track.readyState === "ended")).toBe(
      true,
    );
    expect(room.published).toHaveLength(1);
    expect(room.unpublished).toHaveLength(1);
    expect(media.snapshot().error).toBe("replacement_failed");
    await media.dispose();
  });

  it("mute and unmute never prompt, including after a stopped track", async () => {
    const raw = new FakeTrack();
    getUserMedia.mockResolvedValue(stream(raw));
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    await media.setMuted(true);
    await media.startMicrophone(click());
    expect(raw.enabled).toBe(false);
    await media.setMuted(false);
    expect(raw.enabled).toBe(true);
    raw.stop();
    await expect(media.setMuted(false)).rejects.toMatchObject({
      code: "microphone_ended",
    });
    await vi.waitFor(() => expect(room.unpublished).toHaveLength(1));
    expect(getUserMedia).toHaveBeenCalledTimes(1);
    await media.dispose();
  });

  it.each(["ended", "disconnected"])(
    "releases hardware after %s",
    async (reason) => {
      const raw = new FakeTrack();
      getUserMedia.mockResolvedValue(stream(raw));
      const room = new FakeRoom();
      const media = createMicrophoneController(room);
      await media.startMicrophone(click());
      if (reason === "ended") raw.end();
      else {
        room.state = ConnectionState.Disconnected;
        room.emit(RoomEvent.Disconnected);
      }
      await vi.waitFor(() => expect(room.unpublished).toHaveLength(1));
      expect(raw.readyState).toBe("ended");
      expect(media.snapshot().error).toBe(
        reason === "ended" ? "microphone_ended" : "room_disconnected",
      );
      await media.dispose();
      expect(
        [...room.handlers.values()].every((handlers) => handlers.size === 0),
      ).toBe(true);
    },
  );

  it("teardown does not wait for permission and stops late captures without publication", async () => {
    const capture = deferred<MediaStream>();
    getUserMedia.mockReturnValue(capture.promise);
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    const starting = media.startMicrophone(click());
    const rejection = expect(starting).rejects.toMatchObject({
      code: "cancelled",
    });
    await media.dispose();
    expect(media.snapshot().status).toBe("disposed");
    const raw = new FakeTrack();
    capture.resolve(stream(raw));
    await rejection;
    expect(raw.readyState).toBe("ended");
    expect(room.published).toHaveLength(0);
  });

  it("retains ownership until an in-flight publication is compensated on teardown", async () => {
    const raw = new FakeTrack();
    getUserMedia.mockResolvedValue(stream(raw));
    const room = new FakeRoom();
    room.publishWait = deferred<void>();
    const first = createMicrophoneController(room);
    const second = createMicrophoneController(room);
    const starting = first.startMicrophone(click());
    const rejected = expect(starting).rejects.toMatchObject({
      code: "cancelled",
    });
    await vi.waitFor(() => expect(room.published).toHaveLength(1));
    const disposal = first.dispose();
    expect(raw.readyState).toBe("ended");
    await expect(second.startMicrophone(click())).rejects.toMatchObject({
      code: "microphone_in_use",
    });
    room.publishWait.resolve();
    await Promise.all([disposal, rejected]);
    expect(room.publication).toBeUndefined();
    expect(room.unpublished).toHaveLength(1);
    expect(getUserMedia).toHaveBeenCalledTimes(1);
    await second.dispose();
  });

  it("stops a replacement capture that resolves after teardown", async () => {
    const old = new FakeTrack();
    const next = new FakeTrack();
    const capture = deferred<MediaStream>();
    getUserMedia
      .mockResolvedValueOnce(stream(old))
      .mockReturnValueOnce(capture.promise);
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    await media.startMicrophone(click());
    const replacing = media.replaceMicrophone(click());
    const rejected = expect(replacing).rejects.toMatchObject({
      code: "cancelled",
    });
    await media.dispose();
    capture.resolve(stream(next));
    await rejected;
    expect(old.readyState).toBe("ended");
    expect(next.readyState).toBe("ended");
    expect(room.local().replaced).toHaveLength(0);
    expect(room.published).toHaveLength(1);
  });
});

describe("microphone asynchronous release", () => {
  it("keeps the reconnecting state when replacement finishes before SDK reconnect", async () => {
    getUserMedia
      .mockResolvedValueOnce(stream(new FakeTrack()))
      .mockResolvedValueOnce(stream(new FakeTrack()));
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    await media.startMicrophone(click());
    const swapping = deferred<void>();
    room.local().replaceWait = swapping.promise;
    const replacing = media.replaceMicrophone(click());
    await vi.waitFor(() => expect(room.local().replaced).toHaveLength(1));
    room.state = ConnectionState.Reconnecting;
    room.emit(RoomEvent.Reconnecting);
    swapping.resolve();
    await replacing;
    expect(media.snapshot().status).toBe("reconnecting");
    room.state = ConnectionState.Connected;
    room.emit(RoomEvent.Reconnected);
    expect(media.snapshot().status).toBe("active");
    expect(room.published).toHaveLength(1);
    await media.dispose();
  });

  it("a stale mute failure cannot stop a new microphone after stop and restart", async () => {
    const old = new FakeTrack();
    const fresh = new FakeTrack();
    getUserMedia
      .mockResolvedValueOnce(stream(old))
      .mockResolvedValueOnce(stream(fresh));
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    await media.startMicrophone(click());
    const oldLocal = room.local();
    const muting = deferred<void>();
    oldLocal.muteWait = muting.promise;
    const pending = media.setMuted(true);
    const rejected = expect(pending).rejects.toMatchObject({
      code: "cancelled",
    });
    await media.stopMicrophone();
    await media.startMicrophone(click());
    oldLocal.muteFailure = true;
    muting.resolve();
    await rejected;
    expect(fresh.readyState).toBe("live");
    expect(media.snapshot()).toEqual({
      status: "active",
      muted: true,
      error: null,
    });
    await media.dispose();
  });

  it("preserves permission-denied classification during microphone replacement", async () => {
    const old = new FakeTrack();
    getUserMedia
      .mockResolvedValueOnce(stream(old))
      .mockRejectedValueOnce(new DOMException(PRIVATE, "NotAllowedError"));
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    await media.startMicrophone(click());
    await expect(media.replaceMicrophone(click())).rejects.toMatchObject({
      code: "microphone_denied",
    });
    expect(old.readyState).toBe("ended");
    expect(room.published).toHaveLength(1);
    await media.dispose();
  });

  it.each(["stop", "dispose"])(
    "retains ownership through SDK automatic republish when %s occurs mid-reconnect",
    async (action) => {
      const raw = new FakeTrack();
      getUserMedia.mockResolvedValue(stream(raw));
      const room = new FakeRoom();
      const media = createMicrophoneController(room);
      await media.startMicrophone(click());
      const owned = room.publication;
      room.state = ConnectionState.Reconnecting;
      room.emit(RoomEvent.Reconnecting);
      // The SDK removes its publication before awaiting automatic republish.
      room.publication = undefined;
      let complete = false;
      const releasing =
        action === "stop" ? media.stopMicrophone() : media.dispose();
      const completed = releasing.then(() => {
        complete = true;
      });
      expect(raw.readyState).toBe("ended");
      await new Promise((resolve) => setTimeout(resolve, 0));
      expect(complete).toBe(false);
      room.publication = owned;
      room.state = ConnectionState.Connected;
      room.emit(RoomEvent.Reconnected);
      await completed;
      expect(room.publication).toBeUndefined();
      expect(room.published).toHaveLength(1);
      getUserMedia.mockResolvedValue(stream(new FakeTrack()));
      const next = createMicrophoneController(room);
      await next.startMicrophone(click());
      expect(room.published).toHaveLength(2);
      await media.dispose();
      await next.dispose();
      expect(
        [...room.handlers.values()].every((handlers) => handlers.size === 0),
      ).toBe(true);
    },
  );

  it("can restart after a disconnect cancels an unanswered permission request", async () => {
    const oldCapture = deferred<MediaStream>();
    const old = new FakeTrack();
    const fresh = new FakeTrack();
    getUserMedia
      .mockReturnValueOnce(oldCapture.promise)
      .mockResolvedValueOnce(stream(fresh));
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    const starting = media.startMicrophone(click());
    const cancelled = expect(starting).rejects.toMatchObject({
      code: "cancelled",
    });
    room.state = ConnectionState.Disconnected;
    room.emit(RoomEvent.Disconnected);
    room.state = ConnectionState.Connected;
    room.emit(RoomEvent.Reconnected);
    const restarted = media.startMicrophone(click());
    expect(restarted).not.toBe(starting);
    await restarted;
    oldCapture.resolve(stream(old));
    await cancelled;
    expect(old.readyState).toBe("ended");
    expect(room.published).toHaveLength(1);
    expect(room.local().mediaStreamTrack).toBe(fresh.native());
    await media.dispose();
  });

  it("can restart after stopping an unanswered permission request without reviving it", async () => {
    const firstCapture = deferred<MediaStream>();
    const secondCapture = deferred<MediaStream>();
    const old = new FakeTrack();
    const fresh = new FakeTrack();
    getUserMedia
      .mockReturnValueOnce(firstCapture.promise)
      .mockReturnValueOnce(secondCapture.promise);
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    const oldStart = media.startMicrophone(click());
    const rejected = expect(oldStart).rejects.toMatchObject({
      code: "cancelled",
    });
    await media.stopMicrophone();
    const freshStart = media.startMicrophone(click());
    expect(freshStart).not.toBe(oldStart);
    expect(getUserMedia).toHaveBeenCalledTimes(2);
    firstCapture.resolve(stream(old));
    await rejected;
    expect(old.readyState).toBe("ended");
    const other = createMicrophoneController(room);
    await expect(other.startMicrophone(click())).rejects.toMatchObject({
      code: "microphone_in_use",
    });
    secondCapture.resolve(stream(fresh));
    await freshStart;
    expect(room.published).toHaveLength(1);
    expect(room.local().mediaStreamTrack).toBe(fresh.native());
    await media.dispose();
    await other.dispose();
  });

  it("stops both tracks and waits for an in-flight sender replacement before unpublishing", async () => {
    const old = new FakeTrack();
    const next = new FakeTrack();
    getUserMedia
      .mockResolvedValueOnce(stream(old))
      .mockResolvedValueOnce(stream(next));
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    await media.startMicrophone(click());
    const swapping = deferred<void>();
    room.local().replaceWait = swapping.promise;
    const replacing = media.replaceMicrophone(click());
    const rejected = expect(replacing).rejects.toMatchObject({
      code: "cancelled",
    });
    await vi.waitFor(() => expect(room.local().replaced).toHaveLength(1));
    const disposal = media.dispose();
    expect(old.readyState).toBe("ended");
    expect(next.readyState).toBe("ended");
    expect(room.unpublished).toHaveLength(0);
    swapping.resolve();
    await Promise.all([disposal, rejected]);
    expect([old, next].every((track) => track.readyState === "ended")).toBe(
      true,
    );
    expect(room.unpublished).toHaveLength(1);
  });

  it("disables a muted replacement before passing it to the SDK sender", async () => {
    const old = new FakeTrack();
    const next = new FakeTrack();
    getUserMedia
      .mockResolvedValueOnce(stream(old))
      .mockResolvedValueOnce(stream(next));
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    await media.startMicrophone(click());
    await media.setMuted(true);
    await media.replaceMicrophone(click());
    expect(room.local().replacementEnabledAtEntry).toEqual([false]);
    expect(next.enabled).toBe(false);
    await media.dispose();
  });

  it("mutes both the old and incoming tracks while a sender replacement is pending", async () => {
    const old = new FakeTrack();
    const next = new FakeTrack();
    getUserMedia
      .mockResolvedValueOnce(stream(old))
      .mockResolvedValueOnce(stream(next));
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    await media.startMicrophone(click());
    const swapping = deferred<void>();
    room.local().replaceWait = swapping.promise;
    const replacing = media.replaceMicrophone(click());
    await vi.waitFor(() => expect(room.local().replaced).toHaveLength(1));
    await media.setMuted(true);
    expect(old.enabled).toBe(false);
    expect(next.enabled).toBe(false);
    swapping.resolve();
    await replacing;
    expect(next.enabled).toBe(false);
    await media.dispose();
  });
});

describe("safe microphone failures", () => {
  it.each([
    ["NotAllowedError", "microphone_denied"],
    ["NotFoundError", "microphone_unavailable"],
    ["NotReadableError", "microphone_unavailable"],
  ])("maps %s without exposing device errors", async (name, code) => {
    getUserMedia.mockRejectedValue(new DOMException(PRIVATE, name));
    const media = createMicrophoneController(new FakeRoom());
    const error: unknown = await media
      .startMicrophone(click())
      .catch((value: unknown) => value);
    expect(error).toMatchObject({ code });
    expect(String(error)).not.toContain(PRIVATE);
    expect((error as Error).cause).toBeUndefined();
    await media.dispose();
  });

  it("cleans a failed publication and permits a fresh controller after release", async () => {
    const raw = new FakeTrack();
    getUserMedia.mockResolvedValue(stream(raw));
    const room = new FakeRoom();
    room.publicationFailure = true;
    const media = createMicrophoneController(room);
    await expect(media.startMicrophone(click())).rejects.toMatchObject({
      code: "publication_failed",
    });
    expect(raw.readyState).toBe("ended");
    expect(room.unpublished).toHaveLength(1);
    expect(JSON.stringify(media.snapshot())).not.toContain(PRIVATE);
    await media.dispose();
    room.publicationFailure = false;
    getUserMedia.mockResolvedValue(stream(new FakeTrack()));
    const next = createMicrophoneController(room);
    await next.startMicrophone(click());
    await next.dispose();
  });

  it("reports cleanup failure and holds the room reservation until explicit cleanup succeeds", async () => {
    const raw = new FakeTrack();
    getUserMedia.mockResolvedValue(stream(raw));
    const room = new FakeRoom();
    const media = createMicrophoneController(room);
    await media.startMicrophone(click());
    room.unpublicationFailure = true;
    await expect(media.stopMicrophone()).rejects.toMatchObject({
      code: "release_failed",
    });
    expect(raw.readyState).toBe("ended");
    const next = createMicrophoneController(room);
    await expect(next.startMicrophone(click())).rejects.toMatchObject({
      code: "microphone_in_use",
    });
    room.unpublicationFailure = false;
    await media.stopMicrophone();
    await media.dispose();
    await next.dispose();
  });

  it("releases resources even when a subscription callback throws", async () => {
    const raw = new FakeTrack();
    getUserMedia.mockResolvedValue(stream(raw));
    const media = createMicrophoneController(new FakeRoom());
    media.subscribe(() => {
      throw new Error(PRIVATE);
    });
    await media.startMicrophone(click());
    await media.dispose();
    expect(raw.readyState).toBe("ended");
  });
});
