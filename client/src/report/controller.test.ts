import { describe, expect, it, vi } from "vitest";
import {
  FakeInterviewTransport,
  startResponse,
} from "../../tests/fixtures/interview";
import { deliverReport, syntheticReport } from "../../tests/fixtures/report";
import { createReportController } from "./controller";
import { createReportEvents } from "./events";
import { createInterviewController } from "../interview/controller";

describe("memory-only report ownership", () => {
  it("acknowledges valid resends while emitting view/download metadata once", () => {
    const events = vi.fn();
    const controller = createReportController(events);
    const transport = new FakeInterviewTransport();
    controller.bind(transport, startResponse);
    controller.preparing();
    expect(controller.snapshot().phase).toBe("preparing");
    deliverReport(transport);
    const first = controller.snapshot();
    controller.viewed();
    controller.viewed();
    controller.downloaded();
    controller.downloaded();
    deliverReport(transport);
    expect(controller.snapshot().envelope).toBe(first.envelope);
    expect(transport.reportAcks).toHaveLength(2);
    expect(events.mock.calls).toEqual([
      ["report_viewed", startResponse.interviewId],
      ["pdf_downloaded", startResponse.interviewId],
    ]);
    controller.dispose();
    deliverReport(transport);
    expect(controller.snapshot().envelope).toBeNull();
    expect(transport.listeners.size).toBe(0);
  });
  it("shows invalid delivery without ACK then accepts a valid resend", () => {
    const controller = createReportController();
    const transport = new FakeInterviewTransport();
    controller.bind(transport, startResponse);
    deliverReport(transport, {
      ...syntheticReport(),
      instruction: "SYNTHETIC_PRIVATE",
    });
    expect(controller.snapshot().phase).toBe("invalid");
    expect(transport.reportAcks).toEqual([]);
    deliverReport(transport);
    expect(controller.snapshot().phase).toBe("received");
    controller.dispose();
  });
  it("makes lost-agent/terminal failure explicit without fabricating a report", () => {
    const controller = createReportController();
    const transport = new FakeInterviewTransport();
    controller.bind(transport, startResponse);
    transport.emit({ kind: "agent_lost" });
    expect(controller.snapshot()).toMatchObject({
      phase: "error",
      envelope: null,
    });
    controller.dispose();
  });
  it("keeps report reception alive after interview end and clears on page teardown", async () => {
    const transport = new FakeInterviewTransport();
    const interview = createInterviewController({
      startClient: {
        async start() {
          return startResponse;
        },
      },
      transportFactory: () => transport,
    });
    await interview.start(new Event("click"));
    transport.status({
      phase: "ended",
      activity: "ended",
      reason: "user_ended",
    });
    expect(interview.reports!.snapshot().phase).toBe("preparing");
    deliverReport(transport);
    expect(interview.reports!.snapshot().envelope).not.toBeNull();
    window.dispatchEvent(new Event("pagehide"));
    expect(interview.reports!.snapshot().envelope).toBeNull();
    expect(interview.snapshot().status).toBeNull();
    await interview.dispose();
  });
  it("sends only the approved event shape and suppresses network failures", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockRejectedValue(new Error("PRIVATE_FAILURE"));
    const emit = createReportEvents(fetcher);
    emit("pdf_downloaded", startResponse.interviewId);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(fetcher).toHaveBeenCalledTimes(1);
    const [url, request] = fetcher.mock.calls[0];
    expect(url).toBe("/api/events");
    expect(JSON.parse(request!.body as string)).toEqual({
      schemaVersion: 1,
      eventId: expect.any(String),
      type: "pdf_downloaded",
      interviewId: startResponse.interviewId,
      props: {},
    });
    expect(request!.credentials).toBe("same-origin");
    emit("report_viewed", "PRIVATE_INVALID_ID");
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
});
