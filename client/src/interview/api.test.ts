import { afterEach, describe, expect, it, vi } from "vitest";
import examples from "../../tests/fixtures/interview_protocol.json";
import { startResponse } from "../../tests/fixtures/interview";
import { createStartClient } from "./api";
import { parseStartRequest } from "./protocol";

const request = parseStartRequest(
  examples.cases.find((item) => item.name === "valid_startRequest")?.value,
);
afterEach(() => vi.unstubAllGlobals());

describe("authenticated start client", () => {
  it("uses the approved same-origin JSON endpoint and validates its response", async () => {
    const fetch = vi
      .fn()
      .mockResolvedValue(new Response(JSON.stringify(startResponse)));
    vi.stubGlobal("fetch", fetch);
    const abort = new AbortController();
    expect(await createStartClient(request).start(abort.signal)).toEqual(
      startResponse,
    );
    expect(fetch).toHaveBeenCalledWith("/api/interview/start", {
      method: "POST",
      credentials: "same-origin",
      redirect: "error",
      cache: "no-store",
      signal: abort.signal,
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify(request),
    });
  });
  it.each([
    [401, "sign_in_required"],
    [503, "unavailable"],
    [500, "start_failed"],
  ])(
    "sanitizes HTTP %s without reflecting a private server body",
    async (status, code) => {
      vi.stubGlobal(
        "fetch",
        vi.fn().mockResolvedValue(
          new Response("SYNTHETIC_PRIVATE_SERVER_DETAIL", {
            status: status as number,
          }),
        ),
      );
      await expect(
        createStartClient(request).start(new AbortController().signal),
      ).rejects.toThrow(code as string);
    },
  );
  it("rejects wrong participant binding and duplicate wire keys", async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ ...startResponse, agentIdentity: "unbound-agent" }),
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          '{"schemaVersion":1,' + JSON.stringify(startResponse).slice(1),
        ),
      );
    vi.stubGlobal("fetch", fetch);
    for (let i = 0; i < 2; i++)
      await expect(
        createStartClient(request).start(new AbortController().signal),
      ).rejects.toThrow("start_failed");
  });
  it("does not leak network details or switch to fake responses", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new Error("SYNTHETIC_PRIVATE_NETWORK_DETAIL")),
    );
    await expect(
      createStartClient(request).start(new AbortController().signal),
    ).rejects.toThrow("start_failed");
  });
});
