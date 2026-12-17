import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { PilotErrorCode } from "./api";
import type { PilotSnapshot } from "./controller";
import * as surveyApi from "../surveys/api";
import {
  AllowancePanel,
  ComingSoonView,
  LandingView,
  SignInView,
} from "./views";

function snapshot(change: Partial<PilotSnapshot> = {}): PilotSnapshot {
  return {
    phase: "anonymous",
    session: null,
    allowance: null,
    allowancePhase: "idle",
    error: null,
    allowanceError: null,
    notice: null,
    lifecycle: 0,
    ...change,
  };
}

function signedIn(change: Partial<PilotSnapshot> = {}): PilotSnapshot {
  return snapshot({
    phase: "signed-in",
    session: { authenticated: true, isAdmin: false },
    allowance: {
      canStart: true,
      reason: null,
      nextFreeAt: null,
      hasGrant: false,
    },
    allowancePhase: "ready",
    ...change,
  });
}

const destination = (path: string) => path;
afterEach(() => vi.restoreAllMocks());

function signInView(
  state = snapshot(),
  login = vi.fn().mockResolvedValue(undefined),
) {
  const retry = vi.fn();
  const view = render(
    <MemoryRouter>
      <SignInView
        snapshot={state}
        onLogin={login}
        onRetry={retry}
        destination={destination}
      />
    </MemoryRouter>,
  );
  return { ...view, login, retry };
}

function fillInvitation() {
  fireEvent.change(screen.getByLabelText("Invited email"), {
    target: { value: "synthetic-applicant@example.test" },
  });
  fireEvent.change(screen.getByLabelText("Personal code"), {
    target: { value: "ABCD-EFGH" },
  });
}

describe("invitation form", () => {
  it("labels bounded inputs and permits password managers, paste and code visibility", () => {
    signInView();
    const email = screen.getByLabelText<HTMLInputElement>("Invited email");
    const code = screen.getByLabelText<HTMLInputElement>("Personal code");
    expect(email.type).toBe("email");
    expect(email.autocomplete).toBe("username");
    expect(email.maxLength).toBe(512);
    expect(code.type).toBe("password");
    expect(code.autocomplete).toBe("current-password");
    expect(code.maxLength).toBe(16);
    expect(fireEvent.paste(code)).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Show code" }));
    expect(code.type).toBe("text");
    expect(
      screen
        .getByRole("button", { name: "Hide code" })
        .getAttribute("aria-pressed"),
    ).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: "Hide code" }));
    expect(code.type).toBe("password");
  });

  it("focuses a linked error summary and retains inline field errors on empty submit", () => {
    const { login } = signInView();
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    const error = screen.getByRole("alert");
    expect(document.activeElement).toBe(error);
    expect(
      within(error).getByRole("link", { name: "Enter your invited email." }),
    ).toBeTruthy();
    expect(
      screen.getByLabelText("Invited email").getAttribute("aria-describedby"),
    ).toContain("email-error");
    expect(
      screen.getByLabelText("Personal code").getAttribute("aria-describedby"),
    ).toContain("code-error");
    fireEvent.click(
      within(error).getByRole("link", { name: "Enter your personal code." }),
    );
    expect(document.activeElement).toBe(screen.getByLabelText("Personal code"));
    expect(login).not.toHaveBeenCalled();
  });

  it("rejects an invalid email without dispatching a credential request", () => {
    const { login } = signInView();
    fillInvitation();
    fireEvent.change(screen.getByLabelText("Invited email"), {
      target: { value: "not-an-email" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(screen.getByRole("alert").textContent).toContain(
      "Enter a valid email address.",
    );
    expect(login).not.toHaveBeenCalled();
  });

  it("clears both credentials and visibility while a valid request is pending", async () => {
    let finish!: () => void;
    const pending = new Promise<void>((resolve) => {
      finish = resolve;
    });
    const login = vi.fn().mockReturnValue(pending);
    signInView(snapshot(), login);
    fillInvitation();
    fireEvent.click(screen.getByRole("button", { name: "Show code" }));
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(login).toHaveBeenCalledWith(
      "synthetic-applicant@example.test",
      "ABCD-EFGH",
    );
    expect(screen.getByLabelText<HTMLInputElement>("Invited email").value).toBe(
      "",
    );
    expect(screen.getByLabelText<HTMLInputElement>("Personal code").value).toBe(
      "",
    );
    expect(screen.getByLabelText<HTMLInputElement>("Personal code").type).toBe(
      "password",
    );
    finish();
    await pending;
  });

  it("disables entry and duplicate submission while the invitation is being checked", () => {
    const { container, login } = signInView(snapshot({ phase: "signing-in" }));
    expect(
      screen.getByLabelText<HTMLInputElement>("Invited email").disabled,
    ).toBe(true);
    expect(
      screen.getByLabelText<HTMLInputElement>("Personal code").disabled,
    ).toBe(true);
    expect(
      screen.getByRole<HTMLButtonElement>("button", { name: /Signing in/ })
        .disabled,
    ).toBe(true);
    expect(screen.getByRole("status").textContent).toContain(
      "Checking your invitation",
    );
    fireEvent.submit(container.querySelector("form")!);
    expect(login).not.toHaveBeenCalled();
  });

  it.each([
    [
      "invalid_credentials",
      "That email and code don't match an invited account.",
    ],
    ["rate_limited", "Too many sign-in attempts. Please try again later."],
    [
      "network",
      "We couldn’t complete sign-in. Check your connection and try again.",
    ],
    [
      "invalid_response",
      "We couldn’t verify the sign-in response. Please try again.",
    ],
    ["forbidden", "This sign-in request could not be accepted."],
  ] as const)(
    "shows fixed %s feedback without retaining submitted inputs",
    (code: PilotErrorCode, message) => {
      signInView(snapshot({ error: code }));
      expect(screen.getByRole("alert").textContent).toContain(message);
      expect(
        screen.getByLabelText<HTMLInputElement>("Invited email").value,
      ).toBe("");
      expect(
        screen.getByLabelText<HTMLInputElement>("Personal code").value,
      ).toBe("");
      expect(document.body.textContent).not.toMatch(
        /reset in|seconds remaining/i,
      );
      if (code === "invalid_credentials")
        expect(screen.getByRole("alert").textContent).toContain(
          "mtnasim@illinois.edu",
        );
    },
  );

  it("sanitizes an unexpected callback failure rather than rendering its body", async () => {
    signInView(
      snapshot(),
      vi.fn().mockRejectedValue(new Error("SYNTHETIC_PRIVATE_CREDENTIAL_BODY")),
    );
    fillInvitation();
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    const error = await screen.findByRole("alert");
    expect(error.textContent).toContain("Check your connection and try again");
    expect(document.body.textContent).not.toContain(
      "SYNTHETIC_PRIVATE_CREDENTIAL_BODY",
    );
  });

  it("reports expiry and unconfirmed logout honestly", () => {
    const { rerender } = signInView(snapshot({ notice: "expired" }));
    expect(screen.getByRole("status").textContent).toContain(
      "session has expired or is no longer available",
    );
    rerender(
      <MemoryRouter>
        <SignInView
          snapshot={snapshot({ notice: "logout-unconfirmed" })}
          onLogin={vi.fn()}
          onRetry={vi.fn()}
          destination={destination}
        />
      </MemoryRouter>,
    );
    expect(screen.getByRole("alert").textContent).toContain(
      "server sign-out could not be confirmed",
    );
    expect(document.body.textContent).not.toContain("You’re signed out.");
  });

  it("renders session verification and retry states without credential entry", () => {
    const { retry, rerender } = signInView(snapshot({ phase: "checking" }));
    expect(screen.getByRole("status").textContent).toContain(
      "Checking your session",
    );
    expect(screen.queryByLabelText("Invited email")).toBeNull();
    rerender(
      <MemoryRouter>
        <SignInView
          snapshot={snapshot({ phase: "unavailable" })}
          onLogin={vi.fn()}
          onRetry={retry}
          destination={destination}
        />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalledTimes(1);
  });

  it("discards entered credentials when the form unmounts", () => {
    const { unmount } = signInView();
    fillInvitation();
    unmount();
    signInView();
    expect(screen.getByLabelText<HTMLInputElement>("Invited email").value).toBe(
      "",
    );
    expect(screen.getByLabelText<HTMLInputElement>("Personal code").value).toBe(
      "",
    );
  });
});

describe("truthful pilot and allowance views", () => {
  it("lets a signed-in student rehearse locally before continuing to setup", () => {
    render(
      <MemoryRouter>
        <LandingView
          appName="ShortCoat"
          personaName="Dr. Morgan"
          destination={destination}
          studentHome
        />
      </MemoryRouter>,
    );
    const studio = screen.getByRole("region", { name: "Your practice room" });
    studio.scrollIntoView = vi.fn();
    fireEvent.click(
      screen.getByRole("button", { name: "Try a sample question" }),
    );
    expect(document.activeElement).toBe(studio);
    expect(screen.getByRole("button", { name: "Pause preview" })).toBeTruthy();
    expect(
      screen
        .getByRole("link", { name: "Continue to practice" })
        .getAttribute("href"),
    ).toBe("/setup");
    expect(screen.queryByRole("link", { name: "Pilot sign-in" })).toBeNull();
  });

  it("explains invited access and fallible AI feedback without unsupported privacy claims", () => {
    render(
      <MemoryRouter>
        <LandingView
          appName="ShortCoat"
          personaName="Dr. Morgan"
          destination={destination}
        />
      </MemoryRouter>,
    );
    expect(
      screen.getByRole("link", { name: /Pilot sign-in/ }).getAttribute("href"),
    ).toBe("/sign-in");
    expect(
      screen.getByRole("button", { name: /Explore the sample/ }),
    ).toBeTruthy();
    expect(document.body.textContent).toContain(
      "AI-generated feedback supports reflection and can be imperfect",
    );
    expect(document.body.textContent).toContain(
      "does not predict a residency match",
    );
    expect(document.body.textContent).not.toMatch(
      /anonymous|zero.retention|zero data retention|endorse|success rate/i,
    );
  });

  it("wires the primary sample action to the same studio and preserves the selected style", () => {
    render(
      <MemoryRouter>
        <LandingView
          appName="ShortCoat"
          personaName="Dr. Morgan"
          destination={destination}
        />
      </MemoryRouter>,
    );
    const sample = screen.getByRole("region", { name: "Your practice room" });
    const scroll = vi.fn();
    sample.scrollIntoView = scroll;
    fireEvent.click(screen.getByRole("button", { name: "Behavioral" }));
    fireEvent.click(screen.getByRole("button", { name: "Reflection" }));
    fireEvent.click(screen.getByRole("button", { name: /Explore the sample/ }));
    expect(document.activeElement).toBe(sample);
    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe(
      "Prompt",
    );
    expect(screen.getByRole("status").textContent).toContain("Behavioral");
    expect(scroll).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Pause preview" })).toBeTruthy();
  });

  it("keeps the concise journey and pilot readiness limits available together", () => {
    render(
      <MemoryRouter>
        <LandingView
          appName="ShortCoat"
          personaName="Dr. Morgan"
          destination={destination}
        />
      </MemoryRouter>,
    );
    const journey = within(
      screen.getByRole("region", { name: "Your practice journey" }),
    );
    expect(journey.getAllByRole("listitem")).toHaveLength(3);
    for (const name of ["Prepare", "Practise", "Reflect"]) {
      expect(journey.getByRole("heading", { name, level: 2 })).toBeTruthy();
    }
    expect(journey.getByText(/a report you can save as a PDF/)).toBeTruthy();
    const limits = within(screen.getByLabelText("Pilot status and AI limits"));
    expect(limits.getByText(/Pilot access is by invitation/)).toBeTruthy();
    expect(
      limits.getByText(/you read and accept the privacy notice/),
    ).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/on hold|awaiting/i);
    expect(
      limits
        .getByRole("link", { name: /Read the privacy notice/ })
        .getAttribute("href"),
    ).toBe("/privacy");
    expect(
      screen.queryByRole("link", { name: /Start synthetic demo/ }),
    ).toBeNull();
  });

  it("honours explicit branding and only exposes the synthetic setup route in demo mode", () => {
    const props = {
      appName: "Configured practice name",
      personaName: "Configured interviewer",
      destination: (path: string) => `/demo${path}`,
    };
    const view = render(
      <MemoryRouter>
        <LandingView {...props} />
      </MemoryRouter>,
    );
    expect(
      screen.getByText(
        /Explore Configured practice name with Configured interviewer/,
      ),
    ).toBeTruthy();
    expect(
      screen.queryByRole("link", { name: /Start synthetic demo/ }),
    ).toBeNull();
    view.rerender(
      <MemoryRouter>
        <LandingView {...props} demo />
      </MemoryRouter>,
    );
    expect(
      screen
        .getByRole("link", { name: /Start synthetic demo/ })
        .getAttribute("href"),
    ).toBe("/demo/setup");
    expect(
      screen.getByRole("link", { name: /Pilot sign-in/ }).getAttribute("href"),
    ).toBe("/demo/sign-in");
  });

  it("states an available interview without offering to start one", () => {
    render(<AllowancePanel snapshot={signedIn()} onRetryAllowance={vi.fn()} />);
    expect(
      screen.getByRole("heading", {
        name: "An interview is available on your account.",
      }),
    ).toBeTruthy();
    expect(document.body.textContent).toContain(
      "This status check did not start an interview or use an allowance.",
    );
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(
      screen.queryByRole("button", { name: /accept|continue|start/i }),
    ).toBeNull();
    expect(document.querySelector("input, textarea, form")).toBeNull();
  });

  it.each([
    [
      "capacity_unavailable",
      "All interviewers are busy, please try again in a few minutes.",
    ],
    ["active_interview", "An interview is already active or preparing."],
    [
      "admission_paused",
      "Interviews are temporarily paused. Please try again later.",
    ],
  ] as const)(
    "does not present %s as consumed allowance",
    (reason, message) => {
      const state = signedIn({
        allowance: {
          canStart: false,
          reason,
          nextFreeAt: null,
          hasGrant: false,
        },
      });
      render(
        <MemoryRouter>
          <ComingSoonView
            snapshot={state}
            onRetryAllowance={vi.fn()}
            destination={destination}
          />
        </MemoryRouter>,
      );
      expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(
        "Your next practice session.",
      );
      expect(screen.getByRole("heading", { name: message })).toBeTruthy();
      expect(document.body.textContent).not.toContain(
        "Your account has no available interview right now.",
      );
    },
  );

  it("offers optional feedback only for authenticated server-confirmed exhaustion and retains pilot contact", async () => {
    const surveyStatus = vi
      .spyOn(surveyApi, "getSurveyStatus")
      .mockResolvedValue({
        schemaVersion: 1,
        canSubmit: true,
        nextEligibleAt: null,
      });
    const state = signedIn({
      allowance: {
        canStart: false,
        reason: "allowance_unavailable",
        nextFreeAt: "2026-12-01T12:00:00Z",
        hasGrant: false,
      },
    });
    render(
      <MemoryRouter>
        <ComingSoonView
          snapshot={state}
          onRetryAllowance={vi.fn()}
          destination={destination}
        />
      </MemoryRouter>,
    );
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(
      "Paid plans are coming soon.",
    );
    expect(document.body.textContent).toContain(
      "Your account has no available interview right now.",
    );
    expect(document.querySelector("time")?.dateTime).toBe(
      "2026-12-01T12:00:00Z",
    );
    expect(document.body.textContent).toContain(
      "If you are part of pilot testing, please contact mtnasim@illinois.edu",
    );
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(
      await screen.findByRole("button", { name: "Send feedback" }),
    ).toBeTruthy();
    expect(surveyStatus).toHaveBeenCalledWith(
      { context: "coming_soon" },
      expect.any(AbortSignal),
    );
    expect(document.querySelector("textarea, input[type=text]")).toBeNull();
    expect(
      screen
        .getByRole("link", { name: /Contact the pilot team/ })
        .getAttribute("href"),
    ).toBe("mailto:mtnasim@illinois.edu");
    expect(screen.queryByRole("link", { name: /setup/i })).toBeNull();
  });

  it.each([
    snapshot(),
    snapshot({ notice: "expired" }),
    signedIn({ phase: "signing-out" }),
    signedIn({ allowance: null, allowancePhase: "idle" }),
    signedIn({ allowance: null, allowancePhase: "loading" }),
    signedIn({ allowance: null, allowancePhase: "error" }),
    signedIn(),
    signedIn({
      allowance: {
        canStart: false,
        reason: "capacity_unavailable",
        hasGrant: false,
        nextFreeAt: null,
      },
    }),
    signedIn({
      allowance: {
        canStart: false,
        reason: "active_interview",
        hasGrant: false,
        nextFreeAt: null,
      },
    }),
    snapshot({
      allowancePhase: "ready",
      allowance: {
        canStart: false,
        reason: "allowance_unavailable",
        hasGrant: false,
        nextFreeAt: "2027-01-01T12:00:00Z",
      },
    }),
  ])(
    "does not request or show a survey without authenticated allowance exhaustion",
    (state) => {
      const surveyStatus = vi.spyOn(surveyApi, "getSurveyStatus");
      render(
        <MemoryRouter>
          <ComingSoonView
            snapshot={state}
            onRetryAllowance={vi.fn()}
            destination={destination}
          />
        </MemoryRouter>,
      );
      expect(
        screen.queryByRole("region", { name: "Help shape future practice" }),
      ).toBeNull();
      expect(surveyStatus).not.toHaveBeenCalled();
    },
  );

  it("requests the existing allowance refresh on authenticated idle mount only", () => {
    const retry = vi.fn();
    const state = signedIn({ allowancePhase: "idle", allowance: null });
    const view = render(
      <MemoryRouter>
        <ComingSoonView
          snapshot={state}
          onRetryAllowance={retry}
          destination={destination}
        />
      </MemoryRouter>,
    );
    expect(retry).toHaveBeenCalledTimes(1);
    view.rerender(
      <MemoryRouter>
        <ComingSoonView
          snapshot={state}
          onRetryAllowance={retry}
          destination={destination}
        />
      </MemoryRouter>,
    );
    expect(retry).toHaveBeenCalledTimes(1);
  });

  it("allows retrying allowance failure without claiming an interview was consumed", () => {
    const retry = vi.fn();
    render(
      <AllowancePanel
        snapshot={signedIn({
          allowance: null,
          allowancePhase: "error",
          allowanceError: "network",
        })}
        onRetryAllowance={retry}
      />,
    );
    expect(screen.getByRole("alert").textContent).toContain(
      "This does not mean an interview was used.",
    );
    fireEvent.click(
      screen.getByRole("button", { name: /Try allowance again/ }),
    );
    expect(retry).toHaveBeenCalledTimes(1);
  });

  it("announces loading allowance without displaying a consumed-account result", () => {
    render(
      <AllowancePanel
        snapshot={signedIn({ allowance: null, allowancePhase: "loading" })}
        onRetryAllowance={vi.fn()}
      />,
    );
    expect(screen.getByRole("status").textContent).toContain(
      "Checking your allowance",
    );
    expect(document.body.textContent).not.toContain(
      "Your account has no available interview right now.",
    );
  });

  it("asks an anonymous visitor to sign in before showing any allowance", () => {
    render(<AllowancePanel snapshot={snapshot()} onRetryAllowance={vi.fn()} />);
    expect(document.body.textContent).toContain(
      "Sign in with your invitation to check your account’s allowance.",
    );
    expect(screen.queryByRole("button", { name: /allowance/i })).toBeNull();
  });

  it("ignores a late callback failure after the sign-in view has been removed", async () => {
    let reject!: (reason: unknown) => void;
    const promise = new Promise<void>((_, no) => {
      reject = no;
    });
    const view = signInView(snapshot(), vi.fn().mockReturnValue(promise));
    fillInvitation();
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    view.unmount();
    reject(new Error("SYNTHETIC_PRIVATE_LATE_CALLBACK"));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  });
});
