import type { MicrophoneController, MicrophoneSnapshot } from "../../src/media";
import {
  parseControlRequest,
  parseTypedInput,
  parseStartResponse,
  parseStatus,
  type ControlMethod,
  type ControlRequest,
  type InterviewStatus,
  type StartResponse,
  type TypedInput,
} from "../../src/interview/protocol";
import examples from "./interview_protocol.json";
import type { ReportAck } from "../../src/interview/report";
import type {
  InterviewMessage,
  InterviewTransport,
  TransportEvent,
} from "../../src/interview/transport";

export const startResponse = parseStartResponse(
  examples.cases.find((item) => item.name === "valid_start")?.value,
);
export const interviewId = startResponse.interviewId;
export const initialStatus = parseStatus(
  examples.cases.find((item) => item.name === "valid_status")?.value,
);

export class FakeMicrophone implements MicrophoneController {
  state: MicrophoneSnapshot = { status: "idle", muted: false, error: null };
  listeners = new Set<() => void>();
  denied = false;
  starts = 0;
  stops = 0;
  disposals = 0;
  snapshot = () => this.state;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };
  update(patch: Partial<MicrophoneSnapshot>) {
    this.state = { ...this.state, ...patch };
    for (const listener of this.listeners) listener();
  }
  async startMicrophone(_event?: Event, connected?: Promise<void>) {
    this.starts++;
    if (this.denied) {
      this.update({ status: "error", error: "microphone_denied" });
      throw new Error("SYNTHETIC_PRIVATE_FAILURE");
    }
    this.update({ status: "requesting", error: null });
    await connected;
    if (this.state.status !== "disposed")
      this.update({ status: "active", error: null });
  }
  replaceMicrophone = () => this.startMicrophone();
  async setMuted(muted: boolean) {
    this.update({ muted });
  }
  async stopMicrophone() {
    this.stops++;
    this.update({ status: "idle" });
  }
  async dispose() {
    this.disposals++;
    this.update({ status: "disposed" });
  }
}

export class FakeInterviewTransport implements InterviewTransport {
  microphone: MicrophoneController;
  listeners = new Set<(event: TransportEvent) => void>();
  controls: { method: ControlMethod; request: ControlRequest }[] = [];
  typed: TypedInput[] = [];
  reportAcks: ReportAck[] = [];
  reportAckFailure = false;
  state = { ...initialStatus };
  operations: string[] = [];
  lostAck = false;
  hangControl = false;
  typedFailure = false;
  disposed = false;
  connected = false;
  constructor(microphone: MicrophoneController = new FakeMicrophone()) {
    this.microphone = microphone;
  }
  async startAudio() {
    this.operations.push("audio-unlock");
  }
  async connect(response: StartResponse) {
    this.operations.push("connect");
    this.connected = response.interviewId === interviewId;
    this.status();
  }
  subscribe(listener: (event: TransportEvent) => void) {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }
  emit(event: TransportEvent) {
    for (const listener of this.listeners) listener(event);
  }
  message(
    topic: InterviewMessage["topic"],
    value: unknown,
    identity = startResponse.agentIdentity,
    attributes: Record<string, string> = {},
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
  status(patch: Partial<InterviewStatus> = {}) {
    this.state = { ...this.state, sequence: this.state.sequence + 1, ...patch };
    this.message("mw.status", this.state);
  }
  caption(
    text: string,
    speaker: "interviewer" | "student" = "interviewer",
    id = "segment_" + crypto.randomUUID(),
    typed = false,
  ) {
    this.message("lk.transcription", text, startResponse.agentIdentity, {
      "lk.segment_id": id,
      "lk.transcription_final": "true",
      "mw.interviewId": interviewId,
      "mw.speaker": speaker,
      "mw.typed": String(typed),
    });
  }
  async control(method: ControlMethod, raw: ControlRequest) {
    const request = parseControlRequest(raw);
    this.controls.push({ method, request });
    if (this.hangControl) return new Promise<string>(() => undefined);
    const valid =
      request.interviewId === interviewId &&
      request.expectedRevision === this.state.revision &&
      this.state.phase !== "ended";
    if (valid) {
      this.state = {
        ...this.state,
        sequence: this.state.sequence + 1,
        revision: this.state.revision + 1,
      };
      if (method === "mw.pause")
        this.state = { ...this.state, paused: true, activity: "paused" };
      if (method === "mw.resume")
        this.state = { ...this.state, paused: false, activity: "listening" };
      if (method === "mw.mute") this.state.muted = true;
      if (method === "mw.unmute") this.state.muted = false;
      if (method === "mw.end" && request.confirmed)
        this.state = {
          ...this.state,
          phase: "ended",
          activity: "ended",
          reason: "user_ended",
        };
    }
    if (this.lostAck) throw new Error("SYNTHETIC_PRIVATE_FAILURE");
    return JSON.stringify({
      schemaVersion: 1,
      interviewId,
      requestId: request.requestId,
      accepted: valid,
      code: valid ? "accepted" : "stale",
      status: this.state,
    });
  }
  async sendTyped(raw: TypedInput) {
    const input = parseTypedInput(raw);
    if (
      input.interviewId !== interviewId ||
      input.expectedRevision !== this.state.revision
    )
      throw new Error("SYNTHETIC_PRIVATE_FAILURE");
    this.typed.push(input);
    if (this.typedFailure) throw new Error("SYNTHETIC_PRIVATE_FAILURE");
  }
  cameraReply: (() => string) | undefined;
  serveCameraMetrics(reply: () => string) {
    this.cameraReply = reply;
  }
  async acknowledgeReport(ack: ReportAck) {
    this.reportAcks.push(ack);
    if (this.reportAckFailure) throw new Error("SYNTHETIC_PRIVATE_FAILURE");
    return JSON.stringify({ ...ack, code: "accepted" });
  }
  async dispose() {
    this.disposed = true;
    this.listeners.clear();
    await this.microphone.dispose();
  }
}
