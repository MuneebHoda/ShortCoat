import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { MemoryRouter, useNavigate, type NavigateFunction } from "react-router";
import { describe, expect, it, vi } from "vitest";

import { mockConfig } from "../config/mock";
import { createInterviewController } from "../interview/controller";
import type { StartResponse } from "../interview/protocol";
import {
  FakeInterviewTransport,
  startResponse,
} from "../../tests/fixtures/interview";
import { setupId, syntheticReview } from "../../tests/fixtures/setup";
import { createSetupClient, parseReviewResponse } from "./api";
import { SetupJourney } from "./SetupJourney";

function reply(value: unknown, status = 200) {
  return new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function mount(
  options: {
    response?: ReturnType<typeof syntheticReview>;
    parse?: (init: RequestInit) => Promise<Response>;
    remove?: (init: RequestInit) => Promise<Response>;
    start?: (signal: AbortSignal) => Promise<StartResponse>;
    sampleStatement?: string;
    onComingSoon?: (specialty: string) => void;
  } = {},
) {
  const removed: string[] = [];
  const fetcher = vi.fn<typeof fetch>(async (path, init = {}) => {
    if (path === "/api/cv/discard") return new Response(null, { status: 204 });
    if (path === "/api/cv/remove") {
      const body = JSON.parse(String(init.body)) as { factIds: string[] };
      removed.push(...body.factIds);
      if (options.remove) return options.remove(init);
      return reply(syntheticReview(removed));
    }
    if (path === "/api/cv/review") return reply(syntheticReview(removed));
    if (path !== "/api/cv/parse") throw new Error("Unexpected synthetic path");
    if (options.parse) return options.parse(init);
    const hasDocuments =
      init.body instanceof FormData ||
      Object.hasOwn(JSON.parse(String(init.body)), "personalStatementText");
    return reply(options.response ?? syntheticReview([], hasDocuments));
  });
  const onUnauthorized = vi.fn();
  const transport = new FakeInterviewTransport();
  const factory = vi.fn(() =>
    createInterviewController({
      startClient: { start: options.start ?? (async () => startResponse) },
      transportFactory: () => transport,
    }),
  );
  let navigate!: NavigateFunction;
  function Navigation() {
    navigate = useNavigate();
    return null;
  }
  const view = render(
    <MemoryRouter initialEntries={["/setup"]}>
      <Navigation />
      <SetupJourney
        config={mockConfig}
        client={createSetupClient(fetcher)}
        interviewFactory={factory}
        onUnauthorized={onUnauthorized}
        sampleStatement={options.sampleStatement}
        onComingSoon={options.onComingSoon}
      />
    </MemoryRouter>,
  );
  return {
    ...view,
    fetcher,
    factory,
    transport,
    onUnauthorized,
    history: (delta: number) => navigate(delta),
  };
}

function format() {
  const next = screen.queryByRole("button", { name: "Continue to format" });
  if (next) fireEvent.click(next);
}
function personalise() {
  format();
  const next = screen.queryByRole("button", {
    name: "Add optional details",
  });
  if (next) fireEvent.click(next);
}
async function documents() {
  personalise();
  fireEvent.click(
    screen.getByRole("button", { name: "Continue to documents" }),
  );
  await screen.findByRole("heading", { name: "Add your experience" });
}
async function submitDocuments() {
  fireEvent.click(screen.getByRole("button", { name: "Review my profile" }));
  await screen.findByRole("heading", { name: "Review your profile" });
}
function cv(
  file = new File(["synthetic PDF"], "synthetic.pdf", {
    type: "application/pdf",
  }),
) {
  fireEvent.change(screen.getByLabelText(/^CV \(/), {
    target: { files: [file] },
  });
}
function statement(file = new File(["synthetic DOCX"], "synthetic.docx")) {
  fireEvent.change(screen.getByLabelText(/^Personal statement \(/), {
    target: { files: [file] },
  });
}
function parseCall(fetcher: ReturnType<typeof mount>["fetcher"]) {
  return fetcher.mock.calls.find(([path]) => path === "/api/cv/parse")?.[1];
}

describe("integrated setup journey", () => {
  it("prepares the standard setup once, without documents or starting a room", async () => {
    const start = vi.fn(async () => startResponse);
    const { fetcher, factory } = mount({ start });
    format();
    const next = screen.getByRole("button", {
      name: "Continue to device check",
    });
    fireEvent.click(next);
    fireEvent.click(next);
    await screen.findByRole("heading", { name: "Check your audio." });
    expect(
      fetcher.mock.calls.filter(([path]) => path === "/api/cv/parse"),
    ).toHaveLength(1);
    expect(Object.keys(JSON.parse(String(parseCall(fetcher)?.body)))).toEqual([
      "configuration",
    ]);
    expect(factory).toHaveBeenCalledTimes(1);
    expect(start).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Back to setup" }));
    await screen.findByRole("heading", { name: "Set up your interview" });
  });

  it("keeps the format editable after a failed standard setup and accepts a retry", async () => {
    const parse = vi
      .fn()
      .mockResolvedValueOnce(reply({}, 503))
      .mockResolvedValueOnce(reply(syntheticReview([], false)));
    const { factory } = mount({ parse });
    format();
    const next = () =>
      screen.getByRole("button", { name: "Continue to device check" });
    fireEvent.click(next());
    expect((await screen.findByRole("alert")).textContent).toMatch(
      /unavailable/i,
    );
    expect(factory).not.toHaveBeenCalled();
    fireEvent.click(next());
    await screen.findByRole("heading", { name: "Check your audio." });
  });

  it("routes unexpected reviewable facts to review, and cancels an abandoned standard setup", async () => {
    const first = mount({ response: syntheticReview() });
    format();
    fireEvent.click(
      screen.getByRole("button", { name: "Continue to device check" }),
    );
    await screen.findByRole("heading", { name: "Review your profile" });
    expect(first.factory).not.toHaveBeenCalled();
    first.unmount();
    let finish!: (value: Response) => void;
    const second = mount({
      parse: () =>
        new Promise<Response>((resolve) => {
          finish = resolve;
        }),
    });
    format();
    fireEvent.click(
      screen.getByRole("button", { name: "Continue to device check" }),
    );
    await waitFor(() => expect(parseCall(second.fetcher)).toBeDefined());
    const signal = parseCall(second.fetcher)?.signal;
    second.unmount();
    expect(signal?.aborted).toBe(true);
    await act(async () => finish(reply(syntheticReview([], false))));
    expect(second.factory).not.toHaveBeenCalled();
  });

  it("guides preferences with retained choices, a live summary and focus on the next panel", () => {
    const { fetcher } = mount();
    expect(screen.queryByRole("checkbox", { name: "Traditional" })).toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: "IMG" }));
    format();
    expect(document.activeElement).toBe(
      screen.getByRole("heading", { name: "Choose your practice mix" }),
    );
    const mix = screen.getByRole("form", { name: "Choose your practice mix" });
    expect(within(mix).getByText("3 selected").getAttribute("aria-live")).toBe(
      "polite",
    );
    expect(
      within(mix).getByRole("checkbox", {
        name: "Behavioral",
        description: "Experiences and how you respond",
      }),
    ).toBeTruthy();
    fireEvent.click(screen.getByRole("radio", { name: "30 minutes" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Behavioral" }));
    expect(within(mix).getByText("2 selected")).toBeTruthy();
    const summary = screen.getByRole("complementary", {
      name: "Your session summary",
    });
    expect(summary.textContent).toContain("30");
    expect(summary.textContent).not.toContain("Behavioral");
    personalise();
    expect(
      screen.getByRole("heading", { name: "Add optional context" }),
    ).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Interview confidence (optional)"), {
      target: { value: "4" },
    });
    expect(summary.textContent).toContain("4 of 5");
    fireEvent.click(screen.getByRole("button", { name: "Edit background" }));
    expect(document.activeElement).toBe(
      screen.getByRole("heading", { name: "Choose your interview context" }),
    );
    const applicants = within(
      screen.getByRole("group", { name: "Applicant type" }),
    );
    expect(
      applicants
        .getAllByRole<HTMLInputElement>("radio")
        .filter((item) => item.checked),
    ).toEqual([applicants.getByRole("radio", { name: "IMG" })]);
    expect(screen.queryByRole("button", { name: "Edit format" })).toBeNull();
    format();
    expect(
      screen.getByRole<HTMLInputElement>("radio", { name: "30 minutes" })
        .checked,
    ).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Back to background" }));
    expect(
      screen.getByRole<HTMLInputElement>("radio", { name: "IMG" }).checked,
    ).toBe(true);
    personalise();
    expect(
      (
        screen.getByLabelText(
          "Interview confidence (optional)",
        ) as HTMLSelectElement
      ).value,
    ).toBe("4");
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("accepts one dropped document, rejects multiple drops and supports removal without a request", async () => {
    const { fetcher } = mount();
    await documents();
    const card = screen
      .getByRole("heading", { name: "Your CV" })
      .closest(".document-card")!;
    const file = new File(["fictional PDF"], "dropped.pdf");
    fireEvent.drop(card, { dataTransfer: { files: [file, file] } });
    expect(screen.getByRole("alert").textContent).toContain(
      "Choose one document",
    );
    expect(fetcher).not.toHaveBeenCalled();
    fireEvent.drop(card, { dataTransfer: { files: [file] } });
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByText("Selected CV: dropped.pdf")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Remove CV file" }));
    expect(screen.queryByText("Selected CV: dropped.pdf")).toBeNull();
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("groups only reviewed public facts without changing the removal contract", async () => {
    mount();
    await documents();
    cv();
    await submitDocuments();
    const education = screen.getByRole("region", { name: "Education" });
    expect(
      within(education).getByText("Medical degree · Example College"),
    ).toBeTruthy();
    const talkingPoints = screen.getByRole("region", {
      name: "Talking points",
    });
    expect(
      within(talkingPoints).getAllByRole("button", { name: /^Remove/ }),
    ).toHaveLength(3);
    expect(screen.queryByRole("button", { name: /Undo/ })).toBeNull();
  });

  it("keeps demo drops disabled and uses only the supplied fictional statement", async () => {
    const { fetcher } = mount({ sampleStatement: "Fixed fictional statement" });
    await documents();
    const card = screen
      .getByRole("heading", { name: "Your CV" })
      .closest(".document-card")!;
    fireEvent.drop(card, {
      dataTransfer: { files: [new File(["fictional"], "blocked.pdf")] },
    });
    expect(screen.queryByText(/Selected CV:/)).toBeNull();
    expect((screen.getByLabelText(/^CV \(/) as HTMLInputElement).disabled).toBe(
      true,
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Use sample statement" }),
    );
    await submitDocuments();
    expect(JSON.parse(String(parseCall(fetcher)?.body))).toHaveProperty(
      "personalStatementText",
      "Fixed fictional statement",
    );
  });

  it("shows pending removal until the server confirms the filtered projection", async () => {
    let finish!: (response: Response) => void;
    const pending = new Promise<Response>((resolve) => {
      finish = resolve;
    });
    mount({ remove: () => pending });
    await documents();
    cv();
    await submitDocuments();
    const remove = screen.getByRole<HTMLButtonElement>("button", {
      name: /Remove Student clinic volunteer/,
    });
    fireEvent.click(remove);
    expect(remove.disabled).toBe(true);
    expect(remove.textContent).toBe("Removing…");
    expect(
      screen.getByText(/Applying your removal and dependent updates/),
    ).toBeTruthy();
    expect(
      screen.getByText(/Student clinic volunteer · Example Clinic/),
    ).toBeTruthy();
    await act(async () => {
      finish(reply(syntheticReview(["exp_clinic"])));
      await Promise.resolve();
    });
    await waitFor(() =>
      expect(screen.queryByText(/Applying your removal/)).toBeNull(),
    );
    expect(
      await screen.findByText(/Your removals have been applied/),
    ).toBeTruthy();
    expect(
      screen.queryByText(/Student clinic volunteer · Example Clinic/),
    ).toBeNull();
  });

  it("uses approved preferences and only enables Internal Medicine", async () => {
    const onComingSoon = vi.fn();
    const { fetcher, factory } = mount({ onComingSoon });
    const specialty = screen.getByLabelText<HTMLSelectElement>("Specialty");
    expect(
      Array.from(specialty.options).map((option) => option.textContent),
    ).toEqual(["Internal Medicine"]);
    const soon = within(
      screen.getByRole("group", { name: "Coming soon" }),
    ).getAllByRole("button");
    expect(soon.map((button) => button.textContent)).toEqual([
      "General Surgery",
      "Family Medicine",
      "Pediatrics",
      "Pediatric Neurology (Child Neurology)",
      "Psychiatry",
      "PM&R",
    ]);
    for (const button of soon)
      expect(button.getAttribute("aria-disabled")).toBe("true");
    // A tap is counted by its fixed ID only and never changes the choice.
    fireEvent.click(soon[2]!);
    fireEvent.click(soon[5]!);
    expect(onComingSoon.mock.calls).toEqual([["pediatrics"], ["pmr"]]);
    expect(
      screen.getByText(
        "PM&R is coming soon. Internal Medicine is available now.",
      ),
    ).toBeTruthy();
    expect(specialty.value).toBe("internal-medicine");
    fireEvent.click(screen.getByRole("radio", { name: "IMG" }));
    fireEvent.change(screen.getByLabelText("Program type"), {
      target: { value: "community" },
    });
    format();
    fireEvent.click(screen.getByRole("checkbox", { name: "Behavioral" }));
    fireEvent.click(screen.getByRole("radio", { name: "30 minutes" }));
    await documents();
    fireEvent.click(
      screen.getByRole("button", { name: "Continue without documents" }),
    );
    await screen.findByRole("heading", { name: "Review your profile" });
    expect(screen.getByText(/No documents added/)).toBeTruthy();
    expect(JSON.parse(String(parseCall(fetcher)?.body))).toEqual({
      configuration: {
        specialty: "internal-medicine",
        applicantType: "img",
        programType: "community",
        styles: ["traditional", "situational_ethics"],
        targetMinutes: 30,
      },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Continue to device check" }),
    );
    await screen.findByRole("heading", { name: "Check your audio." });
    expect(factory).toHaveBeenCalledWith({
      schemaVersion: 1,
      setupId,
      specialty: "internal-medicine",
      applicantType: "img",
      programType: "community",
      styles: ["traditional", "situational_ethics"],
      targetMinutes: 30,
    });
  });

  it("requires a style and strips program fields when tailoring is turned off", async () => {
    const { fetcher } = mount();
    format();
    for (const name of ["Traditional", "Behavioral", "Situational/Ethics"])
      fireEvent.click(screen.getByRole("checkbox", { name }));
    fireEvent.click(
      screen.getByRole("button", { name: "Add optional details" }),
    );
    expect(screen.getByRole("alert").textContent).toContain(
      "Choose at least one",
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Continue to device check" }),
    );
    expect(screen.getByRole("alert").textContent).toContain(
      "Choose at least one",
    );
    expect(fetcher).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("checkbox", { name: "Traditional" }));
    personalise();
    fireEvent.click(
      screen.getByRole("checkbox", { name: "Tailor to a specific program" }),
    );
    fireEvent.change(screen.getByLabelText("Program name"), {
      target: { value: "Fictional Program" },
    });
    fireEvent.change(screen.getByLabelText("Program notes (optional)"), {
      target: { value: "Fictional supplied notes" },
    });
    fireEvent.click(
      screen.getByRole("checkbox", { name: "Tailor to a specific program" }),
    );
    expect(screen.queryByLabelText("Program name")).toBeNull();
    await documents();
    fireEvent.click(
      screen.getByRole("button", { name: "Continue without documents" }),
    );
    await screen.findByRole("heading", { name: "Review your profile" });
    const body = JSON.parse(String(parseCall(fetcher)?.body)) as {
      configuration: Record<string, unknown>;
    };
    expect(body.configuration).not.toHaveProperty("programName");
    expect(body.configuration).not.toHaveProperty("programNotes");
  });

  it.each(["cv", "statement", "paste", "both"] as const)(
    "submits %s documents through the real API adapter",
    async (kind) => {
      const { fetcher } = mount();
      await documents();
      if (kind === "cv" || kind === "both") cv();
      if (kind === "statement" || kind === "both") statement();
      if (kind === "paste")
        fireEvent.change(
          screen.getByLabelText("Or paste your personal statement"),
          { target: { value: "Fictional statement for testing" } },
        );
      await submitDocuments();
      expect(screen.getByText("Medical degree · Example College")).toBeTruthy();
      const body = parseCall(fetcher)?.body;
      if (kind === "paste")
        expect(JSON.parse(String(body))).toHaveProperty(
          "personalStatementText",
          "Fictional statement for testing",
        );
      else {
        expect(body).toBeInstanceOf(FormData);
        const form = body as FormData;
        expect(form.has("cv")).toBe(kind === "cv" || kind === "both");
        expect(form.has("personalStatement")).toBe(
          kind === "statement" || kind === "both",
        );
        expect(form.has("personalStatementText")).toBe(false);
      }
    },
  );

  it("shows the selected CV and can remove it before skipping documents", async () => {
    const { fetcher } = mount();
    await documents();
    cv(new File(["synthetic PDF"], "selected-synthetic.pdf"));
    expect(
      screen.getByText(/Selected CV: selected-synthetic.pdf/),
    ).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Remove CV file" }));
    expect(screen.queryByText(/Selected CV:/)).toBeNull();
    fireEvent.click(
      screen.getByRole("button", { name: "Continue without documents" }),
    );
    await screen.findByRole("heading", { name: "Review your profile" });
    expect(parseCall(fetcher)?.body).not.toBeInstanceOf(FormData);
    expect(JSON.parse(String(parseCall(fetcher)?.body))).not.toHaveProperty(
      "cv",
    );
  });

  it("uses either a statement file or pasted text and allows replacing the selection", async () => {
    const { fetcher } = mount();
    await documents();
    fireEvent.change(
      screen.getByLabelText("Or paste your personal statement"),
      { target: { value: "Discard this fictional text" } },
    );
    statement();
    expect(
      (
        screen.getByLabelText(
          "Or paste your personal statement",
        ) as HTMLTextAreaElement
      ).value,
    ).toBe("");
    expect(
      (
        screen.getByLabelText(
          "Or paste your personal statement",
        ) as HTMLTextAreaElement
      ).disabled,
    ).toBe(true);
    fireEvent.click(
      screen.getByRole("button", { name: "Remove statement file" }),
    );
    fireEvent.change(
      screen.getByLabelText("Or paste your personal statement"),
      { target: { value: "Replacement fictional statement" } },
    );
    await submitDocuments();
    expect(JSON.parse(String(parseCall(fetcher)?.body))).toHaveProperty(
      "personalStatementText",
      "Replacement fictional statement",
    );
  });

  it.each([
    [new File(["synthetic"], "unsupported.txt"), "Choose a PDF or DOCX file."],
    [new File([], "empty.pdf"), "That document is empty."],
    [
      new File([new Uint8Array(5 * 1024 * 1024 + 1)], "large.pdf"),
      "Each document must be 5 MiB or smaller.",
    ],
  ])("shows a recoverable local error for %s", async (file, message) => {
    const { fetcher } = mount();
    await documents();
    cv(file as File);
    fireEvent.click(screen.getByRole("button", { name: "Review my profile" }));
    await waitFor(() =>
      expect(screen.getByRole("alert").textContent).toContain(message),
    );
    expect(fetcher).not.toHaveBeenCalled();
    expect(
      (
        screen.getByRole("button", {
          name: "Continue without documents",
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(false);
  });

  it("renders returned HTML literally without adding elements", async () => {
    const response = syntheticReview();
    const hostile = '<img src=x onerror="window.bad=true">';
    response.cvProfile!.education[0]!.degree = hostile;
    parseReviewResponse(response);
    mount({ response });
    await documents();
    cv();
    await submitDocuments();
    expect(screen.getByText(`${hostile} · Example College`)).toBeTruthy();
    expect(document.querySelector("img")).toBeNull();
  });

  it("retains server removals across device back-navigation and refresh", async () => {
    const { fetcher } = mount();
    await documents();
    cv();
    await submitDocuments();
    fireEvent.click(
      screen.getByRole("button", { name: /Remove Student clinic volunteer/ }),
    );
    await waitFor(() =>
      expect(
        screen.queryByText(/Student clinic volunteer · Example Clinic/),
      ).toBeNull(),
    );
    expect(
      screen.queryByText(
        "Teamwork in a student clinic · Fictional service experience",
      ),
    ).toBeNull();
    fireEvent.click(
      screen.getByRole("button", { name: "Continue to device check" }),
    );
    await screen.findByRole("heading", { name: "Check your audio." });
    fireEvent.click(screen.getByRole("button", { name: "Back to profile" }));
    await screen.findByRole("heading", { name: "Review your profile" });
    fireEvent.click(screen.getByRole("button", { name: "Refresh profile" }));
    await waitFor(() =>
      expect(
        fetcher.mock.calls.some(([path]) => path === "/api/cv/review"),
      ).toBe(true),
    );
    expect(
      screen.queryByText(/Student clinic volunteer · Example Clinic/),
    ).toBeNull();
    expect(screen.getByText(/Your removals have been applied/)).toBeTruthy();
  });

  it("ignores a cancelled late response and accepts a replacement submission", async () => {
    let finish!: (value: Response) => void;
    const late = new Promise<Response>((resolve) => {
      finish = resolve;
    });
    const pending = vi
      .fn()
      .mockReturnValueOnce(late)
      .mockResolvedValue(reply(syntheticReview()));
    mount({ parse: pending });
    await documents();
    cv();
    fireEvent.click(screen.getByRole("button", { name: "Review my profile" }));
    await screen.findByText("Preparing your profile…");
    fireEvent.click(screen.getByRole("button", { name: "Cancel processing" }));
    await act(async () => {
      finish(reply(syntheticReview()));
      await Promise.resolve();
    });
    expect(
      screen.queryByRole("heading", { name: "Review your profile" }),
    ).toBeNull();
    cv(new File(["replacement"], "replacement.docx"));
    await submitDocuments();
    expect(pending).toHaveBeenCalledTimes(2);
  });

  it("cancels pending start on history departure and never reuses it on forward", async () => {
    let finish!: (response: StartResponse) => void;
    const pending = new Promise<StartResponse>((resolve) => {
      finish = resolve;
    });
    const start = vi.fn<(signal: AbortSignal) => Promise<StartResponse>>(
      () => pending,
    );
    const { history, transport } = mount({ start });
    await documents();
    fireEvent.click(
      screen.getByRole("button", { name: "Continue without documents" }),
    );
    await screen.findByRole("heading", { name: "Review your profile" });
    fireEvent.click(
      screen.getByRole("button", { name: "Continue to device check" }),
    );
    await screen.findByRole("heading", { name: "Check your audio." });
    fireEvent.click(
      screen.getByRole("button", { name: "Join with microphone" }),
    );
    await waitFor(() => expect(start).toHaveBeenCalledTimes(1));
    await act(async () => {
      await history(-1);
    });
    await screen.findByRole("heading", { name: "Review your profile" });
    expect(start.mock.calls[0]![0].aborted).toBe(true);
    expect(transport.disposed).toBe(true);
    await act(async () => {
      await history(1);
    });
    await screen.findByRole("heading", { name: "Complete your setup first" });
    expect(
      screen.queryByRole("button", { name: "Join with microphone" }),
    ).toBeNull();
    await act(async () => {
      finish(startResponse);
      await Promise.resolve();
    });
    expect(transport.connected).toBe(false);
  });

  it("requires a fresh setup after history leaves an active interview", async () => {
    const { history, transport } = mount();
    await documents();
    fireEvent.click(
      screen.getByRole("button", { name: "Continue without documents" }),
    );
    await screen.findByRole("heading", { name: "Review your profile" });
    fireEvent.click(
      screen.getByRole("button", { name: "Continue to device check" }),
    );
    await screen.findByRole("heading", { name: "Check your audio." });
    fireEvent.click(
      screen.getByRole("button", { name: "Join with microphone" }),
    );
    await screen.findByRole("heading", { name: "Interview with Dr. Morgan" });
    await act(async () => {
      await history(-1);
    });
    await waitFor(() => expect(transport.disposed).toBe(true));
    const startButton = screen.queryByRole<HTMLButtonElement>("button", {
      name: "Join with microphone",
    });
    expect(startButton === null || startButton.disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Return to setup" }));
    await screen.findByRole("heading", { name: "Set up your interview" });
  });

  it("shows malformed and unavailable responses without reflecting their contents", async () => {
    mount({ parse: async () => reply({ secret: "SYNTHETIC_PRIVATE_BODY" }) });
    await documents();
    cv();
    fireEvent.click(screen.getByRole("button", { name: "Review my profile" }));
    await waitFor(() =>
      expect(screen.getByRole("alert").textContent).toContain(
        "We couldn’t complete",
      ),
    );
    expect(document.body.textContent).not.toContain("SYNTHETIC_PRIVATE_BODY");
  });

  it("clears on expired authentication and drops setup ownership on abandonment", async () => {
    const view = mount();
    await documents();
    cv();
    await submitDocuments();
    fireEvent.click(
      screen.getByRole("button", { name: "Clear setup and start again" }),
    );
    await screen.findByRole("heading", { name: "Set up your interview" });
    await waitFor(() =>
      expect(
        view.fetcher.mock.calls.some(([path]) => path === "/api/cv/discard"),
      ).toBe(true),
    );
    expect(screen.queryByText("Medical degree · Example College")).toBeNull();
    view.unmount();
    const expired = mount({
      parse: async () =>
        reply({ code: "unauthorized", message: "private" }, 401),
    });
    fireEvent.click(screen.getByRole("radio", { name: "IMG" }));
    personalise();
    fireEvent.change(screen.getByLabelText("Interview confidence (optional)"), {
      target: { value: "5" },
    });
    fireEvent.click(
      screen.getByRole("checkbox", { name: "Tailor to a specific program" }),
    );
    fireEvent.change(screen.getByLabelText("Program name"), {
      target: { value: "Fictional cleared program" },
    });
    fireEvent.change(screen.getByLabelText("Program notes (optional)"), {
      target: { value: "Fictional cleared notes" },
    });
    await documents();
    cv();
    fireEvent.click(screen.getByRole("button", { name: "Review my profile" }));
    await waitFor(() => expect(expired.onUnauthorized).toHaveBeenCalled());
    expect(screen.getByRole("alert").textContent).toContain(
      "Your session has ended",
    );
    expect(document.body.textContent).not.toContain("private");
    expect(screen.queryByText(/Selected CV:/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    await screen.findByRole("heading", { name: "Set up your interview" });
    expect(
      screen.getByRole<HTMLInputElement>("radio", {
        name: "US MD",
      }).checked,
    ).toBe(true);
    personalise();
    expect(
      (
        screen.getByLabelText(
          "Interview confidence (optional)",
        ) as HTMLSelectElement
      ).value,
    ).toBe("");
    expect(
      (
        screen.getByRole("checkbox", {
          name: "Tailor to a specific program",
        }) as HTMLInputElement
      ).checked,
    ).toBe(false);
    expect(screen.queryByLabelText("Program name")).toBeNull();
    expect(document.body.textContent).not.toContain("Fictional cleared");
  });
});
