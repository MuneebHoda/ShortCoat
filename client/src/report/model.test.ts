import { describe, expect, it } from "vitest";
import { syntheticReport } from "../../tests/fixtures/report";
import { buildReportDocument, defaultReportOptions } from "./model";

describe("shared screen/PDF projection", () => {
  it("is summary-first, preserves evidence and tri-state STAR, and hides flagged scores", () => {
    const model = buildReportDocument(
      syntheticReport(),
      defaultReportOptions,
      new Date(2026, 10, 10),
    );
    expect(model.sections[0].title).toBe("Your strongest areas");
    expect(model.sections[0].quotes?.[0].segmentId).toBe("turn_1");
    expect(
      model.sections.find((section) => section.title === "Teamwork")!
        .paragraphs,
    ).toEqual(["Assessed from your answers."]);
    expect(JSON.stringify(model.sections)).toContain("Question score: 3.5 / 5");
    expect(JSON.stringify(model.sections)).not.toContain("Synthetic label");
    expect(JSON.stringify(model.sections)).toContain("Not assessed");
    expect(JSON.stringify(model.sections)).toContain("Result: Not assessed");
    expect(JSON.stringify(model.sections)).toContain(
      "Reflection: Needs practice",
    );
    expect(model.filename).toBe(
      "Matchwise-Report-Internal-Medicine-2026-11-10.pdf",
    );
    expect(
      model.sections.some((section) => section.title.includes("Camera")),
    ).toBe(false);
    expect(JSON.stringify(model.sections)).not.toContain("cv_0");
  });
  it("independently honors each score flag", () => {
    for (const flag of [
      "showDomainScores",
      "showWeightedAverage",
      "showGlobalRating",
    ] as const) {
      const model = buildReportDocument(syntheticReport(), {
        ...defaultReportOptions,
        features: { ...defaultReportOptions.features, [flag]: true },
      });
      expect(model.sections.some((s) => s.title === "Weighted average")).toBe(
        flag === "showWeightedAverage",
      );
      const rating = model.sections.find(
        (s) => s.title === "How a faculty rater might rank this interview",
      );
      expect(!!rating).toBe(flag === "showGlobalRating");
      if (rating)
        expect(rating.paragraphs[0]).toBe(
          "A practice estimate from this interview only. It is not a prediction of match results.",
        );
      expect(JSON.stringify(model.sections)).not.toMatch(
        /will match|predicts? your match/i,
      );
      expect(
        model.sections.find((s) => s.title === "Teamwork")!.paragraphs[0],
      ).toBe(
        flag === "showDomainScores" ? "3.5 / 5" : "Assessed from your answers.",
      );
    }
  });
  it.each([
    "partial",
    "insufficient_evidence",
    "validation_failed",
    "unavailable",
  ] as const)("renders %s without invented scores or filler", (status) => {
    const base = syntheticReport();
    const envelope = syntheticReport({
      status,
      report: status === "partial" ? base.report : null,
      items: status === "validation_failed" ? base.report!.feedback.items : [],
      delivery: status === "unavailable" ? null : base.delivery,
      transcript: status === "unavailable" ? [] : base.transcript,
    });
    const model = buildReportDocument(envelope, defaultReportOptions);
    expect(model.status.length).toBeGreaterThan(20);
    expect(model.transcript).toEqual(envelope.transcript);
    if (status !== "partial")
      expect(
        model.sections.some((section) => section.title === "Practice next"),
      ).toBe(false);
  });
  it("does not treat delivery commentary as measurements or render disabled camera cues", () => {
    const base = syntheticReport();
    const report = {
      ...base.report!,
      feedback: {
        ...base.report!.feedback,
        cameraPresence: [
          {
            metric: "framing" as const,
            observation: "SYNTHETIC_CAMERA",
            tip: "Adjust framing.",
          },
        ],
      },
    };
    const model = buildReportDocument(
      syntheticReport({ report, delivery: null }),
      defaultReportOptions,
    );
    expect(JSON.stringify(model)).not.toContain("SYNTHETIC_CAMERA");
    expect(model.sections.some((s) => s.title === "Measured delivery")).toBe(
      false,
    );
  });
  it("rejects malformed data without echoing content", () => {
    expect(() =>
      buildReportDocument({ secret: "PRIVATE_MARKER" }, defaultReportOptions),
    ).toThrow("Report message is invalid.");
  });
  it("shows the pilot settings: weighted average and rating, no domain scores", () => {
    const model = buildReportDocument(syntheticReport(), {
      ...defaultReportOptions,
      features: {
        ...defaultReportOptions.features,
        showDomainScores: false,
        showWeightedAverage: true,
        showGlobalRating: true,
      },
    });
    const titles = model.sections.map((s) => s.title);
    expect(titles).toContain("Weighted average");
    expect(titles).toContain("How a faculty rater might rank this interview");
    expect(titles).toContain("Practice next");
    expect(
      model.sections.find((s) => s.title === "Teamwork")!.paragraphs[0],
    ).toBe("Assessed from your answers.");
  });
});
