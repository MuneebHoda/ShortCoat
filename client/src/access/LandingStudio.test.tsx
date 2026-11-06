import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LandingStudio } from "./LandingStudio";

let reduced = false;
let motionChange: ((event: MediaQueryListEvent) => void) | undefined;
let intersection: IntersectionObserverCallback | undefined;
let target: Element | undefined;
const disconnect = vi.fn();
const removeMotion = vi.fn();

beforeEach(() => {
  vi.useFakeTimers();
  reduced = false;
  motionChange = undefined;
  intersection = undefined;
  target = undefined;
  disconnect.mockClear();
  removeMotion.mockClear();
  vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
  vi.stubGlobal(
    "matchMedia",
    vi.fn(() => ({
      matches: reduced,
      media: "(prefers-reduced-motion: reduce)",
      addEventListener: (
        _name: string,
        callback: (event: MediaQueryListEvent) => void,
      ) => {
        motionChange = callback;
      },
      removeEventListener: removeMotion,
    })),
  );
  vi.stubGlobal(
    "IntersectionObserver",
    class {
      constructor(callback: IntersectionObserverCallback) {
        intersection = callback;
      }
      observe(element: Element) {
        target = element;
      }
      disconnect = disconnect;
    },
  );
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function studio() {
  return render(<LandingStudio personaName="Dr. Morgan" />);
}
function click(name: string) {
  fireEvent.click(screen.getByRole("button", { name }));
}
function frame() {
  act(() => vi.advanceTimersByTime(4000));
}
function scene(name: string) {
  expect(screen.getByRole("heading", { level: 3 }).textContent).toBe(name);
}
function inView(value: boolean) {
  act(() =>
    intersection?.(
      [{ target, isIntersecting: value } as IntersectionObserverEntry],
      {} as IntersectionObserver,
    ),
  );
}

describe("public illustrative interview studio", () => {
  it("starts as an honest static sample with native style and scene controls", () => {
    studio();
    scene("Prompt");
    expect(screen.getByText("AI Interviewer")).toBeTruthy();
    expect(
      screen.getByText(
        /Fictional sample, not faculty questions or an assessment/,
      ),
    ).toBeTruthy();
    expect(screen.getByText(/Synthetic · 12-second sample/)).toBeTruthy();
    expect(screen.getByText(/No sound, recording or live AI/)).toBeTruthy();
    expect(
      document.querySelector("#interview-sample")?.getAttribute("tabindex"),
    ).toBe("-1");
    const modes = within(
      screen.getByRole("group", { name: "Sample interview style" }),
    );
    expect(modes.getAllByRole("button")).toHaveLength(3);
    expect(
      modes
        .getByRole("button", { name: "Traditional" })
        .getAttribute("aria-pressed"),
    ).toBe("true");
    expect(
      screen.getByRole<HTMLButtonElement>("button", {
        name: "Back",
      }).disabled,
    ).toBe(true);
    expect(vi.getTimerCount()).toBe(0);
    expect(
      document.querySelector("input,textarea,audio,video,canvas"),
    ).toBeNull();
  });

  it("selects each style, resets to Prompt and exposes the selected mode without auto-playing", () => {
    studio();
    for (const name of ["Behavioral", "Situational/Ethics", "Traditional"]) {
      click("Next");
      click(name);
      scene("Prompt");
      expect(
        screen.getByRole("button", { name }).getAttribute("aria-pressed"),
      ).toBe("true");
      expect(screen.getByRole("status").textContent).toContain(name);
      expect(vi.getTimerCount()).toBe(0);
    }
  });

  it("supports direct and sequential manual scenes, bounded at either end", () => {
    studio();
    click("Next");
    scene("Example response");
    click("Next");
    scene("Reflection");
    expect(
      screen.getByText("Illustrative coaching · not an assessment"),
    ).toBeTruthy();
    expect(
      screen.getByRole<HTMLButtonElement>("button", {
        name: "Next",
      }).disabled,
    ).toBe(true);
    click("Back");
    scene("Example response");
    click("Prompt");
    scene("Prompt");
    expect(
      screen
        .getByRole("button", { name: "Prompt" })
        .getAttribute("aria-current"),
    ).toBe("step");
    expect(vi.getTimerCount()).toBe(0);
  });

  it("plays exactly three four-second scenes and stops without looping", () => {
    studio();
    click("Play preview");
    frame();
    scene("Example response");
    frame();
    scene("Reflection");
    frame();
    scene("Reflection");
    expect(screen.getByRole("status").textContent).toContain(
      "Preview complete.",
    );
    expect(screen.queryByRole("button", { name: "Pause preview" })).toBeNull();
    expect(vi.getTimerCount()).toBe(0);
    act(() => vi.advanceTimersByTime(12000));
    scene("Reflection");
  });

  it("pauses, keeps the current scene and resumes on explicit play", () => {
    studio();
    click("Play preview");
    frame();
    click("Pause preview");
    act(() => vi.advanceTimersByTime(12000));
    scene("Example response");
    expect(vi.getTimerCount()).toBe(0);
    click("Play preview");
    frame();
    scene("Reflection");
  });

  it("replay replaces a running timer even on the first scene", () => {
    studio();
    click("Play preview");
    act(() => vi.advanceTimersByTime(3000));
    click("Replay preview");
    act(() => vi.advanceTimersByTime(1000));
    scene("Prompt");
    act(() => vi.advanceTimersByTime(3000));
    scene("Example response");
    expect(vi.getTimerCount()).toBe(1);
  });

  it("rapid style, scene and playback changes leave only the latest explicit action active", () => {
    studio();
    click("Play preview");
    click("Behavioral");
    expect(vi.getTimerCount()).toBe(0);
    click("Play preview");
    click("Next");
    expect(vi.getTimerCount()).toBe(0);
    scene("Example response");
    click("Replay preview");
    click("Pause preview");
    click("Reflection");
    act(() => vi.advanceTimersByTime(20000));
    scene("Reflection");
    expect(screen.getByRole("status").textContent).toContain("Behavioral");
  });

  it("ignores an already queued timeout after replay replaces its run", () => {
    const timers = vi.spyOn(window, "setTimeout");
    studio();
    click("Play preview");
    const previous = timers.mock.calls.at(-1)?.[0];
    click("Replay preview");
    if (typeof previous !== "function")
      throw new Error("Expected synthetic timer callback.");
    act(() => previous());
    scene("Prompt");
    frame();
    scene("Example response");
  });

  it("pauses when the page is hidden and does not restart on return", () => {
    studio();
    click("Play preview");
    frame();
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    act(() => document.dispatchEvent(new Event("visibilitychange")));
    expect(vi.getTimerCount()).toBe(0);
    expect(
      screen.getByRole<HTMLButtonElement>("button", { name: "Play preview" })
        .disabled,
    ).toBe(true);
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
    act(() => document.dispatchEvent(new Event("visibilitychange")));
    act(() => vi.advanceTimersByTime(12000));
    scene("Example response");
    expect(
      screen.getByRole<HTMLButtonElement>("button", { name: "Play preview" })
        .disabled,
    ).toBe(false);
  });

  it("pauses offscreen and only resumes through explicit play after returning", () => {
    studio();
    click("Play preview");
    inView(false);
    expect(vi.getTimerCount()).toBe(0);
    expect(
      screen.getByRole<HTMLButtonElement>("button", { name: "Play preview" })
        .disabled,
    ).toBe(true);
    inView(true);
    expect(vi.getTimerCount()).toBe(0);
    click("Play preview");
    frame();
    scene("Example response");
  });

  it("keeps all manual scenes usable with reduced motion and no playback timer", () => {
    reduced = true;
    studio();
    expect(
      screen.getByRole<HTMLButtonElement>("button", { name: "Play preview" })
        .disabled,
    ).toBe(true);
    click("Next");
    scene("Example response");
    click("Next");
    scene("Reflection");
    click("Replay preview");
    scene("Prompt");
    expect(screen.getByText(/Reduced motion is on/)).toBeTruthy();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("stops playback when motion preferences change and preserves manual control", () => {
    studio();
    click("Play preview");
    frame();
    act(() => motionChange?.({ matches: true } as MediaQueryListEvent));
    expect(vi.getTimerCount()).toBe(0);
    expect(
      screen.getByRole<HTMLButtonElement>("button", { name: "Play preview" })
        .disabled,
    ).toBe(true);
    click("Next");
    scene("Reflection");
    act(() => motionChange?.({ matches: false } as MediaQueryListEvent));
    expect(vi.getTimerCount()).toBe(0);
    expect(
      screen.getByRole<HTMLButtonElement>("button", { name: "Play preview" })
        .disabled,
    ).toBe(false);
  });

  it("cleans up timers, observer and listeners on unmount, including queued callbacks", () => {
    const timers = vi.spyOn(window, "setTimeout");
    const removeVisibility = vi.spyOn(document, "removeEventListener");
    const view = studio();
    click("Play preview");
    const queued = timers.mock.calls.at(-1)?.[0];
    const oldIntersection = intersection;
    const oldMotion = motionChange;
    view.unmount();
    expect(vi.getTimerCount()).toBe(0);
    // Both the playback region and decorative voice presence own an observer.
    expect(disconnect).toHaveBeenCalledTimes(2);
    expect(removeMotion).toHaveBeenCalledWith("change", expect.any(Function));
    expect(removeVisibility).toHaveBeenCalledWith(
      "visibilitychange",
      expect.any(Function),
    );
    act(() => {
      if (typeof queued === "function") queued();
      oldMotion?.({ matches: true } as MediaQueryListEvent);
      oldIntersection?.(
        [{ target, isIntersecting: false } as IntersectionObserverEntry],
        {} as IntersectionObserver,
      );
    });
    expect(vi.getTimerCount()).toBe(0);
  });

  it("works with manual controls when optional browser observation APIs are absent", () => {
    vi.stubGlobal("matchMedia", undefined);
    vi.stubGlobal("IntersectionObserver", undefined);
    studio();
    click("Next");
    scene("Example response");
    click("Play preview");
    frame();
    scene("Reflection");
  });

  it("never requests media, network, persistence or analytics for preview interaction", () => {
    const fetcher = vi.fn();
    vi.stubGlobal("fetch", fetcher);
    const storage = vi.spyOn(Storage.prototype, "setItem");
    const idb = vi.fn();
    vi.stubGlobal("indexedDB", { open: idb });
    const capture = vi.fn();
    const beacon = vi.fn();
    vi.stubGlobal("navigator", {
      mediaDevices: { getUserMedia: capture },
      sendBeacon: beacon,
    });
    studio();
    click("Behavioral");
    click("Play preview");
    frame();
    click("Next");
    click("Replay preview");
    frame();
    expect(fetcher).not.toHaveBeenCalled();
    expect(storage).not.toHaveBeenCalled();
    expect(idb).not.toHaveBeenCalled();
    expect(capture).not.toHaveBeenCalled();
    expect(beacon).not.toHaveBeenCalled();
  });
});
