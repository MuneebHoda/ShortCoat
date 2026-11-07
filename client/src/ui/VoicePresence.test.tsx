import {
  act,
  cleanup,
  render,
  waitFor,
  screen,
  fireEvent,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { VoicePresence } from "./VoicePresence";
import { MotionProvider, MotionToggle } from "./Motion";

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
    inView(true);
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

  it("uses the newest target notification in an intersection batch, with last-entry ties", () => {
    const { container } = render(<VoicePresence activity="speaking" />);
    const presence = container.firstElementChild!;
    const batch = (entries: IntersectionObserverEntry[]) =>
      act(() => intersection(entries, {} as IntersectionObserver));
    batch([
      { target, isIntersecting: true, time: 10 },
      { target, isIntersecting: false, time: 20 },
    ] as IntersectionObserverEntry[]);
    expect(presence.getAttribute("data-motion")).toBe("paused");
    batch([
      { target, isIntersecting: false, time: 40 },
      { target, isIntersecting: true, time: 30 },
    ] as IntersectionObserverEntry[]);
    expect(presence.getAttribute("data-motion")).toBe("paused");
    batch([
      { target, isIntersecting: false, time: 50 },
      { target, isIntersecting: true, time: 50 },
      { target: document.body, isIntersecting: false, time: 60 },
    ] as IntersectionObserverEntry[]);
    expect(presence.getAttribute("data-motion")).toBe("running");
    batch([
      { target, isIntersecting: true },
      { target, isIntersecting: false },
    ] as IntersectionObserverEntry[]);
    expect(presence.getAttribute("data-motion")).toBe("paused");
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

const create = vi.hoisted(() => vi.fn());
vi.mock("./sculpture", () => ({ createSculpture: create }));

// Exercise the real React ownership around a synthetic GPU adapter.
describe("lazy sculpture ownership", () => {
  let adapter: {
    update: ReturnType<typeof vi.fn>;
    orient: ReturnType<typeof vi.fn>;
    point: ReturnType<typeof vi.fn>;
    ripple: ReturnType<typeof vi.fn>;
    reset: ReturnType<typeof vi.fn>;
    dispose: ReturnType<typeof vi.fn>;
  };
  beforeEach(() => {
    vi.stubGlobal("WebGL2RenderingContext", class {});
    adapter = {
      update: vi.fn(),
      orient: vi.fn(),
      point: vi.fn(),
      ripple: vi.fn(),
      reset: vi.fn(),
      dispose: vi.fn(),
    };
    create.mockReset().mockReturnValue(adapter);
  });
  it("keeps SVG until a first frame, passes only primitive presentation state, and disposes", async () => {
    const view = render(<VoicePresence ambient interactive accent={2} />);
    inView(true);
    await waitFor(() => expect(create).toHaveBeenCalledOnce());
    expect(
      view.container.firstElementChild?.getAttribute("data-renderer"),
    ).toBe("loading");
    expect(view.container.querySelector(".sculpture-fallback")).not.toBeNull();
    expect(adapter.update).toHaveBeenLastCalledWith({
      active: true,
      moving: true,
      activity: "idle",
      accent: 2,
    });
    act(() => create.mock.calls[0][2]());
    expect(
      view.container.firstElementChild?.getAttribute("data-renderer"),
    ).toBe("ready");
    fireEvent.click(screen.getByRole("button", { name: "Rotate sculpture" }));
    expect(adapter.orient).toHaveBeenLastCalledWith(Math.PI / 4, 0);
    fireEvent.click(screen.getByRole("button", { name: "Ripple sculpture" }));
    expect(adapter.ripple).toHaveBeenCalledOnce();
    fireEvent.click(screen.getByRole("button", { name: "Reset sculpture" }));
    expect(adapter.reset).toHaveBeenCalledOnce();
    inView(false);
    expect(adapter.update).toHaveBeenLastCalledWith({
      active: false,
      moving: false,
      activity: "idle",
      accent: 2,
    });
    view.unmount();
    expect(adapter.dispose).toHaveBeenCalledOnce();
    act(() => {
      create.mock.calls[0][1]();
      create.mock.calls[0][2]();
    });
    expect(document.querySelector("canvas")).toBeNull();
  });
  it("disposes on motion off, retains a static rotated SVG and allocates one fresh canvas on enable", async () => {
    render(
      <MotionProvider>
        <MotionToggle />
        <VoicePresence interactive ambient />
      </MotionProvider>,
    );
    inView(true);
    await waitFor(() => expect(create).toHaveBeenCalledOnce());
    act(() => create.mock.calls[0][2]());
    fireEvent.click(screen.getByRole("switch", { name: "Motion" }));
    expect(adapter.dispose).toHaveBeenCalledOnce();
    expect(document.querySelector("canvas")).toBeNull();
    expect(
      screen.getByRole<HTMLButtonElement>("button", {
        name: "Ripple sculpture",
      }).disabled,
    ).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Rotate sculpture" }));
    expect(
      document.querySelector(".voice-presence")?.getAttribute("style"),
    ).toContain(`${Math.PI / 4}rad`);
    fireEvent.click(screen.getByRole("switch", { name: "Motion" }));
    await waitFor(() => expect(create).toHaveBeenCalledTimes(2));
    expect(
      document.querySelector(".voice-presence")?.getAttribute("data-renderer"),
    ).toBe("loading");
    expect(document.querySelectorAll("canvas")).toHaveLength(1);
  });
  it("uses static access identity without importing or allocating a renderer", async () => {
    render(<VoicePresence variant="static" />);
    await act(async () => {});
    expect(create).not.toHaveBeenCalled();
    expect(document.querySelector("canvas")).toBeNull();
  });
  it("does not initialize a renderer while offscreen", async () => {
    render(<VoicePresence ambient />);
    await act(async () => {});
    expect(create).not.toHaveBeenCalled();
  });
  it("does not initialize a renderer after an immediate unmount", async () => {
    const view = render(<VoicePresence />);
    view.unmount();
    await act(async () => {});
    expect(create).not.toHaveBeenCalled();
  });
  it("remains usable with an unavailable renderer, without exposing its error", async () => {
    create.mockImplementation(() => {
      throw new Error("synthetic driver detail");
    });
    const view = render(<VoicePresence interactive />);
    inView(true);
    await waitFor(() =>
      expect(
        view.container.firstElementChild?.getAttribute("data-renderer"),
      ).toBe("fallback"),
    );
    expect(view.container.textContent).not.toContain("synthetic driver detail");
    expect(view.container.querySelector("canvas")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Rotate sculpture" }));
    fireEvent.click(screen.getByRole("button", { name: "Reset sculpture" }));
    expect(
      view.container.firstElementChild?.getAttribute("data-rotation"),
    ).toBe("0");
  });
});
