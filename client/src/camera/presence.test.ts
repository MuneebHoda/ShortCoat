import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { LocalCameraPreview } from "../media";
import { validCameraMetrics, type FrameSample } from "./metrics";
import { createCameraPresence } from "./presence";
import type { WorkerReply, WorkerRequest } from "./worker-protocol";

const interviewId = "6f1c2a4e-8b3d-4c5e-9f60-7a8b9c0d1e2f";
const face: FrameSample = Object.freeze({
  found: true,
  yaw: 3,
  pitch: -2,
  gazeH: 0,
  gazeV: 0,
  smile: 0.2,
  centerX: 0.5,
  centerY: 0.5,
  height: 0.4,
  brightness: 0.5,
});

class FakeWorker {
  onmessage: ((event: MessageEvent<WorkerReply>) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;
  requests: WorkerRequest["type"][] = [];
  terminated = false;
  constructor(
    public mode: "ready" | "fail" | "silent",
    public sample: () => FrameSample,
  ) {}
  postMessage(message: WorkerRequest) {
    this.requests.push(message.type);
    if (message.type === "init" && this.mode !== "silent")
      queueMicrotask(() =>
        this.onmessage?.({
          data:
            this.mode === "ready"
              ? { type: "ready" }
              : { type: "failed", code: "model_load" },
        } as MessageEvent<WorkerReply>),
      );
    if (message.type === "frame") {
      message.bitmap.close();
      queueMicrotask(() =>
        this.onmessage?.({
          data: { type: "sample", sample: this.sample() },
        } as MessageEvent<WorkerReply>),
      );
    }
  }
  terminate() {
    this.terminated = true;
  }
}

function setup(
  options: {
    featureEnabled?: boolean;
    denied?: boolean;
    mode?: "ready" | "fail" | "silent";
    rate?: number;
    sample?: () => FrameSample;
  } = {},
) {
  const workers: FakeWorker[] = [];
  const previews: { dispose: ReturnType<typeof vi.fn> }[] = [];
  const bitmaps: { close: ReturnType<typeof vi.fn> }[] = [];
  const presence = createCameraPresence({
    featureEnabled: options.featureEnabled ?? true,
    preview: () => {
      let status: "off" | "active" | "error" = "off";
      const preview = {
        enable: vi.fn(async () => {
          status = options.denied ? "error" : "active";
          // The real preview rejects with a MediaError when permission is denied.
          if (options.denied) throw new Error("camera_denied");
        }),
        snapshot: () => ({
          status,
          error: options.denied ? ("camera_denied" as const) : null,
        }),
        disable: vi.fn(),
        dispose: vi.fn(),
        subscribe: () => () => undefined,
      };
      previews.push(preview);
      return preview as unknown as LocalCameraPreview;
    },
    worker: () => {
      const worker = new FakeWorker(
        options.mode ?? "ready",
        options.sample ?? (() => face),
      );
      workers.push(worker);
      return worker;
    },
    frame: async () => {
      const bitmap = { close: vi.fn() };
      bitmaps.push(bitmap);
      return bitmap as unknown as ImageBitmap;
    },
    now: () => Date.now(),
    rate: () => options.rate ?? 8,
  });
  const video = document.createElement("video");
  Object.defineProperty(video, "readyState", { value: 4 });
  presence.attach(video);
  return { presence, workers, previews, bitmaps };
}

const click = () => new MouseEvent("click");

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

async function ready(context: ReturnType<typeof setup>) {
  await context.presence.enable(click());
  const calibrating = context.presence.calibrate();
  await vi.advanceTimersByTimeAsync(3_100);
  return calibrating;
}

describe("camera presence lifecycle", () => {
  it("stays unavailable when the global setting is off", async () => {
    const context = setup({ featureEnabled: false });
    await context.presence.enable(click());
    expect(context.presence.snapshot()).toMatchObject({
      status: "unavailable",
      reason: "camera",
    });
    expect(context.previews).toHaveLength(0);
    expect(context.workers).toHaveLength(0);
    expect(context.presence.metrics(interviewId)).toBe("{}");
  });

  it("shows the unavailable state when permission is denied, without a worker", async () => {
    const context = setup({ denied: true });
    await context.presence.enable(click());
    expect(context.presence.snapshot()).toMatchObject({
      status: "unavailable",
      reason: "denied",
    });
    expect(context.workers).toHaveLength(0);
    expect(context.previews[0].dispose).toHaveBeenCalled();
  });

  it.each(["fail", "silent"] as const)(
    "releases the camera and worker when the model %s to load",
    async (mode) => {
      const context = setup({ mode });
      const enabling = context.presence.enable(click());
      await vi.advanceTimersByTimeAsync(20_100);
      await enabling;
      expect(context.presence.snapshot()).toMatchObject({
        status: "unavailable",
        reason: "model",
      });
      expect(context.workers[0].terminated).toBe(true);
      expect(context.previews[0].dispose).toHaveBeenCalled();
    },
  );

  it("needs a calibration that sees the face before sampling the interview", async () => {
    const context = setup({ sample: () => ({ ...face, found: false }) });
    expect(await ready(context)).toBe(false);
    expect(context.presence.snapshot()).toMatchObject({
      status: "ready",
      calibrated: false,
      calibrationFailed: true,
    });
    context.presence.begin();
    expect(context.presence.snapshot()).toMatchObject({
      status: "unavailable",
      reason: "calibration",
    });
    expect(context.workers[0].terminated).toBe(true);
    expect(context.presence.metrics(interviewId)).toBe("{}");
  });

  it("samples throughout the interview and keeps only numbers after it ends", async () => {
    const context = setup();
    expect(await ready(context)).toBe(true);
    context.presence.observe({ activity: "speaking", phase: "open" });
    context.presence.begin();
    await vi.advanceTimersByTimeAsync(2_000);
    context.presence.observe({ activity: "listening", phase: "open" });
    await vi.advanceTimersByTimeAsync(5_000);
    context.presence.observe({ activity: "thinking", phase: "open" });
    context.presence.caption("mw-2");
    await vi.advanceTimersByTimeAsync(5_000);
    expect(context.presence.snapshot()).toMatchObject({ status: "running" });
    expect(context.presence.snapshot().fps).toBeGreaterThanOrEqual(7);
    context.presence.finish();
    expect(context.presence.snapshot().status).toBe("finished");
    expect(context.workers.every((worker) => worker.terminated)).toBe(true);
    expect(context.workers[0].requests.at(-1)).toBe("close");
    expect(
      context.previews.every(
        (preview) => preview.dispose.mock.calls.length > 0,
      ),
    ).toBe(true);
    expect(
      context.bitmaps.every((bitmap) => bitmap.close.mock.calls.length === 1),
    ).toBe(true);
    const reply = JSON.parse(context.presence.metrics(interviewId));
    expect(validCameraMetrics(reply, interviewId)).toBe(true);
    expect(
      reply.answers.map((answer: { segmentId: string }) => answer.segmentId),
    ).toEqual(["mw-2"]);
    expect(reply.overall.eyeContactShare).toBe(1);
    expect(context.presence.totals()?.overall.samples).toBe(
      reply.overall.samples,
    );
    // Nothing more is captured after the end.
    const frames = context.bitmaps.length;
    await vi.advanceTimersByTimeAsync(5_000);
    expect(context.bitmaps).toHaveLength(frames);
  });

  it("disables itself when the analysis rate stays below three frames per second", async () => {
    const context = setup({ rate: 2 });
    await ready(context);
    context.presence.begin();
    await vi.advanceTimersByTimeAsync(11_000);
    expect(context.presence.snapshot()).toMatchObject({
      status: "unavailable",
      reason: "low_fps",
    });
    expect(context.presence.metrics(interviewId)).toBe("{}");
    expect(context.presence.totals()).toBeNull();
    expect(context.workers[0].terminated).toBe(true);
  });

  it("releases the camera and worker on pause and resumes with the same totals", async () => {
    const context = setup();
    await ready(context);
    context.presence.begin();
    await vi.advanceTimersByTimeAsync(1_000);
    context.presence.pause();
    expect(context.presence.snapshot().status).toBe("paused");
    expect(context.workers[0].terminated).toBe(true);
    expect(context.previews[0].dispose).toHaveBeenCalled();
    const before = JSON.parse(context.presence.metrics(interviewId)).overall
      .samples;
    await vi.advanceTimersByTimeAsync(3_000);
    expect(
      JSON.parse(context.presence.metrics(interviewId)).overall.samples,
    ).toBe(before);
    await context.presence.resume(click());
    expect(context.presence.snapshot().status).toBe("running");
    expect(context.workers).toHaveLength(2);
    await vi.advanceTimersByTimeAsync(1_000);
    expect(
      JSON.parse(context.presence.metrics(interviewId)).overall.samples,
    ).toBeGreaterThan(before);
  });

  it("clears every total when the student leaves", async () => {
    const context = setup();
    await ready(context);
    context.presence.begin();
    await vi.advanceTimersByTimeAsync(1_000);
    context.presence.finish();
    context.presence.dispose();
    expect(context.presence.snapshot().status).toBe("disposed");
    expect(context.presence.totals()).toBeNull();
    expect(context.presence.metrics(interviewId)).toBe("{}");
  });

  it("never touches network or browser storage", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    const context = setup();
    await ready(context);
    context.presence.begin();
    await vi.advanceTimersByTimeAsync(2_000);
    context.presence.finish();
    context.presence.metrics(interviewId);
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(setItem).not.toHaveBeenCalled();
  });
});
