import { useEffect, useLayoutEffect, useState } from "react";

import {
  getSurveyStatus,
  submitSurvey,
  SurveyError,
  type SurveyPayload,
  type SurveyStatus,
  type SurveyTarget,
} from "./api";

type State =
  | { phase: "loading" }
  | { phase: "ready"; status: SurveyStatus }
  | { phase: "sending" }
  | { phase: "error"; error: SurveyError; attempted: boolean }
  | {
      phase: "done";
      code: "accepted" | "duplicate" | "skipped";
      nextEligibleAt: string | null;
    }
  | { phase: "closed" };

type Scope = {
  key: string;
  target: SurveyTarget;
  attempt: SurveyPayload | null;
  pending: boolean;
  active: AbortController | null;
  live: boolean;
};
function scopeFor(target: SurveyTarget): Scope {
  return {
    key:
      target.context === "post_report"
        ? `post_report:${target.interviewId}`
        : "coming_soon",
    target: { ...target },
    attempt: null,
    pending: false,
    active: null,
    live: false,
  };
}

export function useSurvey(target: SurveyTarget) {
  const key =
    target.context === "post_report"
      ? `post_report:${target.interviewId}`
      : "coming_soon";
  const [view, setView] = useState(() => ({
    scope: scopeFor(target),
    state: { phase: "loading" } as State,
  }));
  const [revision, setRevision] = useState(0);
  // Reset during render so a changed target never commits the old ready/error UI.
  // The new scope also owns independent request, pending and immutable-attempt state.
  if (view.scope.key !== key) {
    setView({ scope: scopeFor(target), state: { phase: "loading" } });
  }
  const { scope, state } = view;
  useLayoutEffect(() => {
    scope.live = true;
    return () => {
      scope.live = false;
      scope.active?.abort();
      scope.attempt = null;
    };
  }, [scope]);
  useEffect(() => {
    const controller = new AbortController();
    scope.active = controller;
    void getSurveyStatus(scope.target, controller.signal).then(
      (status) => {
        if (!controller.signal.aborted)
          setView((current) =>
            current.scope === scope
              ? { scope, state: { phase: "ready", status } }
              : current,
          );
      },
      (error: unknown) => {
        if (!controller.signal.aborted)
          setView((current) =>
            current.scope === scope
              ? {
                  scope,
                  state: {
                    phase: "error",
                    error:
                      error instanceof SurveyError
                        ? error
                        : new SurveyError("network"),
                    attempted: false,
                  },
                }
              : current,
          );
      },
    );
    return () => controller.abort();
  }, [scope, revision]);

  function publish(next: State) {
    if (!scope.live) return;
    setView((current) =>
      current.scope === scope ? { scope, state: next } : current,
    );
  }

  function retryStatus() {
    if (!scope.live || scope.pending) return;
    // A status retry must not unlock or replace an uncertain attempt.
    if (scope.attempt) {
      void send(scope.attempt);
      return;
    }
    publish({ phase: "loading" });
    setRevision((value) => value + 1);
  }
  async function send(payload: SurveyPayload) {
    if (!scope.live || scope.pending || scope.active?.signal.aborted) return;
    const matches =
      payload.context === scope.target.context &&
      (payload.context !== "post_report" ||
        (scope.target.context === "post_report" &&
          payload.interviewId === scope.target.interviewId));
    if (!matches) return;
    // Once sent, even a timeout might have reached the server. Never change this attempt.
    if (!scope.attempt && !(state.phase === "ready" && state.status.canSubmit))
      return;
    scope.attempt ??= Object.freeze({ ...payload });
    scope.pending = true;
    publish({ phase: "sending" });
    const controller = new AbortController();
    scope.active = controller;
    try {
      const result = await submitSurvey(scope.attempt, controller.signal);
      if (!controller.signal.aborted) publish({ phase: "done", ...result });
    } catch (error) {
      if (!controller.signal.aborted)
        publish({
          phase: "error",
          error:
            error instanceof SurveyError ? error : new SurveyError("network"),
          attempted: true,
        });
    } finally {
      scope.pending = false;
    }
  }
  function close() {
    if (!scope.live || scope.pending) return;
    scope.active?.abort();
    scope.attempt = null;
    publish({ phase: "closed" });
  }
  const frozen =
    state.phase === "sending" || (state.phase === "error" && state.attempted);
  return { state, send, close, retryStatus, frozen };
}
