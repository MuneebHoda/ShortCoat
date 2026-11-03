import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import App from "./App";

describe("application scaffold", () => {
  it("renders an accessible page without claiming interviews are available", () => {
    render(<App />);

    const main = screen.getByRole("main");
    const heading = screen.getByRole("heading", {
      level: 1,
      name: "Matchwise",
    });
    expect(main.contains(heading)).toBe(true);
    expect(main.textContent).toContain("Interview practice is coming soon.");
  });
});
