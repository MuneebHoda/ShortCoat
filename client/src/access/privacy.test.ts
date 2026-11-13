import { describe, expect, it, vi } from "vitest";

import { createPrivacyClient, PrivacyError } from "./privacy";

function reply(value: unknown, status = 200) {
  return new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const status = { schemaVersion: 1, noticeVersion: 1, acknowledged: false };

describe("privacy acknowledgement client", () => {
  it("reads status and acknowledges the current version only", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(reply(status))
      .mockResolvedValueOnce(reply({ ...status, acknowledged: true }));
    const client = createPrivacyClient(fetcher);
    expect(await client.status()).toEqual({
      noticeVersion: 1,
      acknowledged: false,
    });
    expect(await client.acknowledge()).toEqual({
      noticeVersion: 1,
      acknowledged: true,
    });
    expect(fetcher.mock.calls[0]).toEqual([
      "/api/privacy",
      expect.objectContaining({
        method: "GET",
        credentials: "same-origin",
        cache: "no-store",
      }),
    ]);
    const [path, init] = fetcher.mock.calls[1]!;
    expect(path).toBe("/api/privacy/acknowledge");
    expect(init).toMatchObject({ method: "POST", credentials: "same-origin" });
    // Metadata only: the version number, nothing about the student.
    expect(JSON.parse(String(init?.body))).toEqual({
      schemaVersion: 1,
      noticeVersion: 1,
    });
  });

  it.each([
    [reply(status, 401), "unauthorized"],
    [reply({ code: "privacy_unavailable" }, 503), "unavailable"],
    [reply({ ...status, noticeVersion: 2 }), "unavailable"],
    [reply({ ...status, acknowledged: "yes" }), "unavailable"],
    [reply({ ...status, extra: "SYNTHETIC_PRIVATE_VALUE" }), "unavailable"],
    [reply({ ...status, schemaVersion: 2 }), "unavailable"],
    [new Response("not json"), "unavailable"],
  ])(
    "refuses an unexpected answer with a fixed code (%#)",
    async (response, code) => {
      const client = createPrivacyClient(
        vi.fn<typeof fetch>().mockResolvedValue(response),
      );
      const failure = await client.status().catch((error: unknown) => error);
      expect(failure).toBeInstanceOf(PrivacyError);
      expect((failure as PrivacyError).code).toBe(code);
      expect((failure as Error).message).not.toContain(
        "SYNTHETIC_PRIVATE_VALUE",
      );
    },
  );

  it("maps a network failure to unavailable", async () => {
    const client = createPrivacyClient(
      vi.fn<typeof fetch>().mockRejectedValue(new TypeError("SYNTHETIC")),
    );
    await expect(client.acknowledge()).rejects.toMatchObject({
      code: "unavailable",
    });
  });
});
