/**
 * Report-delivery wire contract and browser receiver (#39).
 *
 * The envelope is validated in full before it is retained or acknowledged. It is
 * held in memory only: never browser storage, URLs, logs, telemetry or uploads.
 * Rendering and PDF generation belong to #44.
 */
import { parseWireJSON, type StartResponse } from "./protocol";
import type { InterviewTransport, TransportEvent } from "./transport";

export const REPORT_TOPIC = "mw.report";
export const REPORT_ACK_METHOD = "mw.reportAck";
export const REPORT_ENVELOPE_MAX_BYTES = 2_097_152;
export const REPORT_ACK_MAX_BYTES = 2048;
const TRANSCRIPT_MAX_SEGMENTS = 1024;
const TRANSCRIPT_SEGMENT_MAX_BYTES = 32768;

export type DomainId =
  "COMM" | "PROF" | "TEAM" | "SELF" | "REAS" | "LEAD" | "FIT" | "APP";
export type Assessment = number | "NOT_ASSESSED";
export type EvidenceQuote = Readonly<{ segmentId: string; text: string }>;
export type CoachingFlag = Readonly<{
  type: "credibility" | "professionalism" | "safety";
  quote: EvidenceQuote;
  coaching: string;
}>;
export type ItemResult = Readonly<{
  itemId: string;
  itemScore: number | null;
  domainEvidence: readonly Readonly<{
    domain: DomainId;
    score: Assessment;
    quotes: readonly EvidenceQuote[];
  }>[];
  star?: Readonly<{
    situationTask: boolean | null;
    action: boolean | null;
    result: boolean | null;
    reflection: boolean | null;
    iStatements: boolean | null;
    oneExample: boolean | null;
  }> | null;
  answerSummary: string;
  whatWorked: readonly string[];
  whatToChange: readonly string[];
  strongerAnswerOutline: readonly string[];
  sampleAnswer: string | null;
  cvOpportunities: readonly Readonly<{
    source: "cv" | "personal_statement";
    ref: string;
    howToUse: string;
  }>[];
  flags: readonly CoachingFlag[];
}>;
export type Synthesis = Readonly<{
  scoreSheet: Readonly<{
    domains: readonly Readonly<{
      id: DomainId;
      score: Assessment;
      quotes: readonly EvidenceQuote[];
      itemsAsked: readonly string[];
    }>[];
    global: Readonly<{
      score: number;
      label: string;
      justification?: string | null;
    }> | null;
    weightedAverage?: number | null;
    flags: readonly CoachingFlag[];
  }>;
  feedback: Readonly<{
    summary: Readonly<{
      strongest: readonly Readonly<{
        domain: DomainId;
        quote: EvidenceQuote;
        why: string;
      }>[];
      weakest: readonly Readonly<{ domain: DomainId; fix: string }>[];
      modelAnswer: Readonly<{ itemId: string; answer: string }> | null;
    }>;
    items: readonly ItemResult[];
    applicantQuestions: readonly Readonly<{
      question: string;
      strength: "strong" | "fair" | "weak";
      why: string;
      betterAlternative?: string | null;
    }>[];
    delivery: readonly Readonly<{
      metric: "pace" | "fillers" | "pauses" | "length";
      observation: string;
      tip: string;
    }>[];
    cameraPresence?:
      | readonly Readonly<{
          metric:
            "eye_contact" | "head_steadiness" | "facial_engagement" | "framing";
          observation: string;
          tip: string;
        }>[]
      | null;
    flagsCoaching: readonly string[];
    practiceNext: readonly [string, string, string];
    transcriptionCaveat?: string | null;
  }>;
}>;
/** #25 measured numbers, passed through by code. Kept structural; #44 renders them. */
export type DeliveryMetrics = Readonly<Record<string, unknown>> & {
  readonly schemaVersion: 1;
};
export type TranscriptSegment = Readonly<{
  id: string;
  speaker: "interviewer" | "student";
  itemId: string | null;
  typed: boolean;
  text: string;
}>;
export type EnvelopeStatus =
  | "complete"
  | "partial"
  | "insufficient_evidence"
  | "validation_failed"
  | "unavailable";
export type ReportEnvelope = Readonly<{
  schemaVersion: 1;
  interviewId: string;
  deliveryId: string;
  status: EnvelopeStatus;
  report: Synthesis | null;
  items: readonly ItemResult[];
  delivery: DeliveryMetrics | null;
  transcript: readonly TranscriptSegment[];
}>;
export type ReportAck = Readonly<{
  schemaVersion: 1;
  interviewId: string;
  deliveryId: string;
}>;
export type ReportAckResult = ReportAck &
  Readonly<{ code: "accepted" | "duplicate" | "stale" | "ended" }>;

// ---------------------------------------------------------------------------
// Strict structural validation mirroring the Pydantic contract.

type Check = (value: unknown) => void;
class Invalid extends Error {}
const fail = (): never => {
  throw new Invalid();
};
const uuid4 =
  /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const identifierPattern = /^[A-Za-z0-9_-]{1,128}$/;
const chars = (value: string) => [...value].length;

const isRecord = (value: unknown): value is Record<string, unknown> =>
  !!value && typeof value === "object" && !Array.isArray(value);

function obj(fields: Record<string, Check>, optional: readonly string[] = []) {
  return (value: unknown): void => {
    if (!isRecord(value)) fail();
    const record = value as Record<string, unknown>;
    for (const key of Object.keys(record))
      if (!Object.hasOwn(fields, key)) fail();
    for (const [key, check] of Object.entries(fields)) {
      if (!Object.hasOwn(record, key)) {
        if (!optional.includes(key)) fail();
        continue;
      }
      check(record[key]);
    }
  };
}
const arr =
  (item: Check, max: number, min = 0): Check =>
  (value) => {
    if (!Array.isArray(value) || value.length < min || value.length > max)
      fail();
    for (const entry of value as unknown[]) item(entry);
  };
const nullable =
  (check: Check): Check =>
  (value) => {
    if (value !== null) check(value);
  };
const lit =
  (...values: readonly unknown[]): Check =>
  (value) => {
    if (!values.includes(value)) fail();
  };
const bool: Check = (value) => {
  if (typeof value !== "boolean") fail();
};
const text =
  (max = 4000): Check =>
  (value) => {
    if (typeof value !== "string" || value.length === 0 || chars(value) > max)
      fail();
  };
const identifier: Check = (value) => {
  if (typeof value !== "string" || !identifierPattern.test(value)) fail();
};
const finite = (value: unknown): value is number =>
  typeof value === "number" && Number.isFinite(value);
const integer =
  (min: number, max = Number.MAX_SAFE_INTEGER): Check =>
  (value) => {
    if (!Number.isSafeInteger(value) || (value as number) < min) fail();
    if ((value as number) > max) fail();
  };
const atLeast =
  (min: number, exclusive = false): Check =>
  (value) => {
    if (!finite(value) || value < min || (exclusive && value === min)) fail();
  };
const score: Check = (value) => {
  if (!finite(value) || value < 1 || value > 5 || !Number.isInteger(value * 2))
    fail();
};
const assessment: Check = (value) => {
  if (value !== "NOT_ASSESSED") score(value);
};
const unique = (values: readonly unknown[]) =>
  new Set(values.map((value) => JSON.stringify(value))).size === values.length;
const all =
  (...checks: Check[]): Check =>
  (value) => {
    for (const check of checks) check(value);
  };

const domainId = lit(
  "COMM",
  "PROF",
  "TEAM",
  "SELF",
  "REAS",
  "LEAD",
  "FIT",
  "APP",
);
const strings = arr(text(), 16);
const quote = all(obj({ segmentId: identifier, text: text(2048) }), (value) => {
  const words = (value as EvidenceQuote).text.split(/\s+/).filter(Boolean);
  if (words.length < 1 || words.length > 30) fail();
});
const quotes = arr(quote, 2);
const flag = obj({
  type: lit("credibility", "professionalism", "safety"),
  quote,
  coaching: text(),
});
const supported = (entry: { score: unknown; quotes: unknown[] }) => {
  if ((entry.score === "NOT_ASSESSED") !== (entry.quotes.length === 0)) fail();
  if (!unique(entry.quotes)) fail();
};
const domainEvidence = all(
  obj({ domain: domainId, score: assessment, quotes }),
  (value) => supported(value as { score: unknown; quotes: unknown[] }),
);
const nullableBool = nullable(bool);
const item: Check = all(
  obj(
    {
      itemId: identifier,
      itemScore: nullable(score),
      domainEvidence: arr(domainEvidence, 8),
      star: nullable(
        obj({
          situationTask: nullableBool,
          action: nullableBool,
          result: nullableBool,
          reflection: nullableBool,
          iStatements: nullableBool,
          oneExample: nullableBool,
        }),
      ),
      answerSummary: text(),
      whatWorked: strings,
      whatToChange: strings,
      strongerAnswerOutline: strings,
      sampleAnswer: nullable(text()),
      cvOpportunities: arr(
        obj({
          source: lit("cv", "personal_statement"),
          ref: identifier,
          howToUse: text(),
        }),
        32,
      ),
      flags: arr(flag, 16),
    },
    ["star"],
  ),
  (value) => {
    const v = value as ItemResult;
    if (!unique(v.domainEvidence.map((entry) => entry.domain))) fail();
    if (
      v.itemScore !== null &&
      !v.domainEvidence.some((entry) => entry.score !== "NOT_ASSESSED")
    )
      fail();
    if (!unique(v.cvOpportunities.map((entry) => [entry.source, entry.ref])))
      fail();
  },
);
const domainScore = all(
  obj({
    id: domainId,
    score: assessment,
    quotes,
    itemsAsked: arr(identifier, 64),
  }),
  (value) => {
    const v = value as {
      score: unknown;
      quotes: unknown[];
      itemsAsked: unknown[];
    };
    supported(v);
    if (v.score !== "NOT_ASSESSED" && v.itemsAsked.length === 0) fail();
    if (!unique(v.itemsAsked)) fail();
  },
);
const comment = (metric: Check) =>
  obj({ metric, observation: text(), tip: text() });
const synthesis: Check = obj({
  scoreSheet: all(
    obj(
      {
        domains: arr(domainScore, 8, 1),
        global: nullable(
          obj(
            {
              score: integer(1, 5),
              label: text(),
              justification: nullable(text()),
            },
            ["justification"],
          ),
        ),
        weightedAverage: nullable(score),
        flags: arr(flag, 64),
      },
      ["weightedAverage"],
    ),
    (value) => {
      const domains = (value as Synthesis["scoreSheet"]).domains;
      if (!unique(domains.map((entry) => entry.id))) fail();
    },
  ),
  feedback: obj(
    {
      summary: obj({
        strongest: arr(obj({ domain: domainId, quote, why: text() }), 2),
        weakest: arr(obj({ domain: domainId, fix: text() }), 2),
        modelAnswer: nullable(obj({ itemId: identifier, answer: text() })),
      }),
      items: arr(item, 64),
      applicantQuestions: arr(
        obj(
          {
            question: text(),
            strength: lit("strong", "fair", "weak"),
            why: text(),
            betterAlternative: nullable(text()),
          },
          ["betterAlternative"],
        ),
        32,
      ),
      delivery: arr(comment(lit("pace", "fillers", "pauses", "length")), 4),
      cameraPresence: nullable(
        arr(
          comment(
            lit(
              "eye_contact",
              "head_steadiness",
              "facial_engagement",
              "framing",
            ),
          ),
          4,
        ),
      ),
      flagsCoaching: strings,
      practiceNext: arr(text(), 3, 3),
      transcriptionCaveat: nullable(text()),
    },
    ["cameraPresence", "transcriptionCaveat"],
  ),
});

// #25 DeliveryMetrics. The browser requires the producer's full serialization.
const unavailable = obj({
  status: lit("unavailable"),
  reason: lit(
    "typed_answer",
    "mixed_input",
    "incomplete_answer",
    "suspended",
    "missing_timing",
    "invalid_timing",
    "missing_transcript",
    "zero_duration",
    "no_speech",
    "no_words",
    "overlapped_prompt",
    "not_preserved",
    "definition_pending",
    "no_measured_answers",
  ),
});
const byStatus =
  (measured: Check): Check =>
  (value) =>
    (isRecord(value) && value.status === "unavailable"
      ? unavailable
      : measured)(value);
const count = integer(0);
const positive = atLeast(0, true);
const timingSource = lit("word_timestamps", "vad_segments");
const pausesConsistent: Check = (value) => {
  const v = value as { count: number; longestSeconds: unknown };
  if ((v.count === 0) !== (v.longestSeconds === null)) fail();
};
const duration = obj({
  status: lit("measured"),
  seconds: atLeast(0),
  source: timingSource,
});
const guide = all(
  obj({
    paceMinWpm: positive,
    paceMaxWpm: positive,
    fillerMaxPerMinute: positive,
    longPauseSeconds: positive,
    answerTypicalMinSeconds: positive,
    answerTypicalMaxSeconds: positive,
    answerFlagUnderSeconds: positive,
    answerFlagOverSeconds: positive,
  }),
  (value) => {
    const g = value as Record<string, number>;
    if (!(
      g.paceMinWpm < g.paceMaxWpm &&
      g.answerFlagUnderSeconds <= g.answerTypicalMinSeconds &&
      g.answerTypicalMinSeconds < g.answerTypicalMaxSeconds &&
      g.answerTypicalMaxSeconds <= g.answerFlagOverSeconds
    ))
      fail();
  },
);
const answerDelivery = obj({
  answerId: count,
  itemId: nullable(identifier),
  inputMode: lit("spoken", "typed", "mixed"),
  responseStart: byStatus(duration),
  answerLength: byStatus(
    obj({
      status: lit("measured"),
      seconds: atLeast(0),
      source: timingSource,
      guideFlag: nullable(lit("under_guide", "over_guide")),
    }),
  ),
  speakingDuration: byStatus(duration),
  longPauses: byStatus(
    all(
      obj({
        status: lit("measured"),
        count,
        longestSeconds: nullable(positive),
        source: timingSource,
      }),
      pausesConsistent,
    ),
  ),
  pace: byStatus(
    obj({
      status: lit("measured"),
      wordsPerMinute: positive,
      timingSource: lit("vad_segments"),
      wordSource: lit("word_timestamps", "final_transcript"),
    }),
  ),
  fillers: unavailable,
});
const deliveryMetrics = obj({
  schemaVersion: lit(1),
  guide,
  summary: obj({
    answerCount: count,
    spokenAnswerCount: count,
    typedAnswerCount: count,
    mixedAnswerCount: count,
    pace: byStatus(
      obj({
        status: lit("measured"),
        wordsPerMinute: positive,
        answerCount: integer(1),
      }),
    ),
    longPauses: byStatus(
      all(
        obj({
          status: lit("measured"),
          count,
          longestSeconds: nullable(positive),
          answerCount: integer(1),
        }),
        pausesConsistent,
      ),
    ),
    fillers: unavailable,
  }),
  answers: arr(answerDelivery, 4096),
});

const segment = all(
  obj({
    id: identifier,
    speaker: lit("interviewer", "student"),
    itemId: nullable(identifier),
    typed: bool,
    text: text(TRANSCRIPT_SEGMENT_MAX_BYTES),
  }),
  (value) => {
    const v = value as TranscriptSegment;
    if (
      !v.text.trim() ||
      new TextEncoder().encode(v.text).length > TRANSCRIPT_SEGMENT_MAX_BYTES ||
      (v.speaker === "interviewer" && v.typed)
    )
      fail();
  },
);
const uuid: Check = (value) => {
  if (typeof value !== "string" || !uuid4.test(value)) fail();
};

function quotesOf(envelope: ReportEnvelope): EvidenceQuote[] {
  const results = envelope.report?.feedback.items ?? envelope.items;
  const flags: CoachingFlag[] = [...(envelope.report?.scoreSheet.flags ?? [])];
  const found: EvidenceQuote[] = [];
  if (envelope.report) {
    found.push(
      ...envelope.report.feedback.summary.strongest.map((entry) => entry.quote),
    );
    for (const domain of envelope.report.scoreSheet.domains)
      found.push(...domain.quotes);
  }
  for (const result of results) {
    flags.push(...result.flags);
    for (const entry of result.domainEvidence) found.push(...entry.quotes);
  }
  return [...found, ...flags.map((entry) => entry.quote)];
}

const envelopeShape = obj({
  schemaVersion: lit(1),
  interviewId: uuid,
  deliveryId: uuid,
  status: lit(
    "complete",
    "partial",
    "insufficient_evidence",
    "validation_failed",
    "unavailable",
  ),
  report: nullable(synthesis),
  items: arr(item, 64),
  delivery: nullable(deliveryMetrics),
  transcript: arr(segment, TRANSCRIPT_MAX_SEGMENTS),
});

function deepFreeze<T>(value: T): T {
  if (value && typeof value === "object") {
    for (const entry of Object.values(value)) deepFreeze(entry);
    Object.freeze(value);
  }
  return value;
}

const invalidMessage = () => new Error("Report message is invalid.");

function parse<T>(raw: unknown, maxBytes: number, check: Check): T {
  try {
    const value = typeof raw === "string" ? parseWireJSON(raw, maxBytes) : raw;
    check(value);
    return value as T;
  } catch {
    throw invalidMessage();
  }
}

export function parseReportEnvelope(raw: unknown): ReportEnvelope {
  const envelope = parse<ReportEnvelope>(
    raw,
    REPORT_ENVELOPE_MAX_BYTES,
    envelopeShape,
  );
  try {
    const assessed =
      envelope.status === "complete" || envelope.status === "partial";
    if (assessed !== (envelope.report !== null)) fail();
    if (envelope.items.length && envelope.status !== "validation_failed")
      fail();
    if (
      envelope.status === "unavailable" &&
      (envelope.transcript.length || envelope.delivery !== null)
    )
      fail();
    if (!unique(envelope.transcript.map((entry) => entry.id))) fail();
    const results = envelope.report?.feedback.items ?? envelope.items;
    if (!unique(results.map((entry) => entry.itemId))) fail();
    const students = new Set(
      envelope.transcript
        .filter((entry) => entry.speaker === "student")
        .map((entry) => entry.id),
    );
    // Grounding was validated by the producer; this proves quotes belong to this transcript.
    if (quotesOf(envelope).some((entry) => !students.has(entry.segmentId)))
      fail();
  } catch {
    throw invalidMessage();
  }
  return envelope;
}

export function parseReportAck(raw: unknown): ReportAck {
  return parse<ReportAck>(
    raw,
    REPORT_ACK_MAX_BYTES,
    obj({ schemaVersion: lit(1), interviewId: uuid, deliveryId: uuid }),
  );
}

export function parseReportAckResult(raw: unknown): ReportAckResult {
  return parse<ReportAckResult>(
    raw,
    REPORT_ACK_MAX_BYTES,
    obj({
      schemaVersion: lit(1),
      interviewId: uuid,
      deliveryId: uuid,
      code: lit("accepted", "duplicate", "stale", "ended"),
    }),
  );
}

// ---------------------------------------------------------------------------
// Receiver adapter.

export interface ReportReceiver {
  /** The single validated report for this interview, held in memory only. */
  readonly current: ReportEnvelope | null;
  subscribe(listener: (envelope: ReportEnvelope) => void): () => void;
  /** Clears the report on logout, departure or teardown. Idempotent. */
  dispose(): void;
}

export function createReportReceiver(
  transport: Pick<InterviewTransport, "subscribe" | "acknowledgeReport">,
  binding: StartResponse,
  onInvalid: () => void = () => undefined,
): ReportReceiver {
  let current: ReportEnvelope | null = null;
  let disposed = false;
  const listeners = new Set<(envelope: ReportEnvelope) => void>();

  function acknowledge(deliveryId: string): void {
    const ack: ReportAck = {
      schemaVersion: 1,
      interviewId: binding.interviewId,
      deliveryId,
    };
    // A lost acknowledgement is recovered by the agent resending the same delivery.
    void transport
      .acknowledgeReport(ack)
      .then(parseReportAckResult)
      .catch(() => undefined);
  }

  function receive(event: TransportEvent): void {
    if (disposed || event.kind !== "message") return;
    const message = event.message;
    if (message.topic !== REPORT_TOPIC) return;
    if (message.identity !== binding.agentIdentity) return;
    const attributes = message.attributes;
    if (
      Object.keys(attributes).length !== 3 ||
      attributes["mw.schemaVersion"] !== "1" ||
      attributes["mw.interviewId"] !== binding.interviewId ||
      !uuid4.test(attributes["mw.deliveryId"] ?? "")
    )
      return;
    let envelope: ReportEnvelope;
    try {
      envelope = parseReportEnvelope(message.text);
    } catch {
      if (!current) onInvalid();
      return; // Invalid reports are never retained or acknowledged.
    }
    if (
      envelope.interviewId !== binding.interviewId ||
      envelope.deliveryId !== attributes["mw.deliveryId"]
    )
      return;
    if (current) {
      // A resent copy of the accepted delivery is re-acknowledged, never re-emitted.
      if (current.deliveryId === envelope.deliveryId)
        acknowledge(envelope.deliveryId);
      return;
    }
    current = deepFreeze(envelope);
    for (const listener of listeners) listener(current);
    acknowledge(envelope.deliveryId);
  }

  const unsubscribe = transport.subscribe(receive);
  return {
    get current() {
      return current;
    },
    subscribe(listener) {
      if (disposed) return () => undefined;
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      current = null;
      listeners.clear();
      unsubscribe();
    },
  };
}
