import type { BrowserContext, Request, Route } from "@playwright/test";

import type { Allowance } from "../../src/access/api";
import type { PublicConfig } from "../../src/config/client";
import {
  parseStartRequest,
  type StartResponse,
} from "../../src/interview/protocol";
import { SYNTHETIC_LIVEKIT_URL } from "../browser/e2e-room";
import { syntheticReview } from "./setup";

/**
 * Disposable synthetic stand-in for the web API (#47). It runs in the
 * Playwright process, so its state survives page reloads and is shared by every
 * page in a browser context, like a server. It implements only the documented
 * browser contracts the real clients call, binds setups to the issuing session,
 * and records request metadata (path, method, top-level keys and identifiers),
 * never request content. Unknown requests are aborted and reported.
 */
export const ORIGIN = "http://127.0.0.1:18728";
const SESSION_COOKIE = "shortcoat_e2e_session";

export const configuration: PublicConfig = {
  appName: "ShortCoat",
  personaName: "Dr. Morgan",
  specialties: [
    { id: "internal-medicine", name: "Internal Medicine", status: "active" },
    { id: "general-surgery", name: "General Surgery", status: "coming_soon" },
    { id: "pediatrics", name: "Pediatrics", status: "coming_soon" },
  ],
  styles: [
    { id: "traditional", name: "Traditional" },
    { id: "behavioral", name: "Behavioral" },
    { id: "situational_ethics", name: "Situational/Ethics" },
  ],
  targetMinutesOptions: [15, 30],
  features: {
    mockMode: false,
    eyeTrackingEnabled: false,
    showDomainScores: false,
    showWeightedAverage: false,
    showGlobalRating: false,
  },
};

export const eligible: Allowance = {
  canStart: true,
  reason: null,
  nextFreeAt: null,
  hasGrant: false,
};
export const exhausted: Allowance = {
  canStart: false,
  reason: "allowance_unavailable",
  nextFreeAt: "2026-12-05T12:00:00Z",
  hasGrant: false,
};

export type SyntheticUser = Readonly<{
  label: string;
  email: string;
  code: string;
  allowance: Allowance;
}>;

export type ApiCall = Readonly<{
  user: string | null;
  method: string;
  path: string;
  status: number;
  keys: readonly string[];
  setupId: string | null;
}>;

type Setup = { owner: string; removed: Set<string>; hasProfile: boolean };

const uuid =
  /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

export class SyntheticApi {
  readonly calls: ApiCall[] = [];
  readonly unexpected: string[] = [];
  readonly events: {
    user: string | null;
    type: string;
    interviewId: string | null;
  }[] = [];
  readonly interviews: { id: string; user: string; setupId: string | null }[] =
    [];
  readonly surveys: { user: string; context: string; keys: string[] }[] = [];
  /** Privacy notice acknowledgements (#114): account and body keys only. */
  readonly acknowledgements: { user: string; keys: string[] }[] = [];
  /** Coming-soon taps (#114): the props each tap carried, verbatim. */
  readonly taps: { user: string | null; props: unknown }[] = [];
  /** Paths whose request bodies contained a registered private marker. */
  readonly leaks: { marker: string; path: string }[] = [];
  busy = false;
  private readonly users: readonly SyntheticUser[];
  private readonly sessions = new Map<string, SyntheticUser>();
  private readonly setups = new Map<string, Setup>();
  private readonly surveyed = new Set<string>();
  // Server-owned, per account: survives sign-out and reload like the real table.
  private readonly acknowledged = new Set<string>();
  private readonly markers: readonly string[];

  constructor(
    users: readonly SyntheticUser[],
    privateMarkers: readonly string[],
  ) {
    this.users = users;
    this.markers = privateMarkers;
  }

  async install(context: BrowserContext) {
    await context.route(`${ORIGIN}/api/**`, (route) =>
      this.handle(route, context),
    );
  }

  /** Seeds a valid session, as a successful pilot-code sign-in would. */
  async seedSession(context: BrowserContext, user: SyntheticUser) {
    const token = crypto.randomUUID();
    this.sessions.set(token, user);
    await context.addCookies([
      {
        name: SESSION_COOKIE,
        value: token,
        url: ORIGIN,
        httpOnly: true,
        sameSite: "Strict",
      },
    ]);
  }

  setupIdsFor(label: string): string[] {
    return [
      ...new Set(
        this.calls
          .filter((call) => call.user === label && call.setupId)
          .map((call) => call.setupId!),
      ),
    ];
  }

  startsFor(label: string): ApiCall[] {
    return this.calls.filter(
      (call) => call.user === label && call.path === "/api/interview/start",
    );
  }

  private async session(
    request: Request,
  ): Promise<[string, SyntheticUser] | null> {
    const cookie = (await request.headerValue("cookie")) ?? "";
    const token = cookie
      .split(";")
      .map((part) => part.trim().split("="))
      .find(([name]) => name === SESSION_COOKIE)?.[1];
    const user = token ? this.sessions.get(token) : undefined;
    return token && user ? [token, user] : null;
  }

  private async handle(route: Route, context: BrowserContext) {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method();
    const raw = request.postData() ?? "";
    for (const marker of this.markers)
      if (raw.includes(marker) && path !== "/api/cv/parse")
        this.leaks.push({ marker, path });
    let body: Record<string, unknown> = {};
    try {
      const parsed: unknown = raw ? JSON.parse(raw) : {};
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed))
        body = parsed as Record<string, unknown>;
    } catch {
      body = {};
    }
    const current = await this.session(request);
    const user = current?.[1] ?? null;
    const reply = async (status: number, json?: unknown) => {
      this.calls.push({
        user: user?.label ?? null,
        method,
        path,
        status,
        keys: Object.keys(body).sort(),
        setupId:
          typeof body.setupId === "string" && uuid.test(body.setupId)
            ? body.setupId
            : null,
      });
      // A superseded request may already have been aborted by its controller.
      await route
        .fulfill(
          json === undefined
            ? { status, body: "" }
            : { status, json, headers: { "Cache-Control": "no-store" } },
        )
        .catch(() => undefined);
    };
    const unauthorized = () =>
      reply(401, { code: "unauthorized", message: "Sign in is required." });

    if (path === "/api/config" && method === "GET")
      return reply(200, configuration);
    if (path === "/api/auth/me" && method === "GET")
      return user
        ? reply(200, { authenticated: true, isAdmin: false })
        : unauthorized();
    if (path === "/api/auth/code" && method === "POST") {
      const match = this.users.find(
        (item) => item.email === body.email && item.code === body.code,
      );
      if (!match)
        return reply(401, {
          code: "invalid_credentials",
          message: "That email and code don't match an invited account.",
        });
      await this.seedSession(context, match);
      return reply(200, { authenticated: true, isAdmin: false });
    }
    if (path === "/api/auth/logout" && method === "POST") {
      if (current) {
        this.sessions.delete(current[0]);
        for (const [id, setup] of this.setups)
          if (setup.owner === current[0]) this.setups.delete(id);
      }
      await context.clearCookies({ name: SESSION_COOKIE });
      return reply(200, { authenticated: false, isAdmin: false });
    }
    if (path === "/api/allowance" && method === "GET") {
      if (!user) return unauthorized();
      return reply(
        200,
        this.busy
          ? { ...eligible, canStart: false, reason: "capacity_unavailable" }
          : user.allowance,
      );
    }
    if (path === "/api/privacy" && method === "GET") {
      if (!user) return unauthorized();
      return reply(200, {
        schemaVersion: 1,
        noticeVersion: 1,
        acknowledged: this.acknowledged.has(user.label),
      });
    }
    if (path === "/api/privacy/acknowledge" && method === "POST") {
      if (!user) return unauthorized();
      if (
        Object.keys(body).sort().join() !== "noticeVersion,schemaVersion" ||
        body.schemaVersion !== 1 ||
        body.noticeVersion !== 1
      )
        return reply(400, { code: "invalid_request", message: "Invalid." });
      this.acknowledged.add(user.label);
      this.acknowledgements.push({
        user: user.label,
        keys: Object.keys(body).sort(),
      });
      return reply(200, {
        schemaVersion: 1,
        noticeVersion: 1,
        acknowledged: true,
      });
    }
    if (path === "/api/events" && method === "POST") {
      if (body.type === "coming_soon_specialty_tapped")
        this.taps.push({ user: user?.label ?? null, props: body.props });
      this.events.push({
        user: user?.label ?? null,
        type: String(body.type),
        interviewId:
          typeof body.interviewId === "string" ? body.interviewId : null,
      });
      return reply(200, { schemaVersion: 1, code: "accepted" });
    }
    if (path.startsWith("/api/cv/") && method === "POST") {
      if (!current) return unauthorized();
      const [token] = current;
      if (path === "/api/cv/parse") {
        const id = crypto.randomUUID();
        this.setups.set(id, {
          owner: token,
          removed: new Set(),
          hasProfile: typeof body.personalStatementText === "string",
        });
        const setup = this.setups.get(id)!;
        return reply(200, {
          ...syntheticReview([], setup.hasProfile),
          setupId: id,
        });
      }
      const id = String(body.setupId);
      const setup = this.setups.get(id);
      // Another session's or a consumed setup is indistinguishable from absent.
      if (!setup || setup.owner !== token)
        return reply(404, { code: "not_found", message: "Not found." });
      if (path === "/api/cv/discard") {
        this.setups.delete(id);
        return reply(204);
      }
      if (path === "/api/cv/remove" && Array.isArray(body.factIds))
        for (const fact of body.factIds)
          if (typeof fact === "string") setup.removed.add(fact);
      if (path === "/api/cv/review" || path === "/api/cv/remove")
        return reply(200, {
          ...syntheticReview([...setup.removed], setup.hasProfile),
          setupId: id,
        });
    }
    if (path === "/api/interview/start" && method === "POST") {
      if (!current) return unauthorized();
      if (this.busy)
        return reply(503, {
          schemaVersion: 1,
          code: "unavailable",
          message: "Interview service is not available yet.",
        });
      let start;
      try {
        start = parseStartRequest(body);
      } catch {
        return reply(400, { code: "invalid_request", message: "Invalid." });
      }
      const active = configuration.specialties.find(
        (item) => item.id === start.specialty && item.status === "active",
      );
      const setup = start.setupId ? this.setups.get(start.setupId) : undefined;
      if (!active || (start.setupId && setup?.owner !== current[0]))
        return reply(400, { code: "invalid_request", message: "Invalid." });
      // A reviewed setup is single-use: it is consumed by the first start.
      if (start.setupId) this.setups.delete(start.setupId);
      const id = crypto.randomUUID();
      this.interviews.push({
        id,
        user: current[1].label,
        setupId: start.setupId,
      });
      const response: StartResponse = {
        schemaVersion: 1,
        livekitUrl: SYNTHETIC_LIVEKIT_URL,
        participantToken: "synthetic-participant-grant",
        interviewId: id,
        hardStopAt: new Date(Date.now() + 30 * 60_000).toISOString(),
        studentIdentity: `student-${id}`,
        agentIdentity: `agent-${id}`,
      };
      return reply(200, response);
    }
    if (path === "/api/survey") {
      if (!user) return unauthorized();
      const context = url.searchParams.get("context") ?? body.context;
      if (context !== "coming_soon")
        return reply(400, { schemaVersion: 1, code: "invalid_request" });
      const nextEligibleAt = "2026-12-11T12:00:00Z";
      if (method === "GET")
        return reply(200, {
          schemaVersion: 1,
          canSubmit: !this.surveyed.has(user.label),
          nextEligibleAt: this.surveyed.has(user.label) ? nextEligibleAt : null,
        });
      if (method === "POST") {
        if (this.surveyed.has(user.label))
          return reply(429, {
            schemaVersion: 1,
            code: "window_limited",
            nextEligibleAt,
          });
        this.surveyed.add(user.label);
        this.surveys.push({
          user: user.label,
          context,
          keys: Object.keys(body).sort(),
        });
        return reply(200, {
          schemaVersion: 1,
          code: "accepted",
          nextEligibleAt,
        });
      }
    }
    this.unexpected.push(`${method} ${path}`);
    await route.abort("blockedbyclient").catch(() => undefined);
  }
}
