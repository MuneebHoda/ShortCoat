import {
  PilotError,
  type Allowance,
  type PilotClient,
  type PilotErrorCode,
  type PilotSession,
} from "./api";

export type PilotSnapshot = Readonly<{
  phase:
    | "checking"
    | "anonymous"
    | "signing-in"
    | "signed-in"
    | "signing-out"
    | "unavailable";
  session: PilotSession | null;
  allowance: Allowance | null;
  allowancePhase: "idle" | "loading" | "ready" | "error";
  error: PilotErrorCode | null;
  allowanceError: PilotErrorCode | null;
  notice: "expired" | "signed-out" | "logout-unconfirmed" | null;
  lifecycle: number;
}>;

export interface PilotController {
  snapshot(): PilotSnapshot;
  subscribe(listener: () => void): () => void;
  restore(loadAllowance?: boolean): Promise<void>;
  login(email: string, code: string, loadAllowance?: boolean): Promise<void>;
  refreshAllowance(): Promise<void>;
  logout(): Promise<void>;
  dispose(): void;
}

// Eligibility is server-owned. Setup waits for the privacy notice acknowledgement (#114).
export function nextPilotPath(
  allowance: Allowance,
): "/privacy" | "/coming-soon" {
  return allowance.reason === "allowance_unavailable"
    ? "/coming-soon"
    : "/privacy";
}

const REQUEST_MS = 15_000;
type Task = {
  kind: "restore" | "login" | "allowance" | "logout";
  controller: AbortController;
  timer: ReturnType<typeof setTimeout>;
};

export function createPilotController(client: PilotClient): PilotController {
  let state: PilotSnapshot = Object.freeze({
    phase: "checking",
    session: null,
    allowance: null,
    allowancePhase: "idle",
    error: null,
    allowanceError: null,
    notice: null,
    lifecycle: 0,
  });
  const listeners = new Set<() => void>();
  const tasks = new Set<Task>();
  let active: Task | null = null;
  let disposed = false;
  let loginInFlight: Promise<PilotSession> | null = null;

  function update(change: Partial<PilotSnapshot>) {
    if (disposed) return;
    state = Object.freeze({ ...state, ...change });
    for (const listener of listeners) listener();
  }

  function begin(kind: Task["kind"]): Task {
    active?.controller.abort();
    const controller = new AbortController();
    const task: Task = {
      kind,
      controller,
      timer: setTimeout(() => controller.abort(), REQUEST_MS),
    };
    tasks.add(task);
    active = task;
    return task;
  }

  function owns(task: Task) {
    return !disposed && active === task;
  }
  function finish(task: Task) {
    clearTimeout(task.timer);
    tasks.delete(task);
    if (active === task) active = null;
  }

  async function bounded<T>(task: Task, operation: Promise<T>): Promise<T> {
    const signal = task.controller.signal;
    let rejectAbort!: () => void;
    const cancelled = new Promise<never>((_, reject) => {
      rejectAbort = () => reject(new PilotError("network"));
      if (signal.aborted) rejectAbort();
      else signal.addEventListener("abort", rejectAbort, { once: true });
    });
    try {
      return await Promise.race([operation, cancelled]);
    } finally {
      signal.removeEventListener("abort", rejectAbort);
    }
  }

  function code(error: unknown): PilotErrorCode {
    return error instanceof PilotError ? error.code : "network";
  }

  function forget(
    notice: PilotSnapshot["notice"],
    phase: PilotSnapshot["phase"] = "anonymous",
  ) {
    update({
      phase,
      session: null,
      allowance: null,
      allowancePhase: "idle",
      error: null,
      allowanceError: null,
      notice,
      lifecycle: state.lifecycle + 1,
    });
  }

  async function readAllowance(task: Task, accepted?: Partial<PilotSnapshot>) {
    update({
      ...accepted,
      allowance: null,
      allowancePhase: "loading",
      allowanceError: null,
    });
    try {
      const allowance = await bounded(
        task,
        client.allowance(task.controller.signal),
      );
      if (owns(task)) update({ allowance, allowancePhase: "ready" });
    } catch (error) {
      if (!owns(task)) return;
      if (code(error) === "unauthorized") forget("expired");
      else
        update({
          allowance: null,
          allowancePhase: "error",
          allowanceError: code(error),
        });
    }
  }

  function acceptSession(
    task: Task,
    session: PilotSession,
    lifecycle: number,
    loadAllowance: boolean,
  ) {
    const accepted = {
      phase: "signed-in",
      session,
      lifecycle,
      notice: null,
    } as const;
    if (!session.isAdmin && loadAllowance) return readAllowance(task, accepted);
    update({
      ...accepted,
      allowance: null,
      allowancePhase: "idle",
      allowanceError: null,
    });
  }

  return {
    snapshot: () => state,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    async restore(loadAllowance = true) {
      if (
        disposed ||
        state.phase === "signing-in" ||
        state.phase === "signing-out" ||
        active?.kind === "restore"
      )
        return;
      const previousSession = state.session;
      const firstCheck = state.phase === "checking" && !previousSession;
      const task = begin("restore");
      update({ phase: "checking", error: null });
      try {
        const session = await bounded(
          task,
          client.current(task.controller.signal),
        );
        if (!owns(task)) return;
        if (session === null) {
          if (previousSession) {
            forget("expired");
            return;
          }
          update({
            phase: "anonymous",
            session: null,
            allowance: null,
            allowancePhase: "idle",
            notice: state.notice,
          });
          return;
        }
        const roleChanged =
          !firstCheck && previousSession?.isAdmin !== session.isAdmin;
        await acceptSession(
          task,
          session,
          state.lifecycle + (roleChanged ? 1 : 0),
          loadAllowance,
        );
      } catch (error) {
        if (owns(task)) {
          if (previousSession) forget(null, "unavailable");
          update({
            phase: "unavailable",
            session: null,
            allowance: null,
            allowancePhase: "idle",
            error: code(error),
          });
        }
      } finally {
        finish(task);
      }
    },
    async login(...credentials: [string, string, boolean?]) {
      const loadAllowance = credentials[2] ?? true;
      if (
        disposed ||
        state.phase === "signing-in" ||
        state.phase === "signing-out"
      )
        return;
      const task = begin("login");
      forget(null, "signing-in");
      let pending: Promise<PilotSession> | null = null;
      try {
        pending = bounded(
          task,
          client.login(credentials[0], credentials[1], task.controller.signal),
        );
        loginInFlight = pending;
        credentials.fill("");
        const session = await pending;
        if (loginInFlight === pending) loginInFlight = null;
        if (!owns(task)) return;
        await acceptSession(task, session, state.lifecycle + 1, loadAllowance);
      } catch (error) {
        if (owns(task)) update({ phase: "anonymous", error: code(error) });
      } finally {
        credentials.fill("");
        if (loginInFlight === pending) loginInFlight = null;
        finish(task);
      }
    },
    async refreshAllowance() {
      if (
        disposed ||
        !state.session ||
        state.session.isAdmin ||
        state.phase !== "signed-in"
      )
        return;
      const task = begin("allowance");
      try {
        await readAllowance(task);
      } finally {
        finish(task);
      }
    },
    async logout() {
      if (disposed || state.phase === "signing-out") return;
      const pendingLogin = loginInFlight;
      if (!pendingLogin) active?.controller.abort();
      active = null;
      forget(null, "signing-out");
      // Let dispatched sign-in headers settle before the cookie-clearing request.
      // Its original deadline still bounds this wait; no credentials are retained.
      if (pendingLogin) await pendingLogin.catch(() => undefined);
      if (disposed) return;
      const task = begin("logout");
      try {
        await bounded(task, client.logout(task.controller.signal));
        if (owns(task)) update({ phase: "anonymous", notice: "signed-out" });
      } catch (error) {
        if (owns(task))
          update({
            phase: "anonymous",
            error: code(error),
            notice: "logout-unconfirmed",
          });
      } finally {
        finish(task);
      }
    },
    dispose() {
      disposed = true;
      for (const task of tasks) {
        task.controller.abort();
        clearTimeout(task.timer);
      }
      tasks.clear();
      active = null;
      loginInFlight = null;
      listeners.clear();
      state = Object.freeze({
        ...state,
        phase: "anonymous",
        session: null,
        allowance: null,
        allowancePhase: "idle",
        error: null,
        allowanceError: null,
        notice: null,
        lifecycle: state.lifecycle + 1,
      });
    },
  };
}
