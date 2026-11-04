import { getMediaDevices, stopStream } from "./capture";
import { MediaError, type MediaErrorCode } from "./errors";
import { requireUserGesture } from "./gesture";

export type CameraSnapshot = Readonly<{
  status: "off" | "requesting" | "active" | "error" | "disposed";
  error: MediaErrorCode | null;
}>;

export interface LocalCameraPreview {
  snapshot(): CameraSnapshot;
  subscribe(listener: (snapshot: CameraSnapshot) => void): () => void;
  enable(video: HTMLVideoElement, event: Event): Promise<void>;
  disable(): void;
  dispose(): void;
}

function cameraTrack(stream: MediaStream): MediaStreamTrack | null {
  try {
    const tracks = stream.getTracks();
    if (
      tracks.length !== 1 ||
      tracks[0].kind !== "video" ||
      tracks[0].readyState !== "live"
    ) {
      return null;
    }
    const settings = tracks[0].getSettings();
    return "displaySurface" in settings && settings.displaySurface
      ? null
      : tracks[0];
  } catch {
    return null;
  }
}

function captureError(error: unknown): MediaErrorCode {
  if (error instanceof MediaError) return error.code;
  if (
    error instanceof DOMException &&
    (error.name === "NotAllowedError" || error.name === "SecurityError")
  ) {
    return "camera_denied";
  }
  return "camera_unavailable";
}

class CameraPreview implements LocalCameraPreview {
  #state: CameraSnapshot = Object.freeze({ status: "off", error: null });
  #listeners = new Set<(snapshot: CameraSnapshot) => void>();
  #streams = new Set<MediaStream>();
  #active: MediaStream | null = null;
  #video: HTMLVideoElement | null = null;
  #previewStream: MediaStream | null = null;
  #target: HTMLVideoElement | null = null;
  #endedTrack: MediaStreamTrack | null = null;
  #endedListener: (() => void) | null = null;
  #generation = 0;
  #pending: Promise<void> | null = null;
  #disposed = false;
  readonly #featureEnabled: boolean;

  constructor(featureEnabled: boolean) {
    this.#featureEnabled = featureEnabled;
  }

  snapshot = (): CameraSnapshot => this.#state;

  subscribe = (listener: (snapshot: CameraSnapshot) => void): (() => void) => {
    if (this.#disposed) return () => {};
    this.#listeners.add(listener);
    return () => this.#listeners.delete(listener);
  };

  #update(
    status: CameraSnapshot["status"],
    error: MediaErrorCode | null = null,
  ) {
    this.#state = Object.freeze({ status, error });
    for (const listener of [...this.#listeners]) {
      try {
        listener(this.#state);
      } catch {
        // Consumer callbacks must not prevent local media cleanup.
      }
    }
  }

  #clearPreview(): boolean {
    let cleared = true;
    const video = this.#video;
    if (video === null) return true;
    let owned: boolean;
    try {
      owned = video.srcObject === this.#previewStream;
    } catch {
      return false;
    }
    if (owned) {
      try {
        video.pause();
      } catch {
        cleared = false;
      }
      try {
        video.srcObject = null;
      } catch {
        cleared = false;
      }
    }
    try {
      if (video.srcObject !== this.#previewStream) {
        this.#video = null;
        this.#previewStream = null;
      }
    } catch {
      cleared = false;
    }
    return cleared;
  }

  #removeEndedListener() {
    if (this.#endedTrack !== null && this.#endedListener !== null) {
      this.#endedTrack.removeEventListener("ended", this.#endedListener);
    }
    this.#endedTrack = null;
    this.#endedListener = null;
  }

  #release(stream: MediaStream): boolean {
    if (!stopStream(stream)) return false;
    this.#streams.delete(stream);
    return true;
  }

  #releaseAll(): boolean {
    this.#removeEndedListener();
    let released = this.#clearPreview();
    this.#active = null;
    for (const stream of this.#streams) {
      if (!this.#release(stream)) released = false;
    }
    return released;
  }

  #invalidate() {
    this.#generation += 1;
    this.#pending = null;
    this.#target = null;
  }

  #reportReleaseFailure() {
    this.#update(this.#disposed ? "disposed" : "error", "release_failed");
  }

  #isCurrent(generation: number): boolean {
    return !this.#disposed && generation === this.#generation;
  }

  async #show(
    stream: MediaStream,
    video: HTMLVideoElement,
    generation: number,
  ): Promise<void> {
    try {
      if (this.#video !== video && !this.#clearPreview()) {
        throw new MediaError("preview_failed");
      }
      if (video.srcObject !== null && video.srcObject !== stream) {
        throw new MediaError("preview_failed");
      }
      video.muted = true;
      video.playsInline = true;
      this.#video = video;
      this.#previewStream = stream;
      video.srcObject = stream;
      await video.play();
    } catch {
      if (!this.#isCurrent(generation)) throw new MediaError("cancelled");
      this.#invalidate();
      const released = this.#releaseAll();
      const code = released ? "preview_failed" : "release_failed";
      this.#update("error", code);
      throw new MediaError(code);
    }
    if (!this.#isCurrent(generation)) throw new MediaError("cancelled");
    this.#update("active");
  }

  async #capture(generation: number): Promise<void> {
    if (!this.#isCurrent(generation)) throw new MediaError("cancelled");
    let stream: MediaStream;
    try {
      stream = await getMediaDevices().getUserMedia({
        audio: false,
        video: true,
      });
    } catch (error) {
      if (!this.#isCurrent(generation)) throw new MediaError("cancelled");
      const code = captureError(error);
      this.#update("error", code);
      throw new MediaError(code);
    }
    this.#streams.add(stream);
    if (!this.#isCurrent(generation)) {
      if (!this.#release(stream)) {
        this.#invalidate();
        this.#removeEndedListener();
        this.#clearPreview();
        this.#active = null;
        for (const other of this.#streams) {
          if (other !== stream) this.#release(other);
        }
        this.#reportReleaseFailure();
      }
      throw new MediaError("cancelled");
    }
    const track = cameraTrack(stream);
    if (track === null) {
      const released = this.#release(stream);
      const code = released ? "invalid_camera" : "release_failed";
      this.#update("error", code);
      throw new MediaError(code);
    }
    this.#active = stream;
    this.#endedTrack = track;
    this.#endedListener = () => {
      if (this.#active !== stream) return;
      this.#invalidate();
      const released = this.#releaseAll();
      this.#update("error", released ? "camera_ended" : "release_failed");
    };
    this.#endedTrack.addEventListener("ended", this.#endedListener);
    const target = this.#target;
    if (target === null) throw new MediaError("cancelled");
    await this.#show(stream, target, generation);
  }

  enable = async (video: HTMLVideoElement, event: Event): Promise<void> => {
    if (this.#disposed) throw new MediaError("disposed");
    if (!this.#featureEnabled) {
      this.#update("error", "camera_disabled");
      throw new MediaError("camera_disabled");
    }
    requireUserGesture(event);
    if (!(video instanceof HTMLVideoElement)) {
      this.#update("error", "preview_failed");
      throw new MediaError("preview_failed");
    }
    if ((this.#streams.size || this.#video !== null) && this.#active === null) {
      this.#update("error", "release_failed");
      throw new MediaError("release_failed");
    }
    this.#target = video;
    if (this.#active !== null) {
      return this.#show(this.#active, video, ++this.#generation);
    }
    if (this.#pending !== null) return this.#pending;
    const generation = ++this.#generation;
    this.#update("requesting");
    const pending = this.#capture(generation);
    this.#pending = pending;
    const settled = () => {
      if (this.#pending === pending) this.#pending = null;
    };
    void pending.then(settled, settled);
    return pending;
  };

  disable = (): void => {
    if (this.#disposed) return;
    this.#invalidate();
    const released = this.#releaseAll();
    this.#update(
      released ? "off" : "error",
      released ? null : "release_failed",
    );
  };

  dispose = (): void => {
    this.#disposed = true;
    this.#invalidate();
    const released = this.#releaseAll();
    this.#update("disposed", released ? null : "release_failed");
    this.#listeners.clear();
  };
}

export function createLocalCameraPreview({
  featureEnabled = false,
}: { featureEnabled?: boolean } = {}): LocalCameraPreview {
  return new CameraPreview(featureEnabled === true);
}
