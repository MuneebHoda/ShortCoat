import { renderReportPDF } from "./pdf";
import type { ReportDocument } from "./model";

const scope = self as unknown as {
  onmessage: ((event: MessageEvent<ReportDocument>) => void) | null;
  postMessage(value: { blob: Blob } | { failed: true }): void;
};
scope.onmessage = (event) => {
  scope.onmessage = null;
  void renderReportPDF(event.data).then(
    (blob) => scope.postMessage({ blob }),
    () => scope.postMessage({ failed: true }),
  );
};
