import { act, fireEvent, render, screen } from "@testing-library/react";
import { createRef } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  DeviceTests,
  type DeviceTestEnvironment,
  type DeviceTestsHandle,
} from "./DeviceTests";

afterEach(() => vi.useRealTimers());

function fakes(options: { loud?: boolean; phone?: boolean } = {}) {
  const oscillator = {
    frequency: { value: 0 },
    connect: vi.fn(),
    start: vi.fn(),
    stop: vi.fn(),
    onended: null as null | (() => void),
  };
  const contexts: { close: ReturnType<typeof vi.fn> }[] = [];
  const track = { stop: vi.fn() };
  const stream = { getTracks: () => [track] } as unknown as MediaStream;
  const getUserMedia = vi.fn().mockResolvedValue(stream);
  const environment: DeviceTestEnvironment = {
    audioContext: () => {
      const context = {
        createOscillator: () => oscillator,
        createGain: () => ({ gain: { value: 0 }, connect: vi.fn() }),
        createAnalyser: () => ({
          fftSize: 0,
          getByteTimeDomainData: (samples: Uint8Array) =>
            samples.fill(options.loud ? 200 : 128),
        }),
        createMediaStreamSource: () => ({ connect: vi.fn() }),
        close: vi.fn().mockResolvedValue(undefined),
        destination: {},
        currentTime: 0,
      };
      contexts.push(context);
      return context as unknown as ReturnType<
        DeviceTestEnvironment["audioContext"]
      >;
    },
    getUserMedia,
    phone: () => options.phone ?? false,
  };
  return { environment, oscillator, contexts, track, getUserMedia };
}

describe("device tests", () => {
  it("plays a short local tone and closes its audio context", () => {
    const { environment, oscillator, contexts } = fakes();
    render(<DeviceTests environment={environment} />);
    fireEvent.click(screen.getByRole("button", { name: "Play a test sound" }));
    expect(oscillator.start).toHaveBeenCalledTimes(1);
    expect(oscillator.stop).toHaveBeenCalledWith(0.6);
    expect(screen.getByText("Playing a short tone…")).toBeTruthy();
    act(() => oscillator.onended?.());
    expect(contexts[0]!.close).toHaveBeenCalledTimes(1);
    expect(screen.getByText(/Did you hear a short tone/)).toBeTruthy();
  });

  it("asks for audio only and stops the microphone after 10 seconds", async () => {
    vi.useFakeTimers();
    const { environment, track, getUserMedia, contexts } = fakes({
      loud: true,
    });
    render(<DeviceTests environment={environment} />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Test microphone" }));
    });
    expect(getUserMedia).toHaveBeenCalledWith({ audio: true, video: false });
    expect(
      screen.getByText("Say a few words. Nothing is recorded or sent."),
    ).toBeTruthy();
    act(() => vi.advanceTimersByTime(9_900));
    expect(track.stop).not.toHaveBeenCalled();
    expect(
      screen.getByRole("meter", { name: "Microphone level" }),
    ).toBeTruthy();
    act(() => vi.advanceTimersByTime(200));
    expect(track.stop).toHaveBeenCalledTimes(1);
    expect(contexts[0]!.close).toHaveBeenCalledTimes(1);
    expect(screen.getByText("We could hear you.")).toBeTruthy();
    expect(screen.queryByRole("meter")).toBeNull();
  });

  it("stops on request and reports silence honestly", async () => {
    vi.useFakeTimers();
    const { environment, track } = fakes();
    render(<DeviceTests environment={environment} />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Test microphone" }));
    });
    act(() => vi.advanceTimersByTime(500));
    fireEvent.click(
      screen.getByRole("button", { name: "Stop microphone test" }),
    );
    expect(track.stop).toHaveBeenCalledTimes(1);
    expect(
      screen.getByText(
        "We could not hear you. Check your microphone, or type your answers instead.",
      ),
    ).toBeTruthy();
  });

  it("releases the microphone when the device check is left", async () => {
    const { environment, track } = fakes();
    const view = render(<DeviceTests environment={environment} />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Test microphone" }));
    });
    view.unmount();
    expect(track.stop).toHaveBeenCalledTimes(1);
  });

  it.each(["stop", "join", "unmount"])(
    "releases a late local microphone permission after %s",
    async (action) => {
      const { environment, getUserMedia, contexts, track } = fakes();
      let grant!: (stream: MediaStream) => void;
      getUserMedia.mockImplementation(
        () =>
          new Promise<MediaStream>((resolve) => {
            grant = resolve;
          }),
      );
      const testRef = createRef<DeviceTestsHandle>();
      const view = render(
        <DeviceTests environment={environment} testRef={testRef} />,
      );
      fireEvent.click(screen.getByRole("button", { name: "Test microphone" }));
      expect(
        screen.getByText("Waiting for microphone permission."),
      ).toBeTruthy();
      expect(screen.queryByRole("meter")).toBeNull();
      if (action === "unmount") view.unmount();
      else if (action === "join") act(() => testRef.current?.stop());
      else
        fireEvent.click(
          screen.getByRole("button", { name: "Stop microphone test" }),
        );
      await act(async () =>
        grant({ getTracks: () => [track] } as unknown as MediaStream),
      );
      expect(track.stop).toHaveBeenCalledTimes(1);
      expect(contexts).toHaveLength(0);
      expect(screen.queryByRole("meter")).toBeNull();
    },
  );

  it("explains a refused microphone without retrying on its own", async () => {
    const { environment, getUserMedia } = fakes();
    getUserMedia.mockRejectedValue(
      new DOMException("SYNTHETIC", "NotAllowedError"),
    );
    render(<DeviceTests environment={environment} />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Test microphone" }));
    });
    expect(
      screen.getByText(
        "Microphone access was not available. You can type your answers.",
      ),
    ).toBeTruthy();
    expect(getUserMedia).toHaveBeenCalledTimes(1);
    expect(document.body.textContent).not.toContain("SYNTHETIC");
  });

  it("shows phone tips only on a touch device", () => {
    const desktop = render(<DeviceTests environment={fakes().environment} />);
    expect(screen.queryByText(/On a phone/)).toBeNull();
    desktop.unmount();
    render(<DeviceTests environment={fakes({ phone: true }).environment} />);
    expect(
      screen.getByText(/On a phone: use earphones and Wi-Fi/),
    ).toBeTruthy();
  });
});
