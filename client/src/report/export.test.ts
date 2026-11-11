import { afterEach, describe, expect, it, vi } from "vitest";
import { createPDFTask } from "./export";
import { buildReportDocument, defaultReportOptions } from "./model";
import { syntheticReport } from "../../tests/fixtures/report";

class FakeWorker {
  static current: FakeWorker;
  onmessage?: (event: MessageEvent) => void;
  onerror?: (event: Event) => void;
  terminate = vi.fn();
  postMessage = vi.fn();
  constructor() {
    FakeWorker.current = this;
  }
}
afterEach(() => vi.unstubAllGlobals());
function task() {
  vi.stubGlobal("Worker", FakeWorker);
  return createPDFTask(
    buildReportDocument(syntheticReport(), defaultReportOptions),
  );
}
describe("isolated PDF worker lifetime", () => {
  it("returns only a PDF blob and terminates its content owner", async () => {
    const operation = task();
    const blob = new Blob(["synthetic"], { type: "application/pdf" });
    FakeWorker.current.onmessage!(
      new MessageEvent("message", { data: { blob } }),
    );
    expect(await operation.result).toBe(blob);
    expect(FakeWorker.current.terminate).toHaveBeenCalledTimes(1);
  });
  it("terminates an in-progress export on departure", async () => {
    const operation = task();
    operation.cancel();
    await expect(operation.result).rejects.toThrow(
      "PDF preparation cancelled.",
    );
    expect(FakeWorker.current.terminate).toHaveBeenCalledTimes(1);
  });
  it("does not propagate private worker diagnostics or malformed output", async () => {
    const operation = task();
    const event = new ErrorEvent("error", {
      message: "SYNTHETIC_PRIVATE_WORKER",
      cancelable: true,
    });
    FakeWorker.current.onerror!(event);
    await expect(operation.result).rejects.toThrow("PDF preparation failed.");
    expect(event.defaultPrevented).toBe(true);
    const malformed = task();
    FakeWorker.current.onmessage!(
      new MessageEvent("message", { data: { blob: "SYNTHETIC_PRIVATE" } }),
    );
    await expect(malformed.result).rejects.toThrow("PDF preparation failed.");
  });
});
