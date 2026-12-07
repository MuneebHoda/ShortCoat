import { afterEach, describe, expect, it, vi } from "vitest";
import {
  FakeInterviewTransport,
  FakeMicrophone,
  initialStatus,
  interviewId,
  startResponse,
} from "../../tests/fixtures/interview";
import {
  createInterviewController,
  type InterviewController,
} from "./controller";
import { ERROR_MESSAGES } from "./protocol";

const controllers: InterviewController[] = [];
afterEach(async () => {
  for (const controller of controllers.splice(0)) await controller.dispose();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

async function started(transport = new FakeInterviewTransport()) {
  const start = vi.fn(async () => {
    transport.operations.push("http-start");
    return startResponse;
  });
  const controller = createInterviewController({
    startClient: { start },
    transportFactory: () => transport,
  });
  controllers.push(controller);
  await controller.start(new Event("click"));
  return { controller, transport, start };
}

describe("interview controller boundaries", () => {
  it("reconnects on early agent loss and leaves an ended room when the agent departs without a report", async () => {
    const { controller, transport } = await started();
    transport.emit({ kind: "agent_lost" });
    expect(controller.snapshot().stage).toBe("reconnecting");
    expect(transport.disposed).toBe(false);
    transport.status({
      phase: "ended",
      activity: "ended",
      reason: "user_ended",
    });
    transport.emit({ kind: "agent_lost" });
    expect(transport.disposed).toBe(true);
    expect(controller.reports!.snapshot()).toMatchObject({
      phase: "error",
      envelope: null,
    });
  });

  it("leaves report streams to the report receiver instead of treating them as captions", async () => {
    const { controller, transport } = await started();
    const before = controller.snapshot();
    transport.message("mw.report", "Synthetic report text.", undefined, {
      "lk.segment_id": "report",
      "lk.transcription_final": "true",
      "mw.interviewId": interviewId,
      "mw.speaker": "interviewer",
      "mw.typed": "false",
    });
    expect(controller.snapshot()).toEqual(before);
    expect(controller.snapshot().caption).toBeNull();
  });
  it("shows a fixed closed-connection error without a terminal policy event or late captions", async () => {
    const { controller, transport } = await started();
    transport.caption("Synthetic current caption.");
    transport.emit({ kind: "failed" });
    transport.status();
    transport.caption("Synthetic late caption.");
    expect(controller.snapshot().stage).toBe("error");
    expect(controller.snapshot().caption).toBeNull();
    expect(controller.snapshot().error).toBe(
      "The interview connection could not be verified and was closed. Your microphone has been stopped.",
    );
    expect(await controller.sendAnswer("Synthetic late answer.")).toBe(false);
    expect(transport.controls).toEqual([]);
  });
  it("safely reports browser transport construction failure before any start request", async () => {
    const start = vi.fn();
    const controller = createInterviewController({
      startClient: { start },
      transportFactory: () => {
        throw new Error("SYNTHETIC_PRIVATE_BROWSER_DETAIL");
      },
    });
    controllers.push(controller);
    expect(await controller.start(new Event("click"))).toBe(false);
    expect(start).not.toHaveBeenCalled();
    expect(controller.snapshot().error).toBe(
      "This browser could not prepare interview audio. Try a supported browser.",
    );
  });

  it("acquires a supported wake lock and releases it when hidden and at termination", async () => {
    const release = vi.fn().mockResolvedValue(undefined);
    const request = vi
      .fn()
      .mockResolvedValue({ release, addEventListener: vi.fn() });
    vi.stubGlobal("navigator", { wakeLock: { request } });
    const visible = vi
      .spyOn(document, "visibilityState", "get")
      .mockReturnValue("visible");
    const { controller } = await started();
    await Promise.resolve();
    expect(request).toHaveBeenCalledWith("screen");
    visible.mockReturnValue("hidden");
    document.dispatchEvent(new Event("visibilitychange"));
    expect(release).toHaveBeenCalledTimes(1);
    visible.mockReturnValue("visible");
    document.dispatchEvent(new Event("visibilitychange"));
    await Promise.resolve();
    await controller.control("mw.end", true);
    expect(release).toHaveBeenCalledTimes(2);
    visible.mockRestore();
  });

  it("enters the room while sound unlock is still pending and keeps manual recovery available", async () => {
    vi.useFakeTimers();
    const transport = new FakeInterviewTransport();
    transport.startAudio = () => new Promise<void>(() => undefined);
    const controller = createInterviewController({
      startClient: {
        async start() {
          return startResponse;
        },
      },
      transportFactory: () => transport,
    });
    controllers.push(controller);
    expect(await controller.start(new Event("click"))).toBe(true);
    expect(controller.snapshot().stage).toBe("active");
    await vi.advanceTimersByTimeAsync(6_001);
    expect(controller.snapshot().stage).toBe("active");
    expect(controller.snapshot().audioReady).toBe(false);
    transport.startAudio = vi.fn().mockResolvedValue(undefined);
    await controller.enableSound();
    expect(controller.snapshot().audioReady).toBe(true);
  });

  it("requests capture in the click, gates publication on connection, and enters before permission settles", async () => {
    const mic = new FakeMicrophone();
    const transport = new FakeInterviewTransport(mic);
    let finishConnect!: () => void;
    const connection = new Promise<void>((resolve) => {
      finishConnect = resolve;
    });
    transport.connect = async () => {
      await connection;
      transport.status();
    };
    let grant!: () => void;
    const permission = new Promise<void>((resolve) => {
      grant = resolve;
    });
    const request = vi
      .spyOn(mic, "startMicrophone")
      .mockImplementation(async (_event, connected) => {
        mic.update({ status: "requesting" });
        await Promise.all([permission, connected]);
        mic.update({ status: "active" });
      });
    const startClient = { start: vi.fn().mockResolvedValue(startResponse) };
    const controller = createInterviewController({
      startClient,
      transportFactory: () => transport,
    });
    controllers.push(controller);
    const click = new Event("click");
    const join = controller.start(click, "microphone");
    expect(request).toHaveBeenCalledWith(click, expect.any(Promise));
    expect(startClient.start).not.toHaveBeenCalled();
    finishConnect();
    expect(await join).toBe(true);
    expect(controller.snapshot().microphone?.status).toBe("requesting");
    grant();
    await request.mock.results[0].value;
    expect(controller.snapshot().microphone?.status).toBe("active");
  });

  it("joins by typing and recovers blocked sound without requesting a microphone", async () => {
    const mic = new FakeMicrophone();
    const transport = new FakeInterviewTransport(mic);
    const controller = createInterviewController({
      startClient: { start: async () => startResponse },
      transportFactory: () => transport,
    });
    controllers.push(controller);
    expect(await controller.start(new Event("click"), "text")).toBe(true);
    expect(mic.starts).toBe(0);
    transport.emit({ kind: "playback", ready: false });
    expect(controller.snapshot().audioReady).toBe(false);
    expect(controller.snapshot().stage).toBe("active");
    await controller.enableSound();
    expect(controller.snapshot().audioReady).toBe(true);
    expect(mic.starts).toBe(0);
    const unlocks = transport.operations.filter(
      (op) => op === "audio-unlock",
    ).length;
    await controller.enableMicrophone(new Event("click"));
    expect(mic.starts).toBe(1);
    expect(
      transport.operations.filter((op) => op === "audio-unlock"),
    ).toHaveLength(unlocks);
  });

  it("rejects publication and releases the microphone on a failed join", async () => {
    const mic = new FakeMicrophone();
    const transport = new FakeInterviewTransport(mic);
    transport.connect = vi
      .fn()
      .mockRejectedValue(new Error("synthetic failure"));
    const controller = createInterviewController({
      startClient: { start: async () => startResponse },
      transportFactory: () => transport,
    });
    controllers.push(controller);
    const request = vi.spyOn(mic, "startMicrophone");
    expect(await controller.start(new Event("click"))).toBe(false);
    expect(request).toHaveBeenCalledTimes(1);
    await expect(request.mock.calls[0][1]).rejects.toThrow("synthetic failure");
    expect(mic.snapshot().status).toBe("disposed");
    expect(controller.snapshot().stage).toBe("error");
  });

  it("cancels a join on exit even when the start API later returns a valid binding", async () => {
    const mic = new FakeMicrophone();
    const transport = new FakeInterviewTransport(mic);
    const connect = vi.spyOn(transport, "connect");
    let respond!: (value: typeof startResponse) => void;
    const response = new Promise<typeof startResponse>((resolve) => {
      respond = resolve;
    });
    const controller = createInterviewController({
      startClient: { start: () => response },
      transportFactory: () => transport,
    });
    controllers.push(controller);
    const join = controller.start(new Event("click"));
    await Promise.resolve();
    await controller.dispose();
    respond(startResponse);
    expect(await join).toBe(false);
    expect(connect).not.toHaveBeenCalled();
    expect(mic.snapshot().status).toBe("disposed");
    expect(controller.snapshot().stage).toBe("ended");
  });

  it("preserves a later playback-blocked event when an older unlock resolves", async () => {
    const { controller, transport } = await started();
    let finishUnlock!: () => void;
    transport.startAudio = () =>
      new Promise<void>((resolve) => {
        finishUnlock = resolve;
      });
    const pending = controller.enableSound();
    transport.emit({ kind: "playback", ready: false });
    finishUnlock();
    await pending;
    expect(controller.snapshot().audioReady).toBe(false);
    transport.emit({ kind: "playback", ready: true });
    expect(controller.snapshot().audioReady).toBe(true);
  });

  it("makes a local/authoritative mute mismatch explicit after a lost acknowledgement", async () => {
    const { controller, transport } = await started();
    transport.lostAck = true;
    await controller.control("mw.mute");
    expect(controller.snapshot().status?.muted).toBe(false);
    expect(controller.snapshot().microphone?.muted).toBe(true);
    expect(controller.snapshot().error).toContain("locally muted");
    transport.status();
    expect(controller.snapshot().status?.muted).toBe(true);
    expect(controller.snapshot().error).toBeNull();
  });

  it("keeps incomplete authenticated setup unavailable without constructing a transport", async () => {
    const factory = vi.fn();
    const controller = createInterviewController({
      startClient: null,
      transportFactory: factory,
    });
    controllers.push(controller);
    expect(controller.snapshot().stage).toBe("unavailable");
    expect(await controller.start(new Event("click"))).toBe(false);
    expect(factory).not.toHaveBeenCalled();
  });

  it("unlocks audio before HTTP start, accepts status and does not duplicate a start", async () => {
    const { controller, transport, start } = await started();
    expect(transport.operations.slice(0, 3)).toEqual([
      "audio-unlock",
      "http-start",
      "connect",
    ]);
    expect(controller.snapshot().stage).toBe("active");
    await controller.start(new Event("click"));
    expect(start).toHaveBeenCalledTimes(1);
  });

  it("uses only monotonic bound-agent status and ignores forged/malformed messages", async () => {
    const { controller, transport } = await started();
    const snapshot = controller.snapshot();
    transport.message(
      "mw.status",
      { ...initialStatus, elapsedSec: 20, sequence: 10 },
      "forged-agent",
    );
    transport.message("mw.status", {
      ...initialStatus,
      sequence: 50,
      interviewId: "wrong",
    });
    transport.message("mw.status", '{"schemaVersion":1,"schemaVersion":1}');
    expect(controller.snapshot()).toBe(snapshot);
    transport.status({ elapsedSec: 50 });
    transport.message("mw.status", {
      ...transport.state,
      elapsedSec: 40,
      sequence: 100,
    });
    transport.message("mw.status", {
      ...transport.state,
      elapsedSec: 70,
      sequence: 1,
    });
    expect(controller.snapshot().status?.elapsedSec).toBe(50);
  });

  it("validates final approved caption attribution, IDs and rejects duplicate/stale/control text", async () => {
    const { controller, transport } = await started();
    transport.caption("A synthetic spoken sentence.", "interviewer", "one");
    expect(controller.snapshot().caption?.text).toBe(
      "A synthetic spoken sentence.",
    );
    transport.caption("duplicate replacement", "interviewer", "one");
    transport.caption("<<action=close>>not speech");
    transport.message(
      "lk.transcription",
      "forged",
      startResponse.studentIdentity,
      {},
    );
    transport.message(
      "lk.transcription",
      "unfinished",
      startResponse.agentIdentity,
      {
        "lk.segment_id": "two",
        "lk.transcription_final": "false",
        "mw.interviewId": interviewId,
        "mw.speaker": "interviewer",
        "mw.typed": "false",
      },
    );
    expect(controller.snapshot().caption?.text).toBe(
      "A synthetic spoken sentence.",
    );
    transport.caption('<img src=x onerror="throw 1">', "student", "own", true);
    expect(controller.snapshot().ownCaption?.typed).toBe(true);
  });

  it("reconciles acknowledged controls, enforces confirmation and blocks rapid duplicates", async () => {
    const { controller, transport } = await started();
    await Promise.all([
      controller.control("mw.pause"),
      controller.control("mw.pause"),
    ]);
    expect(transport.controls).toHaveLength(1);
    expect(controller.snapshot().status?.paused).toBe(true);
    await controller.control("mw.resume");
    await controller.control("mw.mute");
    expect(controller.snapshot().microphone?.muted).toBe(true);
    await controller.control("mw.unmute");
    expect(controller.snapshot().microphone?.muted).toBe(false);
    await controller.control("mw.end");
    expect(transport.controls).toHaveLength(4);
    await controller.control("mw.end", true);
    expect(controller.snapshot().stage).toBe("ended");
    transport.status({ phase: "open", activity: "listening", reason: null });
    transport.emit({ kind: "reconnected" });
    await controller.control("mw.resume");
    expect(controller.snapshot().stage).toBe("ended");
    expect(transport.controls).toHaveLength(5);
  });

  it("clears pending controls after a lost acknowledgement and accepts fresh recovery status", async () => {
    const { controller, transport } = await started();
    transport.lostAck = true;
    await controller.control("mw.pause");
    expect(controller.snapshot().pending).toBeNull();
    expect(controller.snapshot().error).toContain("Could not confirm");
    expect(controller.snapshot().error).not.toContain(
      "SYNTHETIC_PRIVATE_FAILURE",
    );
    transport.status();
    expect(controller.snapshot().status?.paused).toBe(true);
    expect(controller.snapshot().error).toBeNull();
  });

  it("bounds hung controls and marks stale status without inventing elapsed time", async () => {
    vi.useFakeTimers();
    const { controller, transport } = await started();
    transport.hangControl = true;
    const pending = controller.control("mw.pause");
    await vi.advanceTimersByTimeAsync(6_001);
    await pending;
    expect(controller.snapshot().pending).toBeNull();
    await vi.advanceTimersByTimeAsync(9_000);
    expect(controller.snapshot().stage).toBe("reconnecting");
    expect(controller.snapshot().status?.elapsedSec).toBe(0);
    transport.emit({ kind: "reconnected" });
    expect(controller.snapshot().stage).toBe("reconnecting");
    transport.status({ elapsedSec: 2 });
    expect(controller.snapshot().stage).toBe("active");
  });

  it("supports denied-microphone typed turns, validates input and excludes duplicate rapid sends", async () => {
    const mic = new FakeMicrophone();
    mic.denied = true;
    const { controller, transport } = await started(
      new FakeInterviewTransport(mic),
    );
    expect(controller.snapshot().notice).toContain("type your answers");
    const result = await Promise.all([
      controller.sendAnswer("Synthetic answer"),
      controller.sendAnswer("Synthetic answer"),
    ]);
    expect(result).toEqual([true, false]);
    expect(transport.typed).toHaveLength(1);
    expect(transport.typed[0].typed).toBe(true);
    expect(controller.snapshot().typedPending).toBe(true);
    expect(controller.snapshot().notice).toBe(
      "Answer sent. Waiting for Dr. Morgan to respond.",
    );
    transport.status({ revision: 1, activity: "thinking" });
    expect(controller.snapshot().typedPending).toBe(false);
    expect(controller.snapshot().notice).toBeNull();
    expect(await controller.sendAnswer("x".repeat(4001))).toBe(false);
    expect(transport.typed).toHaveLength(1);
  });

  it("never automatically resends typed input; explicit retry reuses a lost request ID", async () => {
    const { controller, transport } = await started();
    transport.typedFailure = true;
    expect(await controller.sendAnswer("Retry this synthetic answer")).toBe(
      false,
    );
    transport.typedFailure = false;
    expect(await controller.sendAnswer("Retry this synthetic answer")).toBe(
      true,
    );
    expect(transport.typed).toHaveLength(2);
    expect(transport.typed[0].requestId).toBe(transport.typed[1].requestId);
  });

  it("accepts only fixed, current, bound errors and releases typed pending state", async () => {
    const { controller, transport } = await started();
    await controller.sendAnswer("Synthetic answer");
    const error = {
      schemaVersion: 1,
      interviewId,
      sequence: 50,
      code: "invalid_message",
      message: ERROR_MESSAGES.invalid_message,
    };
    transport.message("mw.error", {
      ...error,
      message: "SYNTHETIC_PRIVATE_FAILURE",
    });
    expect(controller.snapshot().typedPending).toBe(true);
    transport.message("mw.error", error);
    expect(controller.snapshot().typedPending).toBe(false);
    expect(controller.snapshot().error).toBe(ERROR_MESSAGES.invalid_message);
  });

  it("disposes sensitive UI state and ignores late caption and status callbacks", async () => {
    const { controller, transport } = await started();
    transport.caption("SYNTHETIC_PRIVATE_CAPTION");
    await controller.dispose();
    transport.status({ elapsedSec: 500 });
    transport.caption("late");
    expect(transport.disposed).toBe(true);
    expect(controller.snapshot().caption).toBeNull();
    expect(controller.snapshot().status).toBeNull();
  });

  it("auto-pauses after a hidden tab exceeds 30 seconds and never automatically resumes", async () => {
    vi.useFakeTimers();
    const { controller, transport } = await started();
    const visible = vi.spyOn(document, "visibilityState", "get");
    visible.mockReturnValue("hidden");
    document.dispatchEvent(new Event("visibilitychange"));
    // Authoritative heartbeats continue while the browser is hidden.
    for (let i = 0; i < 5; i++) {
      await vi.advanceTimersByTimeAsync(5_000);
      transport.status();
    }
    await vi.advanceTimersByTimeAsync(5_000);
    expect(transport.controls.map((item) => item.method)).toEqual(["mw.pause"]);
    visible.mockReturnValue("visible");
    document.dispatchEvent(new Event("visibilitychange"));
    expect(controller.snapshot().status?.paused).toBe(true);
    expect(transport.controls).toHaveLength(1);
    visible.mockRestore();
  });

  it("feeds validated status and student captions to an opted-in camera and serves its totals", async () => {
    const transport = new FakeInterviewTransport();
    const camera = {
      snapshot: vi.fn(),
      subscribe: vi.fn(() => () => undefined),
      attach: vi.fn(),
      mount: vi.fn(),
      enable: vi.fn(),
      calibrate: vi.fn(),
      begin: vi.fn(),
      observe: vi.fn(),
      caption: vi.fn(),
      pause: vi.fn(),
      resume: vi.fn(),
      finish: vi.fn(),
      metrics: vi.fn(() => '{"schemaVersion":1}'),
      totals: vi.fn(() => null),
      dispose: vi.fn(),
    };
    const controller = createInterviewController({
      startClient: { start: async () => startResponse },
      transportFactory: () => transport,
      camera,
    });
    controllers.push(controller);
    expect(transport.cameraReply).toBeUndefined();
    await controller.start(new Event("click"));
    expect(camera.begin).toHaveBeenCalledTimes(1);
    expect(transport.cameraReply?.()).toBe('{"schemaVersion":1}');
    expect(camera.metrics).toHaveBeenCalledWith(interviewId);
    transport.status({ activity: "listening" });
    expect(camera.observe).toHaveBeenLastCalledWith(
      expect.objectContaining({ activity: "listening" }),
    );
    transport.caption("Synthetic answer.", "student", "mw-3");
    transport.caption("Synthetic question.", "interviewer", "mw-4");
    expect(camera.caption.mock.calls).toEqual([["mw-3"]]);
    transport.status({ paused: true, activity: "paused" });
    expect(camera.pause).toHaveBeenCalled();
    transport.status({
      paused: false,
      activity: "ended",
      phase: "ended",
      reason: "completed",
    });
    expect(camera.finish).toHaveBeenCalledTimes(1);
    expect(camera.dispose).not.toHaveBeenCalled();
    await controller.dispose();
    expect(camera.dispose).toHaveBeenCalledTimes(1);
  });

  it("answers the camera request with {} when the student did not opt in", async () => {
    const { transport } = await started();
    expect(transport.cameraReply?.()).toBe("{}");
  });
});
