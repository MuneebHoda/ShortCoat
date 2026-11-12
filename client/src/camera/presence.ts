import { createLocalCameraPreview, type LocalCameraPreview } from "../media";
import {
  PresenceTotals,
  PROVISIONAL_THRESHOLDS,
  serializeMetrics,
  type Baseline,
  type CameraTotals,
  type FrameSample,
} from "./metrics";
import type { WorkerReply, WorkerRequest } from "./worker-protocol";

export type CameraPresenceStatus =
  | "off"
  | "starting"
  | "ready"
  | "calibrating"
  | "running"
  | "paused"
  | "finished"
  | "unavailable"
  | "disposed";

export type CameraUnavailableReason =
  "denied" | "camera" | "model" | "low_fps" | "calibration";

export type CameraPresenceSnapshot = Readonly<{
  status: CameraPresenceStatus;
  reason: CameraUnavailableReason | null;
  calibrated: boolean;
  /** Achieved analysis rate over the last window, for the device QA record. */
  fps: number | null;
  /** True after a calibration attempt that did not see the face often enough. */
  calibrationFailed: boolean;
}>;

export interface CameraPresence {
  snapshot(): CameraPresenceSnapshot;
  subscribe(listener: () => void): () => void;
  /** Use this element for the self-view (tests). Defaults to an owned element. */
  attach(video: HTMLVideoElement | null): void;
  /**
   * Show the owned self-view element in a container (or remove it with `null`).
   * The camera stream is only ever attached to this one local, muted element.
   */
  mount(container: HTMLElement | null): void;
  /** Opt-in click: camera permission and model load. Never blocks the interview. */
  enable(event: Event): Promise<void>;
  calibrate(): Promise<boolean>;
  /** Interview started: begin sampling (only after a successful calibration). */
  begin(): void;
  observe(status: Readonly<{ activity: string; phase: string }>): void;
  caption(segmentId: string): void;
  pause(): void;
  resume(event: Event): Promise<void>;
  /** Interview ended: release camera and worker, keep only the numeric totals. */
  finish(): void;
  /** The `mw.getCameraMetrics` reply: totals, or `{}` when unavailable. */
  metrics(interviewId: string): string;
  totals(): CameraTotals | null;
  dispose(): void;
}

type WorkerLike = {
  postMessage(message: WorkerRequest, transfer?: Transferable[]): void;
  terminate(): void;
  onmessage: ((event: MessageEvent<WorkerReply>) => void) | null;
  onerror: ((event: Event) => void) | null;
};

export type CameraPresenceOptions = Readonly<{
  featureEnabled: boolean;
  preview?: (featureEnabled: boolean) => LocalCameraPreview;
  worker?: () => WorkerLike;
  frame?: (video: HTMLVideoElement) => Promise<ImageBitmap>;
  now?: () => number;
  rate?: () => number;
  /** Test seam like `rate`; production uses the provisional minimum (3 fps). */
  minimumFps?: number;
}>;

const CALIBRATION_MS = 3_000;
const MODEL_TIMEOUT_MS = 20_000;
const FPS_WINDOW_MS = 10_000;

function phoneRate(): number {
  try {
    const coarse = window.matchMedia("(pointer: coarse)").matches;
    const small = Math.min(window.screen.width, window.screen.height) < 820;
    return coarse && small ? 4 : 8;
  } catch {
    return 8;
  }
}

const median = (values: number[]) => {
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2
    ? sorted[middle]
    : (sorted[middle - 1] + sorted[middle]) / 2;
};

export function createCameraPresence(
  options: CameraPresenceOptions,
): CameraPresence {
  const now = options.now ?? (() => performance.now());
  const rate = options.rate ?? phoneRate;
  const frame = options.frame ?? ((video) => createImageBitmap(video));
  const makeWorker =
    options.worker ??
    (() =>
      new Worker(new URL("./camera.worker.ts", import.meta.url), {
        type: "module",
      }) as unknown as WorkerLike);
  const listeners = new Set<() => void>();
  let state: CameraPresenceSnapshot = Object.freeze({
    status: "off",
    reason: null,
    calibrated: false,
    fps: null,
    calibrationFailed: false,
  });
  let video: HTMLVideoElement | null = null;
  let preview: LocalCameraPreview | null = null;
  let worker: WorkerLike | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let inFlight = false;
  let generation = 0;
  let baseline: Baseline | null = null;
  let totals: PresenceTotals | null = null;
  let finalTotals: CameraTotals | null = null;
  let collector: ((sample: FrameSample) => void) | null = null;
  let lastSample: number | null = null;
  let runningSince: number | null = null;
  let recent: number[] = [];
  let lastStatus: Readonly<{ activity: string; phase: string }> | null = null;

  function ownVideo(): HTMLVideoElement {
    if (!video) {
      video = document.createElement("video");
      video.muted = true;
      video.playsInline = true;
      video.setAttribute("aria-label", "Your camera self-view");
    }
    return video;
  }

  function update(patch: Partial<CameraPresenceSnapshot>): void {
    if (state.status === "disposed") return;
    state = Object.freeze({ ...state, ...patch });
    for (const listener of [...listeners]) {
      try {
        listener();
      } catch {
        // A view callback must not stop camera cleanup.
      }
    }
  }

  function stopSampling(): void {
    clearTimeout(timer);
    timer = undefined;
    collector = null;
    inFlight = false;
    lastSample = null;
    runningSince = null;
    recent = [];
  }

  /** Stop the track and the worker. Totals are kept unless `clear` is set. */
  function release(clear: boolean): void {
    generation += 1;
    stopSampling();
    const owned = worker;
    worker = null;
    if (owned) {
      owned.onmessage = null;
      owned.onerror = null;
      try {
        owned.postMessage({ type: "close" });
      } catch {
        // Termination below releases it regardless.
      }
      owned.terminate();
    }
    const camera = preview;
    preview = null;
    camera?.dispose();
    if (clear) {
      totals = null;
      finalTotals = null;
      baseline = null;
    }
  }

  function unavailable(reason: CameraUnavailableReason): void {
    release(true);
    update({ status: "unavailable", reason, fps: null, calibrated: false });
  }

  function tick(): void {
    timer = setTimeout(tick, 1000 / rate());
    if (inFlight || !worker || !video || video.readyState < 2) return;
    const owned = generation;
    inFlight = true;
    frame(video).then(
      (bitmap) => {
        if (owned !== generation || !worker) {
          bitmap.close();
          inFlight = false;
          return;
        }
        try {
          worker.postMessage({ type: "frame", bitmap, timestamp: now() }, [
            bitmap,
          ]);
        } catch {
          bitmap.close();
          inFlight = false;
        }
      },
      () => {
        inFlight = false;
      },
    );
  }

  function received(sample: FrameSample): void {
    inFlight = false;
    const at = now();
    const seconds =
      lastSample === null ? 0 : Math.min(1, (at - lastSample) / 1000);
    lastSample = at;
    recent.push(at);
    while (recent.length && at - recent[0] > FPS_WINDOW_MS) recent.shift();
    if (collector) {
      collector(sample);
      return;
    }
    if (state.status !== "running" || !totals) return;
    totals.add(sample, seconds);
    if (runningSince !== null && at - runningSince >= FPS_WINDOW_MS) {
      const fps = recent.length / (FPS_WINDOW_MS / 1000);
      if (fps < (options.minimumFps ?? PROVISIONAL_THRESHOLDS.minimumFps)) {
        unavailable("low_fps");
        return;
      }
      if (state.fps !== Math.round(fps * 10) / 10)
        update({ fps: Math.round(fps * 10) / 10 });
    }
  }

  async function start(event: Event): Promise<boolean> {
    if (!options.featureEnabled) {
      update({ status: "unavailable", reason: "camera" });
      return false;
    }
    const element = ownVideo();
    const owned = ++generation;
    const camera = (
      options.preview ??
      ((enabled: boolean) =>
        createLocalCameraPreview({ featureEnabled: enabled }))
    )(true);
    preview = camera;
    try {
      await camera.enable(element, event);
    } catch {
      // The preview reports denial and other failures through its snapshot.
    }
    if (owned !== generation) return false;
    const camera_ = camera.snapshot();
    if (camera_.status !== "active") {
      unavailable(camera_.error === "camera_denied" ? "denied" : "camera");
      return false;
    }
    let created: WorkerLike;
    try {
      created = makeWorker();
    } catch {
      unavailable("model");
      return false;
    }
    worker = created;
    const ready = await new Promise<boolean>((resolve) => {
      const timeout = setTimeout(() => resolve(false), MODEL_TIMEOUT_MS);
      created.onmessage = (message) => {
        clearTimeout(timeout);
        resolve(message.data.type === "ready");
      };
      created.onerror = () => {
        clearTimeout(timeout);
        resolve(false);
      };
      created.postMessage({ type: "init" });
    });
    if (owned !== generation) return false;
    if (!ready) {
      unavailable("model");
      return false;
    }
    created.onmessage = (message) => {
      if (owned !== generation) return;
      const reply = message.data;
      if (reply.type === "sample") received(reply.sample);
      else if (reply.type === "failed") unavailable("model");
    };
    created.onerror = () => {
      if (owned === generation) unavailable("model");
    };
    return true;
  }

  const presence: CameraPresence = {
    snapshot: () => state,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    attach(element) {
      video = element;
    },
    mount(container) {
      if (state.status === "disposed") return;
      const element = ownVideo();
      if (!container) {
        element.remove();
        return;
      }
      container.replaceChildren(element);
      // Moving a media element between containers pauses it; resume local playback.
      if (element.srcObject) void element.play().catch(() => undefined);
    },
    async enable(event) {
      if (!["off", "unavailable"].includes(state.status)) return;
      update({ status: "starting", reason: null, calibrationFailed: false });
      if (await start(event)) update({ status: "ready" });
    },
    async calibrate() {
      if (state.status !== "ready" || !worker) return false;
      update({ status: "calibrating", calibrationFailed: false });
      const owned = generation;
      const found: FrameSample[] = [];
      let seen = 0;
      collector = (sample) => {
        seen += 1;
        if (sample.found) found.push(sample);
      };
      timer = setTimeout(tick, 0);
      await new Promise((resolve) => setTimeout(resolve, CALIBRATION_MS));
      if (owned !== generation) return false;
      stopSampling();
      if (seen < 5 || found.length < seen / 2) {
        update({ status: "ready", calibrationFailed: true });
        return false;
      }
      baseline = Object.freeze({
        yaw: median(found.map((sample) => sample.yaw)),
        pitch: median(found.map((sample) => sample.pitch)),
        gazeH: median(found.map((sample) => sample.gazeH)),
        gazeV: median(found.map((sample) => sample.gazeV)),
      });
      update({ status: "ready", calibrated: true });
      return true;
    },
    begin() {
      if (state.status !== "ready") return;
      if (!baseline || !worker) {
        unavailable("calibration");
        return;
      }
      totals ??= new PresenceTotals(baseline);
      if (lastStatus) totals.observe(lastStatus.activity, lastStatus.phase);
      runningSince = now();
      update({ status: "running" });
      timer = setTimeout(tick, 0);
    },
    observe(status) {
      lastStatus = { activity: status.activity, phase: status.phase };
      totals?.observe(status.activity, status.phase);
    },
    caption(segmentId) {
      totals?.caption(segmentId);
    },
    pause() {
      if (state.status !== "running") return;
      // A pause releases the camera, the worker and any frame in flight. Only the
      // numeric totals and the calibration baseline remain.
      release(false);
      update({ status: "paused", fps: null });
    },
    async resume(event) {
      if (state.status !== "paused") return;
      update({ status: "starting" });
      if (!(await start(event))) return;
      runningSince = now();
      update({ status: "running" });
      timer = setTimeout(tick, 0);
    },
    finish() {
      if (["off", "unavailable", "finished", "disposed"].includes(state.status))
        return;
      const hadTotals = totals;
      release(false);
      finalTotals =
        hadTotals && hadTotals.totals().overall.samples > 0
          ? hadTotals.totals()
          : null;
      totals = null;
      baseline = null;
      update({ status: "finished", fps: null });
    },
    metrics(interviewId) {
      const value =
        state.status === "finished"
          ? finalTotals
          : ["running", "paused"].includes(state.status) && totals
            ? totals.totals()
            : null;
      return serializeMetrics(interviewId, value);
    },
    totals: () => (state.status === "finished" ? finalTotals : null),
    dispose() {
      release(true);
      video?.remove();
      video = null;
      lastStatus = null;
      update({ status: "disposed", fps: null });
      listeners.clear();
    },
  };
  return presence;
}
