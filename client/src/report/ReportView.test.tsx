import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  FakeInterviewTransport,
  startResponse,
} from "../../tests/fixtures/interview";
import { deliverReport, syntheticReport } from "../../tests/fixtures/report";
import { createReportController } from "./controller";
import { ReportView } from "./ReportView";

const renderer = vi.hoisted(() => vi.fn());
const cancel = vi.hoisted(() => vi.fn());
vi.mock("./export", () => ({
  createPDFTask: (...args: unknown[]) => ({
    result: renderer(...args),
    cancel,
  }),
}));
beforeEach(() => {
  cancel.mockClear();
  renderer
    .mockReset()
    .mockResolvedValue(
      new Blob(["synthetic pdf"], { type: "application/pdf" }),
    );
  vi.stubGlobal(
    "URL",
    class extends URL {
      static createObjectURL = vi.fn(() => "blob:synthetic-report");
      static revokeObjectURL = vi.fn();
    },
  );
});
afterEach(() => vi.unstubAllGlobals());
function setup(report = syntheticReport()) {
  const events = vi.fn();
  const controller = createReportController(events);
  const transport = new FakeInterviewTransport();
  controller.bind(transport, startResponse);
  const view = render(
    <StrictMode>
      <ReportView controller={controller} />
    </StrictMode>,
  );
  act(() => deliverReport(transport, report));
  return { ...view, events, controller, transport };
}

describe("report view and user-owned export", () => {
  it("renders public feedback safely as text and preserves unload warning before download", () => {
    const base = syntheticReport();
    const attack =
      '<img src=x onerror="alert(1)"> <script>window.leak=1</script> & café λ';
    const report = {
      ...base.report!,
      feedback: {
        ...base.report!.feedback,
        items: [
          {
            ...base.report!.feedback.items[0],
            answerSummary: attack,
            sampleAnswer: "Synthetic fuller answer.",
          },
        ],
      },
    };
    const { container } = setup(syntheticReport({ report }));
    expect(screen.getByText(attack)).toBeTruthy();
    expect(container.querySelectorAll("script,img")).toHaveLength(0);
    expect(screen.getByText("Full sample answer")).toBeTruthy();
    expect(container.textContent).not.toContain("Weighted average");
    expect(
      window.dispatchEvent(new Event("beforeunload", { cancelable: true })),
    ).toBe(false);
    expect(screen.getByText(/not a prediction of match results/)).toBeTruthy();
  });
  it("records view once, prepares in memory, records download request once and revokes URLs on leave", async () => {
    const { events, transport, controller, unmount } = setup();
    act(() => deliverReport(transport));
    expect(events.mock.calls).toEqual([
      ["report_viewed", startResponse.interviewId],
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Download PDF" }));
    const link = await screen.findByRole("link", { name: "Download PDF" });
    expect(events).toHaveBeenCalledTimes(1);
    expect(link.getAttribute("download")).toMatch(
      /^Matchwise-Report-Internal-Medicine-\d{4}-\d{2}-\d{2}\.pdf$/,
    );
    expect(
      screen
        .getByRole("link", { name: "Open PDF in a new tab" })
        .getAttribute("rel"),
    ).toBe("noopener noreferrer");
    link.addEventListener("click", (event) => event.preventDefault());
    fireEvent.click(link);
    fireEvent.click(link);
    expect(events.mock.calls).toEqual([
      ["report_viewed", startResponse.interviewId],
      ["pdf_downloaded", startResponse.interviewId],
    ]);
    expect(screen.getByText(/cannot verify a file was saved/)).toBeTruthy();
    expect(
      window.dispatchEvent(new Event("beforeunload", { cancelable: true })),
    ).toBe(true);
    unmount();
    await waitFor(() =>
      expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:synthetic-report"),
    );
    expect(controller.snapshot().envelope).toBeNull();
  });
  it("reports PDF failure without leaking error text or a false download event, then permits retry", async () => {
    renderer.mockRejectedValueOnce(new Error("PRIVATE_RENDERER_FAILURE"));
    const { events, container } = setup();
    fireEvent.click(screen.getByRole("button", { name: "Download PDF" }));
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(container.textContent).not.toContain("PRIVATE_RENDERER_FAILURE");
    expect(events).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Download PDF" }));
    expect(
      await screen.findByRole("link", { name: "Download PDF" }),
    ).toBeTruthy();
  });
  it("drops a late export result when leaving during rendering", async () => {
    let resolve!: (blob: Blob) => void;
    renderer.mockReturnValue(
      new Promise<Blob>((done) => {
        resolve = done;
      }),
    );
    const { unmount, controller } = setup();
    fireEvent.click(screen.getByRole("button", { name: "Download PDF" }));
    await waitFor(() => expect(renderer).toHaveBeenCalled());
    unmount();
    await act(async () => {
      resolve(new Blob(["synthetic"]));
    });
    expect(URL.createObjectURL).not.toHaveBeenCalled();
    expect(controller.snapshot().envelope).toBeNull();
    expect(cancel).toHaveBeenCalled();
  });
  it("makes preparation, invalid and terminal failure states explicit", () => {
    const controller = createReportController();
    const transport = new FakeInterviewTransport();
    controller.bind(transport, startResponse);
    controller.preparing();
    render(<ReportView controller={controller} />);
    expect(
      screen.getByRole("heading", { name: "Preparing your report" }),
    ).toBeTruthy();
    act(() => deliverReport(transport, { ...syntheticReport(), report: null }));
    expect(
      screen.getByRole("heading", { name: "Report could not be validated" }),
    ).toBeTruthy();
    act(() => controller.fail());
    expect(
      screen.getByRole("heading", { name: "Report delivery ended" }),
    ).toBeTruthy();
  });
});
