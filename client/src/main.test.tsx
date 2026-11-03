import { screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

beforeEach(() => vi.resetModules());
afterEach(() => document.body.replaceChildren());

it("boots the page into the HTML root", async () => {
  document.body.innerHTML = '<div id="root"></div>';

  await import("./main");

  await waitFor(() => {
    expect(screen.getByRole("heading", { name: "Matchwise" }).textContent).toBe(
      "Matchwise",
    );
  });
});

it("fails clearly if the HTML root is missing", async () => {
  await expect(import("./main")).rejects.toThrow("Missing application root");
});
