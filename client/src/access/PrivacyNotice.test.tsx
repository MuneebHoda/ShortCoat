import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PrivacyNoticeView } from "./PrivacyNotice";
import { NOTICE_MARKDOWN } from "./privacy-notice";

afterEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});

function view(
  state: Parameters<typeof PrivacyNoticeView>[0]["state"],
  onAcknowledge = vi.fn().mockResolvedValue(true),
) {
  const onContinue = vi.fn();
  render(
    <PrivacyNoticeView
      state={state}
      onAcknowledge={onAcknowledge}
      onContinue={onContinue}
      signIn={<a href="/sign-in">Sign in to continue</a>}
      account={<p>SYNTHETIC account status</p>}
    />,
  );
  return { onAcknowledge, onContinue };
}

const box = () =>
  screen.getByRole<HTMLInputElement>("checkbox", {
    name: "I understand how ShortCoat handles my information.",
  });
const submit = () =>
  screen.getByRole<HTMLButtonElement>("button", { name: "Continue to setup" });

describe("privacy notice view", () => {
  it("shows every approved line of the notice", () => {
    view("required");
    const text = document.body.textContent ?? "";
    for (const line of NOTICE_MARKDOWN.split("\n")) {
      const words = line
        .replace(/^(- |☐ )/, "")
        .replace(/\*\*/g, "")
        .trim();
      if (words) expect(text).toContain(words);
    }
    expect(
      screen.getByRole("heading", {
        level: 1,
        name: "Before you start: how ShortCoat handles your information",
      }),
    ).toBeTruthy();
    expect(screen.getByText("SYNTHETIC account status")).toBeTruthy();
  });

  it("saves nothing until the box is ticked, then continues once saved", async () => {
    const { onAcknowledge, onContinue } = view("required");
    expect(box().checked).toBe(false);
    expect(submit().disabled).toBe(true);
    fireEvent.submit(submit().closest("form")!);
    expect(onAcknowledge).not.toHaveBeenCalled();
    fireEvent.click(box());
    await act(async () => {
      fireEvent.click(submit());
    });
    expect(onAcknowledge).toHaveBeenCalledTimes(1);
    expect(onContinue).toHaveBeenCalledTimes(1);
    // The browser keeps no copy: the server is the only record.
    expect(localStorage.length + sessionStorage.length).toBe(0);
  });

  it("stays on the notice and says so when saving fails", async () => {
    const { onContinue } = view("required", vi.fn().mockResolvedValue(false));
    fireEvent.click(box());
    await act(async () => {
      fireEvent.click(submit());
    });
    expect(screen.getByRole("alert").textContent).toBe(
      "Your acknowledgement could not be saved. Please try again.",
    );
    expect(onContinue).not.toHaveBeenCalled();
    expect(submit().disabled).toBe(false);
  });

  it("offers sign-in when signed out and no checkbox", () => {
    view("signed-out");
    expect(
      screen.getByRole("link", { name: "Sign in to continue" }),
    ).toBeTruthy();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("lets an acknowledged student continue without asking again", () => {
    const { onAcknowledge, onContinue } = view("acknowledged");
    expect(screen.queryByRole("checkbox")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Continue to setup/ }));
    expect(onContinue).toHaveBeenCalledTimes(1);
    expect(onAcknowledge).not.toHaveBeenCalled();
  });

  it.each([
    ["loading", "Checking your privacy acknowledgement…"],
    [
      "error",
      "We could not check your privacy acknowledgement. Please try again.",
    ],
  ] as const)("shows %s without a way to skip the notice", (state, message) => {
    view(state);
    expect(document.body.textContent).toContain(message);
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });
});
