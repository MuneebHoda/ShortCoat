import {
  Room,
  RoomEvent,
  RpcError,
  Track,
  type RemoteParticipant,
  type RemoteTrackPublication,
  type TextStreamReader,
} from "livekit-client";

import {
  createMicrophoneController,
  type MicrophoneController,
} from "../media";
import type {
  ControlMethod,
  ControlRequest,
  StartResponse,
  TypedInput,
} from "./protocol";
import { CAMERA_METRICS_METHOD } from "../camera/metrics";
import {
  REPORT_ACK_METHOD,
  REPORT_ENVELOPE_MAX_BYTES,
  REPORT_TOPIC,
  type ReportAck,
} from "./report";

export type InterviewMessage = Readonly<{
  topic: "mw.status" | "mw.error" | "lk.transcription" | typeof REPORT_TOPIC;
  identity: string;
  text: string;
  timestamp: number;
  attributes: Readonly<Record<string, string>>;
}>;

export type TransportEvent =
  | { kind: "playback"; ready: boolean }
  | { kind: "message"; message: InterviewMessage }
  | {
      kind:
        | "reconnecting"
        | "reconnected"
        | "disconnected"
        | "agent_lost"
        | "failed";
    };

export interface InterviewTransport {
  readonly microphone: MicrophoneController;
  startAudio(): Promise<void>;
  connect(binding: StartResponse): Promise<void>;
  subscribe(listener: (event: TransportEvent) => void): () => void;
  control(method: ControlMethod, request: ControlRequest): Promise<string>;
  sendTyped(input: TypedInput): Promise<void>;
  /** Sent only after the whole report envelope has been validated (#39). */
  acknowledgeReport(ack: ReportAck): Promise<string>;
  /**
   * Answer `mw.getCameraMetrics` (#42) for the bound agent only. The reply holds
   * numeric totals or `{}`; it never carries frames or landmarks.
   */
  serveCameraMetrics(reply: () => string): void;
  dispose(): Promise<void>;
}

export function createLiveKitTransport(): InterviewTransport {
  const room = new Room({ adaptiveStream: true, dynacast: true });
  const microphone = createMicrophoneController(room);
  const listeners = new Set<(event: TransportEvent) => void>();
  const reads = new Set<AbortController>();
  const audio = new Set<HTMLMediaElement>();
  let binding: StartResponse | undefined;
  let disposed = false;
  let disposal: Promise<void> | undefined;
  let cameraReply: (() => string) | undefined;

  const emit = (event: TransportEvent) => {
    if (!disposed) for (const listener of listeners) listener(event);
  };

  function rejectStream(): void {
    if (disposed) return;
    emit({ kind: "failed" });
    // Pinned SDK reader abort/return only release its lock. Public room disposal
    // clears incoming stream controllers; do not retain an unread stream buffer.
    void transport.dispose().catch(() => undefined);
  }

  async function receive(
    topic: InterviewMessage["topic"],
    reader: TextStreamReader,
    identity: string,
  ): Promise<void> {
    if (disposed) return;
    if (!binding || identity !== binding.agentIdentity) {
      rejectStream();
      return;
    }
    const abort = new AbortController();
    let timedOut = false;
    reads.add(abort);
    const timeout = setTimeout(
      () => {
        timedOut = true;
        abort.abort();
      },
      topic === "lk.transcription"
        ? 250_000
        : topic === REPORT_TOPIC
          ? 30_000
          : 8_000,
    );
    const byteLimit =
      topic === "lk.transcription"
        ? 32_768
        : topic === REPORT_TOPIC
          ? REPORT_ENVELOPE_MAX_BYTES
          : 4_096;
    try {
      if (reader.info.size !== undefined && reader.info.size > byteLimit) {
        rejectStream();
        return;
      }
      let text = "";
      let bytes = 0;
      for await (const chunk of reader.withAbortSignal(abort.signal)) {
        bytes += new TextEncoder().encode(chunk).length;
        if (bytes > byteLimit) {
          rejectStream();
          return;
        }
        text += chunk;
      }
      if (abort.signal.aborted || disposed) return;
      emit({
        kind: "message",
        message: {
          topic,
          identity,
          text,
          timestamp: reader.info.timestamp,
          attributes: { ...reader.info.attributes },
        },
      });
    } catch {
      // Malformed, incomplete and cancelled streams never become UI content.
      if (timedOut || !abort.signal.aborted) rejectStream();
    } finally {
      clearTimeout(timeout);
      abort.abort();
      reads.delete(abort);
    }
  }

  const topics = [
    "mw.status",
    "mw.error",
    "lk.transcription",
    REPORT_TOPIC,
  ] as const;
  for (const topic of topics) {
    room.registerTextStreamHandler(topic, (reader, participant) => {
      void receive(topic, reader, participant.identity);
    });
  }

  function subscribeAudio(
    publication: RemoteTrackPublication,
    participant: RemoteParticipant,
  ): void {
    if (
      participant.identity === binding?.agentIdentity &&
      publication.kind === Track.Kind.Audio
    ) {
      publication.setSubscribed(true);
    }
  }

  room.registerRpcMethod(CAMERA_METRICS_METHOD, async (data) => {
    // Only the agent bound to this interview may read the totals; anyone else gets
    // a fixed error and no payload is read.
    if (disposed || !binding || data.callerIdentity !== binding.agentIdentity)
      throw new RpcError(RpcError.ErrorCode.APPLICATION_ERROR, "unavailable");
    try {
      return cameraReply?.() ?? "{}";
    } catch {
      return "{}";
    }
  });

  room.on(RoomEvent.AudioPlaybackStatusChanged, () =>
    emit({ kind: "playback", ready: room.canPlaybackAudio }),
  );
  room.on(RoomEvent.TrackPublished, subscribeAudio);
  room.on(RoomEvent.ParticipantConnected, (participant) => {
    for (const publication of participant.trackPublications.values()) {
      subscribeAudio(publication, participant);
    }
  });
  room.on(RoomEvent.TrackSubscribed, (track, _publication, participant) => {
    if (
      participant.identity !== binding?.agentIdentity ||
      track.kind !== Track.Kind.Audio
    )
      return;
    const element = track.attach();
    element.hidden = true;
    element.setAttribute("aria-hidden", "true");
    document.body.append(element);
    audio.add(element);
  });
  room.on(RoomEvent.TrackUnsubscribed, (track) => {
    for (const element of track.detach()) {
      element.remove();
      audio.delete(element);
    }
  });
  room.on(RoomEvent.Reconnecting, () => {
    for (const read of reads) read.abort();
    emit({ kind: "reconnecting" });
  });
  room.on(RoomEvent.Reconnected, () => emit({ kind: "reconnected" }));
  room.on(RoomEvent.Disconnected, () => emit({ kind: "disconnected" }));
  room.on(RoomEvent.ParticipantDisconnected, (participant) => {
    if (participant.identity === binding?.agentIdentity)
      emit({ kind: "agent_lost" });
  });

  const transport: InterviewTransport = {
    microphone,
    async startAudio() {
      await room.startAudio();
      if (!room.canPlaybackAudio) throw new Error("Sound is blocked.");
    },
    async connect(value) {
      if (disposed) throw new Error("Interview unavailable.");
      binding = value;
      await room.connect(value.livekitUrl, value.participantToken, {
        autoSubscribe: false,
      });
      if (disposed) {
        await room.disconnect();
        throw new Error("Interview unavailable.");
      }
      for (const participant of room.remoteParticipants.values()) {
        for (const publication of participant.trackPublications.values()) {
          subscribeAudio(publication, participant);
        }
      }
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    async control(method, request) {
      if (!binding || disposed) throw new Error("Interview unavailable.");
      return room.localParticipant.performRpc({
        destinationIdentity: binding.agentIdentity,
        method,
        payload: JSON.stringify(request),
        responseTimeout: 5_000,
      });
    },
    async acknowledgeReport(ack) {
      if (!binding || disposed) throw new Error("Interview unavailable.");
      return room.localParticipant.performRpc({
        destinationIdentity: binding.agentIdentity,
        method: REPORT_ACK_METHOD,
        payload: JSON.stringify(ack),
        responseTimeout: 5_000,
      });
    },
    serveCameraMetrics(reply) {
      if (!disposed) cameraReply = reply;
    },
    async sendTyped(input) {
      if (!binding || disposed) throw new Error("Interview unavailable.");
      await room.localParticipant.sendText(input.text, {
        topic: "lk.chat",
        destinationIdentities: [binding.agentIdentity],
        attributes: {
          "mw.schemaVersion": "1",
          "mw.interviewId": input.interviewId,
          "mw.requestId": input.requestId,
          "mw.revision": String(input.expectedRevision),
          "mw.typed": "true",
        },
      });
    },
    dispose() {
      if (disposal) return disposal;
      disposed = true;
      for (const read of reads) read.abort();
      reads.clear();
      listeners.clear();
      for (const topic of topics) {
        room.unregisterTextStreamHandler(topic);
      }
      cameraReply = undefined;
      room.unregisterRpcMethod(CAMERA_METRICS_METHOD);
      disposal = (async () => {
        // #8 stops capture synchronously; a stalled room disconnect cannot delay it.
        const cleanup = Promise.allSettled([
          microphone.dispose(),
          room.disconnect(),
        ]);
        for (const element of audio) element.remove();
        audio.clear();
        binding = undefined;
        let timer: ReturnType<typeof setTimeout> | undefined;
        try {
          const outcomes = await Promise.race([
            cleanup,
            new Promise<null>((resolve) => {
              timer = setTimeout(() => resolve(null), 5_000);
            }),
          ]);
          if (
            !outcomes ||
            outcomes.some((result) => result.status === "rejected")
          ) {
            throw new Error("Interview cleanup did not complete.");
          }
        } finally {
          clearTimeout(timer);
          room.removeAllListeners();
        }
      })();
      return disposal;
    },
  };
  return transport;
}
