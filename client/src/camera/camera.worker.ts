// Local camera analysis worker (#42). It receives one frame at a time, reduces it
// to numbers and closes it immediately. It keeps no frame, image or landmark
// history, and it can only reach this application's own origin.
import { FaceLandmarker } from "@mediapipe/tasks-vision";

import { brightness, sampleFrom } from "./analysis";
import { CAMERA_ASSETS } from "./assets";
import type { WorkerReply, WorkerRequest } from "./worker-protocol";

type Scope = {
  location: { href: string; origin: string };
  fetch: typeof fetch;
  onmessage: ((event: MessageEvent<WorkerRequest>) => void) | null;
  postMessage(value: WorkerReply): void;
  close(): void;
};

const scope = self as unknown as Scope;
const ownFetch = scope.fetch.bind(scope);
// Defense in depth beside the response CSP: refuse any request that would leave
// this origin before it is sent.
scope.fetch = (input, init) => {
  try {
    const target =
      typeof input === "string" || input instanceof URL ? input : input.url;
    if (new URL(target, scope.location.href).origin !== scope.location.origin)
      return Promise.reject(new TypeError("Blocked request."));
  } catch {
    return Promise.reject(new TypeError("Blocked request."));
  }
  return ownFetch(input, init);
};

let landmarker: FaceLandmarker | null = null;
let thumbnail: OffscreenCanvasRenderingContext2D | null = null;

function frameBrightness(bitmap: ImageBitmap): number {
  thumbnail ??= new OffscreenCanvas(32, 24).getContext("2d", {
    willReadFrequently: true,
  });
  if (!thumbnail) return Number.NaN;
  thumbnail.drawImage(bitmap, 0, 0, 32, 24);
  const value = brightness(thumbnail.getImageData(0, 0, 32, 24).data);
  thumbnail.clearRect(0, 0, 32, 24);
  return value;
}

scope.onmessage = (event) => {
  const request = event.data;
  if (request.type === "init") {
    if (landmarker) return;
    FaceLandmarker.createFromOptions(
      {
        wasmLoaderPath: CAMERA_ASSETS.wasmLoaderPath,
        wasmBinaryPath: CAMERA_ASSETS.wasmBinaryPath,
      },
      {
        baseOptions: {
          modelAssetPath: CAMERA_ASSETS.modelAssetPath,
          delegate: "CPU",
        },
        runningMode: "VIDEO",
        numFaces: 1,
        outputFaceBlendshapes: true,
        outputFacialTransformationMatrixes: true,
      },
    ).then(
      (created) => {
        landmarker = created;
        scope.postMessage({ type: "ready" });
      },
      () => scope.postMessage({ type: "failed", code: "model_load" }),
    );
    return;
  }
  if (request.type === "frame") {
    const { bitmap, timestamp } = request;
    try {
      if (!landmarker) throw new Error("not ready");
      const result = landmarker.detectForVideo(bitmap, timestamp);
      scope.postMessage({
        type: "sample",
        sample: sampleFrom(result, frameBrightness(bitmap)),
      });
    } catch {
      scope.postMessage({ type: "failed", code: "analysis" });
    } finally {
      bitmap.close();
    }
    return;
  }
  try {
    landmarker?.close();
  } finally {
    landmarker = null;
    thumbnail = null;
    scope.close();
  }
};
