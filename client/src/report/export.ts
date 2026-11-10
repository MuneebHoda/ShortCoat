import type { ReportDocument } from "./model";

export type PDFTask = Readonly<{ result: Promise<Blob>; cancel(): void }>;

/** An isolated memory lifetime: departure terminates the renderer and its input. */
export function createPDFTask(document: ReportDocument): PDFTask {
  const worker = new Worker(new URL("./pdf.worker.ts", import.meta.url), {
    type: "module",
  });
  let rejectTask: (error: Error) => void;
  const result = new Promise<Blob>((resolve, reject) => {
    rejectTask = reject;
    worker.onmessage = (event: MessageEvent<unknown>) => {
      worker.terminate();
      const data = event.data as { blob?: unknown } | null;
      if (data?.blob instanceof Blob && data.blob.type === "application/pdf")
        resolve(data.blob);
      else reject(new Error("PDF preparation failed."));
    };
    worker.onerror = (event) => {
      event.preventDefault();
      worker.terminate();
      reject(new Error("PDF preparation failed."));
    };
    try {
      worker.postMessage(document);
    } catch {
      worker.terminate();
      reject(new Error("PDF preparation failed."));
    }
  });
  return {
    result,
    cancel() {
      worker.terminate();
      rejectTask(new Error("PDF preparation cancelled."));
    },
  };
}
