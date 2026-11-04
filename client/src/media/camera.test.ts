import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createLocalCameraPreview } from "./camera";

const PRIVATE = "SYNTHETIC_CAMERA_CONTENT_NEVER_LOG";

class FakeTrack extends EventTarget {
  readyState: MediaStreamTrackState = "live";
  readonly stop = vi.fn(() => {
    this.readyState = "ended";
  });
  readonly getSettings = vi.fn<() => MediaTrackSettings>(() => ({}));

  constructor(readonly kind: "audio" | "video" = "video") {
    super();
  }

  end() {
    this.readyState = "ended";
    this.dispatchEvent(new Event("ended"));
  }
}

function stream(...tracks: FakeTrack[]): MediaStream {
  return {
    getTracks: () => tracks,
    getAudioTracks: () => tracks.filter((track) => track.kind === "audio"),
    getVideoTracks: () => tracks.filter((track) => track.kind === "video"),
  } as unknown as MediaStream;
}

function gesture(): Event {
  return new Proxy(new MouseEvent("click"), {
    get(target, property) {
      if (property === "isTrusted") return true;
      return Reflect.get(target, property, target);
    },
  });
}

function video(): HTMLVideoElement {
  const element = document.createElement("video");
  element.srcObject = null;
  return element;
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}

const getUserMedia = vi.fn<MediaDevices["getUserMedia"]>();

beforeEach(() => {
  getUserMedia.mockReset();
  vi.stubGlobal("isSecureContext", true);
  vi.stubGlobal("navigator", {
    mediaDevices: { getUserMedia },
    userActivation: { isActive: true },
  });
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("local camera permission boundary", () => {
  it("defaults off and needs the global feature as well as opt-in", async () => {
    const preview = createLocalCameraPreview();
    expect(preview.snapshot()).toEqual({ status: "off", error: null });
    expect(Object.isFrozen(preview.snapshot())).toBe(true);
    expect(getUserMedia).not.toHaveBeenCalled();
    await expect(preview.enable(video(), gesture())).rejects.toMatchObject({
      code: "camera_disabled",
    });
    expect(getUserMedia).not.toHaveBeenCalled();
  });

  it("does not request permission from an untrusted programmatic event", async () => {
    const preview = createLocalCameraPreview({ featureEnabled: true });
    await expect(
      preview.enable(video(), new MouseEvent("click")),
    ).rejects.toMatchObject({ code: "user_gesture_required" });
    expect(getUserMedia).not.toHaveBeenCalled();
  });

  it("uses camera-only constraints after opt-in and exposes no stream", async () => {
    const track = new FakeTrack();
    const local = stream(track);
    getUserMedia.mockResolvedValue(local);
    const element = video();
    const preview = createLocalCameraPreview({ featureEnabled: true });
    await preview.enable(element, gesture());
    expect(getUserMedia).toHaveBeenCalledExactlyOnceWith({
      audio: false,
      video: true,
    });
    expect(element.srcObject).toBe(local);
    expect(element.muted).toBe(true);
    expect(element.playsInline).toBe(true);
    expect(preview.snapshot()).toEqual({ status: "active", error: null });
    expect(Object.keys(preview).sort()).toEqual([
      "disable",
      "dispose",
      "enable",
      "snapshot",
      "subscribe",
    ]);
    preview.disable();
    expect(track.stop).toHaveBeenCalledOnce();
    expect(element.srcObject).toBeNull();
    expect(preview.snapshot()).toEqual({ status: "off", error: null });
  });

  it.each(["NotAllowedError", "SecurityError"])(
    "maps %s to a safe denial without a raw cause",
    async (name) => {
      getUserMedia.mockRejectedValue(new DOMException(PRIVATE, name));
      const preview = createLocalCameraPreview({ featureEnabled: true });
      const error: unknown = await preview
        .enable(video(), gesture())
        .catch((e: unknown) => e);
      expect(error).toMatchObject({ code: "camera_denied" });
      expect((error as Error).cause).toBeUndefined();
      expect(String(error)).not.toContain(PRIVATE);
      expect(preview.snapshot()).toEqual({
        status: "error",
        error: "camera_denied",
      });
    },
  );

  it.each(["NotFoundError", "NotReadableError", "AbortError"])(
    "maps unavailable camera %s without device details",
    async (name) => {
      getUserMedia.mockRejectedValue(new DOMException(PRIVATE, name));
      const preview = createLocalCameraPreview({ featureEnabled: true });
      await expect(preview.enable(video(), gesture())).rejects.toMatchObject({
        code: "camera_unavailable",
      });
      expect(JSON.stringify(preview.snapshot())).not.toContain(PRIVATE);
    },
  );

  it("reports unsupported media without capturing", async () => {
    vi.stubGlobal("navigator", {});
    const preview = createLocalCameraPreview({ featureEnabled: true });
    await expect(preview.enable(video(), gesture())).rejects.toMatchObject({
      code: "media_unavailable",
    });
    expect(getUserMedia).not.toHaveBeenCalled();
  });
});

describe("camera acquisition and lifecycle races", () => {
  it("shares a pending capture and uses the latest preview target", async () => {
    const result = deferred<MediaStream>();
    const track = new FakeTrack();
    const local = stream(track);
    getUserMedia.mockReturnValue(result.promise);
    const preview = createLocalCameraPreview({ featureEnabled: true });
    const firstVideo = video();
    const secondVideo = video();
    const first = preview.enable(firstVideo, gesture());
    const second = preview.enable(secondVideo, gesture());
    expect(getUserMedia).toHaveBeenCalledOnce();
    result.resolve(local);
    await Promise.all([first, second]);
    expect(firstVideo.srcObject).toBeNull();
    expect(secondVideo.srcObject).toBe(local);
    preview.dispose();
  });

  it.each(["disable", "dispose"] as const)(
    "%s returns immediately while permission is pending and stops late tracks",
    async (method) => {
      const result = deferred<MediaStream>();
      const track = new FakeTrack();
      const element = video();
      getUserMedia.mockReturnValue(result.promise);
      const preview = createLocalCameraPreview({ featureEnabled: true });
      const pending = preview.enable(element, gesture());
      expect(preview.snapshot().status).toBe("requesting");
      expect(preview[method]()).toBeUndefined();
      expect(preview.snapshot().status).toBe(
        method === "dispose" ? "disposed" : "off",
      );
      result.resolve(stream(track));
      await expect(pending).rejects.toMatchObject({ code: "cancelled" });
      expect(track.stop).toHaveBeenCalledOnce();
      expect(element.srcObject).toBeNull();
      expect(element.play).not.toHaveBeenCalled();
    },
  );

  it("does not reacquire after an observer cancels the requesting transition", async () => {
    const preview = createLocalCameraPreview({ featureEnabled: true });
    preview.subscribe((state) => {
      if (state.status === "requesting") preview.disable();
    });
    await expect(preview.enable(video(), gesture())).rejects.toMatchObject({
      code: "cancelled",
    });
    expect(getUserMedia).not.toHaveBeenCalled();
  });

  it("off/on can acquire afresh while an older request resolves later", async () => {
    const old = deferred<MediaStream>();
    const fresh = new FakeTrack();
    const oldTrack = new FakeTrack();
    const local = stream(fresh);
    getUserMedia.mockReturnValueOnce(old.promise).mockResolvedValueOnce(local);
    const preview = createLocalCameraPreview({ featureEnabled: true });
    const element = video();
    const abandoned = preview.enable(element, gesture());
    preview.disable();
    await preview.enable(element, gesture());
    old.resolve(stream(oldTrack));
    await expect(abandoned).rejects.toMatchObject({ code: "cancelled" });
    expect(oldTrack.stop).toHaveBeenCalledOnce();
    expect(fresh.stop).not.toHaveBeenCalled();
    expect(element.srcObject).toBe(local);
    expect(preview.snapshot().status).toBe("active");
    preview.dispose();
  });

  it("ignores an obsolete denial after a fresh successful opt-in", async () => {
    const old = deferred<MediaStream>();
    getUserMedia
      .mockReturnValueOnce(old.promise)
      .mockResolvedValueOnce(stream(new FakeTrack()));
    const preview = createLocalCameraPreview({ featureEnabled: true });
    const abandoned = preview.enable(video(), gesture());
    preview.disable();
    await preview.enable(video(), gesture());
    old.reject(new DOMException(PRIVATE, "NotAllowedError"));
    await expect(abandoned).rejects.toMatchObject({ code: "cancelled" });
    expect(preview.snapshot()).toEqual({ status: "active", error: null });
    preview.dispose();
  });

  it("moves an active preview without acquiring another camera", async () => {
    const track = new FakeTrack();
    const local = stream(track);
    getUserMedia.mockResolvedValue(local);
    const preview = createLocalCameraPreview({ featureEnabled: true });
    const first = video();
    const second = video();
    await preview.enable(first, gesture());
    await preview.enable(second, gesture());
    expect(first.srcObject).toBeNull();
    expect(second.srcObject).toBe(local);
    expect(getUserMedia).toHaveBeenCalledOnce();
    expect(track.stop).not.toHaveBeenCalled();
    preview.dispose();
  });

  it("cleans the preview and tracks on hardware end", async () => {
    const track = new FakeTrack();
    getUserMedia.mockResolvedValue(stream(track));
    const element = video();
    const preview = createLocalCameraPreview({ featureEnabled: true });
    await preview.enable(element, gesture());
    track.end();
    expect(element.srcObject).toBeNull();
    expect(track.stop).toHaveBeenCalledOnce();
    expect(preview.snapshot()).toEqual({
      status: "error",
      error: "camera_ended",
    });
    expect(getUserMedia).toHaveBeenCalledOnce();
  });

  it("releases capture if preview playback fails", async () => {
    const track = new FakeTrack();
    getUserMedia.mockResolvedValue(stream(track));
    vi.mocked(HTMLMediaElement.prototype.play).mockRejectedValue(
      new Error(PRIVATE),
    );
    const preview = createLocalCameraPreview({ featureEnabled: true });
    const element = video();
    const error: unknown = await preview
      .enable(element, gesture())
      .catch((failure: unknown) => failure);
    expect(error).toMatchObject({ code: "preview_failed" });
    expect((error as Error).cause).toBeUndefined();
    expect(track.stop).toHaveBeenCalledOnce();
    expect(element.srcObject).toBeNull();
    expect(JSON.stringify(preview.snapshot())).not.toContain(PRIVATE);
  });

  it("does not let a late play completion reactivate a disabled preview", async () => {
    const playing = deferred<void>();
    const track = new FakeTrack();
    getUserMedia.mockResolvedValue(stream(track));
    vi.mocked(HTMLMediaElement.prototype.play).mockReturnValue(playing.promise);
    const preview = createLocalCameraPreview({ featureEnabled: true });
    const element = video();
    const pending = preview.enable(element, gesture());
    await Promise.resolve();
    expect(element.srcObject).not.toBeNull();
    preview.disable();
    playing.resolve();
    await expect(pending).rejects.toMatchObject({ code: "cancelled" });
    expect(element.srcObject).toBeNull();
    expect(preview.snapshot().status).toBe("off");
  });

  it("isolates observers, supports unsubscribe and releases on dispose", async () => {
    const track = new FakeTrack();
    getUserMedia.mockResolvedValue(stream(track));
    const preview = createLocalCameraPreview({ featureEnabled: true });
    const observer = vi.fn();
    const unsubscribe = preview.subscribe(observer);
    preview.subscribe(() => {
      throw new Error(PRIVATE);
    });
    await preview.enable(video(), gesture());
    expect(observer).toHaveBeenCalledTimes(2);
    unsubscribe();
    preview.dispose();
    expect(observer).toHaveBeenCalledTimes(2);
    expect(track.stop).toHaveBeenCalledOnce();
    expect(preview.snapshot()).toEqual({ status: "disposed", error: null });
    await expect(preview.enable(video(), gesture())).rejects.toMatchObject({
      code: "disposed",
    });
    preview.disable();
    preview.dispose();
    expect(track.stop).toHaveBeenCalledOnce();
  });
});

describe("negative camera privacy paths", () => {
  it.each(["empty", "audio", "mixed", "multiple", "ended", "screen"])(
    "rejects a %s capture and releases every returned track",
    async (kind) => {
      const camera = new FakeTrack();
      const microphone = new FakeTrack("audio");
      const secondCamera = new FakeTrack();
      if (kind === "ended") camera.readyState = "ended";
      if (kind === "screen")
        camera.getSettings.mockReturnValue({ displaySurface: "monitor" });
      const tracks =
        kind === "empty"
          ? []
          : kind === "audio"
            ? [microphone]
            : kind === "mixed"
              ? [camera, microphone]
              : kind === "multiple"
                ? [camera, secondCamera]
                : [camera];
      getUserMedia.mockResolvedValue(stream(...tracks));
      const preview = createLocalCameraPreview({ featureEnabled: true });
      const element = video();
      await expect(preview.enable(element, gesture())).rejects.toMatchObject({
        code: "invalid_camera",
      });
      for (const track of tracks) expect(track.stop).toHaveBeenCalledOnce();
      expect(element.srcObject).toBeNull();
      expect(element.play).not.toHaveBeenCalled();
    },
  );

  it("has no publication, frame, recording, network or persistent-storage path", async () => {
    const fetch = vi.fn(() => {
      throw new Error("Unexpected network access");
    });
    vi.stubGlobal("fetch", fetch);
    const storage = vi.spyOn(Storage.prototype, "setItem");
    const recorder = vi.fn(() => {
      throw new Error("Unexpected recording");
    });
    vi.stubGlobal("MediaRecorder", recorder);
    const canvas = vi.spyOn(HTMLCanvasElement.prototype, "getContext");
    const track = new FakeTrack();
    getUserMedia.mockResolvedValue(stream(track));
    const preview = createLocalCameraPreview({ featureEnabled: true });
    await preview.enable(video(), gesture());
    expect("publishTrack" in preview).toBe(false);
    expect("captureFrame" in preview).toBe(false);
    preview.dispose();
    expect(fetch).not.toHaveBeenCalled();
    expect(storage).not.toHaveBeenCalled();
    expect(recorder).not.toHaveBeenCalled();
    expect(canvas).not.toHaveBeenCalled();
  });

  it("reports failed release and retries cleanup only on explicit teardown", async () => {
    const track = new FakeTrack();
    track.stop.mockImplementationOnce(() => {
      throw new Error(PRIVATE);
    });
    getUserMedia.mockResolvedValue(stream(track));
    const preview = createLocalCameraPreview({ featureEnabled: true });
    const element = video();
    await preview.enable(element, gesture());
    expect(() => preview.disable()).not.toThrow();
    expect(element.srcObject).toBeNull();
    expect(preview.snapshot()).toEqual({
      status: "error",
      error: "release_failed",
    });
    await expect(preview.enable(element, gesture())).rejects.toMatchObject({
      code: "release_failed",
    });
    preview.dispose();
    expect(track.stop).toHaveBeenCalledTimes(2);
    expect(preview.snapshot()).toEqual({ status: "disposed", error: null });
  });
});
