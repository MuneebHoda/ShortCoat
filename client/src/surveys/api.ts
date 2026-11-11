import { parseWireJSON } from "../interview/protocol";

export type Rating = 1 | 2 | 3 | 4 | 5;
export type Willingness = "yes" | "maybe" | "no";
export type PriceBand = "5" | "10" | "15" | "20_plus" | "wont_pay";
type Base = Readonly<{ schemaVersion: 1; submissionId: string }>;
export type SurveyPayload = Base &
  (
    | Readonly<{
        context: "pre_interview";
        interviewId?: string | null;
        confidenceBefore?: Rating | null;
      }>
    | Readonly<{
        context: "post_report";
        interviewId: string;
        usefulness?: Rating | null;
        realism?: Rating | null;
        confidenceAfter?: Rating | null;
        wouldPay?: Willingness | null;
        priceBand?: PriceBand | null;
      }>
    | Readonly<{
        context: "coming_soon";
        interviewId?: null;
        wouldPay?: Willingness | null;
        priceBand?: PriceBand | null;
      }>
  );
export type SurveyTarget =
  | Readonly<{ context: "coming_soon" }>
  | Readonly<{ context: "post_report"; interviewId: string }>;
export type SurveyStatus = Readonly<{
  schemaVersion: 1;
  canSubmit: boolean;
  nextEligibleAt: string | null;
}>;
export type SurveyResult = Readonly<{
  schemaVersion: 1;
  code: "accepted" | "duplicate" | "skipped";
  nextEligibleAt: string | null;
}>;
const errorMessages = {
  invalid_message:
    "These answers could not be accepted. Close feedback and try again later.",
  unauthorized:
    "Your session has ended. Please sign in again to share feedback.",
  forbidden: "Feedback is not available for this account right now.",
  not_found: "Feedback is not available for this report.",
  conflict:
    "This feedback attempt could not be confirmed. Close feedback and try again later.",
  rate_limited: "Feedback is not available again yet.",
  unavailable: "Feedback is temporarily unavailable. Please try again.",
  invalid_response:
    "We couldn’t verify the feedback response. Please try again.",
  network:
    "We couldn’t confirm the request. Check your connection and try again.",
} as const;
export class SurveyError extends Error {
  constructor(
    readonly code: keyof typeof errorMessages,
    readonly nextEligibleAt: string | null = null,
  ) {
    super(errorMessages[code]);
    this.name = "SurveyError";
  }
}
const uuid =
  /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const ratings = [
  "confidenceBefore",
  "usefulness",
  "realism",
  "confidenceAfter",
];
const answerKeys = [...ratings, "wouldPay", "priceBand"];
const encoder = new TextEncoder();
const limit = 4096;
const errorStatuses = {
  400: "invalid_message",
  401: "unauthorized",
  403: "forbidden",
  404: "not_found",
  409: "conflict",
  429: "rate_limited",
  503: "unavailable",
} as const;

function invalid(): never {
  throw new SurveyError("invalid_response");
}
function record(
  value: unknown,
  keys: readonly string[],
): Record<string, unknown> {
  if (
    value === null ||
    typeof value !== "object" ||
    Array.isArray(value) ||
    Object.keys(value).length !== keys.length ||
    !keys.every((key) => Object.hasOwn(value, key))
  )
    invalid();
  return value as Record<string, unknown>;
}
function date(value: unknown): value is string | null {
  if (value === null) return true;
  if (
    typeof value !== "string" ||
    value.startsWith("0000-") ||
    !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(
      value,
    )
  )
    return false;
  return (
    Number.isFinite(Date.parse(value)) &&
    new Date(value).toISOString().slice(0, 19) === value.slice(0, 19)
  );
}
function validatePayload(payload: SurveyPayload): void {
  const allowed =
    payload.context === "pre_interview"
      ? ["confidenceBefore"]
      : payload.context === "post_report"
        ? ["usefulness", "realism", "confidenceAfter", "wouldPay", "priceBand"]
        : payload.context === "coming_soon"
          ? ["wouldPay", "priceBand"]
          : [];
  const item = payload as unknown as Record<string, unknown>;
  if (
    !allowed.length ||
    payload.schemaVersion !== 1 ||
    !uuid.test(payload.submissionId) ||
    Object.keys(payload).some(
      (key) =>
        ![
          "schemaVersion",
          "submissionId",
          "context",
          "interviewId",
          ...allowed,
        ].includes(key),
    ) ||
    (payload.context === "post_report" && !uuid.test(payload.interviewId)) ||
    (item.interviewId != null &&
      (payload.context === "coming_soon" ||
        typeof item.interviewId !== "string" ||
        !uuid.test(item.interviewId))) ||
    ratings.some(
      (key) =>
        item[key] != null && ![1, 2, 3, 4, 5].includes(item[key] as number),
    ) ||
    (item.wouldPay != null &&
      !["yes", "maybe", "no"].includes(item.wouldPay as string)) ||
    (item.priceBand != null &&
      !["5", "10", "15", "20_plus", "wont_pay"].includes(
        item.priceBand as string,
      ))
  )
    throw new SurveyError("invalid_message");
}

async function readJSON(
  response: Response,
  signal: AbortSignal,
): Promise<unknown> {
  const reader = response.body?.getReader();
  if (!reader) invalid();
  const buffer = new Uint8Array(limit);
  let size = 0;
  const cancel = () => {
    void reader.cancel().catch(() => undefined);
  };
  signal.addEventListener("abort", cancel, { once: true });
  try {
    while (true) {
      if (signal.aborted) throw new SurveyError("network");
      const chunk = await reader.read();
      if (signal.aborted) throw new SurveyError("network");
      if (chunk.done) break;
      if (size + chunk.value.byteLength > limit) invalid();
      buffer.set(chunk.value, size);
      size += chunk.value.byteLength;
    }
    return parseWireJSON(
      new TextDecoder("utf-8", { fatal: true }).decode(
        buffer.subarray(0, size),
      ),
      limit,
    );
  } catch (error) {
    if (error instanceof SurveyError) throw error;
    invalid();
  } finally {
    signal.removeEventListener("abort", cancel);
    cancel();
    reader.releaseLock();
    buffer.fill(0);
  }
}

async function request(
  path: string,
  signal?: AbortSignal,
  body?: string,
): Promise<unknown> {
  const controller = new AbortController();
  const abort = () => controller.abort();
  signal?.addEventListener("abort", abort, { once: true });
  if (signal?.aborted) abort();
  const timer = setTimeout(abort, 10_000);
  let rejectAbort!: (error: Error) => void;
  const aborted = new Promise<never>((_, reject) => {
    rejectAbort = reject;
  });
  const onAbort = () => rejectAbort(new SurveyError("network"));
  controller.signal.addEventListener("abort", onAbort, { once: true });
  try {
    if (controller.signal.aborted) throw new SurveyError("network");
    return await Promise.race([
      (async () => {
        const response = await fetch(path, {
          method: body === undefined ? "GET" : "POST",
          credentials: "same-origin",
          cache: "no-store",
          redirect: "error",
          signal: controller.signal,
          headers: {
            Accept: "application/json",
            ...(body === undefined
              ? {}
              : { "Content-Type": "application/json" }),
          },
          ...(body === undefined ? {} : { body }),
        });
        if (controller.signal.aborted || response.redirected) {
          void response.body?.cancel().catch(() => undefined);
          invalid();
        }
        if (
          !/^application\/json(?:\s*;|$)/i.test(
            response.headers.get("Content-Type") ?? "",
          )
        ) {
          void response.body?.cancel().catch(() => undefined);
          invalid();
        }
        const value = await readJSON(response, controller.signal);
        if (response.status === 200) return value;
        const expected =
          errorStatuses[response.status as keyof typeof errorStatuses];
        if (!expected) invalid();
        const item = record(value, ["schemaVersion", "code", "nextEligibleAt"]);
        if (
          item.schemaVersion !== 1 ||
          item.code !== expected ||
          !date(item.nextEligibleAt)
        )
          invalid();
        throw new SurveyError(expected, item.nextEligibleAt);
      })(),
      aborted,
    ]);
  } catch (error) {
    if (error instanceof SurveyError) throw error;
    throw new SurveyError("network");
  } finally {
    clearTimeout(timer);
    controller.signal.removeEventListener("abort", onAbort);
    signal?.removeEventListener("abort", abort);
  }
}

export async function getSurveyStatus(
  target: SurveyTarget,
  signal?: AbortSignal,
): Promise<SurveyStatus> {
  if (
    target.context !== "coming_soon" &&
    (target.context !== "post_report" || !uuid.test(target.interviewId))
  )
    throw new SurveyError("invalid_message");
  const query = new URLSearchParams({ context: target.context });
  if (target.context === "post_report")
    query.set("interviewId", target.interviewId);
  const item = record(await request(`/api/survey?${query}`, signal), [
    "schemaVersion",
    "canSubmit",
    "nextEligibleAt",
  ]);
  if (
    item.schemaVersion !== 1 ||
    typeof item.canSubmit !== "boolean" ||
    !date(item.nextEligibleAt)
  )
    invalid();
  return Object.freeze({
    schemaVersion: 1,
    canSubmit: item.canSubmit,
    nextEligibleAt: item.nextEligibleAt,
  });
}

/** Keep the same immutable payload and submissionId when retrying an uncertain attempt. */
export async function submitSurvey(
  payload: SurveyPayload,
  signal?: AbortSignal,
): Promise<SurveyResult> {
  validatePayload(payload);
  if (
    !answerKeys.some(
      (key) => (payload as unknown as Record<string, unknown>)[key] != null,
    )
  )
    return Object.freeze({
      schemaVersion: 1,
      code: "skipped",
      nextEligibleAt: null,
    });
  const body = JSON.stringify(payload);
  if (encoder.encode(body).byteLength > 2048)
    throw new SurveyError("invalid_message");
  const item = record(await request("/api/survey", signal, body), [
    "schemaVersion",
    "code",
    "nextEligibleAt",
  ]);
  if (
    item.schemaVersion !== 1 ||
    !["accepted", "duplicate", "skipped"].includes(item.code as string) ||
    !date(item.nextEligibleAt)
  )
    invalid();
  return Object.freeze({
    schemaVersion: 1,
    code: item.code as SurveyResult["code"],
    nextEligibleAt: item.nextEligibleAt,
  });
}
