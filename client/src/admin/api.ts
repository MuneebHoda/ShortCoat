import { parseWireJSON } from "../interview/protocol";

export type Filters = {
  start: string;
  end: string;
  specialty: "internal-medicine" | "general-surgery" | null;
};
export type Cell = string | number | null;
export const tableIds = [
  "funnel",
  "usage",
  "daily",
  "specialties",
  "styles",
  "coming_soon",
  "surveys",
  "confidence",
  "willingness",
  "price_bands",
  "costs",
  "models",
  "errors",
  "versions",
  "plan",
] as const;
export type AggregateTable = {
  id: string;
  title: string;
  columns: string[];
  rows: Cell[][];
  note: string;
};
export type Dashboard = {
  schemaVersion: 1;
  filters: Filters;
  instructionVersion: string;
  contentStatus: "unknown" | "draft" | "reviewed";
  tables: AggregateTable[];
};
export class AdminError extends Error {
  constructor(readonly status: number) {
    super(
      status === 401
        ? "Sign in to access the pilot dashboard."
        : status === 403
          ? "Administrator access is required."
          : status === 400
            ? "Check the dates and invited recipient. Grants require an existing pilot account."
            : "Admin tools are unavailable. Please try again.",
    );
  }
}

function invalid(): never {
  throw new AdminError(502);
}
function object(value: unknown, keys: string[]): Record<string, unknown> {
  if (
    !value ||
    typeof value !== "object" ||
    Array.isArray(value) ||
    Object.keys(value).length !== keys.length ||
    !keys.every((key) => Object.hasOwn(value, key))
  )
    invalid();
  return value as Record<string, unknown>;
}
function text(value: unknown, max = 256): string {
  if (typeof value !== "string" || value.length > max) invalid();
  return value;
}
function iso(value: unknown): string {
  const result = text(value, 10);
  if (
    !/^\d{4}-\d{2}-\d{2}$/.test(result) ||
    !Number.isFinite(Date.parse(result)) ||
    new Date(result).toISOString().slice(0, 10) !== result
  )
    invalid();
  return result;
}
export function parseDashboard(value: unknown): Dashboard {
  const v = object(value, [
    "schemaVersion",
    "filters",
    "instructionVersion",
    "contentStatus",
    "tables",
  ]);
  const f = object(v.filters, ["start", "end", "specialty"]);
  const filters: Filters = {
    start: iso(f.start),
    end: iso(f.end),
    specialty: null,
  };
  if (
    f.specialty !== null &&
    f.specialty !== "internal-medicine" &&
    f.specialty !== "general-surgery"
  )
    invalid();
  filters.specialty = f.specialty;
  const version = text(v.instructionVersion, 80);
  if (
    !/^[A-Za-z0-9._-]+\+[0-9a-f]{8}$/.test(version) ||
    v.schemaVersion !== 1 ||
    !["unknown", "draft", "reviewed"].includes(String(v.contentStatus)) ||
    !Array.isArray(v.tables) ||
    v.tables.length !== tableIds.length
  )
    invalid();
  const seen = new Set<string>();
  const tables = v.tables.map((item: unknown): AggregateTable => {
    const t = object(item, ["id", "title", "columns", "rows", "note"]);
    const id = text(t.id, 32);
    if (
      !tableIds.some((key) => key === id) ||
      seen.has(id) ||
      !Array.isArray(t.columns) ||
      t.columns.length < 1 ||
      t.columns.length > 32 ||
      !Array.isArray(t.rows) ||
      t.rows.length > 10000
    )
      invalid();
    seen.add(id);
    const columns = t.columns.map((column: unknown) => text(column, 128));
    if (new Set(columns).size !== columns.length) invalid();
    const rows = t.rows.map((row: unknown): Cell[] => {
      if (!Array.isArray(row) || row.length !== columns.length) invalid();
      return row.map((cell: unknown): Cell => {
        if (cell === null) return null;
        if (typeof cell === "string") return text(cell);
        if (
          typeof cell === "number" &&
          Number.isFinite(cell) &&
          Math.abs(cell) <= Number.MAX_SAFE_INTEGER
        )
          return cell;
        return invalid();
      });
    });
    return {
      id,
      title: text(t.title),
      columns,
      rows,
      note: text(t.note, 3000),
    };
  });
  const status = v.contentStatus;
  if (status !== "unknown" && status !== "draft" && status !== "reviewed")
    invalid();
  return {
    schemaVersion: 1,
    filters,
    instructionVersion: version,
    contentStatus: status,
    tables,
  };
}

export type Admission = {
  paused: boolean;
  changedAt: string;
  pending: number;
  started: number;
  capacity: number;
};
function count(value: unknown, max = 1_000_000): number {
  if (
    typeof value !== "number" ||
    !Number.isSafeInteger(value) ||
    value < 0 ||
    value > max
  )
    invalid();
  return value;
}
// Release admission (#109): the pause and status counts only, no identities.
export function parseAdmission(value: unknown): Admission {
  const v = object(value, [
    "paused",
    "changedAt",
    "pending",
    "started",
    "capacity",
  ]);
  const changedAt = text(v.changedAt, 40);
  if (typeof v.paused !== "boolean" || !Number.isFinite(Date.parse(changedAt)))
    invalid();
  const capacity = count(v.capacity, 5);
  if (capacity < 1) invalid();
  return {
    paused: v.paused,
    changedAt,
    pending: count(v.pending),
    started: count(v.started),
    capacity,
  };
}

export function query(filters: Filters): string {
  const params = new URLSearchParams({
    start: filters.start,
    end: filters.end,
  });
  if (filters.specialty) params.set("specialty", filters.specialty);
  return params.toString();
}

async function read(response: Response): Promise<string> {
  if (!response.body) invalid();
  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let result = "",
    bytes = 0;
  try {
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) break;
      bytes += chunk.value.byteLength;
      if (bytes > 2 * 1024 * 1024) invalid();
      result += decoder.decode(chunk.value, { stream: true });
    }
    return result + decoder.decode();
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}

export interface AdminClient {
  metrics(filters: Filters, signal?: AbortSignal): Promise<Dashboard>;
  export(filters: Filters, signal?: AbortSignal): Promise<Blob>;
  code(email: string): Promise<string>;
  grant(email: string, requestId: string): Promise<void>;
  admission(signal?: AbortSignal): Promise<Admission>;
  setAdmission(paused: boolean): Promise<Admission>;
}
export function createAdminClient(): AdminClient {
  async function request(
    path: string,
    init: RequestInit = {},
    csv = false,
  ): Promise<unknown> {
    try {
      const response = await fetch(`/api/admin/${path}`, {
        ...init,
        credentials: "same-origin",
        redirect: "error",
        cache: "no-store",
        headers: {
          Accept: csv ? "text/csv" : "application/json",
          ...(init.body ? { "Content-Type": "application/json" } : {}),
        },
      });
      if (!response.ok) throw new AdminError(response.status);
      const contentType = response.headers.get("content-type") ?? "";
      if (!contentType.startsWith(csv ? "text/csv" : "application/json"))
        invalid();
      const result = await read(response);
      return csv
        ? new Blob(["\ufeff", result], { type: "text/csv;charset=utf-8" })
        : parseWireJSON(result, 2 * 1024 * 1024);
    } catch (error) {
      if (init.signal?.aborted)
        throw new DOMException("Cancelled", "AbortError");
      if (error instanceof AdminError) throw error;
      throw new AdminError(503);
    }
  }
  return {
    async metrics(filters, signal) {
      const result = parseDashboard(
        await request(`metrics?${query(filters)}`, { signal }),
      );
      if (query(result.filters) !== query(filters)) invalid();
      return result;
    },
    async export(filters, signal) {
      const value = await request(
        `export.csv?${query(filters)}`,
        { signal },
        true,
      );
      if (!(value instanceof Blob)) invalid();
      return value;
    },
    async code(email) {
      const result = object(
        await request("generate-code", {
          method: "POST",
          body: JSON.stringify({ email }),
        }),
        ["code"],
      );
      const value = text(result.code, 9);
      if (
        !/^[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{4}-[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{4}$/.test(
          value,
        )
      )
        invalid();
      return value;
    },
    async grant(email, requestId) {
      const result = object(
        await request("grant-extra", {
          method: "POST",
          body: JSON.stringify({ email, requestId }),
        }),
        ["granted"],
      );
      if (result.granted !== true) invalid();
    },
    async admission(signal) {
      return parseAdmission(await request("admission", { signal }));
    },
    async setAdmission(paused) {
      const result = parseAdmission(
        await request("admission", {
          method: "POST",
          body: JSON.stringify({ paused }),
        }),
      );
      if (result.paused !== paused) invalid();
      return result;
    },
  };
}
