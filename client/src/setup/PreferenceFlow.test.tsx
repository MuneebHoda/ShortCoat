import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { SessionSummary } from "./PreferenceFlow";

describe("session receipt", () => {
  it("discloses session details and retains optional device-check content", () => {
    render(
      <SessionSummary
        specialty="Internal Medicine"
        styles={["Traditional", "Behavioral"]}
        minutes={15}
        confidence=""
      >
        <p>Optional device-check guidance</p>
      </SessionSummary>,
    );
    const summary = screen.getByRole("complementary", {
      name: "Your session summary",
    });
    expect(summary.textContent).toContain("15 min · Internal Medicine");
    const toggle = screen.getByRole("button", { name: "Show session details" });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    const details = document.getElementById(
      toggle.getAttribute("aria-controls")!,
    )!;
    expect(details.textContent).toContain("Traditional · Behavioral");
    expect(details.textContent).toContain("Not answered");
    expect(summary.textContent).toContain("Optional device-check guidance");
    expect(details.textContent).not.toContain("Optional device-check guidance");
    fireEvent.click(toggle);
    expect(
      screen
        .getByRole("button", { name: "Hide session details" })
        .getAttribute("aria-expanded"),
    ).toBe("true");
    expect(summary.classList.contains("session-summary-expanded")).toBe(true);
    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(summary.classList.contains("session-summary-expanded")).toBe(false);
  });

  it("shows changed preferences and an empty-style prompt without inventing confidence", () => {
    const view = render(
      <SessionSummary
        specialty="Internal Medicine"
        styles={["Traditional"]}
        minutes={15}
      />,
    );
    view.rerender(
      <SessionSummary
        specialty="General Surgery"
        styles={[]}
        minutes={30}
        tailored
      />,
    );
    const summary = screen.getByRole("complementary", {
      name: "Your session summary",
    });
    expect(summary.textContent).toContain("30 min · General Surgery");
    expect(summary.textContent).toContain("Choose at least one style");
    expect(summary.textContent).toContain("Your supplied program facts");
    expect(summary.textContent).not.toContain("Confidence");
  });
});
