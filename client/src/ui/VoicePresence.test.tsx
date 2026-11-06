import { act, cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { VoicePresence } from "./VoicePresence";

let intersection: IntersectionObserverCallback;
let target: Element;
const disconnect = vi.fn();

beforeEach(() => {
  disconnect.mockClear();
  vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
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
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function inView(value: boolean) {
  act(() =>
    intersection(
      [{ target, isIntersecting: value } as IntersectionObserverEntry],
      {} as IntersectionObserver,
    ),
  );
}

describe("abstract voice presence", () => {
  it("is decorative and idle by default, with no level or capture interface", () => {
    const { container } = render(<VoicePresence className="custom-presence" />);
    const presence = container.firstElementChild!;
    expect(presence.getAttribute("aria-hidden")).toBe("true");
    expect(presence.classList.contains("custom-presence")).toBe(true);
    expect(presence.getAttribute("data-activity")).toBe("idle");
    expect(presence.getAttribute("data-motion")).toBe("paused");
    expect(container.querySelector("audio,video,canvas,input")).toBeNull();
    expect(
      container.querySelector("[role=meter],[role=progressbar]"),
    ).toBeNull();
  });

  it("responds to activity and remains still in paused and terminal states", () => {
    const { container, rerender } = render(
      <VoicePresence activity="speaking" />,
    );
    const presence = container.firstElementChild!;
    expect(presence.getAttribute("data-motion")).toBe("running");
    for (const activity of [
      "listening",
      "thinking",
      "connecting",
      "reconnecting",
    ] as const) {
      rerender(<VoicePresence activity={activity} />);
      expect(presence.getAttribute("data-activity")).toBe(activity);
      expect(presence.getAttribute("data-motion")).toBe("running");
    }
    for (const activity of ["paused", "ended", "idle"] as const) {
      rerender(<VoicePresence activity={activity} />);
      expect(presence.getAttribute("data-motion")).toBe("paused");
    }
  });

  it("stops decorative movement when hidden or offscreen", () => {
    const { container } = render(<VoicePresence activity="speaking" />);
    const presence = container.firstElementChild!;
    inView(false);
    expect(presence.getAttribute("data-motion")).toBe("paused");
    inView(true);
    expect(presence.getAttribute("data-motion")).toBe("running");
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    act(() => document.dispatchEvent(new Event("visibilitychange")));
    expect(presence.getAttribute("data-motion")).toBe("paused");
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
    act(() => document.dispatchEvent(new Event("visibilitychange")));
    expect(presence.getAttribute("data-motion")).toBe("running");
  });

  it("disconnects observers/listeners and ignores queued callbacks on unmount", () => {
    const remove = vi.spyOn(document, "removeEventListener");
    const { unmount } = render(<VoicePresence activity="listening" />);
    unmount();
    expect(disconnect).toHaveBeenCalledOnce();
    expect(remove).toHaveBeenCalledWith(
      "visibilitychange",
      expect.any(Function),
    );
    inView(false);
  });

  it("does not require optional observation APIs", () => {
    vi.stubGlobal("IntersectionObserver", undefined);
    const { container } = render(<VoicePresence activity="paused" />);
    expect(container.firstElementChild?.getAttribute("data-motion")).toBe(
      "paused",
    );
  });
});
