import type { FrameSample } from "./metrics";

/** The subset of a FaceLandmarker result this module reads (numbers only). */
export type LandmarkerResult = Readonly<{
  faceLandmarks: readonly (readonly Readonly<{ x: number; y: number }>[])[];
  faceBlendshapes: readonly Readonly<{
    categories: readonly Readonly<{ categoryName: string; score: number }>[];
  }>[];
  facialTransformationMatrixes: readonly Readonly<{
    rows: number;
    columns: number;
    data: readonly number[];
  }>[];
}>;

const NOT_FOUND: Omit<FrameSample, "brightness"> = Object.freeze({
  found: false,
  yaw: 0,
  pitch: 0,
  gazeH: 0,
  gazeV: 0,
  smile: 0,
  centerX: 0,
  centerY: 0,
  height: 0,
});

const degrees = (radians: number) => (radians * 180) / Math.PI;

/**
 * Yaw and pitch in degrees from MediaPipe's 4x4 facial transformation matrix.
 * `MatrixData.packed_data` defaults to column-major, so element (row, column) is
 * `data[column * 4 + row]`. Calibration subtracts a baseline, so only consistent
 * changes matter, not the absolute sign convention.
 */
export function headPose(
  matrix: LandmarkerResult["facialTransformationMatrixes"][number],
): { yaw: number; pitch: number } | null {
  if (
    matrix.rows !== 4 ||
    matrix.columns !== 4 ||
    matrix.data.length !== 16 ||
    !matrix.data.every(Number.isFinite)
  )
    return null;
  const r = (row: number, column: number) => matrix.data[column * 4 + row];
  const yaw = degrees(Math.atan2(-r(2, 0), Math.hypot(r(2, 1), r(2, 2))));
  const pitch = degrees(Math.atan2(r(2, 1), r(2, 2)));
  return Number.isFinite(yaw) && Number.isFinite(pitch) ? { yaw, pitch } : null;
}

/** Gaze offsets in [-1, 1] and smile in [0, 1] from the named blendshape scores. */
export function blendshapeCues(
  categories: LandmarkerResult["faceBlendshapes"][number]["categories"],
): { gazeH: number; gazeV: number; smile: number } {
  const score = (name: string) => {
    const value = categories.find((item) => item.categoryName === name)?.score;
    return typeof value === "number" && Number.isFinite(value)
      ? Math.min(1, Math.max(0, value))
      : 0;
  };
  // Looking toward the student's own left: left eye out, right eye in.
  const gazeH =
    (score("eyeLookOutLeft") -
      score("eyeLookInLeft") +
      score("eyeLookInRight") -
      score("eyeLookOutRight")) /
    2;
  const gazeV =
    (score("eyeLookUpLeft") +
      score("eyeLookUpRight") -
      score("eyeLookDownLeft") -
      score("eyeLookDownRight")) /
    2;
  const smile = (score("mouthSmileLeft") + score("mouthSmileRight")) / 2;
  return { gazeH, gazeV, smile };
}

/** Face box center and height, as fractions of the frame, from the landmarks. */
export function framing(
  landmarks: LandmarkerResult["faceLandmarks"][number],
): { centerX: number; centerY: number; height: number } | null {
  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  for (const point of landmarks) {
    if (!Number.isFinite(point.x) || !Number.isFinite(point.y)) return null;
    minX = Math.min(minX, point.x);
    maxX = Math.max(maxX, point.x);
    minY = Math.min(minY, point.y);
    maxY = Math.max(maxY, point.y);
  }
  if (!Number.isFinite(minX) || maxY <= minY) return null;
  return {
    centerX: (minX + maxX) / 2,
    centerY: (minY + maxY) / 2,
    height: maxY - minY,
  };
}

/** Mean luma in [0, 1] (Rec. 601) of a small RGBA thumbnail; the pixels are not kept. */
export function brightness(pixels: ArrayLike<number>): number {
  let total = 0;
  let count = 0;
  for (let index = 0; index + 3 < pixels.length; index += 4) {
    total +=
      0.299 * pixels[index] +
      0.587 * pixels[index + 1] +
      0.114 * pixels[index + 2];
    count += 1;
  }
  return count > 0 ? total / count / 255 : 0;
}

/** Reduce one FaceLandmarker result to numbers. Nothing from the result is retained. */
export function sampleFrom(
  result: LandmarkerResult,
  frameBrightness: number,
): FrameSample {
  const light = Number.isFinite(frameBrightness)
    ? Math.min(1, Math.max(0, frameBrightness))
    : 0;
  const landmarks = result.faceLandmarks[0];
  const matrix = result.facialTransformationMatrixes[0];
  const shapes = result.faceBlendshapes[0];
  if (!landmarks || !matrix || !shapes)
    return Object.freeze({ ...NOT_FOUND, brightness: light });
  const pose = headPose(matrix);
  const box = framing(landmarks);
  if (!pose || !box) return Object.freeze({ ...NOT_FOUND, brightness: light });
  return Object.freeze({
    found: true,
    ...pose,
    ...blendshapeCues(shapes.categories),
    ...box,
    brightness: light,
  });
}
