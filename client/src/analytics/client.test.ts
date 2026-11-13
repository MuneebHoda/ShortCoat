import { afterEach, describe, expect, it, vi } from "vitest";

import {
  clientEventTypes,
  createAnalyticsClient,
  type ClientEventType,
} from "./client";

const eventId = "12345678-1234-4234-8234-123456789abc";
const privateCanary = "SYNTHETIC_PRIVATE_CV_TRANSCRIPT_REPORT";

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("content-free public event transport", () => {
  it("sends only the declared vocabulary, fixed empty props and an opaque event ID", async () => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(new Response());
    const client = createAnalyticsClient(fetcher, () => eventId);

    expect(clientEventTypes).toEqual([
      "visit",
      "setup_started",
      "coming_soon_specialty_tapped",
      "coming_soon_viewed",
    ]);
    for (const type of clientEventTypes) await client.emit(type);

    expect(fetcher).toHaveBeenCalledTimes(clientEventTypes.length);
    for (const [index, [path, options]] of fetcher.mock.calls.entries()) {
      expect(path).toBe("/api/events");
      expect(options).toEqual({
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          schemaVersion: 1,
          eventId,
          type: clientEventTypes[index],
          props: {},
        }),
        signal: expect.any(AbortSignal),
      });
    }
  });

  it.each([
    "sign_in_success",
    "interview_counted",
    "provider_error",
    "usage",
    privateCanary,
    { type: "visit", props: { transcript: privateCanary } },
    null,
  ])(
    "rejects undeclared runtime event values before sending (%#)",
    async (value) => {
      const fetcher = vi.fn<typeof fetch>();
      const identify = vi.fn(() => eventId);
      await expect(
        createAnalyticsClient(fetcher, identify).emit(value as ClientEventType),
      ).resolves.toBeUndefined();
      expect(fetcher).not.toHaveBeenCalled();
      expect(identify).not.toHaveBeenCalled();
    },
  );

  it.each([
    "",
    privateCanary,
    "student@example.invalid",
    "12345678-1234-1234-8234-123456789abc",
    "12345678-1234-4234-7234-123456789abc",
    `${eventId}?content=${privateCanary}`,
  ])(
    "rejects invalid event identifiers without a request (%#)",
    async (value) => {
      const fetcher = vi.fn<typeof fetch>();
      await createAnalyticsClient(fetcher, () => value).emit("visit");
      expect(fetcher).not.toHaveBeenCalled();
    },
  );

  it("discards identifier failures without exposing private diagnostics", async () => {
    const fetcher = vi.fn<typeof fetch>();
    const error = vi
      .spyOn(console, "error")
      .mockImplementation(() => undefined);
    await expect(
      createAnalyticsClient(fetcher, () => {
        throw new Error(privateCanary);
      }).emit("visit"),
    ).resolves.toBeUndefined();
    expect(fetcher).not.toHaveBeenCalled();
    expect(error).not.toHaveBeenCalled();
  });

  it("uses the default same-origin fetch without inspecting response content or browser storage", async () => {
    const response = new Response(privateCanary, { status: 503 });
    const text = vi.spyOn(response, "text");
    const json = vi.spyOn(response, "json");
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    const getItem = vi.spyOn(Storage.prototype, "getItem");
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(response);
    vi.stubGlobal("fetch", fetcher);

    await createAnalyticsClient(undefined, () => eventId).emit("visit");

    expect(fetcher).toHaveBeenCalledOnce();
    expect(text).not.toHaveBeenCalled();
    expect(json).not.toHaveBeenCalled();
    expect(setItem).not.toHaveBeenCalled();
    expect(getItem).not.toHaveBeenCalled();
    expect(JSON.stringify(fetcher.mock.calls)).not.toContain(privateCanary);
  });

  it("keeps network failures silent and allows the next queued event to run", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockRejectedValueOnce(new Error(privateCanary))
      .mockResolvedValueOnce(new Response());
    const error = vi
      .spyOn(console, "error")
      .mockImplementation(() => undefined);
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const client = createAnalyticsClient(fetcher, () => eventId);

    await expect(client.emit("visit")).resolves.toBeUndefined();
    await expect(client.emit("setup_started")).resolves.toBeUndefined();

    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(error).not.toHaveBeenCalled();
    expect(warn).not.toHaveBeenCalled();
    expect(JSON.stringify(fetcher.mock.calls)).not.toContain(privateCanary);
  });
});

describe("bounded in-memory event queue", () => {
  it("waits for the first response before sending another event so cookies can be established", async () => {
    let finishFirst!: (response: Response) => void;
    const firstResponse = new Promise<Response>((resolve) => {
      finishFirst = resolve;
    });
    const fetcher = vi
      .fn<typeof fetch>()
      .mockReturnValueOnce(firstResponse)
      .mockResolvedValue(new Response());
    const client = createAnalyticsClient(fetcher, () => eventId);
    const first = client.emit("visit");
    const second = client.emit("setup_started");
    await Promise.resolve();

    expect(fetcher).toHaveBeenCalledOnce();
    finishFirst(new Response());
    await Promise.all([first, second]);
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(fetcher.mock.calls[1][1]?.body).toContain('"type":"setup_started"');
  });

  it("drops events beyond the pending bound and accepts new events once capacity returns", async () => {
    let release!: (response: Response) => void;
    const held = new Promise<Response>((resolve) => {
      release = resolve;
    });
    const fetcher = vi
      .fn<typeof fetch>()
      .mockReturnValueOnce(held)
      .mockResolvedValue(new Response());
    const identify = vi.fn(() => eventId);
    const client = createAnalyticsClient(fetcher, identify);
    const pending = Array.from({ length: 33 }, () => client.emit("visit"));
    await Promise.resolve();

    expect(fetcher).toHaveBeenCalledOnce();
    expect(identify).toHaveBeenCalledTimes(32);
    await expect(pending[32]).resolves.toBeUndefined();
    release(new Response());
    await Promise.all(pending);
    expect(fetcher).toHaveBeenCalledTimes(32);
    await client.emit("setup_started");
    expect(fetcher).toHaveBeenCalledTimes(33);
  });

  it("aborts a stalled request after three seconds and releases the queue", async () => {
    vi.useFakeTimers();
    const fetcher = vi
      .fn<typeof fetch>()
      .mockImplementationOnce(
        (_input, options) =>
          new Promise<Response>((_resolve, reject) => {
            options?.signal?.addEventListener("abort", () => {
              reject(new Error(privateCanary));
            });
          }),
      )
      .mockResolvedValue(new Response());
    const client = createAnalyticsClient(fetcher, () => eventId);
    const first = client.emit("visit");
    const second = client.emit("setup_started");
    await Promise.resolve();
    const signal = fetcher.mock.calls[0][1]?.signal;

    await vi.advanceTimersByTimeAsync(2999);
    expect(signal?.aborted).toBe(false);
    expect(fetcher).toHaveBeenCalledOnce();
    await vi.advanceTimersByTimeAsync(1);
    await Promise.all([first, second]);

    expect(signal?.aborted).toBe(true);
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(vi.getTimerCount()).toBe(0);
  });
});

describe("coming-soon specialty taps (#114)", () => {
  it("sends the fixed specialty ID and nothing else", async () => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(new Response());
    const client = createAnalyticsClient(fetcher, () => eventId);
    await client.emit("coming_soon_specialty_tapped", {
      specialty: "pediatric-neurology",
    });
    expect(JSON.parse(String(fetcher.mock.calls[0]![1]?.body))).toEqual({
      schemaVersion: 1,
      eventId,
      type: "coming_soon_specialty_tapped",
      props: { specialty: "pediatric-neurology" },
    });
  });

  it.each([
    ["coming_soon_specialty_tapped", { specialty: "Pediatrics" }],
    ["coming_soon_specialty_tapped", { specialty: privateCanary }],
    ["coming_soon_specialty_tapped", { specialty: "pmr", note: privateCanary }],
    ["coming_soon_specialty_tapped", { specialty: 3 }],
    ["visit", { specialty: "pmr" }],
    ["coming_soon_viewed", { specialty: "pmr" }],
  ])("drops any other props before sending (%s %#)", async (type, props) => {
    const fetcher = vi.fn<typeof fetch>();
    const client = createAnalyticsClient(fetcher, () => eventId);
    await client.emit(
      type as ClientEventType,
      props as unknown as { specialty: "pmr" },
    );
    expect(fetcher).not.toHaveBeenCalled();
  });
});
