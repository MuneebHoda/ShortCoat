import { afterEach, describe, expect, it, vi } from "vitest";

import {
  PilotError,
  type Allowance,
  type PilotClient,
  type PilotSession,
} from "./api";
import { createPilotController, nextPilotPath } from "./controller";

const session: PilotSession = { authenticated: true, isAdmin: false };
const eligible: Allowance = {
  canStart: true,
  reason: null,
  nextFreeAt: null,
  hasGrant: false,
};
const used: Allowance = {
  canStart: false,
  reason: "allowance_unavailable",
  nextFreeAt: "2026-12-01T12:00:00Z",
  hasGrant: false,
};

function fakeClient() {
  return {
    current: vi.fn<PilotClient["current"]>().mockResolvedValue(null),
    login: vi.fn<PilotClient["login"]>().mockResolvedValue(session),
    logout: vi.fn<PilotClient["logout"]>().mockResolvedValue(undefined),
    allowance: vi.fn<PilotClient["allowance"]>().mockResolvedValue(eligible),
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}

const controllers: ReturnType<typeof createPilotController>[] = [];
function create(client: PilotClient) {
  const controller = createPilotController(client);
  controllers.push(controller);
  return controller;
}

afterEach(() => {
  for (const controller of controllers.splice(0)) controller.dispose();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

async function anonymous(client = fakeClient()) {
  const controller = create(client);
  await controller.restore();
  return { client, controller };
}

async function signedIn(client = fakeClient()) {
  client.current.mockResolvedValue(session);
  const controller = create(client);
  await controller.restore();
  return { client, controller };
}

describe("pilot session ownership", () => {
  it("preserves the practice lifecycle on a valid focus recheck", async () => {
    const { controller } = await signedIn();
    const lifecycle = controller.snapshot().lifecycle;
    await controller.restore();
    expect(controller.snapshot()).toMatchObject({
      phase: "signed-in",
      session,
      allowance: eligible,
      lifecycle,
    });
  });

  it("starts unverified and restores an anonymous session without reading allowance", async () => {
    const client = fakeClient();
    const controller = create(client);
    expect(controller.snapshot()).toMatchObject({
      phase: "checking",
      session: null,
      allowance: null,
      allowancePhase: "idle",
    });
    await controller.restore();
    expect(controller.snapshot()).toMatchObject({
      phase: "anonymous",
      session: null,
      allowance: null,
    });
    expect(client.current).toHaveBeenCalledTimes(1);
    expect(client.allowance).not.toHaveBeenCalled();
  });

  it("never reads a student's allowance for a signed-in administrator, including refreshes and focus checks", async () => {
    const { client, controller } = await anonymous();
    const staff = { authenticated: true, isAdmin: true } as const;
    client.login.mockResolvedValue(staff);
    client.current.mockResolvedValue(staff);
    await controller.login("staff@example.invalid", "TEST-CODE");
    const lifecycle = controller.snapshot().lifecycle;
    await controller.refreshAllowance();
    await controller.restore();
    expect(controller.snapshot()).toMatchObject({
      phase: "signed-in",
      session: staff,
      allowance: null,
      allowancePhase: "idle",
      allowanceError: null,
      lifecycle,
    });
    expect(client.allowance).not.toHaveBeenCalled();
  });

  it("drops a pending student allowance and changes lifecycle atomically on promotion", async () => {
    const { client, controller } = await signedIn();
    const lifecycle = controller.snapshot().lifecycle;
    const pending = deferred<Allowance>();
    client.allowance.mockReturnValueOnce(pending.promise);
    const refresh = controller.refreshAllowance();
    const signal = client.allowance.mock.calls.at(-1)?.[0];
    const staff = { authenticated: true, isAdmin: true } as const;
    client.current.mockResolvedValue(staff);
    const observed: ReturnType<typeof controller.snapshot>[] = [];
    controller.subscribe(() => observed.push(controller.snapshot()));
    await controller.restore();
    expect(signal?.aborted).toBe(true);
    pending.resolve(eligible);
    await refresh;
    expect(
      observed
        .filter((value) => value.session?.isAdmin)
        .every(
          (value) =>
            value.allowance === null &&
            value.allowancePhase === "idle" &&
            value.lifecycle > lifecycle,
        ),
    ).toBe(true);
    expect(controller.snapshot().session).toEqual(staff);
    expect(client.allowance).toHaveBeenCalledTimes(2);
  });

  it("restores the cookie-backed session then reads server allowance", async () => {
    const { client, controller } = await signedIn();
    expect(controller.snapshot()).toMatchObject({
      phase: "signed-in",
      session,
      allowance: eligible,
      allowancePhase: "ready",
      error: null,
    });
    expect(client.current).toHaveBeenCalledTimes(1);
    expect(client.allowance).toHaveBeenCalledTimes(1);
    expect(client.login).not.toHaveBeenCalled();
  });

  it("signs in and keeps credentials out of snapshots and subscriptions", async () => {
    const { client, controller } = await anonymous();
    const observed: string[] = [];
    controller.subscribe(() =>
      observed.push(JSON.stringify(controller.snapshot())),
    );
    await controller.login("synthetic-applicant@example.test", "ABCD-EFGH");
    expect(client.login).toHaveBeenCalledTimes(1);
    expect(client.login.mock.calls[0].slice(0, 2)).toEqual([
      "synthetic-applicant@example.test",
      "ABCD-EFGH",
    ]);
    expect(controller.snapshot()).toMatchObject({
      phase: "signed-in",
      session,
      allowance: eligible,
      allowancePhase: "ready",
    });
    expect(observed.length).toBeGreaterThan(0);
    expect(observed.join(" ")).not.toContain("synthetic-applicant");
    expect(observed.join(" ")).not.toContain("ABCD-EFGH");
  });

  it.each(["invalid_credentials", "rate_limited", "forbidden"] as const)(
    "shows the fixed %s outcome without fetching allowance",
    async (code) => {
      const { client, controller } = await anonymous();
      client.login.mockRejectedValue(new PilotError(code));
      await controller.login("synthetic-applicant@example.test", "ABCD-EFGH");
      expect(controller.snapshot()).toMatchObject({
        phase: "anonymous",
        session: null,
        allowance: null,
        error: code,
      });
      expect(client.allowance).not.toHaveBeenCalled();
    },
  );

  it("reports a fixed restore failure without retaining raw exception details", async () => {
    const client = fakeClient();
    client.current.mockRejectedValue(
      new Error("SYNTHETIC_PRIVATE_TRANSPORT_DETAIL"),
    );
    const controller = create(client);
    await controller.restore();
    expect(controller.snapshot()).toMatchObject({
      phase: "unavailable",
      session: null,
      allowance: null,
    });
    expect(controller.snapshot().error).not.toBeNull();
    expect(JSON.stringify(controller.snapshot())).not.toContain(
      "SYNTHETIC_PRIVATE_TRANSPORT_DETAIL",
    );
    expect(client.allowance).not.toHaveBeenCalled();
  });

  it("clears a previously restored session when verification expires", async () => {
    const { client, controller } = await signedIn();
    const lifecycle = controller.snapshot().lifecycle;
    client.current.mockResolvedValue(null);
    await controller.restore();
    expect(controller.snapshot()).toMatchObject({
      phase: "anonymous",
      session: null,
      allowance: null,
      notice: "expired",
    });
    expect(controller.snapshot().lifecycle).toBeGreaterThan(lifecycle);
  });

  it("clears local state immediately at logout, before the server answers", async () => {
    const { client, controller } = await signedIn();
    const result = deferred<void>();
    client.logout.mockReturnValue(result.promise);
    const lifecycle = controller.snapshot().lifecycle;
    const pending = controller.logout();
    expect(controller.snapshot()).toMatchObject({
      phase: "signing-out",
      session: null,
      allowance: null,
      allowancePhase: "idle",
    });
    expect(controller.snapshot().lifecycle).toBeGreaterThan(lifecycle);
    result.resolve(undefined);
    await pending;
    expect(controller.snapshot()).toMatchObject({
      phase: "anonymous",
      notice: "signed-out",
      session: null,
      allowance: null,
    });
    expect(client.logout).toHaveBeenCalledTimes(1);
  });

  it.each(["unavailable", "network"] as const)(
    "keeps local cleanup but does not claim confirmed logout on %s",
    async (code) => {
      const { client, controller } = await signedIn();
      client.logout.mockRejectedValue(new PilotError(code));
      await controller.logout();
      expect(controller.snapshot()).toMatchObject({
        phase: "anonymous",
        session: null,
        allowance: null,
        notice: "logout-unconfirmed",
      });
      expect(controller.snapshot().error).not.toBeNull();
    },
  );

  it("supports retrying unconfirmed logout without recovering private UI state", async () => {
    const { client, controller } = await signedIn();
    client.logout
      .mockRejectedValueOnce(new PilotError("unavailable"))
      .mockResolvedValueOnce(undefined);
    await controller.logout();
    expect(controller.snapshot().notice).toBe("logout-unconfirmed");
    await controller.logout();
    expect(client.logout).toHaveBeenCalledTimes(2);
    expect(controller.snapshot()).toMatchObject({
      phase: "anonymous",
      notice: "signed-out",
      session: null,
      allowance: null,
    });
  });

  it("unsubscribes listeners without removing the session or contacting a service", async () => {
    const { client, controller } = await anonymous();
    const listener = vi.fn();
    const unsubscribe = controller.subscribe(listener);
    unsubscribe();
    await controller.login("synthetic-applicant@example.test", "ABCD-EFGH");
    expect(listener).not.toHaveBeenCalled();
    expect(controller.snapshot().session).toEqual(session);
    expect(client.logout).not.toHaveBeenCalled();
  });
});

describe("server-authoritative allowance and privacy hold", () => {
  it.each(["active_interview", "capacity_unavailable"] as const)(
    "keeps %s distinct from a consumed allowance",
    async (reason) => {
      const client = fakeClient();
      const allowance: Allowance = { ...eligible, canStart: false, reason };
      client.allowance.mockResolvedValue(allowance);
      const { controller } = await signedIn(client);
      expect(controller.snapshot()).toMatchObject({
        phase: "signed-in",
        allowance,
        allowancePhase: "ready",
      });
      expect(nextPilotPath(allowance)).toBe("/privacy");
    },
  );

  it("routes only exhausted allowance toward Coming Soon", async () => {
    const client = fakeClient();
    client.allowance.mockResolvedValue(used);
    const { controller } = await signedIn(client);
    expect(controller.snapshot().allowance).toEqual(used);
    expect(nextPilotPath(used)).toBe("/coming-soon");
    expect(nextPilotPath(eligible)).toBe("/privacy");
  });

  it("does not recompute eligibility from a future next-free timestamp or grant", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-11-01T00:00:00Z"));
    const granted: Allowance = {
      ...eligible,
      hasGrant: true,
      nextFreeAt: "2026-12-01T12:00:00Z",
    };
    const client = fakeClient();
    client.allowance.mockResolvedValue(granted);
    const { controller } = await signedIn(client);
    expect(controller.snapshot().allowance).toEqual(granted);
    expect(nextPilotPath(granted)).toBe("/privacy");
    vi.setSystemTime(new Date("2027-01-01T00:00:00Z"));
    expect(nextPilotPath(used)).toBe("/coming-soon");
    expect(client.allowance).toHaveBeenCalledTimes(1);
  });

  it("retains the authenticated session on an allowance network error and can retry", async () => {
    const client = fakeClient();
    client.allowance
      .mockRejectedValueOnce(new PilotError("network"))
      .mockResolvedValueOnce(eligible);
    const { controller } = await signedIn(client);
    expect(controller.snapshot()).toMatchObject({
      phase: "signed-in",
      session,
      allowance: null,
      allowancePhase: "error",
      allowanceError: "network",
    });
    await controller.refreshAllowance();
    expect(controller.snapshot()).toMatchObject({
      session,
      allowance: eligible,
      allowancePhase: "ready",
      allowanceError: null,
    });
    expect(client.allowance).toHaveBeenCalledTimes(2);
  });

  it("expires the whole client session when the allowance endpoint rejects it", async () => {
    const { client, controller } = await signedIn();
    const lifecycle = controller.snapshot().lifecycle;
    client.allowance.mockRejectedValue(new PilotError("unauthorized"));
    await controller.refreshAllowance();
    expect(controller.snapshot()).toMatchObject({
      phase: "anonymous",
      session: null,
      allowance: null,
      notice: "expired",
    });
    expect(controller.snapshot().lifecycle).toBeGreaterThan(lifecycle);
  });

  it("does not request authenticated allowance while anonymous", async () => {
    const { client, controller } = await anonymous();
    await controller.refreshAllowance();
    expect(client.allowance).not.toHaveBeenCalled();
  });
});

describe("bounded requests and superseded responses", () => {
  it("does not dispatch another credential request while a sign-in is pending", async () => {
    const { client, controller } = await anonymous();
    const result = deferred<PilotSession>();
    client.login.mockReturnValue(result.promise);
    const first = controller.login("synthetic-first@example.test", "ABCD-EFGH");
    const duplicate = controller.login(
      "synthetic-second@example.test",
      "JKLM-NPQR",
    );
    expect(client.login).toHaveBeenCalledTimes(1);
    result.resolve(session);
    await Promise.all([first, duplicate]);
    expect(controller.snapshot().session).toEqual(session);
    expect(client.allowance).toHaveBeenCalledTimes(1);
  });

  it("cannot restore a session after logout has superseded its response", async () => {
    const client = fakeClient();
    const result = deferred<PilotSession | null>();
    client.current.mockReturnValue(result.promise);
    const controller = create(client);
    const pending = controller.restore();
    const signal = client.current.mock.calls[0][0];
    await controller.logout();
    expect(signal?.aborted).toBe(true);
    result.resolve(session);
    await pending;
    expect(controller.snapshot()).toMatchObject({
      phase: "anonymous",
      session: null,
      allowance: null,
      notice: "signed-out",
    });
    expect(client.allowance).not.toHaveBeenCalled();
  });

  it("orders logout after an in-flight sign-in settles without adopting its late session", async () => {
    const { client, controller } = await anonymous();
    const result = deferred<PilotSession>();
    client.login.mockReturnValue(result.promise);
    const pending = controller.login(
      "synthetic-applicant@example.test",
      "ABCD-EFGH",
    );
    const signal = client.login.mock.calls[0][2];
    const signingOut = controller.logout();
    expect(controller.snapshot()).toMatchObject({
      phase: "signing-out",
      session: null,
      allowance: null,
    });
    expect(client.logout).not.toHaveBeenCalled();
    expect(signal?.aborted).toBe(false);
    result.resolve(session);
    await Promise.all([pending, signingOut]);
    expect(client.logout).toHaveBeenCalledTimes(1);
    expect(controller.snapshot()).toMatchObject({
      phase: "anonymous",
      session: null,
      allowance: null,
    });
    expect(client.allowance).not.toHaveBeenCalled();
  });

  it("ignores a late allowance response after logout without reusing the snapshot", async () => {
    const { client, controller } = await signedIn();
    const result = deferred<Allowance>();
    client.allowance.mockReturnValue(result.promise);
    const pending = controller.refreshAllowance();
    const signal = client.allowance.mock.calls.at(-1)?.[0];
    await controller.logout();
    const snapshot = controller.snapshot();
    result.resolve(used);
    await pending;
    expect(signal?.aborted).toBe(true);
    expect(controller.snapshot()).toEqual(snapshot);
    expect(controller.snapshot().allowance).toBeNull();
  });

  it("bounds a stalled sign-in at 15 seconds without retrying credentials", async () => {
    vi.useFakeTimers();
    const { client, controller } = await anonymous();
    client.login.mockImplementation(
      (_email, _code, signal) =>
        new Promise((_resolve, reject) => {
          signal?.addEventListener("abort", () =>
            reject(new DOMException("Cancelled", "AbortError")),
          );
        }),
    );
    const pending = controller.login(
      "synthetic-applicant@example.test",
      "ABCD-EFGH",
    );
    await vi.advanceTimersByTimeAsync(14_999);
    expect(controller.snapshot().phase).toBe("signing-in");
    expect(client.login.mock.calls[0][2]?.aborted).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    await pending;
    expect(client.login.mock.calls[0][2]?.aborted).toBe(true);
    expect(controller.snapshot()).toMatchObject({
      phase: "anonymous",
      session: null,
      allowance: null,
    });
    expect(controller.snapshot().error).not.toBeNull();
    expect(client.login).toHaveBeenCalledTimes(1);
  });

  it("uses one overall restore budget for session and allowance requests", async () => {
    vi.useFakeTimers();
    const client = fakeClient();
    const result = deferred<PilotSession | null>();
    client.current.mockReturnValue(result.promise);
    client.allowance.mockImplementation(
      (signal) =>
        new Promise((_resolve, reject) => {
          signal?.addEventListener("abort", () =>
            reject(new DOMException("Cancelled", "AbortError")),
          );
        }),
    );
    const controller = create(client);
    const pending = controller.restore();
    await vi.advanceTimersByTimeAsync(14_000);
    result.resolve(session);
    await vi.advanceTimersByTimeAsync(0);
    expect(controller.snapshot().allowancePhase).toBe("loading");
    await vi.advanceTimersByTimeAsync(999);
    expect(client.allowance.mock.calls[0][0]?.aborted).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    await pending;
    expect(client.allowance.mock.calls[0][0]?.aborted).toBe(true);
    expect(controller.snapshot()).toMatchObject({
      phase: "signed-in",
      session,
      allowance: null,
      allowancePhase: "error",
    });
    expect(client.current).toHaveBeenCalledTimes(1);
    expect(client.allowance).toHaveBeenCalledTimes(1);
  });

  it("bounds a stalled logout and preserves the unconfirmed-revocation outcome", async () => {
    vi.useFakeTimers();
    const { client, controller } = await signedIn();
    client.logout.mockImplementation(
      (signal) =>
        new Promise((_resolve, reject) => {
          signal?.addEventListener("abort", () =>
            reject(new DOMException("Cancelled", "AbortError")),
          );
        }),
    );
    const pending = controller.logout();
    await vi.advanceTimersByTimeAsync(14_999);
    expect(controller.snapshot().phase).toBe("signing-out");
    expect(client.logout.mock.calls[0][0]?.aborted).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    await pending;
    expect(client.logout.mock.calls[0][0]?.aborted).toBe(true);
    expect(controller.snapshot()).toMatchObject({
      phase: "anonymous",
      session: null,
      allowance: null,
      notice: "logout-unconfirmed",
    });
    expect(client.logout).toHaveBeenCalledTimes(1);
  });

  it("disposes in-flight work and never emits a late session update", async () => {
    const client = fakeClient();
    const result = deferred<PilotSession | null>();
    client.current.mockReturnValue(result.promise);
    const controller = create(client);
    const listener = vi.fn();
    controller.subscribe(listener);
    const pending = controller.restore();
    controller.dispose();
    const callsAfterDispose = listener.mock.calls.length;
    expect(client.current.mock.calls[0][0]?.aborted).toBe(true);
    result.resolve(session);
    await pending;
    expect(listener).toHaveBeenCalledTimes(callsAfterDispose);
    expect(controller.snapshot().session).toBeNull();
    expect(client.allowance).not.toHaveBeenCalled();
  });

  it("does not log transport details or credential inputs during failures", async () => {
    const logs = ["log", "info", "debug", "warn", "error"].map((method) =>
      vi.spyOn(console, method as "log").mockImplementation(() => undefined),
    );
    const { client, controller } = await anonymous();
    client.login.mockRejectedValue(new Error("SYNTHETIC_PRIVATE_SIGNIN_BODY"));
    await controller.login("synthetic-applicant@example.test", "ABCD-EFGH");
    expect(JSON.stringify(controller.snapshot())).not.toMatch(
      /SYNTHETIC_PRIVATE_SIGNIN_BODY|synthetic-applicant|ABCD-EFGH/,
    );
    for (const log of logs) expect(log).not.toHaveBeenCalled();
  });

  it("sanitizes a synchronously thrown client failure without leaking credentials", async () => {
    const { client, controller } = await anonymous();
    client.login.mockImplementation(() => {
      throw new Error("SYNTHETIC_PRIVATE_SYNC_SIGNIN_BODY");
    });
    await expect(
      controller.login("synthetic-applicant@example.test", "ABCD-EFGH"),
    ).resolves.toBeUndefined();
    expect(controller.snapshot()).toMatchObject({
      phase: "anonymous",
      session: null,
      allowance: null,
      error: "network",
    });
    expect(JSON.stringify(controller.snapshot())).not.toMatch(
      /SYNTHETIC_PRIVATE_SYNC_SIGNIN_BODY|synthetic-applicant|ABCD-EFGH/,
    );
  });
});
