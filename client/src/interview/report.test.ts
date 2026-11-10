import { afterEach, describe, expect, it, vi } from "vitest";

import {
  FakeInterviewTransport,
  startResponse,
} from "../../tests/fixtures/interview";
import examples from "../../tests/fixtures/report_protocol.json";
import {
  REPORT_ENVELOPE_MAX_BYTES,
  createReportReceiver,
  parseReportAck,
  parseReportAckResult,
  parseReportEnvelope,
  type ReportEnvelope,
} from "./report";

const parsers: Record<string, (value: unknown) => unknown> = {
  envelope: parseReportEnvelope,
  ack: parseReportAck,
  ackResult: parseReportAckResult,
};

type Change = Readonly<{
  path: readonly (string | number)[];
  value?: unknown;
  delete?: boolean;
}>;
type Case = Readonly<{
  name: string;
  kind: string;
  valid: boolean;
  value?: unknown;
  changes?: readonly Change[];
}>;

const base = examples.envelope as unknown as ReportEnvelope;

/** Envelope cases are changes applied to the shared base envelope. */
function payload(item: Case): unknown {
  if (item.kind !== "envelope") return item.value;
  const value = structuredClone(base) as unknown as Record<string, unknown>;
  for (const change of item.changes ?? []) {
    let cursor = value as Record<string | number, unknown>;
    for (const key of change.path.slice(0, -1))
      cursor = cursor[key] as Record<string | number, unknown>;
    const last = change.path.at(-1)!;
    if (change.delete) delete cursor[last];
    else cursor[last] = structuredClone(change.value);
  }
  return value;
}

describe("shared Python / TypeScript report-delivery examples", () => {
  for (const item of examples.cases as readonly Case[]) {
    it(item.name, () => {
      const value = payload(item);
      const parse = () => parsers[item.kind](JSON.stringify(value));
      if (item.valid) expect(parse()).toEqual(value);
      else expect(parse).toThrow("Report message is invalid.");
    });
  }
});

const deliveryId = "44444444-4444-4444-8444-444444444444";

function envelope(patch: Partial<ReportEnvelope> = {}): ReportEnvelope {
  return {
    ...structuredClone(base),
    interviewId: startResponse.interviewId,
    deliveryId,
    ...patch,
  };
}

function attributes(id = deliveryId): Record<string, string> {
  return {
    "mw.schemaVersion": "1",
    "mw.interviewId": startResponse.interviewId,
    "mw.deliveryId": id,
  };
}

function setup() {
  const transport = new FakeInterviewTransport();
  const receiver = createReportReceiver(transport, startResponse);
  const received: ReportEnvelope[] = [];
  receiver.subscribe((value) => received.push(value));
  const send = (
    value: unknown,
    attrs = attributes(),
    identity = startResponse.agentIdentity,
  ) => transport.message("mw.report", value, identity, attrs);
  return { transport, receiver, received, send };
}

afterEach(() => vi.restoreAllMocks());

describe("report envelope parser", () => {
  it("rejects duplicate keys and oversized payloads without echoing content", () => {
    const raw = JSON.stringify(base);
    const duplicated = raw.replace(
      '"status":"complete"',
      '"status":"complete","status":"partial"',
    );
    expect(() => parseReportEnvelope(duplicated)).toThrow(
      "Report message is invalid.",
    );
    const oversized = raw + " ".repeat(REPORT_ENVELOPE_MAX_BYTES);
    try {
      parseReportEnvelope(oversized);
      expect.unreachable();
    } catch (error) {
      expect(String(error)).not.toContain("clarified");
    }
  });

  it("keeps special characters verbatim for safe text rendering", () => {
    const value = parseReportEnvelope(JSON.stringify(base));
    expect(value.transcript[1].text).toContain('<script>alert("x")</script>');
    expect(value.transcript[1].text).toContain("\u{1F600}");
  });
});

describe("report receiver adapter", () => {
  it("retains, emits and acknowledges one validated report", async () => {
    const { transport, receiver, received, send } = setup();
    send(envelope());
    expect(received).toHaveLength(1);
    expect(receiver.current).toEqual(envelope());
    expect(Object.isFrozen(receiver.current)).toBe(true);
    expect(Object.isFrozen(receiver.current!.transcript[0])).toBe(true);
    expect(transport.reportAcks).toEqual([
      { schemaVersion: 1, interviewId: startResponse.interviewId, deliveryId },
    ]);
  });

  it("re-acknowledges a resent delivery without emitting it twice", () => {
    const { transport, received, send } = setup();
    send(envelope());
    send(envelope());
    expect(received).toHaveLength(1);
    expect(transport.reportAcks).toHaveLength(2);
  });

  it("never replaces an accepted report with a different delivery", () => {
    const { transport, receiver, received, send } = setup();
    send(envelope());
    const other = "55555555-5555-4555-8555-555555555555";
    send(envelope({ deliveryId: other, status: "partial" }), attributes(other));
    expect(received).toHaveLength(1);
    expect(receiver.current?.deliveryId).toBe(deliveryId);
    expect(transport.reportAcks).toHaveLength(1);
  });

  it.each([
    ["forged sender", () => [envelope(), attributes(), "student-forged"]],
    [
      "another interview",
      () => [
        envelope({ interviewId: "66666666-6666-4666-8666-666666666666" }),
        attributes(),
      ],
    ],
    [
      "attribute/body delivery mismatch",
      () => [envelope(), attributes("77777777-7777-4777-8777-777777777777")],
    ],
    ["missing attributes", () => [envelope(), {}]],
    ["extra attribute", () => [envelope(), { ...attributes(), extra: "x" }]],
    [
      "invalid envelope",
      () => [{ ...envelope(), status: "delivered" }, attributes()],
    ],
    ["malformed JSON", () => ["{not json", attributes()]],
  ] as const)("ignores %s without acknowledging", (_name, make) => {
    const { transport, receiver, received, send } = setup();
    const [value, attrs, identity] = make() as [
      unknown,
      Record<string, string>,
      string | undefined,
    ];
    send(value, attrs, identity);
    expect(received).toEqual([]);
    expect(receiver.current).toBeNull();
    expect(transport.reportAcks).toEqual([]);
  });

  it("ignores other topics and keeps a report when its acknowledgement fails", async () => {
    const { transport, receiver, received, send } = setup();
    transport.status();
    transport.reportAckFailure = true;
    send(envelope());
    await Promise.resolve();
    expect(received).toHaveLength(1);
    expect(receiver.current).not.toBeNull();
  });

  it("clears memory on dispose and ignores later deliveries", () => {
    const { transport, receiver, received, send } = setup();
    send(envelope());
    receiver.dispose();
    receiver.dispose();
    expect(receiver.current).toBeNull();
    send(envelope());
    expect(received).toHaveLength(1);
    expect(transport.reportAcks).toHaveLength(1);
    expect(transport.listeners.size).toBe(0);
  });

  it("never writes report content to storage, URLs or the console", () => {
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    const pushState = vi.spyOn(history, "pushState");
    const replaceState = vi.spyOn(history, "replaceState");
    const logs = (["log", "info", "warn", "error", "debug"] as const).map(
      (name) => vi.spyOn(console, name).mockImplementation(() => undefined),
    );
    const { send } = setup();
    send(envelope());
    send({ ...envelope(), status: "delivered" });
    expect(setItem).not.toHaveBeenCalled();
    expect(pushState).not.toHaveBeenCalled();
    expect(replaceState).not.toHaveBeenCalled();
    for (const log of logs) expect(log).not.toHaveBeenCalled();
    expect(location.href).not.toContain("clarified");
  });
});
