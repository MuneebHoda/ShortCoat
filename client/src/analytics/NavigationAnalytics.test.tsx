import { StrictMode } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { Link, MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";

import type { AnalyticsClient } from "./client";
import { NavigationAnalytics } from "./NavigationAnalytics";

const privateCanary = "SYNTHETIC_PRIVATE_PROGRAM_NOTES";

function Journey({
  client,
  enabled = true,
  signedIn = false,
  initialPath = "/",
}: {
  client: AnalyticsClient;
  enabled?: boolean;
  signedIn?: boolean;
  initialPath?: string;
}) {
  return (
    <MemoryRouter initialEntries={[initialPath]}>
      <NavigationAnalytics
        client={client}
        enabled={enabled}
        signedIn={signedIn}
      />
      <Link to="/setup">Setup</Link>
      <Link to="/coming-soon">Coming soon</Link>
      <Link to="/report">Report placeholder</Link>
      <Link to={`/setup?notes=${privateCanary}#private`}>Change query</Link>
      <button type="button">Decorative preview</button>
      <input aria-label="Program notes" />
    </MemoryRouter>
  );
}

function recordingClient() {
  return {
    emit: vi.fn<AnalyticsClient["emit"]>().mockResolvedValue(undefined),
  };
}

describe("actual journey navigation analytics", () => {
  it("records a visit and only the declared setup and coming-soon route milestones", () => {
    const client = recordingClient();
    render(<Journey client={client} />);
    expect(client.emit.mock.calls).toEqual([["visit"]]);

    fireEvent.click(screen.getByRole("link", { name: "Setup" }));
    fireEvent.click(screen.getByRole("link", { name: "Coming soon" }));
    fireEvent.click(screen.getByRole("link", { name: "Report placeholder" }));

    expect(client.emit.mock.calls).toEqual([
      ["visit"],
      ["setup_started"],
      ["coming_soon_viewed"],
    ]);
  });

  it("does not emit while mock or demo analytics are disabled", () => {
    const client = recordingClient();
    render(<Journey client={client} enabled={false} initialPath="/setup" />);
    fireEvent.click(screen.getByRole("link", { name: "Coming soon" }));
    fireEvent.click(screen.getByRole("button", { name: "Decorative preview" }));
    expect(client.emit).not.toHaveBeenCalled();
  });

  it("emits the initial real visit when configuration enables analytics", () => {
    const client = recordingClient();
    const view = render(
      <Journey client={client} enabled={false} initialPath="/setup" />,
    );
    expect(client.emit).not.toHaveBeenCalled();
    view.rerender(<Journey client={client} enabled initialPath="/setup" />);
    expect(client.emit.mock.calls).toEqual([["visit"], ["setup_started"]]);
  });

  it("re-emits only visit after sign-in so the server controls identity linkage", () => {
    const client = recordingClient();
    const view = render(<Journey client={client} />);
    view.rerender(<Journey client={client} signedIn />);
    view.rerender(<Journey client={client} signedIn />);
    expect(client.emit.mock.calls).toEqual([["visit"], ["visit"]]);

    view.rerender(<Journey client={client} signedIn={false} />);
    expect(client.emit).toHaveBeenCalledTimes(2);
    view.rerender(<Journey client={client} signedIn />);
    expect(client.emit.mock.calls).toEqual([["visit"], ["visit"], ["visit"]]);
  });

  it("does not duplicate an initial milestone during React strict-mode effects", () => {
    const client = recordingClient();
    render(
      <StrictMode>
        <Journey client={client} initialPath="/setup" />
      </StrictMode>,
    );
    expect(client.emit.mock.calls).toEqual([["visit"], ["setup_started"]]);
  });

  it("never emits page text, form input, URL queries or decorative interactions", () => {
    const client = recordingClient();
    render(<Journey client={client} initialPath="/setup" />);
    fireEvent.change(screen.getByRole("textbox", { name: "Program notes" }), {
      target: { value: privateCanary },
    });
    fireEvent.click(screen.getByRole("button", { name: "Decorative preview" }));
    fireEvent.click(screen.getByRole("link", { name: "Change query" }));

    expect(client.emit.mock.calls).toEqual([["visit"], ["setup_started"]]);
    expect(JSON.stringify(client.emit.mock.calls)).not.toContain(privateCanary);
  });
});
