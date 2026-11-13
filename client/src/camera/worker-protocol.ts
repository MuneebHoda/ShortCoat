import type { FrameSample } from "./metrics";

/** Main thread to camera worker. Frames are transferred and closed by the worker. */
export type WorkerRequest =
  | { type: "init" }
  | { type: "frame"; bitmap: ImageBitmap; timestamp: number }
  | { type: "close" };

/** Camera worker to main thread: numbers and fixed codes only. */
export type WorkerReply =
  | { type: "ready" }
  | { type: "sample"; sample: FrameSample }
  | { type: "failed"; code: "model_load" | "analysis" };
