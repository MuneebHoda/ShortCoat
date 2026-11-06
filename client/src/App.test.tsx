import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { StrictMode } from "react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";

import App from "./App";
import { type ConfigClient, type PublicConfig } from "./config/client";
import { createInterviewController } from "./interview/controller";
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

function mount(path = "/", client?: ConfigClient) {
  const configClient = client ?? {
    kind: "http",
    load: vi.fn().mockResolvedValue(config),
  };
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App configClient={configClient} />
    </MemoryRouter>,
  );
}

const routes = [
  ["/", "Your next interview starts with practice."],
  ["/sign-in", "A place to begin."],
  ["/privacy", "Your preparation is personal."],
  ["/setup", "Make practice your own."],
  ["/setup/cv-review", "Your experience, in your words."],
  ["/setup/device-check", "Settle in. Find your voice."],
  ["/interview", "A space for the conversation."],
  ["/report", "Room to reflect and grow."],
  ["/coming-soon", "More room to practice."],
  ["/error", "Something went wrong."],
  ["/admin", "A place for the pilot team."],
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
      screen.getByRole<HTMLButtonElement>("button", {
        name: "Enable microphone / audio",
      }).disabled,
    ).toBe(true);
    await controller.dispose();
  });

  it("stops an active microphone and clears captions when leaving the interview route", async () => {
    const microphone = new FakeMicrophone();
    const transport = new FakeInterviewTransport(microphone);
    const controller = createInterviewController({
      startClient: { start: vi.fn().mockResolvedValue(startResponse) },
      transportFactory: () => transport,
    });
    render(
      <StrictMode>
        <MemoryRouter initialEntries={["/setup/device-check"]}>
          <App
            configClient={{
              kind: "http",
              load: vi.fn().mockResolvedValue(config),
            }}
            interviewController={controller}
          />
        </MemoryRouter>
      </StrictMode>,
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "Start interview" }),
    );
    await screen.findByRole("heading", {
      name: "A space for the conversation.",
    });
    expect(microphone.snapshot().status).toBe("active");
    expect(transport.disposed).toBe(false);
    act(() => transport.caption("Synthetic private answer."));
    expect(screen.getByText("Synthetic private answer.")).toBeTruthy();
    fireEvent.click(screen.getByRole("link", { name: "Overview" }));
    await screen.findByRole("heading", {
      name: "Your next interview starts with practice.",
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
    fireEvent.click(screen.getByRole("button", { name: "Start interview" }));
    view.unmount();
    expect(signal?.aborted).toBe(true);
    await act(async () => {
      release(startResponse);
    });
    expect(onStarted).not.toHaveBeenCalled();
    expect(transport.connected).toBe(false);
    expect(transport.disposed).toBe(true);
  });

  it.each(routes)(
    "renders %s with a focused heading and navigation",
    async (path, title) => {
      mount(path);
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
      expect(screen.queryByRole("textbox")).toBeNull();
      if (path === "/setup/device-check") {
        expect(
          screen.getByRole<HTMLButtonElement>("button", {
            name: "Start interview",
          }).disabled,
        ).toBe(true);
      } else {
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
        expect(screen.getAllByRole("checkbox")).toHaveLength(3);
        expect(
          screen.getByRole<HTMLInputElement>("radio", {
            name: /^Internal Medicine/,
          }).checked,
        ).toBe(true);
      } else expect(document.querySelector("input")).toBeNull();
      expect(document.querySelector("video, audio, iframe")).toBeNull();
    },
  );

  it("shows an honest preview and identifies the AI interviewer", async () => {
    mount();
    await screen.findByRole("heading", { level: 1, name: routes[0][1] });
    expect(screen.getByText(/Interview practice is coming soon/)).toBeTruthy();
    expect(screen.getByText(/Dr. Morgan, an AI interviewer/)).toBeTruthy();
    expect(screen.queryByText("Development preview")).toBeNull();
  });

  it("isolates synthetic setup choices from runtime specialty availability", async () => {
    mount("/setup");
    const surgery = await screen.findByRole<HTMLInputElement>("radio", {
      name: /^General Surgery/,
    });
    expect(surgery.disabled).toBe(false);
    fireEvent.click(surgery);
    expect(surgery.checked).toBe(true);
    expect(config.specialties[1].status).toBe("coming_soon");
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
    const load = vi.fn().mockResolvedValue(config);
    const start = vi.fn().mockResolvedValue(startResponse);
    const controller = createInterviewController({ startClient: { start } });
    render(
      <MemoryRouter initialEntries={["/setup"]}>
        <App
          configClient={{ kind: "http", load }}
          interviewController={controller}
        />
      </MemoryRouter>,
    );
    fireEvent.click(
      await screen.findByRole("radio", { name: /^General Surgery/ }),
    );
    fireEvent.click(screen.getByRole("radio", { name: "30 minutes" }));
    fireEvent.click(screen.getByRole("button", { name: "Preview my setup" }));
    expect(screen.getByRole("status").textContent).toContain(
      "Your setup preview is ready.",
    );
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(
      "Make practice your own.",
    );
    expect(load).toHaveBeenCalledTimes(1);
    expect(start).not.toHaveBeenCalled();
  });

  it("navigates through the preview journey and updates focus, title and current page", async () => {
    const load = vi.fn().mockResolvedValue(config);
    mount("/", { kind: "http", load });
    fireEvent.click(
      await screen.findByRole("link", { name: /Explore the practice journey/ }),
    );
    const setup = await screen.findByRole("heading", {
      name: "Make practice your own.",
    });
    expect(document.activeElement).toBe(setup);
    expect(document.title).toBe("Practice setup · Matchwise");
    expect(
      screen
        .getByRole("link", { name: "Practice setup" })
        .getAttribute("aria-current"),
    ).toBe("page");
    fireEvent.click(screen.getByRole("link", { name: /Preview CV review/ }));
    await screen.findByRole("heading", {
      name: "Your experience, in your words.",
    });
    fireEvent.click(screen.getByRole("link", { name: /Preview device check/ }));
    await screen.findByRole("heading", { name: "Settle in. Find your voice." });
    fireEvent.click(
      screen.getByRole("button", { name: /View the interview room/ }),
    );
    await screen.findByRole("heading", {
      name: "A space for the conversation.",
    });
    expect(screen.getByText(/No interview is running/)).toBeTruthy();
    expect(screen.queryByRole("link", { name: /report/i })).toBeNull();
    fireEvent.click(
      screen.getByRole("button", { name: "Return to device check" }),
    );
    await screen.findByRole("heading", { name: "Settle in. Find your voice." });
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
    fireEvent.click(
      screen.getByRole("link", { name: /Explore the practice journey/ }),
    );
    await screen.findByRole("heading", { name: "Make practice your own." });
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
      screen
        .getByRole("link", { name: /Explore the practice journey/ })
        .getAttribute("href"),
    ).toBe("/setup");
  });

  it("handles unknown routes without pretending a feature is available", async () => {
    mount("/unknown");
    await screen.findByRole("heading", { name: "Page not found." });
    expect(document.title).toBe("Page not found · Matchwise");
    expect(
      screen
        .getByRole("link", { name: /Return to the overview/ })
        .getAttribute("href"),
    ).toBe("/");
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
      "Loading practice options…",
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
