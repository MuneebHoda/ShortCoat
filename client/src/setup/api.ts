import {
  parseStartRequest,
  parseWireJSON,
  type StartRequest,
} from "../interview/protocol";

export type SetupConfiguration = Readonly<
  Omit<StartRequest, "schemaVersion" | "setupId"> & {
    programName?: string;
    programNotes?: string;
  }
>;
export type SetupDocuments = Readonly<{
  cv?: File;
  personalStatement?: File;
  personalStatementText?: string;
}>;
type Education = Readonly<{
  id: string;
  degree: string;
  institution: string;
  years: string | null;
  honors: readonly string[];
}>;
type Experience = Readonly<{
  id: string;
  category:
    | "clinical"
    | "research"
    | "leadership"
    | "service"
    | "teaching"
    | "work"
    | "other";
  title: string;
  organization: string | null;
  timeframe: string | null;
  highlights: readonly string[];
}>;
export type CvProfile = Readonly<{
  education: readonly Education[];
  experiences: readonly Experience[];
  research: Readonly<{
    publicationsCount: number | null;
    presentationsCount: number | null;
    topics: readonly string[];
  }>;
  awards: readonly Readonly<{
    id: string;
    name: string;
    year: string | null;
  }>[];
  skillsAndLanguages: readonly string[];
  interests: readonly string[];
  gapsOrTransitions: readonly Readonly<{ id: string; description: string }>[];
  talkingPoints: readonly Readonly<{ id: string; text: string; why: string }>[];
}>;
export type ReviewFact = Readonly<{
  id: string;
  path: readonly (string | number)[];
}>;
export type ReviewResponse = Readonly<{
  processingOutcome: "COMPLETE" | "PARTIAL" | null;
  interviewReady: boolean;
  notices: readonly string[];
  setupId: string;
  cvProfile: CvProfile | null;
  facts: readonly ReviewFact[];
  removedFactIds: readonly string[];
  extraction: Readonly<
    Partial<
      Record<
        "cv" | "personalStatement",
        Readonly<{
          format: "pdf" | "docx";
          outcome: "text" | "insufficient_text";
          pageCount: number | null;
        }>
      >
    >
  >;
}>;

const messages = {
  planner_disabled:
    "Document planning is not enabled. Continue without documents or contact the pilot team.",
  planner_timeout:
    "Document planning took too long. Try again or continue without documents.",
  planner_failed:
    "The planning service could not complete this request. Try again or continue without documents.",
  invalid_request: "Check your setup and selected documents, then try again.",
  unsupported_format: "Choose a PDF or DOCX file.",
  file_too_large: "Each file must be 5 MiB or smaller.",
  empty_file: "The document is empty. Choose another file or skip it.",
  malformed_document:
    "The document could not be read. Choose another file or skip it.",
  encrypted_pdf: "Choose a PDF that is not password protected.",
  unsafe_document:
    "The document could not be processed safely. Choose another file.",
  resource_limit:
    "The document is too complex to process. Choose a simpler file.",
  invalid_profile:
    "A valid profile could not be prepared. Try again or skip the documents.",
  insufficient_text:
    "There is not enough readable text. Choose another file or paste your statement.",
  unauthorized: "Your session has ended. Please sign in again.",
  forbidden: "This request is not permitted. Reload and try again.",
  expired: "This setup is no longer available. Please prepare it again.",
  not_found: "This setup is no longer available. Please prepare it again.",
  busy: "Document processing is busy. Please try again shortly.",
  unavailable:
    "Document processing is unavailable. Try again or continue without documents.",
  network: "We could not connect. Check your connection and try again.",
  invalid_response: "We could not verify the setup response. Please try again.",
  cancelled: "The request was cancelled.",
} as const;
export type SetupErrorCode = keyof typeof messages;
export class SetupError extends Error {
  constructor(readonly code: SetupErrorCode) {
    super(messages[code]);
    this.name = "SetupError";
  }
}
export interface SetupClient {
  parse(
    configuration: SetupConfiguration,
    documents: SetupDocuments,
    signal?: AbortSignal,
  ): Promise<ReviewResponse>;
  review(setupId: string, signal?: AbortSignal): Promise<ReviewResponse>;
  remove(
    setupId: string,
    factIds: readonly string[],
    signal?: AbortSignal,
  ): Promise<ReviewResponse>;
  discard(setupId: string, signal?: AbortSignal): Promise<void>;
}

const MAX_RESPONSE_BYTES = 1024 * 1024;
const MAX_FILE_BYTES = 5 * 1024 * 1024;
const MAX_TEXT_BYTES = 512 * 1024;
const MAX_FACTS = 456;
const encoder = new TextEncoder();
const uuid =
  /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const factId = /^[A-Za-z0-9_-]{1,128}$/;
function invalid(): never {
  throw new SetupError("invalid_response");
}
function invalidInput(): never {
  throw new SetupError("invalid_request");
}
function cancelled(signal?: AbortSignal): void {
  if (signal?.aborted) throw new SetupError("cancelled");
}
function object(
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
function text(value: unknown, max = 4000): string {
  if (typeof value !== "string" || !value.trim() || [...value].length > max)
    invalid();
  return value;
}
function nullableText(value: unknown, max = 4000): string | null {
  return value === null ? null : text(value, max);
}
function array<T>(
  value: unknown,
  item: (value: unknown) => T,
  max = 64,
): readonly T[] {
  if (!Array.isArray(value) || value.length > max) invalid();
  return Object.freeze(value.map(item));
}
function identifier(value: unknown): string {
  if (typeof value !== "string" || !factId.test(value)) invalid();
  return value;
}
function count(value: unknown): number | null {
  if (
    value !== null &&
    (typeof value !== "number" || !Number.isSafeInteger(value) || value < 0)
  )
    invalid();
  return value;
}
function strings(value: unknown): readonly string[] {
  return array(value, (item) => text(item));
}

function profile(value: unknown): CvProfile {
  const p = object(value, [
    "education",
    "experiences",
    "research",
    "awards",
    "skillsAndLanguages",
    "interests",
    "gapsOrTransitions",
    "talkingPoints",
  ]);
  const research = object(p.research, [
    "publicationsCount",
    "presentationsCount",
    "topics",
  ]);
  return Object.freeze({
    education: array(p.education, (value) => {
      const item = object(value, [
        "id",
        "degree",
        "institution",
        "years",
        "honors",
      ]);
      return Object.freeze({
        id: identifier(item.id),
        degree: text(item.degree),
        institution: text(item.institution),
        years: nullableText(item.years, 256),
        honors: strings(item.honors),
      });
    }),
    experiences: array(p.experiences, (value) => {
      const item = object(value, [
        "id",
        "category",
        "title",
        "organization",
        "timeframe",
        "highlights",
      ]);
      if (
        ![
          "clinical",
          "research",
          "leadership",
          "service",
          "teaching",
          "work",
          "other",
        ].includes(item.category as string)
      )
        invalid();
      return Object.freeze({
        id: identifier(item.id),
        category: item.category as Experience["category"],
        title: text(item.title),
        organization: nullableText(item.organization),
        timeframe: nullableText(item.timeframe, 256),
        highlights: strings(item.highlights),
      });
    }),
    research: Object.freeze({
      publicationsCount: count(research.publicationsCount),
      presentationsCount: count(research.presentationsCount),
      topics: strings(research.topics),
    }),
    awards: array(p.awards, (value) => {
      const item = object(value, ["id", "name", "year"]);
      return Object.freeze({
        id: identifier(item.id),
        name: text(item.name),
        year: nullableText(item.year, 256),
      });
    }),
    skillsAndLanguages: strings(p.skillsAndLanguages),
    interests: strings(p.interests),
    gapsOrTransitions: array(p.gapsOrTransitions, (value) => {
      const item = object(value, ["id", "description"]);
      return Object.freeze({
        id: identifier(item.id),
        description: text(item.description),
      });
    }),
    talkingPoints: array(
      p.talkingPoints,
      (value) => {
        const item = object(value, ["id", "text", "why"]);
        return Object.freeze({
          id: identifier(item.id),
          text: text(item.text),
          why: text(item.why),
        });
      },
      6,
    ),
  });
}

/** Validate the public review projection only; private provenance stays on the server. */
export function parseReviewResponse(value: unknown): ReviewResponse {
  const item = object(value, [
    "processingOutcome",
    "interviewReady",
    "notices",
    "setupId",
    "cvProfile",
    "facts",
    "removedFactIds",
    "extraction",
  ]);
  if (typeof item.setupId !== "string" || !uuid.test(item.setupId)) invalid();
  const cvProfile = item.cvProfile === null ? null : profile(item.cvProfile);
  if (
    typeof item.interviewReady !== "boolean" ||
    (cvProfile === null
      ? item.processingOutcome !== null || !item.interviewReady
      : !["COMPLETE", "PARTIAL"].includes(String(item.processingOutcome)) ||
        item.interviewReady !== (item.processingOutcome === "COMPLETE"))
  )
    invalid();
  const noticeCodes = new Set([
    "optional_values_normalized",
    "facts_excluded",
    "personalization_excluded",
    "context_excluded",
    "red_flag_unresolved",
    "talking_points_missing",
    "questions_missing",
    "img_verification_missing",
  ]);
  const notices = array(
    item.notices,
    (value) => {
      if (typeof value !== "string" || !noticeCodes.has(value)) invalid();
      return value as string;
    },
    noticeCodes.size,
  );
  if (new Set(notices).size !== notices.length) invalid();
  const expected = new Map<string, string | null>();
  if (cvProfile) {
    for (const section of [
      "education",
      "experiences",
      "awards",
      "gapsOrTransitions",
      "talkingPoints",
    ] as const) {
      cvProfile[section].forEach((fact, index) =>
        expected.set(JSON.stringify([section, index]), fact.id),
      );
    }
    for (const name of ["publicationsCount", "presentationsCount"] as const) {
      if (cvProfile.research[name] !== null)
        expected.set(JSON.stringify(["research", name]), null);
    }
    cvProfile.research.topics.forEach((_, index) =>
      expected.set(JSON.stringify(["research", "topics", index]), null),
    );
    for (const section of ["skillsAndLanguages", "interests"] as const)
      cvProfile[section].forEach((_, index) =>
        expected.set(JSON.stringify([section, index]), null),
      );
  }
  const seen = new Set<string>();
  const facts = array(
    item.facts,
    (value) => {
      const fact = object(value, ["id", "path"]);
      const id = identifier(fact.id);
      const path = array(
        fact.path,
        (part) => {
          if (
            typeof part !== "string" &&
            (typeof part !== "number" ||
              !Number.isSafeInteger(part) ||
              part < 0)
          )
            invalid();
          return part;
        },
        3,
      );
      const key = JSON.stringify(path);
      if (
        seen.has(id) ||
        !expected.has(key) ||
        (expected.get(key) !== null && expected.get(key) !== id)
      )
        invalid();
      expected.delete(key);
      seen.add(id);
      return Object.freeze({ id, path });
    },
    MAX_FACTS,
  );
  if (expected.size) invalid();
  const removedFactIds = array(item.removedFactIds, identifier, MAX_FACTS);
  if (
    new Set(removedFactIds).size !== removedFactIds.length ||
    removedFactIds.some((id) => seen.has(id))
  )
    invalid();
  const extractionValue = item.extraction;
  if (
    !extractionValue ||
    typeof extractionValue !== "object" ||
    Array.isArray(extractionValue) ||
    Object.keys(extractionValue).some(
      (key) => !["cv", "personalStatement"].includes(key),
    )
  )
    invalid();
  const extraction: Partial<
    Record<
      "cv" | "personalStatement",
      NonNullable<ReviewResponse["extraction"]["cv"]>
    >
  > = {};
  for (const key of ["cv", "personalStatement"] as const) {
    if (!Object.hasOwn(extractionValue, key)) continue;
    const entry = object((extractionValue as Record<string, unknown>)[key], [
      "format",
      "outcome",
      "pageCount",
    ]);
    if (
      (entry.format !== "pdf" && entry.format !== "docx") ||
      (entry.outcome !== "text" && entry.outcome !== "insufficient_text") ||
      (entry.format === "docx"
        ? entry.pageCount !== null
        : typeof entry.pageCount !== "number" ||
          !Number.isSafeInteger(entry.pageCount) ||
          entry.pageCount < 0 ||
          entry.pageCount > 100)
    )
      invalid();
    extraction[key] = Object.freeze({
      format: entry.format,
      outcome: entry.outcome,
      pageCount: entry.pageCount as number | null,
    });
  }
  return Object.freeze({
    setupId: item.setupId,
    processingOutcome:
      item.processingOutcome as ReviewResponse["processingOutcome"],
    interviewReady: item.interviewReady as boolean,
    notices,
    cvProfile,
    facts,
    removedFactIds,
    extraction: Object.freeze(extraction),
  });
}

export function validateConfiguration(
  value: SetupConfiguration,
): SetupConfiguration {
  try {
    if (
      Object.keys(value).some(
        (key) =>
          ![
            "specialty",
            "applicantType",
            "programType",
            "styles",
            "targetMinutes",
            "programName",
            "programNotes",
          ].includes(key),
      )
    )
      invalidInput();
    parseStartRequest({
      schemaVersion: 1,
      specialty: value.specialty,
      applicantType: value.applicantType,
      programType: value.programType,
      styles: value.styles,
      targetMinutes: value.targetMinutes,
      setupId: null,
    });
    if (
      (value.programName !== undefined &&
        (typeof value.programName !== "string" ||
          [...value.programName].length > 256)) ||
      (value.programNotes !== undefined &&
        (typeof value.programNotes !== "string" ||
          [...value.programNotes].length > 16000))
    )
      invalidInput();
    return Object.freeze({
      ...value,
      styles: Object.freeze([...value.styles]),
    });
  } catch {
    invalidInput();
  }
}

function validateDocuments(documents: SetupDocuments): void {
  if (
    Object.keys(documents).some(
      (key) =>
        !["cv", "personalStatement", "personalStatementText"].includes(key),
    ) ||
    (documents.personalStatement &&
      documents.personalStatementText !== undefined)
  )
    invalidInput();
  for (const file of [documents.cv, documents.personalStatement]) {
    if (file === undefined) continue;
    if (!(file instanceof File)) invalidInput();
    if (!/\.(pdf|docx)$/i.test(file.name))
      throw new SetupError("unsupported_format");
    if (!file.size) throw new SetupError("empty_file");
    if (file.size > MAX_FILE_BYTES) throw new SetupError("file_too_large");
  }
  if (documents.personalStatementText !== undefined) {
    if (typeof documents.personalStatementText !== "string") invalidInput();
    if (!documents.personalStatementText.trim())
      throw new SetupError("empty_file");
    if (encoder.encode(documents.personalStatementText).length > MAX_TEXT_BYTES)
      throw new SetupError("file_too_large");
  }
}

async function readJSON(
  response: Response,
  signal?: AbortSignal,
  limit = MAX_RESPONSE_BYTES,
): Promise<unknown> {
  cancelled(signal);
  const reader = response.body?.getReader();
  if (!reader) invalid();
  const buffer = new Uint8Array(limit);
  let size = 0;
  const abort = () => {
    void reader.cancel().catch(() => undefined);
  };
  signal?.addEventListener("abort", abort, { once: true });
  try {
    while (true) {
      const chunk = await reader.read();
      cancelled(signal);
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
  } catch {
    cancelled(signal);
    invalid();
  } finally {
    signal?.removeEventListener("abort", abort);
    void reader.cancel().catch(() => undefined);
    reader.releaseLock();
    buffer.fill(0);
  }
}

export function createSetupClient(fetcher: typeof fetch = fetch): SetupClient {
  async function request(
    path: string,
    body: BodyInit,
    signal?: AbortSignal,
    empty = false,
  ): Promise<unknown> {
    cancelled(signal);
    let response: Response;
    try {
      response = await fetcher(path, {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        redirect: "error",
        signal,
        headers: {
          Accept: "application/json",
          ...(typeof body === "string"
            ? { "Content-Type": "application/json" }
            : {}),
        },
        body,
      });
    } catch {
      cancelled(signal);
      throw new SetupError("network");
    }
    if (signal?.aborted) {
      void response.body?.cancel().catch(() => undefined);
      throw new SetupError("cancelled");
    }
    if (response.redirected) {
      void response.body?.cancel().catch(() => undefined);
      invalid();
    }
    if (response.status === 204 && empty) {
      void response.body?.cancel().catch(() => undefined);
      return;
    }
    if (response.status !== 200 || empty) {
      if ([401, 403, 404, 413, 415].includes(response.status)) {
        void response.body?.cancel().catch(() => undefined);
        throw new SetupError(
          (
            {
              401: "unauthorized",
              403: "forbidden",
              404: "not_found",
              413: "file_too_large",
              415: "unsupported_format",
            } as const
          )[response.status as 401 | 403 | 404 | 413 | 415],
        );
      }
      let code: SetupErrorCode =
        response.status >= 500 ? "unavailable" : "invalid_request";
      try {
        const error = object(await readJSON(response, signal, 4096), [
          "code",
          "message",
        ]);
        if (
          typeof error.code === "string" &&
          Object.hasOwn(messages, error.code) &&
          !["network", "invalid_response", "cancelled"].includes(error.code)
        )
          code = error.code as SetupErrorCode;
      } catch {
        cancelled(signal);
      }
      throw new SetupError(code);
    }
    return readJSON(response, signal);
  }
  function operationBody(setupId: string, factIds?: readonly string[]): string {
    if (
      typeof setupId !== "string" ||
      !uuid.test(setupId) ||
      (factIds !== undefined &&
        (!Array.isArray(factIds) ||
          factIds.length > MAX_FACTS ||
          new Set(factIds).size !== factIds.length ||
          factIds.some((id) => typeof id !== "string" || !factId.test(id))))
    )
      invalidInput();
    const result = JSON.stringify({
      setupId,
      ...(factIds === undefined ? {} : { factIds }),
    });
    if (encoder.encode(result).length > 64 * 1024) invalidInput();
    return result;
  }
  return {
    async parse(configuration, documents, signal) {
      const config = validateConfiguration(configuration);
      validateDocuments(documents);
      let body: string | FormData;
      if (documents.cv || documents.personalStatement) {
        body = new FormData();
        body.set("configuration", JSON.stringify(config));
        if (documents.cv) body.set("cv", documents.cv);
        if (documents.personalStatement)
          body.set("personalStatement", documents.personalStatement);
        if (documents.personalStatementText !== undefined)
          body.set("personalStatementText", documents.personalStatementText);
      } else
        body = JSON.stringify({
          configuration: config,
          ...(documents.personalStatementText === undefined
            ? {}
            : { personalStatementText: documents.personalStatementText }),
        });
      return parseReviewResponse(await request("/api/cv/parse", body, signal));
    },
    async review(setupId, signal) {
      return parseReviewResponse(
        await request("/api/cv/review", operationBody(setupId), signal),
      );
    },
    async remove(setupId, factIds, signal) {
      return parseReviewResponse(
        await request(
          "/api/cv/remove",
          operationBody(setupId, factIds),
          signal,
        ),
      );
    },
    async discard(setupId, signal) {
      await request("/api/cv/discard", operationBody(setupId), signal, true);
    },
  };
}
