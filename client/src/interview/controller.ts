import type { CameraPresence } from "../camera/presence";
import type { MicrophoneSnapshot } from "../media";
import {
  createReportController,
  type ReportController,
} from "../report/controller";
import { createReportEvents, type ReportEvents } from "../report/events";
import { StartError, type InterviewStartClient } from "./api";
import {
  parseControlAck,
  parseCaption,
  parseError,
  parseStatus,
  parseTypedInput,
  type ControlMethod,
  type InterviewStatus,
  type StartResponse,
  type TypedInput,
} from "./protocol";
import {
  createLiveKitTransport,
  type InterviewTransport,
  type TransportEvent,
} from "./transport";

export type InterviewStage =
  | "unavailable"
  | "ready"
  | "starting"
  | "waiting"
  | "active"
  | "reconnecting"
  | "ended"
  | "error";
export type Caption = Readonly<{ id: string; text: string; typed: boolean }>;
export type InterviewSnapshot = Readonly<{
  stage: InterviewStage;
  status: InterviewStatus | null;
  caption: Caption | null;
  ownCaption: Caption | null;
  pending: ControlMethod | null;
  typedPending: boolean;
  audioReady: boolean;
  microphone: MicrophoneSnapshot | null;
  error: string | null;
  notice: string | null;
}>;

export interface InterviewController {
  readonly reports?: ReportController;
  /** Present only when the student opted in to camera feedback (#42). */
  readonly camera?: CameraPresence;
  snapshot(): InterviewSnapshot;
  subscribe(listener: () => void): () => void;
  start(event: Event): Promise<boolean>;
  enableMicrophone(event: Event): Promise<void>;
  control(method: ControlMethod, confirmed?: boolean): Promise<void>;
  sendAnswer(text: string): Promise<boolean>;
  dispose(): Promise<void>;
}

const staleAfter = 15_000;
const controlWait = 6_000;

async function bounded<T>(
  operation: Promise<T>,
  milliseconds: number,
): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    return await Promise.race([
      operation,
      new Promise<never>((_resolve, reject) => {
        timer = setTimeout(
          () => reject(new Error("Interview operation timed out.")),
          milliseconds,
        );
      }),
    ]);
  } finally {
    clearTimeout(timer);
  }
}

export function createInterviewController(options: {
  startClient: InterviewStartClient | null;
  transportFactory?: () => InterviewTransport;
  reportEvents?: ReportEvents;
  camera?: CameraPresence;
}): InterviewController {
  const camera = options.camera;
  const reports = createReportController(
    options.reportEvents ??
      (import.meta.env.PROD ? createReportEvents() : undefined),
  );
  let state: InterviewSnapshot = Object.freeze({
    stage: options.startClient ? "ready" : "unavailable",
    status: null,
    caption: null,
    ownCaption: null,
    pending: null,
    typedPending: false,
    audioReady: false,
    microphone: null,
    error: null,
    notice: null,
  });
  const listeners = new Set<() => void>();
  let transport: InterviewTransport | undefined;
  let binding: StartResponse | undefined;
  let unsubscribeTransport: (() => void) | undefined;
  let unsubscribeMicrophone: (() => void) | undefined;
  let epoch = 0;
  let disposed = false;
  let failed = false;
  let abortStart: AbortController | undefined;
  let staleTimer: ReturnType<typeof setTimeout> | undefined;
  let typedTimer: ReturnType<typeof setTimeout> | undefined;
  let hiddenTimer: ReturnType<typeof setTimeout> | undefined;
  let hiddenAt: number | undefined;
  let typedRevision: number | undefined;
  let lastTyped: TypedInput | undefined;
  let wake: WakeLockSentinel | undefined;
  const segments = new Set<string>();
  const captionTimes = { interviewer: 0, student: 0 };

  function update(patch: Partial<InterviewSnapshot>): void {
    if (disposed) return;
    state = Object.freeze({ ...state, ...patch });
    for (const listener of listeners) listener();
  }

  function terminal(): boolean {
    return disposed || failed || state.stage === "ended";
  }

  function releaseWake(): void {
    const current = wake;
    wake = undefined;
    if (current) void current.release().catch(() => undefined);
  }

  async function acquireWake(): Promise<void> {
    if (
      terminal() ||
      wake ||
      document.visibilityState !== "visible" ||
      !("wakeLock" in navigator)
    )
      return;
    try {
      const current = await navigator.wakeLock.request("screen");
      if (terminal() || document.visibilityState !== "visible") {
        await current.release();
      } else {
        wake = current;
        current.addEventListener("release", () => {
          if (wake === current) wake = undefined;
        });
      }
    } catch {
      // Unsupported browsers and denied wake locks keep the same interview controls.
    }
  }

  function setFreshness(): void {
    clearTimeout(staleTimer);
    if (terminal()) return;
    staleTimer = setTimeout(() => {
      update({
        stage: "reconnecting",
        pending: null,
        typedPending: false,
        error:
          "Waiting for a fresh interview status. Controls will return when the connection is confirmed.",
      });
    }, staleAfter);
  }

  function acceptStatus(status: InterviewStatus): boolean {
    if (terminal() || !binding || status.interviewId !== binding.interviewId)
      return false;
    if (
      state.status &&
      (status.sequence <= state.status.sequence ||
        status.revision < state.status.revision ||
        status.elapsedSec < state.status.elapsedSec)
    )
      return false;
    const ended = status.activity === "ended";
    const stage = ended
      ? "ended"
      : status.connected
        ? "active"
        : "reconnecting";
    const typedDone =
      typedRevision !== undefined && status.revision > typedRevision;
    update({
      status,
      stage,
      error: null,
      ...(typedDone || ended ? { typedPending: false, notice: null } : {}),
      ...(ended
        ? {
            pending: null,
            caption: null,
            ownCaption: null,
            notice:
              "Your interview has ended. Feedback is not available in this milestone.",
          }
        : {}),
    });
    if (typedDone || ended) {
      clearTimeout(typedTimer);
      typedRevision = undefined;
      lastTyped = undefined;
    }
    camera?.observe(status);
    if (status.paused) camera?.pause();
    if (ended) {
      // The camera and its worker stop now; only numeric totals remain for the
      // agent's request and the report.
      camera?.finish();
      reports.preparing();
      epoch++;
      clearTimeout(staleTimer);
      clearTimeout(hiddenTimer);
      segments.clear();
      releaseWake();
      void transport?.microphone.stopMicrophone().catch(() => {
        update({
          error:
            "The interview ended. Close this tab if your microphone indicator remains on.",
        });
      });
    } else setFreshness();
    return true;
  }

  function receive(event: TransportEvent): void {
    if (terminal() || !binding) return;
    if (event.kind === "failed") {
      reports.fail();
      camera?.dispose();
      failed = true;
      epoch++;
      abortStart?.abort();
      clearTimeout(staleTimer);
      clearTimeout(typedTimer);
      clearTimeout(hiddenTimer);
      lastTyped = undefined;
      segments.clear();
      releaseWake();
      update({
        stage: "error",
        pending: null,
        typedPending: false,
        caption: null,
        ownCaption: null,
        audioReady: false,
        notice: null,
        error:
          "The interview connection could not be verified and was closed. Your microphone has been stopped.",
      });
      return;
    }
    if (event.kind !== "message") {
      clearTimeout(staleTimer);
      update({
        stage: "reconnecting",
        pending: null,
        typedPending: false,
        caption: null,
        ownCaption: null,
        error:
          event.kind === "agent_lost"
            ? "Dr. Morgan disconnected. Waiting for a confirmed interview status."
            : "Reconnecting. Your elapsed time will update when the interview confirms the connection.",
      });
      setFreshness();
      return;
    }
    const message = event.message;
    if (message.identity !== binding.agentIdentity) return;
    try {
      if (message.topic === "mw.status") {
        acceptStatus(parseStatus(message.text));
      } else if (message.topic === "mw.error") {
        const error = parseError(message.text);
        if (
          error.interviewId !== binding.interviewId ||
          (state.status && error.sequence < state.status.sequence)
        )
          return;
        clearTimeout(typedTimer);
        update({ error: error.message, pending: null, typedPending: false });
      } else if (message.topic === "lk.transcription") {
        const parsed = parseCaption({
          text: message.text,
          attributes: message.attributes,
        });
        const attrs = parsed.attributes;
        const speaker = attrs["mw.speaker"] as "interviewer" | "student";
        const id = attrs["lk.segment_id"];
        if (
          attrs["mw.interviewId"] !== binding.interviewId ||
          !Number.isSafeInteger(message.timestamp) ||
          message.timestamp < captionTimes[speaker]
        )
          return;
        const key = speaker + ":" + id;
        if (segments.has(key)) return;
        captionTimes[speaker] = message.timestamp;
        segments.add(key);
        // Only the current utterances remain in memory; identifiers bound deduplication.
        if (segments.size > 256)
          segments.delete(segments.values().next().value!);
        const caption = Object.freeze({
          id,
          text: message.text,
          typed: attrs["mw.typed"] === "true",
        });
        update(
          speaker === "interviewer" ? { caption } : { ownCaption: caption },
        );
        if (speaker === "student") camera?.caption(id);
      }
    } catch {
      // Unknown schemas and malformed content never change authoritative UI state.
    }
  }

  function visibilityChanged(): void {
    clearTimeout(hiddenTimer);
    if (document.visibilityState === "hidden") {
      hiddenAt = Date.now();
      releaseWake();
      hiddenTimer = setTimeout(() => {
        if (!terminal() && state.status && !state.status.paused)
          void control("mw.pause");
      }, 30_000);
    } else {
      if (
        hiddenAt !== undefined &&
        Date.now() - hiddenAt >= 30_000 &&
        !state.status?.paused
      )
        void control("mw.pause");
      hiddenAt = undefined;
      if (state.stage === "active") void acquireWake();
    }
  }

  function pageHidden(): void {
    void controller.dispose();
  }

  async function control(
    method: ControlMethod,
    confirmed = false,
  ): Promise<void> {
    const current = state.status;
    if (
      terminal() ||
      !transport ||
      !binding ||
      !current ||
      state.stage !== "active" ||
      state.pending ||
      (method === "mw.end" && !confirmed)
    )
      return;
    const operationEpoch = epoch;
    const requestId = crypto.randomUUID();
    update({ pending: method, error: null, notice: null });
    try {
      if (method === "mw.mute")
        await bounded(transport.microphone.setMuted(true), controlWait);
      const reply = await bounded(
        transport.control(method, {
          schemaVersion: 1,
          interviewId: binding.interviewId,
          requestId,
          expectedRevision: current.revision,
          confirmed: method === "mw.end",
        }),
        controlWait,
      );
      if (operationEpoch !== epoch || terminal()) return;
      const ack = parseControlAck(reply);
      if (
        ack.interviewId !== binding.interviewId ||
        ack.requestId !== requestId
      )
        throw new Error("Invalid acknowledgement.");
      acceptStatus(ack.status);
      if (!ack.accepted) {
        update({
          pending: null,
          error:
            transport.microphone.snapshot().muted !== state.status?.muted
              ? "Your microphone is locally muted, but the interview mute state is not confirmed. Check the status and try again."
              : "The interview could not apply that control. Its current status is shown; you can try again.",
        });
      } else {
        if (method === "mw.unmute")
          await bounded(transport.microphone.setMuted(false), controlWait);
        if (!terminal())
          update({ pending: null, notice: "Control confirmed." });
      }
    } catch {
      if (operationEpoch === epoch && !terminal())
        update({
          pending: null,
          error:
            transport.microphone.snapshot().muted !== state.status?.muted
              ? "Your microphone is locally muted, but the interview mute state is not confirmed. Check the status and try again."
              : "Could not confirm that control. Check the current status before trying again.",
        });
    }
  }

  const controller: InterviewController = {
    reports,
    ...(camera ? { camera } : {}),
    snapshot: () => state,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    async start(event) {
      if (
        disposed ||
        !options.startClient ||
        binding ||
        state.stage === "starting"
      )
        return false;
      document.addEventListener("visibilitychange", visibilityChanged);
      window.addEventListener("pagehide", pageHidden);
      const operationEpoch = ++epoch;
      abortStart = new AbortController();
      let current: InterviewTransport;
      try {
        current = (options.transportFactory ?? createLiveKitTransport)();
      } catch {
        update({
          stage: "error",
          error:
            "This browser could not prepare interview audio. Try a supported browser.",
        });
        return false;
      }
      transport = current;
      // Always answered, so the agent never waits for a timeout: totals when the
      // student opted in and the camera ran, otherwise `{}`.
      current.serveCameraMetrics(() =>
        binding && camera ? camera.metrics(binding.interviewId) : "{}",
      );
      unsubscribeTransport = current.subscribe(receive);
      unsubscribeMicrophone = current.microphone.subscribe(() =>
        update({ microphone: current.microphone.snapshot() }),
      );
      update({ stage: "starting", error: null, notice: null });
      // This invocation precedes all network awaits and remains in the Start gesture.
      const unlocked = current.startAudio().then(
        () => true,
        () => false,
      );
      try {
        const response = await bounded(
          options.startClient.start(abortStart.signal),
          15_000,
        );
        if (operationEpoch !== epoch || disposed) return false;
        binding = response;
        reports.bind(current, response);
        await bounded(current.connect(response), 15_000);
        if (operationEpoch !== epoch || disposed) return false;
        update({
          stage: state.status ? "active" : "waiting",
          microphone: current.microphone.snapshot(),
        });
        camera?.begin();
        setFreshness();
        const audioReady = await bounded(unlocked, controlWait).catch(
          () => false,
        );
        if (operationEpoch !== epoch || terminal()) return false;
        update({ audioReady });
        if (!audioReady)
          update({
            error: "Tap Enable microphone / audio to allow interview sound.",
          });
        await this.enableMicrophone(event);
        void acquireWake();
        return true;
      } catch (error) {
        reports.fail();
        abortStart.abort();
        unsubscribeTransport?.();
        unsubscribeMicrophone?.();
        await bounded(current.dispose(), controlWait).catch(() => undefined);
        if (operationEpoch === epoch && !disposed) {
          binding = undefined;
          update({
            stage: "error",
            error:
              error instanceof StartError && error.code === "sign_in_required"
                ? "Sign in before starting an interview."
                : "Interview start is unavailable. Please try again when setup and access are ready.",
          });
        }
        return false;
      }
    },
    async enableMicrophone(event) {
      if (!transport || terminal()) return;
      const current = transport;
      const operationEpoch = epoch;
      void bounded(current.startAudio(), controlWait).then(
        () => {
          if (operationEpoch === epoch && !terminal())
            update({ audioReady: true, error: null });
        },
        () => {
          if (operationEpoch === epoch && !terminal())
            update({
              audioReady: false,
              error:
                "Audio is blocked. Allow sound in this browser and try again.",
            });
        },
      );
      try {
        await bounded(current.microphone.startMicrophone(event), 15_000);
        if (operationEpoch !== epoch || terminal()) return;
        update({
          error: state.audioReady ? null : state.error,
          microphone: current.microphone.snapshot(),
        });
      } catch {
        if (operationEpoch !== epoch || terminal()) return;
        update({
          microphone: current.microphone.snapshot(),
          notice:
            "Microphone unavailable. You can type your answers, or enable the microphone when ready.",
        });
      }
    },
    control,
    async sendAnswer(text) {
      const current = state.status;
      if (
        terminal() ||
        !transport ||
        !binding ||
        !current ||
        state.stage !== "active" ||
        current.paused ||
        state.typedPending ||
        !text.trim()
      )
        return false;
      let input: TypedInput;
      try {
        input = parseTypedInput({
          schemaVersion: 1,
          interviewId: binding.interviewId,
          requestId:
            lastTyped?.text === text &&
            lastTyped.expectedRevision === current.revision
              ? lastTyped.requestId
              : crypto.randomUUID(),
          expectedRevision: current.revision,
          typed: true,
          text,
        });
      } catch {
        update({ error: "Use an answer between 1 and 4,000 characters." });
        return false;
      }
      const operationEpoch = epoch;
      lastTyped = input;
      typedRevision = current.revision;
      update({
        typedPending: true,
        error: null,
        notice: "Sending your typed answer…",
      });
      try {
        await bounded(transport.sendTyped(input), controlWait);
        if (operationEpoch !== epoch || terminal()) return false;
        update({ notice: "Answer sent. Waiting for Dr. Morgan to respond." });
        clearTimeout(typedTimer);
        typedTimer = setTimeout(() => {
          if (state.typedPending)
            update({
              typedPending: false,
              notice: null,
              error:
                "Your answer was sent, but a response is not confirmed. Check the connection before sending again.",
            });
        }, staleAfter);
        return true;
      } catch {
        if (operationEpoch === epoch && !terminal())
          update({
            typedPending: false,
            notice: null,
            error:
              "Your answer could not be confirmed. It remains here so you can try again.",
          });
        return false;
      }
    },
    async dispose() {
      if (disposed) return;
      disposed = true;
      epoch++;
      abortStart?.abort();
      clearTimeout(staleTimer);
      clearTimeout(typedTimer);
      clearTimeout(hiddenTimer);
      document.removeEventListener("visibilitychange", visibilityChanged);
      window.removeEventListener("pagehide", pageHidden);
      reports.dispose();
      camera?.dispose();
      unsubscribeTransport?.();
      unsubscribeMicrophone?.();
      releaseWake();
      listeners.clear();
      binding = undefined;
      lastTyped = undefined;
      segments.clear();
      state = Object.freeze({
        ...state,
        stage: "ended",
        status: null,
        caption: null,
        ownCaption: null,
        microphone: null,
        pending: null,
        typedPending: false,
        audioReady: false,
        error: null,
        notice: null,
      });
      if (transport)
        await bounded(transport.dispose(), controlWait).catch(() => undefined);
      transport = undefined;
    },
  };
  return controller;
}
