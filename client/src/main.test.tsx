import { act, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

vi.mock("./config/client", () => ({
  createConfigClient: () => ({
    kind: "http",
    load: async () => ({
      appName: "ShortCoat",
      personaName: "Dr. Morgan",
      specialties: [],
      styles: [],
      targetMinutesOptions: [15, 30],
      features: {
        mockMode: false,
        eyeTrackingEnabled: false,
        showDomainScores: false,
        showWeightedAverage: false,
        showGlobalRating: false,
      },
    }),
  }),
}));

vi.mock("./access/api", async () => {
  const actual =
    await vi.importActual<typeof import("./access/api")>("./access/api");
  return {
    ...actual,
    createPilotClient: () => ({
      current: async () => null,
      login: async () => ({ authenticated: true, isAdmin: false }),
      logout: async () => undefined,
      allowance: async () => ({
        canStart: true,
        reason: null,
        nextFreeAt: null,
        hasGrant: false,
      }),
    }),
  };
});

beforeEach(() => {
  vi.resetModules();
  window.history.replaceState(null, "", "/");
});
afterEach(() => {
  document.body.replaceChildren();
});

it("boots the page into the HTML root", async () => {
  document.body.innerHTML = '<div id="root"></div>';

  await act(async () => {
    await import("./main");
  });

  await waitFor(() => {
    expect(document.title).toBe("Residency interview practice · ShortCoat");
    expect(
      screen.getByRole("heading", {
        name: "Find your voice before interview day.",
      }).textContent,
    ).toBe("Find your voice before interview day.");
  });
});

it("fails clearly if the HTML root is missing", async () => {
  await expect(import("./main")).rejects.toThrow("Missing application root");
});
