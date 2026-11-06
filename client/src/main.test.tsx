import { screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

vi.mock("./config/client", () => ({
  createConfigClient: () => ({
    kind: "http",
    load: async () => ({
      appName: "Matchwise",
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

  await import("./main");

  await waitFor(() => {
    expect(
      screen.getByRole("heading", {
        name: "Practice your next residency interview.",
      }).textContent,
    ).toBe("Practice your next residency interview.");
  });
});

it("fails clearly if the HTML root is missing", async () => {
  await expect(import("./main")).rejects.toThrow("Missing application root");
});
