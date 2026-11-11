import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ComingSoonSurvey, PostReportSurvey } from "./SurveyForm";

const interviewId = "d909da34-7d21-4346-9bb1-27f85b0362cf";
const otherInterviewId = "6ed4e295-472c-46c9-91cd-53c4b6415ae1";
const nextEligibleAt = "2027-02-11T12:30:00Z";
const status = { schemaVersion: 1, canSubmit: true, nextEligibleAt: null };
const accepted = { schemaVersion: 1, code: "accepted", nextEligibleAt };
function response(value: unknown, code = 200) {
  return new Response(JSON.stringify(value), {
    status: code,
    headers: { "Content-Type": "application/json" },
  });
}
function mockAPI(result: unknown = accepted, code = 200) {
  const fetcher = vi
    .fn()
    .mockResolvedValueOnce(response(status))
    .mockResolvedValue(response(result, code));
  vi.stubGlobal("fetch", fetcher);
  return fetcher;
}
async function ready() {
  await screen.findByRole("button", { name: "Send feedback" });
}
// A completion fixture, not a substitute report product page or report implementation.
function SyntheticReportCompletion({ id = interviewId }: { id?: string }) {
  return (
    <div aria-label="Synthetic report-completion fixture">
      <p>Synthetic report completed.</p>
      <PostReportSurvey interviewId={id} />
    </div>
  );
}
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("optional bounded feedback", () => {
  it("rechecks report availability after delayed server delivery confirmation", async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(response({ ...status, canSubmit: false }))
      .mockResolvedValueOnce(response(status));
    vi.stubGlobal("fetch", fetcher);
    render(<PostReportSurvey interviewId={interviewId} />);
    await screen.findByText("Feedback is not available for this report.");
    expect(screen.queryByRole("radio")).toBeNull();
    fireEvent.click(
      screen.getByRole("button", { name: "Check feedback availability" }),
    );
    await ready();
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(fetcher.mock.calls.every(([, init]) => init.method === "GET")).toBe(
      true,
    );
  });
  it("clears form answers and a failed attempt when the completed report changes", async () => {
    const fetcher = mockAPI();
    fetcher
      .mockReset()
      .mockResolvedValueOnce(response(status))
      .mockRejectedValueOnce(new TypeError("synthetic"))
      .mockResolvedValueOnce(response(status))
      .mockResolvedValueOnce(response(accepted));
    const view = render(<PostReportSurvey interviewId={interviewId} />);
    await ready();
    fireEvent.click(screen.getByLabelText("Maybe"));
    fireEvent.change(screen.getByRole("combobox"), {
      target: { value: "15" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Send feedback" }));
    await screen.findByRole("button", { name: "Retry same feedback" });
    const oldBody = JSON.parse(fetcher.mock.calls[1][1].body);
    view.rerender(<PostReportSurvey interviewId={otherInterviewId} />);
    expect(
      screen.queryByRole("button", { name: "Retry same feedback" }),
    ).toBeNull();
    expect(screen.queryByRole("radio")).toBeNull();
    await ready();
    expect(screen.getByLabelText<HTMLInputElement>("Maybe").checked).toBe(
      false,
    );
    expect(screen.getByRole<HTMLSelectElement>("combobox").value).toBe("");
    fireEvent.click(
      within(
        screen.getByRole("group", {
          name: "How realistic did the interview feel?",
        }),
      ).getByLabelText("3"),
    );
    fireEvent.click(screen.getByRole("button", { name: "Send feedback" }));
    await screen.findByText("Thank you. Your feedback was received.");
    const newBody = JSON.parse(fetcher.mock.calls[3][1].body);
    expect(newBody.interviewId).toBe(otherInterviewId);
    expect(newBody.submissionId).not.toBe(oldBody.submissionId);
    expect(newBody).not.toHaveProperty("wouldPay");
    expect(newBody).not.toHaveProperty("priceBand");
  });

  it("mounts at a synthetic report completion, with native labelled groups and no text inputs", async () => {
    const fetcher = mockAPI();
    render(<SyntheticReportCompletion />);
    expect(screen.getByRole("status").textContent).toContain(
      "Checking feedback availability",
    );
    expect(screen.queryByRole("button", { name: "Send feedback" })).toBeNull();
    await ready();
    expect(fetcher.mock.calls[0][0]).toBe(
      `/api/survey?context=post_report&interviewId=${interviewId}`,
    );
    expect(
      screen.getByRole("group", { name: "How useful was the report?" }),
    ).toBeTruthy();
    expect(
      screen.getByRole("group", {
        name: "How realistic did the interview feel?",
      }),
    ).toBeTruthy();
    expect(screen.getByRole("group", { name: /How confident/ })).toBeTruthy();
    expect(screen.getByRole("combobox", { name: /What price/ })).toBeTruthy();
    expect(
      document.querySelector("textarea, input[type=text], input[type=email]"),
    ).toBeNull();
  });

  it("sends a partial report response only, without requiring the other questions", async () => {
    const fetcher = mockAPI();
    render(<SyntheticReportCompletion />);
    await ready();
    fireEvent.click(
      within(
        screen.getByRole("group", { name: "How useful was the report?" }),
      ).getByLabelText("4"),
    );
    fireEvent.click(screen.getByRole("button", { name: "Send feedback" }));
    await screen.findByText("Thank you. Your feedback was received.");
    const body = JSON.parse(fetcher.mock.calls[1][1].body);
    expect(body).toMatchObject({
      schemaVersion: 1,
      context: "post_report",
      interviewId,
      usefulness: 4,
    });
    expect(body).not.toHaveProperty("realism");
    expect(body).not.toHaveProperty("confidenceBefore");
    expect(body.submissionId).toMatch(
      /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
    );
    expect(document.activeElement).toBe(screen.getByRole("status"));
  });

  it.each(["Skip feedback", "Send feedback"])(
    "closes an empty form via %s without a POST or browser persistence",
    async (button) => {
      const storage = vi.spyOn(Storage.prototype, "setItem");
      const fetcher = mockAPI();
      render(<ComingSoonSurvey />);
      await ready();
      fireEvent.click(screen.getByRole("button", { name: button }));
      expect(screen.getByRole("status").textContent).toContain(
        "No further request",
      );
      expect(fetcher).toHaveBeenCalledTimes(1);
      expect(storage).not.toHaveBeenCalled();
    },
  );

  it("supports keyboard focus and a keyboard form-submit path using native controls", async () => {
    const fetcher = mockAPI();
    render(<ComingSoonSurvey />);
    await ready();
    const choice = screen.getByRole<HTMLInputElement>("radio", {
      name: "Maybe",
    });
    choice.focus();
    expect(document.activeElement).toBe(choice);
    // Native radios retain browser Space/arrow behavior; no custom key handler intercepts it.
    expect(fireEvent.keyDown(choice, { key: " ", code: "Space" })).toBe(true);
    fireEvent.click(choice);
    const submit = screen.getByRole("button", { name: "Send feedback" });
    submit.focus();
    expect(document.activeElement).toBe(submit);
    expect(fireEvent.keyDown(submit, { key: "Enter", code: "Enter" })).toBe(
      true,
    );
    fireEvent.submit(submit.closest("form")!);
    await screen.findByText("Thank you. Your feedback was received.");
    expect(JSON.parse(fetcher.mock.calls[1][1].body).context).toBe(
      "coming_soon",
    );
    expect(fetcher).toHaveBeenCalledTimes(2);
  });

  it("discards selected feedback on skip without a POST", async () => {
    const fetcher = mockAPI();
    render(<ComingSoonSurvey />);
    await ready();
    fireEvent.click(screen.getByLabelText("Maybe"));
    fireEvent.change(screen.getByRole("combobox"), {
      target: { value: "10" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Skip feedback" }));
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("radio")).toBeNull();
  });

  it("permits clearing a choice back to no answer without saving", async () => {
    const fetcher = mockAPI();
    render(<ComingSoonSurvey />);
    await ready();
    fireEvent.click(screen.getByLabelText("Yes"));
    fireEvent.click(screen.getByLabelText("No answer"));
    fireEvent.click(screen.getByRole("button", { name: "Send feedback" }));
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("radio")).toBeNull();
  });

  it.each([
    [401, "unauthorized"],
    [409, "conflict"],
  ] as const)(
    "handles a POST HTTP %s without opening a changed retry",
    async (httpStatus, code) => {
      mockAPI({ schemaVersion: 1, code, nextEligibleAt: null }, httpStatus);
      render(<ComingSoonSurvey />);
      await ready();
      fireEvent.click(screen.getByLabelText("Maybe"));
      fireEvent.click(screen.getByRole("button", { name: "Send feedback" }));
      await screen.findByRole("alert");
      expect(screen.getByLabelText("Yes").matches(":disabled")).toBe(true);
      expect(
        screen.queryByRole("button", { name: "Retry same feedback" }),
      ).toBeNull();
      if (httpStatus === 401)
        expect(screen.getByRole("alert").textContent).toContain(
          "session has ended",
        );
    },
  );

  it("retries identical bytes and UUID after an uncertain result, while freezing inputs", async () => {
    const fetcher = mockAPI();
    fetcher
      .mockReset()
      .mockResolvedValueOnce(response(status))
      .mockRejectedValueOnce(new TypeError("SYNTHETIC_PRIVATE_NETWORK_DETAIL"))
      .mockResolvedValue(response({ ...accepted, code: "duplicate" }));
    render(<ComingSoonSurvey />);
    await ready();
    fireEvent.click(screen.getByLabelText("Yes"));
    fireEvent.click(screen.getByRole("button", { name: "Send feedback" }));
    await screen.findByRole("button", { name: "Retry same feedback" });
    expect(screen.getByLabelText("Maybe").matches(":disabled")).toBe(true);
    expect(screen.getByRole("combobox").matches(":disabled")).toBe(true);
    expect(document.body.textContent).not.toContain("SYNTHETIC_PRIVATE");
    const firstBody = fetcher.mock.calls[1][1].body;
    fireEvent.click(
      screen.getByRole("button", { name: "Retry same feedback" }),
    );
    await screen.findByText("Your feedback was already received. Thank you.");
    expect(fetcher.mock.calls[2][1].body).toBe(firstBody);
    expect(screen.queryByRole("button", { name: "Send feedback" })).toBeNull();
  });

  it("disables repeated dispatch and skip while sending", async () => {
    let finish!: (value: Response) => void;
    const fetcher = mockAPI();
    fetcher
      .mockReset()
      .mockResolvedValueOnce(response(status))
      .mockReturnValue(
        new Promise<Response>((resolve) => {
          finish = resolve;
        }),
      );
    render(<ComingSoonSurvey />);
    await ready();
    fireEvent.click(screen.getByLabelText("No"));
    fireEvent.click(screen.getByRole("button", { name: "Send feedback" }));
    const submit = screen.getByRole<HTMLButtonElement>("button", {
      name: "Sending feedback…",
    });
    expect(submit.disabled).toBe(true);
    expect(
      screen.getByRole<HTMLButtonElement>("button", { name: "Skip feedback" })
        .disabled,
    ).toBe(true);
    fireEvent.submit(submit.closest("form")!);
    expect(fetcher).toHaveBeenCalledTimes(2);
    await act(async () => finish(response(accepted)));
  });

  it.each([
    [401, "unauthorized"],
    [403, "forbidden"],
    [404, "not_found"],
    [503, "unavailable"],
  ] as const)(
    "keeps eligibility closed on status HTTP %s",
    async (code, error) => {
      vi.stubGlobal(
        "fetch",
        vi
          .fn()
          .mockResolvedValue(
            response(
              { schemaVersion: 1, code: error, nextEligibleAt: null },
              code,
            ),
          ),
      );
      render(<ComingSoonSurvey />);
      await screen.findByRole("alert");
      expect(screen.queryByRole("radio")).toBeNull();
      expect(
        screen.queryByRole("button", { name: "Send feedback" }),
      ).toBeNull();
      if (code === 401)
        expect(screen.getByRole("alert").textContent).toContain(
          "session has ended",
        );
      expect(
        Boolean(
          screen.queryByRole("button", { name: "Try availability again" }),
        ),
      ).toBe(code === 503);
    },
  );

  it("allows status retry after an error but never enables controls before a verified response", async () => {
    const fetcher = vi
      .fn()
      .mockRejectedValueOnce(new Error("synthetic"))
      .mockResolvedValue(response(status));
    vi.stubGlobal("fetch", fetcher);
    render(<ComingSoonSurvey />);
    fireEvent.click(
      await screen.findByRole("button", { name: "Try availability again" }),
    );
    expect(screen.queryByRole("radio")).toBeNull();
    await ready();
    expect(fetcher).toHaveBeenCalledTimes(2);
  });

  it.each(["status", "post"] as const)(
    "shows server-owned next eligibility on %s rate limiting",
    async (stage) => {
      const limited = {
        schemaVersion: 1,
        code: "rate_limited",
        nextEligibleAt,
      };
      const fetcher =
        stage === "post"
          ? mockAPI(limited, 429)
          : vi.fn().mockResolvedValue(response(limited, 429));
      vi.stubGlobal("fetch", fetcher);
      render(<ComingSoonSurvey />);
      if (stage === "post") {
        await ready();
        fireEvent.click(screen.getByLabelText("Maybe"));
        fireEvent.click(screen.getByRole("button", { name: "Send feedback" }));
      }
      await screen.findByRole("alert");
      expect(document.querySelector("time")?.dateTime).toBe(nextEligibleAt);
      expect(
        screen.queryByRole("button", { name: "Send feedback" }),
      ).toBeNull();
      expect(
        screen.queryByRole("button", { name: "Retry same feedback" }),
      ).toBeNull();
    },
  );

  it("shows a server eligibility hold without a client-side 30-day calculation", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          response({ ...status, canSubmit: false, nextEligibleAt }),
        ),
    );
    render(<ComingSoonSurvey />);
    await screen.findByText("Feedback is not available again yet.");
    expect(document.querySelector("time")?.dateTime).toBe(nextEligibleAt);
    expect(screen.queryByRole("radio")).toBeNull();
  });

  it("aborts on unmount and does not render a late result", async () => {
    let finish!: (value: Response) => void;
    const fetcher = vi.fn().mockReturnValue(
      new Promise<Response>((resolve) => {
        finish = resolve;
      }),
    );
    vi.stubGlobal("fetch", fetcher);
    const view = render(<ComingSoonSurvey />);
    view.unmount();
    expect(fetcher.mock.calls[0][1].signal.aborted).toBe(true);
    await act(async () => finish(response(status)));
    await waitFor(() => expect(screen.queryByRole("radio")).toBeNull());
  });
});
