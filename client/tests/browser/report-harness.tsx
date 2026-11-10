import { createRoot } from "react-dom/client";
import { createReportController } from "../../src/report/controller";
import { ReportView } from "../../src/report/ReportView";
import { defaultReportOptions } from "../../src/report/model";
import { FakeInterviewTransport, startResponse } from "../fixtures/interview";
import { deliverReport, syntheticReport } from "../fixtures/report";
import type { EnvelopeStatus } from "../../src/interview/report";
import "../../src/style.css";

const violations: string[] = [];
const events: { type: string; interviewId: string }[] = [];
const urls = new Set<string>();
function blocked(kind: string): never {
  violations.push(kind);
  throw new Error("Synthetic privacy boundary.");
}
const originalFetch = window.fetch.bind(window);
window.fetch = (input, options) => {
  // Yoga's embedded, public WASM data URI is decoded locally, without a request.
  if (
    typeof input === "string" &&
    input.startsWith("data:application/octet-stream;base64,AGFzbQ") &&
    !options?.body
  )
    return originalFetch(input, options);
  const url = new URL(
    input instanceof Request ? input.url : String(input),
    location.href,
  );
  if (
    url.origin === location.origin &&
    [
      "/src/report/assets/NotoSans-Regular.ttf",
      "/src/report/assets/NotoEmoji-Regular.ttf",
    ].includes(url.pathname) &&
    !options?.body
  )
    return originalFetch(input, options);
  return blocked("fetch");
};
XMLHttpRequest.prototype.send = () => blocked("xhr");
Storage.prototype.setItem = () => blocked("storage");
IDBFactory.prototype.open = () => blocked("indexeddb");
if (typeof CacheStorage !== "undefined")
  CacheStorage.prototype.open = () => blocked("cache");
Object.defineProperty(navigator, "sendBeacon", {
  value: () => blocked("beacon"),
});
for (const name of ["WebSocket", "RTCPeerConnection", "MediaRecorder"])
  Object.defineProperty(window, name, {
    value: class {
      constructor() {
        blocked(name);
      }
    },
  });
const originalCreate = URL.createObjectURL.bind(URL);
const originalRevoke = URL.revokeObjectURL.bind(URL);
URL.createObjectURL = (blob) => {
  const url = originalCreate(blob);
  urls.add(url);
  return url;
};
URL.revokeObjectURL = (url) => {
  urls.delete(url);
  originalRevoke(url);
};
const transport = new FakeInterviewTransport();
const controller = createReportController((type, interviewId) =>
  events.push({ type, interviewId }),
);
controller.bind(transport, startResponse);
controller.preparing();
createRoot(document.getElementById("root")!).render(
  <main className="main-content">
    <ReportView controller={controller} options={defaultReportOptions} />
  </main>,
);

window.reportHarness = {
  marker: "SHORTCOAT_REPORT_BROWSER_FIXTURE",
  deliver(status: EnvelopeStatus = "complete", long = false) {
    const base = syntheticReport();
    const transcript = long
      ? [
          ...base.transcript,
          ...Array.from({ length: 16 }, (_, i) => ({
            id: `long_${i}`,
            speaker: "student" as const,
            itemId: null,
            typed: true,
            text: `SYNTHETIC_REPORT_PRIVATE café λ <script>window.reportLeak=1</script> ${"Fictional reflection. ".repeat(70)} END_${i}`,
          })),
        ]
      : base.transcript;
    deliverReport(
      transport,
      syntheticReport({
        status,
        report:
          status === "complete" || status === "partial" ? base.report : null,
        items:
          status === "validation_failed" ? base.report!.feedback.items : [],
        delivery: status === "unavailable" ? null : base.delivery,
        transcript: status === "unavailable" ? [] : transcript,
      }),
    );
  },
  invalid() {
    deliverReport(transport, {
      ...syntheticReport(),
      hiddenRubric: "SYNTHETIC_PRIVATE",
    });
  },
  clear() {
    controller.dispose();
  },
  state() {
    return {
      violations: [...violations],
      events: [...events],
      retained: !!controller.snapshot().envelope,
      activeUrls: urls.size,
      acks: transport.reportAcks.length,
    };
  },
};
declare global {
  interface Window {
    reportHarness: {
      marker: string;
      deliver(status?: EnvelopeStatus, long?: boolean): void;
      invalid(): void;
      clear(): void;
      state(): {
        violations: string[];
        events: { type: string; interviewId: string }[];
        retained: boolean;
        activeUrls: number;
        acks: number;
      };
    };
  }
}
