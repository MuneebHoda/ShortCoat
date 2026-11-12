import { describe, expect, it, vi } from "vitest";

import {
  createPilotClient,
  PilotError,
  type Allowance,
  type PilotErrorCode,
} from "./api";

const session = { authenticated: true, isAdmin: false } as const;
const eligible: Allowance = {
  canStart: true,
  reason: null,
  nextFreeAt: null,
  hasGrant: false,
};
const deadline = "2026-12-01T12:30:00+00:00";
const privateCanary = "SYNTHETIC_PRIVATE_DETAIL_NEVER_EXPOSE";

function reply(value: unknown, status = 200): Response {
  return new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

async function safeFailure(operation: Promise<unknown>, code: PilotErrorCode) {
  const error: unknown = await operation.catch((error: unknown) => error);
  expect(error).toBeInstanceOf(PilotError);
  expect(error).toMatchObject({ code });
  expect((error as Error).cause).toBeUndefined();
  expect(String(error)).not.toContain(privateCanary);
  expect(JSON.stringify(error)).not.toContain(privateCanary);
}

describe("pilot API request policy", () => {
  it("uses only the approved same-origin routes and browser-owned cookie mechanism", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(reply(session))
      .mockResolvedValueOnce(reply({ ...session, isAdmin: true }))
      .mockResolvedValueOnce(reply(eligible))
      .mockResolvedValueOnce(reply({ authenticated: false, isAdmin: false }));
    const signal = new AbortController().signal;
    const client = createPilotClient(fetcher);
    const current = await client.current(signal);
    expect(current).toEqual(session);
    expect(Object.isFrozen(current)).toBe(true);
    expect(
      await client.login("synthetic@example.test", "ABCD-EFGH", signal),
    ).toEqual({
      ...session,
      isAdmin: true,
    });
    const allowance = await client.allowance(signal);
    expect(allowance).toEqual(eligible);
    expect(Object.isFrozen(allowance)).toBe(true);
    await expect(client.logout(signal)).resolves.toBeUndefined();
    expect(fetcher.mock.calls.map(([path]) => path)).toEqual([
      "/api/auth/me",
      "/api/auth/code",
      "/api/allowance",
      "/api/auth/logout",
    ]);
    for (const [, options] of fetcher.mock.calls) {
      expect(options).toMatchObject({
        credentials: "same-origin",
        redirect: "error",
        cache: "no-store",
        signal,
      });
      expect(options?.headers).not.toHaveProperty("Authorization");
      expect(options?.headers).not.toHaveProperty("Cookie");
      expect(options?.headers).not.toHaveProperty("Origin");
    }
    expect(fetcher.mock.calls[0][1]).toMatchObject({
      method: "GET",
      headers: { Accept: "application/json" },
    });
    expect(fetcher.mock.calls[0][1]).not.toHaveProperty("body");
    expect(fetcher.mock.calls[1][1]).toMatchObject({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        email: "synthetic@example.test",
        code: "ABCD-EFGH",
      }),
    });
    expect(fetcher.mock.calls[3][1]).toMatchObject({
      method: "POST",
      body: "{}",
    });
  });

  it.each([
    ["", "ABCD-EFGH"],
    ["synthetic@example.test", ""],
    ["e".repeat(513), "ABCD-EFGH"],
    ["synthetic@example.test", "c".repeat(17)],
    ["😀".repeat(512), "ABCD-EFGH"],
    [123, "ABCD-EFGH"],
    ["synthetic@example.test", 123],
  ])(
    "rejects transport-invalid input before making an authentication attempt (%#)",
    async (email, code) => {
      const fetcher = vi.fn<typeof fetch>();
      await safeFailure(
        createPilotClient(fetcher).login(email as string, code as string),
        "invalid_request",
      );
      expect(fetcher).not.toHaveBeenCalled();
    },
  );
});

describe("fixed HTTP outcomes", () => {
  it("treats a missing current session as signed out, never a fake user", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValue(reply({ code: "unauthorized" }, 401));
    expect(await createPilotClient(fetcher).current()).toBeNull();
  });

  it.each([
    [400, "invalid_request"],
    [401, "invalid_credentials"],
    [403, "forbidden"],
    [429, "rate_limited"],
    [500, "unavailable"],
    [503, "unavailable"],
    [404, "invalid_response"],
  ] as const)(
    "maps sign-in HTTP %s without using the response body",
    async (status, code) => {
      const cancel = vi.fn();
      const response = new Response(
        new ReadableStream({
          start(controller) {
            controller.enqueue(new TextEncoder().encode(privateCanary));
          },
          cancel,
        }),
        { status },
      );
      const text = vi.spyOn(response, "text");
      const json = vi.spyOn(response, "json");
      const fetcher = vi.fn<typeof fetch>().mockResolvedValue(response);
      await safeFailure(
        createPilotClient(fetcher).login("synthetic@example.test", "ABCD-EFGH"),
        code,
      );
      expect(text).not.toHaveBeenCalled();
      expect(json).not.toHaveBeenCalled();
      expect(cancel).toHaveBeenCalledOnce();
    },
  );

  it("maps allowance expiry to unauthorized and its invalid_message status to invalid_request", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(reply({ code: "unauthorized" }, 401))
      .mockResolvedValueOnce(reply({ code: "invalid_message" }, 400));
    const client = createPilotClient(fetcher);
    await safeFailure(client.allowance(), "unauthorized");
    await safeFailure(client.allowance(), "invalid_request");
  });

  it("does not claim successful durable logout when the server returns unavailable", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValue(reply({ code: "unavailable" }, 503));
    await safeFailure(createPilotClient(fetcher).logout(), "unavailable");
  });

  it("sanitizes transport failures without retry, credentials in diagnostics or fake fallback", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockRejectedValue(new Error(privateCanary, { cause: privateCanary }));
    const errorLog = vi.spyOn(console, "error");
    const warnLog = vi.spyOn(console, "warn");
    try {
      await safeFailure(
        createPilotClient(fetcher).login("synthetic@example.test", "ABCD-EFGH"),
        "network",
      );
      expect(fetcher).toHaveBeenCalledOnce();
      expect(errorLog).not.toHaveBeenCalled();
      expect(warnLog).not.toHaveBeenCalled();
    } finally {
      errorLog.mockRestore();
      warnLog.mockRestore();
    }
  });
});

describe("strict response contracts", () => {
  it.each([
    null,
    [],
    { authenticated: false, isAdmin: false },
    { authenticated: true, isAdmin: "true" },
    { authenticated: true },
    { ...session, email: privateCanary },
    { ...session, token: privateCanary },
  ])("rejects malformed or expanded session JSON (%#)", async (value) => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(reply(value));
    await safeFailure(createPilotClient(fetcher).current(), "invalid_response");
  });

  it.each([
    { authenticated: true, isAdmin: false },
    { authenticated: false, isAdmin: true },
    { authenticated: false, isAdmin: false, secret: privateCanary },
  ])("verifies the exact logout acknowledgement (%#)", async (value) => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(reply(value));
    await safeFailure(createPilotClient(fetcher).logout(), "invalid_response");
  });

  it.each([
    eligible,
    { ...eligible, nextFreeAt: deadline, hasGrant: true },
    { ...eligible, canStart: false, reason: "active_interview" },
    {
      ...eligible,
      canStart: false,
      reason: "active_interview",
      nextFreeAt: deadline,
      hasGrant: true,
    },
    { ...eligible, canStart: false, reason: "capacity_unavailable" },
    {
      ...eligible,
      canStart: false,
      reason: "capacity_unavailable",
      nextFreeAt: deadline,
    },
    { ...eligible, canStart: false, reason: "admission_paused" },
    {
      ...eligible,
      canStart: false,
      reason: "allowance_unavailable",
      nextFreeAt: deadline,
    },
  ])(
    "preserves authoritative eligible, busy and exhausted states (%#)",
    async (value) => {
      const fetcher = vi.fn<typeof fetch>().mockResolvedValue(reply(value));
      expect(await createPilotClient(fetcher).allowance()).toEqual(value);
    },
  );

  it.each([
    { ...eligible, reason: "admission_paused" },
    { ...eligible, reason: "capacity_unavailable" },
    { ...eligible, canStart: false },
    { ...eligible, hasGrant: "yes" },
    { ...eligible, nextFreeAt: "tomorrow" },
    { ...eligible, nextFreeAt: "2026-12-01T12:30:00" },
    { ...eligible, nextFreeAt: "2026-12-01T12:30:00+02:00" },
    { ...eligible, nextFreeAt: "2026-99-01T12:30:00Z" },
    { ...eligible, nextFreeAt: "2026-02-30T12:30:00Z" },
    { ...eligible, nextFreeAt: "2026-12-01T24:00:00Z" },
    { ...eligible, nextFreeAt: "0000-12-01T12:30:00Z" },
    { ...eligible, nextFreeAt: 123 },
    { ...eligible, reason: "used" },
    { ...eligible, canStart: false, reason: "allowance_unavailable" },
    {
      ...eligible,
      canStart: false,
      reason: "allowance_unavailable",
      nextFreeAt: deadline,
      hasGrant: true,
    },
    { ...eligible, applicantText: privateCanary },
  ])("rejects inconsistent or expanded allowance data (%#)", async (value) => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(reply(value));
    await safeFailure(
      createPilotClient(fetcher).allowance(),
      "invalid_response",
    );
  });

  it.each([
    privateCanary,
    '{"authenticated":true,"authenticated":true,"isAdmin":false}',
    '{"authenticated":true,"isAdmin":false} trailing',
    " ".repeat(4097),
    JSON.stringify({ ...session, ["a".repeat(4096)]: privateCanary }),
  ])(
    "rejects invalid, duplicate or oversized wire JSON safely (%#)",
    async (raw) => {
      const fetcher = vi
        .fn<typeof fetch>()
        .mockResolvedValue(new Response(raw));
      await safeFailure(
        createPilotClient(fetcher).current(),
        "invalid_response",
      );
    },
  );

  it("enforces the UTF-8 byte bound and rejects malformed encoding", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(new Response('"' + "😀".repeat(1024) + '"'))
      .mockResolvedValueOnce(new Response(new Uint8Array([0xff, 0xfe])));
    const client = createPilotClient(fetcher);
    await safeFailure(client.current(), "invalid_response");
    await safeFailure(client.current(), "invalid_response");
  });

  it("sanitizes body read failures and rejects absent or already-locked bodies", async () => {
    const locked = reply(session);
    const owner = locked.body!.getReader();
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        new Response(
          new ReadableStream({
            start(controller) {
              controller.error(new Error(privateCanary));
            },
          }),
        ),
      )
      .mockResolvedValueOnce(new Response(null))
      .mockResolvedValueOnce(locked);
    const client = createPilotClient(fetcher);
    try {
      for (let attempt = 0; attempt < 3; attempt++)
        await safeFailure(client.current(), "invalid_response");
    } finally {
      owner.releaseLock();
    }
  });

  it("rejects an unexpectedly redirected response without following it", async () => {
    const response = reply(session);
    Object.defineProperty(response, "redirected", { value: true });
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(response);
    await safeFailure(createPilotClient(fetcher).current(), "invalid_response");
    expect(fetcher).toHaveBeenCalledOnce();
  });

  it("accepts bounded fragmented JSON while cancelling an overflowing stream", async () => {
    const raw = new TextEncoder().encode(JSON.stringify(session));
    const cancel = vi.fn();
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        new Response(
          new ReadableStream({
            start(controller) {
              for (const byte of raw)
                controller.enqueue(new Uint8Array([byte]));
              controller.close();
            },
          }),
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          new ReadableStream({
            start(controller) {
              controller.enqueue(new Uint8Array(4096));
              controller.enqueue(new Uint8Array(1));
            },
            cancel,
          }),
        ),
      );
    const client = createPilotClient(fetcher);
    expect(await client.current()).toEqual(session);
    await safeFailure(client.current(), "invalid_response");
    expect(cancel).toHaveBeenCalledOnce();
  });
});

describe("cancellation", () => {
  it("discards a late response when a transport fails to honor cancellation", async () => {
    const abort = new AbortController();
    const cancel = vi.fn();
    let complete!: (value: Response) => void;
    const fetcher = vi.fn<typeof fetch>().mockImplementation(
      () =>
        new Promise((resolve) => {
          complete = resolve;
        }),
    );
    const pending = createPilotClient(fetcher).current(abort.signal);
    abort.abort(privateCanary);
    complete(
      new Response(
        new ReadableStream({
          start(controller) {
            controller.enqueue(
              new TextEncoder().encode(JSON.stringify(session)),
            );
          },
          cancel,
        }),
      ),
    );
    const error: unknown = await pending.catch((error: unknown) => error);
    expect(error).toMatchObject({
      name: "AbortError",
      message: "Pilot request cancelled.",
    });
    expect(String(error)).not.toContain(privateCanary);
    expect(cancel).toHaveBeenCalledOnce();
  });

  it("cancels before dispatch without preserving an applicant-bearing abort reason", async () => {
    const abort = new AbortController();
    abort.abort(new Error(privateCanary));
    const fetcher = vi.fn<typeof fetch>();
    const error = await createPilotClient(fetcher)
      .current(abort.signal)
      .catch((error: unknown) => error);
    expect(error).toBeInstanceOf(DOMException);
    expect(error).toMatchObject({
      name: "AbortError",
      message: "Pilot request cancelled.",
    });
    expect((error as Error).cause).toBeUndefined();
    expect(String(error)).not.toContain(privateCanary);
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("propagates cancellation during fetch as a fresh safe abort", async () => {
    const abort = new AbortController();
    const fetcher = vi.fn<typeof fetch>().mockImplementation(
      (_path, options) =>
        new Promise((_resolve, reject) => {
          options?.signal?.addEventListener(
            "abort",
            () => reject(new DOMException(privateCanary, "AbortError")),
            { once: true },
          );
        }),
    );
    const pending = createPilotClient(fetcher).allowance(abort.signal);
    abort.abort(privateCanary);
    const error: unknown = await pending.catch((error: unknown) => error);
    expect(error).toMatchObject({
      name: "AbortError",
      message: "Pilot request cancelled.",
    });
    expect((error as Error).cause).toBeUndefined();
    expect(String(error)).not.toContain(privateCanary);
  });

  it("cancels a stalled response body without a late result or upstream diagnostic", async () => {
    const abort = new AbortController();
    const cancel = vi.fn();
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(
        new ReadableStream({
          start(controller) {
            controller.enqueue(new TextEncoder().encode('{"authenticated":'));
          },
          cancel,
        }),
      ),
    );
    const pending = createPilotClient(fetcher).current(abort.signal);
    await vi.waitFor(() => expect(fetcher).toHaveBeenCalledOnce());
    abort.abort(privateCanary);
    const error: unknown = await pending.catch((error: unknown) => error);
    expect(error).toMatchObject({
      name: "AbortError",
      message: "Pilot request cancelled.",
    });
    expect(cancel).toHaveBeenCalledOnce();
    expect(String(error)).not.toContain(privateCanary);
  });
});
