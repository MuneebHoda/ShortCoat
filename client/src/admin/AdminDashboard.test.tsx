import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AdminDashboard } from "./AdminDashboard";
import { AdminError, parseDashboard, type AdminClient } from "./api";
import fixture from "./preview.json";

function client() {
  return {
    metrics: vi
      .fn<AdminClient["metrics"]>()
      .mockImplementation(async (filters) => ({
        ...parseDashboard(fixture),
        filters,
      })),
    export: vi
      .fn<AdminClient["export"]>()
      .mockResolvedValue(new Blob(["aggregate"])),
    code: vi.fn<AdminClient["code"]>().mockResolvedValue("ABCD-EFGH"),
    grant: vi.fn<AdminClient["grant"]>().mockResolvedValue(undefined),
    admission: vi.fn<AdminClient["admission"]>().mockResolvedValue({
      paused: false,
      changedAt: "2026-11-12T10:00:00Z",
      pending: 1,
      started: 2,
      capacity: 3,
    }),
    setAdmission: vi
      .fn<AdminClient["setAdmission"]>()
      .mockImplementation(async (paused) => ({
        paused,
        changedAt: "2026-11-12T11:00:00Z",
        pending: 1,
        started: 2,
        capacity: 3,
      })),
  };
}
function mount(api: AdminClient, preview = false) {
  return render(
    <MemoryRouter>
      <AdminDashboard client={api} preview={preview} />
    </MemoryRouter>,
  );
}
function openReports() {
  fireEvent.click(screen.getByRole("button", { name: "Reports & analytics" }));
}
function openAdmission() {
  fireEvent.click(
    screen.getByRole("button", { name: "Interview availability" }),
  );
}

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
describe("pilot dashboard", () => {
  it("lets staff jump to the requested aggregate without reloading the data", async () => {
    const api = client();
    mount(api);
    openReports();
    const chooser = await screen.findByRole("combobox", {
      name: "Choose a report",
    });
    fireEvent.change(chooser, { target: { value: "daily" } });
    fireEvent.click(screen.getByRole("button", { name: "Go to table" }));
    expect(document.activeElement).toBe(
      screen.getByRole("heading", { name: "Usage over time" }),
    );
    expect(api.metrics).toHaveBeenCalledTimes(1);
    expect(api.export).not.toHaveBeenCalled();
  });
  it("renders every panel, denominators, draft warning and missing data", async () => {
    const api = client();
    mount(api);
    expect(screen.getByRole("form", { name: "Sign-in codes" })).toBeTruthy();
    expect(screen.getByRole("form", { name: "Session grants" })).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    expect(api.metrics).not.toHaveBeenCalled();
    expect(api.admission).not.toHaveBeenCalled();
    openReports();
    expect(await screen.findAllByRole("table")).toHaveLength(15);
    expect(screen.getByText("Draft content in use")).toBeTruthy();
    expect(screen.getAllByText("Not available").length).toBeGreaterThan(0);
    expect(
      screen.getByRole("heading", { name: "Paired confidence" }),
    ).toBeTruthy();
    expect(screen.getByText("Started denominator")).toBeTruthy();
  });
  it.each([401, 403])(
    "shows access failure %s without metrics or tools",
    async (status) => {
      const api = client();
      api.metrics.mockRejectedValue(new AdminError(status));
      mount(api);
      openReports();
      await screen.findByRole("alert");
      expect(screen.queryByRole("table")).toBeNull();
      expect(
        screen.queryByRole("button", { name: "Generate sign-in code" }),
      ).toBeNull();
      expect(api.code).not.toHaveBeenCalled();
    },
  );
  it("applies dates and specialty and clears stale metrics during reload", async () => {
    const api = client();
    mount(api);
    openReports();
    await screen.findAllByRole("table");
    fireEvent.change(screen.getByLabelText("From (UTC)"), {
      target: { value: "2026-11-01" },
    });
    fireEvent.change(screen.getByLabelText("Through (UTC)"), {
      target: { value: "2026-11-02" },
    });
    fireEvent.change(screen.getByLabelText("Specialty"), {
      target: { value: "general-surgery" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
    await waitFor(() =>
      expect(api.metrics).toHaveBeenLastCalledWith(
        {
          start: "2026-11-01",
          end: "2026-11-02",
          specialty: "general-surgery",
        },
        expect.any(AbortSignal),
      ),
    );
  });
  it("retains one grant key and recipient through pending clicks and ambiguous retries", async () => {
    const api = client();
    let fail!: (reason: unknown) => void;
    api.grant.mockImplementationOnce(
      () =>
        new Promise((_, reject) => {
          fail = reject;
        }),
    );
    mount(api);
    fireEvent.change(screen.getByLabelText("Email for extra interview"), {
      target: { value: "student@example.invalid" },
    });
    const form = screen
      .getByRole("button", { name: "Grant one more interview" })
      .closest("form")!;
    fireEvent.submit(form);
    fireEvent.submit(form);
    expect(api.grant).toHaveBeenCalledTimes(1);
    await act(async () => fail(new AdminError(503)));
    const retry = await screen.findByRole("button", {
      name: "Retry the same grant",
    });
    expect(
      screen
        .getByRole("button", { name: "Reports & analytics" })
        .hasAttribute("disabled"),
    ).toBe(true);
    expect(screen.queryByRole("button", { name: "Reload metrics" })).toBeNull();
    fireEvent.click(retry);
    await screen.findByText("One extra interview granted.");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(api.grant.mock.calls[0]).toEqual(api.grant.mock.calls[1]);
    fireEvent.submit(form);
    expect(api.grant).toHaveBeenCalledTimes(2);
    fireEvent.click(
      screen.getByRole("button", { name: "Prepare another grant" }),
    );
    fireEvent.change(screen.getByLabelText("Email for extra interview"), {
      target: { value: "student@example.invalid" },
    });
    fireEvent.submit(form);
    await waitFor(() => expect(api.grant).toHaveBeenCalledTimes(3));
    expect(api.grant.mock.calls[2][1]).not.toBe(api.grant.mock.calls[1][1]);
  });
  it("allows correcting a definitively rejected recipient without replaying an ambiguous action", async () => {
    const api = client();
    api.grant.mockRejectedValueOnce(new AdminError(400));
    mount(api);
    fireEvent.change(screen.getByLabelText("Email for extra interview"), {
      target: { value: "other@example.invalid" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Grant one more interview" }),
    );
    await screen.findByRole("alert");
    expect(
      screen
        .getByLabelText("Email for extra interview")
        .hasAttribute("disabled"),
    ).toBe(false);
  });
  it("clears a displayed code on recipient change and all data on authorization loss", async () => {
    const api = client();
    mount(api);
    fireEvent.change(screen.getByLabelText("Email for sign-in code"), {
      target: { value: "student@example.invalid" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Generate sign-in code" }),
    );
    await screen.findByText("ABCD-EFGH");
    fireEvent.change(screen.getByLabelText("Email for sign-in code"), {
      target: { value: "owner@example.invalid" },
    });
    expect(screen.queryByText("ABCD-EFGH")).toBeNull();
    api.code.mockRejectedValueOnce(new AdminError(403));
    fireEvent.click(
      screen.getByRole("button", { name: "Generate sign-in code" }),
    );
    await screen.findByRole("alert");
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByLabelText("Email for sign-in code")).toBeNull();
  });
  it("discards an in-flight or displayed code on section switch and page departure", async () => {
    const api = client();
    let release!: (value: string) => void;
    api.code.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          release = resolve;
        }),
    );
    mount(api);
    function generate() {
      fireEvent.change(screen.getByLabelText("Email for sign-in code"), {
        target: { value: "student@example.invalid" },
      });
      fireEvent.click(
        screen.getByRole("button", { name: "Generate sign-in code" }),
      );
    }
    generate();
    openReports();
    await act(async () => release("ABCD-EFGH"));
    fireEvent.click(screen.getByRole("button", { name: "Access & grants" }));
    expect(screen.queryByText("ABCD-EFGH")).toBeNull();
    generate();
    await screen.findByText("ABCD-EFGH");
    openReports();
    fireEvent.click(screen.getByRole("button", { name: "Access & grants" }));
    expect(screen.queryByText("ABCD-EFGH")).toBeNull();
    generate();
    await screen.findByText("ABCD-EFGH");
    act(() => window.dispatchEvent(new Event("pagehide")));
    expect(screen.queryByText("ABCD-EFGH")).toBeNull();
    expect(
      (screen.getByLabelText("Email for sign-in code") as HTMLInputElement)
        .value,
    ).toBe("");
  });
  it("loads the offline development seed without real API calls or tools", async () => {
    const api = client();
    mount(api, true);
    expect(await screen.findAllByRole("table")).toHaveLength(15);
    expect(
      (screen.getByLabelText("From (UTC)") as HTMLInputElement).value,
    ).toBe(fixture.filters.start);
    expect(
      (screen.getByLabelText("Through (UTC)") as HTMLInputElement).value,
    ).toBe(fixture.filters.end);
    expect(api.metrics).not.toHaveBeenCalled();
    expect(screen.queryByRole("heading", { name: "Sign-in codes" })).toBeNull();
  });
  it("keeps the download anchor and object URL alive before deferred cleanup", async () => {
    const api = client();
    mount(api);
    openReports();
    await screen.findAllByRole("table");
    const create = vi.fn(() => "blob:synthetic-aggregate");
    const revoke = vi.fn();
    const NativeURL = URL;
    vi.stubGlobal(
      "URL",
      class extends NativeURL {
        static createObjectURL = create;
        static revokeObjectURL = revoke;
      },
    );
    let connectedAtClick = false;
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      connectedAtClick = this.isConnected;
    });
    vi.useFakeTimers();
    await act(async () => {
      fireEvent.click(
        screen.getByRole("button", { name: "Export aggregate CSV" }),
      );
    });
    const anchor = document.querySelector<HTMLAnchorElement>(
      'a[download="shortcoat-aggregates.csv"]',
    );
    expect(connectedAtClick).toBe(true);
    expect(anchor?.isConnected).toBe(true);
    expect(revoke).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(999));
    expect(anchor?.isConnected).toBe(true);
    act(() => vi.advanceTimersByTime(1));
    expect(anchor?.isConnected).toBe(false);
    expect(revoke).toHaveBeenCalledExactlyOnceWith("blob:synthetic-aggregate");
  });

  it("shows the release pause and counts and requires confirmation to change it", async () => {
    const api = client();
    mount(api);
    openAdmission();
    expect(
      await screen.findByText(/1 preparing, 2 started \(capacity 3\)/),
    ).toBeTruthy();
    expect(screen.getByText("open")).toBeTruthy();
    fireEvent.click(
      screen.getByRole("button", { name: "Pause new interviews" }),
    );
    expect(api.setAdmission).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(api.setAdmission).not.toHaveBeenCalled();
    fireEvent.click(
      screen.getByRole("button", { name: "Pause new interviews" }),
    );
    await act(async () => {
      fireEvent.click(
        screen.getByRole("button", { name: "Confirm: pause new interviews" }),
      );
    });
    expect(api.setAdmission).toHaveBeenCalledExactlyOnceWith(true);
    expect(await screen.findByText("paused")).toBeTruthy();
    expect(
      screen.getByRole("button", { name: "Reopen new interviews" }),
    ).toBeTruthy();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Refresh counts" }));
    });
    expect(api.admission).toHaveBeenCalledTimes(2);
  });

  it("reports an admission failure through the fixed admin error", async () => {
    const api = client();
    api.setAdmission.mockRejectedValue(new AdminError(403));
    mount(api);
    openAdmission();
    fireEvent.click(
      await screen.findByRole("button", { name: "Pause new interviews" }),
    );
    await act(async () => {
      fireEvent.click(
        screen.getByRole("button", { name: "Confirm: pause new interviews" }),
      );
    });
    expect(
      await screen.findByText("Administrator access is required."),
    ).toBeTruthy();
  });

  it("never shows admission controls on the synthetic preview", async () => {
    const api = client();
    mount(api, true);
    await screen.findByText(/Synthetic development data/);
    expect(api.admission).not.toHaveBeenCalled();
    expect(
      screen.queryByRole("button", { name: "Pause new interviews" }),
    ).toBeNull();
  });
});
