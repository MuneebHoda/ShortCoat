import { describe, expect, it } from "vitest";

import {
  blendshapeCues,
  brightness,
  framing,
  headPose,
  sampleFrom,
  type LandmarkerResult,
} from "./analysis";

const radians = (degrees: number) => (degrees * Math.PI) / 180;

/** Column-major 4x4 for R = Ry(yaw) * Rx(pitch), as MediaPipe packs MatrixData. */
function matrix(yaw: number, pitch: number) {
  const y = radians(yaw);
  const p = radians(pitch);
  const rotation = [
    [Math.cos(y), Math.sin(y) * Math.sin(p), Math.sin(y) * Math.cos(p)],
    [0, Math.cos(p), -Math.sin(p)],
    [-Math.sin(y), Math.cos(y) * Math.sin(p), Math.cos(y) * Math.cos(p)],
  ];
  const data: number[] = [];
  for (let column = 0; column < 4; column += 1)
    for (let row = 0; row < 4; row += 1)
      data.push(
        row < 3 && column < 3 ? rotation[row][column] : row === column ? 1 : 0,
      );
  return { rows: 4, columns: 4, data };
}

const shapes = (scores: Record<string, number>) => ({
  categories: Object.entries(scores).map(([categoryName, score]) => ({
    categoryName,
    score,
  })),
});
const face = [
  { x: 0.4, y: 0.3 },
  { x: 0.6, y: 0.3 },
  { x: 0.5, y: 0.7 },
];

describe("synthetic head pose", () => {
  it.each([
    [20, 0],
    [-12, 8],
    [0, -10],
  ])(
    "recovers yaw %d and pitch %d from the transformation matrix",
    (yaw, pitch) => {
      const pose = headPose(matrix(yaw, pitch))!;
      expect(pose.yaw).toBeCloseTo(yaw, 6);
      expect(pose.pitch).toBeCloseTo(pitch, 6);
    },
  );

  it("rejects malformed matrices instead of guessing", () => {
    expect(
      headPose({ rows: 3, columns: 3, data: [1, 0, 0, 0, 1, 0, 0, 0, 1] }),
    ).toBeNull();
    expect(
      headPose({
        ...matrix(0, 0),
        data: [...matrix(0, 0).data.slice(0, 15), Number.NaN],
      }),
    ).toBeNull();
  });
});

describe("blendshape cues", () => {
  it("derives gaze offsets and smile from named scores only", () => {
    expect(
      blendshapeCues(
        shapes({
          eyeLookOutLeft: 0.6,
          eyeLookInRight: 0.4,
          eyeLookUpLeft: 0.2,
          eyeLookUpRight: 0.2,
          mouthSmileLeft: 0.8,
          mouthSmileRight: 0.6,
          browInnerUp: 1,
        }).categories,
      ),
    ).toEqual({ gazeH: 0.5, gazeV: 0.2, smile: 0.7 });
    expect(
      blendshapeCues(
        shapes({ mouthSmileLeft: 4, mouthSmileRight: Number.NaN }).categories,
      ).smile,
    ).toBe(0.5);
  });
});

describe("framing and lighting", () => {
  it("measures the face box against the frame", () => {
    expect(framing(face)).toEqual({
      centerX: 0.5,
      centerY: 0.5,
      height: 0.39999999999999997,
    });
    expect(framing([])).toBeNull();
    expect(framing([{ x: Number.NaN, y: 0.2 }])).toBeNull();
  });

  it("averages luma of a thumbnail", () => {
    expect(brightness([255, 255, 255, 255, 0, 0, 0, 255])).toBeCloseTo(0.5, 6);
    expect(brightness([])).toBe(0);
  });
});

describe("one frame becomes numbers", () => {
  it("reports no face when any part of the result is missing", () => {
    const empty: LandmarkerResult = {
      faceLandmarks: [],
      faceBlendshapes: [],
      facialTransformationMatrixes: [],
    };
    expect(sampleFrom(empty, 0.4)).toMatchObject({
      found: false,
      brightness: 0.4,
    });
    const sample = sampleFrom(
      {
        faceLandmarks: [face],
        faceBlendshapes: [shapes({ mouthSmileLeft: 1, mouthSmileRight: 1 })],
        facialTransformationMatrixes: [matrix(10, 5)],
      },
      Number.NaN,
    );
    expect(sample).toMatchObject({ found: true, smile: 1, brightness: 0 });
    expect(sample.yaw).toBeCloseTo(10, 6);
    expect(Object.keys(sample).sort()).toEqual(
      [
        "brightness",
        "centerX",
        "centerY",
        "found",
        "gazeH",
        "gazeV",
        "height",
        "pitch",
        "smile",
        "yaw",
      ].sort(),
    );
  });
});
