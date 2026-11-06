import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { createRef } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LandingStudio, type LandingStudioHandle } from "./LandingStudio";
import { MotionProvider, MotionToggle } from "../ui/Motion";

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
  const listeners = new Set<(event: MediaQueryListEvent) => void>();
  motionChange = (event) => {
    reduced = event.matches;
    for (const callback of listeners) callback(event);
  };
  vi.stubGlobal(
    "matchMedia",
    vi.fn((query: string) => ({
      get matches() {
        return query === "(prefers-reduced-motion: reduce)" && reduced;
      },
      media: query,
      addEventListener: (
        _name: string,
        callback: (event: MediaQueryListEvent) => void,
      ) => {
        if (query === "(prefers-reduced-motion: reduce)")
          listeners.add(callback);
      },
      removeEventListener: (
        name: string,
        callback: (event: MediaQueryListEvent) => void,
      ) => {
        removeMotion(name, callback);
        listeners.delete(callback);
      },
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

function studio({ visible = true }: { visible?: boolean } = {}) {
  const control = createRef<LandingStudioHandle>();
  const view = render(
    <MotionProvider>
      <MotionToggle />
      <LandingStudio personaName="Dr. Morgan" ref={control} />
    </MotionProvider>,
  );
  if (visible) inView(true);
  return { ...view, control };
}
function start(view: ReturnType<typeof studio>) {
  act(() => view.control.current?.startPreview());
  // JSDOM queues a zero-delay selection task when focus moves.
  act(() => vi.advanceTimersByTime(0));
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

  it("starts the selected style at Prompt through the explicit hero handle and focuses the sample", () => {
    const view = studio();
    const sample = screen.getByRole("region", { name: "Your practice room" });
    const scroll = vi.fn();
    sample.scrollIntoView = scroll;
    click("Behavioral");
    click("Reflection");
    start(view);
    scene("Prompt");
    expect(document.activeElement).toBe(sample);
    expect(scroll).toHaveBeenCalledWith({
      behavior: "smooth",
      block: "center",
    });
    expect(screen.getByRole("status").textContent).toContain("Behavioral");
    expect(screen.getByRole("button", { name: "Pause preview" })).toBeTruthy();
    expect(vi.getTimerCount()).toBe(1);
    frame();
    scene("Example response");
  });

  it("waits for visibility after an explicit offscreen start and never starts merely on arrival", () => {
    const view = studio({ visible: false });
    expect(vi.getTimerCount()).toBe(0);
    inView(true);
    expect(vi.getTimerCount()).toBe(0);
    inView(false);
    start(view);
    expect(screen.getByRole("status").textContent).toContain(
      "when the sample is visible",
    );
    act(() => vi.advanceTimersByTime(12000));
    scene("Prompt");
    expect(vi.getTimerCount()).toBe(0);
    inView(true);
    expect(vi.getTimerCount()).toBe(1);
    frame();
    scene("Example response");
    inView(false);
    inView(true);
    expect(vi.getTimerCount()).toBe(0);
  });

  it.each([
    {
      name: "chronological entries",
      entries: [
        { isIntersecting: false, time: 10 },
        { isIntersecting: true, time: 20 },
      ],
    },
    {
      name: "out-of-order entries",
      entries: [
        { isIntersecting: true, time: 20 },
        { isIntersecting: false, time: 10 },
      ],
    },
    {
      name: "equal timestamps",
      entries: [
        { isIntersecting: false, time: 20 },
        { isIntersecting: true, time: 20 },
      ],
    },
    {
      name: "untimed synthetic entries",
      entries: [{ isIntersecting: false }, { isIntersecting: true }],
    },
  ])(
    "starts a pending preview using the newest batched intersection: $name",
    ({ entries }) => {
      const view = studio({ visible: false });
      start(view);
      act(() =>
        intersection?.(
          entries.map(
            (entry) => ({ target, ...entry }) as IntersectionObserverEntry,
          ),
          {} as IntersectionObserver,
        ),
      );
      expect(
        screen.getByRole("button", { name: "Pause preview" }),
      ).toBeTruthy();
      expect(vi.getTimerCount()).toBe(1);
      frame();
      scene("Example response");
    },
  );

  it("pauses an active preview on the latest batched departure without later autoplay", () => {
    studio();
    click("Play preview");
    act(() =>
      intersection?.(
        [
          { target, isIntersecting: true, time: 10 },
          { target, isIntersecting: false, time: 20 },
        ] as IntersectionObserverEntry[],
        {} as IntersectionObserver,
      ),
    );
    expect(vi.getTimerCount()).toBe(0);
    expect(screen.queryByRole("button", { name: "Pause preview" })).toBeNull();
    inView(true);
    act(() => vi.advanceTimersByTime(12000));
    scene("Prompt");
    expect(vi.getTimerCount()).toBe(0);
  });

  it.each(["style", "manual scene", "page hidden", "reduced motion"])(
    "cancels an offscreen start on %s without later autoplay",
    (action) => {
      const view = studio({ visible: false });
      start(view);
      if (action === "style") click("Behavioral");
      else if (action === "manual scene") click("Reflection");
      else if (action === "page hidden") {
        vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
        act(() => document.dispatchEvent(new Event("visibilitychange")));
        vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
        act(() => document.dispatchEvent(new Event("visibilitychange")));
      } else {
        act(() => motionChange?.({ matches: true } as MediaQueryListEvent));
        act(() => motionChange?.({ matches: false } as MediaQueryListEvent));
      }
      inView(true);
      act(() => vi.advanceTimersByTime(12000));
      scene(action === "manual scene" ? "Reflection" : "Prompt");
      expect(vi.getTimerCount()).toBe(0);
      expect(
        screen.queryByRole("button", { name: "Pause preview" }),
      ).toBeNull();
    },
  );

  it("repeated explicit starts replace running and pending sequences with one fresh timer", () => {
    const view = studio();
    start(view);
    act(() => vi.advanceTimersByTime(3999));
    start(view);
    act(() => vi.advanceTimersByTime(1));
    scene("Prompt");
    expect(vi.getTimerCount()).toBe(1);
    inView(false);
    start(view);
    start(view);
    expect(vi.getTimerCount()).toBe(0);
    inView(true);
    act(() => vi.advanceTimersByTime(3999));
    scene("Prompt");
    act(() => vi.advanceTimersByTime(1));
    scene("Example response");
    expect(vi.getTimerCount()).toBe(1);
  });

  it("uses the hero handle as focus and manual navigation only with reduced motion", () => {
    reduced = true;
    const view = studio({ visible: false });
    const sample = screen.getByRole("region", { name: "Your practice room" });
    const scroll = vi.fn();
    sample.scrollIntoView = scroll;
    click("Reflection");
    start(view);
    scene("Prompt");
    expect(document.activeElement).toBe(sample);
    expect(scroll).toHaveBeenCalledWith({ behavior: "auto", block: "center" });
    act(() => motionChange?.({ matches: false } as MediaQueryListEvent));
    inView(true);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("cannot revive a pending start through stale handles or observer callbacks after unmount", () => {
    const view = studio({ visible: false });
    start(view);
    const handle = view.control.current;
    const observed = intersection;
    const element = target;
    view.unmount();
    act(() => vi.advanceTimersByTime(0));
    act(() => {
      handle?.startPreview();
      observed?.(
        [
          {
            target: element,
            isIntersecting: true,
          } as IntersectionObserverEntry,
        ],
        {} as IntersectionObserver,
      );
    });
    expect(vi.getTimerCount()).toBe(0);
    expect(view.control.current).toBeNull();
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

  it.each([true, false])(
    "turning motion off cancels %s-visible playback without resuming it when enabled",
    (visible) => {
      const view = studio({ visible });
      start(view);
      if (visible) frame();
      const expected = visible ? "Example response" : "Prompt";
      fireEvent.click(screen.getByRole("switch", { name: "Motion" }));
      expect(screen.getByText(/Motion is off/)).toBeTruthy();
      expect(vi.getTimerCount()).toBe(0);
      expect(
        screen.getByRole<HTMLButtonElement>("button", { name: "Play preview" })
          .disabled,
      ).toBe(true);
      scene(expected);
      start(view);
      scene("Prompt");
      fireEvent.click(screen.getByRole("switch", { name: "Motion" }));
      inView(true);
      act(() => vi.advanceTimersByTime(12000));
      scene("Prompt");
      expect(vi.getTimerCount()).toBe(0);
      expect(
        screen.queryByRole("button", { name: "Pause preview" }),
      ).toBeNull();
      click("Next");
      scene("Example response");
    },
  );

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
    const view = studio();
    click("Behavioral");
    click("Play preview");
    frame();
    click("Next");
    click("Replay preview");
    frame();
    start(view);
    frame();
    expect(fetcher).not.toHaveBeenCalled();
    expect(storage).not.toHaveBeenCalled();
    expect(idb).not.toHaveBeenCalled();
    expect(capture).not.toHaveBeenCalled();
    expect(beacon).not.toHaveBeenCalled();
  });
});
