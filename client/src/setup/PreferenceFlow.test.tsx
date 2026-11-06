import { fireEvent, render, screen, within } from "@testing-library/react";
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
    expect(
      within(summary).getByRole("heading", { name: "Your practice session" }),
    ).toBeTruthy();
    expect(summary.textContent).toContain("15 min · Internal Medicine");
    const toggle = screen.getByRole("button", { name: "Show session details" });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    const details = document.getElementById(
      toggle.getAttribute("aria-controls")!,
    )!;
    expect(
      within(details)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["✓ Traditional", "✓ Behavioral"]);
    expect(details.textContent).not.toContain("Confidence");
    expect(details.textContent).not.toContain("Not answered");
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

  it("updates the session preview and omits confidence again when left unanswered", () => {
    const view = render(
      <SessionSummary
        specialty="Internal Medicine"
        styles={["Traditional"]}
        minutes={15}
        confidence="4 of 5"
        tailored
      />,
    );
    const summary = screen.getByRole("complementary", {
      name: "Your session summary",
    });
    expect(within(summary).getByText("Confidence")).toBeTruthy();
    expect(within(summary).getByText("4 of 5")).toBeTruthy();
    expect(summary.textContent).toContain("Your supplied program facts");
    view.rerender(
      <SessionSummary
        specialty="Internal Medicine"
        styles={["Behavioral"]}
        minutes={30}
        confidence=""
      />,
    );
    expect(summary.textContent).toContain("30 min · Internal Medicine");
    expect(summary.textContent).toContain("Behavioral");
    expect(summary.textContent).not.toContain("Traditional");
    expect(summary.textContent).toContain("Specialty-level practice");
    expect(summary.textContent).not.toContain("Confidence");
    expect(summary.textContent).not.toContain("Not answered");
  });
});
