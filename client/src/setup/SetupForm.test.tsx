import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";

import { SetupForm } from "./SetupForm";

function mount() {
  return render(
    <MemoryRouter>
      <SetupForm />
    </MemoryRouter>,
  );
}

function radio(name: string | RegExp) {
  return screen.getByRole<HTMLInputElement>("radio", { name });
}

function style(name: RegExp) {
  return screen.getByRole<HTMLInputElement>("checkbox", { name });
}

function format() {
  const next = screen.queryByRole("button", { name: "Continue to format" });
  if (next) fireEvent.click(next);
}
function personalise() {
  format();
  const next = screen.queryByRole("button", {
    name: "Add optional details",
  });
  if (next) fireEvent.click(next);
}

const styles = [/^Traditional/, /^Behavioral/, /^Situational\/Ethics/];

describe("synthetic interview setup", () => {
  it("starts with all approved styles, an unanswered confidence question and local UI defaults", () => {
    mount();
    expect(radio(/^Internal Medicine/).checked).toBe(true);
    expect(radio(/^General Surgery/).checked).toBe(false);
    format();
    expect(radio("15 minutes").checked).toBe(true);
    expect(radio("30 minutes").checked).toBe(false);
    for (const name of styles) expect(style(name).checked).toBe(true);
    personalise();
    const confidence = screen.getByRole("group", {
      name: /How confident do you feel/,
    });
    const choices = within(confidence).getAllByRole<HTMLInputElement>("radio");
    expect(choices).toHaveLength(5);
    expect(choices.every((choice) => !choice.checked)).toBe(true);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("selects General Surgery and 30 minutes without starting an interview", () => {
    mount();
    fireEvent.click(radio(/^General Surgery/));
    expect(radio(/^General Surgery/).checked).toBe(true);
    expect(radio(/^Internal Medicine/).checked).toBe(false);
    format();
    fireEvent.click(radio("30 minutes"));
    expect(radio("30 minutes").checked).toBe(true);
    expect(radio("15 minutes").checked).toBe(false);
    personalise();
    fireEvent.click(screen.getByRole("button", { name: "Preview my setup" }));
    expect(screen.getByRole("status").textContent).toContain(
      "Your setup preview is ready.",
    );
    expect(
      screen.queryByRole("button", { name: /start interview/i }),
    ).toBeNull();
  });

  it.each([
    "Family Medicine",
    "Pediatrics",
    "Pediatric Neurology (Child Neurology)",
    "Psychiatry",
    "Physical Medicine and Rehabilitation (PM&R)",
  ])("shows %s as unavailable and cannot select it", (name) => {
    mount();
    fireEvent.click(screen.getByText("More specialties (coming soon)"));
    const unavailable = screen.getByRole<HTMLInputElement>("radio", {
      name: (accessibleName) => accessibleName.startsWith(name),
    });
    expect(unavailable.disabled).toBe(true);
    const label = unavailable.closest("label");
    expect(label?.textContent).toContain("Coming soon");
    fireEvent.click(label!);
    expect(unavailable.checked).toBe(false);
    expect(radio(/^Internal Medicine/).checked).toBe(true);
  });

  it("discloses future specialties without hiding the selectable preview choices", () => {
    mount();
    const disclosure = screen.getByText("More specialties (coming soon)");
    const details = disclosure.closest("details")!;
    expect(details.open).toBe(false);
    expect(radio(/^Internal Medicine/).disabled).toBe(false);
    expect(radio(/^General Surgery/).disabled).toBe(false);
    fireEvent.click(disclosure);
    expect(details.open).toBe(true);
    expect(radio(/^Physical Medicine/).disabled).toBe(true);
    fireEvent.click(disclosure);
    expect(details.open).toBe(false);
  });

  it("jumps to completed panels without losing choices or bypassing forward validation", () => {
    mount();
    expect(screen.queryByRole("button", { name: "Edit format" })).toBeNull();
    fireEvent.click(radio(/^General Surgery/));
    format();
    fireEvent.click(radio("30 minutes"));
    personalise();
    fireEvent.click(screen.getByRole("button", { name: "Edit background" }));
    expect(document.activeElement).toBe(
      screen.getByRole("heading", { name: "Choose your interview context" }),
    );
    expect(radio(/^General Surgery/).checked).toBe(true);
    format();
    expect(radio("30 minutes").checked).toBe(true);
    for (const name of styles) fireEvent.click(style(name));
    fireEvent.click(screen.getByRole("button", { name: "Edit background" }));
    format();
    fireEvent.click(
      screen.getByRole("button", { name: "Add optional details" }),
    );
    expect(screen.getByRole("alert").textContent).toMatch(/at least one/);
    expect(document.activeElement).toBe(style(styles[0]));
    expect(
      screen.queryByRole("button", { name: "Preview my setup" }),
    ).toBeNull();
  });

  it("requires at least one style and connects readable validation to the controls", () => {
    mount();
    format();
    for (const name of styles) fireEvent.click(style(name));
    expect(screen.getByText("0 selected")).toBeTruthy();
    fireEvent.click(
      screen.getByRole("button", { name: "Add optional details" }),
    );
    const error = screen.getByRole("alert");
    expect(error.textContent).toMatch(/at least one/i);
    expect(document.activeElement).toBe(style(styles[0]));
    expect(
      style(styles[0]).getAttribute("aria-describedby")?.split(" "),
    ).toContain(error.id);
    expect(screen.queryByText("Your setup preview is ready.")).toBeNull();
    fireEvent.click(style(styles[1]));
    expect(style(styles[1]).checked).toBe(true);
    expect(screen.getByText("1 selected")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
    personalise();
    fireEvent.click(screen.getByRole("button", { name: "Preview my setup" }));
    expect(screen.getByRole("status").textContent).toContain(
      "Your setup preview is ready.",
    );
  });

  it.each([1, 2, 3, 4, 5])(
    "allows confidence %s and lets the student leave it unanswered again",
    (value) => {
      mount();
      personalise();
      const confidence = screen.getByRole("group", {
        name: /How confident do you feel/,
      });
      const choice = within(confidence).getByRole<HTMLInputElement>("radio", {
        name: String(value),
      });
      fireEvent.click(choice);
      expect(choice.checked).toBe(true);
      expect(
        within(confidence)
          .getAllByRole<HTMLInputElement>("radio")
          .filter((item) => item.checked),
      ).toEqual([choice]);
      fireEvent.click(screen.getByRole("button", { name: "Leave unanswered" }));
      expect(
        within(confidence)
          .getAllByRole<HTMLInputElement>("radio")
          .every((item) => !item.checked),
      ).toBe(true);
      fireEvent.click(screen.getByRole("button", { name: "Preview my setup" }));
      expect(screen.queryByRole("alert")).toBeNull();
      expect(screen.getByRole("status").textContent).toContain(
        "Your setup preview is ready.",
      );
    },
  );

  it("discards choices on unmount rather than restoring persisted configuration", () => {
    const first = mount();
    fireEvent.click(radio(/^General Surgery/));
    format();
    fireEvent.click(radio("30 minutes"));
    fireEvent.click(style(styles[0]));
    personalise();
    const confidence = screen.getByRole("group", {
      name: /How confident do you feel/,
    });
    fireEvent.click(within(confidence).getByRole("radio", { name: /^5\b/ }));
    first.unmount();
    mount();
    expect(radio(/^Internal Medicine/).checked).toBe(true);
    format();
    expect(radio("15 minutes").checked).toBe(true);
    expect(style(styles[0]).checked).toBe(true);
    personalise();
    expect(
      within(screen.getByRole("group", { name: /How confident do you feel/ }))
        .getAllByRole<HTMLInputElement>("radio")
        .every((choice) => !choice.checked),
    ).toBe(true);
  });

  it("keeps changes and submission out of network, browser storage and logs", () => {
    const fetch = vi.spyOn(globalThis, "fetch");
    const storage = vi.spyOn(Storage.prototype, "setItem");
    const log = vi.spyOn(console, "log");
    try {
      mount();
      fireEvent.click(radio(/^General Surgery/));
      format();
      fireEvent.click(radio("30 minutes"));
      fireEvent.click(style(styles[0]));
      personalise();
      fireEvent.click(screen.getByRole("button", { name: "Preview my setup" }));
      expect(screen.getByRole("status").textContent).toContain(
        "Your setup preview is ready.",
      );
      expect(fetch).not.toHaveBeenCalled();
      expect(storage).not.toHaveBeenCalled();
      expect(log).not.toHaveBeenCalled();
    } finally {
      fetch.mockRestore();
      storage.mockRestore();
      log.mockRestore();
    }
  });
});
