import { describe, expect, it } from "vitest";

import fixture from "../../tests/fixtures/camera_metrics.json";
import { syntheticReport } from "../../tests/fixtures/report";
import { buildReportDocument, defaultReportOptions } from "../report/model";
import type { CameraTotals } from "./metrics";
import { cameraSummary } from "./summary";

const totals = {
  overall: fixture.metrics.overall,
  greetingSmileShare: fixture.metrics.greetingSmileShare,
  closingSmileShare: fixture.metrics.closingSmileShare,
  answers: fixture.metrics.answers,
} as CameraTotals;
const enabled = {
  ...defaultReportOptions,
  features: { ...defaultReportOptions.features, eyeTrackingEnabled: true },
};
const emotional =
  /emotion|happy|sad|nervous|anxious|confiden|personality|engag|enthusias|friendl/i;
const disclaimer =
  "Measured in your browser while camera feedback was on. These are presence cues only. They are not emotion or personality judgments and are not part of any score.";

describe("camera presence summary", () => {
  it("shows measured shares and fixed tips as presence cues only", () => {
    const summary = cameraSummary(totals)!;
    expect(summary.bullets).toEqual([
      "Eye contact: about 64% of the interview.",
      "Smile at the greeting: about 40% of the greeting.",
      "Smile at the closing: about 55% of the closing.",
      "Steadiness: your head position stayed steady (11 look-aways longer than 2 seconds).",
      "Framing and lighting: your face was well framed and lit.",
    ]);
    expect(summary.paragraphs).toEqual([disclaimer]);
    for (const line of summary.bullets) expect(line).not.toMatch(emotional);
  });

  it("gives framing, lighting and steadiness tips when measured", () => {
    const summary = cameraSummary({
      ...totals,
      greetingSmileShare: null,
      closingSmileShare: null,
      overall: {
        ...totals.overall,
        faceFoundShare: 0.7,
        yawSdDegrees: 12,
        centeredShare: 0.5,
        faceSizeOkShare: 0.5,
        faceTooSmallShare: 0.5,
        faceTooLargeShare: 0,
        lightingOkShare: 0.4,
      },
    })!;
    expect(summary.bullets.slice(1)).toEqual([
      "Steadiness: your head moved or turned away often (11 look-aways longer than 2 seconds). Try to keep your head steady and bring your gaze back to Dr. Morgan.",
      "Framing: keep your face in view of the camera.",
      "Framing: center your face in the camera view.",
      "Framing: sit a little closer to the camera.",
      "Lighting: add light in front of you, such as a lamp or a window you face.",
    ]);
  });

  it("omits the section without samples", () => {
    expect(
      cameraSummary({
        ...totals,
        overall: fixture.metrics.answers[1] as CameraTotals["overall"],
      }),
    ).toBeNull();
  });
});

describe("report camera section", () => {
  it("appears only with the browser's totals and the global setting on", () => {
    const titles = (options: Parameters<typeof buildReportDocument>[1]) =>
      buildReportDocument(syntheticReport(), options).sections.map(
        (section) => section.title,
      );
    expect(titles({ ...enabled, camera: totals })).toContain("Camera presence");
    expect(titles(enabled)).not.toContain("Camera presence");
    expect(titles({ ...defaultReportOptions, camera: totals })).not.toContain(
      "Camera presence",
    );
  });
});
