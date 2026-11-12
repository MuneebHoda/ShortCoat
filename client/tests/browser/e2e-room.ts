import type { MicrophoneController } from "../../src/media";
import {
  ERROR_MESSAGES,
  parseControlRequest,
  parseTypedInput,
  type ControlMethod,
  type InterviewStatus,
  type StartResponse,
  type TypedInput,
} from "../../src/interview/protocol";
import {
  REPORT_TOPIC,
  parseReportAck,
  type ReportAck,
} from "../../src/interview/report";
import type {
  InterviewMessage,
  InterviewTransport,
  TransportEvent,
} from "../../src/interview/transport";

/**
 * Deterministic stand-in for the LiveKit room plus the agent on its far side.
 * It speaks only the documented public topics (#38/#39 contracts) and never
 * opens a socket, peer connection or media publication of its own. Interviewer
 * speech, model output and provider failures are scripted by the test; the
 * real speech, model and avatar providers are agent-side and never loaded.
 */
export const SYNTHETIC_LIVEKIT_URL = "wss://synthetic-room.invalid";
export const HEARTBEAT_MS = 4_000;

export type RoomRecord = {
  interviewId: string | null;
  operations: string[];
  controls: { method: ControlMethod; code: string; confirmed: boolean }[];
  typed: { requestId: string; revision: number; characters: number }[];
  acks: ReportAck[];
  disposed: boolean;
};

export class ScriptedRoom implements InterviewTransport {
  readonly microphone: MicrophoneController;
  readonly record: RoomRecord = {
    interviewId: null,
    operations: [],
    controls: [],
    typed: [],
    acks: [],
    disposed: false,
  };
  hangControl = false;
  lostAck = false;
  heartbeatPaused = false;
  private binding: StartResponse | undefined;
  private state: InterviewStatus | undefined;
  private readonly listeners = new Set<(event: TransportEvent) => void>();
  private readonly accepted = new Map<string, string>();
  private heartbeat: ReturnType<typeof setInterval> | undefined;
  private readonly timers = new Set<ReturnType<typeof setTimeout>>();
  private segment = 0;

  constructor(microphone: MicrophoneController) {
    this.microphone = microphone;
  }

  async startAudio() {
    this.record.operations.push("audio-unlock");
  }

  async connect(binding: StartResponse) {
    if (this.record.disposed) throw new Error("Synthetic room disposed.");
    // The real room would dial this URL; the scripted room only checks it was issued.
    if (binding.livekitUrl !== SYNTHETIC_LIVEKIT_URL)
      throw new Error("Unexpected room.");
    this.binding = binding;
    this.record.interviewId = binding.interviewId;
    this.record.operations.push("connect");
    this.state = {
      schemaVersion: 1,
      interviewId: binding.interviewId,
      sequence: 0,
      revision: 0,
      phase: "open",
      elapsedSec: 0,
      paused: false,
      muted: false,
      connected: true,
      activity: "speaking",
      avatarMode: "none",
      reason: null,
    };
    this.status();
    this.caption(
      "Welcome. I am Dr. Morgan, an AI practice interviewer. Please tell me about yourself.",
    );
    // The agent publishes mw.status every few seconds; pauses freeze elapsed time.
    this.heartbeat = setInterval(() => {
      if (!this.state || this.heartbeatPaused || this.state.phase === "ended")
        return;
      this.status({
        elapsedSec:
          this.state.elapsedSec + (this.state.paused ? 0 : HEARTBEAT_MS / 1000),
      });
    }, HEARTBEAT_MS);
  }

  subscribe(listener: (event: TransportEvent) => void) {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  emit(event: TransportEvent) {
    if (this.record.disposed) return;
    for (const listener of [...this.listeners]) listener(event);
  }

  message(
    topic: InterviewMessage["topic"],
    value: unknown,
    attributes: Record<string, string> = {},
    identity = this.binding?.agentIdentity ?? "agent-unbound",
    timestamp = Date.now(),
  ) {
    this.emit({
      kind: "message",
      message: {
        topic,
        identity,
        text: typeof value === "string" ? value : JSON.stringify(value),
        attributes,
        timestamp,
      },
    });
  }

  snapshot(): InterviewStatus | undefined {
    return this.state;
  }

  status(patch: Partial<InterviewStatus> = {}) {
    if (!this.state) return;
    this.state = { ...this.state, ...patch, sequence: this.state.sequence + 1 };
    this.message("mw.status", this.state);
  }

  /** Publishes an already-stale status, as a delayed packet would arrive. */
  staleStatus(patch: Partial<InterviewStatus>) {
    if (!this.state) return;
    this.message("mw.status", { ...this.state, ...patch, sequence: 0 });
  }

  caption(
    text: string,
    speaker: "interviewer" | "student" = "interviewer",
    options: { id?: string; typed?: boolean; timestamp?: number } = {},
  ): string {
    const id = options.id ?? `segment_${++this.segment}`;
    this.message(
      "lk.transcription",
      text,
      {
        "lk.segment_id": id,
        "lk.transcription_final": "true",
        "mw.interviewId": this.binding?.interviewId ?? "",
        "mw.speaker": speaker,
        "mw.typed": String(options.typed ?? false),
      },
      undefined,
      options.timestamp,
    );
    return id;
  }

  error(
    code: keyof typeof ERROR_MESSAGES,
    message: string = ERROR_MESSAGES[code],
  ) {
    if (!this.binding || !this.state) return;
    this.message("mw.error", {
      schemaVersion: 1,
      interviewId: this.binding.interviewId,
      sequence: this.state.sequence,
      code,
      message,
    });
  }

  end(reason: NonNullable<InterviewStatus["reason"]>) {
    this.status({
      phase: "ended",
      activity: "ended",
      reason,
      paused: false,
      connected: true,
    });
  }

  report(envelope: unknown, deliveryId: string, interviewId?: string) {
    this.message(REPORT_TOPIC, envelope, {
      "mw.schemaVersion": "1",
      "mw.interviewId": interviewId ?? this.binding?.interviewId ?? "",
      "mw.deliveryId": deliveryId,
    });
  }

  async control(method: ControlMethod, raw: unknown): Promise<string> {
    const request = parseControlRequest(raw);
    if (!this.binding || !this.state)
      throw new Error("Synthetic room unbound.");
    if (this.hangControl) {
      this.record.controls.push({
        method,
        code: "unanswered",
        confirmed: request.confirmed,
      });
      return new Promise<string>(() => undefined);
    }
    let code: string;
    const previous = this.accepted.get(request.requestId);
    if (previous === method) code = "duplicate";
    else if (this.state.phase === "ended") code = "ended";
    else if (request.interviewId !== this.binding.interviewId) code = "stale";
    else if (request.expectedRevision !== this.state.revision) code = "stale";
    else if (method === "mw.end" && !request.confirmed) code = "invalid_state";
    else {
      code = "accepted";
      this.accepted.set(request.requestId, method);
      const changes: Record<ControlMethod, Partial<InterviewStatus>> = {
        "mw.pause": { paused: true, activity: "paused" },
        "mw.resume": { paused: false, activity: "listening" },
        "mw.mute": { muted: true },
        "mw.unmute": { muted: false },
        "mw.end": {
          phase: "ended",
          activity: "ended",
          reason: "user_ended",
          paused: false,
        },
      };
      this.state = {
        ...this.state,
        ...changes[method],
        revision: this.state.revision + 1,
        sequence: this.state.sequence + 1,
      };
    }
    this.record.controls.push({ method, code, confirmed: request.confirmed });
    if (this.lostAck) throw new Error("Synthetic acknowledgement lost.");
    return JSON.stringify({
      schemaVersion: 1,
      interviewId: this.binding.interviewId,
      requestId: request.requestId,
      accepted: code === "accepted" || code === "duplicate",
      code,
      status: this.state,
    });
  }

  async sendTyped(raw: TypedInput): Promise<void> {
    const input = parseTypedInput(raw);
    if (
      !this.binding ||
      !this.state ||
      input.interviewId !== this.binding.interviewId ||
      input.expectedRevision !== this.state.revision
    )
      throw new Error("Synthetic typed input rejected.");
    // Only the shape is recorded; the synthetic answer itself stays in the page.
    this.record.typed.push({
      requestId: input.requestId,
      revision: input.expectedRevision,
      characters: [...input.text].length,
    });
    const timer = setTimeout(() => {
      this.timers.delete(timer);
      if (this.record.disposed || !this.state) return;
      this.caption(input.text, "student", { typed: true });
      this.caption("Thank you. What did you learn from that experience?");
      this.status({ revision: this.state.revision + 1, activity: "listening" });
    }, 0);
    this.timers.add(timer);
  }

  // The scripted agent may read camera totals (#42); without an opt-in this is "{}".
  cameraReply: (() => string) | undefined;
  serveCameraMetrics(reply: () => string): void {
    this.cameraReply = reply;
  }
  async acknowledgeReport(raw: ReportAck): Promise<string> {
    const ack = parseReportAck(raw);
    this.record.acks.push(ack);
    return JSON.stringify({ ...ack, code: "accepted" });
  }

  async dispose() {
    if (this.record.disposed) return;
    this.record.disposed = true;
    this.record.operations.push("dispose");
    clearInterval(this.heartbeat);
    for (const timer of this.timers) clearTimeout(timer);
    this.timers.clear();
    this.listeners.clear();
    await this.microphone.dispose();
  }
}
