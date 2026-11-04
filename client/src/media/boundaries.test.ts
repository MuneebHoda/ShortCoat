import { afterEach, describe, expect, it, vi } from "vitest";

import { getMediaDevices, stopStream } from "./capture";
import { MediaError } from "./errors";
import { requireUserGesture } from "./gesture";

function syntheticTrustedClick(): Event {
  // Test-only proxy; browser tests use real trusted pointer/keyboard clicks.
  return new Proxy(new Event("click"), {
    get(target, key) {
      return key === "isTrusted" ? true : Reflect.get(target, key, target);
    },
  });
}

afterEach(() => vi.unstubAllGlobals());

describe("explicit permission request boundary", () => {
  it("rejects untrusted, unrelated and structurally forged events", () => {
    for (const event of [
      new Event("click"),
      new Event("change"),
      { isTrusted: true, type: "click" } as Event,
    ]) {
      expect(() => requireUserGesture(event)).toThrow(MediaError);
    }
  });

  it("accepts a trusted native click with active transient activation", () => {
    vi.stubGlobal("navigator", { userActivation: { isActive: true } });
    expect(() => requireUserGesture(syntheticTrustedClick())).not.toThrow();
  });

  it("rejects an inactive permission request without exposing content", () => {
    vi.stubGlobal("navigator", { userActivation: { isActive: false } });
    expect(() => requireUserGesture(syntheticTrustedClick())).toThrow(
      "user_gesture_required",
    );
  });

  it("supports a trusted click when transient activation API is absent", () => {
    vi.stubGlobal("navigator", {});
    expect(() => requireUserGesture(syntheticTrustedClick())).not.toThrow();
  });

  it("does not acquire media while resolving browser capability", () => {
    const getUserMedia = vi.fn();
    vi.stubGlobal("isSecureContext", true);
    vi.stubGlobal("navigator", { mediaDevices: { getUserMedia } });
    expect(getMediaDevices().getUserMedia).toBe(getUserMedia);
    expect(getUserMedia).not.toHaveBeenCalled();
  });

  it("fails safely without media support or a secure context", () => {
    vi.stubGlobal("navigator", {});
    expect(getMediaDevices).toThrow("media_unavailable");
    vi.stubGlobal("navigator", { mediaDevices: { getUserMedia: vi.fn() } });
    vi.stubGlobal("isSecureContext", false);
    expect(getMediaDevices).toThrow("media_unavailable");
  });
});

it("attempts every track stop even when one synthetic device fails", () => {
  const first = vi.fn(() => {
    throw new Error("SYNTHETIC_PRIVATE_DEVICE_CANARY");
  });
  const second = vi.fn();
  const stream = {
    getTracks: () => [{ stop: first }, { stop: second }],
  } as unknown as MediaStream;
  expect(stopStream(stream)).toBe(false);
  expect(first).toHaveBeenCalledOnce();
  expect(second).toHaveBeenCalledOnce();
});
