/** Public envelopes only. Private context tickets and plans never enter this module. */
export const SCHEMA_VERSION = 1;
export const STATUS_MAX_BYTES = 4096;
export const CONTROL_MAX_BYTES = 2048;
export const TYPED_MAX_BYTES = 16000;

export type ControlMethod =
  "mw.pause" | "mw.resume" | "mw.mute" | "mw.unmute" | "mw.end";
export type Phase =
  | "open"
  | "competency"
  | "application"
  | "fit"
  | "applicant_questions"
  | "close"
  | "wind_down"
  | "ended";
export type Activity =
  "listening" | "thinking" | "speaking" | "paused" | "reconnecting" | "ended";
export type EndReason = "completed" | "user_ended" | "hard_stop" | "error";
export type InterviewStyle =
  "traditional" | "behavioral" | "situational_ethics";
export type StartRequest = Readonly<{
  schemaVersion: 1;
  specialty: "internal-medicine";
  targetMinutes: 15 | 30;
  styles: readonly InterviewStyle[];
  applicantType: "us_md" | "us_do" | "img";
  programType: "university" | "university_affiliated_community" | "community";
  setupId: string | null;
}>;
export type StartResponse = Readonly<{
  schemaVersion: 1;
  livekitUrl: string;
  participantToken: string;
  interviewId: string;
  hardStopAt: string;
  studentIdentity: string;
  agentIdentity: string;
}>;
export type InterviewStatus = Readonly<{
  schemaVersion: 1;
  interviewId: string;
  sequence: number;
  revision: number;
  phase: Phase;
  elapsedSec: number;
  paused: boolean;
  muted: boolean;
  connected: boolean;
  activity: Activity;
  avatarMode: "none";
  reason: EndReason | null;
}>;
export type ControlRequest = Readonly<{
  schemaVersion: 1;
  interviewId: string;
  requestId: string;
  expectedRevision: number;
  confirmed: boolean;
}>;
export type ControlAck = Readonly<{
  schemaVersion: 1;
  interviewId: string;
  requestId: string;
  accepted: boolean;
  code: "accepted" | "duplicate" | "stale" | "invalid_state" | "ended" | "busy";
  status: InterviewStatus;
}>;
export type TypedInput = Readonly<{
  schemaVersion: 1;
  interviewId: string;
  requestId: string;
  expectedRevision: number;
  typed: true;
  text: string;
}>;
export const ERROR_MESSAGES = {
  unavailable: "Interview service is not available yet.",
  unauthorized: "This request is not authorized.",
  invalid_message: "The interview message could not be accepted.",
  stale: "Waiting for the latest interview status.",
  busy: "The interview is processing another request.",
  provider_error: "The interview service encountered a problem.",
  client_disconnected: "The interview connection was lost.",
  technical_failure: "The interview ended because of a technical problem.",
  incompatible: "The interview components are not compatible.",
  start_failed: "The interview could not be started.",
  agent_lost: "The interviewer connection was lost.",
  paused: "Interviews are temporarily paused. Please try again later.",
} as const;
export type InterviewError = Readonly<{
  schemaVersion: 1;
  interviewId: string;
  sequence: number;
  code: keyof typeof ERROR_MESSAGES;
  message: string;
}>;
export type StartFailure = Readonly<{
  schemaVersion: 1;
  code: keyof typeof ERROR_MESSAGES;
  message: string;
}>;
export type CaptionMessage = Readonly<{
  text: string;
  attributes: Readonly<Record<string, string>>;
}>;

const invalid = () => new Error("Interview message is invalid.");
const uuid =
  /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const count = (v: unknown): v is number =>
  typeof v === "number" && Number.isSafeInteger(v) && v >= 0;
const seconds = (v: unknown): v is number =>
  typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 86400;
const id = (v: unknown): v is string => typeof v === "string" && uuid.test(v);
const bool = (v: unknown): v is boolean => typeof v === "boolean";
const oneOf = <T extends string>(v: unknown, values: readonly T[]): v is T =>
  typeof v === "string" && values.includes(v as T);
const endReasons: readonly EndReason[] = [
  "completed",
  "user_ended",
  "hard_stop",
  "error",
];
const phases: readonly Phase[] = [
  "open",
  "competency",
  "application",
  "fit",
  "applicant_questions",
  "close",
  "wind_down",
  "ended",
];
const activities: readonly Activity[] = [
  "listening",
  "thinking",
  "speaking",
  "paused",
  "reconnecting",
  "ended",
];
const styles: readonly InterviewStyle[] = [
  "traditional",
  "behavioral",
  "situational_ethics",
];

/** JSON.parse alone silently accepts repeated object keys. Reject them before validation. */
export function parseWireJSON(
  raw: string,
  maxBytes = STATUS_MAX_BYTES,
): unknown {
  try {
    if (new TextEncoder().encode(raw).length > maxBytes) throw invalid();
    const stack: (Set<string> | null)[] = [];
    for (let i = 0; i < raw.length; i++) {
      if (raw[i] === "{") stack.push(new Set());
      else if (raw[i] === "[") stack.push(null);
      else if (raw[i] === "}" || raw[i] === "]") stack.pop();
      else if (raw[i] === '"') {
        const start = i++;
        while (i < raw.length && raw[i] !== '"') {
          if (raw[i] === "\\") i++;
          i++;
        }
        if (
          raw
            .slice(i + 1)
            .trimStart()
            .startsWith(":")
        ) {
          const key: unknown = JSON.parse(raw.slice(start, i + 1));
          const keys = stack.at(-1);
          if (typeof key !== "string" || !keys || keys.has(key))
            throw invalid();
          keys.add(key);
        }
      }
    }
    return JSON.parse(raw) as unknown;
  } catch {
    throw invalid();
  }
}

function record(
  value: unknown,
  keys: readonly string[],
): Record<string, unknown> {
  if (typeof value === "string") value = parseWireJSON(value);
  if (
    !value ||
    typeof value !== "object" ||
    Array.isArray(value) ||
    Object.keys(value).length !== keys.length ||
    !keys.every((key) => Object.hasOwn(value, key))
  )
    throw invalid();
  return value as Record<string, unknown>;
}

export function parseStartRequest(value: unknown): StartRequest {
  const v = record(value, [
    "schemaVersion",
    "specialty",
    "targetMinutes",
    "styles",
    "applicantType",
    "programType",
    "setupId",
  ]);
  if (
    v.schemaVersion !== 1 ||
    v.specialty !== "internal-medicine" ||
    (v.targetMinutes !== 15 && v.targetMinutes !== 30) ||
    !Array.isArray(v.styles) ||
    v.styles.length < 1 ||
    v.styles.length > 3 ||
    !v.styles.every((s) => oneOf(s, styles)) ||
    new Set(v.styles).size !== v.styles.length ||
    !oneOf(v.applicantType, ["us_md", "us_do", "img"]) ||
    !oneOf(v.programType, [
      "university",
      "university_affiliated_community",
      "community",
    ]) ||
    !(v.setupId === null || id(v.setupId))
  )
    throw invalid();
  return v as StartRequest;
}

export function parseStartResponse(value: unknown): StartResponse {
  if (typeof value === "string") value = parseWireJSON(value, 24576);
  const v = record(value, [
    "schemaVersion",
    "livekitUrl",
    "participantToken",
    "interviewId",
    "hardStopAt",
    "studentIdentity",
    "agentIdentity",
  ]);
  if (
    v.schemaVersion !== 1 ||
    !id(v.interviewId) ||
    typeof v.livekitUrl !== "string" ||
    v.livekitUrl.length > 2048 ||
    typeof v.participantToken !== "string" ||
    !v.participantToken ||
    v.participantToken.length > 16384 ||
    typeof v.hardStopAt !== "string" ||
    !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(
      v.hardStopAt,
    ) ||
    !Number.isFinite(Date.parse(v.hardStopAt)) ||
    v.hardStopAt.startsWith("0000-") ||
    new Date(v.hardStopAt).toISOString().slice(0, 19) !==
      v.hardStopAt.slice(0, 19) ||
    v.studentIdentity !== `student-${v.interviewId}` ||
    v.agentIdentity !== `agent-${v.interviewId}`
  )
    throw invalid();
  try {
    const url = new URL(v.livekitUrl);
    if (
      !["ws:", "wss:"].includes(url.protocol) ||
      !url.hostname ||
      url.username ||
      url.password ||
      url.search ||
      url.hash
    )
      throw invalid();
  } catch {
    throw invalid();
  }
  return v as StartResponse;
}

export function parseStatus(value: unknown): InterviewStatus {
  const v = record(value, [
    "schemaVersion",
    "interviewId",
    "sequence",
    "revision",
    "phase",
    "elapsedSec",
    "paused",
    "muted",
    "connected",
    "activity",
    "avatarMode",
    "reason",
  ]);
  if (
    v.schemaVersion !== 1 ||
    !id(v.interviewId) ||
    !count(v.sequence) ||
    !count(v.revision) ||
    !oneOf(v.phase, phases) ||
    !seconds(v.elapsedSec) ||
    !bool(v.paused) ||
    !bool(v.muted) ||
    !bool(v.connected) ||
    !oneOf(v.activity, activities) ||
    v.avatarMode !== "none" ||
    !(v.reason === null || oneOf(v.reason, endReasons)) ||
    (v.phase === "ended") !== (v.activity === "ended") ||
    (v.phase === "ended") !== (v.reason !== null)
  )
    throw invalid();
  if (v.activity !== "ended") {
    const expected = !v.connected ? "reconnecting" : v.paused ? "paused" : null;
    if (
      (expected !== null && v.activity !== expected) ||
      (expected === null && ["paused", "reconnecting"].includes(v.activity))
    )
      throw invalid();
  }
  return v as InterviewStatus;
}

export function parseControlRequest(value: unknown): ControlRequest {
  const v = record(value, [
    "schemaVersion",
    "interviewId",
    "requestId",
    "expectedRevision",
    "confirmed",
  ]);
  if (
    v.schemaVersion !== 1 ||
    !id(v.interviewId) ||
    !id(v.requestId) ||
    !count(v.expectedRevision) ||
    !bool(v.confirmed)
  )
    throw invalid();
  return v as ControlRequest;
}

export function parseControlAck(value: unknown): ControlAck {
  const v = record(value, [
    "schemaVersion",
    "interviewId",
    "requestId",
    "accepted",
    "code",
    "status",
  ]);
  const status = parseStatus(v.status);
  if (
    v.schemaVersion !== 1 ||
    !id(v.interviewId) ||
    !id(v.requestId) ||
    !bool(v.accepted) ||
    !oneOf(v.code, [
      "accepted",
      "duplicate",
      "stale",
      "invalid_state",
      "ended",
      "busy",
    ]) ||
    v.interviewId !== status.interviewId ||
    v.accepted !== ["accepted", "duplicate"].includes(v.code)
  )
    throw invalid();
  return { ...v, status } as ControlAck;
}

export function parseTypedInput(value: unknown): TypedInput {
  const v = record(value, [
    "schemaVersion",
    "interviewId",
    "requestId",
    "expectedRevision",
    "typed",
    "text",
  ]);
  if (
    v.schemaVersion !== 1 ||
    !id(v.interviewId) ||
    !id(v.requestId) ||
    !count(v.expectedRevision) ||
    v.typed !== true ||
    typeof v.text !== "string" ||
    !v.text.trim() ||
    [...v.text].length > 4000 ||
    new TextEncoder().encode(v.text).length > TYPED_MAX_BYTES
  )
    throw invalid();
  return v as TypedInput;
}

export function parseError(value: unknown): InterviewError {
  const v = record(value, [
    "schemaVersion",
    "interviewId",
    "sequence",
    "code",
    "message",
  ]);
  if (
    v.schemaVersion !== 1 ||
    !id(v.interviewId) ||
    !count(v.sequence) ||
    typeof v.code !== "string" ||
    !Object.hasOwn(ERROR_MESSAGES, v.code) ||
    v.message !== ERROR_MESSAGES[v.code as keyof typeof ERROR_MESSAGES]
  )
    throw invalid();
  return v as InterviewError;
}

export function parseStartFailure(value: unknown): StartFailure {
  const v = record(value, ["schemaVersion", "code", "message"]);
  if (
    v.schemaVersion !== 1 ||
    typeof v.code !== "string" ||
    !Object.hasOwn(ERROR_MESSAGES, v.code) ||
    v.message !== ERROR_MESSAGES[v.code as keyof typeof ERROR_MESSAGES]
  )
    throw invalid();
  return v as StartFailure;
}

/** Caller must authenticate the stream sender against StartResponse.agentIdentity first. */
export function parseCaption(value: unknown): CaptionMessage {
  const v = record(value, ["text", "attributes"]);
  if (
    typeof v.text !== "string" ||
    !v.text.trim() ||
    [...v.text].length > 8192 ||
    new TextEncoder().encode(v.text).length > 32768 ||
    !v.attributes ||
    typeof v.attributes !== "object" ||
    Array.isArray(v.attributes)
  )
    throw invalid();
  const a = v.attributes as Record<string, unknown>;
  const required = [
    "lk.segment_id",
    "lk.transcription_final",
    "mw.interviewId",
    "mw.speaker",
    "mw.typed",
  ];
  if (
    !required.every((key) => Object.hasOwn(a, key)) ||
    Object.keys(a).some(
      (key) => ![...required, "lk.transcribed_track_id"].includes(key),
    ) ||
    typeof a["lk.segment_id"] !== "string" ||
    !/^[A-Za-z0-9_-]{1,128}$/.test(a["lk.segment_id"]) ||
    a["lk.transcription_final"] !== "true" ||
    !id(a["mw.interviewId"]) ||
    !oneOf(a["mw.speaker"], ["interviewer", "student"]) ||
    !oneOf(a["mw.typed"], ["true", "false"]) ||
    (a["mw.speaker"] === "interviewer" && a["mw.typed"] !== "false") ||
    (a["mw.speaker"] === "interviewer" && /<<|>>|\[smile\]/i.test(v.text)) ||
    (a["lk.transcribed_track_id"] !== undefined &&
      (typeof a["lk.transcribed_track_id"] !== "string" ||
        !/^[A-Za-z0-9_-]{1,128}$/.test(a["lk.transcribed_track_id"])))
  )
    throw invalid();
  return v as CaptionMessage;
}
