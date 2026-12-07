import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createReportController } from "../report/controller";
import type { InterviewController, InterviewSnapshot } from "./controller";
import { DeviceCheckView, InterviewView } from "./views";

function fixture(patch: Partial<InterviewSnapshot> = {}) {
  let state: InterviewSnapshot = {
    stage: "active",
    status: {
      schemaVersion: 1,
      interviewId: "synthetic",
      sequence: 0,
      revision: 0,
      phase: "open",
      elapsedSec: 73,
      paused: false,
      muted: false,
      connected: true,
      activity: "listening",
      avatarMode: "none",
      reason: null,
    },
    caption: {
      id: "synthetic-caption",
      text: "A fictional practice question.",
      typed: false,
    },
    ownCaption: {
      id: "synthetic-answer",
      text: "A fictional answer.",
      typed: true,
    },
    pending: null,
    typedPending: false,
    audioReady: true,
    microphone: { status: "active", muted: false, error: null },
    error: null,
    notice: null,
    ...patch,
  };
  const listeners = new Set<() => void>();
  const controller: InterviewController = {
    snapshot: () => state,
    subscribe: (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    start: vi.fn().mockResolvedValue(true),
    enableSound: vi.fn().mockResolvedValue(undefined),
    enableMicrophone: vi.fn().mockResolvedValue(undefined),
    control: vi.fn().mockResolvedValue(undefined),
    sendAnswer: vi.fn().mockResolvedValue(true),
    dispose: vi.fn().mockResolvedValue(undefined),
  };
  const update = (next: Partial<InterviewSnapshot>) => {
    act(() => {
      state = { ...state, ...next };
      listeners.forEach((listener) => listener());
    });
  };
  return { controller, update, snapshot: () => state };
}

beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value: vi.fn(function (this: HTMLDialogElement) {
      this.open = true;
      this.querySelector<HTMLButtonElement>("button")?.focus();
    }),
  });
  Object.defineProperty(HTMLDialogElement.prototype, "close", {
    configurable: true,
    value: vi.fn(function (this: HTMLDialogElement) {
      this.open = false;
    }),
  });
});

describe("cinematic interview presentation", () => {
  it("keeps current captions, time and every labelled control without opening typing", () => {
    const { controller } = fixture();
    render(<InterviewView controller={controller} onBack={vi.fn()} />);
    const controls = screen.getByRole("group", { name: "Interview controls" });
    for (const name of [
      "Pause interview",
      "Mute microphone",
      "Captions",
      "Type your answer",
      "End interview",
    ]) {
      expect(within(controls).getByRole("button", { name })).toBeDefined();
    }
    expect(screen.getByLabelText("Elapsed interview time").textContent).toBe(
      "01:13",
    );
    expect(screen.getByText("A fictional practice question.")).toBeDefined();
    expect(screen.queryByText("A fictional answer.")).toBeNull();
    expect(
      screen.getByRole<HTMLInputElement>("checkbox", {
        name: "Dr. Morgan’s captions",
      }).checked,
    ).toBe(true);
    expect(
      screen.getByRole<HTMLInputElement>("checkbox", { name: "My captions" })
        .checked,
    ).toBe(false);
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.getByText("Listening to you")).toBeDefined();
  });

  it("opens typing on demand and retains a draft when hidden and reopened", async () => {
    const { controller } = fixture();
    render(<InterviewView controller={controller} onBack={vi.fn()} />);
    const type = screen.getByRole("button", { name: "Type your answer" });
    fireEvent.click(type);
    const input = screen.getByRole<HTMLTextAreaElement>("textbox", {
      name: "Type your answer",
    });
    expect(document.activeElement).toBe(input);
    fireEvent.input(input, { target: { value: "A synthetic unsent answer." } });
    fireEvent.click(screen.getByRole("button", { name: "Hide typing" }));
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(document.activeElement).toBe(type);
    fireEvent.click(type);
    expect(input.value).toBe("A synthetic unsent answer.");
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send answer" }));
    });
    expect(controller.sendAnswer).toHaveBeenCalledWith(
      "A synthetic unsent answer.",
    );
    expect(input.value).toBe("");
    expect(document.activeElement).toBe(input);
  });

  it("opens the same composer automatically for unavailable microphone and preserves recovery gesture", () => {
    const { controller, update } = fixture();
    render(<InterviewView controller={controller} onBack={vi.fn()} />);
    update({
      microphone: { status: "error", muted: false, error: "microphone_denied" },
    });
    expect(
      screen.getByRole("textbox", { name: "Type your answer" }),
    ).toBeDefined();
    expect(screen.queryByRole("button", { name: "Hide typing" })).toBeNull();
    expect(document.activeElement).toBe(
      screen.getByRole("textbox", { name: "Type your answer" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Enable microphone" }));
    expect(controller.enableMicrophone).toHaveBeenCalledWith(expect.any(Event));
    expect(controller.enableSound).not.toHaveBeenCalled();
    expect(screen.queryByText("Listening to you")).toBeNull();
  });

  it("recovers blocked playback without requesting a microphone or changing agent activity", () => {
    const { controller, snapshot, update } = fixture({
      audioReady: false,
      microphone: null,
    });
    render(<InterviewView controller={controller} onBack={vi.fn()} />);
    expect(screen.getByText("Ready for a typed answer")).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Enable sound" }));
    expect(controller.enableSound).toHaveBeenCalledOnce();
    expect(controller.enableMicrophone).not.toHaveBeenCalled();
    update({
      audioReady: true,
      status: { ...snapshot().status!, activity: "speaking" },
    });
    expect(screen.queryByRole("button", { name: "Enable sound" })).toBeNull();
    expect(screen.getByText("Dr. Morgan is speaking")).toBeDefined();
    expect(
      screen.getByRole("button", { name: "Enable microphone" }),
    ).toBeDefined();
  });

  it("keeps a typed draft while a pending microphone connects and reflects local mute", () => {
    const { controller, update } = fixture({
      microphone: { status: "requesting", muted: false, error: null },
    });
    render(<InterviewView controller={controller} onBack={vi.fn()} />);
    expect(screen.queryByText("Listening to you")).toBeNull();
    const field = screen.getByRole<HTMLTextAreaElement>("textbox", {
      name: "Type your answer",
    });
    fireEvent.input(field, { target: { value: "Synthetic draft." } });
    update({ microphone: { status: "active", muted: true, error: null } });
    expect(screen.getByRole<HTMLTextAreaElement>("textbox").value).toBe(
      "Synthetic draft.",
    );
    expect(screen.getByText("Microphone muted")).toBeDefined();
    expect(screen.queryByText("Listening to you")).toBeNull();
    update({ microphone: { status: "active", muted: false, error: null } });
    expect(screen.getByText("Listening to you")).toBeDefined();
  });

  it("does not open typing or request devices for simulated activity", () => {
    const { controller } = fixture({ microphone: null });
    render(
      <InterviewView controller={controller} onBack={vi.fn()} simulated />,
    );
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Enable microphone" }),
    ).toBeNull();
    expect(screen.getByText("Simulated · Listening to you")).toBeDefined();
    expect(controller.enableMicrophone).not.toHaveBeenCalled();
  });

  it("retains caption preferences while settings close and renders captions as text", () => {
    const { controller, update } = fixture();
    render(<InterviewView controller={controller} onBack={vi.fn()} />);
    fireEvent.click(screen.getByRole("checkbox", { name: "My captions" }));
    expect(screen.getByText("A fictional answer.")).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Captions" }));
    expect(screen.queryByRole("checkbox")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Captions" }));
    expect(
      screen.getByRole<HTMLInputElement>("checkbox", { name: "My captions" })
        .checked,
    ).toBe(true);
    update({
      caption: {
        id: "synthetic-hostile",
        text: "<img src=x onerror=alert(1)>",
        typed: false,
      },
    });
    expect(screen.getByText("<img src=x onerror=alert(1)>")).toBeDefined();
    expect(document.querySelector(".caption-area img")).toBeNull();
  });

  it("reflects pending, paused, reconnecting and ended controller states without fabricating acknowledgements", () => {
    const { controller, update, snapshot } = fixture();
    const back = vi.fn();
    const { container } = render(
      <InterviewView controller={controller} onBack={back} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Pause interview" }));
    expect(controller.control).toHaveBeenCalledWith("mw.pause");
    expect(
      screen.getByRole("button", { name: "Pause interview" }),
    ).toBeDefined();
    update({ pending: "mw.pause" });
    expect(
      screen.getByRole<HTMLButtonElement>("button", { name: "Pausing…" })
        .disabled,
    ).toBe(true);
    update({
      pending: null,
      status: { ...snapshot().status!, paused: true, activity: "paused" },
    });
    expect(
      screen.getByRole("button", { name: "Resume interview" }),
    ).toBeDefined();
    expect(screen.getByText("Paused")).toBeDefined();
    expect(
      container.querySelector(".voice-presence")?.getAttribute("data-activity"),
    ).toBe("paused");
    update({ stage: "reconnecting" });
    expect(screen.getByText("Reconnecting")).toBeDefined();
    expect(
      screen.getByRole<HTMLButtonElement>("button", {
        name: "Resume interview",
      }).disabled,
    ).toBe(true);
    update({ stage: "ended", caption: null });
    expect(screen.getByText("Interview ended")).toBeDefined();
    expect(
      screen.getByText(
        "Your interview has ended. Feedback is not available yet.",
      ),
    ).toBeDefined();
    expect(
      screen.queryByRole("group", { name: "Interview controls" }),
    ).toBeNull();
    expect(screen.queryByRole("textbox")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Return to setup" }));
    expect(back).toHaveBeenCalledOnce();
  });

  it.each([true, false])(
    "offers the optional post-report survey only in the production journey (%s)",
    (showSurvey) => {
      // The survey checks availability on mount; keep that request pending.
      vi.stubGlobal(
        "fetch",
        vi.fn(() => new Promise<Response>(() => undefined)),
      );
      const { controller, update } = fixture();
      const reports = createReportController();
      render(
        <InterviewView
          controller={{ ...controller, reports }}
          onBack={vi.fn()}
          showSurvey={showSurvey}
        />,
      );
      expect(
        screen.queryByRole("heading", { name: "A moment to reflect" }),
      ).toBeNull();
      update({ stage: "ended", caption: null });
      expect(
        Boolean(screen.queryByRole("heading", { name: "A moment to reflect" })),
      ).toBe(showSurvey);
      vi.unstubAllGlobals();
    },
  );

  it("keeps the focused end acknowledgement above the memory-only report", () => {
    const { controller, update } = fixture();
    const reports = createReportController();
    const back = vi.fn();
    render(
      <InterviewView controller={{ ...controller, reports }} onBack={back} />,
    );
    update({ stage: "ended", caption: null });
    expect(document.activeElement).toBe(
      screen.getByRole("heading", { name: "Thank you for practicing." }),
    );
    expect(screen.getByText("Interview ended")).toBeDefined();
    expect(
      screen.getByRole("heading", { name: "No report available" }),
    ).toBeDefined();
    expect(
      screen.queryByText(
        "Your interview has ended. Feedback is not available yet.",
      ),
    ).toBeNull();
    expect(
      screen.queryByRole("group", { name: "Interview controls" }),
    ).toBeNull();
    fireEvent.click(
      screen.getByRole("button", { name: "Leave report and return to setup" }),
    );
    expect(back).toHaveBeenCalledOnce();
    reports.dispose();
  });

  it("requires explicit ending confirmation and restores focus on cancel", () => {
    const { controller } = fixture();
    render(<InterviewView controller={controller} onBack={vi.fn()} />);
    const end = screen.getByRole("button", { name: "End interview" });
    fireEvent.click(end);
    expect(
      screen.getByRole("dialog", { name: "End your interview?" }),
    ).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Keep practicing" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(end);
    expect(controller.control).not.toHaveBeenCalled();
    fireEvent.click(end);
    fireEvent.click(screen.getByRole("button", { name: "Yes, end interview" }));
    expect(controller.control).toHaveBeenCalledWith("mw.end", true);
  });

  it("disposes an active session on departure but does not turn a preview into a session", async () => {
    const active = fixture();
    const view = render(
      <InterviewView controller={active.controller} onBack={vi.fn()} />,
    );
    view.unmount();
    await act(async () => {
      await Promise.resolve();
    });
    expect(active.controller.dispose).toHaveBeenCalledOnce();
    const preview = fixture({ stage: "unavailable", status: null });
    const second = render(
      <InterviewView controller={preview.controller} onBack={vi.fn()} />,
    );
    expect(screen.getByText(/No interview is running/)).toBeDefined();
    expect(
      screen.queryByRole("button", { name: "Type your answer" }),
    ).toBeNull();
    second.unmount();
    await act(async () => {
      await Promise.resolve();
    });
    expect(preview.controller.dispose).not.toHaveBeenCalled();
  });
});

describe("device check expectations", () => {
  it.each([
    ["Join with microphone", "microphone"],
    ["Join by typing", "text"],
  ])(
    "starts from the selected %s gesture and releases a pending preflight capture",
    async (label, mode) => {
      const { controller } = fixture({
        stage: "ready",
        microphone: null,
        audioReady: false,
      });
      const started = vi.fn();
      const stop = vi.fn();
      let grant!: (stream: MediaStream) => void;
      const pending = new Promise<MediaStream>((resolve) => {
        grant = resolve;
      });
      const original = Object.getOwnPropertyDescriptor(
        navigator,
        "mediaDevices",
      );
      Object.defineProperty(navigator, "mediaDevices", {
        configurable: true,
        value: { getUserMedia: () => pending },
      });
      try {
        render(
          <DeviceCheckView
            controller={controller}
            onStarted={started}
            onPreview={vi.fn()}
            summary={
              <aside aria-label="Session summary">
                Internal Medicine · 15 minutes
              </aside>
            }
          />,
        );
        expect(screen.getByLabelText("Session summary").textContent).toContain(
          "15 minutes",
        );
        fireEvent.click(
          screen.getByRole("button", { name: "Test microphone" }),
        );
        await act(async () => {
          fireEvent.click(screen.getByRole("button", { name: label }));
        });
        expect(controller.start).toHaveBeenCalledWith(expect.any(Event), mode);
        expect(
          screen.queryByRole("button", { name: "Stop microphone test" }),
        ).toBeNull();
        expect(controller.enableMicrophone).not.toHaveBeenCalled();
        expect(started).toHaveBeenCalledOnce();
        await act(async () => {
          grant({ getTracks: () => [{ stop }] } as unknown as MediaStream);
        });
        expect(stop).toHaveBeenCalledOnce();
      } finally {
        if (original)
          Object.defineProperty(navigator, "mediaDevices", original);
        else Reflect.deleteProperty(navigator, "mediaDevices");
      }
    },
  );

  it("starts the simulated room without real microphone or speaker controls", async () => {
    const { controller } = fixture({ stage: "ready" });
    render(
      <DeviceCheckView
        controller={controller}
        onStarted={vi.fn()}
        onPreview={vi.fn()}
        simulated
      />,
    );
    expect(
      screen.queryByRole("button", { name: "Join with microphone" }),
    ).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Test microphone" }),
    ).toBeNull();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Start interview" }));
    });
    expect(controller.start).toHaveBeenCalledWith(expect.any(Event), "text");
  });

  it("cancels an abandoned start and ignores its late successful completion", async () => {
    const { controller } = fixture({ stage: "ready" });
    let finish: (started: boolean) => void = () => undefined;
    controller.start = vi.fn(
      () =>
        new Promise<boolean>((resolve) => {
          finish = resolve;
        }),
    );
    const started = vi.fn();
    const view = render(
      <DeviceCheckView
        controller={controller}
        onStarted={started}
        onPreview={vi.fn()}
      />,
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Join with microphone" }),
    );
    view.unmount();
    expect(controller.dispose).toHaveBeenCalledOnce();
    await act(async () => {
      finish(true);
      await Promise.resolve();
    });
    expect(started).not.toHaveBeenCalled();
  });

  it("keeps unavailable and closed sessions fail-closed with the right next action", () => {
    const { controller, update } = fixture({ stage: "unavailable" });
    const preview = vi.fn();
    const restart = vi.fn();
    render(
      <DeviceCheckView
        controller={controller}
        onStarted={vi.fn()}
        onPreview={preview}
        onRestart={restart}
      />,
    );
    expect(
      screen.getByRole<HTMLButtonElement>("button", {
        name: "Join with microphone",
      }).disabled,
    ).toBe(true);
    fireEvent.click(
      screen.getByRole("button", { name: "View the interview room" }),
    );
    expect(preview).toHaveBeenCalledOnce();
    update({ stage: "error", error: "The interview connection closed." });
    expect(screen.getByRole("alert").textContent).toBe(
      "The interview connection closed.",
    );
    fireEvent.click(screen.getByRole("button", { name: "Return to setup" }));
    expect(restart).toHaveBeenCalledOnce();
    expect(controller.start).not.toHaveBeenCalled();
  });
});
