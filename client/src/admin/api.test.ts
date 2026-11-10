import { afterEach, describe, expect, it, vi } from "vitest";
import fixture from "./preview.json";
import {
  AdminError,
  createAdminClient,
  parseDashboard,
  query,
  tableIds,
  type Filters,
} from "./api";

const filters: Filters = {
  start: "2026-11-01",
  end: "2026-11-03",
  specialty: null,
};
afterEach(() => vi.unstubAllGlobals());
const reply = (value: unknown, status = 200) =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" },
  });

describe("admin API boundary", () => {
  it("accepts all aggregate panels, preserving missing values and explicit zero", () => {
    const value = parseDashboard(fixture);
    expect(value.tables.map((table) => table.id)).toEqual(tableIds);
    expect(value.tables.find((table) => table.id === "costs")?.rows[0]).toEqual(
      [4, 2, 3, 1, 4, 4 / 3, null, null],
    );
    expect(
      value.tables
        .find((table) => table.id === "surveys")
        ?.rows.some((row) => row.includes(0)),
    ).toBe(true);
  });
  it.each([
    { ...fixture, email: "synthetic-private" },
    { ...fixture, tables: fixture.tables.slice(1) },
    { ...fixture, schemaVersion: true },
    { ...fixture, instructionVersion: "faculty text" },
    {
      ...fixture,
      tables: fixture.tables.map((table, i) =>
        i ? table : { ...table, rows: [[true]] },
      ),
    },
    {
      ...fixture,
      tables: fixture.tables.map((table, i) =>
        i ? table : { ...table, rows: [["x", Infinity, "x"]] },
      ),
    },
  ])("rejects malformed aggregate envelopes", (value) => {
    expect(() => parseDashboard(value)).toThrow(AdminError);
  });
  it("sends only date/specialty filters and requires matching response filters", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(reply(fixture))
      .mockResolvedValueOnce(reply(fixture));
    vi.stubGlobal("fetch", fetcher);
    const client = createAdminClient();
    await client.metrics(filters);
    expect(fetcher.mock.calls[0][0]).toBe(
      `/api/admin/metrics?${query(filters)}`,
    );
    expect(fetcher.mock.calls[0][1]).toMatchObject({
      credentials: "same-origin",
      redirect: "error",
      cache: "no-store",
    });
    await expect(
      client.metrics({ ...filters, specialty: "general-surgery" }),
    ).rejects.toThrow(AdminError);
  });
  it("never exposes server diagnostics or credentials in errors", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValue(
        reply({ detail: "synthetic-private-email-code" }, 403),
      );
    vi.stubGlobal("fetch", fetcher);
    await expect(
      createAdminClient().code("student@example.invalid"),
    ).rejects.toThrow("Administrator access is required.");
  });
  it("uses JSON bodies for tools and preserves the grant key across caller retries", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(reply({ code: "ABCD-EFGH" }))
      .mockResolvedValueOnce(reply({ granted: true }))
      .mockResolvedValueOnce(reply({ granted: true }));
    vi.stubGlobal("fetch", fetcher);
    const client = createAdminClient();
    expect(await client.code("student@example.invalid")).toBe("ABCD-EFGH");
    const id = crypto.randomUUID();
    await client.grant("student@example.invalid", id);
    await client.grant("student@example.invalid", id);
    expect(fetcher.mock.calls[1]).toEqual(fetcher.mock.calls[2]);
    expect(fetcher.mock.calls[1][0]).toBe("/api/admin/grant-extra");
    expect(JSON.parse(String(fetcher.mock.calls[1][1]?.body))).toEqual({
      email: "student@example.invalid",
      requestId: id,
    });
  });
  it("downloads CSV only through the filtered authenticated route", async () => {
    const csv =
      "table,start,end,specialty,row,column,value\r\nusage,2026-11-01,2026-11-03,all,1,note,Rates are fractions (0–1) · café\r\n";
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(
      new Response("\ufeff" + csv, {
        headers: { "Content-Type": "text/csv" },
      }),
    );
    vi.stubGlobal("fetch", fetcher);
    const result = await createAdminClient().export({
      ...filters,
      specialty: "general-surgery",
    });
    expect(result).toBeInstanceOf(Blob);
    const bytes = await new Promise<ArrayBuffer>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result as ArrayBuffer);
      reader.onerror = () =>
        reject(new Error("Could not inspect synthetic CSV"));
      reader.readAsArrayBuffer(result);
    });
    expect([...new Uint8Array(bytes).slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf]);
    expect(new TextDecoder().decode(bytes)).toBe(csv);
    expect(fetcher.mock.calls[0][0]).toBe(
      "/api/admin/export.csv?start=2026-11-01&end=2026-11-03&specialty=general-surgery",
    );
  });
  it("rejects incorrect response types, duplicate JSON fields and oversized responses", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(new Response("{}"))
      .mockResolvedValueOnce(
        new Response('{"code":"ABCD-EFGH","code":"ABCD-EFGH"}', {
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response("x".repeat(2 * 1024 * 1024 + 1), {
          headers: { "Content-Type": "application/json" },
        }),
      );
    vi.stubGlobal("fetch", fetcher);
    const client = createAdminClient();
    for (let i = 0; i < 3; i++)
      await expect(client.code("student@example.invalid")).rejects.toThrow(
        AdminError,
      );
  });
});
