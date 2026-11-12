import { parseWireJSON } from "../interview/protocol";

export type PilotSession = Readonly<{
  authenticated: true;
  isAdmin: boolean;
}>;

export type Allowance = Readonly<{
  canStart: boolean;
  reason:
    | null
    | "active_interview"
    | "admission_paused"
    | "capacity_unavailable"
    | "allowance_unavailable";
  nextFreeAt: string | null;
  hasGrant: boolean;
}>;

const messages = {
  invalid_credentials: "That email and code don't match an invited account.",
  unauthorized: "Your session has ended. Please sign in again.",
  rate_limited: "Too many sign-in attempts. Please try again later.",
  forbidden: "This request is not permitted. Please reload and try again.",
  invalid_request: "Please check your sign-in details and try again.",
  unavailable: "Pilot access is unavailable. Please try again later.",
  network: "We couldn't connect. Check your connection and try again.",
  invalid_response: "We couldn't verify the response. Please try again.",
} as const;

export type PilotErrorCode = keyof typeof messages;

export class PilotError extends Error {
  constructor(readonly code: PilotErrorCode) {
    super(messages[code]);
    this.name = "PilotError";
  }
}

export interface PilotClient {
  current(signal?: AbortSignal): Promise<PilotSession | null>;
  login(
    email: string,
    code: string,
    signal?: AbortSignal,
  ): Promise<PilotSession>;
  logout(signal?: AbortSignal): Promise<void>;
  allowance(signal?: AbortSignal): Promise<Allowance>;
}

const maxResponseBytes = 4096;
const maxRequestBytes = 2048;
const encoder = new TextEncoder();
const cancelled = () =>
  new DOMException("Pilot request cancelled.", "AbortError");

function checkCancelled(signal?: AbortSignal): void {
  if (signal?.aborted) throw cancelled();
}

function invalid(): never {
  throw new PilotError("invalid_response");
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
  ) {
    invalid();
  }
  return value as Record<string, unknown>;
}

function session(value: unknown): PilotSession {
  const item = record(value, ["authenticated", "isAdmin"]);
  if (item.authenticated !== true || typeof item.isAdmin !== "boolean")
    invalid();
  return Object.freeze({ authenticated: true, isAdmin: item.isAdmin });
}

function utc(value: unknown): value is string {
  if (
    typeof value !== "string" ||
    value.startsWith("0000-") ||
    !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(
      value,
    )
  )
    return false;
  const milliseconds = Date.parse(value);
  return (
    Number.isFinite(milliseconds) &&
    new Date(milliseconds).toISOString().slice(0, 19) === value.slice(0, 19)
  );
}

function allowance(value: unknown): Allowance {
  const item = record(value, ["canStart", "reason", "nextFreeAt", "hasGrant"]);
  if (
    typeof item.canStart !== "boolean" ||
    typeof item.hasGrant !== "boolean" ||
    (item.reason !== null &&
      item.reason !== "active_interview" &&
      item.reason !== "admission_paused" &&
      item.reason !== "capacity_unavailable" &&
      item.reason !== "allowance_unavailable") ||
    (item.nextFreeAt !== null && !utc(item.nextFreeAt)) ||
    item.canStart !== (item.reason === null) ||
    (item.reason === "allowance_unavailable" &&
      (item.hasGrant || item.nextFreeAt === null))
  ) {
    invalid();
  }
  return Object.freeze({
    canStart: item.canStart,
    reason: item.reason,
    nextFreeAt: item.nextFreeAt,
    hasGrant: item.hasGrant,
  });
}

async function json(
  response: Response,
  signal?: AbortSignal,
): Promise<unknown> {
  checkCancelled(signal);
  let reader: ReadableStreamDefaultReader<Uint8Array> | undefined;
  try {
    reader = response.body?.getReader();
  } catch {
    invalid();
  }
  if (!reader) invalid();
  const ownedReader = reader;
  const buffer = new Uint8Array(maxResponseBytes);
  let size = 0;
  let cancelStarted = false;
  const cancel = () => {
    if (!cancelStarted) {
      cancelStarted = true;
      void ownedReader.cancel().catch(() => undefined);
    }
  };
  let rejectAbort: ((reason: unknown) => void) | undefined;
  const aborted = new Promise<never>((_resolve, reject) => {
    rejectAbort = reject;
  });
  const abort = () => {
    cancel();
    rejectAbort?.(cancelled());
  };
  signal?.addEventListener("abort", abort, { once: true });
  try {
    checkCancelled(signal);
    while (true) {
      const chunk = await Promise.race([ownedReader.read(), aborted]);
      checkCancelled(signal);
      if (chunk.done) break;
      if (size + chunk.value.byteLength > maxResponseBytes) invalid();
      buffer.set(chunk.value, size);
      size += chunk.value.byteLength;
    }
    const raw = new TextDecoder("utf-8", { fatal: true }).decode(
      buffer.subarray(0, size),
    );
    return parseWireJSON(raw, maxResponseBytes);
  } catch {
    checkCancelled(signal);
    invalid();
  } finally {
    signal?.removeEventListener("abort", abort);
    cancel();
    ownedReader.releaseLock();
    buffer.fill(0);
  }
}

export function createPilotClient(fetcher: typeof fetch = fetch): PilotClient {
  async function request(
    path: string,
    signal?: AbortSignal,
    body?: string,
  ): Promise<unknown> {
    checkCancelled(signal);
    let response: Response;
    try {
      response = await fetcher(path, {
        method: body === undefined ? "GET" : "POST",
        credentials: "same-origin",
        redirect: "error",
        cache: "no-store",
        signal,
        headers: {
          Accept: "application/json",
          ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        },
        ...(body === undefined ? {} : { body }),
      });
    } catch {
      checkCancelled(signal);
      throw new PilotError("network");
    }
    if (signal?.aborted) {
      void response.body?.cancel().catch(() => undefined);
      throw cancelled();
    }
    if (response.status !== 200 || response.redirected) {
      // Error bodies are not needed for the fixed endpoint/status contract.
      void response.body?.cancel().catch(() => undefined);
      if (response.redirected) invalid();
      const code: PilotErrorCode =
        response.status === 401
          ? path === "/api/auth/code"
            ? "invalid_credentials"
            : "unauthorized"
          : response.status === 400
            ? "invalid_request"
            : response.status === 403
              ? "forbidden"
              : response.status === 429
                ? "rate_limited"
                : response.status >= 500
                  ? "unavailable"
                  : "invalid_response";
      throw new PilotError(code);
    }
    return json(response, signal);
  }

  return {
    async current(signal) {
      try {
        return session(await request("/api/auth/me", signal));
      } catch (error) {
        if (error instanceof PilotError && error.code === "unauthorized")
          return null;
        throw error;
      }
    },
    async login(email, code, signal) {
      checkCancelled(signal);
      if (
        typeof email !== "string" ||
        typeof code !== "string" ||
        !email.length ||
        email.length > 512 ||
        !code.length ||
        code.length > 16
      ) {
        throw new PilotError("invalid_request");
      }
      const body = JSON.stringify({ email, code });
      if (encoder.encode(body).length > maxRequestBytes)
        throw new PilotError("invalid_request");
      return session(await request("/api/auth/code", signal, body));
    },
    async logout(signal) {
      const item = record(await request("/api/auth/logout", signal, "{}"), [
        "authenticated",
        "isAdmin",
      ]);
      if (item.authenticated !== false || item.isAdmin !== false) invalid();
    },
    async allowance(signal) {
      return allowance(await request("/api/allowance", signal));
    },
  };
}
