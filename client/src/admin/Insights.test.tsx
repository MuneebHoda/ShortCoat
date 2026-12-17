import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { parseDashboard } from "./api";
import { Insights } from "./Insights";
import fixture from "./preview.json";

describe("filtered interview insights", () => {
  it("presents the supplied rate, duration and reservation mix from named columns", () => {
    const { tables } = parseDashboard(fixture);
    for (const table of tables) {
      table.columns.reverse();
      for (const row of table.rows) row.reverse();
    }
    render(<Insights tables={tables} />);
    expect(screen.getByText("66.7%")).toBeTruthy();
    expect(screen.getByText("11m 40s")).toBeTruthy();
    expect(screen.getByText("3 · 75%")).toBeTruthy();
    expect(screen.getByText("1 · 25%")).toBeTruthy();
    expect(
      screen.getByLabelText("2026-11-01, 2 started, 1 completed"),
    ).toBeTruthy();
    expect(
      screen.getByLabelText("2026-11-02, 1 started, 1 completed"),
    ).toBeTruthy();
  });

  it("clears prior charts when the new selection has missing or incomplete counts", () => {
    const { tables } = parseDashboard(fixture);
    const { rerender } = render(<Insights tables={tables} />);
    const incomplete = tables.map((table) => {
      if (table.id === "specialties")
        return { ...table, rows: table.rows.slice(0, 1) };
      if (table.id === "daily")
        return { ...table, rows: [["2026-11-01", 2, null, 0]] };
      return { ...table, columns: [] };
    });
    rerender(<Insights tables={incomplete} />);
    expect(screen.queryByText("66.7%")).toBeNull();
    expect(screen.getAllByText("Not available")).toHaveLength(4);
    expect(screen.getByText(/No specialty breakdown/)).toBeTruthy();
    expect(screen.getByText(/Daily counts unavailable/)).toBeTruthy();
    expect(screen.queryByRole("list")).toBeNull();
    rerender(<Insights tables={[]} />);
    expect(screen.queryByRole("list")).toBeNull();
  });

  it("retains real zero counts, omits undefined rates and bounds the latest observed days", () => {
    const { tables } = parseDashboard(fixture);
    for (const table of tables) {
      if (table.id === "usage") {
        table.rows = [
          ["Started", 0, 8],
          ["Completed", 0, 0],
          ["Completion rate", null, 0],
          ["Average duration seconds", null, 0],
        ];
      }
      if (table.id === "daily") {
        table.rows = Array.from({ length: 8 }, (_, i) => [
          `2026-11-0${i + 1}`,
          1,
          0,
          0,
        ]);
      }
      if (table.id === "specialties")
        table.rows = [["internal-medicine", 8, 8]];
    }
    const { container } = render(<Insights tables={tables} />);
    expect(screen.getByText("8 · 100%")).toBeTruthy();
    expect(screen.getAllByText("Not available")).toHaveLength(2);
    expect(screen.getAllByLabelText(/0 started, 0 completed/)).toHaveLength(7);
    expect(screen.queryByText("11/01")).toBeNull();
    expect(screen.getByText(/Latest 7 reservation dates/)).toBeTruthy();
    expect(container.innerHTML).not.toMatch(/NaN|Infinity/);
  });
});
