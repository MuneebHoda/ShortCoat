import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RoomEvent, Track, type TextStreamReader } from "livekit-client";
import {
  FakeMicrophone,
  startResponse,
  initialStatus,
} from "../../tests/fixtures/interview";
import { createLiveKitTransport, type TransportEvent } from "./transport";

const rooms = vi.hoisted(() => [] as TestRoom[]);
const microphone = new FakeMicrophone();
type TextHandler = (
  reader: TextStreamReader,
  participant: { identity: string },
) => void;
class TestRoom {
  handlers = new Map<string, TextHandler>();
  listeners = new Map<string, ((...args: unknown[]) => void)[]>();
  remoteParticipants = new Map();
  localParticipant = {
    performRpc: vi.fn().mockResolvedValue("{}"),
    sendText: vi.fn().mockResolvedValue({}),
  };
  connect = vi.fn().mockResolvedValue(undefined);
  disconnect = vi.fn().mockResolvedValue(undefined);
  canPlaybackAudio = true;
  startAudio = vi.fn().mockResolvedValue(undefined);
  removeAllListeners = vi.fn();
  rpc = new Map<
    string,
    (data: { callerIdentity: string; payload: string }) => Promise<string>
  >();
  registerRpcMethod(
    method: string,
    handler: (data: {
      callerIdentity: string;
      payload: string;
    }) => Promise<string>,
  ) {
    this.rpc.set(method, handler);
  }
  unregisterRpcMethod(method: string) {
    this.rpc.delete(method);
  }
  registerTextStreamHandler(topic: string, handler: TextHandler) {
    this.handlers.set(topic, handler);
  }
  unregisterTextStreamHandler(topic: string) {
    this.handlers.delete(topic);
  }
  on(topic: string, callback: (...args: unknown[]) => void) {
    this.listeners.set(topic, [...(this.listeners.get(topic) ?? []), callback]);
  }
  emit(topic: string, ...args: unknown[]) {
    for (const callback of this.listeners.get(topic) ?? []) callback(...args);
  }
}
vi.mock("livekit-client", async (original) => {
  const actual = await original<typeof import("livekit-client")>();
  return {
    ...actual,
    Room: class {
      constructor() {
        const room = new TestRoom();
        rooms.push(room);
        return room;
      }
    },
  };
});
vi.mock("../media", () => ({ createMicrophoneController: () => microphone }));

function stream(
  chunks: string[],
  attributes: Record<string, string> = {},
  size?: number,
) {
  const value = {
    info: { attributes, size, timestamp: 10 },
    withAbortSignal: vi.fn(),
  };
  value.withAbortSignal.mockImplementation(async function* () {
    for (const chunk of chunks) yield chunk;
  });
  return value as unknown as TextStreamReader;
}
async function settle() {
  for (let i = 0; i < 10; i++) await Promise.resolve();
}
beforeEach(() => {
  rooms.length = 0;
  vi.clearAllMocks();
});
afterEach(() => vi.useRealTimers());

describe("pinned browser transport adapter", () => {
  it("reflects later browser playback blocking and sound-only recovery", async () => {
    const transport = createLiveKitTransport();
    const room = rooms[0];
    const events: TransportEvent[] = [];
    transport.subscribe((event) => events.push(event));
    await transport.startAudio();
    room.canPlaybackAudio = false;
    room.emit(RoomEvent.AudioPlaybackStatusChanged);
    expect(events).toEqual([{ kind: "playback", ready: false }]);
    await expect(transport.startAudio()).rejects.toThrow("Sound is blocked.");
    room.canPlaybackAudio = true;
    room.emit(RoomEvent.AudioPlaybackStatusChanged);
    expect(events.at(-1)).toEqual({ kind: "playback", ready: true });
    await transport.dispose();
  });

  it("stops microphone ownership immediately and bounds a hung room disconnect", async () => {
    vi.useFakeTimers();
    const transport = createLiveKitTransport();
    const room = rooms[0];
    await transport.connect(startResponse);
    microphone.update({ status: "active" });
    const dispose = vi.spyOn(microphone, "dispose");
    room.disconnect.mockImplementation(
      () => new Promise<void>(() => undefined),
    );
    room.handlers.get("mw.status")!(stream(["PRIVATE_REJECTED"]), {
      identity: "forged",
    });
    const cleanup = transport.dispose();
    expect(dispose).toHaveBeenCalledTimes(1);
    expect(microphone.snapshot().status).toBe("disposed");
    const rejected = expect(cleanup).rejects.toThrow(
      "Interview cleanup did not complete.",
    );
    await vi.advanceTimersByTimeAsync(5_001);
    await rejected;
    expect(room.removeAllListeners).toHaveBeenCalledTimes(1);
    expect(room.handlers.size).toBe(0);
    dispose.mockRestore();
  });

  it("closes a stream that never completes at the bounded read deadline", async () => {
    vi.useFakeTimers();
    const transport = createLiveKitTransport();
    const room = rooms[0];
    await transport.connect(startResponse);
    const events: TransportEvent[] = [];
    transport.subscribe((event) => events.push(event));
    const stalled = stream([]);
    vi.mocked(stalled.withAbortSignal).mockImplementation(
      (signal) =>
        ({
          async *[Symbol.asyncIterator]() {
            yield await new Promise<string>((_resolve, reject) => {
              signal.addEventListener(
                "abort",
                () => reject(new Error("PRIVATE_TIMEOUT")),
                { once: true },
              );
            });
          },
        }) as unknown as TextStreamReader,
    );
    room.handlers.get("mw.status")!(stalled, {
      identity: startResponse.agentIdentity,
    });
    await vi.advanceTimersByTimeAsync(8_001);
    expect(events).toEqual([{ kind: "failed" }]);
    expect(room.disconnect).toHaveBeenCalledTimes(1);
    expect(microphone.snapshot().status).toBe("disposed");
    await transport.dispose();
  });

  it("releases audio elements and listeners even if microphone disposal fails", async () => {
    const transport = createLiveKitTransport();
    const room = rooms[0];
    await transport.connect(startResponse);
    const element = document.createElement("audio");
    room.emit(
      RoomEvent.TrackSubscribed,
      { kind: Track.Kind.Audio, attach: () => element },
      {},
      { identity: startResponse.agentIdentity },
    );
    expect(document.body.contains(element)).toBe(true);
    const failure = vi
      .spyOn(microphone, "dispose")
      .mockRejectedValue(new Error("SYNTHETIC_DISPOSAL_FAILURE"));
    await expect(transport.dispose()).rejects.toThrow(
      "Interview cleanup did not complete.",
    );
    expect(document.body.contains(element)).toBe(false);
    expect(room.handlers.size).toBe(0);
    expect(room.removeAllListeners).toHaveBeenCalledTimes(1);
    failure.mockRestore();
  });

  it("disconnects a connection that finishes after disposal without subscribing audio", async () => {
    const transport = createLiveKitTransport();
    const room = rooms[0];
    let release!: () => void;
    room.connect.mockImplementation(
      () =>
        new Promise<void>((resolve) => {
          release = resolve;
        }),
    );
    const audio = { kind: Track.Kind.Audio, setSubscribed: vi.fn() };
    room.remoteParticipants.set(startResponse.agentIdentity, {
      identity: startResponse.agentIdentity,
      trackPublications: new Map([["audio", audio]]),
    });
    const connecting = transport.connect(startResponse);
    const rejected = expect(connecting).rejects.toThrow(
      "Interview unavailable.",
    );
    await transport.dispose();
    release();
    await rejected;
    expect(audio.setSubscribed).not.toHaveBeenCalled();
    expect(room.disconnect).toHaveBeenCalledTimes(2);
  });

  it("reads a large report stream from the bound agent and acknowledges by RPC", async () => {
    const transport = createLiveKitTransport();
    const room = rooms[0];
    await transport.connect(startResponse);
    const events: TransportEvent[] = [];
    transport.subscribe((event) => events.push(event));
    const body = "x".repeat(600_000); // Above every non-report topic limit.
    const attributes = { "mw.deliveryId": "d" };
    room.handlers.get("mw.report")!(stream([body, body], attributes), {
      identity: startResponse.agentIdentity,
    });
    await settle();
    expect(events).toEqual([
      {
        kind: "message",
        message: {
          topic: "mw.report",
          identity: startResponse.agentIdentity,
          text: body + body,
          timestamp: 10,
          attributes,
        },
      },
    ]);
    const ack = {
      schemaVersion: 1 as const,
      interviewId: startResponse.interviewId,
      deliveryId: "33333333-3333-4333-8333-333333333333",
    };
    await transport.acknowledgeReport(ack);
    expect(room.localParticipant.performRpc).toHaveBeenCalledWith({
      destinationIdentity: startResponse.agentIdentity,
      method: "mw.reportAck",
      payload: JSON.stringify(ack),
      responseTimeout: 5000,
    });
    await transport.dispose();
    await expect(transport.acknowledgeReport(ack)).rejects.toThrow(
      "Interview unavailable.",
    );
  });

  it.each([
    ["declared", [] as string[], 2_097_153],
    ["streamed", ["x".repeat(1_048_576), "x".repeat(1_048_577)], undefined],
  ])("rejects an oversized %s report stream", async (_kind, chunks, size) => {
    const transport = createLiveKitTransport();
    const room = rooms[0];
    await transport.connect(startResponse);
    const events: TransportEvent[] = [];
    transport.subscribe((event) => events.push(event));
    room.handlers.get("mw.report")!(stream(chunks, {}, size), {
      identity: startResponse.agentIdentity,
    });
    await settle();
    expect(events).toEqual([{ kind: "failed" }]);
  });

  it("registers canonical topics, limits subscriptions to bound agent audio and targets controls", async () => {
    const transport = createLiveKitTransport();
    const room = rooms[0];
    await transport.startAudio();
    await transport.connect(startResponse);
    expect([...room.handlers.keys()]).toEqual([
      "mw.status",
      "mw.error",
      "lk.transcription",
      "mw.report",
    ]);
    expect(room.connect).toHaveBeenCalledWith(
      startResponse.livekitUrl,
      startResponse.participantToken,
      { autoSubscribe: false },
    );
    const audio = { kind: Track.Kind.Audio, setSubscribed: vi.fn() };
    const video = { kind: Track.Kind.Video, setSubscribed: vi.fn() };
    room.emit(RoomEvent.TrackPublished, audio, { identity: "forged" });
    room.emit(RoomEvent.TrackPublished, video, {
      identity: startResponse.agentIdentity,
    });
    expect(audio.setSubscribed).not.toHaveBeenCalled();
    expect(video.setSubscribed).not.toHaveBeenCalled();
    room.emit(RoomEvent.TrackPublished, audio, {
      identity: startResponse.agentIdentity,
    });
    expect(audio.setSubscribed).toHaveBeenCalledWith(true);
    const request = {
      schemaVersion: 1 as const,
      interviewId: startResponse.interviewId,
      requestId: "22222222-2222-4222-8222-222222222222",
      expectedRevision: 0,
      confirmed: false,
    };
    await transport.control("mw.pause", request);
    expect(room.localParticipant.performRpc).toHaveBeenCalledWith({
      destinationIdentity: startResponse.agentIdentity,
      method: "mw.pause",
      payload: JSON.stringify(request),
      responseTimeout: 5000,
    });
    await transport.dispose();
  });
  it.each(["forged", "advertised", "utf8", "incomplete"])(
    "disposes rejected %s streams using public room cleanup",
    async (failure) => {
      const transport = createLiveKitTransport();
      const room = rooms[0];
      await transport.connect(startResponse);
      const events: TransportEvent[] = [];
      transport.subscribe((event) => events.push(event));
      const rejected = stream(
        failure === "utf8" ? ["é".repeat(3000)] : ["PRIVATE_REJECTED"],
        {},
        failure === "advertised" ? 5000 : undefined,
      );
      if (failure === "incomplete")
        vi.mocked(rejected.withAbortSignal).mockImplementation(() => {
          throw new Error("PRIVATE_INCOMPLETE");
        });
      room.handlers.get("mw.status")!(rejected, {
        identity: failure === "forged" ? "forged" : startResponse.agentIdentity,
      });
      await settle();
      expect(events).toEqual([{ kind: "failed" }]);
      expect(room.disconnect).toHaveBeenCalledTimes(1);
      expect(microphone.snapshot().status).toBe("disposed");
      if (failure === "forged" || failure === "advertised")
        expect(rejected.withAbortSignal).not.toHaveBeenCalled();
      await transport.dispose();
    },
  );
  it("delivers complete caption streams and current final trailer attributes", async () => {
    const transport = createLiveKitTransport();
    const room = rooms[0];
    await transport.connect(startResponse);
    const events: TransportEvent[] = [];
    transport.subscribe((event) => events.push(event));
    const attributes = { "lk.transcription_final": "false" };
    const reader = stream(["Synthetic ", "spoken text."], attributes);
    room.handlers.get("lk.transcription")!(reader, {
      identity: startResponse.agentIdentity,
    });
    attributes["lk.transcription_final"] = "true";
    await settle();
    expect(events).toEqual([
      {
        kind: "message",
        message: {
          topic: "lk.transcription",
          identity: startResponse.agentIdentity,
          timestamp: 10,
          text: "Synthetic spoken text.",
          attributes,
        },
      },
    ]);
    await transport.dispose();
  });
  it("sends plain typed text on lk.chat with exact validated provenance attributes", async () => {
    const transport = createLiveKitTransport();
    const room = rooms[0];
    await transport.connect(startResponse);
    await transport.sendTyped({
      schemaVersion: 1,
      interviewId: startResponse.interviewId,
      requestId: "22222222-2222-4222-8222-222222222222",
      expectedRevision: 2,
      typed: true,
      text: "Synthetic typed response",
    });
    expect(room.localParticipant.sendText).toHaveBeenCalledTimes(1);
    expect(room.localParticipant.sendText).toHaveBeenCalledWith(
      "Synthetic typed response",
      {
        topic: "lk.chat",
        destinationIdentities: [startResponse.agentIdentity],
        attributes: {
          "mw.schemaVersion": "1",
          "mw.interviewId": startResponse.interviewId,
          "mw.requestId": "22222222-2222-4222-8222-222222222222",
          "mw.revision": "2",
          "mw.typed": "true",
        },
      },
    );
    await transport.dispose();
  });
  it("disposes room resources and ignores late message completion", async () => {
    const transport = createLiveKitTransport();
    const room = rooms[0];
    await transport.connect(startResponse);
    const events: TransportEvent[] = [];
    transport.subscribe((event) => events.push(event));
    room.handlers.get("mw.status")!(stream([JSON.stringify(initialStatus)]), {
      identity: startResponse.agentIdentity,
    });
    await transport.dispose();
    await settle();
    expect(events).toEqual([]);
    expect(room.handlers.size).toBe(0);
    expect(room.disconnect).toHaveBeenCalledTimes(1);
    await transport.dispose();
    expect(room.disconnect).toHaveBeenCalledTimes(1);
  });

  it("answers camera metrics only to the bound agent and stops on dispose", async () => {
    const transport = createLiveKitTransport();
    const room = rooms[0];
    const handler = room.rpc.get("mw.getCameraMetrics")!;
    const call = (callerIdentity: string) =>
      handler({ callerIdentity, payload: "" });
    // Before a binding exists nobody can read anything.
    await expect(call(startResponse.agentIdentity)).rejects.toThrow(
      "unavailable",
    );
    await transport.connect(startResponse);
    // Without a camera reply the agent gets the empty response.
    await expect(call(startResponse.agentIdentity)).resolves.toBe("{}");
    transport.serveCameraMetrics(() => '{"schemaVersion":1}');
    await expect(call(startResponse.agentIdentity)).resolves.toBe(
      '{"schemaVersion":1}',
    );
    await expect(call("student-other")).rejects.toThrow("unavailable");
    await expect(call("agent-impostor")).rejects.toThrow("unavailable");
    transport.serveCameraMetrics(() => {
      throw new Error("SYNTHETIC_PRIVATE_FAILURE");
    });
    await expect(call(startResponse.agentIdentity)).resolves.toBe("{}");
    await transport.dispose();
    expect(room.rpc.has("mw.getCameraMetrics")).toBe(false);
  });
});
