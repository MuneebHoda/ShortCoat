import { NOTICE_VERSION } from "./privacy-notice";

/** Acknowledgement status for the signed-in student (#114). Numbers and flags only. */
export type PrivacyStatus = Readonly<{
  noticeVersion: number;
  acknowledged: boolean;
}>;

export interface PrivacyClient {
  status(signal?: AbortSignal): Promise<PrivacyStatus>;
  acknowledge(signal?: AbortSignal): Promise<PrivacyStatus>;
}

export class PrivacyError extends Error {
  constructor(readonly code: "unauthorized" | "unavailable") {
    super("Privacy acknowledgement is unavailable.");
  }
}

function parse(value: unknown): PrivacyStatus {
  if (
    !value ||
    typeof value !== "object" ||
    Object.keys(value).sort().join() !==
      "acknowledged,noticeVersion,schemaVersion"
  )
    throw new PrivacyError("unavailable");
  const record = value as Record<string, unknown>;
  if (
    record.schemaVersion !== 1 ||
    record.noticeVersion !== NOTICE_VERSION ||
    typeof record.acknowledged !== "boolean"
  )
    throw new PrivacyError("unavailable");
  return Object.freeze({
    noticeVersion: NOTICE_VERSION,
    acknowledged: record.acknowledged,
  });
}

export function createPrivacyClient(
  fetcher: typeof fetch = (...args) => globalThis.fetch(...args),
): PrivacyClient {
  async function call(path: string, init: RequestInit): Promise<PrivacyStatus> {
    let response: Response;
    try {
      response = await fetcher(path, {
        credentials: "same-origin",
        cache: "no-store",
        ...init,
      });
    } catch {
      throw new PrivacyError("unavailable");
    }
    if (response.status === 401) throw new PrivacyError("unauthorized");
    if (!response.ok) throw new PrivacyError("unavailable");
    try {
      return parse(await response.json());
    } catch {
      throw new PrivacyError("unavailable");
    }
  }
  return {
    status: (signal) => call("/api/privacy", { method: "GET", signal }),
    acknowledge: (signal) =>
      call("/api/privacy/acknowledge", {
        method: "POST",
        signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          schemaVersion: 1,
          noticeVersion: NOTICE_VERSION,
        }),
      }),
  };
}
