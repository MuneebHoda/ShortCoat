import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createConfigClient } from "./client";
import { mockConfig } from "./mock";

const safeError = "Application configuration is unavailable.";
const confidentialCanary = "synthetic-confidential-content-never-return";

function respond(value: unknown = mockConfig, headers = new Headers()) {
  const fetch = vi.fn().mockResolvedValue({
    ok: true,
    headers,
    json: async () => value,
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  vi.stubEnv("DEV", true);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  window.history.replaceState(null, "", "/");
});

describe("public configuration client", () => {
  it("loads only the approved same-origin public contract", async () => {
    const fetch = respond();
    const controller = new AbortController();
    const client = createConfigClient();
    expect(client.kind).toBe("http");
    expect(await client.load(controller.signal)).toEqual(mockConfig);
    expect(fetch).toHaveBeenCalledExactlyOnceWith("/api/config", {
      signal: controller.signal,
      credentials: "same-origin",
      redirect: "error",
      headers: { Accept: "application/json" },
    });
  });

  it("enables synthetic fixtures only with the explicit development query", async () => {
    const fetch = respond();
    window.history.replaceState(null, "", "/setup?mock=1");
    const client = createConfigClient();
    expect(client.kind).toBe("development-mock");
    const config = await client.load();
    expect(config.appName).toBe("ShortCoat");
    expect(config.features.mockMode).toBe(true);
    expect(
      config.specialties.filter((item) => item.status === "active"),
    ).toEqual([
      { id: "internal-medicine", name: "Internal Medicine", status: "active" },
    ]);
    expect(
      config.specialties.find((item) => item.id === "general-surgery")?.status,
    ).toBe("coming_soon");
    expect(fetch).not.toHaveBeenCalled();
  });

  it.each(["?mock=0", "?mock=true", "?preview=1", ""])(
    "does not select fixtures for %s",
    async (query) => {
      const fetch = respond();
      window.history.replaceState(null, "", `/${query}`);
      const client = createConfigClient();
      expect(client.kind).toBe("http");
      await client.load();
      expect(fetch).toHaveBeenCalledOnce();
    },
  );

  it("ignores the mock query in production", async () => {
    vi.stubEnv("DEV", false);
    window.history.replaceState(null, "", "/setup?mock=1");
    const fetch = respond({
      ...mockConfig,
      appName: "Production API metadata",
    });
    const client = createConfigClient();
    expect(client.kind).toBe("http");
    expect((await client.load()).appName).toBe("Production API metadata");
    expect(fetch).toHaveBeenCalledOnce();
  });

  it("rejects direct configuration-fixture imports outside development", async () => {
    vi.resetModules();
    vi.stubEnv("DEV", false);
    try {
      await expect(import("./mock")).rejects.toThrow(
        "SHORTCOAT_CONFIGURATION_PREVIEW_FIXTURE",
      );
    } finally {
      vi.resetModules();
    }
  });

  it("never falls back to fixtures after an HTTP failure", async () => {
    const fetch = vi.fn().mockResolvedValue({ ok: false, status: 503 });
    vi.stubGlobal("fetch", fetch);
    await expect(createConfigClient().load()).rejects.toThrow(safeError);
    expect(fetch).toHaveBeenCalledOnce();
  });

  it("does not reveal network errors or retain their causes", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new Error(confidentialCanary)),
    );
    const error: unknown = await createConfigClient()
      .load()
      .catch((error: unknown) => error);
    expect(error).toBeInstanceOf(Error);
    expect(error).toMatchObject({ message: safeError });
    expect((error as Error).cause).toBeUndefined();
    expect(String(error)).not.toContain(confidentialCanary);
  });

  it("does not reveal malformed JSON response content", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => {
          throw new SyntaxError(confidentialCanary);
        },
      }),
    );
    await expect(createConfigClient().load()).rejects.toThrow(safeError);
  });

  it("reads the interview pause only from the response header", async () => {
    respond(mockConfig, new Headers({ "X-ShortCoat-Interviews": "paused" }));
    expect(await createConfigClient().load()).toEqual({
      ...mockConfig,
      interviewsPaused: true,
    });
    respond(
      mockConfig,
      new Headers({ "X-ShortCoat-Interviews": "paused, open" }),
    );
    await expect(createConfigClient().load()).rejects.toThrow(safeError);
  });

  it.each([
    null,
    [],
    { ...mockConfig, interviewsPaused: true },
    { ...mockConfig, appName: " " },
    { ...mockConfig, personaName: 1 },
    { ...mockConfig, privatePrompt: confidentialCanary },
    { ...mockConfig, specialties: [] },
    {
      ...mockConfig,
      specialties: [{ id: "IM", name: "Internal Medicine", status: "active" }],
    },
    {
      ...mockConfig,
      specialties: [
        { id: "im", name: "Internal Medicine", status: "available" },
      ],
    },
    { ...mockConfig, specialties: [{ id: "im", name: "", status: "active" }] },
    {
      ...mockConfig,
      specialties: [mockConfig.specialties[0], mockConfig.specialties[0]],
    },
    {
      ...mockConfig,
      specialties: [
        { ...mockConfig.specialties[0], rubric: confidentialCanary },
      ],
    },
    { ...mockConfig, styles: [] },
    {
      ...mockConfig,
      styles: [
        ...mockConfig.styles.slice(0, 2),
        { id: "other", name: "Other" },
      ],
    },
    {
      ...mockConfig,
      styles: [
        mockConfig.styles[0],
        mockConfig.styles[0],
        mockConfig.styles[0],
      ],
    },
    { ...mockConfig, targetMinutesOptions: ["15", 30] },
    { ...mockConfig, targetMinutesOptions: [20] },
    { ...mockConfig, targetMinutesOptions: [] },
    { ...mockConfig, targetMinutesOptions: [15, 15] },
    { ...mockConfig, features: { ...mockConfig.features, mockMode: "true" } },
    {
      ...mockConfig,
      features: { ...mockConfig.features, secret: confidentialCanary },
    },
  ])("rejects malformed or expanded public data safely (%#)", async (value) => {
    respond(value);
    const error: unknown = await createConfigClient()
      .load()
      .catch((error: unknown) => error);
    expect(error).toMatchObject({ message: safeError });
    expect(String(error)).not.toContain(confidentialCanary);
  });

  it.each([false, true])(
    "honors cancellation without exposing the abort reason (mock=%s)",
    async (mock) => {
      const fetch = respond();
      if (mock) window.history.replaceState(null, "", "/?mock=1");
      const controller = new AbortController();
      controller.abort(confidentialCanary);
      const error: unknown = await createConfigClient()
        .load(controller.signal)
        .catch((error: unknown) => error);
      expect(error).toMatchObject({
        name: "AbortError",
        message: "Configuration request cancelled.",
      });
      expect(String(error)).not.toContain(confidentialCanary);
      expect(fetch).not.toHaveBeenCalled();
    },
  );

  it("honors cancellation while the HTTP response is pending", async () => {
    const controller = new AbortController();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async () => {
        controller.abort(confidentialCanary);
        throw new Error(confidentialCanary);
      }),
    );
    await expect(
      createConfigClient().load(controller.signal),
    ).rejects.toMatchObject({
      name: "AbortError",
      message: "Configuration request cancelled.",
    });
  });
});
