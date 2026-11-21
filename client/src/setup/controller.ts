import type { StartRequest } from "../interview/protocol";
import {
  SetupError,
  validateConfiguration,
  type ReviewResponse,
  type SetupClient,
  type SetupConfiguration,
  type SetupDocuments,
  type SetupErrorCode,
} from "./api";

export type SetupSnapshot = Readonly<{
  phase: "idle" | "processing" | "ready" | "removing" | "refreshing" | "error";
  configuration: SetupConfiguration | null;
  review: ReviewResponse | null;
  error: SetupErrorCode | null;
}>;
export interface SetupController {
  snapshot(): SetupSnapshot;
  subscribe(listener: () => void): () => void;
  submit(
    configuration: SetupConfiguration,
    documents: SetupDocuments,
  ): Promise<void>;
  refresh(): Promise<void>;
  remove(factIds: readonly string[]): Promise<void>;
  cancel(): void;
  abandon(): void;
  dispose(): void;
  startRequest(): StartRequest | null;
}

// Two bounded extraction workers, ingestion and the existing planner budget fit
// inside this client deadline; the server's absolute setup lifetime is unchanged.
const PARSE_MS = 60_000;
const OPERATION_MS = 15_000;
type Task = { controller: AbortController; generation: number };
const empty = (): SetupSnapshot =>
  Object.freeze({
    phase: "idle",
    configuration: null,
    review: null,
    error: null,
  });

export function createSetupController(client: SetupClient): SetupController {
  let state = empty();
  let generation = 0;
  let disposed = false;
  let active: Task | null = null;
  let removalQueue = Promise.resolve();
  let pendingRemovals = 0;
  const suppressed = new Set<string>();
  const listeners = new Set<() => void>();

  function update(change: Partial<SetupSnapshot>) {
    if (disposed) return;
    state = Object.freeze({ ...state, ...change });
    for (const listener of listeners) listener();
  }
  function owns(task: Task): boolean {
    return !disposed && task.generation === generation && active === task;
  }
  function begin(): Task {
    active?.controller.abort();
    const task = { controller: new AbortController(), generation };
    active = task;
    return task;
  }
  async function bounded<T>(
    task: Task,
    operation: Promise<T>,
    milliseconds = OPERATION_MS,
  ): Promise<T> {
    const signal = task.controller.signal;
    let abort!: () => void;
    const cancelled = new Promise<never>((_, reject) => {
      abort = () => reject(new SetupError("network"));
      if (signal.aborted) abort();
      else signal.addEventListener("abort", abort, { once: true });
    });
    const timer = setTimeout(() => task.controller.abort(), milliseconds);
    try {
      return await Promise.race([operation, cancelled]);
    } finally {
      clearTimeout(timer);
      signal.removeEventListener("abort", abort);
    }
  }
  function discard(identifier: string): void {
    const task = { controller: new AbortController(), generation };
    try {
      void bounded(
        task,
        client.discard(identifier, task.controller.signal),
      ).catch(() => undefined);
    } catch {
      task.controller.abort();
    }
  }
  function reset(): void {
    generation++;
    active?.controller.abort();
    active = null;
    removalQueue = Promise.resolve();
    pendingRemovals = 0;
    const previous = state.review?.setupId;
    suppressed.clear();
    update(empty());
    if (previous) discard(previous);
  }
  function failure(error: unknown): void {
    const code = error instanceof SetupError ? error.code : "network";
    if (["unauthorized", "expired", "not_found"].includes(code)) {
      suppressed.clear();
      update({
        phase: "error",
        configuration: null,
        review: null,
        error: code,
      });
    } else update({ phase: "error", error: code });
  }
  function accept(
    review: ReviewResponse,
    identifier: string,
    removed: readonly string[] = [],
  ): void {
    const previous = state.review;
    const visible = new Set(review.facts.map((fact) => fact.id));
    if (
      review.setupId !== identifier ||
      review.facts.some((fact) => suppressed.has(fact.id)) ||
      previous?.removedFactIds.some(
        (id) => !review.removedFactIds.includes(id),
      ) ||
      removed.some(
        (id) => visible.has(id) || !review.removedFactIds.includes(id),
      )
    )
      throw new SetupError("invalid_response");
    for (const fact of previous?.facts ?? [])
      if (!visible.has(fact.id)) suppressed.add(fact.id);
    update({ review, error: null });
  }
  return {
    snapshot: () => state,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    async submit(configuration, documents) {
      if (disposed) return;
      reset();
      let config: SetupConfiguration;
      try {
        config = validateConfiguration(configuration);
      } catch (error) {
        failure(error);
        return;
      }
      const task = begin();
      update({ phase: "processing", configuration: config, error: null });
      try {
        const operation = client.parse(
          config,
          documents,
          task.controller.signal,
        );
        // Even a transport that settles after cancellation cannot restore a setup.
        void operation.then(
          (review) => {
            if (!owns(task) || task.controller.signal.aborted)
              discard(review.setupId);
          },
          () => undefined,
        );
        const review = await bounded(task, operation, PARSE_MS);
        if (!owns(task)) return;
        update({ phase: "ready", review, error: null });
      } catch (error) {
        if (owns(task)) failure(error);
      } finally {
        if (active === task) active = null;
      }
    },
    async refresh() {
      if (
        disposed ||
        !state.review ||
        pendingRemovals ||
        state.phase === "processing" ||
        state.phase === "refreshing"
      )
        return;
      const identifier = state.review.setupId;
      const task = begin();
      update({ phase: "refreshing", error: null });
      try {
        const review = await bounded(
          task,
          client.review(identifier, task.controller.signal),
        );
        if (!owns(task)) return;
        accept(review, identifier);
        update({ phase: "ready" });
      } catch (error) {
        if (owns(task)) failure(error);
      } finally {
        if (active === task) active = null;
      }
    },
    remove(factIds) {
      if (
        disposed ||
        !state.review ||
        !["ready", "removing"].includes(state.phase)
      )
        return Promise.resolve();
      const requested = [...factIds];
      if (
        new Set(requested).size !== requested.length ||
        requested.some(
          (id) => !state.review?.facts.some((fact) => fact.id === id),
        )
      ) {
        failure(new SetupError("invalid_request"));
        return Promise.resolve();
      }
      const identifier = state.review.setupId;
      const ownedGeneration = generation;
      pendingRemovals++;
      update({ phase: "removing", error: null });
      const operation = async () => {
        if (
          disposed ||
          generation !== ownedGeneration ||
          state.phase === "error" ||
          state.review?.setupId !== identifier
        )
          return;
        const remaining = requested.filter((id) =>
          state.review?.facts.some((fact) => fact.id === id),
        );
        if (!remaining.length) return;
        const task = begin();
        try {
          const review = await bounded(
            task,
            client.remove(identifier, remaining, task.controller.signal),
          );
          if (owns(task)) accept(review, identifier, remaining);
        } catch (error) {
          if (owns(task)) failure(error);
        } finally {
          if (active === task) active = null;
        }
      };
      removalQueue = removalQueue.then(operation).finally(() => {
        if (generation !== ownedGeneration) return;
        pendingRemovals--;
        if (!disposed && !pendingRemovals && state.phase === "removing")
          update({ phase: "ready" });
      });
      return removalQueue;
    },
    cancel: reset,
    abandon: reset,
    dispose() {
      reset();
      disposed = true;
      state = empty();
      listeners.clear();
    },
    startRequest() {
      if (
        disposed ||
        state.phase !== "ready" ||
        pendingRemovals ||
        !state.configuration ||
        !state.review ||
        !state.review.interviewReady
      )
        return null;
      const config = state.configuration;
      return Object.freeze({
        schemaVersion: 1,
        specialty: config.specialty,
        targetMinutes: config.targetMinutes,
        styles: config.styles,
        applicantType: config.applicantType,
        programType: config.programType,
        setupId: state.review.setupId,
      });
    },
  };
}
