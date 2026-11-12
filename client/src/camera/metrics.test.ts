import { describe, expect, it } from "vitest";

import fixture from "../../tests/fixtures/camera_metrics.json";
import {
  CAMERA_METRICS_MAX_BYTES,
  eyeContact,
  PresenceTotals,
  serializeMetrics,
  validCameraMetrics,
  WindowTotals,
  type FrameSample,
} from "./metrics";

const interviewId = fixture.interviewId;
const baseline = { yaw: 2, pitch: -3, gazeH: 0.05, gazeV: -0.02 };
const looking: FrameSample = Object.freeze({
  found: true,
  yaw: 2,
  pitch: -3,
  gazeH: 0.05,
  gazeV: -0.02,
  smile: 0.1,
  centerX: 0.5,
  centerY: 0.45,
  height: 0.4,
  brightness: 0.5,
});
const away: FrameSample = { ...looking, yaw: 40 };
const absent: FrameSample = {
  ...looking,
  found: false,
  yaw: 0,
  pitch: 0,
  gazeH: 0,
  gazeV: 0,
  smile: 0,
  centerX: 0,
  centerY: 0,
  height: 0,
};

function applyCase(change: {
  set?: Record<string, unknown>;
  remove?: string[];
}): unknown {
  const value = structuredClone(fixture.metrics) as Record<string, unknown>;
  for (const [path, replacement] of Object.entries(change.set ?? {})) {
    const parts = path.split(".");
    const last = parts.pop()!;
    let target = value as Record<string, unknown>;
    for (const part of parts) target = target[part] as Record<string, unknown>;
    target[last] = replacement;
  }
  for (const key of change.remove ?? []) delete value[key];
  return value;
}

describe("shared camera metrics contract", () => {
  it("accepts the shared example and rejects every shared invalid case", () => {
    expect(validCameraMetrics(fixture.metrics, interviewId)).toBe(true);
    for (const change of fixture.invalid)
      expect([
        change.name,
        validCameraMetrics(applyCase(change), interviewId),
      ]).toEqual([change.name, false]);
  });
});

describe("eye contact", () => {
  it("uses the provisional pose and gaze limits around the calibration baseline", () => {
    expect(eyeContact(looking, baseline)).toBe(true);
    expect(eyeContact({ ...looking, yaw: 17 }, baseline)).toBe(true);
    expect(eyeContact({ ...looking, yaw: 17.01 }, baseline)).toBe(false);
    expect(eyeContact({ ...looking, pitch: -15 }, baseline)).toBe(true);
    expect(eyeContact({ ...looking, pitch: -15.01 }, baseline)).toBe(false);
    expect(eyeContact({ ...looking, gazeH: 0.41 }, baseline)).toBe(false);
    expect(eyeContact({ ...looking, gazeV: -0.38 }, baseline)).toBe(false);
    expect(eyeContact(absent, baseline)).toBe(false);
  });
});

describe("window totals", () => {
  it("reports shares, head-pose spread, framing and lighting as numbers", () => {
    const totals = new WindowTotals();
    totals.add(looking, 0.125, baseline);
    totals.add({ ...looking, yaw: 6, height: 0.2 }, 0.125, baseline);
    totals.add({ ...looking, centerX: 0.8, height: 0.7 }, 0.125, baseline);
    totals.add({ ...absent, brightness: 0.1 }, 0.125, baseline);
    const value = totals.aggregate();
    expect(value).toMatchObject({
      samples: 4,
      sampledSeconds: 0.5,
      faceFoundShare: 0.75,
      eyeContactShare: 0.75,
      centeredShare: 0.6667,
      faceSizeOkShare: 0.3333,
      faceTooSmallShare: 0.3333,
      faceTooLargeShare: 0.3333,
      lightingOkShare: 0.75,
      lookAways: 0,
    });
    // Yaw offsets from the baseline are 0, 4 and 0 degrees.
    expect(value.yawSdDegrees).toBeCloseTo(1.89, 2);
    expect(value.pitchSdDegrees).toBe(0);
  });

  it("counts a look-away once it lasts longer than two seconds", () => {
    const totals = new WindowTotals();
    for (let index = 0; index < 16; index += 1)
      totals.add(away, 0.125, baseline);
    expect(totals.aggregate().lookAways).toBe(0);
    totals.add(away, 0.125, baseline);
    expect(totals.aggregate().lookAways).toBe(1);
    for (let index = 0; index < 20; index += 1)
      totals.add(away, 0.125, baseline);
    expect(totals.aggregate().lookAways).toBe(1);
    totals.add(looking, 0.125, baseline);
    for (let index = 0; index < 17; index += 1)
      totals.add(absent, 0.125, baseline);
    expect(totals.aggregate().lookAways).toBe(2);
  });

  it("keeps face measures null when no face was ever found", () => {
    const totals = new WindowTotals();
    totals.add(absent, 0.125, baseline);
    const value = totals.aggregate();
    expect(value.faceFoundShare).toBe(0);
    expect(value.eyeContactShare).toBe(0);
    expect(value.yawSdDegrees).toBeNull();
    expect(value.centeredShare).toBeNull();
    expect(new WindowTotals().aggregate()).toMatchObject({
      samples: 0,
      faceFoundShare: null,
      eyeContactShare: null,
    });
  });
});

describe("interview windows", () => {
  it("measures greeting, labeled answers and closing smiles separately", () => {
    const totals = new PresenceTotals(baseline);
    totals.observe("speaking", "open");
    totals.add({ ...looking, smile: 0.8 }, 0.125);
    totals.add(looking, 0.125);
    totals.observe("listening", "open");
    totals.add(looking, 0.125);
    totals.add(away, 0.125);
    totals.observe("thinking", "open");
    totals.caption("mw-2");
    totals.add({ ...looking, smile: 0.9 }, 0.125);
    totals.observe("listening", "competency");
    totals.add(looking, 0.125);
    totals.observe("speaking", "competency");
    // A silent answer window (for example during a nudge) stays unlabeled.
    totals.observe("listening", "competency");
    totals.add(away, 0.125);
    totals.observe("speaking", "competency");
    totals.observe("listening", "competency");
    totals.add(looking, 0.125);
    totals.caption("mw-6");
    totals.caption("mw-7");
    totals.caption("bad-id");
    totals.observe("speaking", "close");
    totals.add({ ...looking, smile: 0.7 }, 0.125);
    totals.add(looking, 0.125);
    totals.add(looking, 0.125);
    const value = totals.totals();
    expect(value.greetingSmileShare).toBe(0.5);
    expect(value.closingSmileShare).toBe(0.3333);
    expect(value.answers.map((answer) => answer.segmentId)).toEqual([
      "mw-2",
      "mw-6",
    ]);
    expect(value.answers[0]).toMatchObject({
      samples: 2,
      eyeContactShare: 0.5,
    });
    expect(value.overall.samples).toBe(11);
    const text = serializeMetrics(interviewId, value);
    expect(validCameraMetrics(JSON.parse(text), interviewId)).toBe(true);
    expect(text).not.toMatch(/landmark|frame|blendshape|image/i);
  });

  it("answers {} when there are no totals and trims answers to the RPC limit", () => {
    expect(serializeMetrics(interviewId, null)).toBe("{}");
    const totals = new PresenceTotals(baseline);
    for (let index = 1; index <= 64; index += 1) {
      totals.observe("listening", "competency");
      totals.add(looking, 0.125);
      totals.caption(`mw-${index * 2}`);
      totals.observe("speaking", "competency");
    }
    const text = serializeMetrics(interviewId, totals.totals());
    expect(new TextEncoder().encode(text).length).toBeLessThanOrEqual(
      CAMERA_METRICS_MAX_BYTES,
    );
    const parsed = JSON.parse(text);
    expect(validCameraMetrics(parsed, interviewId)).toBe(true);
    expect(parsed.answers.length).toBeGreaterThan(0);
    expect(parsed.answers.length).toBeLessThan(64);
  });
});
