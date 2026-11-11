import {
  createReportReceiver,
  type ReportEnvelope,
  type ReportReceiver,
} from "../interview/report";
import type { StartResponse } from "../interview/protocol";
import type { InterviewTransport } from "../interview/transport";
import type { ReportEvents } from "./events";

export type ReportSnapshot = Readonly<{
  phase:
    "unavailable" | "waiting" | "preparing" | "invalid" | "error" | "received";
  envelope: ReportEnvelope | null;
  downloadStarted: boolean;
}>;
export interface ReportController {
  snapshot(): ReportSnapshot;
  subscribe(listener: () => void): () => void;
  bind(transport: InterviewTransport, binding: StartResponse): void;
  preparing(): void;
  fail(): void;
  viewed(): void;
  downloaded(): void;
  dispose(): void;
}

export function createReportController(
  events?: ReportEvents,
): ReportController {
  let state: ReportSnapshot = Object.freeze({
    phase: "unavailable",
    envelope: null,
    downloadStarted: false,
  });
  let receiver: ReportReceiver | undefined;
  let unsubscribe: (() => void) | undefined;
  let disposed = false;
  let viewed = false;
  const listeners = new Set<() => void>();
  function update(patch: Partial<ReportSnapshot>) {
    if (disposed) return;
    state = Object.freeze({ ...state, ...patch });
    for (const listener of listeners) listener();
  }
  function emit(type: "report_viewed" | "pdf_downloaded") {
    if (state.envelope) {
      try {
        events?.(type, state.envelope.interviewId);
      } catch {
        /* Metadata cannot break the report. */
      }
    }
  }
  return {
    snapshot: () => state,
    subscribe(listener) {
      if (disposed) return () => undefined;
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    bind(transport, binding) {
      if (disposed || state.envelope || (receiver && state.phase !== "error"))
        return;
      // A failed start can be retried with a new transport. Retire the failed
      // receiver before accepting anything from that replacement connection.
      receiver?.dispose();
      unsubscribe?.();
      update({ phase: "waiting" });
      receiver = createReportReceiver(transport, binding, () =>
        update({ phase: "invalid" }),
      );
      receiver.subscribe((envelope) => update({ phase: "received", envelope }));
      unsubscribe = transport.subscribe((event) => {
        if (
          !state.envelope &&
          (event.kind === "failed" || event.kind === "agent_lost")
        ) {
          update({ phase: "error" });
        }
      });
    },
    preparing() {
      if (!state.envelope && state.phase === "waiting")
        update({ phase: "preparing" });
    },
    fail() {
      if (!state.envelope) update({ phase: "error" });
    },
    viewed() {
      if (disposed || viewed || !state.envelope) return;
      viewed = true;
      emit("report_viewed");
    },
    downloaded() {
      if (disposed || !state.envelope || state.downloadStarted) return;
      update({ downloadStarted: true });
      emit("pdf_downloaded");
    },
    dispose() {
      if (disposed) return;
      receiver?.dispose();
      receiver = undefined;
      unsubscribe?.();
      unsubscribe = undefined;
      update({ phase: "unavailable", envelope: null, downloadStarted: false });
      disposed = true;
      listeners.clear();
    },
  };
}
