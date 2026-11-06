import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MotionProvider, MotionToggle } from "./Motion";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
it("respects changing system preferences without writing the application choice to storage", () => {
  const listeners = new Map<string, Set<() => void>>();
  const matches = new Set<string>();
  vi.stubGlobal("matchMedia", (query: string) => {
    if (!listeners.has(query)) listeners.set(query, new Set());
    return {
      get matches() {
        return matches.has(query);
      },
      addEventListener: (_: string, notify: () => void) =>
        listeners.get(query)!.add(notify),
      removeEventListener: (_: string, notify: () => void) =>
        listeners.get(query)!.delete(notify),
    };
  });
  const storage = vi.spyOn(Storage.prototype, "setItem");
  const view = render(
    <MotionProvider>
      <MotionToggle />
    </MotionProvider>,
  );
  const toggle = screen.getByRole<HTMLButtonElement>("switch", {
    name: "Motion",
  });
  expect(toggle.getAttribute("aria-checked")).toBe("true");
  for (const query of [
    "(prefers-reduced-motion: reduce)",
    "(forced-colors: active)",
  ]) {
    act(() => {
      matches.add(query);
      listeners.get(query)!.forEach((notify) => notify());
    });
    expect(toggle.disabled).toBe(true);
    expect(toggle.getAttribute("aria-checked")).toBe("false");
    act(() => {
      matches.delete(query);
      listeners.get(query)!.forEach((notify) => notify());
    });
    expect(toggle.disabled).toBe(false);
  }
  fireEvent.click(toggle);
  expect(toggle.getAttribute("aria-checked")).toBe("false");
  expect(storage).not.toHaveBeenCalled();
  view.unmount();
  expect([...listeners.values()].every((items) => items.size === 0)).toBe(true);
  render(
    <MotionProvider>
      <MotionToggle />
    </MotionProvider>,
  );
  expect(screen.getByRole("switch").getAttribute("aria-checked")).toBe("true");
});
