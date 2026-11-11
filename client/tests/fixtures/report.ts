import examples from "./report_protocol.json";
import {
  parseReportEnvelope,
  type ReportEnvelope,
} from "../../src/interview/report";
import { startResponse } from "./interview";
import type { FakeInterviewTransport } from "./interview";

export function syntheticReport(
  patch: Partial<ReportEnvelope> = {},
): ReportEnvelope {
  return parseReportEnvelope({
    ...structuredClone(examples.envelope),
    interviewId: startResponse.interviewId,
    ...patch,
  });
}
export function deliverReport(
  transport: FakeInterviewTransport,
  envelope: unknown = syntheticReport(),
) {
  const deliveryId = (envelope as ReportEnvelope).deliveryId;
  transport.message("mw.report", envelope, startResponse.agentIdentity, {
    "mw.schemaVersion": "1",
    "mw.interviewId": startResponse.interviewId,
    "mw.deliveryId": deliveryId,
  });
}
