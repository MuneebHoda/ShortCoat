// Self-hosted MediaPipe runtime and model (#42). Vite emits each file as a hashed,
// same-origin build asset; nothing is loaded from a third-party origin. Versions,
// sources and SHA-256 checksums are recorded in client/CAMERA.md and checked after
// every production build by scripts/check-production-build.mjs.
import wasmLoaderUrl from "@mediapipe/tasks-vision/vision_wasm_module_internal.js?url";
import wasmBinaryUrl from "@mediapipe/tasks-vision/vision_wasm_module_internal.wasm?url";
import modelUrl from "./assets/face_landmarker.task?url";

export const CAMERA_ASSETS = Object.freeze({
  wasmLoaderPath: wasmLoaderUrl,
  wasmBinaryPath: wasmBinaryUrl,
  modelAssetPath: modelUrl,
});
