import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { StrictMode } from "react";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "./App";
import { deliverReport } from "../tests/fixtures/report";
import { PilotError, type Allowance, type PilotClient } from "./access/api";
import type { PrivacyClient } from "./access/privacy";
import { type ConfigClient, type PublicConfig } from "./config/client";
import { createInterviewController } from "./interview/controller";
import * as interviewFactory from "./interview/controller";
import { DeviceCheckView, InterviewView } from "./interview/views";
import {
  FakeInterviewTransport,
  FakeMicrophone,
  startResponse,
} from "../tests/fixtures/interview";

const config: PublicConfig = {
  appName: "Matchwise",
  personaName: "Dr. Morgan",
  specialties: [
    { id: "internal-medicine", name: "Internal Medicine", status: "active" },
    { id: "general-surgery", name: "General Surgery", status: "coming_soon" },
  ],
  styles: [{ id: "traditional", name: "Traditional" }],
  targetMinutesOptions: [15, 30],
  features: {
    mockMode: false,
    eyeTrackingEnabled: false,
    showDomainScores: false,
    showWeightedAverage: false,
    showGlobalRating: false,
  },
};

/** The same options with backend mock mode on: setup pages are local previews. */
const previewConfig: PublicConfig = {
  ...config,
  features: { ...config.features, mockMode: true },
};

const NOTICE_TITLE = "Before you start: how ShortCoat handles your information";

afterEach(() => vi.restoreAllMocks());
beforeEach(() => {
  // jsdom has no native dialog implementation; browser tests verify modality.
  HTMLDialogElement.prototype.showModal = function () {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function () {
    this.removeAttribute("open");
    this.dispatchEvent(new Event("close"));
  };
});

function anonymousPilotClient() {
  return {
    current: vi.fn<PilotClient["current"]>().mockResolvedValue(null),
    login: vi
      .fn<PilotClient["login"]>()
      .mockResolvedValue({ authenticated: true, isAdmin: false }),
    logout: vi.fn<PilotClient["logout"]>().mockResolvedValue(undefined),
    allowance: vi.fn<PilotClient["allowance"]>().mockResolvedValue({
      canStart: true,
      reason: null,
      nextFreeAt: null,
      hasGrant: false,
    }),
  };
}

function privacyClient(acknowledged = true) {
  const status = { noticeVersion: 1, acknowledged };
  return {
    status: vi.fn<PrivacyClient["status"]>().mockResolvedValue(status),
    acknowledge: vi
      .fn<PrivacyClient["acknowledge"]>()
      .mockResolvedValue({ noticeVersion: 1, acknowledged: true }),
  };
}

function mount(
  path = "/",
  client?: ConfigClient,
  pilotClient: PilotClient = anonymousPilotClient(),
  privacy: PrivacyClient = privacyClient(),
) {
  const configClient = client ?? {
    kind: "http",
    load: vi.fn().mockResolvedValue(config),
  };
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App
        configClient={configClient}
        pilotClient={pilotClient}
        privacyClient={privacy}
      />
    </MemoryRouter>,
  );
}

function preview(path: string) {
  return mount(path, {
    kind: "http",
    load: vi.fn().mockResolvedValue(previewConfig),
  });
}

// In mock mode the setup pages stay local previews that start nothing.
const previewRoutes = [
  ["/setup", "Set up your interview"],
  ["/setup/documents", NOTICE_TITLE],
  ["/setup/cv-review", "Your experience, in your words."],
  ["/setup/device-check", "Check your audio."],
  ["/interview", "Interview with Dr. Morgan"],
];

it("gives a signed-in student one overview action that respects the privacy gate", async () => {
  const pilot = anonymousPilotClient();
  pilot.current.mockResolvedValue({ authenticated: true, isAdmin: false });
  mount("/", undefined, pilot, privacyClient(false));
  const practice = await screen.findByRole("link", {
    name: "Continue to practice",
  });
  expect(screen.queryByRole("link", { name: "Staff area" })).toBeNull();
  expect(screen.queryByRole("link", { name: "Pilot sign-in" })).toBeNull();
  fireEvent.click(practice);
  await screen.findByRole("heading", { name: NOTICE_TITLE });
});

const routes = [
  ["/", "Find your voice before interview day."],
  ["/sign-in", "Pilot sign-in."],
  ["/privacy", NOTICE_TITLE],
  ["/report", "No report available"],
  ["/coming-soon", "Your next practice session."],
  ["/error", "Something went wrong."],
];

describe("application routes", () => {
  it("does not claim to listen or offer microphone recovery after transport closure", async () => {
    const transport = new FakeInterviewTransport();
    const controller = createInterviewController({
      startClient: { start: vi.fn().mockResolvedValue(startResponse) },
      transportFactory: () => transport,
    });
    await controller.start(new Event("click"));
    render(<InterviewView controller={controller} onBack={vi.fn()} />);
    act(() => transport.emit({ kind: "failed" }));
    expect(screen.getByText("Connection closed")).toBeTruthy();
    expect(screen.queryByText("Listening to you")).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Enable microphone" }),
    ).toBeNull();
    expect(screen.queryByRole("button", { name: "Enable sound" })).toBeNull();
    await controller.dispose();
  });

  it("stops an active microphone and clears captions when leaving the interview route", async () => {
    const microphone = new FakeMicrophone();
    const transport = new FakeInterviewTransport(microphone);
    const controller = createInterviewController({
      startClient: { start: vi.fn().mockResolvedValue(startResponse) },
      transportFactory: () => transport,
    });
    await act(async () => {
      render(
        <StrictMode>
          <MemoryRouter initialEntries={["/setup/device-check"]}>
            <App
              configClient={{
                kind: "http",
                load: vi.fn().mockResolvedValue(previewConfig),
              }}
              interviewController={controller}
              pilotClient={anonymousPilotClient()}
            />
          </MemoryRouter>
        </StrictMode>,
      );
    });
    const startButton = await screen.findByRole("button", {
      name: "Join with microphone",
    });
    await act(async () => {
      fireEvent.click(startButton);
    });
    await screen.findByRole("heading", {
      name: "Interview with Dr. Morgan",
    });
    expect(microphone.snapshot().status).toBe("active");
    expect(transport.disposed).toBe(false);
    act(() => transport.caption("Synthetic private answer."));
    expect(screen.getByText("Synthetic private answer.")).toBeTruthy();
    expect(screen.queryByRole("contentinfo")).toBeNull();
    expect(screen.queryByRole("link", { name: "Overview" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Exit practice" }));
    expect(
      screen.getByRole("dialog", { name: "Leave practice?" }),
    ).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Stay in practice" }));
    expect(microphone.snapshot().status).toBe("active");
    expect(screen.getByText("Synthetic private answer.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Exit practice" }));
    fireEvent.click(screen.getByRole("button", { name: "Leave practice" }));
    await screen.findByRole("heading", {
      name: "Find your voice before interview day.",
    });
    await waitFor(() => expect(transport.disposed).toBe(true));
    expect(microphone.snapshot().status).toBe("disposed");
    expect(controller.snapshot().caption).toBeNull();
    expect(transport.controls).toEqual([]);
  });

  it("cancels a pending Start on route departure without a late navigation", async () => {
    const transport = new FakeInterviewTransport();
    let release!: (response: typeof startResponse) => void;
    let signal: AbortSignal | undefined;
    const controller = createInterviewController({
      startClient: {
        start: vi.fn((current: AbortSignal) => {
          signal = current;
          return new Promise<typeof startResponse>((resolve) => {
            release = resolve;
          });
        }),
      },
      transportFactory: () => transport,
    });
    const onStarted = vi.fn();
    const view = render(
      <DeviceCheckView
        controller={controller}
        onStarted={onStarted}
        onPreview={vi.fn()}
      />,
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Join with microphone" }),
    );
    await waitFor(() => expect(signal).toBeDefined());
    view.unmount();
    expect(signal?.aborted).toBe(true);
    await act(async () => {
      release(startResponse);
    });
    expect(onStarted).not.toHaveBeenCalled();
    expect(transport.connected).toBe(false);
    expect(transport.disposed).toBe(true);
  });

  it.each([
    ...routes.map(([path, title]) => [path, title, false] as const),
    ...previewRoutes.map(([path, title]) => [path, title, true] as const),
  ])(
    "renders %s with a focused heading and navigation",
    async (path, title, mockMode) => {
      if (mockMode) preview(path);
      else mount(path);
      const heading = await screen.findByRole("heading", {
        level: 1,
        name: title,
      });
      expect(screen.getByRole("main").contains(heading)).toBe(true);
      await waitFor(() => expect(document.activeElement).toBe(heading));
      expect(document.title).toContain("Matchwise");
      expect(
        screen
          .getByRole("link", { name: "Skip to content" })
          .getAttribute("href"),
      ).toBe("#main-content");
      expect(
        screen.getByRole("navigation", { name: "Main navigation" }),
      ).toBeTruthy();
      if (path === "/sign-in") {
        expect(await screen.findByLabelText("Invited email")).toBeTruthy();
        expect(screen.getByLabelText("Personal code")).toBeTruthy();
      } else expect(screen.queryByRole("textbox")).toBeNull();
      if (path === "/setup/device-check") {
        expect(
          screen.getByRole<HTMLButtonElement>("button", {
            name: "Join with microphone",
          }).disabled,
        ).toBe(true);
      } else if (path !== "/sign-in") {
        expect(
          screen.queryByRole("button", {
            name: /start|upload|download|sign in/i,
          }),
        ).toBeNull();
      }
      if (path === "/interview") {
        expect(screen.getAllByRole("checkbox")).toHaveLength(2);
        expect(
          screen.getByRole<HTMLInputElement>("checkbox", {
            name: "Dr. Morgan’s captions",
          }).checked,
        ).toBe(true);
        expect(
          screen.getByRole<HTMLInputElement>("checkbox", {
            name: "My captions",
          }).checked,
        ).toBe(false);
      } else if (path === "/setup") {
        expect(screen.queryAllByRole("checkbox")).toHaveLength(0);
        expect(
          screen.getByRole<HTMLInputElement>("radio", {
            name: /^Internal Medicine/,
          }).checked,
        ).toBe(true);
        fireEvent.click(
          screen.getByRole("button", { name: "Continue to format" }),
        );
        expect(screen.getAllByRole("checkbox")).toHaveLength(3);
      } else if (path !== "/sign-in")
        expect(document.querySelector("input")).toBeNull();
      expect(document.querySelector("video, audio, iframe")).toBeNull();
    },
  );

  it.each([
    "/setup",
    "/setup/documents",
    "/setup/cv-review",
    "/setup/device-check",
    "/interview",
  ])(
    "sends a signed-out visitor from %s to sign-in in the production app",
    async (path) => {
      const privacy = privacyClient();
      mount(path, undefined, anonymousPilotClient(), privacy);
      await screen.findByRole("heading", { level: 1, name: "Pilot sign-in." });
      expect(await screen.findByLabelText("Invited email")).toBeTruthy();
      expect(screen.queryByText("Development preview")).toBeNull();
      expect(privacy.status).not.toHaveBeenCalled();
      expect(document.querySelector("video, audio, iframe")).toBeNull();
    },
  );

  it("shows an honest preview and identifies the AI interviewer", async () => {
    mount();
    await screen.findByRole("heading", { level: 1, name: routes[0][1] });
    expect(
      screen.getByText(/you read and accept the privacy notice/i),
    ).toBeTruthy();
    expect(screen.getByText(/Dr. Morgan, an AI interviewer/)).toBeTruthy();
    expect(screen.queryByText("Development preview")).toBeNull();
  });

  it("isolates synthetic setup choices from runtime specialty availability", async () => {
    preview("/setup");
    const surgery = await screen.findByRole<HTMLInputElement>("radio", {
      name: /^General Surgery/,
    });
    expect(surgery.disabled).toBe(false);
    fireEvent.click(surgery);
    expect(surgery.checked).toBe(true);
    expect(config.specialties[1].status).toBe("coming_soon");
    fireEvent.click(screen.getByRole("button", { name: "Continue to format" }));
    expect(
      screen.getByRole<HTMLInputElement>("checkbox", { name: /^Behavioral/ })
        .checked,
    ).toBe(true);
    expect(
      screen.getByRole<HTMLInputElement>("checkbox", {
        name: /^Situational\/Ethics/,
      }).checked,
    ).toBe(true);
    expect(
      screen.getByRole<HTMLInputElement>("radio", { name: "30 minutes" })
        .disabled,
    ).toBe(false);
    expect(screen.getAllByText(/synthetic/i).length).toBeGreaterThan(0);
  });

  it("previews setup locally without refetching configuration or starting an interview", async () => {
    const load = vi.fn().mockResolvedValue(previewConfig);
    const start = vi.fn().mockResolvedValue(startResponse);
    const controller = createInterviewController({ startClient: { start } });
    render(
      <MemoryRouter initialEntries={["/setup"]}>
        <App
          configClient={{ kind: "http", load }}
          interviewController={controller}
          pilotClient={anonymousPilotClient()}
        />
      </MemoryRouter>,
    );
    fireEvent.click(
      await screen.findByRole("radio", { name: /^General Surgery/ }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Continue to format" }));
    fireEvent.click(screen.getByRole("radio", { name: "30 minutes" }));
    fireEvent.click(
      screen.getByRole("button", { name: "Add optional details" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Preview my setup" }));
    expect(
      screen
        .getAllByRole("status")
        .some((status) =>
          status.textContent?.includes("Your setup preview is ready."),
        ),
    ).toBe(true);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(
      "Set up your interview",
    );
    expect(load).toHaveBeenCalledTimes(1);
    expect(start).not.toHaveBeenCalled();
  });

  it("navigates through the preview journey and updates focus, title and current page", async () => {
    const load = vi.fn().mockResolvedValue(previewConfig);
    mount("/", { kind: "http", load });
    fireEvent.click(
      await screen.findByRole("link", { name: "Practice setup" }),
    );
    const setup = await screen.findByRole("heading", {
      name: "Set up your interview",
    });
    expect(document.activeElement).toBe(setup);
    expect(document.title).toBe("Practice setup · Matchwise");
    expect(screen.getByRole("button", { name: "Exit practice" })).toBeTruthy();
    expect(screen.queryByRole("contentinfo")).toBeNull();
    fireEvent.click(screen.getByRole("link", { name: /Preview CV review/ }));
    await screen.findByRole("heading", {
      name: "Your experience, in your words.",
    });
    fireEvent.click(screen.getByRole("link", { name: /Preview device check/ }));
    await screen.findByRole("heading", { name: "Check your audio." });
    fireEvent.click(
      screen.getByRole("button", { name: /View the interview room/ }),
    );
    await screen.findByRole("heading", {
      name: "Interview with Dr. Morgan",
    });
    expect(screen.getByText(/No interview is running/)).toBeTruthy();
    expect(screen.queryByRole("link", { name: /report/i })).toBeNull();
    fireEvent.click(
      screen.getByRole("button", { name: "Return to device check" }),
    );
    await screen.findByRole("heading", { name: "Check your audio." });
    expect(load).toHaveBeenCalledTimes(1);
  });

  it("preserves only the explicit fixture selector during mock navigation", async () => {
    mount("/?mock=1&private=synthetic", {
      kind: "development-mock",
      load: vi.fn().mockResolvedValue(config),
    });
    await screen.findByText("Development preview");
    expect(
      screen.getByText("Synthetic configuration. No interview is started."),
    ).toBeTruthy();
    for (const link of screen.getAllByRole("link")) {
      const href = link.getAttribute("href")!;
      expect(href).not.toContain("private");
      if (!href.startsWith("#")) expect(href).toMatch(/\?mock=1$/);
    }
    fireEvent.click(screen.getByRole("link", { name: "Practice setup" }));
    await screen.findByRole("heading", { name: "Set up your interview" });
    expect(
      screen
        .getByRole("link", { name: /Preview CV review/ })
        .getAttribute("href"),
    ).toBe("/setup/cv-review?mock=1");
  });

  it("shows explicit backend mock mode while retaining HTTP navigation", async () => {
    mount("/?mock=1", {
      kind: "http",
      load: vi.fn().mockResolvedValue({
        ...config,
        features: { ...config.features, mockMode: true },
      }),
    });
    await screen.findByText("Development preview");
    expect(
      screen.getByText("Mock mode is on. No interview is started."),
    ).toBeTruthy();
    expect(
      screen.getByRole("link", { name: "Practice setup" }).getAttribute("href"),
    ).toBe("/setup");
  });

  it("handles unknown routes without pretending a feature is available", async () => {
    document.title = "Residency interview practice · Matchwise";
    mount("/unknown");
    // The heading commits before PageFocus's passive effect updates the title.
    // Wait for both observables, not just the heading's DOM mutation.
    await waitFor(() => {
      expect(
        screen.getByRole("heading", { name: "Page not found." }),
      ).toBeTruthy();
      expect(document.title).toBe("Page not found · Matchwise");
    });
    expect(
      screen
        .getByRole("link", { name: /Return to the overview/ })
        .getAttribute("href"),
    ).toBe("/");
    fireEvent.click(
      screen.getByRole("link", { name: /Return to the overview/ }),
    );
    await waitFor(() => {
      expect(
        screen.getByRole("heading", {
          name: "Find your voice before interview day.",
        }),
      ).toBeTruthy();
      expect(
        screen.queryByRole("heading", { name: "Page not found." }),
      ).toBeNull();
      expect(document.title).toBe("Residency interview practice · Matchwise");
    });
  });
});

describe("configuration loading", () => {
  it("shows a loading status until configuration arrives", async () => {
    let complete!: (value: PublicConfig) => void;
    mount("/", {
      kind: "http",
      load: () =>
        new Promise((resolve) => {
          complete = resolve;
        }),
    });
    expect(screen.getByRole("status").textContent).toBe(
      "Loading configuration…",
    );
    complete(config);
    await screen.findByRole("heading", { level: 1, name: routes[0][1] });
  });

  it("does not expose raw errors or fall back to a mock, and can retry", async () => {
    const load = vi
      .fn()
      .mockRejectedValueOnce(new Error("SYNTHETIC_PRIVATE_VALUE"))
      .mockResolvedValueOnce(config);
    mount("/", { kind: "http", load });
    await screen.findByRole("alert");
    expect(document.body.textContent).not.toContain("SYNTHETIC_PRIVATE_VALUE");
    expect(screen.queryByText("Development preview")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByRole("heading", { level: 1, name: routes[0][1] });
    expect(load).toHaveBeenCalledTimes(2);
  });

  it("aborts pending configuration loading on unmount", async () => {
    const load = vi.fn<ConfigClient["load"]>(
      () => new Promise<PublicConfig>(() => {}),
    );
    const rendered = mount("/", { kind: "http", load });
    const signal = load.mock.calls[0][0];
    rendered.unmount();
    expect(signal?.aborted).toBe(true);
    await waitFor(() => expect(screen.queryByRole("main")).toBeNull());
  });
});

describe("pilot API composition", () => {
  it("clears the report receiver and rendered content on logout even when revocation fails", async () => {
    const pilot = anonymousPilotClient();
    pilot.current.mockResolvedValue({ authenticated: true, isAdmin: false });
    pilot.logout.mockRejectedValue(new PilotError("unavailable"));
    const transport = new FakeInterviewTransport();
    const interview = createInterviewController({
      startClient: {
        async start() {
          return startResponse;
        },
      },
      transportFactory: () => transport,
    });
    await interview.start(new Event("click"));
    deliverReport(transport);
    render(
      <MemoryRouter initialEntries={["/report"]}>
        <App
          configClient={{ kind: "http", load: async () => config }}
          pilotClient={pilot}
          interviewController={interview}
        />
      </MemoryRouter>,
    );
    await screen.findByRole("heading", { name: "Practice reflection" });
    fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    await screen.findByRole("heading", { name: "Pilot sign-in." });
    await waitFor(() =>
      expect(interview.reports!.snapshot().envelope).toBeNull(),
    );
    expect(screen.queryByText("You described clarifying a plan.")).toBeNull();
    expect(transport.disposed).toBe(true);
  });
  async function submitInvitation() {
    fireEvent.change(await screen.findByLabelText("Invited email"), {
      target: { value: "synthetic-applicant@example.test" },
    });
    fireEvent.change(screen.getByLabelText("Personal code"), {
      target: { value: "ABCD-EFGH" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  }

  function LocationProbe() {
    const location = useLocation();
    return (
      <span data-testid="location">
        {location.pathname}
        {location.search}
      </span>
    );
  }

  function mountAccount(
    path: string,
    pilot: PilotClient,
    interview?: ReturnType<typeof createInterviewController>,
  ) {
    const privacy = privacyClient();
    const analytics = { emit: vi.fn().mockResolvedValue(undefined) };
    render(
      <MemoryRouter initialEntries={[path]}>
        <LocationProbe />
        <App
          configClient={{ kind: "http", load: async () => config }}
          pilotClient={pilot}
          interviewController={interview}
          privacyClient={privacy}
          analyticsClient={analytics}
        />
      </MemoryRouter>,
    );
    return { privacy, analytics };
  }

  const staff = { authenticated: true, isAdmin: true } as const;
  const student = { authenticated: true, isAdmin: false } as const;

  function expectStaffShell() {
    expect(screen.getByTestId("location").textContent).toBe("/admin");
    expect(
      screen.queryByRole("navigation", { name: "Main navigation" }),
    ).toBeNull();
    expect(screen.queryByRole("contentinfo")).toBeNull();
    expect(
      screen.queryByRole("link", { name: /practice setup|privacy/i }),
    ).toBeNull();
    expect(
      screen
        .getByRole("link", { name: "Skip to content" })
        .getAttribute("href"),
    ).toBe("#main-content");
  }

  it.each([
    "/",
    "/sign-in",
    "/privacy",
    "/setup",
    "/setup/documents",
    "/setup/cv-review",
    "/setup/device-check",
    "/interview",
    "/report",
    "/coming-soon",
    "/admin",
  ])(
    "restores staff at %s without mounting or loading any student services",
    async (path) => {
      const pilot = anonymousPilotClient();
      let release!: () => void;
      pilot.current.mockReturnValue(
        new Promise((resolve) => {
          release = () => resolve(staff);
        }),
      );
      const room = vi.spyOn(interviewFactory, "createInterviewController");
      const { privacy, analytics } = mountAccount(path, pilot);
      await screen.findByText("Checking your sign-in…");
      expect(room).not.toHaveBeenCalled();
      expect(
        screen.queryByRole("link", { name: /practice setup/i }),
      ).toBeNull();
      await act(async () => release());
      const heading = await screen.findByRole("heading", {
        level: 1,
        name: "Administration",
      });
      await waitFor(() => expect(document.activeElement).toBe(heading));
      expectStaffShell();
      expect(screen.getByRole("button", { name: "Sign out" })).toBeTruthy();
      expect(pilot.allowance).not.toHaveBeenCalled();
      expect(privacy.status).not.toHaveBeenCalled();
      expect(analytics.emit).not.toHaveBeenCalled();
      expect(room).not.toHaveBeenCalled();
    },
  );

  it.each(["/sign-in", "/admin"])(
    "directs a fresh staff sign-in from %s to a staff-only workspace",
    async (path) => {
      const pilot = anonymousPilotClient();
      pilot.login.mockResolvedValue(staff);
      const { privacy, analytics } = mountAccount(path, pilot);
      if (path === "/admin") {
        await screen.findByText("Sign in to access administration.");
        expectStaffShell();
        expect(analytics.emit).not.toHaveBeenCalled();
      }
      await submitInvitation();
      await screen.findByRole("button", { name: "Access & grants" });
      expectStaffShell();
      expect(pilot.allowance).not.toHaveBeenCalled();
      expect(privacy.status).not.toHaveBeenCalled();
      expect(analytics.emit.mock.calls).toHaveLength(path === "/admin" ? 0 : 1);
      fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
      await screen.findByText("You’re signed out.");
      expectStaffShell();
      expect(
        screen.queryByRole("button", { name: "Access & grants" }),
      ).toBeNull();
      expect(
        screen.getByLabelText<HTMLInputElement>("Invited email").value,
      ).toBe("");
      expect(
        screen.getByLabelText<HTMLInputElement>("Personal code").value,
      ).toBe("");
    },
  );

  it("denies the staff URL to a student and restores the student workspace when they leave", async () => {
    const pilot = anonymousPilotClient();
    pilot.current.mockResolvedValue(student);
    const { privacy, analytics } = mountAccount("/admin", pilot);
    await screen.findByText("Administrator access is required.");
    expectStaffShell();
    expect(
      screen.queryByRole("button", { name: "Access & grants" }),
    ).toBeNull();
    expect(pilot.allowance).not.toHaveBeenCalled();
    expect(privacy.status).not.toHaveBeenCalled();
    expect(analytics.emit).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("link", { name: "Return to overview" }));
    await screen.findByRole("link", { name: "Practice setup" });
    expect(pilot.allowance).toHaveBeenCalledTimes(1);
    expect(privacy.status).toHaveBeenCalledTimes(1);
  });

  it("aborts a pending privacy acknowledgement when a student's role changes", async () => {
    const pilot = anonymousPilotClient();
    pilot.current.mockResolvedValueOnce(student).mockResolvedValueOnce(staff);
    const privacy = privacyClient(false);
    let finish!: () => void;
    privacy.acknowledge.mockReturnValue(
      new Promise((resolve) => {
        finish = () => resolve({ noticeVersion: 1, acknowledged: true });
      }),
    );
    mount("/privacy", undefined, pilot, privacy);
    fireEvent.click(await screen.findByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Continue to setup" }));
    const signal = privacy.acknowledge.mock.calls[0][0];
    expect(signal?.aborted).toBe(false);
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
    fireEvent.focus(window);
    await screen.findByRole("button", { name: "Access & grants" });
    expect(signal?.aborted).toBe(true);
    await act(async () => finish());
    expect(
      screen.queryByRole("heading", { name: "Set up your interview" }),
    ).toBeNull();
    expect(
      screen.getByRole("heading", { name: "Administration", level: 1 }),
    ).toBeTruthy();
  });

  it("disposes the old room and private report when a student becomes staff, then revokes the dashboard when the role changes back", async () => {
    const pilot = anonymousPilotClient();
    pilot.current
      .mockResolvedValueOnce(student)
      .mockResolvedValueOnce(staff)
      .mockResolvedValueOnce(student);
    const transport = new FakeInterviewTransport();
    const room = createInterviewController({
      startClient: { start: async () => startResponse },
      transportFactory: () => transport,
    });
    await room.start(new Event("click"));
    deliverReport(transport);
    expect(transport.microphone.snapshot().status).toBe("active");
    const { privacy, analytics } = mountAccount("/report", pilot, room);
    await screen.findByRole("heading", { name: "Practice reflection" });
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
    fireEvent.focus(window);
    await screen.findByRole("button", { name: "Access & grants" });
    expectStaffShell();
    await waitFor(() => expect(transport.disposed).toBe(true));
    expect(transport.microphone.snapshot().status).toBe("disposed");
    expect(room.reports!.snapshot().envelope).toBeNull();
    expect(screen.queryByText("You described clarifying a plan.")).toBeNull();
    expect(pilot.allowance).toHaveBeenCalledTimes(1);
    expect(privacy.status).toHaveBeenCalledTimes(1);
    expect(analytics.emit).toHaveBeenCalledTimes(1);
    fireEvent.focus(window);
    await screen.findByText("Administrator access is required.");
    expect(
      screen.queryByRole("button", { name: "Access & grants" }),
    ).toBeNull();
    expect(pilot.allowance).toHaveBeenCalledTimes(1);
  });

  it.each([
    [null, true, NOTICE_TITLE],
    ["active_interview", false, NOTICE_TITLE],
    ["capacity_unavailable", false, NOTICE_TITLE],
    ["allowance_unavailable", false, "Paid plans are coming soon."],
  ] as const)(
    "routes the authenticated %s server allowance without bypassing privacy",
    async (reason, canStart, heading) => {
      const pilot = anonymousPilotClient();
      const allowance: Allowance = {
        canStart,
        reason,
        nextFreeAt:
          reason === "allowance_unavailable" ? "2026-12-01T12:00:00Z" : null,
        hasGrant: false,
      };
      pilot.allowance.mockResolvedValue(allowance);
      const privacy = privacyClient(false);
      mount(
        "/sign-in?next=https://untrusted.example.test",
        undefined,
        pilot,
        privacy,
      );
      await submitInvitation();
      await screen.findByRole("heading", { level: 1, name: heading });
      expect(pilot.login).toHaveBeenCalledTimes(1);
      expect(pilot.allowance).toHaveBeenCalledTimes(1);
      expect(screen.getByRole("button", { name: "Sign out" })).toBeTruthy();
      expect(
        screen.queryByRole("button", { name: /start interview/i }),
      ).toBeNull();
      if (heading === NOTICE_TITLE) {
        // The notice is the only way on: unticked, nothing saved yet.
        const box = await screen.findByRole<HTMLInputElement>("checkbox", {
          name: "I understand how ShortCoat handles my information.",
        });
        expect(box.checked).toBe(false);
        expect(
          screen.getByRole<HTMLButtonElement>("button", {
            name: "Continue to setup",
          }).disabled,
        ).toBe(true);
        expect(privacy.acknowledge).not.toHaveBeenCalled();
      } else {
        expect(screen.queryByRole("checkbox")).toBeNull();
        expect(
          screen.queryByRole("button", { name: /accept|continue/i }),
        ).toBeNull();
      }
      if (canStart)
        expect(
          screen.getByText("An interview is available on your account."),
        ).toBeTruthy();
      if (reason === "capacity_unavailable")
        expect(
          screen.getByText(
            "All interviewers are busy, please try again in a few minutes.",
          ),
        ).toBeTruthy();
      for (const link of screen.getAllByRole("link")) {
        expect(link.getAttribute("href")).not.toContain(
          "untrusted.example.test",
        );
      }
    },
  );

  it("clears setup selections and disposes the owned interview view after session expiry", async () => {
    const original = interviewFactory.createInterviewController;
    const owned: ReturnType<typeof createInterviewController>[] = [];
    const disposal: ReturnType<typeof vi.fn>[] = [];
    vi.spyOn(interviewFactory, "createInterviewController").mockImplementation(
      (options) => {
        const controller = original(options);
        owned.push(controller);
        disposal.push(vi.spyOn(controller, "dispose"));
        return controller;
      },
    );
    const pilot = anonymousPilotClient();
    pilot.current
      .mockResolvedValueOnce({ authenticated: true, isAdmin: false })
      .mockResolvedValueOnce(null);
    await act(async () => {
      mount("/setup", undefined, pilot);
    });
    await screen.findByRole("button", { name: "Sign out" });
    await screen.findByRole("heading", { name: "Set up your interview" });
    fireEvent.click(screen.getByRole("button", { name: "Continue to format" }));
    fireEvent.click(screen.getByRole("radio", { name: "30 minutes" }));
    fireEvent.click(
      screen.getByRole("button", { name: "Add optional details" }),
    );
    fireEvent.change(screen.getByLabelText("Interview confidence (optional)"), {
      target: { value: "5" },
    });
    const prior = owned.at(-1)!;
    const priorDisposal = disposal.at(-1)!;
    expect(
      screen.getByRole("complementary", { name: "Your session summary" })
        .textContent,
    ).toContain("30");
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
    fireEvent.focus(window);
    await screen.findByRole("heading", {
      name: "Pilot sign-in.",
    });
    await waitFor(() => expect(priorDisposal).toHaveBeenCalledTimes(1));
    expect(screen.getByRole("status").textContent).toContain(
      "session has expired",
    );
    expect(prior.snapshot().caption).toBeNull();
    // Signed out, setup is out of reach until the student signs in again.
    fireEvent.click(screen.getByRole("link", { name: "Practice setup" }));
    await screen.findByLabelText("Invited email");
    expect(
      screen.queryByRole("heading", { name: "Set up your interview" }),
    ).toBeNull();
    await submitInvitation();
    fireEvent.click(
      await screen.findByRole("button", { name: /Continue to setup/ }),
    );
    await screen.findByRole("heading", { name: "Set up your interview" });
    fireEvent.click(screen.getByRole("button", { name: "Continue to format" }));
    expect(
      screen.getByRole<HTMLInputElement>("radio", { name: "15 minutes" })
        .checked,
    ).toBe(true);
    fireEvent.click(
      screen.getByRole("button", { name: "Add optional details" }),
    );
    expect(
      screen.getByLabelText<HTMLSelectElement>(
        "Interview confidence (optional)",
      ).value,
    ).toBe("");
  });

  it("asks for the notice once, then opens the real setup and counts coming-soon taps", async () => {
    const pilot = anonymousPilotClient();
    pilot.current.mockResolvedValue({ authenticated: true, isAdmin: false });
    const privacy = privacyClient(false);
    const analytics = { emit: vi.fn().mockResolvedValue(undefined) };
    render(
      <MemoryRouter initialEntries={["/setup"]}>
        <App
          configClient={{ kind: "http", load: async () => config }}
          pilotClient={pilot}
          privacyClient={privacy}
          analyticsClient={analytics}
        />
      </MemoryRouter>,
    );
    // Setup is out of reach until the current notice is accepted.
    await screen.findByRole("heading", { level: 1, name: NOTICE_TITLE });
    expect(
      screen.queryByRole("heading", { name: "Set up your interview" }),
    ).toBeNull();
    fireEvent.click(
      screen.getByRole("checkbox", {
        name: "I understand how ShortCoat handles my information.",
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Continue to setup" }));
    await screen.findByRole("heading", { name: "Set up your interview" });
    expect(privacy.acknowledge).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Development preview")).toBeNull();
    await waitFor(() =>
      expect(analytics.emit).toHaveBeenCalledWith("setup_started"),
    );
    // Only Internal Medicine can be chosen; a tap counts its fixed ID.
    fireEvent.click(screen.getByRole("button", { name: "Pediatrics" }));
    expect(analytics.emit).toHaveBeenCalledWith(
      "coming_soon_specialty_tapped",
      { specialty: "pediatrics" },
    );
    expect(screen.getByLabelText<HTMLSelectElement>("Specialty").value).toBe(
      "internal-medicine",
    );
    expect(
      analytics.emit.mock.calls.filter(([type]) => type === "setup_started"),
    ).toHaveLength(1);
  });

  it("keeps setup closed when the privacy status cannot be checked", async () => {
    const pilot = anonymousPilotClient();
    pilot.current.mockResolvedValue({ authenticated: true, isAdmin: false });
    const privacy = privacyClient();
    privacy.status.mockRejectedValue(new Error("SYNTHETIC_PRIVATE_VALUE"));
    mount("/setup/device-check", undefined, pilot, privacy);
    await screen.findByRole("heading", { level: 1, name: NOTICE_TITLE });
    expect(
      await screen.findByText(
        "We could not check your privacy acknowledgement. Please try again.",
      ),
    ).toBeTruthy();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(
      screen.queryByRole("button", { name: /start interview/i }),
    ).toBeNull();
    expect(document.body.textContent).not.toContain("SYNTHETIC_PRIVATE_VALUE");
  });

  it("sends a student whose allowance is used to coming soon, not setup", async () => {
    const pilot = anonymousPilotClient();
    pilot.current.mockResolvedValue({ authenticated: true, isAdmin: false });
    pilot.allowance.mockResolvedValue({
      canStart: false,
      reason: "allowance_unavailable",
      nextFreeAt: null,
      hasGrant: false,
    });
    mount("/setup", undefined, pilot);
    await screen.findByRole("heading", {
      level: 1,
      name: "Paid plans are coming soon.",
    });
    expect(
      screen.queryByRole("heading", { name: "Set up your interview" }),
    ).toBeNull();
  });

  it("clears private UI on failed logout and offers a retry without claiming revocation", async () => {
    const pilot = anonymousPilotClient();
    pilot.current.mockResolvedValue({ authenticated: true, isAdmin: false });
    pilot.logout
      .mockRejectedValueOnce(new PilotError("unavailable"))
      .mockResolvedValueOnce(undefined);
    mount("/setup", undefined, pilot);
    await screen.findByRole("button", { name: "Sign out" });
    await screen.findByRole("heading", { name: "Set up your interview" });
    fireEvent.click(screen.getByRole("button", { name: "Continue to format" }));
    fireEvent.click(screen.getByRole("radio", { name: "30 minutes" }));
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await screen.findByRole("heading", {
      name: "Pilot sign-in.",
    });
    expect(
      screen
        .getAllByRole("alert")
        .some((alert) =>
          alert.textContent?.includes("server sign-out could not be confirmed"),
        ),
    ).toBe(true);
    expect(document.body.textContent).not.toContain("You’re signed out.");
    expect(screen.queryByText("Your setup")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Retry sign-out" }));
    await waitFor(() =>
      expect(screen.getByRole("status").textContent).toContain(
        "You’re signed out.",
      ),
    );
    expect(pilot.logout).toHaveBeenCalledTimes(2);
    expect(screen.getByLabelText<HTMLInputElement>("Invited email").value).toBe(
      "",
    );
    expect(screen.getByLabelText<HTMLInputElement>("Personal code").value).toBe(
      "",
    );
  });
});
