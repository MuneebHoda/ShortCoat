import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import App from "../../src/App";
import { mockConfig } from "../../src/config/mock";
import { createSetupClient } from "../../src/setup/api";
import { createStartClient } from "../../src/interview/api";
import { createInterviewController } from "../../src/interview/controller";
import { FakeInterviewTransport, startResponse } from "../fixtures/interview";
import type {
  StartRequest,
  StartResponse,
  TypedInput,
} from "../../src/interview/protocol";
import type { PilotClient } from "../../src/access/api";

export const demoMarker = "SHORTCOAT_SETUP_DEVELOPMENT_DEMO";
import { setupId, sampleStatement, syntheticReview } from "../fixtures/setup";
let hasProfile = false;
let owned = false;
let currentId = setupId;
let removed = new Set<string>();
function review() {
  return { ...syntheticReview([...removed], hasProfile), setupId: currentId };
}
const demoFetch: typeof fetch = async (input, init) => {
  if (init?.signal?.aborted) throw new DOMException("Cancelled", "AbortError");
  const path = String(input);
  const json =
    typeof init?.body === "string"
      ? (JSON.parse(init.body) as Record<string, unknown>)
      : {};
  if (path === "/api/cv/parse") {
    currentId = crypto.randomUUID();
    owned = true;
    removed = new Set();
    hasProfile =
      typeof json.personalStatementText === "string" ||
      init?.body instanceof FormData;
    return Response.json(review());
  }
  if (path === "/api/cv/discard") {
    if (json.setupId === currentId) owned = false;
    return new Response(null, { status: 204 });
  }
  if (path === "/api/cv/review" || path === "/api/cv/remove") {
    if (!owned || json.setupId !== currentId)
      return Response.json({ code: "not_found" }, { status: 404 });
    if (path.endsWith("remove") && Array.isArray(json.factIds))
      for (const id of json.factIds)
        if (typeof id === "string") removed.add(id);
    return Response.json(review());
  }
  if (path === "/api/interview/start") {
    if (!owned || json.setupId !== currentId)
      return Response.json({}, { status: 503 });
    owned = false;
    return Response.json(startResponse);
  }
  throw new Error("Synthetic demo blocked an unexpected request.");
};
// The isolated entry never forwards a request to a real endpoint or provider.
window.fetch = demoFetch;
class DemoTransport extends FakeInterviewTransport {
  private timer: ReturnType<typeof setInterval> | undefined;
  private replyTimer: ReturnType<typeof setTimeout> | undefined;
  async connect(response: StartResponse) {
    await super.connect(response);
    this.caption(
      "Demo interviewer: introduce your fictional applicant. These captions are simulated; no speech is recorded.",
    );
    this.timer = setInterval(() => {
      if (!this.state.paused && this.state.phase !== "ended")
        this.status({ elapsedSec: this.state.elapsedSec + 1 });
      else if (this.state.phase !== "ended") this.status();
    }, 1000);
  }
  async sendTyped(input: TypedInput) {
    await super.sendTyped(input);
    this.replyTimer = setTimeout(() => {
      if (this.disposed) return;
      this.caption(input.text, "student", undefined, true);
      this.caption(
        "Demo interviewer: thank you. Use Pause, Mute or End to explore the controls. This is a fixed demonstration response.",
      );
      this.status({ revision: this.state.revision + 1 });
    }, 0);
  }
  async dispose() {
    clearInterval(this.timer);
    clearTimeout(this.replyTimer);
    await super.dispose();
  }
}
let signedIn = true;
const pilot: PilotClient = {
  async current() {
    return signedIn ? { authenticated: true, isAdmin: false } : null;
  },
  async login() {
    signedIn = true;
    return { authenticated: true, isAdmin: false };
  },
  async logout() {
    signedIn = false;
    owned = false;
    removed.clear();
  },
  async allowance() {
    return { canStart: true, reason: null, nextFreeAt: null, hasGrant: false };
  },
};
const config = {
  ...mockConfig,
  appName: "ShortCoat",
  specialties: mockConfig.specialties.map((item) => ({
    ...item,
    status:
      item.id === "internal-medicine"
        ? ("active" as const)
        : ("coming_soon" as const),
  })),
};
function interviewFactory(request: StartRequest) {
  return createInterviewController({
    startClient: createStartClient(request),
    transportFactory: () => new DemoTransport(),
  });
}
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <App
        configClient={{
          kind: "development-mock",
          async load() {
            return config;
          },
        }}
        pilotClient={pilot}
        developmentJourney={{
          client: createSetupClient(demoFetch),
          interviewFactory,
          sampleStatement,
        }}
      />
    </BrowserRouter>
  </StrictMode>,
);
